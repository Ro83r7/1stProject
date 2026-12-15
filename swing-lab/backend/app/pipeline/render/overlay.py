"""Overlays: Skelett, Gelenkpunkte, Wirbelsäulenlinie, Kopf-Referenz, Handpfad, Schläger, Ball."""
from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

from ..pose.base import JOINT_DOTS, SKELETON
from ..track import PoseTrack
from .text import draw_text_bgr

WHITE = (245, 245, 245)
YELLOW = (40, 210, 255)  # BGR
RED = (70, 70, 235)
GREEN = (110, 200, 60)


@dataclass
class View:
    """Abbildung Quellpixel → Zielpixel: dst = (src − origin) · scale + offset."""
    ox: float = 0.0
    oy: float = 0.0
    scale: float = 1.0
    dx: float = 0.0
    dy: float = 0.0

    def map(self, p: np.ndarray) -> np.ndarray:
        return (p - np.array([self.ox, self.oy])) * self.scale + np.array([self.dx, self.dy])


def _pt(p: np.ndarray) -> tuple[int, int] | None:
    if p is None or np.isnan(p).any():
        return None
    return int(round(p[0])), int(round(p[1]))


def _polyline(img, pts: np.ndarray, color, thickness, fade: bool = False):
    pts = pts[~np.isnan(pts).any(axis=1)]
    if len(pts) < 2:
        return
    if not fade:
        cv2.polylines(img, [pts.astype(np.int32)], False, color, thickness, cv2.LINE_AA)
        return
    n = len(pts)
    for i in range(1, n):
        a = 0.25 + 0.75 * i / n
        c = tuple(int(v * a) for v in color)
        cv2.line(img, _pt(pts[i - 1]), _pt(pts[i]), c, thickness, cv2.LINE_AA)


def club_arc(track: PoseTrack, a: int, b: int, sub: int = 4) -> np.ndarray:
    """Schlägerkopf-Pfad von Frame a bis b in Pixeln, zwischen den Frames als Bogen interpoliert.

    Der Schläger dreht sich um die Hände – eine gerade Linie zwischen zwei Kopfpositionen
    (Sehne) wirkt bei schnellem Abschwung eckig. Daher Griff linear, Winkel und Länge
    zwischen den Frames interpoliert (``sub`` Zwischenpunkte je Frame).
    """
    W, H = track.meta.width, track.meta.height
    c = track.club[a: b + 1].astype(np.float64) * np.array([W, H, W, H])
    if len(c) < 2:
        return c[:, 2:4]
    g, h = c[:, 0:2], c[:, 2:4]
    v = h - g
    th = np.arctan2(v[:, 1], v[:, 0])
    ln = np.linalg.norm(v, axis=1)
    pts = []
    for i in range(len(c) - 1):
        if np.isnan(c[i]).any() or np.isnan(c[i + 1]).any():
            pts.append(h[i])
            continue
        d = (th[i + 1] - th[i] + np.pi) % (2 * np.pi) - np.pi
        for k in range(sub):
            t = k / sub
            gg = g[i] + (g[i + 1] - g[i]) * t
            ang = th[i] + d * t
            L = ln[i] + (ln[i + 1] - ln[i]) * t
            pts.append(gg + L * np.array([np.cos(ang), np.sin(ang)]))
    pts.append(h[-1])
    return np.array(pts)


