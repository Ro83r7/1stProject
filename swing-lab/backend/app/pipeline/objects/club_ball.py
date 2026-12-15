"""Schläger- & Ball-Tracking (MVP: Heuristik + klassische Bildverarbeitung, mit Fallback).

Schläger
  1. Heuristik (immer verfügbar): Griff = Handmitte; Richtung = Führungsarm
     (Schulter→Hand), gedreht um ein phasenabhängiges Handgelenk-Abwinkeln
     (0° in Ansprechposition → 90° ab waagerechtem Arm). Länge ≈ 0,48 × Körpergröße.
  2. Bildbasiert (wenn erkennbar): Canny + Hough-Linien in der Nähe der Hände;
     ein Liniensegment, das vom Griff weg zeigt und zur Heuristik passt, liefert eine
     Beobachtung der Schaftrichtung.
  3. Fusion (``fuse_club``): Schätzung aus der geglätteten Pose + geglätteter Versatz aus den
     Bildbeobachtungen → ruhiger, sprungfreier Schlägerpfad.
  Phase 2: trainiertes Keypoint-Modell (z. B. YOLO-Pose für Schlägerkopf/Schaft).

Ball
  Hough-Kreise um den geschätzten Schlägerkopf in der Ansprechposition, Radius aus
  Kalibrierung (Golfball Ø 42,67 mm), heller Kreis gewinnt. Ballflug: Phase 2.
"""
from __future__ import annotations

import math

import cv2
import numpy as np

from ..pose.base import L_SHOULDER, L_WRIST, R_SHOULDER, R_WRIST

CLUB_LEN_FRACTION = 0.48
BALL_RADIUS_CM = 4.267 / 2


def _rot(v: np.ndarray, theta: float) -> np.ndarray:
    """Dreht 2D-Vektor in y-oben-Koordinaten um theta (gegen den Uhrzeigersinn)."""
    c, s = math.cos(theta), math.sin(theta)
    return np.array([v[0] * c - v[1] * s, v[0] * s + v[1] * c])


def heuristic_club(lm_px: np.ndarray, hands: np.ndarray, body_px: float, handedness: str,
                   perspective: str) -> tuple[np.ndarray, np.ndarray] | None:
    """lm_px: (33,2) Pixel; hands: (2,) Griffpunkt. Rückgabe (grip, head) in Pixeln."""
    lead_sh = lm_px[L_SHOULDER] if handedness == "right" else lm_px[R_SHOULDER]
    lead_wr = lm_px[L_WRIST] if handedness == "right" else lm_px[R_WRIST]
    if np.isnan(lead_sh).any() or np.isnan(hands).any():
        return None
    v = (lead_wr if not np.isnan(lead_wr).any() else hands) - lead_sh
    n = np.linalg.norm(v)
    if n < 1e-6:
        return None
    vu = np.array([v[0], -v[1]]) / n          # y nach oben
    phi = math.atan2(v[0], v[1])               # vorzeichenbehafteter Winkel zu "senkrecht nach unten"
    a = min(abs(phi), math.radians(95)) / math.radians(95)
    hinge = math.radians(90) * (a * a * (3 - 2 * a))  # smoothstep
    theta = math.copysign(hinge, phi)
    if perspective == "down_the_line":       # Schaft zeigt in Ansprechposition schräg zum Ball
        side = 1.0 if handedness == "right" else -1.0
        theta += side * math.radians(42) * max(0.0, 1 - abs(phi) / math.radians(60))
    d = _rot(vu, theta)
    L = CLUB_LEN_FRACTION * body_px
    head = hands + np.array([d[0], -d[1]]) * L
    return hands.copy(), head


