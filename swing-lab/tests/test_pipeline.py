"""Pipeline-Tests mit dem MOCK-Golfer: Sollwerte sind bekannt → Messgenauigkeit prüfbar."""
import math

import numpy as np
import pytest

from app.core.units import cm_to_feet_inches, cm_to_inch
from app.pipeline.pose.base import VideoMeta
from app.pipeline.pose.mock_provider import MockProvider
from app.pipeline.track import PoseTrack, interpolate_nan
from app.pipeline.tracking import TrackingParams, calibration_from_info, run_tracking, segments_from_info
from app.pipeline.video_io import normalize
from app.services.evaluation import evaluate, label_for, rate
from app.sports.registry import get_sport


def test_units():
    assert cm_to_inch(254) == pytest.approx(100)
    assert cm_to_feet_inches(180) == "5'11\""


def test_interpolate_respects_max_gap():
    a = np.array([0.0, np.nan, 2.0, np.nan, np.nan, np.nan, np.nan, 7.0])
    out = interpolate_nan(a[:, None], max_gap=2)[:, 0]
    assert out[1] == pytest.approx(1.0)
    assert np.isnan(out[4])  # Lücke zu groß → bleibt leer


def test_rating():
    ref = {"pro": 3.0, "green": [2.7, 3.3], "yellow": [2.3, 3.8]}
    assert rate(3.0, ref)["rating"] == "green"
    assert rate(2.5, ref)["rating"] == "yellow" and rate(2.5, ref)["direction"] == "low"
    assert rate(5.0, ref)["rating"] == "red" and rate(5.0, ref)["direction"] == "high"
    assert rate(None, ref)["rating"] == "na"
    assert [label_for(x) for x in (80, 60, 30)] == ["Good", "Okay", "Poor"]


@pytest.mark.parametrize("perspective", ["face_on", "down_the_line"])
def test_mock_swings_detected_and_measured(perspective):
    meta = VideoMeta(30.0, 30 * 30, 720, 1280)
    m = MockProvider()
    m.start(meta, {"mode": "range_session", "perspective": perspective})
    tr = PoseTrack.empty(meta)
    for i in range(0, meta.frame_count, 3):
        s = m.detect(None, i, 0)
        tr.lm[i], tr.world[i], tr.detected[i], tr.analyzed[i] = s.lm, s.world, True, True
    plugin = get_sport("golf")
    segs = plugin.detect_segments(tr.filled(), TrackingParams(perspective=perspective).ctx())
    # wie die Pipeline: Schwungfenster mit voller Bildrate nachtracken
    for a, b in plugin.refine_windows(segs, meta.fps):
        for i in range(max(0, a), min(meta.frame_count, b + 1)):
            s = m.detect_seq(None, i, 0)
            tr.lm[i], tr.world[i], tr.detected[i], tr.analyzed[i] = s.lm, s.world, True, True
    segs = plugin.detect_segments(tr.filled(), TrackingParams(perspective=perspective).ctx())
    assert len(segs) == len(m.swings)
    from app.pipeline.calibration import calibrate
    calib = calibrate(tr.filled(), 180.0)
    series = plugin.series(tr.filled(), calib, TrackingParams(perspective=perspective).ctx())
    for seg, truth in zip(segs, m.swings):
        v = plugin.compute_metrics(tr.filled(), seg, calib, TrackingParams(perspective=perspective).ctx(), series)["values"]
        assert v["shoulder_turn"] == pytest.approx(math.degrees(truth["sh"]), abs=12)
        assert v["hip_turn"] == pytest.approx(math.degrees(truth["hip"]), abs=12)
        assert v["tempo_ratio"] == pytest.approx(truth["ratio"], rel=0.35)


