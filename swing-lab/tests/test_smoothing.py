"""Glättung & Plausibilitäts-Checks: Kalman-RTS, Knochenlängen, Seitentausch, Schaft-Auswahl."""
import math

import numpy as np

from app.pipeline.objects.club_ball import _line_contrast, select_shaft
from app.pipeline.smoothing import bone_outliers, fix_side_swaps, rts_smooth


def test_rts_reduces_noise_and_keeps_fast_motion():
    fps = 60.0
    t = np.arange(240) / fps
    truth = np.sin(2 * np.pi * 1.5 * t) * 2.0          # schnelle Bewegung (1,5 Hz, ±2)
    rng = np.random.default_rng(1)
    z = truth + rng.normal(0, 0.05, t.size)
    out = rts_smooth(z[:, None], np.full((t.size, 1), 0.05), np.array([4e4]), 1 / fps, max_gap=10)[:, 0]
    err_raw = np.sqrt(np.mean((z - truth) ** 2))
    err_out = np.sqrt(np.mean((out - truth) ** 2))
    assert err_out < 0.6 * err_raw
    # Zuckeln (2. Differenz) deutlich kleiner
    assert np.abs(np.diff(out, 2)).mean() < 0.4 * np.abs(np.diff(z, 2)).mean()


def test_rts_rejects_single_outlier_and_respects_gaps():
    z = np.zeros((60, 1))
    z[30] = 5.0                       # einzelner Ausreißer
    z[40:55] = np.nan                 # lange Lücke
    out = rts_smooth(z, np.full((60, 1), 0.05), np.array([1e3]), 1 / 60, max_gap=5)[:, 0]
    assert abs(out[30]) < 0.5
    assert np.isnan(out[47])          # Lücke > max_gap bleibt leer (nichts erfunden)


def test_bone_outlier_detects_jumping_wrist():
    F = 50
    lm = np.zeros((F, 33, 2))
    lm[:, 13] = [100, 100]            # Ellbogen
    lm[:, 15] = [100, 160]            # Handgelenk, Unterarm 60 px
    lm[25, 15] = [100, 300]           # Sprung: 200 px Unterarm
    bad = bone_outliers(lm, np.ones(F, bool))
    assert bad[25, 15] and bad[:, 15].sum() == 1


def test_side_swap_is_fixed():
    F = 10
    lm = np.zeros((F, 33, 4))
    world = np.zeros((F, 33, 3))
    lm[:, :, 0] = np.where(np.arange(33) % 2 == 1, 0.3, 0.7)   # linke Punkte (ungerade) links im Bild
    lm[:, 0, 0] = 0.5
    lm[5, 11:33, 0] = 1.0 - lm[5, 11:33, 0]                     # Frame 5: Seiten vertauscht
    lm[5, 1:11, 0] = 1.0 - lm[5, 1:11, 0]
    fixes = fix_side_swaps(lm, world, np.ones(F, bool), fps=60.0)
    assert fixes >= 1
    assert np.isclose(lm[5, 11, 0], 0.3) and np.isclose(lm[5, 12, 0], 0.7)


def test_line_contrast_separates_shaft_from_edge():
    img = np.full((100, 100), 200, np.uint8)
    img[:, 50:52] = 30                                          # dunkler Schaft
    edge = np.full((100, 100), 200, np.uint8)
    edge[:, 51:] = 60                                           # Hell/Dunkel-Kante (Horizont)
    a, b = np.array([50.5, 10.0]), np.array([50.5, 90.0])
    assert _line_contrast(img, a, b) > 50
    assert _line_contrast(edge, a, b) < 5


def test_select_shaft_prefers_consistent_track_over_background_line():
    L = 200.0
    frames = list(range(20))
    cands = {}
    for f in frames:
        th = math.radians(120 - 2 * f)                         # Schaft dreht langsam
        cands[f] = [(th, 0.9 * L, 0.9 * L, 2.0, 60.0)]
        if f % 3 == 0:                                         # lange Hintergrund-Kante (geringer Kontrast)
            cands[f].append((math.radians(-5), 1.2 * L, 1.4 * L, 3.0, 3.0))
    cands[10] = [(math.radians(-5), 1.0 * L, 1.0 * L, 3.0, 20.0)]   # Schaft verdeckt, nur Kante
    vec_h = np.full((20, 2), np.nan)
    sel = select_shaft(frames, cands, vec_h, np.full(20, 0.01), L)
    for f, v in sel.items():
        ang = math.degrees(math.atan2(v[1], v[0]))
        assert abs(ang - (120 - 2 * f)) < 1, (f, ang)
    assert 10 not in sel and len(sel) >= 18
