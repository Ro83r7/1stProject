"""Schläger-Verfolgung über die Zeit auf Basis der ShaftNet-Vorschläge.

1. **Auswahl** (dynamische Programmierung): je Frame höchstens ein Vorschlag, so dass die Folge sicher erkannt
   *und* physikalisch möglich ist (runde Bewegung, Kopfgeschwindigkeit, Schlägerlänge, Griff nahe an den Händen).
   Treffer, die liegen bleiben, während die Hände weiterlaufen, sind Hintergrund und zählen kaum.
2. **Ausreißer-Prüfung**: jeder gewählte Punkt muss zur Bahn passen, die seine Nachbarn vorgeben.
3. **Kalman-RTS-Glättung** von Griff und Kopf; je sicherer das Netz, desto mehr zählt der Punkt. Das Modell
   ist in ruhigen Phasen träge und im Abschwung schnell.
4. **Ehrlich bei Verdeckung**: Treffer ohne klaren Kopf zählen nicht als gesehen; kurze Lücken werden aus der Bahn geschätzt und als ``SRC_GAP`` markiert (im Video
   gestrichelt), lange Lücken bleiben leer. Es wird nichts erfunden.
"""
from __future__ import annotations

import numpy as np

from ..smoothing import rts_smooth
from .shaft_net import ClubCandidate

SRC_SEEN, SRC_GAP, SRC_HIDDEN = 3, 4, -1
MIN_SCORE = 0.10        # schwächere Vorschläge werden gar nicht erst betrachtet
NOT_SEEN = 0.10         # so viel Sicherheit muss ein Treffer bringen, damit er besser ist als „nicht gesehen“
RESTART = 0.35          # Kosten für einen Sprung zu einer neuen Folge
SPEED_CHANGE = 0.35     # übliche Tempo-Änderung von Treffer zu Treffer (Anteil); im Abschwung wird der Kopf sehr schnell
JERK_COST = 0.08
STUB_COST = 0.50
MID_SHAFT_COST = 0.30   # der Kopf sitzt am Ende des Schafts: Abzug, wenn der Schaft dahinter klar weitergeht
SHORT = 0.10            # „Köpfe“ so nah am Griff sind meist Handschuh oder Hände (Körperhöhen)
BACKGROUND_R = 0.025    # gleicher Bildpunkt (Körperhöhen)
MAX_HEAD_SPEED = 30.0   # Körperhöhen/s (≈ 55 m/s)
GRIP_SIGMA = 0.10       # erlaubter Abstand Griff ↔ Hände (Körperhöhen); die Hände der Pose sind selbst ungenau
MIN_HEAD = 0.25         # darunter gilt der Kopf als verdeckt (an zwei Clips und 109 Internet-Schwüngen abgestimmt)
MAX_GAP_S = 0.30        # längste geschätzte Lücke, wenn der Kopf kaum weiterwandert (z. B. verdeckt am Top)
MAX_GAP_FAST_S = 0.10   # längste geschätzte Lücke bei weitem Weg (Abschwung): sonst wäre es geraten
MIN_SEEN_SHARE = 0.25


def _background_share(frames: list[int], cands: dict[int, list[ClubCandidate]], hands: np.ndarray,
                      body: float) -> dict[int, np.ndarray]:
    """Je Vorschlag: wie oft liegt an derselben Bildstelle auch dann ein Treffer, wenn die Hände ganz woanders sind?

    Ein echter Schlägerkopf wandert mit den Händen. Bleibt ein Treffer liegen, ist es Hintergrund (Ball, Schild …).
    """
    fr = [f for f in frames if cands.get(f)]
    pts = {f: np.array([c.head for c in cands[f]]) for f in fr}
    out = {}
    for f in fr:
        far = [g for g in fr if np.linalg.norm(hands[g] - hands[f]) > 0.20 * body]
        n = np.zeros(len(pts[f]))
        for g in far:
            d = np.linalg.norm(pts[f][:, None] - pts[g][None], axis=2).min(axis=1)
            n += d < BACKGROUND_R * body
        out[f] = n / max(len(far), 1) if len(far) >= 8 else np.zeros(len(pts[f]))
    return out


