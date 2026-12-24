"""Kontroll-Standbilder mit eingezeichneten Linien (Review-Schritt, PDF-Report)."""
from __future__ import annotations

import cv2
import numpy as np

from ..track import PoseTrack
from .overlay import View, draw_overlay, label_box


def render_still(frame_bgr: np.ndarray, track: PoseTrack, f: int, seg_events: dict | None, px_per_cm: float,
                 ball: dict | None, accent_bgr, label: str | None = None, target_h: int = 900,
                 crop: tuple[float, float, float, float] | None = None, plane: bool = False,
                 phase_paths: bool = False) -> np.ndarray:
    img = frame_bgr
    ox = oy = 0.0
    if crop:
        x0, y0, x1, y1 = (int(round(v)) for v in crop)
        img = img[y0:y1, x0:x1]
        ox, oy = x0, y0
    s = target_h / img.shape[0]
    img = cv2.resize(img, (int(img.shape[1] * s), target_h), interpolation=cv2.INTER_AREA if s < 1 else cv2.INTER_CUBIC)
    draw_overlay(img, track, f, View(ox=ox, oy=oy, scale=s), accent_bgr, seg_events, ball, px_per_cm,
                 line_scale=max(1.0, target_h / 700), plane=plane, phase_paths=phase_paths)
    if label:
        label_box(img, (14, 14), label, size=max(18, target_h // 34))
    return img


def to_jpeg(img: np.ndarray, quality: int = 88) -> bytes:
    ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, quality])
    if not ok:
        raise RuntimeError("JPEG-Encoding fehlgeschlagen")
    return buf.tobytes()


def person_crop(track: PoseTrack, frames: range | list[int], aspect: float, margin: float = 0.18,
                include_club: bool = True, exact: bool = False) -> tuple[float, float, float, float]:
    """Auto-Framing: Ausschnitt um Spieler (+Schläger) über alle Frames, auf Seitenverhältnis w/h erweitert.

    ``exact``: alle Punkte müssen hinein (für wenige Einzelbilder), sonst werden Ausreißer ignoriert."""
    W, H = track.meta.width, track.meta.height
    idx = np.array(list(frames))
    pts = [track.lm[idx, :, :2].reshape(-1, 2)]
    if include_club and track.club is not None:
        pts.append(track.club[idx, 2:4])
    p = np.concatenate(pts)
    p = p[~np.isnan(p).any(axis=1)]
    if len(p) < 4:
        return 0.0, 0.0, float(W), float(H)
    p = p * np.array([W, H])
    lo, hi = (0, 100) if exact else (1, 99)
    x0, y0 = np.percentile(p, lo, axis=0)
    x1, y1 = np.percentile(p, hi, axis=0)
    w, h = x1 - x0, y1 - y0
    x0, x1 = x0 - w * margin, x1 + w * margin
    y0, y1 = y0 - h * margin, y1 + h * margin * 0.6
    w, h = x1 - x0, y1 - y0
    if w / h < aspect:
        nw = h * aspect
        cx = (x0 + x1) / 2
        x0, x1 = cx - nw / 2, cx + nw / 2
    else:
        nh = w / aspect
        cy = (y0 + y1) / 2
        y0, y1 = cy - nh / 2, cy + nh / 2
    # in Bildgrenzen schieben / ggf. begrenzen
    w, h = min(x1 - x0, W), min(y1 - y0, H)
    x0 = float(np.clip(x0, 0, W - w))
    y0 = float(np.clip(y0, 0, H - h))
    return x0, y0, x0 + w, y0 + h
