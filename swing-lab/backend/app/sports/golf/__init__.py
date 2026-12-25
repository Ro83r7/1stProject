"""Golf – erste Sportart als Plugin."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from ...pipeline.calibration import Calibration
from ...pipeline.track import PoseTrack
from ..base import AnalysisContext, MetricDef, Segment, SportPlugin
from . import feedback as fb
from . import metrics as gm
from . import phases

_DIR = Path(__file__).parent

METRICS = [
    MetricDef("spine_angle", "Rückenwinkel beim Ansprechen (Spine Angle)", "Rückenwinkel", "°", 0, True, 0.8,
              "Wie weit du dich beim Hinstellen nach vorn beugst.", "down_the_line"),
    MetricDef("spine_change", "Haltung halten bis zum Ball (Spine-Angle-Änderung)", "Haltung halten", "°", 0,
              True, 1.0, "Wie stark sich deine Vorbeuge bis zum Treffen ändert. Weniger ist besser.",
              "down_the_line"),
    MetricDef("knee_flex", "Kniebeugung (Knee Bend)", "Knie", "°", 0, True, 0.6,
              "Wie stark deine Knie beim Ansprechen gebeugt sind.", "down_the_line"),
    MetricDef("head_move", "Kopfbewegung bis zum Treffmoment", "Kopf", "cm", 1, True, 1.2,
              "Wie weit dein Kopf wandert. Weniger ist besser.", "face_on"),
    MetricDef("hip_turn", "Hüftdrehung am Top (Hip Turn)", "Hüfte", "°", 0, True, 0.8,
              "Wie weit sich deine Hüfte beim Ausholen dreht (grobe Schätzung aus 1 Kamera).", "any", estimate=True),
    MetricDef("shoulder_turn", "Schulterdrehung am Top", "Schultern", "°", 0, True, 1.0,
              "Wie weit sich deine Schultern beim Ausholen drehen (grobe Schätzung aus 1 Kamera).", "any",
              estimate=True),
    MetricDef("tempo_ratio", "Rhythmus Rückschwung : Abschwung (Tempo)", "Tempo", ":1", 1, True, 1.2,
              "Wie viel länger das Ausholen dauert als der Schwung zum Ball. Profis: etwa 3:1 bis 4:1.", "any"),
    MetricDef("backswing_s", "Dauer Rückschwung", "Rückschwung", "s", 2, False, 0.0,
              "Zeit vom Start bis oben (bei Zeitlupen-Videos nicht aussagekräftig).", "any"),
    MetricDef("downswing_s", "Dauer Abschwung", "Abschwung", "s", 2, False, 0.0,
              "Zeit von oben bis zum Ball.", "any"),
    MetricDef("hand_path", "Handweg im Rückschwung", "Handweg", "cm", 0, False, 0.0,
              "Wie weit deine Hände vom Start bis oben reisen – ein Maß für die Weite des Schwungs "
              "(Schätzung aus 1 Kamera, eher zu klein).", "any"),
    MetricDef("plane_p5", "Schaft-Ebene im Abschwung (P5) gegenüber dem Ansprechen", "Ebene P5", "°", 0, False, 0.0,
              "Plus heißt: Der Schläger kommt steiler herunter, als er am Ball stand. Minus heißt flacher.",
              "down_the_line"),
    MetricDef("plane_impact", "Schaftwinkel am Ball gegenüber dem Ansprechen", "Schaft am Ball", "°", 0, False, 0.0,
              "Wie viel steiler der Schläger beim Treffen steht als beim Hinstellen. Ein paar Grad sind normal.",
              "down_the_line"),
    MetricDef("hip_shift", "Hüfte zum Ball geschoben (Early Extension)", "Hüfte zum Ball", "cm", 0, False, 0.0,
              "Wie weit deine Hüfte bis zum Treffen Richtung Ball wandert. Weniger lässt den Armen mehr Platz.",
              "down_the_line"),
    MetricDef("wrist_lag", "Handgelenk-Winkel im Abschwung (P5)", "Winkel P5", "°", 0, False, 0.0,
              "Winkel zwischen Unterarm und Schläger, wenn der Arm waagerecht ist. Kleiner heißt mehr „Lag“.",
              "face_on"),
]


class GolfPlugin(SportPlugin):
    id = "golf"
    name = "Golf"
    segment_noun = "Schwung"
    still_events = ("address", "top", "impact")
    event_labels = {"address": "Ansprechen", "takeaway": "Start", "top": "Top", "impact": "Treffmoment",
                    "finish": "Finish", "end": "Ende"}
    session_top_metrics = ("tempo_ratio", "head_move", "hip_turn")
    panel_metrics = ("spine_angle", "knee_flex", "head_move", "hip_turn", "shoulder_turn")
    # ab welchem Ereignis ein Check im Video "feststeht"
    metric_events = {"spine_angle": "takeaway", "knee_flex": "takeaway", "hip_turn": "top",
                     "shoulder_turn": "top", "head_move": "impact", "spine_change": "impact",
                     "tempo_ratio": "impact"}

    def metric_defs(self) -> list[MetricDef]:
        return METRICS

    def detect_segments(self, track: PoseTrack, ctx: AnalysisContext) -> list[Segment]:
        return phases.detect_swings(track)

    def refine_windows(self, segments: list[Segment], fps: float) -> list[tuple[int, int]]:
        """Ganzer Schwung (kurz vor Ansprechen bis nach dem Finish) mit voller Bildrate."""
        return [(s.events["address"] - int(0.3 * fps), s.events["end"] + int(0.5 * fps)) for s in segments]

    def series(self, track: PoseTrack, calib: Calibration, ctx: AnalysisContext) -> dict[str, np.ndarray]:
        return gm.series(track, calib, ctx)

    def compute_metrics(self, track, seg, calib, ctx, series):
        return gm.compute(track, seg, calib, ctx, series)

    def live_values(self, series, frame, seg, fps: float = 30.0):
        return gm.live(series, frame, seg, fps)

    def phase_at(self, seg, frame):
        return phases.phase_at(seg, frame)

    def references(self) -> dict:
        return json.loads((_DIR / "references.json").read_text(encoding="utf-8"))

    def pro_profiles(self) -> dict:
        return json.loads((_DIR / "pros.json").read_text(encoding="utf-8"))

    def drills(self) -> dict:
        return fb.DRILLS

    def feedback(self, evaluation: dict, ctx: AnalysisContext) -> dict:
        defs = {m.id: m for m in METRICS}

        def fmt(mid, v):
            return defs[mid].fmt(v)
        out = fb.build(evaluation, defs, fmt)
        out["main_difference"] = fb.main_difference(evaluation.get("best_swing"), evaluation.get("worst_swing"),
                                                    evaluation["references"]["metrics"], defs, fmt)
        return out
