"""Stufe 2 – Bewertung (sportartneutral): Messwerte je Schwung → Ampel → Score → Feedback → Session-Statistik."""
from __future__ import annotations

import dataclasses
import math
import statistics

import numpy as np

from ..pipeline.calibration import Calibration
from ..pipeline.track import PoseTrack
from ..sports.base import AnalysisContext, Segment, SportPlugin

POINTS = {"green": 100.0, "yellow": 60.0, "red": 20.0}


def label_for(score: float | None) -> str:
    if score is None:
        return "–"
    return "Good" if score >= 75 else ("Okay" if score >= 55 else "Poor")


def rate(value: float | None, ref: dict | None) -> dict:
    if value is None or ref is None or not math.isfinite(value):
        return {"rating": "na", "direction": "na", "pro": ref.get("pro") if ref else None, "norm_dev": 0.0}
    g, y = ref["green"], ref["yellow"]
    if g[0] <= value <= g[1]:
        rating = "green"
    elif y[0] <= value <= y[1]:
        rating = "yellow"
    else:
        rating = "red"
    direction = "ok" if rating == "green" else ("low" if value < g[0] else "high")
    width = max(g[1] - g[0], 1e-6)
    return {"rating": rating, "direction": direction, "pro": ref.get("pro"),
            "norm_dev": round(abs(value - ref.get("pro", (g[0] + g[1]) / 2)) / width, 3)}


def score_swing(values: dict, refs: dict, plugin: SportPlugin) -> tuple[float | None, dict]:
    ratings, tot, wsum = {}, 0.0, 0.0
    for m in plugin.metric_defs():
        if not m.rated:
            continue
        r = rate(values.get(m.id), refs["metrics"].get(m.id))
        ratings[m.id] = r
        if r["rating"] in POINTS:
            tot += POINTS[r["rating"]] * m.weight
            wsum += m.weight
    return (round(tot / wsum, 1) if wsum else None), ratings


def best_streak(labels: list[str]) -> int:
    best = cur = 0
    for lab in labels:
        cur = cur + 1 if lab == "Good" else 0
        best = max(best, cur)
    return best


