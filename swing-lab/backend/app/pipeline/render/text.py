"""Schrift-Rendering mit Pillow (Umlaute, schöne Typografie) für Videos & Standbilder."""
from __future__ import annotations

from functools import lru_cache

import numpy as np
from PIL import Image, ImageDraw, ImageFont

_CANDIDATES = {
    "regular": [
        "/System/Library/Fonts/Supplemental/Arial.ttf",
        "/Library/Fonts/Arial.ttf",
        "/System/Library/Fonts/Helvetica.ttc",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/TTF/DejaVuSans.ttf",
        "C:/Windows/Fonts/arial.ttf",
    ],
    "bold": [
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
        "/Library/Fonts/Arial Bold.ttf",
        "/System/Library/Fonts/Helvetica.ttc",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/TTF/DejaVuSans-Bold.ttf",
        "C:/Windows/Fonts/arialbd.ttf",
    ],
}


@lru_cache(maxsize=64)
def font(size: int, weight: str = "regular") -> ImageFont.ImageFont:
    for path in _CANDIDATES.get(weight, _CANDIDATES["regular"]):
        try:
            return ImageFont.truetype(path, size, index=1 if (path.endswith(".ttc") and weight == "bold") else 0)
        except Exception:  # noqa: BLE001
            continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:  # Pillow < 10.1
        return ImageFont.load_default()


def hex_to_rgb(h: str) -> tuple[int, int, int]:
    h = h.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    try:
        return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    except ValueError:
        return 31, 181, 122


def hex_to_bgr(h: str) -> tuple[int, int, int]:
    r, g, b = hex_to_rgb(h)
    return b, g, r


def draw_text_bgr(img: np.ndarray, xy: tuple[int, int], text: str, size: int, color_rgb=(255, 255, 255),
                  weight: str = "regular", anchor: str = "la", shadow: bool = False) -> None:
    """Zeichnet Text direkt in ein BGR-Array (nur im benötigten Ausschnitt → schnell)."""
    f = font(size, weight)
    tmp = Image.new("L", (1, 1))
    bbox = ImageDraw.Draw(tmp).textbbox(xy, text, font=f, anchor=anchor)
    pad = 4
    x0, y0 = max(0, bbox[0] - pad), max(0, bbox[1] - pad)
    x1, y1 = min(img.shape[1], bbox[2] + pad), min(img.shape[0], bbox[3] + pad)
    if x1 <= x0 or y1 <= y0:
        return
    region = Image.fromarray(img[y0:y1, x0:x1, ::-1].copy())
    d = ImageDraw.Draw(region)
    pos = (xy[0] - x0, xy[1] - y0)
    if shadow:
        d.text((pos[0] + 2, pos[1] + 2), text, font=f, fill=(0, 0, 0), anchor=anchor)
    d.text(pos, text, font=f, fill=tuple(color_rgb), anchor=anchor)
    img[y0:y1, x0:x1] = np.asarray(region)[:, :, ::-1]


def text_width(text: str, size: int, weight: str = "regular") -> int:
    f = font(size, weight)
    b = ImageDraw.Draw(Image.new("L", (1, 1))).textbbox((0, 0), text, font=f)
    return b[2] - b[0]


def fit_size(text: str, max_width: int, size: int, weight: str = "regular", min_size: int = 16) -> int:
    """Größte Schriftgröße ≤ size, bei der der Text in max_width passt."""
    while size > min_size and text_width(text, size, weight) > max_width:
        size -= 2
    return size


def ellipsize(text: str, max_width: int, size: int, weight: str = "regular") -> str:
    if text_width(text, size, weight) <= max_width:
        return text
    while text and text_width(text + "…", size, weight) > max_width:
        text = text[:-1]
    return text.rstrip() + "…"


def wrap(text: str, max_width: int, size: int, weight: str = "regular", max_lines: int = 2) -> list[str]:
    words, lines, cur = text.split(), [], ""
    for w in words:
        t = (cur + " " + w).strip()
        if text_width(t, size, weight) <= max_width:
            cur = t
        else:
            if cur:
                lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        lines[-1] = ellipsize(lines[-1] + " …", max_width, size, weight)
    return lines
