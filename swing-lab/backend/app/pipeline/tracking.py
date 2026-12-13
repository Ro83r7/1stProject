"""Stufe 1 – Setup & Tracking.

Video → Pose je n-tem Frame → Lücken füllen → Schwünge erkennen → Feinanalyse
(jeder Frame im Abschwung) → Kalibrierung → Schläger/Ball → Kontroll-Standbilder.
Ergebnis wird gespeichert und vom Nutzer per Sichtprüfung freigegeben, bevor
Stufe 2 (Bewertung) läuft.
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import cv2
import numpy as np

from ..sports.base import AnalysisContext, Segment, SportPlugin
from .calibration import LEG_FRACTION, Calibration, calibrate
from .objects.club_ball import (BALL_RADIUS_CM, detect_ball, heuristic_club, refine_club_from_image,
                                 smooth_club)
from .pose.base import TRACKED_JOINTS, PoseSample, VideoMeta
from .pose.registry import get_provider
from .track import PoseTrack
from .video_io import iter_frames, read_frames

Progress = Callable[[float, str], None]


@dataclass
class TrackingParams:
    frame_step: int = 3
    height_cm: float = 180.0
    handedness: str = "right"
    perspective: str = "face_on"
    mode: str = "clip"
    engine: str = "auto"
    refine_key_phases: bool = True
    club_from_image: bool = True

    def ctx(self) -> AnalysisContext:
        return AnalysisContext(perspective=self.perspective, handedness=self.handedness, mode=self.mode,
                               height_cm=self.height_cm)


class _ClubHelper:
    def __init__(self, track: PoseTrack, params: TrackingParams):
        self.track, self.p = track, params
        self.legs: list[float] = []

    def body_px(self) -> float:
        if len(self.legs) >= 3:
            return float(np.percentile(self.legs, 75)) / LEG_FRACTION
        return 0.8 * self.track.meta.height

    def update(self, i: int, frame_bgr: np.ndarray | None) -> None:
        t = self.track
        W, H = t.meta.width, t.meta.height
        lm = t.lm[i, :, :2] * np.array([W, H])
        legs = []
        for a, b, c in ((23, 25, 27), (24, 26, 28)):
            if not np.isnan(lm[[a, b, c]]).any() and t.lm[i, [a, b, c], 3].min() > 0.5:
                legs.append(np.linalg.norm(lm[a] - lm[b]) + np.linalg.norm(lm[b] - lm[c]))
        if legs:
            self.legs.append(max(legs))
        hands = np.nanmean(lm[[15, 16, 19, 20]], axis=0)
        res = heuristic_club(lm, hands, self.body_px(), self.p.handedness, self.p.perspective)
        if res is None:
            return
        grip, head = res
        src = 1
        if self.p.club_from_image and frame_bgr is not None:
            refined = refine_club_from_image(frame_bgr, grip, head)
            if refined is not None:
                head, src = refined, 2
        t.club[i] = [grip[0] / W, grip[1] / H, head[0] / W, head[1] / H]
        t.club_src[i] = src


def _store(track: PoseTrack, i: int, s: PoseSample | None) -> None:
    track.analyzed[i] = True
    if s is not None:
        track.lm[i] = s.lm
        track.world[i] = s.world
        track.detected[i] = True


def run_tracking(proxy: Path, meta: VideoMeta, params: TrackingParams, plugin: SportPlugin,
                 progress: Progress) -> tuple[PoseTrack, dict]:
    t_start = time.time()
    provider = get_provider(params.engine)
    ctx = params.ctx()
    provider.start(meta, {"mode": params.mode, "perspective": params.perspective,
                          "handedness": params.handedness})
    track = PoseTrack.empty(meta)
    club = _ClubHelper(track, params)
    step = max(1, int(params.frame_step))
    F = meta.frame_count
    warnings: list[str] = []
    try:
        progress(0.05, f"Pose-Tracking ({provider.label}), jedes {step}. Frame …")
        for i, frame in iter_frames(proxy):
            if i >= F:
                break
            if i % step:
                continue
            rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB) if not provider.is_mock else None
            s = provider.detect(rgb, i, int(round(i * 1000.0 / meta.fps)))
            _store(track, i, s)
            if s is not None:
                club.update(i, frame)
            if i % (step * 15) == 0:
                progress(0.05 + 0.6 * i / max(F, 1), f"Pose-Tracking … Frame {i}/{F}")

        filled = track.filled()
        segs = plugin.detect_segments(filled, ctx)

        # Feinanalyse: Schlüsselphasen mit voller Bildrate
        refined = 0
        if params.refine_key_phases and step > 1 and segs:
            want = set()
            for a, b in plugin.refine_windows(segs, meta.fps):
                want.update(f for f in range(max(0, a), min(F, b + 1)) if not track.analyzed[f])
            if want:
                progress(0.68, f"Feinanalyse Schlüsselphasen ({len(want)} Frames) …")
                frames = read_frames(proxy, want) if not provider.is_mock else {f: None for f in want}
                for f in sorted(frames):
                    fr = frames[f]
                    rgb = cv2.cvtColor(fr, cv2.COLOR_BGR2RGB) if fr is not None else None
                    s = provider.detect_single(rgb, f)
                    _store(track, f, s)
                    if s is not None:
                        club.update(f, fr)
                    refined += 1
                filled = track.filled()
                segs = plugin.detect_segments(filled, ctx)
    finally:
        provider.close()

    smooth_club(track.club, track.analyzed, meta.width, meta.height)
    filled = track.filled()
    progress(0.8, "Kalibrierung, Schläger & Ball …")
    addr_frames = np.array([f for s in segs for f in range(max(0, s.events["address"] - 5),
                                                             s.events["takeaway"] + 1)], dtype=int)
    calib = calibrate(filled, params.height_cm, addr_frames if len(addr_frames) else None)

    # Ball in Ansprechposition suchen
    balls: dict[int, dict | None] = {}
    if segs:
        addr_imgs = read_frames(proxy, [s.events["address"] for s in segs]) if not provider.is_mock else {}
        W, H = meta.width, meta.height
        for s in segs:
            fr = addr_imgs.get(s.events["address"])
            b = None
            c = filled.club[s.events["address"]] if filled.club is not None else None
            if fr is not None and c is not None and not np.isnan(c).any():
                head = c[2:4] * np.array([W, H])
                found = detect_ball(fr, head, 0.12 * calib.body_height_px, BALL_RADIUS_CM * calib.px_per_cm)
                if found:
                    b = {"x": found[0] / W, "y": found[1] / H, "r": found[2] / W}
            balls[s.index] = b

    analyzed = int(track.analyzed.sum())
    detected = int(track.detected.sum())
    rate = detected / analyzed if analyzed else 0.0
    if provider.is_mock:
        warnings.append("MOCK-Tracking aktiv: Die Linien stammen von einem synthetischen Golfer, nicht aus "
                        "deinem Video. MediaPipe installieren für echtes Tracking.")
    if rate < 0.6:
        warnings.append(f"Nur {rate:.0%} der Frames mit erkannter Person – Kamera ruhig halten, ganzer Körper "
                        "im Bild, gutes Licht.")
    if not segs:
        warnings.append("Kein Schwung erkannt. Tipp: ganzer Körper inkl. Füße und Schläger im Bild, "
                        "Video beginnt vor dem Rückschwung.")
    if not calib.reliable:
        warnings.append("Kalibrierung unsicher (Beine nicht gut sichtbar) – cm-Werte sind grob.")
    vis = track.lm[track.detected, :, 3] if detected else np.zeros((0, 33))
    joint_q = {name: round(float(np.nanmean(vis[:, list(ids)])) if len(vis) else 0.0, 2)
               for name, ids in TRACKED_JOINTS.items()}
    club_src = track.club_src[track.detected]
    info = {
        "engine": provider.name,
        "engine_label": provider.label,
        "is_mock": provider.is_mock,
        "video": {"fps": meta.fps, "frame_count": F, "width": meta.width, "height": meta.height,
                  "duration_s": round(meta.duration_s, 2)},
        "frame_step": step,
        "analyzed_frames": analyzed,
        "detected_frames": detected,
        "refined_frames": refined,
        "detection_rate": round(rate, 3),
        "joint_visibility": joint_q,
        "club": {
            "method": "Bildanalyse (Hough-Linien) mit Heuristik-Fallback" if params.club_from_image
            else "Heuristik (Führungsarm + Handgelenkwinkel)",
            "image_detected_share": round(float((club_src == 2).mean()) if len(club_src) else 0.0, 2),
            "is_estimate": True,
        },
        "segments": [s.to_dict() for s in segs],
        "balls": {str(k): v for k, v in balls.items()},
        "calibration": calib.to_dict(),
        "params": params.__dict__,
        "warnings": warnings,
        "seconds": round(time.time() - t_start, 1),
    }
    return track, info


def segments_from_info(info: dict) -> list[Segment]:
    return [Segment.from_dict(d) for d in info.get("segments", [])]


def calibration_from_info(info: dict) -> Calibration:
    return Calibration(**info["calibration"])