def refine_club_from_image(frame_bgr: np.ndarray, grip: np.ndarray, head_pred: np.ndarray,
                           max_angle_deg: float = 25.0) -> np.ndarray | None:
    L = float(np.linalg.norm(head_pred - grip))
    if L < 20:
        return None
    h, w = frame_bgr.shape[:2]
    r = int(L * 1.1)
    x0, y0 = int(max(0, grip[0] - r)), int(max(0, grip[1] - r))
    x1, y1 = int(min(w, grip[0] + r)), int(min(h, grip[1] + r))
    if x1 - x0 < 20 or y1 - y0 < 20:
        return None
    roi = cv2.cvtColor(frame_bgr[y0:y1, x0:x1], cv2.COLOR_BGR2GRAY)
    edges = cv2.Canny(cv2.GaussianBlur(roi, (3, 3), 0), 60, 160)
    lines = cv2.HoughLinesP(edges, 1, np.pi / 180, threshold=30, minLineLength=int(0.3 * L), maxLineGap=8)
    if lines is None:
        return None
    pred = (head_pred - grip) / L
    best, best_score = None, 0.0
    g = grip - np.array([x0, y0])
    for x_a, y_a, x_b, y_b in np.asarray(lines).reshape(-1, 4):
        p, q = np.array([x_a, y_a], float), np.array([x_b, y_b], float)
        pa, pb = np.dot(p - g, pred), np.dot(q - g, pred)
        if min(pa, pb) < -0.1 * L or max(pa, pb) < 0.3 * L:
            continue
        seg = (q - p) if pb > pa else (p - q)
        seg_len = np.linalg.norm(seg)
        d = seg / seg_len
        ang = math.degrees(math.acos(float(np.clip(np.dot(d, pred), -1, 1))))
        if ang > max_angle_deg:
            continue
        near = p if pa < pb else q
        gn = g - near
        perp = abs(d[0] * gn[1] - d[1] * gn[0])  # Abstand Griff ↔ Gerade
        if perp > 0.1 * L:
            continue
        score = seg_len * math.cos(math.radians(ang)) / (1 + perp / (0.05 * L))
        if score > best_score:
            best, best_score = d, score
    if best is None:
        return None
    return grip + best * L


def detect_ball(frame_bgr: np.ndarray, center: np.ndarray, search_r: float, ball_r: float):
    """Gibt (x, y, r) in Pixeln zurück oder None."""
    if ball_r < 2.5 or np.isnan(center).any():
        return None
    h, w = frame_bgr.shape[:2]
    x0, y0 = int(max(0, center[0] - search_r)), int(max(0, center[1] - search_r))
    x1, y1 = int(min(w, center[0] + search_r)), int(min(h, center[1] + search_r))
    if x1 - x0 < 8 or y1 - y0 < 8:
        return None
    gray = cv2.cvtColor(frame_bgr[y0:y1, x0:x1], cv2.COLOR_BGR2GRAY)
    blur = cv2.medianBlur(gray, 3)
    circles = cv2.HoughCircles(blur, cv2.HOUGH_GRADIENT, dp=1.2, minDist=max(4, ball_r * 2), param1=100,
                               param2=12, minRadius=max(2, int(ball_r * 0.6)), maxRadius=int(ball_r * 1.7) + 1)
    if circles is None:
        return None
    best, best_v = None, 0.0
    yy, xx = np.mgrid[0:gray.shape[0], 0:gray.shape[1]]
    arr = np.asarray(circles)
    for cx, cy, cr in arr.reshape(-1, arr.shape[-1])[:, :3]:
        mask = (xx - cx) ** 2 + (yy - cy) ** 2 <= (cr * 0.8) ** 2
        if mask.sum() < 4:
            continue
        v = float(gray[mask].mean())
        if v > best_v:
            best, best_v = (float(cx + x0), float(cy + y0), float(cr)), v
    if best is None or best_v < 150:  # Golfbälle sind hell
        return None
    return best


CLUB_Q = 300.0            # Ruck-Spektraldichte des Winkel-Versatzes (rad²/s⁵) – Versatz ändert sich langsam
CLUB_R_IMAGE = math.radians(6)    # Messrauschen einer Bild-Linie
CLUB_R_PRIOR = math.radians(30)   # schwacher Zug zurück zur Arm-Schätzung, wenn keine Linie sichtbar
CLUB_GATE_DEG = 35.0      # Bild-Linien, die weiter als das von der Arm-Schätzung abweichen, sind Ausreißer


def _wrap(a: np.ndarray) -> np.ndarray:
    return (a + np.pi) % (2 * np.pi) - np.pi


