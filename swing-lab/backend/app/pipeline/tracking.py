"""Stufe 1 – Setup & Tracking.

Video → Pose je n-tem Frame → Lücken füllen → Schwünge erkennen → Feinanalyse
(jeder Frame im Abschwung) → Kalibrierung → Schläger/Ball → Kontroll-Standbilder.
Ergebnis wird gespeichert und vom Nutzer per Sichtprüfung freigegeben, bevor
Stufe 2 (Bewertung) läuft.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Callable

import cv2
import numpy as np

from ..sports.base import AnalysisContext, Segment, SportPlugin
from .camera import camera_motion
from .calibration import LEG_FRACTION, Calibration, calibrate
from .objects.club_ball import (BALL_RADIUS_CM, CLUB_LEN_FRACTION, detect_ball, fuse_club, heuristic_club,
                                 shaft_candidates, track_club,
                                 refine_club_from_image, takeaway_from_image)
from .objects.club_track import SRC_HIDDEN, SRC_SEEN, track_club_net
from .objects.shaft_net import ShaftNet
from .pose.base import TRACKED_JOINTS, PoseSample, VideoMeta
from .pose.registry import get_provider
from .track import PoseTrack
from .video_io import iter_frames, iter_range, read_frames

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


def _refine_takeaways(proxy: Path, segs: list[Segment], track: PoseTrack, body_px: float) -> None:
    """Rückschwung-Start aus der Bildbewegung am Schlägerkopf statt aus der (anfangs sehr langsamen)
    Handbewegung. Ändert ``segs`` in-place; ohne klares Signal bleibt die Hand-basierte Schätzung."""
    from ..sports.golf.phases import signals
    fps = track.meta.fps
    W, H = track.meta.width, track.meta.height
    speed = signals(track)["speed"]
    r = max(12, int(0.06 * body_px))
    for seg in segs:
        e = seg.events
        take_h, top = e["takeaway"], e["top"]
        rise = next((f for f in range(max(0, take_h - int(0.5 * fps)), top) if speed[f] >= 1.5), None)
        if rise is None or track.club is None:
            continue
        a = max(0, take_h - int(0.6 * fps))
        near = track.club[a: rise + 1, 2:4].astype(float) * np.array([W, H])
        near = near[np.isfinite(near).all(axis=1)][:max(1, int(0.08 * fps))]     # erste bekannte Lagen = Ruhelage
        if not len(near):
            continue
        head = np.median(near, axis=0)
        lo = max(0, rise - int(1.2 * fps))
        found = takeaway_from_image(iter_range(proxy, lo, rise), head, r, lo, rise, fps)
        if found is None or not (take_h - int(0.6 * fps) <= found < rise):
            continue
        if found != take_h:
            e["takeaway"] = found
            e["address"] = max(0, found - int(0.1 * fps))
            seg.notes.append("Rückschwung-Start aus der Bewegung am Schlägerkopf bestimmt")


def _track_shaft(proxy: Path, segs: list[Segment], plugin: SportPlugin, filled: PoseTrack, track: PoseTrack,
                 body_px: float, params: TrackingParams) -> dict:
    """Schaftlinien je Frame in den Schwung-Fenstern suchen (am geglätteten Griff) und zeitlich optimieren.

    Ersetzt in den Fenstern die Arm-Schätzung, die den gehaltenen Handgelenkwinkel im Abschwung nicht kennt.
    """
    meta = track.meta
    W, H = meta.width, meta.height
    wins = _merge_windows(plugin.refine_windows(segs, meta.fps), meta.frame_count)
    L = CLUB_LEN_FRACTION * body_px
    hands = filled.hands_px()
    lm = filled.lm[:, :, :2] * np.array([W, H])
    cands: dict[int, list] = {}
    for a, b in wins:
        for f, fr in iter_range(proxy, a, b + 1):
            if np.isnan(hands[f]).any():
                continue
            cands[f] = shaft_candidates(fr, hands[f], L, [lm[f, 13], lm[f, 14]])
    club, info = track_club(filled, cands, body_px, params.handedness, params.perspective, wins)
    if club is not None:
        for a, b in wins:
            seg = club[a: b + 1]
            ok = np.isfinite(seg).all(axis=1)
            track.club[a: b + 1][ok] = seg[ok]
            track.club_src[a: b + 1][ok] = 3
    info["windows"] = [[int(a), int(b)] for a, b in wins]
    return info


def _track_club_net(proxy: Path, segs: list[Segment], plugin: SportPlugin, filled: PoseTrack, track: PoseTrack,
                    body_px: float, tick: Callable[[float], None]) -> dict:
    """Schlägerkopf, Griff und Schaft mit dem eigenen Netz in den Schwung-Fenstern verfolgen.

    Bei Erfolg gibt es im ganzen Video nur noch gemessene (3) oder kurz überbrückte (4) Schlägerpositionen;
    die Arm-Schätzung wird entfernt, weil sie bis zu einem halben Meter danebenliegt.
    """
    meta = track.meta
    # etwas früher beginnen: die Ruhelage des Kopfs vor dem Start wird für Rückschwung-Start und Treffmoment gebraucht
    lead = int(0.7 * meta.fps)
    wins = _merge_windows([(a - lead, b) for a, b in plugin.refine_windows(segs, meta.fps)], meta.frame_count)
    net = ShaftNet()
    hands = filled.hands_px()
    cands: dict[int, list] = {}
    total, done = sum(b - a + 1 for a, b in wins), 0
    for a, b in wins:
        for f, fr in iter_range(proxy, a, b + 1):
            if np.isfinite(hands[f]).all():
                cands[f] = net.detect(fr, hands[f], body_px)
            done += 1
            if done % 30 == 0:
                tick(done / max(total, 1))
    # ohne Kamerabewegung verfolgen: Hintergrund (Bäume, Pfosten) bleibt dann stehen und wird aussortiert
    size = np.array([meta.width, meta.height])
    if track.cam is not None:
        cands = {f: [replace(c, grip=track.steady(c.grip, f), head=track.steady(c.head, f)) for c in cs]
                 for f, cs in cands.items()}
    club, src, info = track_club_net(cands, filled.steady(hands), body_px, meta.fps, (meta.width, meta.height), wins)
    if club is not None:
        if track.cam is not None:
            for f in np.where(np.isfinite(club).all(axis=1))[0]:
                club[f] = (track.at_frame(club[f].reshape(2, 2) * size, f) / size).ravel()
        track.club[:] = club
        track.club_src[:] = np.where(src > 0, src, SRC_HIDDEN)
    info["windows"] = [[int(a), int(b)] for a, b in wins]
    return info


def _refine_impact(segs: list[Segment], track: PoseTrack, body_px: float) -> None:
    """Treffmoment = der Schlägerkopf ist (von oben kommend) am nächsten an seiner Ansprech-Position.

    Parabel durch die drei kleinsten Abstände → Genauigkeit unter einem Frame. Nur mit gesehenem Schläger.
    """
    fps, size = track.meta.fps, np.array([track.meta.width, track.meta.height])
    head = track.steady(track.club[:, 2:4] * size)
    seen = (track.club_src == SRC_SEEN) & np.isfinite(head).all(axis=1)
    for seg in segs:
        e = seg.events
        a0 = np.arange(max(0, e["address"] - int(0.15 * fps)), e["takeaway"] + 1)
        a0 = a0[seen[a0]]
        r = max(2, int(round(0.1 * fps)))
        fr = np.arange(max(e["top"] + 2, e["impact"] - r), min(track.F - 1, e["impact"] + r) + 1)
        fr = fr[seen[fr]]
        if len(a0) < 2 or len(fr) < 3:
            continue
        d = np.linalg.norm(head[fr] - np.median(head[a0], axis=0), axis=1)
        k = int(np.argmin(d))
        if not 0 < k < len(fr) - 1 or fr[k + 1] - fr[k - 1] != 2 or d[k] > 0.15 * body_px:
            continue
        y0, y1, y2 = d[k - 1] ** 2, d[k] ** 2, d[k + 1] ** 2
        den = y0 - 2 * y1 + y2
        seg.fine["impact"] = round(float(fr[k] + (0.5 * (y0 - y2) / den if den > 0 else 0.0)), 2)
        e["impact"] = int(round(seg.fine["impact"]))


def _merge_windows(wins: list[tuple[int, int]], F: int) -> list[tuple[int, int]]:
    out: list[list[int]] = []
    for a, b in sorted((max(0, a), min(F - 1, b)) for a, b in wins):
        if b < a:
            continue
        if out and a <= out[-1][1] + 1:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return [(a, b) for a, b in out]


def _store(track: PoseTrack, i: int, s: PoseSample | None) -> None:
    track.analyzed[i] = True
    if s is not None:
        track.lm[i] = s.lm
        track.world[i] = s.world
        track.detected[i] = True
        track.spread[i] = np.nan if s.spread is None else s.spread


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

        # Dichte-Durchlauf: jeder Schwung mit voller Bildrate, im Video-Modus (zeitliches Tracking).
        # Ersetzt die frühere Einzelbild-Feinanalyse, deren Werte zwischen den Video-Frames sprangen.
        refined = 0
        if params.refine_key_phases and step > 1 and segs:
            wins = _merge_windows(plugin.refine_windows(segs, meta.fps), F)
            total = sum(b - a + 1 for a, b in wins)
            progress(0.66, f"Schwünge mit voller Bildrate ({total} Frames) …")
            starts = {a for a, _ in wins}
            inside = np.zeros(F, bool)
            for a, b in wins:
                inside[a: b + 1] = True
            frames = ((f, None) for f in range(F) if inside[f]) if provider.is_mock else iter_frames(proxy)
            for f, fr in frames:
                if f >= F:
                    break
                if not inside[f]:
                    continue
                if f in starts:
                    provider.begin_sequence()
                rgb = cv2.cvtColor(fr, cv2.COLOR_BGR2RGB) if fr is not None else None
                s = provider.detect_seq(rgb, f, int(round(f * 1000.0 / meta.fps)))
                _store(track, f, s)
                if s is not None:
                    club.update(f, fr)
                else:
                    track.lm[f] = np.nan
                    track.world[f] = np.nan
                    track.detected[f] = False
                refined += 1
                if refined % 60 == 0:
                    progress(0.66 + 0.14 * refined / max(total, 1), f"Volle Bildrate … {refined}/{total}")
            filled = track.filled()
            segs = plugin.detect_segments(filled, ctx)
    finally:
        provider.close()

    cam_info: dict = {"moved": False}
    if not provider.is_mock and segs:
        progress(0.75, "Kamerabewegung messen …")
        lead = int(0.8 * meta.fps)
        track.cam, cam_info = camera_motion(
            proxy, filled, _merge_windows([(a - lead, b) for a, b in plugin.refine_windows(segs, meta.fps)], F),
            club.body_px())
        if track.cam is not None:
            segs = plugin.detect_segments(track.filled(), ctx) or segs

    # Schläger: Bildbeobachtungen als geglätteter Winkel-Versatz zur Arm-Schätzung (ruhiger Pfad)
    filled = track.filled()
    track.club = fuse_club(filled, track.club, track.club_src, club.body_px(), params.handedness,
                           params.perspective)
    filled = track.filled()
    club_info: dict = {"method": "Arm-Schätzung + Bild-Linien (Kalman)", "fallback": True}
    if not provider.is_mock and segs and params.club_from_image:
        progress(0.78, "Schläger-Schaft in den Schwüngen verfolgen …")
        if ShaftNet.available():
            club_info = _track_club_net(proxy, segs, plugin, filled, track, club.body_px(),
                                        lambda x: progress(0.76 + 0.04 * x, "Schläger mit ShaftNet verfolgen …"))
        if club_info["fallback"]:       # Netz fehlt oder sieht zu wenig → ältere Linien-Suche
            club_info = {**_track_shaft(proxy, segs, plugin, filled, track, club.body_px(), params), "fallback": True}
            warnings.append("Schläger war im Video schlecht zu erkennen – sein Weg ist nur grob geschätzt.")
        filled = track.filled()
    if not provider.is_mock and segs:
        progress(0.8, "Rückschwung-Start am Schlägerkopf prüfen …")
        _refine_takeaways(proxy, segs, filled, club.body_px())
        if not club_info["fallback"]:       # braucht die Ruhelage vor dem (jetzt genauen) Start
            _refine_impact(segs, track, club.body_px())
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
    if segs and not provider.is_mock:
        cam_info["shift_cm"] = round(cam_info["shift_px"] / calib.px_per_cm, 1)
        if not cam_info["measured"]:
            warnings.append("Es ist unklar, ob sich die Kamera bewegt hat – Kopf- und Hüftbewegung sind unsicher. "
                            "Tipp: Handy auf ein Stativ stellen.")
        elif cam_info["shift_cm"] > 5:
            warnings.append(f"Die Kamera hat sich mitbewegt (etwa {cam_info['shift_cm']:.0f} cm). Das ist "
                            "herausgerechnet. Am genauesten misst die App mit einem Stativ.")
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
        "dense_frames": refined,
        "smoothing": {"method": "Seitentausch-Korrektur, Knochenlängen-Check, Kalman-RTS-Glätter",
                      **getattr(filled, "smoothing_info", {})},
        "camera": cam_info,
        "detection_rate": round(rate, 3),
        "joint_visibility": joint_q,
        "club": {
            "method": "Bildanalyse (Hough-Linien) mit Heuristik-Fallback" if params.club_from_image
            else "Heuristik (Führungsarm + Handgelenkwinkel)",
            "image_detected_share": round(float((club_src == 2).mean()) if len(club_src) else 0.0, 2),
            "shaft_tracking": club_info,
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
