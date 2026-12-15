"""Echtes Pose-Tracking mit MediaPipe Pose Landmarker (Tasks-API, CPU)."""
from __future__ import annotations

import shutil
import urllib.request
from pathlib import Path

import numpy as np

from ...config import settings
from .base import PoseProvider, PoseSample, VideoMeta

MODEL_FILE = "pose_landmarker_full.task"


def model_path() -> Path:
    return settings.models_dir / MODEL_FILE


def ensure_model() -> Path:
    p = model_path()
    if p.exists() and p.stat().st_size > 1_000_000:
        return p
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".download")
    with urllib.request.urlopen(settings.pose_model_url, timeout=60) as r, open(tmp, "wb") as f:
        shutil.copyfileobj(r, f)
    tmp.replace(p)
    return p


class MediaPipeProvider(PoseProvider):
    name = "mediapipe"
    label = "MediaPipe Pose (echt)"
    is_mock = False

    def __init__(self) -> None:
        import mediapipe as mp  # noqa: F401 – Importfehler → Provider nicht verfügbar
        from mediapipe.tasks.python import BaseOptions, vision

        self._mp = mp
        self._vision = vision
        self._base = BaseOptions
        self._model = str(ensure_model())
        self._video = None
        self._image = None
        self._seq = None

    def _opts(self, mode):
        return self._vision.PoseLandmarkerOptions(
            base_options=self._base(model_asset_path=self._model),
            running_mode=mode,
            num_poses=1,
            min_pose_detection_confidence=0.5,
            min_pose_presence_confidence=0.5,
            min_tracking_confidence=0.5,
        )

    def start(self, meta: VideoMeta, context: dict) -> None:
        self.close()
        self._video = self._vision.PoseLandmarker.create_from_options(
            self._opts(self._vision.RunningMode.VIDEO)
        )

    def _to_sample(self, res) -> PoseSample | None:
        if not res.pose_landmarks:
            return None
        lm = np.array([[p.x, p.y, p.z, p.visibility if p.visibility is not None else 1.0]
                       for p in res.pose_landmarks[0]], dtype=np.float32)
        if res.pose_world_landmarks:
            world = np.array([[p.x, p.y, p.z] for p in res.pose_world_landmarks[0]], dtype=np.float32)
        else:
            world = np.full((33, 3), np.nan, dtype=np.float32)
        return PoseSample(lm=lm, world=world)

    def _img(self, frame_rgb: np.ndarray):
        return self._mp.Image(image_format=self._mp.ImageFormat.SRGB, data=np.ascontiguousarray(frame_rgb))

    def detect(self, frame_rgb, frame_idx, ts_ms):
        assert self._video is not None and frame_rgb is not None
        return self._to_sample(self._video.detect_for_video(self._img(frame_rgb), ts_ms))

    def begin_sequence(self) -> None:
        """Eigener Landmarker im Video-Modus je Schwungfenster: zeitliches Tracking über alle Frames
        (ruhiger als Einzelbilder, die bei jedem Frame neu ansetzen)."""
        if self._seq is not None:
            self._seq.close()
        self._seq = self._vision.PoseLandmarker.create_from_options(self._opts(self._vision.RunningMode.VIDEO))

    def detect_seq(self, frame_rgb, frame_idx, ts_ms):
        if self._seq is None:
            self.begin_sequence()
        return self._to_sample(self._seq.detect_for_video(self._img(frame_rgb), ts_ms))

    def detect_single(self, frame_rgb, frame_idx):
        if self._image is None:
            self._image = self._vision.PoseLandmarker.create_from_options(
                self._opts(self._vision.RunningMode.IMAGE)
            )
        return self._to_sample(self._image.detect(self._img(frame_rgb)))

    def close(self) -> None:
        for attr in ("_video", "_image", "_seq"):
            lm = getattr(self, attr, None)
            if lm is not None:
                try:
                    lm.close()
                except Exception:  # noqa: BLE001
                    pass
                setattr(self, attr, None)
