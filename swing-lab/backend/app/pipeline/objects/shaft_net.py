"""ShaftNet: eigenes kleines neuronales Netz für Schlägerkopf, Griff und Schaft.

Eingabe ist ein quadratischer Ausschnitt um die Hände (Kantenlänge ``2 * HALF_BODY`` Körperhöhen),
Ausgabe sind drei Wahrscheinlichkeitskarten (Kopf, Austritt des Schafts aus den Händen, Schaftlinie).
Das Netz läuft über OpenCV (``cv2.dnn``) auf der CPU – keine zusätzliche Abhängigkeit.
Training und Datenherkunft: ``tools/shaftnet/README.md``.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

MODEL_FILE = Path(__file__).resolve().with_name("shaftnet.onnx")
IN = 320            # Eingabegröße (px)
STRIDE = 4          # Karten sind 80 × 80
HALF_BODY = 0.80    # halbe Kantenlänge des Ausschnitts in Körperhöhen
TOP_K = 5
MIN_PEAK = 0.06
GRIP_REACH = 0.08   # übliche Abweichung Griff ↔ Hände der Pose (Körperhöhen)
HANDS_P = 0.12      # Sicherheit des Ersatz-Griffs „bei den Händen“


@dataclass
class ClubCandidate:
    """Ein Vorschlag je Frame, Koordinaten in Bildpixeln."""
    grip: np.ndarray
    head: np.ndarray
    p_head: float
    p_grip: float
    p_shaft: float   # mittlere Schaft-Wahrscheinlichkeit entlang der Linie Griff → Kopf

    @property
    def score(self) -> float:
        return float((self.p_head * max(self.p_shaft, 1e-3) * max(self.p_grip, 1e-3)) ** (1 / 3))


def _peaks(m: np.ndarray, k: int, min_p: float) -> list[tuple[np.ndarray, float]]:
    """Lokale Maxima mit Subpixel-Verfeinerung (Schwerpunkt im 3×3-Fenster), Koordinaten in Karten-Pixeln."""
    mx = cv2.dilate(m, np.ones((5, 5), np.uint8))
    ys, xs = np.where((m >= mx) & (m > min_p))
    order = np.argsort(-m[ys, xs])[:k]
    out = []
    for i in order:
        x, y = int(xs[i]), int(ys[i])
        x0, x1, y0, y1 = max(0, x - 1), min(m.shape[1], x + 2), max(0, y - 1), min(m.shape[0], y + 2)
        w = m[y0:y1, x0:x1] ** 2
        gy, gx = np.mgrid[y0:y1, x0:x1]
        out.append((np.array([(gx * w).sum(), (gy * w).sum()]) / w.sum(), float(m[y, x])))
    return out


class ShaftNet:
    def __init__(self, path: Path | str = MODEL_FILE) -> None:
        self.net = cv2.dnn.readNetFromONNX(str(path))

    @staticmethod
    def available() -> bool:
        return MODEL_FILE.exists()

    def _forward(self, crop_bgr: np.ndarray) -> np.ndarray:
        x = crop_bgr[..., ::-1].astype(np.float32).transpose(2, 0, 1)[None] / 127.5 - 1.0
        self.net.setInput(np.ascontiguousarray(x))
        return self.net.forward()[0].copy()

    def maps(self, frame_bgr: np.ndarray, center: np.ndarray, body_px: float,
             flip: bool = True) -> tuple[np.ndarray, float, np.ndarray]:
        """Karten (3, 80, 80), Maßstab (Eingabe-px je Bild-px) und Ursprung des Ausschnitts im Bild."""
        half = HALF_BODY * body_px
        sc = IN / (2 * half)
        org = np.asarray(center, float) - half
        x0, y0 = int(np.floor(org[0])), int(np.floor(org[1]))
        side = int(np.ceil(2 * half)) + 1
        H, W = frame_bgr.shape[:2]
        box = np.zeros((side, side, 3), np.uint8)
        xa, ya, xb, yb = max(0, x0), max(0, y0), min(W, x0 + side), min(H, y0 + side)
        if xb > xa and yb > ya:
            box[ya - y0: yb - y0, xa - x0: xb - x0] = frame_bgr[ya:yb, xa:xb]
        # INTER_AREA mittelt beim Verkleinern: der dünne Schaft geht nicht durch Aliasing verloren
        crop = cv2.resize(box, (IN, IN), interpolation=cv2.INTER_AREA if side > IN else cv2.INTER_LINEAR)
        org, sc = np.array([x0, y0], float), IN / side
        m = self._forward(crop)
        if flip:       # Mittel aus Original und Spiegelbild: stabiler, gleiche Güte für Links- und Rechtshänder
            m = 0.5 * (m + self._forward(crop[:, ::-1])[:, :, ::-1])
        return m, sc, org

    def detect(self, frame_bgr: np.ndarray, center: np.ndarray, body_px: float) -> list[ClubCandidate]:
        m, sc, org = self.maps(frame_bgr, center, body_px)
        heads, grips = _peaks(m[0], TOP_K, MIN_PEAK), _peaks(m[1], TOP_K, MIN_PEAK)

        def to_px(p):
            return (p + 0.5) * STRIDE / sc + org

        # Griff muss bei den Händen liegen: weit entfernte Griff-Treffer zählen kaum, und die Hände selbst sind
        # immer eine (schwache) Möglichkeit – sonst geht ein klar erkannter Kopf wegen eines falschen Griffs verloren.
        hands = (np.asarray(center, float) - org) * sc / STRIDE - 0.5
        reach = GRIP_REACH * body_px * sc / STRIDE
        grips = grips + [(hands, HANDS_P)]
        prior = [float(np.exp(-0.5 * (np.linalg.norm(gp - hands) / reach) ** 2)) for gp, _ in grips]

        out = []
        shaft = cv2.dilate(m[2], np.ones((3, 3), np.uint8))
        for hp, ph in heads:
            best, best_v = None, -1.0
            for (gp, pg), near in zip(grips, prior):
                n = max(4, int(np.linalg.norm(hp - gp)))
                t = np.linspace(0.05, 0.92, n)[:, None]
                q = np.round(gp + t * (hp - gp)).astype(int).clip(0, m.shape[1] - 1)
                ps = float(shaft[q[:, 1], q[:, 0]].mean())
                c = ClubCandidate(to_px(gp), to_px(hp), ph, pg, ps)
                if c.score * near > best_v:
                    best, best_v = c, c.score * near
            if best is not None:
                out.append(best)
        return sorted(out, key=lambda c: -c.score)
