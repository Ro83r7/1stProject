"""Regelbasiertes Coaching-Feedback (Deutsch, so einfach, dass es ein 12-Jähriger versteht).

Phase 2: ``FeedbackProvider`` mit LLM-Formulierung (z. B. Claude) – die Regeln hier
liefern dann die Fakten, das Modell nur die Sprache. Keine medizinischen Ratschläge.
"""
from __future__ import annotations

import json
from pathlib import Path

DRILLS = json.loads((Path(__file__).parent / "drills.json").read_text(encoding="utf-8"))

STRENGTH = {
    "spine_angle": "Deine Haltung beim Ansprechen ist super: Du beugst dich schön aus der Hüfte nach vorn.",
    "spine_change": "Du bleibst bis zum Ball in deiner Haltung. Das macht deine Treffer gleichmäßig.",
    "knee_flex": "Deine Knie sind locker gebeugt – du stehst sportlich und stabil.",
    "head_move": "Dein Kopf bleibt schön ruhig. So triffst du den Ball sauberer.",
    "hip_turn": "Deine Hüfte dreht genau richtig mit – das gibt dir Kraft.",
    "shoulder_turn": "Du drehst die Schultern weit auf – so holst du dir viel Schwung.",
    "tempo_ratio": "Dein Rhythmus passt: ruhig zurück, schnell durch – wie bei den Profis.",
}

FIX = {
    ("spine_angle", "low"): "Beug dich beim Ansprechen etwas mehr aus der Hüfte nach vorn: Po nach hinten, Rücken gerade.",
    ("spine_angle", "high"): "Stell dich beim Ansprechen etwas aufrechter hin – nicht so tief über den Ball beugen.",
    ("spine_change", "high"): "Bleib in deiner Vorbeuge, bis du den Ball getroffen hast. Nicht vorher aufrichten!",
    ("knee_flex", "low"): "Beug die Knie ein bisschen mehr – so wie kurz vor einem kleinen Sprung.",
    ("knee_flex", "high"): "Beug die Knie etwas weniger. Du sitzt zu tief – wie auf einem Stuhl.",
    ("head_move", "high"): "Halte deinen Kopf ruhiger. Stell dir vor, dein Kopf steckt in einem Ring.",
    ("hip_turn", "low"): "Dreh deine Hüfte beim Ausholen etwas mehr mit.",
    ("hip_turn", "high"): "Dreh die Hüfte etwas weniger – die Schultern sollen mehr drehen als die Hüfte.",
    ("shoulder_turn", "low"): "Dreh die Schultern weiter auf – bis dein Rücken zum Ziel zeigt.",
    ("shoulder_turn", "high"): "Hol nicht ganz so weit aus. Dreh nur, bis dein Rücken zum Ziel zeigt.",
    ("tempo_ratio", "low"): "Schwing langsamer zurück. Zähl im Kopf „eins-zwei-drei“ nach oben und „vier“ zum Ball.",
    ("tempo_ratio", "high"): "Mach oben keine Pause. Schwing flüssig zurück und dann zügig zum Ball.",
}

SIMPLE_NAME = {
    "spine_angle": "deine Haltung beim Ansprechen", "spine_change": "das Halten deiner Haltung",
    "knee_flex": "deine Kniebeugung", "head_move": "dein ruhiger Kopf", "hip_turn": "deine Hüftdrehung",
    "shoulder_turn": "deine Schulterdrehung", "tempo_ratio": "dein Rhythmus",
}

BETTER = {
    "head_move": "blieb dein Kopf ruhiger",
    "tempo_ratio": "war dein Rhythmus näher an dem der Profis",
    "hip_turn": "hat deine Hüfte besser gedreht",
    "shoulder_turn": "hast du die Schultern besser aufgedreht",
    "spine_change": "bist du besser in deiner Haltung geblieben",
    "knee_flex": "waren deine Knie besser gebeugt",
    "spine_angle": "war deine Haltung beim Ansprechen besser",
}

COMPARE = {
    "spine_angle": "Haltung: Du beugst dich {v} nach vorn – gute Spieler etwa {pro}.",
    "spine_change": "Haltung halten: Deine Vorbeuge ändert sich um {v} – bei Profis nur etwa {pro}.",
    "knee_flex": "Knie: Deine Knie sind {v} gebeugt – bei guten Spielern etwa {pro}.",
    "head_move": "Kopf: Dein Kopf wandert {v} – bei Profis nur etwa {pro}.",
    "hip_turn": "Hüfte: Du drehst die Hüfte {v} – Profis etwa {pro}.",
    "shoulder_turn": "Schultern: Du drehst die Schultern {v} – Profis etwa {pro}.",
}


def _slow_downswing(values: dict) -> bool:
    """Verhältnis zu klein, obwohl der Rückschwung normal lang ist → der Abschwung ist zu langsam.
    Tour-Spieler: Rückschwung etwa 0,75–0,9 s, Abschwung etwa 0,23–0,25 s (nur bei Echtzeit-Videos sinnvoll)."""
    b, d = values.get("backswing_s"), values.get("downswing_s")
    return bool(b and d and 0.7 <= b <= 1.5 and d > 0.27)


def _tempo_line(values: dict, fmt) -> str:
    v = values.get("tempo_ratio")
    if v is None:
        return "Rhythmus: Konnte nicht gemessen werden."
    if 2.8 <= v <= 4.3:
        q = "Das passt richtig gut!"
    elif v > 4.3:
        q = "Dein Rückschwung ist also eher langsam."
    elif _slow_downswing(values):
        q = "Dein Ausholen ist gut, zum Ball darfst du schneller werden."
    else:
        q = "Dein Rückschwung ist also etwas schnell."
    return f"Rhythmus: Du schwingst {fmt('tempo_ratio', v)} – die Profis etwa 3:1 bis 4:1. {q}"


