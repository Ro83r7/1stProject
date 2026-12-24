"""Workflow-Orchestrierung. Jobs bekommen nur IDs → später 1:1 in Worker-Prozesse verschiebbar."""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np
from sqlmodel import select

from ..config import settings
from ..core.jobs import JobContext, get_job_runner
from ..core.storage import get_storage, tenant_key
from ..db import models
from ..db.database import session_scope
from ..pipeline import video_io
from ..pipeline.pose.base import VideoMeta
from ..pipeline.render.coach_video import render_video
from ..pipeline.render.poster import positions_poster
from ..pipeline.render.stills import person_crop, render_still, to_jpeg
from ..pipeline.render.text import hex_to_bgr
from ..pipeline.track import PoseTrack, mirror_balls
from ..pipeline.tracking import TrackingParams, calibration_from_info, run_tracking, segments_from_info
from ..report.pdf_report import build_report
from ..sports.registry import get_sport
from . import pros
from .evaluation import evaluate
from .references import get_reference_provider

MAX_REVIEW_SWINGS = 12


# ---------------- Hilfen ----------------
def akey(a: models.Analysis, *parts: str) -> str:
    return tenant_key(a.tenant_id, "analyses", a.id, *parts)


def vkey(v: models.Video, *parts: str) -> str:
    return tenant_key(v.tenant_id, "videos", v.id, *parts)


def load_json(key: str) -> dict:
    return json.loads(get_storage().read_bytes(key))


def save_json(key: str, data: dict) -> None:
    get_storage().save_bytes(key, json.dumps(data, ensure_ascii=False, default=_jsonable).encode())


def _jsonable(o):
    try:
        return float(o)
    except Exception:  # noqa: BLE001
        return str(o)


def _update_analysis(analysis_id: str, **fields) -> models.Analysis:
    with session_scope() as s:
        a = s.get(models.Analysis, analysis_id)
        for k, v in fields.items():
            setattr(a, k, v)
        a.updated_at = models.now()
        s.add(a)
        s.commit()
        s.refresh(a)
        return a


def _load(analysis_id: str):
    with session_scope() as s:
        a = s.get(models.Analysis, analysis_id)
        v = s.get(models.Video, a.video_id)
        p = s.get(models.Player, a.player_id)
        t = s.get(models.Tenant, a.tenant_id)
        return a, v, p, t


def params_of(a: models.Analysis, v: models.Video) -> TrackingParams:
    return TrackingParams(frame_step=a.frame_step, height_cm=a.height_cm, handedness=a.handedness,
                          perspective=v.perspective, mode=a.mode, engine=a.engine_requested)


# ---------------- Stufe 1: Tracking ----------------
def start_tracking(analysis_id: str, tenant_id: str) -> str:
    job = get_job_runner().submit(tenant_id, "tracking", analysis_id, lambda jc: _tracking_job(jc, analysis_id))
    _update_analysis(analysis_id, status="tracking", job_id=job.id, error="")
    return job.id


def _tracking_job(jc: JobContext, analysis_id: str) -> None:
    try:
        a, v, p, t = _load(analysis_id)
        st = get_storage()
        if not v.proxy_key or not st.exists(v.proxy_key):
            jc.progress(0.01, "Video wird vorbereitet (Format, Drehung, Größe) …")
            proxy_key = vkey(v, "proxy.mp4")
            meta = video_io.normalize(st.local_path(v.original_key), st.local_path(proxy_key),
                                      settings.proxy_max_side)
            with session_scope() as s:
                vv = s.get(models.Video, v.id)
                vv.proxy_key, vv.fps, vv.frame_count = proxy_key, meta.fps, meta.frame_count
                vv.width, vv.height, vv.duration_s = meta.width, meta.height, round(meta.duration_s, 2)
                s.add(vv)
                s.commit()
                s.refresh(vv)
                v = vv
        meta = VideoMeta(v.fps, v.frame_count, v.width, v.height)
        plugin = get_sport(a.sport)
        params = params_of(a, v)
        track, info = run_tracking(st.local_path(v.proxy_key), meta, params, plugin,
                                   lambda val, msg: jc.progress(val, msg))
        st.save_bytes(akey(a, "track.npz"), track.to_bytes())                 # Rohdaten
        st.save_bytes(akey(a, "track_smooth.npz"), track.filled().to_bytes())  # geglättet (einmalig)
        jc.progress(0.88, "Kontroll-Standbilder …")
        info["stills"] = render_review_stills(a, v, t, track.filled(), info)
        save_json(akey(a, "tracking.json"), info)
        _update_analysis(analysis_id, status="awaiting_review", engine_used=info["engine"],
                         tracking_key=akey(a, "tracking.json"), swing_count=len(info["segments"]))
    except Exception as exc:
        _update_analysis(analysis_id, status="error", error=f"Tracking fehlgeschlagen: {exc}")
        raise