def fuse_club(track, raw_club: np.ndarray, club_src: np.ndarray, body_px: float, handedness: str,
              perspective: str) -> np.ndarray:
    """Ruhiger Schläger für jedes Frame aus geglätteter Pose + Bildbeobachtungen.

    * Grundlage ist die Arm-Schätzung aus der *geglätteten* Pose – sie liefert die schnelle Bewegung
      (im Abschwung über 1000 °/s) ohne Rauschen.
    * Erkannte Schaft-Linien (Hough) korrigieren nur den **Versatz** zur Schätzung. Dieser Versatz
      ändert sich langsam und wird mit dem Kalman-RTS-Glätter geglättet; Ausreißer (> 35°) fliegen raus.
    * So springt der Schläger nicht mehr zwischen „geschätzt“ und „erkannt“ hin und her.
    Rückgabe (F, 4): grip_x, grip_y, head_x, head_y (normiert), NaN ohne Pose.
    """
    from ..smoothing import rts_smooth
    F_ = track.F
    W, H = track.meta.width, track.meta.height
    out = np.full((F_, 4), np.nan, np.float32)
    hands = track.hands_px()
    lm_all = track.lm[:, :, :2] * np.array([W, H])
    theta_h = np.full(F_, np.nan)
    grip = np.full((F_, 2), np.nan)
    for f in range(F_):
        if np.isnan(hands[f]).any():
            continue
        res = heuristic_club(lm_all[f], hands[f], body_px, handedness, perspective)
        if res is None:
            continue
        g, h = res
        grip[f] = g
        theta_h[f] = math.atan2(h[1] - g[1], h[0] - g[0])
    ok = np.isfinite(theta_h)
    if ok.sum() < 2:
        return out
    # Bildbeobachtungen → Versatz zur Schätzung
    z = np.where(ok, 0.0, np.nan)                     # schwacher Prior: Versatz 0
    r = np.full(F_, CLUB_R_PRIOR)
    if raw_club is not None:
        img = (club_src == 2) & ok & np.isfinite(raw_club).all(axis=1)
        v = (raw_club[:, 2:4] - raw_club[:, 0:2]) * np.array([W, H])
        th_img = np.arctan2(v[:, 1], v[:, 0])
        delta = _wrap(th_img - theta_h)
        use = img & (np.abs(np.degrees(delta)) <= CLUB_GATE_DEG)
        z[use] = delta[use]
        r[use] = CLUB_R_IMAGE
    fps = track.meta.fps
    d = rts_smooth(z[:, None], r[:, None], np.array([CLUB_Q]), 1.0 / fps, max_gap=int(0.5 * fps), gate=3.0)[:, 0]
    d = np.where(np.isfinite(d), d, 0.0)
    th = theta_h + d
    L = CLUB_LEN_FRACTION * body_px
    head = grip + np.stack([np.cos(th), np.sin(th)], axis=1) * L
    out[ok, 0] = grip[ok, 0] / W
    out[ok, 1] = grip[ok, 1] / H
    out[ok, 2] = head[ok, 0] / W
    out[ok, 3] = head[ok, 1] / H
    return out


MOTION_DIFF = 12        # Grauwert-Änderung, ab der ein Pixel als "bewegt" gilt
MOTION_SHARE = 0.05     # Anteil bewegter Pixel im Ausschnitt um den Schlägerkopf
MOTION_MIN_RUN = 4      # so viele Frames in Folge = echte Bewegung


def takeaway_from_image(frames, head: np.ndarray, r: int, lo: int, rise: int, fps: float) -> int | None:
    """Start des Rückschwungs aus der Bildbewegung am Schlägerkopf (Ansprechposition).

    Die Hände bewegen sich am Anfang kaum (bei Down-the-Line vor allem in die Bildtiefe), der
    Schlägerkopf dagegen sofort. Gemessen wird der Anteil bewegter Pixel (Frame-Differenz) in einem
    kleinen Ausschnitt um den Kopf, abzüglich eines Kontroll-Ausschnitts daneben (Kamerawackeln).
    ``frames``: Iterator (index, BGR) von ``lo`` bis ``rise``. Rückgabe: Frame oder None.
    """
    def crop(img, c):
        h, w = img.shape[:2]
        x, y = int(round(c[0])), int(round(c[1]))
        if x - r < 0 or y - r < 0 or x + r > w or y + r > h:
            return None
        g = cv2.cvtColor(img[y - r: y + r, x - r: x + r], cv2.COLOR_BGR2GRAY)
        return cv2.GaussianBlur(g, (5, 5), 0).astype(np.int16)

    ctrl = head + np.array([3.0 * r, 0.0])
    prev = prev_c = None
    motion: dict[int, float] = {}
    for i, img in frames:
        cur, cur_c = crop(img, head), crop(img, ctrl)
        if cur is None:
            return None
        if prev is not None:
            m = float((np.abs(cur - prev) > MOTION_DIFF).mean())
            mc = float((np.abs(cur_c - prev_c) > MOTION_DIFF).mean()) if cur_c is not None and prev_c is not None else 0.0
            motion[i] = max(0.0, m - mc)
        prev, prev_c = cur, cur_c
    if not motion:
        return None
    idx = sorted(motion)
    moving = [motion[i] >= MOTION_SHARE for i in idx]
    # Bewegungs-Abschnitte (Lücken ≤ 2 Frames überbrücken)
    runs, start, last = [], None, None
    for i, mv in zip(idx, moving):
        if mv:
            if start is None or i - last > 3:
                if start is not None:
                    runs.append((start, last))
                start = i
            last = i
    if start is not None:
        runs.append((start, last))
    runs = [(a, b) for a, b in runs if b - a + 1 >= MOTION_MIN_RUN]
    # letzter Abschnitt, der kurz vor dem Anheben der Hände endet bzw. es überlappt (kein Waggle davor)
    cand = [(a, b) for a, b in runs if b >= rise - int(0.4 * fps) and a <= rise]
    if not cand:
        return None
    return int(cand[-1][0])


