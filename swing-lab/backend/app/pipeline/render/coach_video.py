"""MP4-Exporte im Format 1080×1350 (4:5):

* Coach-Video  – gleiche Länge wie der Clip; Linien/Gelenkpunkte, Pfadkurve, dunkles
  Seitenpanel (Sportart, Live-Werte, Grün/Rot-Checks), ~1 s Ergebnis-Flash am Schwungende.
* Session-Video – zusätzlich Schwung-Nummerierung, Ergebnis + Top-3-Kennzahlen je
  Schwung, laufender Session-Score (Good/Okay/Poor) und Summary-Screen am Ende.
"""
from __future__ import annotations

from pathlib import Path
from typing import Callable

import cv2
import numpy as np

from ...sports.base import Segment, SportPlugin
from ..calibration import Calibration
from ..track import PoseTrack, mirror_balls
from ..video_io import Mp4Writer, iter_frames
from .overlay import View, draw_overlay
from .panel import LABEL_COL, coach_panel, summary_screen
from .stills import person_crop
from .text import draw_text_bgr, fit_size, hex_to_bgr, wrap

OUT_W, OUT_H = 1080, 1350
PANEL_W = 360
VID_W = OUT_W - PANEL_W
FLASH_S = 1.0
SUMMARY_S = 4.0


def _fmt(plugin: SportPlugin, mid: str, v) -> str:
    try:
        return plugin.metric(mid).fmt(v)
    except KeyError:
        return "–"


def _layout(track: PoseTrack) -> tuple[tuple[float, float, float, float], View, tuple[int, int]]:
    crop = person_crop(track, range(track.F), VID_W / OUT_H)
    x0, y0, x1, y1 = crop
    s = min(VID_W / (x1 - x0), OUT_H / (y1 - y0))
    w, h = int((x1 - x0) * s), int((y1 - y0) * s)
    dx, dy = (VID_W - w) // 2, (OUT_H - h) // 2
    return crop, View(ox=x0, oy=y0, scale=s, dx=dx, dy=dy), (w, h)