def build(evaluation: dict, metric_defs: dict, fmt) -> dict:
    ratings: dict = evaluation["session_ratings"]
    values: dict = evaluation["session_values"]
    rated = [m for m, r in ratings.items() if r["rating"] in ("green", "yellow", "red")]

    # 2 Stärken: grüne Werte mit größter Nähe zum Pro-Wert, sonst beste gelbe
    def closeness(m):
        return ratings[m]["norm_dev"]
    greens = sorted([m for m in rated if ratings[m]["rating"] == "green"], key=closeness)
    yellows = sorted([m for m in rated if ratings[m]["rating"] == "yellow"], key=closeness)
    strengths = []
    for m in greens[:2]:
        strengths.append({"metric": m, "text": STRENGTH[m]})
    for m in yellows:
        if len(strengths) >= 2:
            break
        strengths.append({"metric": m, "text": f"Auf gutem Weg: {SIMPLE_NAME.get(m, metric_defs[m].short)} – fast schon im grünen Bereich."})
    if not strengths:
        strengths.append({"metric": None, "text": "Du hast den Mut, deinen Schwung zu filmen – das ist der erste Schritt!"})

    # 1 wichtigster Fix: gemessen vor geschätzt, dann rot vor gelb, gewichtet nach Wichtigkeit und Abstand
    def severity(m):
        r = ratings[m]
        base = {"red": 2.0, "yellow": 1.0, "green": 0.0}[r["rating"]]
        return base + min(r["norm_dev"], 3.0) * 0.3 + metric_defs[m].weight * 0.2
    cands = sorted([m for m in rated if ratings[m]["rating"] != "green"],
                   key=lambda m: (not metric_defs[m].estimate, severity(m)), reverse=True)
    if cands:
        m = cands[0]
        d = ratings[m]["direction"]
        fix = {"metric": m, "direction": d, "text": FIX.get((m, d), f"Arbeite an: {metric_defs[m].label}."),
               "rating": ratings[m]["rating"]}
        if (m, d) == ("tempo_ratio", "low") and _slow_downswing(values):
            fix["text"] = "Hol so ruhig aus wie jetzt. Werde dann bis zum Ball immer schneller, die Hüfte startet zuerst."
    elif rated:
        m = max(rated, key=closeness)
        fix = {"metric": m, "direction": ratings[m]["direction"], "rating": "green",
               "text": "Alles im grünen Bereich! Mach die Drills, damit es so bleibt."}
    else:
        fix = {"metric": None, "direction": None, "rating": None,
               "text": "Noch keine Messwerte – bitte ein Video mit ganzem Körper aufnehmen."}

    # Stil-Vergleich: 2 Zeilen (Rhythmus + größte sonstige Abweichung)
    line1 = _tempo_line(values, fmt)
    others = [m for m in rated if m != "tempo_ratio" and m in COMPARE]
    if others:
        m = max(others, key=lambda m: (not metric_defs[m].estimate, closeness(m)))
        line2 = COMPARE[m].format(v=fmt(m, values[m]), pro=fmt(m, ratings[m]["pro"]))
    else:
        line2 = "Weitere Vergleiche brauchen ein Video, auf dem der ganze Körper gut zu sehen ist."

    # 3 Drills für nächste Woche
    drills, seen = [], set()

    def add(lst):
        for d in lst:
            if d["id"] not in seen and len(drills) < 3:
                drills.append(d)
                seen.add(d["id"])
                return True
        return False
    order = cands + [m for m in rated if m not in cands]
    if fix["metric"] and fix.get("direction") in ("low", "high"):
        lst = DRILLS.get(fix["metric"], {}).get(fix["direction"], [])
        add(lst)
        add(lst)
    for m in order:
        if m == fix["metric"]:
            continue
        if ratings[m]["direction"] in ("low", "high"):
            add(DRILLS.get(m, {}).get(ratings[m]["direction"], []))
        if len(drills) >= 2:
            break
    while len(drills) < 3 and add(DRILLS["_general"]):
        pass

    return {"strengths": strengths[:2], "fix": fix, "style": [line1, line2], "drills": drills[:3]}


def main_difference(best: dict, worst: dict, ratings_ref: dict, metric_defs: dict, fmt) -> str:
    if best is None or worst is None or best["index"] == worst["index"]:
        return "Nur ein Schwung erkannt – für den Vergleich bester/schwächster Schwung mehrere Schwünge aufnehmen."
    best_m, best_d = None, 0.0
    for m, ref in ratings_ref.items():
        vb, vw = best["values"].get(m), worst["values"].get(m)
        if vb is None or vw is None or m not in BETTER:
            continue
        width = max(ref["green"][1] - ref["green"][0], 1e-6)
        d = abs(vb - vw) / width
        if d > best_d:
            best_m, best_d = m, d
    if best_m is None:
        return "Bester und schwächster Schwung unterscheiden sich kaum."
    vb, vw = best["values"][best_m], worst["values"][best_m]
    return (f"Beim besten Schwung (#{best['index'] + 1}) {BETTER[best_m]} "
            f"({fmt(best_m, vb)} statt {fmt(best_m, vw)} bei #{worst['index'] + 1}).")