def draw_overlay(img: np.ndarray, track: PoseTrack, f: int, view: View, accent_bgr=(122, 181, 31),
                 seg_events: dict | None = None, ball: dict | None = None, px_per_cm: float | None = None,
                 head_tol_cm: float = 6.0, show_labels: bool = True, line_scale: float = 1.0) -> None:
    if f < 0 or f >= track.F:
        return
    t = max(1, int(round(2 * line_scale)))
    W, H = track.meta.width, track.meta.height
    lm = track.lm[f, :, :2] * np.array([W, H])
    if np.isnan(lm).all():
        return
    P = view.map(lm)
    hands_all = track.hands_px()

    start = seg_events["address"] if seg_events else max(0, f - int(track.meta.fps * 1.5))

    # Handpfad (Pfadkurve) und Schlägerkopf-Pfad
    if f > start:
        _polyline(img, view.map(hands_all[start: f + 1]), accent_bgr, t + 1, fade=True)
        if track.club is not None:
            _polyline(img, view.map(club_arc(track, start, f)), YELLOW, max(1, t - 1), fade=True)

    # Kopf-Referenzkreis (Position beim Ansprechen)
    if seg_events and px_per_cm:
        a = seg_events["address"]
        hp = (track.lm[a, 7, :2] + track.lm[a, 8, :2]) / 2 * np.array([W, H])
        cur = (track.lm[f, 7, :2] + track.lm[f, 8, :2]) / 2 * np.array([W, H])
        if not np.isnan(hp).any():
            r = head_tol_cm * px_per_cm * view.scale
            moved = np.linalg.norm(cur - hp) / px_per_cm if not np.isnan(cur).any() else 0
            col = GREEN if moved <= head_tol_cm else RED
            c = _pt(view.map(hp))
            cv2.circle(img, c, int(r), col, t, cv2.LINE_AA)
            cv2.drawMarker(img, c, col, cv2.MARKER_CROSS, int(r * 0.5), max(1, t - 1), cv2.LINE_AA)

    # Wirbelsäulenlinie + Senkrechte als Referenz
    hip_c, sh_c = (P[23] + P[24]) / 2, (P[11] + P[12]) / 2
    if not (np.isnan(hip_c).any() or np.isnan(sh_c).any()):
        ext = sh_c + (sh_c - hip_c) * 0.25
        cv2.line(img, _pt(hip_c), _pt(ext), YELLOW, t + 1, cv2.LINE_AA)
        L = np.linalg.norm(ext - hip_c)
        top = hip_c + np.array([0, -L])
        _dashed(img, hip_c, top, (200, 200, 200), max(1, t - 1))

    # Skelett
    for a, b in SKELETON:
        pa, pb = _pt(P[a]), _pt(P[b])
        if pa and pb:
            cv2.line(img, pa, pb, WHITE, t + 1, cv2.LINE_AA)
    # Schläger
    if track.club is not None and not np.isnan(track.club[f]).any():
        g = view.map(track.club[f, 0:2] * np.array([W, H]))
        hd = view.map(track.club[f, 2:4] * np.array([W, H]))
        cv2.line(img, _pt(g), _pt(hd), YELLOW, t + 1, cv2.LINE_AA)
        cv2.circle(img, _pt(hd), t + 3, YELLOW, -1, cv2.LINE_AA)
    # Gelenkpunkte
    for j in JOINT_DOTS:
        p = _pt(P[j])
        if p:
            cv2.circle(img, p, t + 3, accent_bgr, -1, cv2.LINE_AA)
            cv2.circle(img, p, t + 3, (20, 20, 20), 1, cv2.LINE_AA)
    # Ball
    if ball:
        c = _pt(view.map(np.array([ball["x"] * W, ball["y"] * H])))
        if c:
            cv2.circle(img, c, max(4, int(ball["r"] * W * view.scale) + 3), (255, 255, 255), t, cv2.LINE_AA)


def _dashed(img, a: np.ndarray, b: np.ndarray, color, thickness, dash: int = 10):
    d = b - a
    L = float(np.linalg.norm(d))
    if L < 1:
        return
    u = d / L
    for s in range(0, int(L), dash * 2):
        p0 = a + u * s
        p1 = a + u * min(L, s + dash)
        cv2.line(img, _pt(p0), _pt(p1), color, thickness, cv2.LINE_AA)


def label_box(img: np.ndarray, xy: tuple[int, int], text: str, size: int = 22, bg=(20, 20, 20),
              fg=(255, 255, 255)) -> None:
    from .text import text_width
    w = text_width(text, size, "bold") + 20
    x, y = xy
    overlay = img.copy()
    cv2.rectangle(overlay, (x, y), (x + w, y + size + 16), bg, -1)
    cv2.addWeighted(overlay, 0.75, img, 0.25, 0, dst=img)
    draw_text_bgr(img, (x + 10, y + 8), text, size, fg, "bold")
