"""P-Positionen P1–P10 (Standard-Sprache der Golflehrer) aus Pose und Schläger.

Alle Positionen sind über „waagerecht“ definiert. Waagerecht heißt im Bild: beide Enden gleich hoch. Das gilt
bei gerade gehaltener Kamera aus jeder Blickrichtung und braucht keine Tiefe – deshalb aus einer Kamera messbar.

P1 Ansprechen · P2 Schaft waagerecht (Rückschwung) · P3 Führungsarm waagerecht · P4 Top · P5 Führungsarm
waagerecht (Abschwung) · P6 Schaft waagerecht (Abschwung) · P7 Treffmoment · P8 Schaft waagerecht
(Durchschwung) · P9 Führungsarm waagerecht (Durchschwung) · P10 Finish.

Der Track muss in Rechtshänder-Norm sein (Führungsarm = links); Linkshänder werden vorher gespiegelt.
"""
from __future__ import annotations

import numpy as np

from ...pipeline.pose.base import L_SHOULDER, L_WRIST
from ...pipeline.track import PoseTrack
from ..base import Segment

LABELS = {
    "P1": "Ansprechen", "P2": "Schaft waagerecht", "P3": "Führungsarm waagerecht", "P4": "Top",
    "P5": "Führungsarm waagerecht", "P6": "Schaft waagerecht", "P7": "Treffmoment",
    "P8": "Schaft waagerecht", "P9": "Führungsarm waagerecht", "P10": "Finish",
}
PART = {"P1": "Start", "P2": "Rückschwung", "P3": "Rückschwung", "P4": "Rückschwung", "P5": "Abschwung",
        "P6": "Abschwung", "P7": "Abschwung", "P8": "Durchschwung", "P9": "Durchschwung", "P10": "Durchschwung"}
ORDER = list(LABELS)


def _crossing(y: np.ndarray, a: int, b: int, up: bool, last: bool = False) -> float | None:
    """Zeitpunkt (Bruchteil-Frame) des Nulldurchgangs von ``y`` in [a, b]; ``up``: von unten nach oben."""
    hits = []
    for f in range(max(a, 0), min(b, len(y) - 1)):
        y0, y1 = y[f], y[f + 1]
        if np.isfinite(y0) and np.isfinite(y1) and ((y0 < 0 <= y1) if up else (y0 >= 0 > y1)):
            hits.append(f + float(abs(y0) / max(abs(y1 - y0), 1e-9)))
    return (hits[-1] if last else hits[0]) if hits else None


def find(track: PoseTrack, seg: Segment) -> dict[str, dict]:
    """→ {"P1": {"frame", "t", "label", "part"}, …}; nicht sicher bestimmbare Positionen fehlen."""
    H = track.meta.height
    e = seg.events
    arm = (track.lm[:, L_SHOULDER, 1] - track.lm[:, L_WRIST, 1]) * H          # > 0: Hand über der Schulter
    shaft = np.full(track.F, np.nan)
    if track.club is not None and track.club_src is not None:
        seen = track.club_src >= 3                                            # gesehen oder kurz überbrückt, keine Arm-Schätzung
        shaft[seen] = ((track.club[:, 1] - track.club[:, 3]) * H)[seen]       # > 0: Kopf über dem Griff
    t: dict[str, float | None] = {
        "P1": e["address"], "P4": e["top"], "P7": seg.fine.get("impact", e["impact"]), "P10": e["finish"],
        "P3": _crossing(arm, e["takeaway"], e["top"], True, last=True),
        "P5": _crossing(arm, e["top"], e["impact"], False),
        "P2": _crossing(shaft, e["takeaway"], e["top"], True),
        "P6": _crossing(shaft, e["top"], e["impact"], False, last=True),
        "P8": _crossing(shaft, e["impact"], e["finish"], True),
        "P9": _crossing(arm, e["impact"], e["finish"], True),
    }
    out, prev = {}, -1.0
    for k in ORDER:
        v = t[k]
        if v is None or v < prev:       # Reihenfolge verletzt → lieber weglassen als falsch anzeigen
            continue
        prev = v
        out[k] = {"frame": int(round(v)), "t": round(v / track.meta.fps, 3), "label": LABELS[k], "part": PART[k]}
    return out


def shaft_elevation(track: PoseTrack, f: int, k: int = 1) -> float:
    """Winkel des Schafts zum Boden im Bild (0° = waagerecht, 90° = senkrecht), Median über ±k gesehene Frames."""
    if track.club is None:
        return float("nan")
    c = track.club * np.array([track.meta.width, track.meta.height] * 2)
    vals = [np.degrees(np.arctan2(abs(c[i, 3] - c[i, 1]), abs(c[i, 2] - c[i, 0])))
            for i in range(max(0, f - k), min(track.F, f + k + 1))
            if track.club_src[i] == 3 and np.isfinite(c[i]).all()]
    return float(np.median(vals)) if vals else float("nan")


def wrist_angle(track: PoseTrack, f: int) -> float:
    """Winkel zwischen Führungs-Unterarm und Schaft im Bild (180° = gestreckte Linie, 90° = voll gewinkelt)."""
    if track.club is None or track.club_src[f] != 3:
        return float("nan")
    k = np.array([track.meta.width, track.meta.height])
    arm = (track.lm[f, 13, :2] - track.lm[f, L_WRIST, :2]) * k
    sh = (track.club[f, 2:4] - track.club[f, :2]) * k
    c = float(arm @ sh / max(np.linalg.norm(arm) * np.linalg.norm(sh), 1e-9))
    return float(np.degrees(np.arccos(np.clip(c, -1, 1))))