def _on_shaft(c: ClubCandidate, others: list[ClubCandidate], max_len: float) -> bool:
    """Liegt c nur mitten auf dem Schaft? Dann gibt es weiter außen in gleicher Richtung einen Kopf mit ebenso klarem Schaft."""
    v = c.head - c.grip
    n = np.linalg.norm(v)
    if n < 1:
        return False
    for o in others:
        w = o.head - c.grip
        m = np.linalg.norm(w)
        if 1.2 * n < m <= max_len and o.p_shaft >= 0.8 * c.p_shaft and float(v @ w) > 0.99 * n * m:   # ± 8°
            return True
    return False


def _select(frames: list[int], cands: dict[int, list[ClubCandidate]], hands: np.ndarray, body: float,
            fps: float, max_len: float) -> dict[int, ClubCandidate]:
    """Beste Folge über das ganze Fenster (Viterbi zweiter Ordnung).

    Der Zustand ist ein *Paar* aufeinanderfolgender Treffer, damit nicht nur der Ort, sondern auch die
    Geschwindigkeit zusammenpassen muss: Stehenbleiben und Springen ist teurer als eine runde Bewegung.
    """
    bg = _background_share(frames, cands, hands, body)
    nodes: list[tuple[int, ClubCandidate]] = []
    gain: list[float] = []
    for f in frames:
        for k, c in enumerate(cands.get(f, [])):
            mid = MID_SHAFT_COST * _on_shaft(c, cands[f], max_len)
            if c.score < MIN_SCORE or np.linalg.norm(c.head - c.grip) > max_len:
                continue
            d = np.linalg.norm(c.grip - hands[f]) / body
            stub = max(0.0, 1.0 - np.linalg.norm(c.head - c.grip) / body / SHORT)
            nodes.append((f, c))
            gain.append(c.score - NOT_SEEN - STUB_COST * stub - mid - 0.05 * min((d / GRIP_SIGMA) ** 2, 6.0) - 0.8 * min(bg[f][k], 0.5))
    if not nodes:
        return {}
    N = len(nodes)
    g = np.array(gain)
    fr = np.array([f for f, _ in nodes])
    head = np.array([c.head for _, c in nodes]) / body
    grip = np.array([c.grip for _, c in nodes]) / body
    near = max(3, int(round(0.07 * fps)))              # so weit reicht die Bewegungs-Vorhersage
    far = int(0.6 * fps)                               # danach beginnt die Folge neu (lange verdeckt)
    best = g.copy()                                    # beste Folge, die in j endet
    back: list[tuple[int, int]] = [(-1, -1)] * N       # (Vorgänger, dessen Vorgänger)
    pairs: list[dict[int, tuple[float, int]]] = [{} for _ in range(N)]   # j → {i: (Wert, h)}
    for j in range(N):
        lo = np.searchsorted(fr, fr[j] - far)
        hi = np.searchsorted(fr, fr[j])
        if hi <= lo:
            continue
        dt = (fr[j] - fr[lo:hi]) / fps
        v = np.linalg.norm(head[j] - head[lo:hi], axis=1) / dt
        vg = np.linalg.norm(grip[j] - grip[lo:hi], axis=1) / dt
        for q in np.where((v <= MAX_HEAD_SPEED) & (vg <= 0.4 * MAX_HEAD_SPEED))[0]:
            i = lo + int(q)
            if fr[j] - fr[i] > near:
                val, h = best[i] + g[j] - RESTART, -1
            else:
                vec = (head[j] - head[i]) / dt[q]
                val, h = g[i] + g[j] - 0.10, -1        # Beginn einer Folge
                if best[i] + g[j] - RESTART > val:
                    val, h = best[i] + g[j] - RESTART, -2
                for h0, (w, _) in pairs[i].items():
                    d1 = (fr[i] - fr[h0]) / fps
                    v0 = (head[i] - head[h0]) / d1
                    sp = max(np.linalg.norm(v0), np.linalg.norm(vec))
                    mid = 0.5 * (d1 + dt[q])
                    dev = np.linalg.norm(vec - v0) * mid
                    sig = 0.012 + SPEED_CHANGE * sp * mid
                    c = w + g[j] - JERK_COST * min((dev / sig) ** 2, 12.0)
                    if c > val:
                        val, h = c, h0
            if fr[j] - fr[i] <= near:
                pairs[j][i] = (val, h)
            if val > best[j]:
                best[j], back[j] = val, (i, h)
    out = {}
    j = int(np.argmax(best))
    i, h = back[j]
    while True:
        out[nodes[j][0]] = nodes[j][1]
        if i < 0:
            break
        if h >= 0:                                     # Folge läuft weiter: Paar (h, i)
            j, i, h = i, h, pairs[i][h][1]
        elif h == -2 or fr[j] - fr[i] > near:          # Neubeginn: beste Folge bis i
            j, (i, h) = i, back[i]
        else:                                          # Anfang der Folge
            j, i = i, -1
    return out


