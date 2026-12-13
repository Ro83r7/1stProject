"""Auswahl des Pose-Providers + Fähigkeits-Check (für die Transparenz-Anzeige in der UI)."""
from __future__ import annotations

import threading

from .base import PoseProvider
from .mock_provider import MockProvider

_lock = threading.Lock()
_mp_status: dict | None = None


def mediapipe_status(force: bool = False) -> dict:
    """Prüft einmalig, ob MediaPipe importierbar ist, das Modell vorhanden/ladbar ist und startet."""
    global _mp_status
    with _lock:
        if _mp_status is not None and not force:
            return _mp_status
        try:
            from .mediapipe_provider import MediaPipeProvider

            p = MediaPipeProvider()
            from .base import VideoMeta

            p.start(VideoMeta(30.0, 1, 64, 64), {})
            p.close()
            _mp_status = {"available": True, "reason": "MediaPipe Pose Landmarker bereit"}
        except Exception as exc:  # noqa: BLE001
            _mp_status = {"available": False, "reason": f"{type(exc).__name__}: {exc}"}
        return _mp_status


def get_provider(requested: str = "auto") -> PoseProvider:
    if requested == "mock":
        return MockProvider()
    if requested in ("auto", "mediapipe"):
        st = mediapipe_status()
        if st["available"]:
            from .mediapipe_provider import MediaPipeProvider

            return MediaPipeProvider()
        if requested == "mediapipe":
            raise RuntimeError(f"MediaPipe nicht verfügbar: {st['reason']}")
        return MockProvider()
    raise ValueError(f"Unbekannte Tracking-Engine: {requested}")