# ---------------------------------------------------------------------------
# Schaft-Tracking: Kandidaten im Bild + zeitliche Optimierung + Glättung
# ---------------------------------------------------------------------------
FOREARM_EXCL_DEG = 20.0   # Linien in Richtung Ellbogen sind Unterarm-Kanten, kein Schaft
CLUB_KALMAN_GAP_S = 0.1   # kurze Lücken: Kalman-Glätter (Bewegungsmodell) überbrückt
CLUB_MAX_GAP_S = 0.45     # längere verdeckte Abschnitte (Top hinter dem Kopf): geradlinig interpoliert
CLUB_MIN_OBS_SHARE = 0.12  # darunter: Fallback auf die Arm-Schätzung (fuse_club)
# Geglättet wird der Schlägerkopf relativ zum Griff als 2D-Vektor (Einheit: Schlägerlänge L), nicht der
# Winkel: zeigt der Schaft auf die Kamera zu oder von ihr weg (Ende Rückschwung, Top bei Down-the-Line),
# wird er im Bild nur kürzer – ein Winkel-Filter würde ihn dann falsch herum durchdrehen.
SHAFT_Q = 3.0e5           # Ruck-Spektraldichte (L²/s⁵) – Schlägerkopf im Abschwung ~40 L/s
SHAFT_R = 0.06            # Messrauschen des Kopf-Endpunkts (L)
LINE_CONTRAST_MIN = 15.0  # Grauwert-Abstand Mitte↔beide Seiten, ab dem eine Linie sicher als „schmal“ gilt