def _drop_unproven(sel: dict[int, ClubCandidate]) -> int:
    """Folgen von ≥ 3 Treffern ohne klaren Kopf entfernen: Dort ist der Schläger verdeckt.

    Ein einzelner schwacher Treffer zwischen klaren bleibt, er passt ja zur Bewegung.
    """
    fr = sorted(sel)
    weak = [sel[f].p_head < MIN_HEAD for f in fr]
    k = 0
    dropped = 0
    while k < len(fr):
        e = k
        while e < len(fr) and weak[e]:
            e += 1
        if e - k >= 3:
            for f in fr[k:e]:
                del sel[f]
            dropped += e - k
        k = max(e, k + 1)
    return dropped


def _drop_outliers(sel: dict[int, ClubCandidate], body: float, fps: float) -> int:
    """Punkte entfernen, die weit neben der Kurve durch ihre Nachbarn liegen (quadratischer Fit, ±3 Punkte)."""
    dropped = 0
    for _ in range(3):
        fr = sorted(sel)
        H = np.array([sel[f].head for f in fr]) / body
        worst, wi = 0.0, None
        for k, f in enumerate(fr):
            nb = [i for i in range(max(0, k - 3), min(len(fr), k + 4)) if i != k and abs(fr[i] - f) <= 0.14 * fps]
            if len(nb) < 4 or min(fr[i] for i in nb) > f or max(fr[i] for i in nb) < f:
                continue
            t = np.array([fr[i] - f for i in nb], float)
            A = np.stack([np.ones_like(t), t, t * t], 1)
            co, *_ = np.linalg.lstsq(A, H[nb], rcond=None)
            res = np.linalg.norm(H[nb] - A @ co, axis=1)
            dev = np.linalg.norm(H[k] - co[0])
            lim = max(0.07, 4.0 * float(np.median(res)), 0.35 * float(np.linalg.norm(co[1])))
            if dev > lim and dev / lim > worst:
                worst, wi = dev / lim, f
        if wi is None:
            break
        del sel[wi]
        dropped += 1
    return dropped


