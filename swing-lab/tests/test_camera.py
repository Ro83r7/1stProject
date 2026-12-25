"""Kameraschwenk: künstliches Video mit bekannter Bewegung, die Person bleibt stehen."""
import cv2
import numpy as np
import pytest

from app.pipeline.camera import camera_motion
from app.pipeline.calibration import Calibration
from app.pipeline.pose.base import VideoMeta
from app.pipeline.track import PoseTrack
from app.sports.base import AnalysisContext
from app.sports.golf import metrics

W, H, F, BODY = 540, 960, 60, 460.0


def _scene(tmp_path, pan, person_moves=0.0):
    """Hintergrund wandert um ``pan``[f], die Person steht in der Welt still (oder geht ``person_moves`` px)."""
    r = np.random.default_rng(3)
    world = cv2.GaussianBlur(r.integers(0, 255, (H, W + 400, 3), np.uint8), (0, 0), 3)
    world = cv2.normalize(world, None, 0, 255, cv2.NORM_MINMAX)
    out = cv2.VideoWriter(str(tmp_path / "v.mp4"), cv2.VideoWriter_fourcc(*"mp4v"), 60, (W, H))
    t = PoseTrack.empty(VideoMeta(60.0, F, W, H))
    body = np.zeros((33, 2))
    body[:, 0], body[:, 1] = np.linspace(240, 300, 33), np.linspace(300, 760, 33)
    for f in range(F):
        x = 200 - pan[f]                                    # Ausschnitt nach links → Inhalt wandert nach rechts
        img = cv2.warpAffine(world, np.float32([[1, 0, -x], [0, 1, 0]]), (W, H))
        p = body + [pan[f] + person_moves * f / (F - 1), 0]
        cv2.rectangle(img, tuple(int(v) for v in p.min(0)), tuple(int(v) for v in p.max(0)), (230, 230, 230), -1)
        out.write(img)
        t.lm[f, :, :2], t.lm[f, :, 2:] = p / [W, H], 1.0
    out.release()
    t.detected[:] = True
    return tmp_path / "v.mp4", t


def test_pan_is_measured_and_removed(tmp_path):
    pan = 60 * np.linspace(0, 1, F) ** 2
    path, t = _scene(tmp_path, pan, person_moves=20)
    t.cam, info = camera_motion(path, t, [(0, F - 1)], BODY)
    assert info["measured"] and info["moved"] and info["shift_px"] == pytest.approx(60, abs=2)
    head = t.steady(t.head_px())
    assert head[-1, 0] - head[0, 0] == pytest.approx(20, abs=2)      # nur die echte Bewegung bleibt übrig
    assert np.ptp(t.head_px()[:, 0]) > 75                            # im Bild sah es nach viel mehr aus


def test_still_camera_changes_nothing(tmp_path):
    path, t = _scene(tmp_path, np.zeros(F))
    cam, info = camera_motion(path, t, [(0, F - 1)], BODY)
    assert cam is None and info["measured"] and not info["moved"]


def test_steady_roundtrip_mirror_and_storage():
    t = PoseTrack.empty(VideoMeta(60.0, 5, W, H))
    a = np.radians(3)
    t.cam = np.repeat(np.array([[[1.01 * np.cos(a), -np.sin(a), 30], [np.sin(a), 1.01 * np.cos(a), -7]]]), 5, axis=0)
    p = np.array([[100.0, 200], [400, 700]])
    q = t.steady(p, 2)
    assert np.allclose(t.at_frame(q, 2), p)
    flip = lambda v: np.stack([W - v[:, 0], v[:, 1]], 1)
    assert np.allclose(t.mirrored().steady(flip(p), 2), flip(q))     # gespiegelt messen = messen und spiegeln
    assert np.allclose(PoseTrack.from_bytes(t.to_bytes()).cam, t.cam)
    t.cam = None
    assert PoseTrack.from_bytes(t.to_bytes()).cam is None


def test_head_metric_ignores_pan():
    t = PoseTrack.empty(VideoMeta(60.0, F, W, H))
    pan = np.linspace(0, 80, F)
    t.lm[..., :2], t.lm[..., 2:] = 0.5, 1.0
    t.lm[..., 0] += (pan / W)[:, None]
    c = Calibration(px_per_cm=2.5, body_height_px=BODY, height_cm=184.0, height_in=72.4, height_ft="", method="Test", reliable=True)
    ctx = AnalysisContext(perspective="down_the_line", handedness="right", mode="clip", height_cm=184.0)
    assert np.ptp(metrics.series(t, c, ctx)["head_x"]) == pytest.approx(80, abs=.1)
    t.cam = np.repeat(np.array([[[1.0, 0, 0], [0, 1.0, 0]]]), F, axis=0)
    t.cam[:, 0, 2] = -pan
    assert np.ptp(metrics.series(t, c, ctx)["head_x"]) < 0.1


def test_rough_estimate_is_not_the_main_tip():
    """Die Schulterdrehung ist aus einer Kamera nur geschätzt: gemessene Auffälligkeiten gehen vor, auch wenn sie nur gelb sind."""
    from app.sports.golf import METRICS, feedback
    defs = {m.id: m for m in METRICS}
    r = lambda rating, dev: {"rating": rating, "norm_dev": dev, "direction": "high", "pro": 1.0}
    ev = {"session_ratings": {"shoulder_turn": r("red", 3.0), "spine_change": r("yellow", 1.2)},
          "session_values": {"shoulder_turn": 120.0, "spine_change": 6.0}}
    fmt = lambda m, v: defs[m].fmt(v)
    assert feedback.build(ev, defs, fmt)["fix"]["metric"] == "spine_change"
    ev["session_ratings"]["spine_change"]["rating"] = "green"
    assert feedback.build(ev, defs, fmt)["fix"]["metric"] == "shoulder_turn"
