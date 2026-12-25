"""Sportart-Plugin-Interface.

Eine Sportart liefert: Segmentierung (Schwünge/Wiederholungen), Messwerte,
Referenzen (Pro-Bereiche), Feedback-Texte und Drills. Pipeline, Exporte, API und
UI sind sportartneutral und arbeiten nur mit diesen Strukturen.
Neue Sportart (Phase 2+, z. B. Tennis-Aufschlag, Baseball-Swing):
``sports/<id>/__init__.py`` mit einer ``SportPlugin``-Unterklasse + Registrierung
in ``sports/registry.py``.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass, field
from typing import Any

import numpy as np

from ..pipeline.calibration import Calibration
from ..pipeline.track import PoseTrack


@dataclass
class MetricDef:
    id: str
    label: str           # verständlicher Name (DE)
    short: str           # kurzer Name für Video-Panel/Tabellen
    unit: str            # "°", "cm", ":1", "s"
    decimals: int = 0
    rated: bool = True   # fließt in Ampel/Score ein
    weight: float = 1.0
    kid_text: str = ""   # Erklärung in einfacher Sprache
    best_view: str = ""  # face_on | down_the_line | any
    estimate: bool = False   # nur grob geschätzt → wird nur Haupttipp, wenn alle gemessenen Werte grün sind

    def fmt(self, v: float | None) -> str:
        if v is None or (isinstance(v, float) and np.isnan(v)):
            return "–"
        s = f"{v:.{self.decimals}f}".replace(".", ",")
        return f"{s}{self.unit}" if self.unit in ("°", ":1") else f"{s} {self.unit}"

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class Segment:
    index: int
    events: dict[str, int]          # z. B. address, takeaway, top, impact, finish, end
    confidence: float = 1.0
    notes: list[str] = field(default_factory=list)
    fine: dict[str, float] = field(default_factory=dict)   # Ereignisse mit Bruchteil-Frame-Genauigkeit

    @property
    def start(self) -> int:
        return min(self.events.values())

    @property
    def end(self) -> int:
        return max(self.events.values())

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "Segment":
        return cls(index=d["index"], events={k: int(v) for k, v in d["events"].items()},
                   confidence=d.get("confidence", 1.0), notes=d.get("notes", []), fine=d.get("fine", {}))


@dataclass
class AnalysisContext:
    perspective: str = "face_on"
    handedness: str = "right"
    mode: str = "clip"
    height_cm: float = 180.0


class SportPlugin(ABC):
    id: str
    name: str
    segment_noun: str = "Wiederholung"       # Golf: "Schwung"
    still_events: tuple[str, ...] = ()
    event_labels: dict[str, str] = {}
    session_top_metrics: tuple[str, ...] = ()
    panel_metrics: tuple[str, ...] = ()
    metric_events: dict[str, str] = {}

    @abstractmethod
    def metric_defs(self) -> list[MetricDef]: ...

    def pro_profiles(self) -> dict:
        """Pro-Vorbilder für den Körperbau-Vergleich (optional je Sportart)."""
        return {"pros": [], "sources": {}, "build_scale": {}}

    @abstractmethod
    def detect_segments(self, track: PoseTrack, ctx: AnalysisContext) -> list[Segment]: ...

    def refine_windows(self, segments: list[Segment], fps: float) -> list[tuple[int, int]]:
        return []

    @abstractmethod
    def series(self, track: PoseTrack, calib: Calibration, ctx: AnalysisContext) -> dict[str, np.ndarray]:
        """Zeitreihen pro Frame (für Live-Werte im Video)."""

    @abstractmethod
    def compute_metrics(self, track: PoseTrack, seg: Segment, calib: Calibration, ctx: AnalysisContext,
                        series: dict[str, np.ndarray]) -> dict[str, Any]: ...

    @abstractmethod
    def live_values(self, series: dict[str, np.ndarray], frame: int, seg: Segment | None,
                    fps: float = 30.0) -> dict[str, float]: ...

    @abstractmethod
    def phase_at(self, seg: Segment | None, frame: int) -> str: ...

    @abstractmethod
    def references(self) -> dict: ...

    @abstractmethod
    def drills(self) -> dict: ...

    @abstractmethod
    def feedback(self, evaluation: dict, ctx: AnalysisContext) -> dict: ...

    def metric(self, mid: str) -> MetricDef:
        for m in self.metric_defs():
            if m.id == mid:
                return m
        raise KeyError(mid)
