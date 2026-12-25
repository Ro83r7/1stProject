"""Positions-Poster: P1–P10 auf einen Blick (JPG, 5 × 2 Kacheln) – zum Teilen und Danebenlegen."""
from __future__ import annotations

import cv2
import numpy as np

from .text import draw_text_bgr, hex_to_bgr, hex_to_rgb

GAP, HEAD, FOOT, CAP = 14, 96, 54, 78


def positions_poster(tiles: list[tuple[str, dict, np.ndarray]], brand: str, accent: str, player: str,
                     cols: int = 5) -> np.ndarray:
    th, tw = tiles[0][2].shape[:2]
    rows = (len(tiles) + cols - 1) // cols
    W = cols * tw + (cols + 1) * GAP
    H = HEAD + rows * (th + CAP + GAP) + GAP + FOOT
    img = np.full((H, W, 3), 22, np.uint8)
    draw_text_bgr(img, (GAP + 6, 24), f"{player} – Schwung in Positionen", 46, (245, 245, 245), "bold")
    cv2.rectangle(img, (0, HEAD - 8), (W, HEAD - 3), hex_to_bgr(accent), -1)
    for i, (name, x, tile) in enumerate(tiles):
        cx, cy = GAP + (i % cols) * (tw + GAP), HEAD + GAP + (i // cols) * (th + CAP + GAP)
        img[cy: cy + th, cx: cx + tw] = tile[:th, :tw]
        tx = 74 if len(name) < 3 else 92
        draw_text_bgr(img, (cx + 4, cy + th + 6), name, 34, hex_to_rgb(accent), "bold")
        draw_text_bgr(img, (cx + tx, cy + th + 6), x["label"], 26, (240, 240, 240), "bold")
        draw_text_bgr(img, (cx + tx, cy + th + 38), x["part"] + (" · Schläger nicht erkannt" if x.get("club_hidden") else ""), 22, (165, 165, 165))
    draw_text_bgr(img, (W // 2, H - FOOT // 2), brand, 28, (200, 200, 200), "bold", anchor="mm")
    return img