def shaft_candidates(frame_bgr: np.ndarray, grip: np.ndarray, L: float, elbows: list[np.ndarray],
                     max_n: int = 6) -> list[tuple[float, float, float, float, float]]:
    """Mögliche Schaftlinien durch den Griff.

    Rückgabe: Liste (Winkel rad, sichtbare Länge px, Segmentlänge px, Abstand zum Griff px, Linien-Kontrast).
    Linien-Kontrast > 0: schmale Linie, die sich auf *beiden* Seiten vom Hintergrund abhebt (wie ein Schaft);
    ≈ 0 oder negativ: Hell/Dunkel-Kante (Horizont, Fairway-Streifen, Hemdkante).

    Anders als ``refine_club_from_image`` wird in *allen* Richtungen gesucht – die Arm-Schätzung kennt
    den gehaltenen Handgelenkwinkel im Abschwung nicht. Die Auswahl übernimmt ``select_shaft``.
    """
    if np.isnan(grip).any() or L < 20:
        return []
    h, w = frame_bgr.shape[:2]
    r = int(L * 1.25)
    x0, y0 = int(max(0, grip[0] - r)), int(max(0, grip[1] - r))
    x1, y1 = int(min(w, grip[0] + r)), int(min(h, grip[1] + r))
    if x1 - x0 < 20 or y1 - y0 < 20:
        return []
    gray = cv2.cvtColor(frame_bgr[y0:y1, x0:x1], cv2.COLOR_BGR2GRAY)
    edges = cv2.Canny(cv2.GaussianBlur(gray, (3, 3), 0), 50, 150)
    lines = cv2.HoughLinesP(edges, 1, np.pi / 180, threshold=25, minLineLength=int(0.18 * L), maxLineGap=6)
    if lines is None:
        return []
    g = grip - np.array([x0, y0])
    el_ang = [math.atan2(e[1] - grip[1], e[0] - grip[0]) for e in elbows if not np.isnan(e).any()]
    raw = []
    for x_a, y_a, x_b, y_b in np.asarray(lines).reshape(-1, 4):
        p, q = np.array([x_a, y_a], float), np.array([x_b, y_b], float)
        da, db = np.linalg.norm(p - g), np.linalg.norm(q - g)
        near, far = (p, q) if da < db else (q, p)
        seg = far - near
        sl = float(np.linalg.norm(seg))
        if sl < 1:
            continue
        d = seg / sl
        gn = g - near
        perp = abs(d[0] * gn[1] - d[1] * gn[0])
        if perp > 0.12 * L or min(da, db) > 0.45 * L or max(da, db) < 0.3 * L:
            continue
        u = far - g
        th = math.atan2(u[1], u[0])
        if any(abs(math.degrees((th - ea + math.pi) % (2 * math.pi) - math.pi)) < FOREARM_EXCL_DEG for ea in el_ang):
            continue
        raw.append([th, float(np.linalg.norm(u)), sl, perp, _line_contrast(gray, near, far)])
    # Duplikate (gleiche Richtung) zusammenfassen
    raw.sort(key=lambda c: -c[2])
    out: list[list[float]] = []
    for c in raw:
        for o in out:
            if abs(math.degrees((c[0] - o[0] + math.pi) % (2 * math.pi) - math.pi)) < 6:
                o[1] = max(o[1], c[1])
                o[2] += c[2]
                o[3] = min(o[3], c[3])
                o[4] = max(o[4], c[4])
                break
        else:
            out.append(list(c))
    return [tuple(c) for c in out[:max_n]]


def _line_contrast(gray: np.ndarray, a: np.ndarray, b: np.ndarray, off: float = 4.0, n: int = 12) -> float:
    """Wie stark hebt sich das Segment a–b als *Linie* ab (Grauwerte)?

    Vergleicht die Mitte mit beiden Seiten (± ``off`` px senkrecht): bei einer Linie sind beide Seiten
    gleich viel heller (oder dunkler) als die Mitte, bei einer Kante ist eine Seite heller, die andere dunkler.
    """
    d = b - a
    ln = float(np.linalg.norm(d))
    if ln < 1:
        return 0.0
    nrm = np.array([-d[1], d[0]]) / ln
    h, w = gray.shape[:2]
    ts = np.linspace(0.1, 0.9, n)
    pts = a[None] + ts[:, None] * d[None]

    def sample(pp):
        x = np.clip(np.round(pp[:, 0]).astype(int), 0, w - 1)
        y = np.clip(np.round(pp[:, 1]).astype(int), 0, h - 1)
        return gray[y, x].astype(float)
    c, l, r = sample(pts), sample(pts + off * nrm), sample(pts - off * nrm)
    dark = np.minimum(l - c, r - c)       # dunkle Linie auf hellerem Grund
    bright = np.minimum(c - l, c - r)     # helle Linie auf dunklerem Grund
    return float(np.median(np.maximum(dark, bright)))


