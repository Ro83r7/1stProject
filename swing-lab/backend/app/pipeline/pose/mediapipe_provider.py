"""Echtes Pose-Tracking mit MediaPipe Pose Landmarker (Tasks-API, CPU)."""
from __future__ import annotations

import logging
import shutil
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

from ...config import settings
from .base import PoseProvider, PoseSample, VideoMeta
from .ensemble import merge

log = logging.getLogger(__name__)
MODEL_FILE = "pose_landmarker_full.task"
MODEL_FILE_HEAVY = "pose_landmarker_heavy.task"


def model_path() -> Path:
    return settings.models_dir / MODEL_FILE


def _fetch(name: str, url: str) -> Path:
    p = settings.models_dir / name
    if p.exists() and p.stat().st_size > 1_000_000:
        return p
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".download")
    with urllib.request.urlopen(url, timeout=60) as r, open(tmp, "wb") as f:
        shutil.copyfileobj(r, f)
    tmp.replace(p)
    return p


def ensure_model() -> Path:
    return _fetch(MODEL_FILE, settings.pose_model_url)


def ensure_heavy_model() -> Path | None:
    """Großes Modell (30 MB) für den Schwung; ohne Internet beim ersten Start geht es mit dem mittleren weiter."""
    try:
        return _fetch(MODEL_FILE_HEAVY, settings.pose_model_heavy_url)
    except OSError as e:
        log.warning("Großes Pose-Modell nicht ladbar (%s) – es läuft nur das mittlere Modell.", e)
        return None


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
        heavy = ensure_heavy_model() if settings.pose_precision != "schnell" else None
        self._heavy = str(heavy) if heavy else None
        self._heavy_seq = None
        self._heavy_img = None
        self._pool = ThreadPoolExecutor(3) if heavy else None
        self.passes = 3 if heavy else 1

    def _opts(self, mode, model: str | None = None):
        return self._vision.PoseLandmarkerOptions(
            base_options=self._base(model_asset_path=model or self._model),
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
        """Eigene Landmarker je Schwungfenster. Genauigkeit „genau“: großes Modell mit zeitlichem Tracking,
        großes Modell je Einzelbild und mittleres Modell mit Tracking – ihre Streuung zeigt unsichere Gelenke."""
        for lm in (self._seq, self._heavy_seq):
            if lm is not None:
                lm.close()
        mode, make = self._vision.RunningMode, self._vision.PoseLandmarker.create_from_options
        self._seq = make(self._opts(mode.VIDEO))
        if self._heavy:
            self._heavy_seq = make(self._opts(mode.VIDEO, self._heavy))
            if self._heavy_img is None:
                self._heavy_img = make(self._opts(mode.IMAGE, self._heavy))

    def detect_seq(self, frame_rgb, frame_idx, ts_ms):
        if self._seq is None:
            self.begin_sequence()
        img = self._img(frame_rgb)
        if not self._heavy:
            return self._to_sample(self._seq.detect_for_video(img, ts_ms))
        jobs = [self._pool.submit(self._heavy_seq.detect_for_video, img, ts_ms),
                self._pool.submit(self._heavy_img.detect, img),
                self._pool.submit(self._seq.detect_for_video, img, ts_ms)]
        h, w = frame_rgb.shape[:2]
        return merge([self._to_sample(j.result()) for j in jobs], w / h)

    def detect_single(self, frame_rgb, frame_idx):
        if self._image is None:
            self._image = self._vision.PoseLandmarker.create_from_options(
                self._opts(self._vision.RunningMode.IMAGE)
            )
        return self._to_sample(self._image.detect(self._img(frame_rgb)))

    def close(self) -> None:
        for attr in ("_video", "_image", "_seq", "_heavy_seq", "_heavy_img"):
            lm = getattr(self, attr, None)
            if lm is not None:
                try:
                    lm.close()
                except Exception:  # noqa: BLE001
                    pass
                setattr(self, attr, None)