def render_review_stills(a, v, t, track: PoseTrack, info: dict) -> list[dict]:
    plugin = get_sport(a.sport)
    segs = segments_from_info(info)[:MAX_REVIEW_SWINGS]
    calib = calibration_from_info(info)
    st = get_storage()
    wanted = {}
    for sgm in segs:
        for ev in plugin.still_events:
            wanted[(sgm.index, ev)] = sgm.events[ev]
    if not segs:  # kein Schwung → 3 Übersichtsbilder zur Fehlersuche
        F = track.F
        for i, f in enumerate([F // 6, F // 2, 5 * F // 6]):
            wanted[(-1, f"frame{i + 1}")] = f
    frames = video_io.read_frames(st.local_path(v.proxy_key), set(wanted.values()))
    acc = hex_to_bgr(t.accent_color)
    out = []
    for (si, ev), f in wanted.items():
        fr = frames.get(f)
        if fr is None:
            continue
        sgm = next((x for x in segs if x.index == si), None)
        label = (f"Schwung {si + 1} · {plugin.event_labels.get(ev, ev)}" if si >= 0
                 else f"Frame {f} (kein Schwung erkannt)")
        crop = person_crop(track, range(sgm.events["address"], sgm.events["end"] + 1), 3 / 4) if sgm else None
        img = render_still(fr, track, f, sgm.events if sgm else None, calib.px_per_cm,
                           info["balls"].get(str(si)), acc, label, target_h=900, crop=crop,
                           plane=v.perspective == "down_the_line")
        key = akey(a, "stills", f"s{si}_{ev}.jpg")
        st.save_bytes(key, to_jpeg(img))
        out.append({"swing": si, "event": ev, "label": label, "frame": f, "file": f"s{si}_{ev}.jpg"})
    return out


# ---------------- Stufe 2: Bewertung ----------------
def start_evaluation(analysis_id: str, tenant_id: str) -> str:
    job = get_job_runner().submit(tenant_id, "evaluation", analysis_id,
                                  lambda jc: _evaluation_job(jc, analysis_id))
    _update_analysis(analysis_id, status="evaluating", job_id=job.id, error="")
    return job.id


def load_track_info(a: models.Analysis) -> tuple[PoseTrack, dict]:
    st = get_storage()
    sk = akey(a, "track_smooth.npz")
    key = sk if st.exists(sk) else akey(a, "track.npz")  # ältere Analysen: Rohdaten glätten
    track = PoseTrack.from_bytes(st.read_bytes(key)).filled()
    return track, load_json(akey(a, "tracking.json"))


def _evaluation_job(jc: JobContext, analysis_id: str) -> None:
    try:
        a, v, p, t = _load(analysis_id)
        plugin = get_sport(a.sport)
        jc.progress(0.1, "Messwerte berechnen …")
        track, info = load_track_info(a)
        refs = get_reference_provider().get(a.tenant_id, plugin)
        ev = evaluate(plugin, track, segments_from_info(info), calibration_from_info(info),
                      params_of(a, v).ctx(), refs)
        ev["is_mock"] = info.get("is_mock", False)
        ev["engine_label"] = info.get("engine_label")
        jc.progress(0.6, "Bilder der P-Positionen …")
        ev["position_stills"] = _save_position_stills(a, v, t, track, info, ev)
        save_json(akey(a, "results.json"), ev)
        sess = ev["session"]
        _update_analysis(analysis_id, status="done", results_key=akey(a, "results.json"),
                         session_score=sess["score"], session_label=sess["label"], swing_count=sess["swing_count"])
    except Exception as exc:
        _update_analysis(analysis_id, status="error", error=f"Bewertung fehlgeschlagen: {exc}")
        raise


def position_images(a, v, t, track: PoseTrack, info: dict, ev: dict, *, target_h: int,
                    mirror: bool = False) -> list[tuple[str, dict, np.ndarray]]:
    """Bilder der P-Positionen des besten Schwungs: [(P-Name, Angaben, Bild)]."""
    best = ev.get("best_swing") or (ev["swings"][0] if ev.get("swings") else None)
    pos = (best or {}).get("positions") or {}
    if not pos:
        return []
    sgm = next(x for x in segments_from_info(info) if x.index == best["index"])
    calib = calibration_from_info(info)
    frames = video_io.read_frames(get_storage().local_path(v.proxy_key), [x["frame"] for x in pos.values()])
    balls = info.get("balls", {})
    if mirror:
        track, balls = track.mirrored(), mirror_balls(balls)
    crop = person_crop(track, [x["frame"] for x in pos.values()], 3 / 4, margin=0.06, exact=True)
    out = []
    for name, x in pos.items():
        fr = frames.get(x["frame"])
        if fr is None:
            continue
        fr = cv2.flip(fr, 1) if mirror else fr
        hidden = track.club is not None and not np.isfinite(track.club[x["frame"]]).all()
        x = {**x, "club_hidden": bool(hidden)}
        out.append((name, x, render_still(fr, track, x["frame"], sgm.events, calib.px_per_cm,
                                          balls.get(str(sgm.index)), hex_to_bgr(t.accent_color), None,
                                          target_h=target_h, crop=crop, phase_paths=True,
                                          plane=v.perspective == "down_the_line")))
    return out


def _save_position_stills(a, v, t, track: PoseTrack, info: dict, ev: dict) -> list[dict]:
    st, out = get_storage(), []
    for name, x, img in position_images(a, v, t, track, info, ev, target_h=900):
        st.save_bytes(akey(a, "stills", f"pos_{name}.jpg"), to_jpeg(img))
        out.append({"p": name, "label": x["label"], "part": x["part"], "t": x["t"], "file": f"pos_{name}.jpg",
                    "club_hidden": x["club_hidden"]})
    return out


# ---------------- Exporte ----------------
EXPORT_EXT = {"coach_video": "mp4", "session_video": "mp4", "report_pdf": "pdf", "positions": "jpg"}


def start_export(export_id: str, tenant_id: str) -> str:
    job = get_job_runner().submit(tenant_id, "export", export_id, lambda jc: _export_job(jc, export_id))
    with session_scope() as s:
        e = s.get(models.Export, export_id)
        e.job_id, e.status = job.id, "running"
        s.add(e)
        s.commit()
    return job.id


def _set_export(export_id: str, **fields) -> None:
    with session_scope() as s:
        e = s.get(models.Export, export_id)
        for k, val in fields.items():
            setattr(e, k, val)
        s.add(e)
        s.commit()


def _export_job(jc: JobContext, export_id: str) -> None:
    with session_scope() as s:
        e = s.get(models.Export, export_id)
        kind, analysis_id, mirror = e.kind, e.analysis_id, bool(e.mirror)
    try:
        a, v, p, t = _load(analysis_id)
        plugin = get_sport(a.sport)
        st = get_storage()
        track, info = load_track_info(a)
        ev = load_json(akey(a, "results.json"))
        key = akey(a, "exports", f"{export_id}.{EXPORT_EXT[kind]}")
        if kind in ("coach_video", "session_video"):
            render_video(st.local_path(v.proxy_key), st.local_path(key), track, segments_from_info(info), ev,
                         calibration_from_info(info), plugin, mode="session" if kind == "session_video" else "coach",
                         brand=t.brand_name, accent=t.accent_color, player=p.name, is_mock=info.get("is_mock", False),
                         balls=info.get("balls", {}), progress=lambda val, msg: jc.progress(val, msg),
                         mirror=mirror)
        elif kind == "positions":
            jc.progress(0.3, "Positions-Poster …")
            tiles = position_images(a, v, t, track, info, ev, target_h=720, mirror=mirror)
            if not tiles:
                raise RuntimeError("Für diesen Schwung konnten keine P-Positionen bestimmt werden.")
            st.save_bytes(key, to_jpeg(positions_poster(tiles, t.brand_name, t.accent_color, p.name), 90))
        else:
            jc.progress(0.2, "Standbilder für den Report …")
            stills = report_stills(a, v, t, track, info, ev, mirror=mirror)
            jc.progress(0.6, "PDF wird erstellt …")
            pdf = build_report(evaluation=ev, player=p.name, sport=plugin.name, brand=t.brand_name,
                               accent=t.accent_color, date=datetime.fromtimestamp(a.created_at), stills=stills,
                               is_mock=info.get("is_mock", False), perspective=v.perspective,
                               role_model=pros.compare(p, ev, plugin, a.tenant_id), handedness=p.handedness,
                               mirrored=mirror,
                               fmt=lambda mid, val: plugin.metric(mid).fmt(val))
            st.save_bytes(key, pdf)
        _set_export(export_id, status="done", storage_key=key)
    except Exception as exc:
        _set_export(export_id, status="error", error=str(exc))
        raise


def report_stills(a, v, t, track: PoseTrack, info: dict, ev: dict, mirror: bool = False) -> list[tuple[str, bytes]]:
    plugin = get_sport(a.sport)
    segs = segments_from_info(info)
    best = ev.get("best_swing") or (ev["swings"][0] if ev.get("swings") else None)
    if not best:
        return []
    sgm = next(x for x in segs if x.index == best["index"])
    calib = calibration_from_info(info)
    frames = video_io.read_frames(get_storage().local_path(v.proxy_key),
                                  [sgm.events[e] for e in plugin.still_events])
    balls = info.get("balls", {})
    if mirror:
        track, balls = track.mirrored(), mirror_balls(balls)
        frames = {k: (cv2.flip(f, 1) if f is not None else None) for k, f in frames.items()}
    crop = person_crop(track, range(sgm.events["address"], sgm.events["end"] + 1), 3 / 4)
    out = []
    for e in plugin.still_events:
        fr = frames.get(sgm.events[e])
        if fr is None:
            continue
        img = render_still(fr, track, sgm.events[e], sgm.events, calib.px_per_cm, balls.get(str(sgm.index)),
                           hex_to_bgr(t.accent_color), None, target_h=720, crop=crop, phase_paths=True,
                           plane=v.perspective == "down_the_line")
        out.append((plugin.event_labels.get(e, e), to_jpeg(img, 85)))
    return out


def delete_analysis_assets(a: models.Analysis) -> None:
    get_storage().delete_prefix(tenant_key(a.tenant_id, "analyses", a.id))


def video_local_path(key: str) -> Path:
    return get_storage().local_path(key)


def list_player_history(tenant_id: str, player_id: str) -> list[dict]:
    with session_scope() as s:
        rows = s.exec(select(models.Analysis).where(models.Analysis.tenant_id == tenant_id,
                                                    models.Analysis.player_id == player_id)
                      .order_by(models.Analysis.created_at)).all()
        return [{"id": r.id, "created_at": r.created_at, "score": r.session_score, "label": r.session_label,
                 "swings": r.swing_count, "status": r.status, "mode": r.mode} for r in rows]