def select_shaft(frames: list[int], cands: dict[int, list], vec_h: np.ndarray, hand_step: np.ndarray,
                 L: float, max_skip: int = 24) -> dict[int, np.ndarray]:
    """Zeitlich stimmigste Folge von Schaftlinien (dynamische Programmierung mit Lücken).

    Gesucht ist eine Kette von Kandidatenlinien über die Frames; Frames ohne gewählte Linie ("Schaft nicht
    sichtbar") kosten je ``NONE_COST``. Die Bewegung wird über Lücken hinweg geprüft: von der letzten
    gewählten Linie zur nächsten darf der Schlägerkopf nur so weit springen, wie es Handgeschwindigkeit
    und Lückenlänge erlauben. Kosten je Linie: kurz, nicht genau durch den Griff oder länger als der
    Schläger = teuer (Horizont, Fairway-Kanten, Arme), große Abweichung von der Arm-Schätzung leicht teurer.
    ``vec_h``: (F, 2) Kopf-Vektor der Arm-Schätzung (Einheit L), ``hand_step``: (F,) Handweg je Frame (L).
    Rückgabe {frame: Kopf-Vektor (Einheit L)} für Frames mit gewähltem Schaft.
    """
    NONE_COST = 1.0
    n = len(frames)
    if not n:
        return {}
    nodes: list[list[tuple[np.ndarray, float]]] = []
    for f in frames:
        lst = []
        for th, ext, sl, perp, con in cands.get(f, []):
            v = np.array([math.cos(th), math.sin(th)]) * min(1.1, ext / L)
            dh = 0.0 if not np.isfinite(vec_h[f]).all() else float(np.linalg.norm(v - vec_h[f]))
            u = (1.6 - min(2.0, sl / (0.5 * L)) + 0.4 * perp / (0.12 * L) + 0.1 * dh ** 2
                 + (1.0 if ext > 1.15 * L else 0.0)
                 + 0.8 * min(1.0, max(0.0, (LINE_CONTRAST_MIN - con) / LINE_CONTRAST_MIN))
                 - 0.3 * min(1.0, max(0.0, con) / (4 * LINE_CONTRAST_MIN)))
            lst.append((v, u))
        nodes.append(lst)
    step = np.where(np.isfinite(hand_step), hand_step, 0.0)
    fidx = {f: k for k, f in enumerate(frames)}
    # best[k][i]: minimale Kosten einer Kette, die in Frame k mit Kandidat i endet
    best: list[np.ndarray] = []
    back: list[list[tuple[int, int] | None]] = []
    for k in range(n):
        bk = np.zeros(len(nodes[k]))
        bb: list[tuple[int, int] | None] = []
        for i, (v, u) in enumerate(nodes[k]):
            c0, arg = NONE_COST * k, None          # Kette beginnt hier
            for k2 in range(max(0, k - max_skip), k):
                gap = frames[k] - frames[k2]
                sig = (0.08 + 2.0 * float(step[frames[k2]: frames[k] + 1].max())) * gap
                for i2, (v2, _) in enumerate(nodes[k2]):
                    c = best[k2][i2] + NONE_COST * (k - k2 - 1) + min(6.0, (float(np.linalg.norm(v - v2)) / sig) ** 2)
                    if c < c0:
                        c0, arg = c, (k2, i2)
            bk[i] = c0 + u
            bb.append(arg)
        best.append(bk)
        back.append(bb)
    end_cost, end = NONE_COST * n, None            # Referenz: gar kein Schaft
    for k in range(n):
        for i in range(len(nodes[k])):
            c = best[k][i] + NONE_COST * (n - 1 - k)
            if c < end_cost:
                end_cost, end = c, (k, i)
    out: dict[int, np.ndarray] = {}
    while end is not None:
        k, i = end
        out[frames[k]] = nodes[k][i][0]
        end = back[k][i]
    del fidx
    return out


def heuristic_vectors(track, body_px: float, handedness: str, perspective: str,
                      windows: list[tuple[int, int]]) -> np.ndarray:
    """Kopf-Vektor (Einheit L) der Arm-Schätzung für alle Frames der Fenster (NaN sonst)."""
    W, H = track.meta.width, track.meta.height
    L = CLUB_LEN_FRACTION * body_px
    hands = track.hands_px()
    lm = track.lm[:, :, :2] * np.array([W, H])
    out = np.full((track.F, 2), np.nan)
    for a, b in windows:
        for f in range(a, min(b, track.F - 1) + 1):
            if np.isnan(hands[f]).any():
                continue
            res = heuristic_club(lm[f], hands[f], body_px, handedness, perspective)
            if res is not None:
                out[f] = (res[1] - res[0]) / L
    return out


