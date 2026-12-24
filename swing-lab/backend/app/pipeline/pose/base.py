"""Pose-Tracking-Schnittstelle.

Alle Provider liefern das 33-Punkte-Layout von BlazePose (MediaPipe):
* ``lm``    – normierte Bildkoordinaten (x, y in 0..1, z relativ, visibility)
* ``world`` – metrische 3D-Koordinaten (Meter, Ursprung Hüftmitte, y nach unten)

Phase 2: weitere Provider (z. B. RTMPose/ViTPose auf GPU-Worker, Apple Vision
on-device) implementieren nur ``PoseProvider`` – Rest der Pipeline bleibt gleich.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass

import numpy as np

N_LANDMARKS = 33

# BlazePose-Indizes, die die Pipeline nutzt
NOSE = 0
L_EAR, R_EAR = 7, 8
L_SHOULDER, R_SHOULDER = 11, 12
L_ELBOW, R_ELBOW = 13, 14
L_WRIST, R_WRIST = 15, 16
L_INDEX, R_INDEX = 19, 20
L_HIP, R_HIP = 23, 24
L_KNEE, R_KNEE = 25, 26
L_ANKLE, R_ANKLE = 27, 28
L_HEEL, R_HEEL = 29, 30
L_FOOT, R_FOOT = 31, 32

TRACKED_JOINTS = {
    "Schultern": (L_SHOULDER, R_SHOULDER),
    "Ellbogen": (L_ELBOW, R_ELBOW),
    "Handgelenke": (L_WRIST, R_WRIST),
    "Hüften": (L_HIP, R_HIP),
    "Knie": (L_KNEE, R_KNEE),
    "Knöchel": (L_ANKLE, R_ANKLE),
}

SKELETON = [
    (L_SHOULDER, R_SHOULDER), (L_SHOULDER, L_ELBOW), (L_ELBOW, L_WRIST),
    (R_SHOULDER, R_ELBOW), (R_ELBOW, R_WRIST), (L_SHOULDER, L_HIP), (R_SHOULDER, R_HIP),
    (L_HIP, R_HIP), (L_HIP, L_KNEE), (L_KNEE, L_ANKLE), (R_HIP, R_KNEE), (R_KNEE, R_ANKLE),
    (L_ANKLE, L_FOOT), (R_ANKLE, R_FOOT),
]
JOINT_DOTS = [NOSE, L_SHOULDER, R_SHOULDER, L_ELBOW, R_ELBOW, L_WRIST, R_WRIST,
              L_HIP, R_HIP, L_KNEE, R_KNEE, L_ANKLE, R_ANKLE]


@dataclass
class PoseSample:
    lm: np.ndarray     # (33, 4)
    world: np.ndarray  # (33, 3)
    spread: np.ndarray | None = None  # (33,) Streuung mehrerer Durchläufe in Bildhöhen, None = nur ein Durchlauf


@dataclass
class VideoMeta:
    fps: float
    frame_count: int
    width: int
    height: int

    @property
    def duration_s(self) -> float:
        return self.frame_count / self.fps if self.fps else 0.0


class PoseProvider(ABC):
    name: str = "base"
    is_mock: bool = False
    label: str = ""

    @abstractmethod
    def start(self, meta: VideoMeta, context: dict) -> None:
        """Vor dem ersten Frame. ``context`` enthält z. B. mode, perspective, handedness."""

    @abstractmethod
    def detect(self, frame_rgb: np.ndarray | None, frame_idx: int, ts_ms: int) -> PoseSample | None:
        """Sequenzielle Erkennung (Video-Modus, Zeitstempel streng steigend)."""

    @abstractmethod
    def detect_single(self, frame_rgb: np.ndarray | None, frame_idx: int) -> PoseSample | None:
        """Einzelbild-Erkennung für die Feinanalyse (beliebige Reihenfolge)."""

    def begin_sequence(self) -> None:
        """Startet eine neue, unabhängige Video-Sequenz (z. B. ein Schwungfenster mit voller Bildrate)."""

    def detect_seq(self, frame_rgb: np.ndarray | None, frame_idx: int, ts_ms: int) -> PoseSample | None:
        """Erkennung innerhalb der mit :meth:`begin_sequence` gestarteten Sequenz (zeitliches Tracking)."""
        return self.detect_single(frame_rgb, frame_idx)

    def close(self) -> None:  # pragma: no cover – optional
        pass