def test_full_mock_tracking_and_evaluation(blank_video, tmp_path):
    proxy = tmp_path / "proxy.mp4"
    meta = normalize(blank_video, proxy)
    plugin = get_sport("golf")
    params = TrackingParams(engine="mock", mode="range_session", height_cm=175)
    track, info = run_tracking(proxy, meta, params, plugin, lambda v, m: None)
    assert info["is_mock"] and info["segments"]
    assert any("MOCK" in w for w in info["warnings"])
    assert info["calibration"]["height_in"] == pytest.approx(68.9, abs=0.1)
    ev = evaluate(plugin, track.filled(), segments_from_info(info), calibration_from_info(info), params.ctx(),
                  plugin.references())
    s = ev["session"]
    assert s["swing_count"] == len(info["segments"]) >= 2
    assert s["label"] in ("Good", "Okay", "Poor")
    fb = ev["feedback"]
    assert len(fb["strengths"]) == 2 and fb["fix"]["text"] and len(fb["style"]) == 2 and len(fb["drills"]) == 3
    assert sum(1 for x in ev["swings"] if x["is_best"]) == 1


def _mock_track(perspective: str, handedness: str) -> PoseTrack:
    meta = VideoMeta(30.0, 30 * 16, 720, 1280)
    m = MockProvider()
    m.start(meta, {"mode": "range_session", "perspective": perspective, "handedness": handedness})
    tr = PoseTrack.empty(meta)
    for i in range(0, meta.frame_count, 3):
        s = m.detect(None, i, 0)
        tr.lm[i], tr.world[i], tr.detected[i], tr.analyzed[i] = s.lm, s.world, True, True
    return tr


def test_mirror_is_involution_and_swaps_sides():
    from app.pipeline.pose.base import L_SHOULDER, R_SHOULDER
    tr = _mock_track("face_on", "right").filled()
    mm = tr.mirrored()
    f = int(np.where(tr.detected)[0][5])
    assert mm.lm[f, L_SHOULDER, 0] == pytest.approx(1 - tr.lm[f, R_SHOULDER, 0])
    assert mm.world[f, L_SHOULDER, 0] == pytest.approx(-tr.world[f, R_SHOULDER, 0])
    back = mm.mirrored()
    np.testing.assert_allclose(np.nan_to_num(back.lm), np.nan_to_num(tr.lm), atol=1e-6)


@pytest.mark.parametrize("perspective", ["face_on", "down_the_line"])
def test_lefty_measured_like_righty(perspective):
    """Linkshänder-Schwung (gespiegelter Mock) ergibt dieselben Kennzahlen wie der Rechtshänder-Schwung."""
    from app.pipeline.calibration import calibrate
    plugin = get_sport("golf")
    res = {}
    for hand in ("right", "left"):
        tr = _mock_track(perspective, hand).filled()
        ctx = TrackingParams(perspective=perspective, handedness=hand).ctx()
        segs = plugin.detect_segments(tr, ctx)
        ev = evaluate(plugin, tr, segs, calibrate(tr, 180.0), ctx, plugin.references())
        res[hand] = ev
    assert res["left"]["handedness"]["mirrored_for_reference"] is True
    assert len(res["left"]["swings"]) == len(res["right"]["swings"]) >= 1
    for a, b in zip(res["right"]["swings"], res["left"]["swings"]):
        for k in ("spine_angle", "knee_flex", "hip_turn", "shoulder_turn", "tempo_ratio"):
            assert b["values"][k] == pytest.approx(a["values"][k], abs=1.5, rel=0.05), k


def test_pro_matching_prefers_similar_body():
    from types import SimpleNamespace
    from app.services import pros
    plugin = get_sport("golf")
    data = plugin.pro_profiles()
    tall = SimpleNamespace(height_cm=187, build="slim_athletic", wingspan_cm=192, handedness="left", role_model="")
    ranked = pros.matches(tall, data)
    assert ranked[0]["id"] == "aberg"
    assert all(0 <= m["match"] <= 100 for m in ranked)
    small = SimpleNamespace(height_cm=170, build="strong", wingspan_cm=None, handedness="right", role_model="")
    assert pros.matches(small, data)[0]["match"] < ranked[0]["match"]
    chosen = SimpleNamespace(**{**tall.__dict__, "role_model": "bubba"})
    rm = pros.compare(chosen, None, plugin)
    assert rm["pro"]["id"] == "bubba" and rm["chosen"] and rm["mirror_hint"] == ""
    rm2 = pros.compare(tall, None, plugin)
    assert "gespiegelt" in rm2["mirror_hint"]
