"""Schläger- & Ball-Tracking (MVP: Heuristik + klassische Bildverarbeitung, mit Fallback).

Schläger
  1. Heuristik (immer verfügbar): Griff = Handmitte; Richtung = Führungsarm
     (Schulter→Hand), gedreht um ein phasenabhängiges Handgelenk-Abwinkeln
     (0° in Ansprechposition → 90° ab waagerechtem Arm). Länge ≈ 0,48 × Körpergröße.
  2. Bildbasiert (wenn erkennbar): Canny + Hough-Linien in der Nähe der Hände;
     ein Liniensegment, das vom Griff weg zeigt und zur Heuristik passt, ersetzt
     die geschätzte Richtung.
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


def smooth_club(club: np.ndarray, analyzed: np.ndarray, W: int, H: int, window: int = 5) -> None:
    """Zeitliche Median-Glättung des Schaftwinkels (entfernt Ausreißer der Linienerkennung), in-place."""
    idx = np.where(analyzed & ~np.isnan(club).any(axis=1))[0]
    if len(idx) < 3:
        return
    g = club[idx, 0:2] * np.array([W, H])
    h = club[idx, 2:4] * np.array([W, H])
    v = h - g
    ang = np.unwrap(np.arctan2(v[:, 1], v[:, 0]))
    length = np.linalg.norm(v, axis=1)
    k = window // 2
    ang_s = np.array([np.median(ang[max(0, i - k): i + k + 1]) for i in range(len(ang))])
    len_s = np.array([np.median(length[max(0, i - k): i + k + 1]) for i in range(len(length))])
    head = g + np.stack([np.cos(ang_s), np.sin(ang_s)], axis=1) * len_s[:, None]
    club[idx, 2] = head[:, 0] / W
    club[idx, 3] = head[:, 1] / H
