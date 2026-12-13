"""Referenzwerte (Pro-Vergleich) – austauschbare Provider.

* ``LocalReferenceProvider`` (MVP): JSON im Plugin, optional pro Mandant überschrieben
  unter ``tenants/<id>/references/<sport>.json`` (Coach kann eigene Werte pflegen).
* ``WebResearchReferenceProvider`` (Phase 2, PLATZHALTER): recherchiert aktuelle
  Studien-/Tour-Daten live, speichert sie mit Quelle + Abrufdatum als neue Version.
"""
from __future__ import annotations

import copy
import json
from abc import ABC, abstractmethod

from ..core.storage import get_storage, tenant_key
from ..sports.base import SportPlugin


class ReferenceProvider(ABC):
    name: str

    @abstractmethod
    def get(self, tenant_id: str, plugin: SportPlugin) -> dict: ...


class LocalReferenceProvider(ReferenceProvider):
    name = "local"

    def get(self, tenant_id: str, plugin: SportPlugin) -> dict:
        refs = copy.deepcopy(plugin.references())
        refs["provider"] = "Lokal (Plugin-Datei)"
        key = tenant_key(tenant_id, "references", f"{plugin.id}.json")
        st = get_storage()
        if st.exists(key):
            override = json.loads(st.read_bytes(key))
            for mid, vals in override.get("metrics", {}).items():
                refs["metrics"].setdefault(mid, {}).update(vals)
            refs["sources"].update(override.get("sources", {}))
            refs["provider"] = "Lokal + Mandanten-Override"
        return refs

    def save_override(self, tenant_id: str, plugin: SportPlugin, data: dict) -> None:
        key = tenant_key(tenant_id, "references", f"{plugin.id}.json")
        get_storage().save_bytes(key, json.dumps(data, ensure_ascii=False, indent=2).encode())


class WebResearchReferenceProvider(ReferenceProvider):  # pragma: no cover – Phase 2
    name = "web"

    def get(self, tenant_id: str, plugin: SportPlugin) -> dict:
        raise NotImplementedError("Live-Web-Recherche der Referenzwerte ist für Phase 2 geplant.")


def get_reference_provider() -> LocalReferenceProvider:
    return LocalReferenceProvider()