def _flash(img: np.ndarray, alpha: float, label: str, score: float | None, lines: list[str]) -> None:
    if alpha <= 0:
        return
    h, w = img.shape[:2]
    over = img.copy()
    bx0, by0, bx1, by1 = 50, h // 2 - 190, w - 50, h // 2 + 190
    cv2.rectangle(over, (bx0, by0), (bx1, by1), (18, 18, 18), -1)
    col = LABEL_COL.get(label, (200, 200, 200))
    cv2.rectangle(over, (bx0, by0), (bx1, by0 + 14), col[::-1], -1)
    cv2.addWeighted(over, 0.85 * alpha, img, 1 - 0.85 * alpha, 0, dst=img)
    if alpha > 0.35:
        draw_text_bgr(img, (w // 2, by0 + 95), label.upper(), 84, col, "bold", anchor="mm")
        if score is not None:
            draw_text_bgr(img, (w // 2, by0 + 185), f"Score {int(score + 0.5)}", 46, (240, 240, 240), "bold", anchor="mm")
        maxw = bx1 - bx0 - 40
        out_lines: list[tuple[str, int]] = []
        for ln in lines[:2]:
            if not ln:
                continue
            size = fit_size(ln, maxw, 32, min_size=24)
            out_lines += [(t, size) for t in wrap(ln, maxw, size, max_lines=2)]
        for i, (ln, size) in enumerate(out_lines[:3]):
            draw_text_bgr(img, (w // 2, by0 + 250 + i * 40), ln, size, (220, 220, 220), anchor="mm")


def render_video(proxy: Path, out: Path, track: PoseTrack, segs: list[Segment], evaluation: dict,
                 calib: Calibration, plugin: SportPlugin, *, mode: str, brand: str, accent: str, player: str,
                 is_mock: bool, balls: dict, progress: Callable[[float, str], None], mirror: bool = False) -> None:
    if mirror:  # Linkshänder als Rechtshänder zeigen (Vergleich mit Pro-Videos)
        track, balls = track.mirrored(), mirror_balls(balls)
    fps = track.meta.fps
    F = track.F
    series = plugin.series(track, calib, _ctx(evaluation))
    swings = {s["index"]: s for s in evaluation.get("swings", [])}
    running = {r["index"]: r for r in evaluation.get("session", {}).get("running", [])}
    acc_bgr = hex_to_bgr(accent)
    dtl = evaluation.get("context", {}).get("perspective") == "down_the_line"
    crop, view, (vw, vh) = _layout(track)
    flash_frames = int(round(FLASH_S * fps))
    pre, post = int(0.6 * fps), int(1.5 * fps)

    def seg_at(f: int) -> Segment | None:
        for s in segs:
            if s.events["address"] - pre <= f <= s.events["end"] + post:
                return s
        return None

    def last_done(f: int) -> Segment | None:
        done = [s for s in segs if s.events["end"] <= f]
        return done[-1] if done else None

    flash_at = {}
    for s in segs:
        start = min(s.events["end"], max(0, F - flash_frames))
        flash_at[s.index] = start

    writer = Mp4Writer(out, OUT_W, OUT_H, fps)
    x0, y0, x1, y1 = (int(round(v)) for v in crop)
    panel_cache: dict = {}
    try:
        for f, frame in iter_frames(proxy):
            if f >= F:
                break
            if mirror:
                frame = cv2.flip(frame, 1)
            canvas = np.zeros((OUT_H, OUT_W, 3), np.uint8)
            vid = np.zeros((OUT_H, VID_W, 3), np.uint8)
            part = cv2.resize(frame[y0:y1, x0:x1], (vw, vh), interpolation=cv2.INTER_LINEAR)
            vid[view.dy: view.dy + vh, view.dx: view.dx + vw] = part
            seg = seg_at(f)
            ev = seg.events if seg else None
            ball = balls.get(str(seg.index)) if seg else None
            draw_overlay(vid, track, f, view, acc_bgr, ev, ball, calib.px_per_cm, line_scale=1.6,
                         plane=dtl)
            sw = swings.get(seg.index) if seg else None

            if mode == "session" and seg is not None:
                draw_text_bgr(vid, (28, 26), f"#{seg.index + 1}", 64, (255, 255, 255), "bold", shadow=True)
            if mirror:
                draw_text_bgr(vid, (VID_W - 24, 30), "GESPIEGELT", 26, (255, 255, 255), "bold", anchor="ra",
                              shadow=True)

            # Ergebnis-Flash am Schwungende
            if seg is not None and sw is not None:
                k = f - flash_at[seg.index]
                if 0 <= k < flash_frames:
                    a = min(1.0, k / (0.15 * fps), (flash_frames - k) / (0.15 * fps))
                    if mode == "session":
                        lines = ["  ·  ".join(f"{plugin.metric(m).short} {_fmt(plugin, m, sw['values'].get(m))}"
                                              for m in plugin.session_top_metrics[:3])]
                    else:
                        fb = evaluation.get("feedback", {})
                        lines = [f"Tempo {_fmt(plugin, 'tempo_ratio', sw['values'].get('tempo_ratio'))}  ·  "
                                 f"Kopf {_fmt(plugin, 'head_move', sw['values'].get('head_move'))}",
                                 (fb.get("fix") or {}).get("text", "")]
                    _flash(vid, a, sw["label"], sw["score"], lines)

            canvas[:, :VID_W] = vid
            canvas[:, VID_W:] = _panel(f, seg, sw, plugin, series, evaluation, running, mode, brand, accent,
                                       is_mock, fps, last_done(f), swings, panel_cache)
            writer.write(canvas)
            if f % 30 == 0:
                progress(0.05 + 0.85 * f / max(F, 1), f"Rendere Video … {f}/{F}")
        if mode == "session":
            progress(0.93, "Summary-Screen …")
            summ = summary_screen(OUT_W, OUT_H, brand=brand, accent=accent, sport=plugin.name, player=player,
                                  session=evaluation.get("session", {}), swings=evaluation.get("swings", []),
                                  is_mock=is_mock)
            for _ in range(int(SUMMARY_S * fps)):
                writer.write(summ)
    finally:
        writer.close()


def _ctx(evaluation: dict):
    from ...sports.base import AnalysisContext
    c = evaluation.get("context", {})
    return AnalysisContext(**{k: v for k, v in c.items() if k in AnalysisContext.__dataclass_fields__})


def _panel(f, seg, sw, plugin, series, evaluation, running, mode, brand, accent, is_mock, fps, done, swings,
           cache):
    phase = plugin.phase_at(seg, f) if seg else "Bereit"
    live_raw = plugin.live_values(series, f, seg, fps) if seg else {}
    live = [(plugin.metric(m).short, _fmt(plugin, m, round(v, 1) if v == v else None))
            for m, v in live_raw.items() if m in plugin.panel_metrics]
    checks = []
    if sw is not None:
        for m, r in sw["ratings"].items():
            ready = f >= seg.events[plugin.metric_events.get(m, "impact")]
            checks.append((plugin.metric(m).short, _fmt(plugin, m, sw["values"].get(m)) if ready else "…",
                           r["rating"] if ready else "na"))
    t = f / fps
    footer = f"{int(t // 60)}:{t % 60:04.1f}  ·  {plugin.name} · Swing Lab"
    swing_label, session, last = None, None, None
    if mode == "session":
        n = len(evaluation.get("swings", []))
        swing_label = f"Schwung #{seg.index + 1} / {n}" if seg else f"{n} Schwünge"
        r = running.get(done.index) if done else None
        session = r or {"avg": None, "Good": 0, "Okay": 0, "Poor": 0}
        if done is not None and done.index in swings:
            last = (swings[done.index]["label"], swings[done.index]["score"])
        checks = [c for c, m in zip(checks, sw["ratings"].keys()) if m in plugin.session_top_metrics] \
            if sw is not None else []
        live = live[:3]
    else:
        n = len(evaluation.get("swings", []))
        swing_label = f"Schwung {seg.index + 1}/{n}" if (seg and n > 1) else None
    key = (phase, tuple(live), tuple(checks), swing_label, str(session), str(last), footer)
    if key in cache:
        return cache[key]
    p = coach_panel(PANEL_W, OUT_H, brand=brand, accent=accent, sport=plugin.name,
                    title="Session-Analyse" if mode == "session" else "Coach-Analyse", phase=phase, live=live,
                    checks=checks, footer=footer, is_mock=is_mock, swing_label=swing_label, session=session,
                    last_result=last)
    if len(cache) > 256:
        cache.clear()
    cache[key] = p
    return p