def track_club_net(cands: dict[int, list[ClubCandidate]], hands: np.ndarray, body_px: float, fps: float,
                   size: tuple[int, int], windows: list[tuple[int, int]]) -> tuple[np.ndarray | None, np.ndarray, dict]:
    """→ (club (F,4) normiert, NaN = unbekannt | None = zu wenig gesehen), Quelle (F,), Info."""
    F_ = len(hands)
    W, H = size
    src = np.zeros(F_, np.int8)
    club = np.full((F_, 4), np.nan)
    sure = [np.linalg.norm(c[0].head - c[0].grip) for c in cands.values() if c and c[0].score > 0.5]
    # sichtbare Schlägerlänge (Griff-Austritt → Kopf): bei Blick quer zum Schaft unverkürzt
    length = float(np.percentile(sure, 95)) if len(sure) >= 8 else 0.58 * body_px
    max_len = 1.12 * min(max(length, 0.40 * body_px), 0.70 * body_px)
    seen = total = dropped = unproven = 0
    for a, b in windows:
        frames = list(range(a, b + 1))
        total += len(frames)
        sel = _select(frames, cands, hands, body_px, fps, max_len)
        unproven += _drop_unproven(sel)
        dropped += _drop_outliers(sel, body_px, fps)
        if len(sel) < 6:
            continue
        seen += len(sel)
        fr = np.array(sorted(sel))
        n = b - a + 1
        z, r = np.full((n, 4), np.nan), np.full((n, 4), 0.01)
        for f in fr:
            c = sel[f]
            z[f - a] = np.concatenate([c.grip, c.head]) / body_px
            r[f - a, :2] = 0.012 / np.clip(c.p_grip, 0.15, 1)
            r[f - a, 2:] = 0.008 / np.clip(c.p_head, 0.15, 1)
        gap = max(2, int(round(MAX_GAP_S * fps)))
        # Tempo aus einem ersten, lockeren Durchlauf → Beweglichkeit je Frame
        s0 = rts_smooth(z, r, np.array([2e4, 2e4, 2e6, 2e6]), 1 / fps, gap, gate=np.inf)
        v = np.linalg.norm(np.gradient(s0[:, 2:], axis=0), axis=1) * fps
        vg = np.linalg.norm(np.gradient(s0[:, :2], axis=0), axis=1) * fps
        idx = np.arange(n)
        for arr in (v, vg):
            ok = np.isfinite(arr)
            arr[:] = np.interp(idx, idx[ok], arr[ok])
            k = max(1, int(0.05 * fps))
            arr[:] = np.array([arr[max(0, i - k): i + k + 1].max() for i in range(n)])
        q = np.empty((n, 4))
        q[:, 2:] = (3e2 + 1.2e4 * v ** 2)[:, None]     # ruhig: stark glätten, schnell: Messung folgen
        q[:, :2] = (1e2 + 1.2e4 * vg ** 2)[:, None]
        s = rts_smooth(z, r, q, 1 / fps, gap, gate=np.inf)
        ok = np.isfinite(s).all(axis=1)
        for f0, f1 in zip(fr[:-1], fr[1:]):             # weiter Weg in der Lücke → nicht raten
            if (f1 - f0 - 1) / fps > MAX_GAP_FAST_S and \
                    np.linalg.norm(sel[f1].head - sel[f0].head) > 0.35 * body_px:
                ok[f0 - a + 1: f1 - a] = False
        club[a: b + 1][ok] = s[ok] * body_px / np.array([W, H, W, H])
        src[a: b + 1][ok] = SRC_GAP
        src[fr] = SRC_SEEN
        near = np.zeros(n, bool)                        # 1–2 Frames neben einem Treffer gelten als gesehen
        for f in fr:
            near[max(0, f - a - 1): f - a + 2] = True
        src[a: b + 1][ok & near] = SRC_SEEN
    share = seen / max(total, 1)
    info = {"method": "ShaftNet (eigenes neuronales Netz) + zeitliche Optimierung + Kalman-RTS-Glättung",
            "seen_share": round(share, 2), "gap_share": round(float((src == SRC_GAP).sum()) / max(total, 1), 2),
            "outliers_removed": dropped, "hidden_removed": unproven, "club_length_bh": round(length / body_px, 3),
            "fallback": share < MIN_SEEN_SHARE}
    return (None if info["fallback"] else club), src, info
