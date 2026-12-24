"""Zeitliche Glättung der Pose (und des Schlägers) – ruhige Linien ohne Verzögerung.

Bausteine
1. **Seitentausch-Korrektur** – MediaPipe vertauscht gelegentlich links/rechts (v. a. von hinten
   im Finish oder wenn sich Beine im Bild kreuzen). Pro Gliederkette (Arm, Bein) bzw. für den ganzen
   Körper wird geprüft, ob die getauschte Zuordnung deutlich besser zum Vorframe passt.
2. **Kalman-Glätter mit Rückwärtsdurchlauf (RTS)** je Koordinate, Bewegungsmodell „konstante
   Beschleunigung“. Vorteile gegenüber Mittelwert/Spline:
   * verzögerungsfrei (vorwärts + rückwärts), schnelle Bewegungen (Abschwung) bleiben erhalten,
   * kommt mit ungleichmäßiger Abtastung klar (jedes 3. Frame + volle Rate im Schwung) und füllt
     Lücken physikalisch plausibel (statt linearer Knicke),
   * gewichtet jede Messung mit der Sichtbarkeit aus MediaPipe (verdeckte Gelenke zählen weniger),
   * **Plausibilitäts-Check** (Gating): Messungen, die mehr als ``GATE`` Standardabweichungen von der
     Vorhersage abweichen, werden verworfen – mehrere in Folge gelten als echte Bewegung.
3. Stärke je Gelenkgruppe: Hände/Arme dürfen schneller „springen“ als Hüfte/Kopf.

Alle Größen in Rumpflängen (körpergrößen-unabhängig).
"""
from __future__ import annotations

import numpy as np

from .pose.base import N_LANDMARKS

# Gliederketten (links, rechts) für die Tausch-Prüfung
ARM_L, ARM_R = [11, 13, 15, 17, 19, 21], [12, 14, 16, 18, 20, 22]
LEG_L, LEG_R = [23, 25, 27, 29, 31], [24, 26, 28, 30, 32]
FACE_L, FACE_R = [1, 2, 3, 7, 9], [4, 5, 6, 8, 10]

# Prozessrauschen (Ruck-Spektraldichte, Rumpflängen²/s⁵) je Landmark: höher = folgt schneller
Q_FAST = 4.0e5   # Handgelenke, Finger
Q_MID = 6.0e4    # Ellbogen
Q_SLOW = 1.2e4   # Rumpf, Kopf, Beine
R_BASE = 0.006   # Messrauschen (Rumpflängen) bei voller Sichtbarkeit
GATE = 5.0       # Plausibilitätsgrenze in Standardabweichungen
MAX_REJECT = 2   # so viele Ausreißer in Folge, danach gilt die Messung als echt


def q_per_landmark() -> np.ndarray:
    q = np.full(N_LANDMARKS, Q_SLOW)
    q[[15, 16, 17, 18, 19, 20, 21, 22]] = Q_FAST
    q[[13, 14]] = Q_MID
    return q


def _swap_cols(lm: np.ndarray, a: list[int], b: list[int]) -> None:
    tmp = lm[a].copy()
    lm[a] = lm[b]
    lm[b] = tmp


def fix_side_swaps(lm: np.ndarray, world: np.ndarray, valid: np.ndarray, fps: float,
                   ratio: float = 0.6) -> int:
    """Korrigiert L/R-Vertauschungen in-place (Pixel- und Weltkoordinaten). Rückgabe: Anzahl Korrekturen."""
    idx = np.where(valid)[0]
    max_gap = max(2, int(0.25 * fps))
    fixes = 0
    chains = [(ARM_L + LEG_L + FACE_L, ARM_R + LEG_R + FACE_R), (ARM_L, ARM_R), (LEG_L, LEG_R)]
    for prev, cur in zip(idx[:-1], idx[1:]):
        if cur - prev > max_gap:
            continue
        a, b = lm[cur, :, :2], lm[prev, :, :2]
        for left, right in chains:
            same = np.nansum(np.linalg.norm(a[left] - b[left], axis=1) + np.linalg.norm(a[right] - b[right], axis=1))
            swap = np.nansum(np.linalg.norm(a[left] - b[right], axis=1) + np.linalg.norm(a[right] - b[left], axis=1))
            scale = np.nanmean(np.linalg.norm(b[left] - b[right], axis=1))
            # nur tauschen, wenn es klar besser passt UND die Seiten weit genug auseinander liegen
            if swap < ratio * same and same > 0.5 * scale:
                _swap_cols(lm[cur], left, right)
                _swap_cols(world[cur], left, right)
                fixes += 1
    return fixes


