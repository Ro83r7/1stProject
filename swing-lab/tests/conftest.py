import os
import sys
import tempfile
from pathlib import Path

# Isolierte Daten-/Modellordner, bevor die App-Konfiguration importiert wird
_tmp = tempfile.mkdtemp(prefix="swinglab-test-")
os.environ.setdefault("SWING_DATA_DIR", str(Path(_tmp) / "data"))
os.environ.setdefault("SWING_MODELS_DIR", str(Path(_tmp) / "models"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

import pytest  # noqa: E402

from app.pipeline.video_io import Mp4Writer  # noqa: E402


@pytest.fixture(scope="session")
def blank_video() -> Path:
    """Graues Testvideo (für den MOCK-Provider reicht ein beliebiges Video)."""
    import numpy as np

    path = Path(_tmp) / "blank_session.mp4"
    if not path.exists():
        w = Mp4Writer(path, 360, 640, 30.0)
        frame = np.full((640, 360, 3), 90, np.uint8)
        for _ in range(30 * 24):  # 24 s → 3 Mock-Schwünge
            w.write(frame)
        w.close()
    return path
