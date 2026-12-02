#!/usr/bin/env python3
"""Lädt die Happy-100-Daten PRIVAT in Day Lab (Supabase, nur mit dem Sync-Code lesbar).
Nichts davon landet im öffentlichen Repo.

- supplement_stack: supplement-stack.json unverändert (Quelle gen_supplement_stack.py,
  führend ist die Vault-Notiz Supplement-Routine.md). Wird vorher auf Konsistenz geprüft.
- training: aus trainingsplan-2027.json abgeleitet: Einheiten und Status-Vorauswahl je Datum
  (strength → kraft, vo2-Lauf → intervall, recovery oder Tag ohne Lauf/Kraft → ruhe), Wochen-Infos.

Sync-Code: Umgebungsvariable DAYLAB_SYNC_CODE oder Datei ~/.config/daylab/sync_code (nicht ins Repo!).
Aufruf:  python3 day-lab/tools/sync_happy100.py [--dry-run] ["/Pfad/zu/Happy 100/app"]
"""
import json, os, sys, datetime as dt, pathlib, urllib.request

URL = "https://njipzdfnzpiremmbimty.supabase.co/rest/v1/rpc/daylab_ext_put"
KEY = "sb_publishable_Pp5YaHkVOPpYI9PnzMtHsQ_Wq8kMevf"   # öffentlicher Publishable Key
args = [a for a in sys.argv[1:] if a != "--dry-run"]
DRY = "--dry-run" in sys.argv
SRC = pathlib.Path(args[0] if args else "/Users/robertsang/Documents/Claude/Projects/Happy 100/app")

# --- Supplement-Stack prüfen
stack = json.loads((SRC / "supplement-stack.json").read_text(encoding="utf-8"))
for k in ("status_modes", "slots", "items"):
    assert isinstance(stack.get(k), list) and stack[k], f"supplement-stack.json: '{k}' fehlt/leer"
ids = [i["id"] for i in stack["items"]]
assert len(ids) == len(set(ids)), "doppelte Item-IDs"
st_ids = {s["id"] for s in stack["status_modes"]}
slot_ids = {s["id"] for s in stack["slots"]}
for i in stack["items"]:
    assert i["slot"] in slot_ids, f"{i['id']}: unbekannter Slot {i['slot']}"
    for s in i.get("show_when", []) + i.get("hide_when", []):
        assert s in st_ids, f"{i['id']}: unbekannter Status {s}"

# --- Trainingsplan ableiten
plan = json.loads((SRC / "trainingsplan-2027.json").read_text(encoding="utf-8"))
types = {t["id"]: t for t in plan["session_types"]}
def status_for(sessions):
    st = set()
    for sid in sessions:
        t = types.get(sid, {})
        if t.get("category") == "strength": st.add("kraft")
        elif t.get("category") == "run" and t.get("zone") == "vo2": st.add("intervall")
        elif t.get("category") == "recovery": st.add("ruhe")
    if not any(types.get(s, {}).get("category") in ("run", "strength") for s in sessions):
        st.add("ruhe")
    return sorted(st & st_ids)

WD = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
tpl = plan["week_template"]
days, weeks = {}, []
for w in plan["schedule"]:
    key = "weeks_1_8" if w["week"] <= 8 else "weeks_9_48"
    weeks.append({"w": w["week"], "start": w["start"], "end": w["end"], "phase": w.get("phase"),
                  "q": w.get("quality"), "deload": bool(w.get("deload")), "km": w.get("total_km"), "note": w.get("note")})
    d, end = dt.date.fromisoformat(w["start"]), dt.date.fromisoformat(w["end"])
    while d <= end:
        s = list(tpl[key].get(WD[d.weekday()], []))
        days[d.isoformat()] = {"s": s, "st": status_for(s)}
        d += dt.timedelta(days=1)
training = {
    "plan_updated": plan.get("updated"), "generated": dt.date.today().isoformat(),
    "types": {k: {"n": t.get("name"), "c": t.get("category"), "m": bool(t.get("mandatory")),
                  "min": t.get("duration_min")} for k, t in types.items()},
    "daily": tpl.get("daily", []),
    "phases": {p["id"]: p.get("name") for p in plan.get("phases", [])},
    "rules": [{k: r.get(k) for k in ("id", "severity", "signal", "action")} for r in plan.get("rules", [])],
    "weeks": weeks, "days": days}

# --- Hochladen
def code():
    c = os.environ.get("DAYLAB_SYNC_CODE")
    f = pathlib.Path.home() / ".config/daylab/sync_code"
    if not c and f.exists(): c = f.read_text().strip()
    if not c: sys.exit("Sync-Code fehlt: DAYLAB_SYNC_CODE setzen oder ~/.config/daylab/sync_code anlegen")
    return c
def put(kind, data):
    body = json.dumps({"p_code": code(), "p_kind": kind, "p_data": data}).encode()
    req = urllib.request.Request(URL, data=body, method="POST",
                                 headers={"apikey": KEY, "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=20) as r:
        assert r.status in (200, 204), r.status

sizes = {k: len(json.dumps(v)) for k, v in (("supplement_stack", stack), ("training", training))}
if DRY:
    print("dry-run ok:", sizes, f"{len(ids)} Items, {len(days)} Tage"); sys.exit()
put("supplement_stack", stack)
put("training", training)
print(f"ok: hochgeladen {sizes} – {len(ids)} Items, {len(days)} Tage Training")