# Knochen (proximal → distal) für den Längen-Plausibilitäts-Check
BONES = [(11, 13), (13, 15), (12, 14), (14, 16), (15, 19), (16, 20), (15, 17), (16, 18),
         (23, 25), (25, 27), (24, 26), (26, 28), (27, 31), (28, 32), (27, 29), (28, 30)]
BONE_MAX = 1.3   # 2D-Länge darf die typische (95.-Perzentil) Länge höchstens um 30 % überschreiten


def bone_outliers(lm_px: np.ndarray, valid: np.ndarray) -> np.ndarray:
    """(F, 33) bool – distale Gelenkpunkte mit unmöglicher Knochenlänge.

    Ein Knochen ist im Bild nie länger als in echt (Verkürzung nur durch Drehung zur Kamera).
    Ist er deutlich länger als sonst, liegt der Gelenkpunkt falsch (z. B. Hand springt weg).
    """
    bad = np.zeros(lm_px.shape[:2], bool)
    for a, b in BONES:
        L = np.linalg.norm(lm_px[:, a] - lm_px[:, b], axis=1)
        ok = valid & np.isfinite(L)
        if ok.sum() < 10:
            continue
        ref = np.percentile(L[ok], 95)
        bad[:, b] |= ok & (L > BONE_MAX * ref)
    return bad


def rts_smooth(z: np.ndarray, r: np.ndarray, q: np.ndarray, dt: float, max_gap: int,
               gate: float = GATE) -> np.ndarray:
    """Kalman-RTS-Glätter, konstantes Beschleunigungsmodell, vektorisiert über Spalten.

    z: (F, N) Messungen (NaN = keine), r: (F, N) Mess-Standardabweichung, q: (N,) oder (F, N) Ruck-Spektraldichte.
    Rückgabe (F, N) geglättete Positionen; NaN außerhalb der Daten und in Lücken > max_gap Frames.
    """
    F_, N = z.shape
    A = np.array([[1, dt, dt * dt / 2], [0, 1, dt], [0, 0, 1]])
    Qb = np.array([[dt ** 5 / 20, dt ** 4 / 8, dt ** 3 / 6],
                   [dt ** 4 / 8, dt ** 3 / 3, dt ** 2 / 2],
                   [dt ** 3 / 6, dt ** 2 / 2, dt]])
    q = np.broadcast_to(np.asarray(q, float), (F_, N)) if np.ndim(q) < 2 else np.asarray(q, float)
    x = np.zeros((N, 3))
    P = np.zeros((N, 3, 3))
    init = np.zeros(N, bool)
    rejects = np.zeros(N, int)
    xs_f = np.full((F_, N, 3), np.nan)
    Ps_f = np.zeros((F_, N, 3, 3))
    xs_p = np.full((F_, N, 3), np.nan)
    Ps_p = np.zeros((F_, N, 3, 3))
    for t in range(F_):
        if t > 0:
            x = x @ A.T
            P = A @ P @ A.T + q[t][:, None, None] * Qb[None]
        xs_p[t], Ps_p[t] = x, P
        zt = z[t]
        has = np.isfinite(zt)
        # Initialisierung
        new = has & ~init
        if new.any():
            x[new] = 0.0
            x[new, 0] = zt[new]
            P[new] = 0.0
            P[new, 0, 0] = r[t, new] ** 2
            P[new, 1, 1] = 25.0
            P[new, 2, 2] = 2500.0
            init |= new
            xs_p[t, new], Ps_p[t, new] = x[new], P[new]
        upd = has & init & ~new
        if upd.any():
            y = zt[upd] - x[upd, 0]
            S = P[upd, 0, 0] + r[t, upd] ** 2
            out = (y * y > gate * gate * S) & (rejects[upd] < MAX_REJECT)
            ok = np.where(upd)[0][~out]
            rejects[np.where(upd)[0][out]] += 1
            rejects[ok] = 0
            if len(ok):
                yk = zt[ok] - x[ok, 0]
                Sk = P[ok, 0, 0] + r[t, ok] ** 2
                K = P[ok, :, 0] / Sk[:, None]
                x[ok] = x[ok] + K * yk[:, None]
                P[ok] = P[ok] - K[:, :, None] * P[ok, 0, :][:, None, :]
        xs_f[t], Ps_f[t] = x, P
        xs_f[t, ~init] = np.nan
    # Rückwärtsdurchlauf (Rauch-Tung-Striebel)
    xs = xs_f.copy()
    for t in range(F_ - 2, -1, -1):
        ok = np.isfinite(xs_f[t, :, 0]) & np.isfinite(xs[t + 1, :, 0])
        if not ok.any():
            continue
        Pp = Ps_p[t + 1, ok]
        C = Ps_f[t, ok] @ A.T @ np.linalg.inv(Pp + np.eye(3) * 1e-12)
        xs[t, ok] = xs_f[t, ok] + np.einsum("nij,nj->ni", C, xs[t + 1, ok] - xs_p[t + 1, ok])
    out = xs[:, :, 0]
    # Ränder (vor der ersten / nach der letzten Messung) und lange Lücken: keine Daten
    for c in range(N):
        good = np.where(np.isfinite(z[:, c]))[0]
        if len(good) == 0:
            out[:, c] = np.nan
            continue
        out[: good[0], c] = np.nan
        out[good[-1] + 1:, c] = np.nan
        gaps = np.diff(good)
        for g0, g in zip(good[:-1], gaps):
            if g > max_gap:
                out[g0 + 1: g0 + g, c] = np.nan
    return out


