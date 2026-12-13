from __future__ import annotations

from .base import SportPlugin
from .golf import GolfPlugin

_PLUGINS: dict[str, SportPlugin] = {p.id: p for p in [GolfPlugin()]}
# Phase 2: weitere Sportarten hier registrieren (oder per Entry-Points laden)
PLANNED = [{"id": "tennis", "name": "Tennis (Aufschlag)"}, {"id": "baseball", "name": "Baseball (Swing)"}]


def get_sport(sport_id: str) -> SportPlugin:
    if sport_id not in _PLUGINS:
        raise KeyError(f"Sportart '{sport_id}' nicht verfügbar")
    return _PLUGINS[sport_id]


def list_sports() -> list[dict]:
    return [{"id": p.id, "name": p.name, "available": True} for p in _PLUGINS.values()] + \
           [{**p, "available": False} for p in PLANNED]
