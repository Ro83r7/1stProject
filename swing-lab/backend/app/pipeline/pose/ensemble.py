"""Mehrere Pose-Durchläufe zu einer Messung mit bekannter Unsicherheit zusammenführen.

Ein einzelner Durchlauf meldet auch dann „sicher sichtbar“, wenn er die Hand auf den falschen Arm setzt. Erst
der Vergleich unabhängiger Durchläufe zeigt, wo die Pose wackelt: Dort ist die Streuung groß, und der
Glätter vertraut dem Bild weniger und der Bewegung mehr.
"""
from __future__ import annotations

import numpy as np

from .base import PoseSample

_CHAINS = [([11, 13, 15, 17, 19, 21], [12, 14, 16, 18, 20, 22]), ([23, 25, 27, 29, 31], [24, 26, 28, 30, 32])]


def _align_sides(s: PoseSample, ref: PoseSample, aspect: float) -> PoseSample:
    """Links/rechts eines Durchlaufs an den Referenz-Durchlauf angleichen (je Gliederkette)."""
    lm, world = s.lm.copy(), s.world.copy()
    k = np.array([aspect, 1.0])
    for left, right in _CHAINS:
        a, b = lm[:, :2] * k, ref.lm[:, :2] * k
        same = np.linalg.norm(a[left] - b[left], axis=1).sum() + np.linalg.norm(a[right] - b[right], axis=1).sum()
        swap = np.linalg.norm(a[left] - b[right], axis=1).sum() + np.linalg.norm(a[right] - b[left], axis=1).sum()
        if swap < 0.6 * same:
            for arr in (lm, world):
                arr[left + right] = arr[right + left]
    return PoseSample(lm, world)


def merge(samples: list[PoseSample | None], aspect: float) -> PoseSample | None:
    """Geometrischer Median je Gelenk (ein Ausreißer zieht das Ergebnis nicht mit) + Streuung.

    ``aspect`` = Bildbreite / Bildhöhe. ``spread`` ist in Einheiten der Bildhöhe.
    """
    got = [s for s in samples if s is not None]
    if not got:
        return None
    if len(got) == 1:
        return got[0]
    got = [got[0]] + [_align_sides(s, got[0], aspect) for s in got[1:]]
    P = np.stack([s.lm for s in got]).astype(float)       # (K, 33, 4)
    Wd = np.stack([s.world for s in got]).astype(float)
    xy = P[..., :2] * np.array([aspect, 1.0])
    c = np.median(xy, axis=0)
    for _ in range(10):
        w = 1.0 / np.maximum(np.linalg.norm(xy - c, axis=2), 1e-3)
        w /= w.sum(axis=0)
        c = (xy * w[..., None]).sum(axis=0)
    spread = np.sqrt((np.linalg.norm(xy - c, axis=2) ** 2).mean(axis=0))
    lm = (P * w[..., None]).sum(axis=0)
    world = (Wd * w[..., None]).sum(axis=0)
    return PoseSample(lm.astype(np.float32), world.astype(np.float32), spread.astype(np.float32))