def smooth_pose(lm: np.ndarray, world: np.ndarray, valid: np.ndarray, fps: float, max_gap: int,
                torso_px: float, W: int, H: int,
                spread: np.ndarray | None = None) -> tuple[np.ndarray, np.ndarray, dict]:
    """Seitentausch-Korrektur + RTS-Glättung für Bild- (normiert) und Weltkoordinaten."""
    lm = lm.copy()
    world = world.copy()
    fixes = fix_side_swaps(lm, world, valid, fps)
    F_ = lm.shape[0]
    bad = bone_outliers(lm[..., :2] * np.array([W, H]), valid)
    dt = 1.0 / fps
    q = q_per_landmark()
    scale = max(torso_px, 1.0)
    # Bildkoordinaten → Rumpflängen; Sichtbarkeit → Messrauschen
    vis = np.clip(np.nan_to_num(lm[..., 3], nan=0.0), 0.05, 1.0)
    r = R_BASE / np.sqrt(vis)                       # (F, 33)
    if spread is not None:                          # gemessene Streuung mehrerer Durchläufe ersetzt das Raten
        r = np.sqrt(r ** 2 + np.nan_to_num(spread * H / scale, nan=0.0) ** 2)
    z = np.concatenate([lm[..., 0] * W / scale, lm[..., 1] * H / scale], axis=1)  # (F, 66)
    z[~valid] = np.nan
    z[np.concatenate([bad, bad], axis=1)] = np.nan
    rr = np.concatenate([r, r], axis=1)
    qq = np.concatenate([q, q])
    s = rts_smooth(z, rr, qq, dt, max_gap)
    out = lm.copy()
    out[..., 0] = s[:, :N_LANDMARKS] * scale / W
    out[..., 1] = s[:, N_LANDMARKS:] * scale / H
    # Tiefe (z) und Sichtbarkeit: nur Lücken füllen, leicht glätten
    from .track import interpolate_nan, smooth
    out[..., 2] = smooth(interpolate_nan(np.where(valid[:, None], lm[..., 2], np.nan), max_gap), 5)
    out[..., 3] = interpolate_nan(np.where(valid[:, None], lm[..., 3], np.nan), max_gap)
    # Weltkoordinaten (Meter, Hüfte = Ursprung): Rumpf ≈ 0,5 m
    wz = world.reshape(F_, -1).copy()
    wz[~valid] = np.nan
    wr = np.repeat(rr[:, :N_LANDMARKS], 3, axis=1) * 0.5 * 1.6
    wq = np.repeat(q, 3) * 0.25
    ws = rts_smooth(wz, wr, wq, dt, max_gap).reshape(F_, N_LANDMARKS, 3)
    return out.astype(np.float32), ws.astype(np.float32), {"side_swaps_fixed": int(fixes),
                                                           "bone_outliers": int(bad.sum())}
