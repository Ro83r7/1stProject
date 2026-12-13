"""Kalibrierung: Spielergröße (cm) → Pixel-Maßstab.

Methode (MVP): Beinlänge Hüfte→Knie→Knöchel im Bild ist relativ unabhängig von der
Vorbeuge des Oberkörpers. Anthropometrisch (Winter, *Biomechanics and Motor
Control of Human Movement*): Oberschenkel ≈ 0,245·H, Unterschenkel ≈ 0,246·H.
→ Körperhöhe_px ≈ Beinlänge_px / 0,491.  Phase 2: Referenzobjekt (Ball/Schläger)
oder Mehrkamera-Triangulation für echte metrische Genauigkeit.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass

import numpy as np

from ..core.units import cm_to_feet_inches, cm_to_inch
from .track import PoseTrack

LEG_FRACTION = 0.491


@dataclass
class Calibration:
    height_cm: float
    height_in: float
    height_ft: str
    body_height_px: float
    px_per_cm: float
    method: str
    reliable: bool

    def to_dict(self) -> dict:
        return asdict(self)

    def cm(self, px: float) -> float:
        return px / self.px_per_cm if self.px_per_cm > 0 else float("nan")


def calibrate(track: PoseTrack, height_cm: float, frames: np.ndarray | None = None) -> Calibration:
    legs = track.leg_len_px()
    if frames is not None and len(frames):
        legs = legs[frames]
    legs = legs[~np.isnan(legs)]
    if len(legs) >= 3:
        body_px = float(np.percentile(legs, 75)) / LEG_FRACTION
        method, reliable = "Beinlänge (Hüfte–Knie–Knöchel) ÷ 0,491", True
    else:
        body_px = 0.8 * track.meta.height
        method, reliable = "Fallback: 80 % der Bildhöhe (Beine nicht sichtbar)", False
    return Calibration(height_cm=height_cm, height_in=round(cm_to_inch(height_cm), 1),
                       height_ft=cm_to_feet_inches(height_cm), body_height_px=round(body_px, 1),
                       px_per_cm=round(body_px / height_cm, 4), method=method, reliable=reliable)
