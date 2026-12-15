"""Video-Ein-/Ausgabe: Proben, Normalisieren (Proxy), Frames lesen, H.264-MP4 schreiben."""
from __future__ import annotations

import re
import subprocess
from pathlib import Path
from typing import Iterable, Iterator

import cv2
import numpy as np

from .pose.base import VideoMeta


def ffmpeg_exe() -> str:
    try:
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:  # noqa: BLE001
        return "ffmpeg"


def probe(path: Path) -> VideoMeta:
    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        raise RuntimeError(f"Video kann nicht geöffnet werden: {path.name}")
    fps = cap.get(cv2.CAP_PROP_FPS) or 0.0
    n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
    h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
    cap.release()
    if fps <= 1 or fps > 1000:
        fps = 30.0
    return VideoMeta(fps=float(fps), frame_count=n, width=w, height=h)


def _ffmpeg_probe_fps(path: Path) -> float | None:
    """Fallback, falls OpenCV den Original-Codec (z. B. HEVC) nicht lesen kann."""
    r = subprocess.run([ffmpeg_exe(), "-hide_banner", "-i", str(path)], capture_output=True, text=True)
    m = re.search(r"(\d+(?:\.\d+)?) fps", r.stderr)
    return float(m.group(1)) if m else None


def normalize(src: Path, dst: Path, max_side: int = 1280, max_fps: float = 120.0) -> VideoMeta:
    """Erstellt einen browser- und analysetauglichen Proxy (H.264, CFR, korrekt gedreht, ≤ max_side)."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    vf: str
    fps: float | None
    try:
        m = probe(src)
        fps = m.fps
        s = min(1.0, max_side / max(m.width, m.height, 1))
        tw, th = max(2, int(m.width * s) // 2 * 2), max(2, int(m.height * s) // 2 * 2)
        vf = f"scale={tw}:{th}"
    except RuntimeError:
        fps = _ffmpeg_probe_fps(src)
        vf = (f"scale=w={max_side}:h={max_side}:force_original_aspect_ratio=decrease:"
              f"force_divisible_by=2")
    cmd = [ffmpeg_exe(), "-y", "-hide_banner", "-loglevel", "error", "-i", str(src),
           "-map", "0:v:0", "-an", "-vf", vf]
    if fps:
        cmd += ["-fps_mode", "cfr", "-r", f"{min(fps, max_fps):.3f}"]
    cmd += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
            "-movflags", "+faststart", str(dst)]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"ffmpeg-Normalisierung fehlgeschlagen: {r.stderr[-500:]}")
    meta = probe(dst)
    # exakte Frame-Anzahl zählen (Container-Angaben sind oft ungenau)
    meta.frame_count = count_frames(dst)
    return meta


def count_frames(path: Path) -> int:
    cap = cv2.VideoCapture(str(path))
    n = 0
    while cap.grab():
        n += 1
    cap.release()
    return n


def iter_frames(path: Path) -> Iterator[tuple[int, np.ndarray]]:
    """Liefert (index, BGR-Frame) sequenziell."""
    cap = cv2.VideoCapture(str(path))
    i = 0
    try:
        while True:
            ok, frame = cap.read()
            if not ok:
                break
            yield i, frame
            i += 1
    finally:
        cap.release()


def iter_range(path: Path, start: int, stop: int) -> Iterator[tuple[int, np.ndarray]]:
    """Liefert (index, BGR-Frame) für start ≤ index ≤ stop (springt per Seek an den Anfang)."""
    cap = cv2.VideoCapture(str(path))
    try:
        start = max(0, int(start))
        cap.set(cv2.CAP_PROP_POS_FRAMES, start)
        i = int(cap.get(cv2.CAP_PROP_POS_FRAMES)) or start
        while i <= stop:
            ok, frame = cap.read()
            if not ok:
                break
            yield i, frame
            i += 1
    finally:
        cap.release()


def read_frames(path: Path, indices: Iterable[int]) -> dict[int, np.ndarray]:
    """Liest gezielt Frames (sequenziell – robust gegenüber ungenauem Seeking)."""
    wanted = set(int(i) for i in indices)
    out: dict[int, np.ndarray] = {}
    if not wanted:
        return out
    last = max(wanted)
    cap = cv2.VideoCapture(str(path))
    i = 0
    while i <= last:
        if i in wanted:
            ok, frame = cap.read()
            if not ok:
                break
            out[i] = frame
        else:
            if not cap.grab():
                break
        i += 1
    cap.release()
    return out


class Mp4Writer:
    """Schreibt BGR-Frames als H.264/yuv420p-MP4 (abspielbar auf iPhone/Safari)."""

    def __init__(self, path: Path, width: int, height: int, fps: float, crf: int = 21):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        cmd = [ffmpeg_exe(), "-y", "-hide_banner", "-loglevel", "error",
               "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{width}x{height}", "-r", f"{fps:.4f}",
               "-i", "-", "-c:v", "libx264", "-preset", "veryfast", "-crf", str(crf),
               "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(path)]
        self.proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
        self.size = (width, height)

    def write(self, frame: np.ndarray) -> None:
        if frame.shape[1] != self.size[0] or frame.shape[0] != self.size[1]:
            frame = cv2.resize(frame, self.size)
        assert self.proc.stdin is not None
        self.proc.stdin.write(np.ascontiguousarray(frame).tobytes())

    def close(self) -> None:
        assert self.proc.stdin is not None
        self.proc.stdin.close()
        err = self.proc.stderr.read().decode() if self.proc.stderr else ""
        if self.proc.wait() != 0:
            raise RuntimeError(f"MP4-Encoding fehlgeschlagen: {err[-400:]}")