def repeatability(plugin: SportPlugin, track: PoseTrack, seg: Segment, calib: Calibration, ctx: AnalysisContext,
                  n: int = 16) -> dict[str, float]:
    """± je Messwert: Wie stark ändert er sich, wenn Gelenke und Zeitpunkte im Rahmen der Messunsicherheit wackeln?

    Gelenke: Streuung der unabhängigen Pose-Durchläufe (sonst 0,5 % der Bildhöhe), Zeitpunkte: ± 1 Frame.
    Das ist die Wiederholgenauigkeit, nicht die Abweichung von einem 3D-Labor.
    """
    rng = np.random.default_rng(7)
    a, b = max(0, seg.start - 10), min(track.F, seg.end + int(0.6 * track.meta.fps))
    spread = track.spread_or_nan()[a:b]
    known = np.isfinite(spread).any(axis=0)
    sd = np.full(spread.shape[1], 0.005)
    if known.any():
        sd[known] = np.maximum(np.nanmedian(spread[:, known], axis=0), 0.002)
    aspect = track.meta.height / max(track.meta.width, 1)
    vals: dict[str, list[float]] = {}
    for _ in range(n):
        off = rng.normal(0, 1, (len(sd), 2)) * sd[:, None] * np.array([aspect, 1.0])
        t = dataclasses.replace(track, lm=track.lm.copy())
        t.is_smoothed = True
        t.lm[a:b, :, :2] += off.astype(np.float32)
        e = {k: int(np.clip(v + rng.integers(-1, 2), 0, track.F - 1)) for k, v in seg.events.items()}
        if not e["address"] <= e["takeaway"] < e["top"] < e["impact"] <= e["finish"]:
            continue
        fine = {k: v + rng.normal(0, 0.3) for k, v in seg.fine.items()}
        s = dataclasses.replace(seg, events=e, fine=fine)
        res = plugin.compute_metrics(t, s, calib, ctx, plugin.series(t, calib, ctx))
        for k, v in res["values"].items():
            if v is not None:
                vals.setdefault(k, []).append(v)
    return {k: round(float(np.std(v)), 2) for k, v in vals.items() if len(v) >= n // 2}


def evaluate(plugin: SportPlugin, track: PoseTrack, segs: list[Segment], calib: Calibration,
             ctx: AnalysisContext, refs: dict) -> dict:
    # Pro-Referenzen gelten für Rechtshänder → Linkshänder-Schwung an der Hochachse spiegeln
    # und in Rechtshänder-Norm messen. Das Video selbst bleibt ungespiegelt.
    lefty = ctx.handedness == "left"
    m_track = track.mirrored() if lefty else track
    m_ctx = dataclasses.replace(ctx, handedness="right") if lefty else ctx
    series = plugin.series(m_track, calib, m_ctx)
    swings = []
    for seg in segs:
        res = plugin.compute_metrics(m_track, seg, calib, m_ctx, series)
        score, ratings = score_swing(res["values"], refs, plugin)
        swings.append({"index": seg.index, "events": seg.events, "values": res["values"], "methods": res["methods"],
                       "positions": res.get("positions", {}),
                       "plus_minus": repeatability(plugin, m_track, seg, calib, m_ctx),
                       "ratings": ratings, "score": score, "label": label_for(score),
                       "confidence": seg.confidence, "notes": seg.notes + res.get("notes", []),
                       "time_s": round(seg.events["impact"] / track.meta.fps, 2)})

    scored = [s for s in swings if s["score"] is not None]
    best = max(scored, key=lambda s: (s["score"], -s["index"])) if scored else None
    worst = min(scored, key=lambda s: (s["score"], s["index"])) if scored else None
    for s in swings:
        s["is_best"] = best is not None and s["index"] == best["index"] and len(scored) > 1
        s["is_worst"] = worst is not None and s["index"] == worst["index"] and len(scored) > 1

    # Session-Werte (Median je Kennzahl) + Ampel gegen Referenz
    session_values, session_ratings = {}, {}
    for m in plugin.metric_defs():
        vals = [s["values"].get(m.id) for s in swings if s["values"].get(m.id) is not None]
        v = round(statistics.median(vals), m.decimals + 1) if vals else None
        session_values[m.id] = v
        if m.rated:
            session_ratings[m.id] = rate(v, refs["metrics"].get(m.id))

    labels = [s["label"] for s in swings]
    scores = [s["score"] for s in scored]
    n = len(scores)
    if n >= 20:
        k, cmp_label = 10, "erste 10 vs. letzte 10"
    else:
        k, cmp_label = max(1, n // 2), f"erste {max(1, n // 2)} vs. letzte {max(1, n // 2)}"
    first = round(statistics.mean(scores[:k]), 1) if n >= 2 else None
    last = round(statistics.mean(scores[-k:]), 1) if n >= 2 else None
    session_score = round(statistics.mean(scores), 1) if scores else None
    session = {
        "score": session_score,
        "label": label_for(session_score),
        "swing_count": len(swings),
        "counts": {lab: labels.count(lab) for lab in ("Good", "Okay", "Poor")},
        "best_streak": best_streak(labels),
        "first_vs_last": {"label": cmp_label, "first": first, "last": last,
                          "delta": round(last - first, 1) if first is not None and last is not None else None},
        "running": _running(swings),
    }
    evaluation = {
        "sport": plugin.id,
        "metrics": [m.to_dict() for m in plugin.metric_defs()],
        "references": refs,
        "swings": swings,
        "best_swing": best,
        "worst_swing": worst,
        "session_values": session_values,
        "session_ratings": session_ratings,
        "session": session,
        "context": ctx.__dict__,
        "handedness": {
            "player": ctx.handedness,
            "mirrored_for_reference": lefty,
            "note": ("Linkshänder: Schwung für Messung und Pro-Vergleich an der Hochachse gespiegelt "
                     "(Rechtshänder-Norm). Alle Winkel/Zeiten sind seitenunabhängig.") if lefty else "",
        },
    }
    evaluation["feedback"] = plugin.feedback(evaluation, ctx) if swings else {
        "strengths": [], "fix": {"metric": None, "text": "Kein Schwung erkannt."}, "style": ["", ""],
        "drills": [], "main_difference": ""}
    evaluation["disclaimer"] = ("Automatische Videoanalyse mit Schätzwerten – ersetzt kein persönliches Training "
                                "und ist keine medizinische Beratung.")
    return evaluation


def _running(swings: list[dict]) -> list[dict]:
    out, tot, cnt = [], 0.0, 0
    counts = {"Good": 0, "Okay": 0, "Poor": 0}
    for s in swings:
        if s["score"] is not None:
            tot += s["score"]
            cnt += 1
        if s["label"] in counts:
            counts[s["label"]] += 1
        out.append({"index": s["index"], "avg": round(tot / cnt, 1) if cnt else None, **counts})
    return out
