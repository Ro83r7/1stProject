"""Kamerabewegung aus dem Hintergrund messen (Handy in der Hand, Mitschwenken).

Je Schwung-Fenster werden Bildpunkte neben der Person verfolgt. Daraus entsteht für jeden Frame eine Abbildung
„Pixel in diesem Bild → Pixel im ersten Bild des Fensters“. Ohne sie zählt ein Kameraschwenk als Kopfbewegung.
"""
from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np

from .track import PoseTrack
from .video_io import iter_range

WORK_W = 540            # Rechenbreite; Punkte werden darin auf Bruchteile eines Pixels verfolgt
MIN_POINTS = 40
MIN_INLIERS = 0.35
MIN_SHIFT = 0.006       # Körperhöhen (≈ 1 cm): weniger ist Messrauschen, dann bleibt alles wie mit Stativ
IDENTITY = np.array([[1.0, 0, 0], [0, 1.0, 0]])


def _compose(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """a nach b."""
    h = np.array([[0, 0, 1.0]])
    return (np.vstack([a, h]) @ np.vstack([b, h]))[:2]


def _mask(shape: tuple[int, int], pts: np.ndarray, pad: float) -> np.ndarray:
    m = np.full(shape, 255, np.uint8)
    p = pts[np.isfinite(pts).all(axis=1)]
    if len(p):
        x0, y0 = np.maximum(p.min(axis=0) - pad, 0).astype(int)
        x1, y1 = (p.max(axis=0) + pad).astype(int)
        m[y0: y1 + 1, x0: x1 + 1] = 0
    return m


def camera_motion(proxy: Path, track: PoseTrack, wins: list[tuple[int, int]], body_px: float) -> tuple[np.ndarray | None, dict]:
    """→ (cam (F,2,3) in Videopixeln | None = Kamera steht still oder nicht messbar, Info)."""
    F, W, H = track.F, track.meta.width, track.meta.height
    k = min(1.0, WORK_W / W)
    cam = np.repeat(IDENTITY[None], F, axis=0)
    size = np.array([W, H])
    lost = total = 0
    shift = 0.0
    last = IDENTITY
    for a, b in wins:
        first = last
        key = prev = pts0 = pts = None
        m_key = IDENTITY                               # Schlüsselbild → Fensteranfang
        m = IDENTITY
        done = a - 1
        for f, fr in iter_range(proxy, a, b):
            g = cv2.cvtColor(fr, cv2.COLOR_BGR2GRAY)
            g = cv2.resize(g, (int(round(W * k)), int(round(H * k))), interpolation=cv2.INTER_AREA) if k < 1 else g
            lm = track.lm[f, :, :2] * size * k
            if key is not None and pts is not None:
                total += 1
                q, st, _ = cv2.calcOpticalFlowPyrLK(prev, g, pts, None, winSize=(21, 21), maxLevel=3)
                ok = st[:, 0] == 1
                pts0, pts = pts0[ok], q[ok]
                A = inl = None
                if len(pts) >= MIN_POINTS:
                    A, inl = cv2.estimateAffinePartial2D(pts, pts0, method=cv2.RANSAC, ransacReprojThreshold=1.5)
                if A is None or inl.mean() < MIN_INLIERS:
                    lost += 1                          # nicht messbar: letzte Lage behalten, neu ansetzen
                    key = None
                else:
                    m = _compose(m_key, A)
            prev = g
            if key is None or len(pts) < 120 or f - key >= 20:      # neues Schlüsselbild, bevor zu viele Punkte fehlen
                key, m_key = f, m
                pts0 = cv2.goodFeaturesToTrack(g, 500, 0.005, 8, mask=_mask(g.shape, lm, 0.12 * body_px * k))
                pts = pts0
                if pts is None or len(pts) < MIN_POINTS:
                    key = pts = None
            full = m.copy()
            full[:, 2] /= k
            cam[f] = _compose(first, full)
            done = f
            c = np.array([W / 2, H / 2, 1.0])
            shift = max(shift, float(np.linalg.norm(full @ c - c[:2])))
        last = cam[done] if done >= a else first
        cam[done + 1:] = last                          # nach dem Fenster gilt die letzte Lage weiter
    bad = lost / max(total, 1)
    info = {"shift_px": round(shift, 1), "lost_share": round(bad, 3), "measured": bool(total and bad < 0.1)}
    info["moved"] = info["measured"] and shift > MIN_SHIFT * body_px
    return (cam if info["moved"] else None), info
