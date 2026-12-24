"""Zentrale Konfiguration (per Umgebungsvariablen überschreibbar).

Phase 1 läuft komplett lokal. Für Phase 2 (Cloud) werden hier z. B.
STORAGE_BACKEND=s3, DATABASE_URL=postgresql://…, JOB_BACKEND=redis gesetzt –
der restliche Code bleibt unverändert, weil er nur gegen Interfaces arbeitet.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parents[2]  # .../swing-lab


def _env(name: str, default: str) -> str:
    return os.environ.get(name, default)


@dataclass(frozen=True)
class Settings:
    app_name: str = "Swing Lab"
    data_dir: Path = field(default_factory=lambda: Path(_env("SWING_DATA_DIR", str(APP_ROOT / "data"))))
    models_dir: Path = field(default_factory=lambda: Path(_env("SWING_MODELS_DIR", str(APP_ROOT / "models"))))
    frontend_dir: Path = field(default_factory=lambda: APP_ROOT / "frontend")
    database_url: str = field(default_factory=lambda: _env("DATABASE_URL", ""))

    # Backends (Phase-2-Andockpunkte)
    storage_backend: str = field(default_factory=lambda: _env("STORAGE_BACKEND", "local"))
    job_backend: str = field(default_factory=lambda: _env("JOB_BACKEND", "thread"))
    auth_mode: str = field(default_factory=lambda: _env("AUTH_MODE", "dev"))  # dev | (Phase 2: oidc)

    # Tracking-Defaults
    default_frame_step: int = int(_env("SWING_FRAME_STEP", "3"))
    proxy_max_side: int = int(_env("SWING_PROXY_MAX_SIDE", "1280"))
    # "genau": im Schwung drei Pose-Durchläufe je Frame (großes + mittleres Modell), "schnell": nur einer
    pose_precision: str = _env("SWING_POSE_PRECISION", "genau")
    pose_model_heavy_url: str = _env(
        "SWING_POSE_MODEL_HEAVY_URL",
        "https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_heavy/float16/latest/"
        "pose_landmarker_heavy.task")
    pose_model_url: str = _env(
        "SWING_POSE_MODEL_URL",
        "https://storage.googleapis.com/mediapipe-models/pose_landmarker/"
        "pose_landmarker_full/float16/latest/pose_landmarker_full.task",
    )
    max_upload_mb: int = int(_env("SWING_MAX_UPLOAD_MB", "2048"))
    worker_threads: int = int(_env("SWING_WORKERS", "2"))

    # Default-Mandant (wird beim ersten Start angelegt)
    default_tenant_slug: str = "default"
    default_brand_name: str = _env("SWING_BRAND_NAME", "Dr. Sang Coaching")
    default_accent: str = _env("SWING_ACCENT", "#1FB57A")

    @property
    def db_url(self) -> str:
        return self.database_url or f"sqlite:///{self.data_dir / 'swinglab.db'}"


settings = Settings()
