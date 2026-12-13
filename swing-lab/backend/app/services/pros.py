"""Pro-Vorbilder: Körperbau-Ähnlichkeit + Vergleich mit dem eigenen Schwung.

Die Ähnlichkeit (0–100 %) ergibt sich aus Körpergröße, Statur und Armlänge (Spannweite ÷ Größe).
Die Schlaghand zählt nicht – Linkshänder werden für den Vergleich gespiegelt; Linkshänder-Pros
sind zusätzlich ohne Spiegelung direkt vergleichbar.

Wichtig: Für einzelne Pros gibt es öffentlich kaum verlässliche Messwerte (Grad, Tempo).
Der Vergleich nutzt deshalb die Tour-Referenzwerte für die Ampel und zeigt die
Pro-Merkmale nur dort als Zahl, wo eine Quelle eine Zahl nennt.
"""
from __future__ import annotations

import copy
import json
import math

from ..core.storage import get_storage, tenant_key
from ..sports.base import SportPlugin

W_HEIGHT, W_BUILD, W_LIMBS, W_HAND = 0.5, 0.3, 0.15, 0.05
LONG_LIMBS_APE = 1.02  # Spannweite ≥ 102 % der Größe gilt als "lange Arme"


def load(tenant_id: str | None, plugin: SportPlugin) -> dict:
    data = copy.deepcopy(plugin.pro_profiles())
    if tenant_id:
        key = tenant_key(tenant_id, "references", f"{plugin.id}_pros.json")
        st = get_storage()
        if st.exists(key):
            extra = json.loads(st.read_bytes(key))
            by_id = {p["id"]: p for p in data.get("pros", [])}
            for p in extra.get("pros", []):
                by_id[p["id"]] = {**by_id.get(p["id"], {}), **p}
            data["pros"] = list(by_id.values())
            data.setdefault("sources", {}).update(extra.get("sources", {}))
    return data


def _limbs_long(player) -> bool | None:
    ws = getattr(player, "wingspan_cm", None)
    if not ws or not player.height_cm:
        return None
    return ws / player.height_cm >= LONG_LIMBS_APE


def similarity(player, pro: dict, scale: dict) -> tuple[float, list[str]]:
    reasons: list[str] = []
    dh = pro["height_cm"] - player.height_cm
    s_h = math.exp(-(dh / 7.0) ** 2)
    reasons.append(f"{pro['height_cm']} cm ({'+' if dh > 0 else ''}{dh:.0f} cm zu dir)" if dh else
                   f"{pro['height_cm']} cm – gleich groß wie du")

    pb = getattr(player, "build", "") or ""
    if pb in scale and pro.get("build") in scale:
        diff = abs(scale[pb]["rank"] - scale[pro["build"]]["rank"])
        s_b = max(0.1, 1.0 - 0.35 * diff)
        if diff == 0:
            reasons.append(f"Statur gleich ({scale[pb]['label']})")
        else:
            reasons.append(f"Statur {scale[pro['build']]['label']}")
    else:
        s_b = 0.6  # unbekannt → neutral

    ll = _limbs_long(player)
    if ll is None:
        s_l = 0.6
    else:
        s_l = 1.0 if ll == bool(pro.get("long_limbs")) else 0.35
        if ll and pro.get("long_limbs"):
            reasons.append("lange Arme wie du")

    same_hand = pro.get("handedness") == getattr(player, "handedness", "right")
    s_hand = 1.0 if same_hand else 0.5
    if same_hand and pro.get("handedness") == "left":
        reasons.append("Linkshänder wie du – ohne Spiegeln vergleichbar")

    score = W_HEIGHT * s_h + W_BUILD * s_b + W_LIMBS * s_l + W_HAND * s_hand
    return round(100 * score), reasons