def track_club(track, cands: dict[int, list], body_px: float, handedness: str, perspective: str,
               windows: list[tuple[int, int]]) -> tuple[np.ndarray | None, dict]:
    """Schläger aus Bild-Schaftlinien (gewählt per ``select_shaft``), geglättet mit dem Kalman-RTS-Glätter.

    * Zwischen Beobachtungen (Lücken bis ``CLUB_MAX_GAP_S``) wird physikalisch interpoliert, nie darüber
      hinaus extrapoliert.
    * Längere Abschnitte ohne sichtbaren Schaft: Arm-Schätzung plus ein Versatz, der von den Rändern her
      abklingt – kein Sprung beim Übergang.
    Rückgabe (club (F,4) normiert oder None = zu wenig Bildbeobachtungen, Info).
    """
    from ..smoothing import rts_smooth
    F_ = track.F
    fps = track.meta.fps
    W, H = track.meta.width, track.meta.height
    L = CLUB_LEN_FRACTION * body_px
    hands = track.hands_px()
    vec_h = heuristic_vectors(track, body_px, handedness, perspective, windows)
    hand_step = np.full(F_, np.nan)
    hand_step[1:] = np.linalg.norm(np.diff(hands, axis=0), axis=1) / L
    info = {"method": "Schaftlinien im Bild + zeitliche Optimierung + Kalman-Glättung (Kopf-Vektor)"}
    sel: dict[int, np.ndarray] = {}
    covered = 0
    for a, b in windows:
        fr = [f for f in sorted(cands) if a <= f <= b]
        covered += len(fr)
        sel.update(select_shaft(fr, cands, vec_h, hand_step, L))
    share = len(sel) / max(covered, 1)
    info["shaft_visible_share"] = round(share, 2)
    if share < CLUB_MIN_OBS_SHARE or len(sel) < 8:
        info["fallback"] = True
        return None, info
    obs_f = np.array(sorted(sel))
    z = np.full((F_, 2), np.nan)
    z[obs_f] = np.array([sel[f] for f in obs_f])
    r = np.full((F_, 2), SHAFT_R)
    short_gap = max(2, int(CLUB_KALMAN_GAP_S * fps))
    max_gap = int(CLUB_MAX_GAP_S * fps)
    # Ausreißer hat die zeitliche Optimierung schon entfernt -> kein zusätzliches Gating
    sm = rts_smooth(z, r, np.array([SHAFT_Q, SHAFT_Q]), 1.0 / fps, max_gap=short_gap, gate=np.inf)
    inside = np.zeros(F_, bool)
    inside[obs_f] = True
    for a, b in zip(obs_f[:-1], obs_f[1:]):
        if b - a <= short_gap:
            inside[a: b + 1] = True
    vec = np.where(inside[:, None], sm, np.nan)
    # Längere verdeckte Abschnitte *zwischen* zwei Beobachtungen (Schaft zeigt auf die Kamera zu oder
    # hinter den Kopf): geradlinig zwischen den Kopf-Vektoren an beiden Rändern. Das bildet die
    # Verkürzung ab, statt die Rückschwung-Geschwindigkeit weiterzurechnen (Kalman würde überschießen).
    for e0, e1 in zip(obs_f[:-1], obs_f[1:]):
        if short_gap < e1 - e0 <= max_gap and np.isfinite(vec[[e0, e1]]).all():
            t = ((np.arange(e0 + 1, e1) - e0) / (e1 - e0))[:, None]
            vec[e0 + 1: e1] = (1 - t) * vec[e0] + t * vec[e1]
    vec = _blend_into_heuristic(vec, vec_h, windows, tau=0.1 * fps)
    club = np.full((F_, 4), np.nan, np.float32)
    ok = np.isfinite(vec).all(axis=1) & np.isfinite(hands).all(axis=1)
    head = hands + vec * L
    club[ok, 0] = hands[ok, 0] / W
    club[ok, 1] = hands[ok, 1] / H
    club[ok, 2] = head[ok, 0] / W
    club[ok, 3] = head[ok, 1] / H
    info["fallback"] = False
    return club, info


def _blend_into_heuristic(vec: np.ndarray, vec_h: np.ndarray, windows: list[tuple[int, int]],
                          tau: float) -> np.ndarray:
    """Lücken ohne Bild-Schaft füllen: Arm-Schätzung + Versatz, der von den Lückenrändern her abklingt."""
    vec = vec.copy()
    have = np.isfinite(vec).all(axis=1)
    for a, b in windows:
        f = a
        while f <= b:
            if have[f]:
                f += 1
                continue
            g = f
            while g <= b and not have[g]:
                g += 1
            edges = [e for e in (f - 1, g) if a <= e <= b and have[e] and np.isfinite(vec_h[e]).all()]
            for k in range(f, g):
                if not np.isfinite(vec_h[k]).all():
                    continue
                off, wsum = np.zeros(2), 0.0
                for e in edges:
                    dist = abs(k - e)
                    w = 1.0 / dist
                    off += w * (vec[e] - vec_h[e]) * math.exp(-dist / max(tau, 1.0))
                    wsum += w
                vec[k] = vec_h[k] + (off / wsum if wsum else 0.0)
            f = g
    return vec
