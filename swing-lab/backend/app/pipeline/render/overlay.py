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
BACK = (40, 210, 255)     # Schlägerkopf-Bahn Rückschwung (gelb)
DOWN = (60, 120, 255)     # Schlägerkopf-Bahn ab dem Top (orange)
PLANE = (235, 225, 160)   # Schaftebene vom Ansprechen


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


def club_path(track: PoseTrack, a: int, b: int, sub: int = 6) -> list[np.ndarray]:
    """Schlägerkopf-Bahn von Frame a bis b: je Frame-Schritt ein kleines Kurvenstück (sub+1, 2) in Pixeln.

    Catmull-Rom-Spline durch die gemessenen Kopfpositionen – bei schnellem Abschwung liegen sie weit
    auseinander, gerade Verbindungen sähen eckig aus. Koordinaten ohne Kamerabewegung (siehe ``PoseTrack.steady``). Wo der Schläger unbekannt ist, fehlt das Stück.
    """
    h = track.steady(track.club[:, 2:4].astype(np.float64) * np.array([track.meta.width, track.meta.height]))
    ok = np.isfinite(h).all(axis=1)
    t = np.linspace(0, 1, sub + 1)[:, None]
    out = []
    for i in range(a, b):
        if not (ok[i] and ok[i + 1]):
            out.append(np.empty((0, 2)))
            continue
        p1, p2 = h[i], h[i + 1]
        p0 = h[i - 1] if i > 0 and ok[i - 1] else 2 * p1 - p2
        p3 = h[i + 2] if i + 2 < len(h) and ok[i + 2] else 2 * p2 - p1
        out.append(0.5 * (2 * p1 + (p2 - p0) * t + (2 * p0 - 5 * p1 + 4 * p2 - p3) * t ** 2
                          + (3 * p1 - p0 - 3 * p2 + p3) * t ** 3))
    return out


def _draw_club_path(img: np.ndarray, track: PoseTrack, start: int, last: int, f: int, top: int | None, view: View,
                    thickness: int) -> None:
    """Rückschwung gelb, ab dem Top orange; kurz verdeckte, geschätzte Stücke gestrichelt."""
    dash, run = 5.0 * thickness, 0.0        # Strichlänge in Pixeln, läuft über Frame-Grenzen weiter
    for k, pts in enumerate(club_path(track, start, last)):
        if len(pts) == 0:
            continue
        i = start + k
        col = BACK if top is None or i < top else DOWN
        p = view.map(track.at_frame(pts, f))
        if track.club_src is None or 4 not in (track.club_src[i], track.club_src[i + 1]):
            cv2.polylines(img, [np.round(p * 8).astype(np.int32)], False, col, thickness, cv2.LINE_AA, 3)
            run = 0.0
            continue
        n = max(1, int(np.linalg.norm(np.diff(p, axis=0), axis=1).sum() / 2))      # Punkte alle ~2 px
        u = np.linspace(0, len(p) - 1, n + 1)
        q = np.stack([np.interp(u, np.arange(len(p)), p[:, d]) for d in (0, 1)], 1)
        for a, b in zip(q[:-1], q[1:]):
            if run % (2 * dash) < dash:
                cv2.line(img, _pt(a), _pt(b), col, thickness, cv2.LINE_AA)
            run += float(np.linalg.norm(b - a))


def _draw_plane(img: np.ndarray, track: PoseTrack, addr: int, f: int, view: View, thickness: int) -> None:
    """Schaftebene beim Ansprechen als feine Linie, nach oben verlängert (Blick Down-the-Line)."""
    c = track.club[max(0, addr - 3): addr + 2].astype(np.float64)
    c = c[np.isfinite(c).all(axis=1)]
    if not len(c):
        return
    c = np.median(c, axis=0) * np.array([track.meta.width, track.meta.height] * 2)
    grip, head = track.at_frame(track.steady(c.reshape(2, 2), addr), f)
    _dashed(img, view.map(head), view.map(head + (grip - head) * 2.6), PLANE, thickness, dash=14)


def draw_overlay(img: np.ndarray, track: PoseTrack, f: int, view: View, accent_bgr=(122, 181, 31),
                 seg_events: dict | None = None, ball: dict | None = None, px_per_cm: float | None = None,
                 head_tol_cm: tuple[float, float] = (6.0, 12.0), show_labels: bool = True, line_scale: float = 1.0,
                 plane: bool = False, phase_paths: bool = False) -> None:
    """``head_tol_cm``: bis dahin ist der Kopfkreis grün bzw. gelb (gleiche Grenzen wie die Ampel).
    ``phase_paths``: nur die Bahn des laufenden Schwung-Abschnitts zeigen (für Einzelbilder übersichtlicher)."""
    if f < 0 or f >= track.F:
        return
    t = max(1, int(round(2 * line_scale)))
    W, H = track.meta.width, track.meta.height
    lm = track.lm[f, :, :2] * np.array([W, H])
    if np.isnan(lm).all():
        return
    P = view.map(lm)
    hands_all = track.steady(track.hands_px())

    start = seg_events["address"] if seg_events else max(0, f - int(track.meta.fps * 1.5))

    # Handpfad (Pfadkurve) und Schlägerkopf-Pfad; nach dem Finish kommt nur noch das Absenken → Bahn endet dort
    last = min(f, max(seg_events["finish"], start)) if seg_events and "finish" in seg_events else f
    if phase_paths and seg_events:
        start = max([start] + [seg_events[k] for k in ("top", "impact") if seg_events[k] < f])
    if last > start:
        _polyline(img, view.map(track.at_frame(hands_all[start: last + 1], f)), accent_bgr, t + 1, fade=True)
        if track.club is not None:
            _draw_club_path(img, track, start, last, f, seg_events["top"] if seg_events else None, view, t)

    if plane and seg_events and track.club is not None and f >= seg_events["address"]:
        _draw_plane(img, track, seg_events["address"], f, view, max(1, t - 1))

    # Kopf-Referenzkreis (Position beim Ansprechen) bis zum Treffmoment – danach darf der Kopf mitgehen
    if seg_events and px_per_cm and f <= seg_events.get("impact", f):
        a = seg_events["address"]
        hp = (track.lm[a, 7, :2] + track.lm[a, 8, :2]) / 2 * np.array([W, H])
        hp = track.at_frame(track.steady(hp, a)[None], f)[0]      # derselbe Ort, auch wenn die Kamera schwenkt
        cur = (track.lm[f, 7, :2] + track.lm[f, 8, :2]) / 2 * np.array([W, H])
        if not np.isnan(hp).any():
            r = head_tol_cm[0] * px_per_cm * view.scale
            moved = np.linalg.norm(cur - hp) / px_per_cm if not np.isnan(cur).any() else 0
            col = GREEN if moved <= head_tol_cm[0] else YELLOW if moved <= head_tol_cm[1] else RED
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
        if track.club_src is not None and track.club_src[f] == 4:      # verdeckt → sichtbar als Schätzung
            _dashed(img, g, hd, YELLOW, t, dash=7)
            cv2.circle(img, _pt(hd), t + 3, YELLOW, max(1, t - 1), cv2.LINE_AA)
        else:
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
        at = np.array([ball["x"] * W, ball["y"] * H])
        if seg_events:
            at = track.at_frame(track.steady(at, seg_events["address"])[None], f)[0]
        c = _pt(view.map(at))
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