def matches(player, data: dict) -> list[dict]:
    scale = data.get("build_scale", {})
    out = []
    for pro in data.get("pros", []):
        score, reasons = similarity(player, pro, scale)
        out.append({"id": pro["id"], "name": pro["name"], "handedness": pro["handedness"],
                    "height_cm": pro["height_cm"], "build": scale.get(pro.get("build"), {}).get("label", ""),
                    "verified": bool(pro.get("verified")), "summary": pro.get("summary", ""),
                    "match": score, "reasons": reasons})
    out.sort(key=lambda m: -m["match"])
    return out


def _body_tips(player) -> list[str]:
    tips = []
    if player.height_cm >= 185:
        tips.append("Große Spieler stehen meist etwas weiter vom Ball weg und schwingen steiler – "
                    "das ist normal, kein Fehler.")
    if _limbs_long(player):
        tips.append("Lange Arme sind ein Vorteil für einen weiten Schwungbogen: lieber breit ausholen "
                    "als die Arme früh anwinkeln.")
    return tips


def compare(player, evaluation: dict | None, plugin: SportPlugin, tenant_id: str | None = None) -> dict | None:
    """Vorbild (gewählt oder bester Körperbau-Match) + Vergleich mit den eigenen Werten."""
    data = load(tenant_id, plugin)
    ranked = matches(player, data)
    if not ranked:
        return None
    chosen_id = getattr(player, "role_model", "") or ""
    pick = next((m for m in ranked if m["id"] == chosen_id), ranked[0])
    pro = next(p for p in data["pros"] if p["id"] == pick["id"])
    sources = data.get("sources", {})

    lines = []
    if evaluation:
        sv = evaluation.get("session_values", {})
        ratings = evaluation.get("session_ratings", {})
        defs = {m.id: m for m in plugin.metric_defs()}
        for t in pro.get("traits", []):
            mid = t.get("metric")
            line = {"metric": mid, "pro_text": t["text"], "source": sources.get(t.get("source"), {})}
            if mid in defs:
                v = sv.get(mid)
                line["label"] = defs[mid].short
                line["you"] = defs[mid].fmt(v) if v is not None else "–"
                line["rating"] = (ratings.get(mid) or {}).get("rating")
                if t.get("value_cm") and v is not None:
                    line["you_vs_pro"] = (f"Deine {defs[mid].short}-Schätzung: {defs[mid].fmt(v)} aus 1 Kamera – "
                                          f"nicht direkt mit den {t['value_cm']} cm (3D-Messung) vergleichbar. "
                                          "Gut geeignet, um deine eigenen Schwünge untereinander zu vergleichen.")
            lines.append(line)

    lefty = getattr(player, "handedness", "right") == "left"
    if lefty and pro["handedness"] == "right":
        mirror = (f"Du schlägst links, {pro['name']} rechts: Für den Bildvergleich das Video "
                  "„gespiegelt“ exportieren – dann schwingst du in dieselbe Richtung.")
    elif not lefty and pro["handedness"] == "left":
        mirror = (f"{pro['name']} schlägt links: Für den Bildvergleich das Video „gespiegelt“ "
                  "exportieren.")
    else:
        mirror = ""

    return {
        "pro": {"id": pro["id"], "name": pro["name"], "handedness": pro["handedness"],
                "height_cm": pro["height_cm"], "weight_kg": pro.get("weight_kg"), "summary": pro.get("summary", ""),
                "verified": bool(pro.get("verified")),
                "sources": [sources[s] for s in pro.get("sources", []) if s in sources]},
        "chosen": bool(chosen_id) and chosen_id == pro["id"],
        "match": pick["match"],
        "reasons": pick["reasons"],
        "lines": lines,
        "mirror_hint": mirror,
        "body_tips": _body_tips(player),
        "alternatives": [m for m in ranked if m["id"] != pro["id"]][:3],
        "note": ("Körperbau-Ähnlichkeit aus Größe, Statur und Armlänge. Die Ampel vergleicht weiter mit "
                 "Tour-Referenzwerten – für einzelne Pros gibt es kaum öffentlich verlässliche Messwerte."),
    }
