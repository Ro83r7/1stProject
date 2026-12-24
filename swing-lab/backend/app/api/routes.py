"""REST-API (alle Endpunkte mandantengebunden über RequestContext)."""
from __future__ import annotations

import re
import shutil
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlmodel import Session, select

from .. import __version__
from ..config import settings
from ..core.jobs import get_job_runner
from ..core.storage import get_storage, tenant_key
from ..core.tenancy import RequestContext, get_context
from ..core.units import cm_to_feet_inches, cm_to_inch
from ..db import models
from ..db.database import get_session
from ..db.repo import TenantRepo
from ..pipeline.pose.registry import mediapipe_status
from ..pipeline.video_io import ffmpeg_exe
from ..services import analysis_service as svc
from ..services import pros as pros_svc
from ..services.references import get_reference_provider
from ..sports.registry import get_sport, list_sports

router = APIRouter(prefix="/api")

PERSPECTIVES = {"face_on", "down_the_line", "other"}
MODES = {"clip", "range_session"}
ENGINES = {"auto", "mediapipe", "mock"}
EXPORT_KINDS = {"coach_video", "session_video", "report_pdf", "positions"}


def repo(ctx: RequestContext = Depends(get_context), s: Session = Depends(get_session)) -> TenantRepo:
    return TenantRepo(s, ctx.tenant_id)


# ---------------- Meta / Transparenz ----------------
@router.get("/meta")
def meta(ctx: RequestContext = Depends(get_context)):
    mp = mediapipe_status()
    return {
        "version": __version__,
        "tenant": _tenant_out(ctx.tenant),
        "user": {"id": ctx.user.id, "name": ctx.user.display_name, "role": ctx.role},
        "sports": list_sports(),
        "engines": {
            "mediapipe": {"label": "MediaPipe Pose (echt)", **mp},
            "mock": {"label": "MOCK – synthetischer Golfer", "available": True,
                     "reason": "Demo/Fallback ohne echtes Tracking"},
        },
        "default_engine": "mediapipe" if mp["available"] else "mock",
        "ffmpeg": ffmpeg_exe(),
        "default_frame_step": settings.default_frame_step,
        "features": FEATURES,
    }


FEATURES = [
    {"name": "Pose-Tracking (13 Gelenkpunkte)", "status": "live", "note": "MediaPipe Pose, lokal auf dem Mac"},
    {"name": "Kalibrierung über Spielergröße", "status": "live", "note": "Beinlänge-Methode, cm/Zoll"},
    {"name": "Schlägererkennung", "status": "estimate", "note": "Heuristik + Linienerkennung; Phase 2: KI-Modell"},
    {"name": "Ballerkennung", "status": "estimate", "note": "Nur in Ansprechposition; Ballflug: Phase 2"},
    {"name": "Hüft-/Schulterdrehung", "status": "estimate", "note": "2D-Schätzung aus 1 Kamera; Phase 2: Mehrkamera"},
    {"name": "Pro-Referenzwerte", "status": "local", "note": "Lokale JSON-Datei, pro Mandant überschreibbar; Live-Recherche: Phase 2"},
    {"name": "Coaching-Texte", "status": "local", "note": "Regelbasiert; Phase 2: optional KI-formuliert"},
    {"name": "Mehrkamera-Fusion (Face-On + DTL)", "status": "planned", "note": "Datenmodell vorbereitet"},
    {"name": "Login / Cloud-Storage / Worker", "status": "planned", "note": "Interfaces vorhanden (Auth, Storage, Jobs)"},
    {"name": "Coach-Kommentare", "status": "planned", "note": "API vorhanden, UI folgt"},
    {"name": "Weitere Sportarten", "status": "planned", "note": "Sport-Plugin-Interface vorhanden"},
]


# ---------------- Mandanten & Branding ----------------
class TenantIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    brand_name: str = Field(min_length=1, max_length=80)
    accent_color: str = Field(default="#1FB57A", pattern=r"^#[0-9a-fA-F]{6}$")


def _tenant_out(t: models.Tenant) -> dict:
    return {"id": t.id, "slug": t.slug, "name": t.name, "brand_name": t.brand_name, "accent_color": t.accent_color}


@router.get("/tenants")
def list_tenants(ctx: RequestContext = Depends(get_context), s: Session = Depends(get_session)):
    rows = s.exec(select(models.Tenant, models.Membership).where(
        models.Membership.tenant_id == models.Tenant.id, models.Membership.user_id == ctx.user.id)).all()
    return [{**_tenant_out(t), "role": m.role} for t, m in rows]


@router.post("/tenants")
def create_tenant(body: TenantIn, ctx: RequestContext = Depends(get_context), s: Session = Depends(get_session)):
    base = re.sub(r"[^a-z0-9]+", "-", body.name.lower()).strip("-") or "org"
    slug, i = base, 1
    while s.exec(select(models.Tenant).where(models.Tenant.slug == slug)).first():
        i += 1
        slug = f"{base}-{i}"
    t = models.Tenant(slug=slug, **body.model_dump())
    s.add(t)
    s.commit()
    s.add(models.Membership(tenant_id=t.id, user_id=ctx.user.id, role="owner"))
    s.commit()
    return _tenant_out(t)


@router.put("/tenant")
def update_tenant(body: TenantIn, ctx: RequestContext = Depends(get_context), s: Session = Depends(get_session)):
    ctx.require("owner")
    t = s.get(models.Tenant, ctx.tenant_id)
    for k, v in body.model_dump().items():
        setattr(t, k, v)
    s.add(t)
    s.commit()
    return _tenant_out(t)


@router.get("/references/{sport}")
def get_references(sport: str, ctx: RequestContext = Depends(get_context)):
    return get_reference_provider().get(ctx.tenant_id, get_sport(sport))


@router.put("/references/{sport}")
def put_references(sport: str, body: dict, ctx: RequestContext = Depends(get_context)):
    ctx.require("coach")
    get_reference_provider().save_override(ctx.tenant_id, get_sport(sport), body)
    return get_reference_provider().get(ctx.tenant_id, get_sport(sport))


# ---------------- Spieler ----------------
class PlayerIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    height_cm: float = Field(ge=100, le=230)
    handedness: str = Field(default="right", pattern="^(right|left)$")
    build: str = Field(default="", pattern="^(|slim|slim_athletic|athletic|strong)$")
    wingspan_cm: Optional[float] = Field(default=None, ge=100, le=250)
    role_model: str = Field(default="", max_length=40)


def _player_out(p: models.Player) -> dict:
    return {"id": p.id, "name": p.name, "height_cm": p.height_cm, "height_in": round(cm_to_inch(p.height_cm), 1),
            "height_ft": cm_to_feet_inches(p.height_cm), "handedness": p.handedness, "build": p.build or "",
            "wingspan_cm": p.wingspan_cm, "role_model": p.role_model or "",
            "ape_index": round(p.wingspan_cm / p.height_cm, 3) if p.wingspan_cm and p.height_cm else None,
            "created_at": p.created_at}


@router.get("/players")
def list_players(r: TenantRepo = Depends(repo)):
    return [_player_out(p) for p in r.list(models.Player, order_by=models.Player.name)]


@router.post("/players")
def create_player(body: PlayerIn, ctx: RequestContext = Depends(get_context), r: TenantRepo = Depends(repo)):
    ctx.require("coach")
    return _player_out(r.add(models.Player(tenant_id=ctx.tenant_id, **body.model_dump())))


@router.put("/players/{pid}")
def update_player(pid: str, body: PlayerIn, ctx: RequestContext = Depends(get_context),
                  r: TenantRepo = Depends(repo)):
    ctx.require("coach")
    p = r.get(models.Player, pid)
    for k, v in body.model_dump().items():
        setattr(p, k, v)
    return _player_out(r.add(p))


@router.get("/players/{pid}/pros")
def player_pros(pid: str, sport: str = "golf", ctx: RequestContext = Depends(get_context),
                r: TenantRepo = Depends(repo)):
    """Pro-Vorbilder sortiert nach Körperbau-Ähnlichkeit."""
    p = r.get(models.Player, pid)
    data = pros_svc.load(ctx.tenant_id, get_sport(sport))
    return {"matches": pros_svc.matches(p, data), "build_scale": data.get("build_scale", {})}


@router.get("/players/{pid}/history")
def player_history(pid: str, ctx: RequestContext = Depends(get_context), r: TenantRepo = Depends(repo)):
    p = r.get(models.Player, pid)
    return {"player": _player_out(p), "analyses": svc.list_player_history(ctx.tenant_id, pid)}


# ---------------- Analysen ----------------
def _analysis_out(a: models.Analysis, r: TenantRepo, full: bool = False) -> dict:
    v = r.get(models.Video, a.video_id)
    p = r.get(models.Player, a.player_id)
    out = {
        "id": a.id, "status": a.status, "error": a.error, "sport": a.sport, "mode": a.mode,
        "engine_requested": a.engine_requested, "engine_used": a.engine_used, "frame_step": a.frame_step,
        "height_cm": a.height_cm, "handedness": a.handedness, "swing_count": a.swing_count,
        "session_score": a.session_score, "session_label": a.session_label, "job_id": a.job_id,
        "created_at": a.created_at, "updated_at": a.updated_at,
        "player": _player_out(p),
        "video": {"id": v.id, "perspective": v.perspective, "filename": v.original_filename, "fps": v.fps,
                  "frame_count": v.frame_count, "width": v.width, "height": v.height, "duration_s": v.duration_s,
                  "has_proxy": bool(v.proxy_key)},
    }
    if a.job_id:
        job = get_job_runner().get(a.job_id)
        out["job"] = job.to_dict() if job else None
    if full:
        st = get_storage()
        tk = svc.akey(a, "tracking.json")
        out["tracking"] = svc.load_json(tk) if st.exists(tk) else None
        rk = svc.akey(a, "results.json")
        out["results"] = svc.load_json(rk) if (a.results_key and st.exists(rk)) else None
        out["role_model"] = pros_svc.compare(p, out["results"], get_sport(a.sport), a.tenant_id)
        out["exports"] = [_export_out(e) for e in r.list(models.Export, models.Export.analysis_id == a.id,
                                                          order_by=models.Export.created_at)]
    return out


@router.get("/analyses")
def list_analyses(player_id: Optional[str] = None, limit: int = 50, r: TenantRepo = Depends(repo)):
    where = [models.Analysis.player_id == player_id] if player_id else []
    rows = r.list(models.Analysis, *where, order_by=models.Analysis.created_at.desc(), limit=limit)
    return [_analysis_out(a, r) for a in rows]


@router.post("/analyses")
def create_analysis(
    file: UploadFile = File(...),
    player_id: str = Form(...),
    perspective: str = Form("face_on"),
    mode: str = Form("clip"),
    frame_step: int = Form(3),
    engine: str = Form("auto"),
    height_cm: Optional[float] = Form(None),
    camera_label: str = Form(""),
    ctx: RequestContext = Depends(get_context),
    r: TenantRepo = Depends(repo),
):
    ctx.require("coach")
    if perspective not in PERSPECTIVES or mode not in MODES or engine not in ENGINES:
        raise HTTPException(422, "Ungültige Parameter")
    if not 1 <= frame_step <= 10:
        raise HTTPException(422, "frame_step muss zwischen 1 und 10 liegen")
    p = r.get(models.Player, player_id)
    if height_cm and abs(height_cm - p.height_cm) > 0.01:  # Größe am Spieler aktualisieren
        if not 100 <= height_cm <= 230:
            raise HTTPException(422, "Größe in cm zwischen 100 und 230")
        p.height_cm = height_cm
        r.add(p)
    sess = r.add(models.TrainingSession(tenant_id=ctx.tenant_id, player_id=p.id, sport="golf", kind=mode,
                                        title=file.filename or "Video"))
    ext = (file.filename or "video.mp4").rsplit(".", 1)[-1].lower()[:5] or "mp4"
    v = models.Video(tenant_id=ctx.tenant_id, session_id=sess.id, perspective=perspective,
                     camera_label=camera_label, original_filename=file.filename or "")
    v.original_key = tenant_key(ctx.tenant_id, "videos", v.id, f"original.{ext}")
    with open(get_storage().local_path(v.original_key), "wb") as f:
        shutil.copyfileobj(file.file, f, length=1024 * 1024)
    r.add(v)
    a = r.add(models.Analysis(tenant_id=ctx.tenant_id, session_id=sess.id, video_id=v.id, player_id=p.id,
                              sport="golf", engine_requested=engine, frame_step=frame_step, height_cm=p.height_cm,
                              handedness=p.handedness, mode=mode))
    svc.start_tracking(a.id, ctx.tenant_id)
    r.s.refresh(a)
    return _analysis_out(a, r)


@router.get("/analyses/{aid}")
def get_analysis(aid: str, r: TenantRepo = Depends(repo)):
    return _analysis_out(r.get(models.Analysis, aid), r, full=True)


class RetrackIn(BaseModel):
    frame_step: int = Field(ge=1, le=10)
    engine: str = "auto"
    height_cm: float = Field(ge=100, le=230)
    perspective: str = "face_on"
    mode: str = "clip"


@router.post("/analyses/{aid}/retrack")
def retrack(aid: str, body: RetrackIn, ctx: RequestContext = Depends(get_context), r: TenantRepo = Depends(repo)):
    ctx.require("coach")
    a = r.get(models.Analysis, aid)
    if a.status in ("tracking", "evaluating"):
        raise HTTPException(409, "Analyse läuft bereits")
    if body.engine not in ENGINES or body.perspective not in PERSPECTIVES or body.mode not in MODES:
        raise HTTPException(422, "Ungültige Parameter")
    v = r.get(models.Video, a.video_id)
    v.perspective = body.perspective
    r.add(v)
    a.frame_step, a.engine_requested, a.height_cm, a.mode = body.frame_step, body.engine, body.height_cm, body.mode
    a.results_key, a.session_score, a.session_label = "", None, ""
    r.add(a)
    svc.start_tracking(a.id, ctx.tenant_id)
    r.s.refresh(a)
    return _analysis_out(a, r)


@router.post("/analyses/{aid}/evaluate")
def evaluate_analysis(aid: str, ctx: RequestContext = Depends(get_context), r: TenantRepo = Depends(repo)):
    ctx.require("coach")
    a = r.get(models.Analysis, aid)
    if a.status not in ("awaiting_review", "done", "error") or not a.tracking_key:
        raise HTTPException(409, "Tracking noch nicht abgeschlossen")
    svc.start_evaluation(a.id, ctx.tenant_id)
    r.s.refresh(a)
    return _analysis_out(a, r)


@router.delete("/analyses/{aid}")
def delete_analysis(aid: str, ctx: RequestContext = Depends(get_context), r: TenantRepo = Depends(repo)):
    ctx.require("coach")
    a = r.get(models.Analysis, aid)
    if a.status in ("tracking", "evaluating"):
        raise HTTPException(409, "Analyse läuft noch")
    for e in r.list(models.Export, models.Export.analysis_id == a.id):
        r.delete(e)
    for c in r.list(models.Comment, models.Comment.analysis_id == a.id):
        r.delete(c)
    svc.delete_analysis_assets(a)
    r.delete(a)
    return {"ok": True}


@router.get("/analyses/{aid}/stills/{name}")
def get_still(aid: str, name: str, r: TenantRepo = Depends(repo)):
    a = r.get(models.Analysis, aid)
    if not re.fullmatch(r"(s-?\d+_[a-z0-9]+|pos_P\d{1,2})\.jpg", name):
        raise HTTPException(400, "Ungültiger Dateiname")
    key = svc.akey(a, "stills", name)
    if not get_storage().exists(key):
        raise HTTPException(404, "Standbild nicht gefunden")
    return FileResponse(get_storage().local_path(key), media_type="image/jpeg")


@router.get("/analyses/{aid}/video")
def get_video(aid: str, r: TenantRepo = Depends(repo)):
    a = r.get(models.Analysis, aid)
    v = r.get(models.Video, a.video_id)
    if not v.proxy_key:
        raise HTTPException(404, "Video wird noch vorbereitet")
    return FileResponse(get_storage().local_path(v.proxy_key), media_type="video/mp4")


# ---------------- Exporte ----------------
class ExportIn(BaseModel):
    kind: str
    mirror: bool = False


def _export_out(e: models.Export) -> dict:
    job = get_job_runner().get(e.job_id) if e.job_id else None
    return {"id": e.id, "kind": e.kind, "mirror": bool(e.mirror), "status": e.status, "error": e.error,
            "created_at": e.created_at,
            "job": job.to_dict() if job else None, "ext": svc.EXPORT_EXT.get(e.kind)}


@router.post("/analyses/{aid}/exports")
def create_export(aid: str, body: ExportIn, ctx: RequestContext = Depends(get_context),
                  r: TenantRepo = Depends(repo)):
    if body.kind not in EXPORT_KINDS:
        raise HTTPException(422, "Unbekannter Export")
    a = r.get(models.Analysis, aid)
    if a.status != "done":
        raise HTTPException(409, "Bitte zuerst die Bewertung abschließen")
    e = r.add(models.Export(tenant_id=ctx.tenant_id, analysis_id=a.id, kind=body.kind,
                                    mirror=body.mirror))
    svc.start_export(e.id, ctx.tenant_id)
    r.s.refresh(e)
    return _export_out(e)


@router.get("/exports/{eid}")
def get_export(eid: str, r: TenantRepo = Depends(repo)):
    return _export_out(r.get(models.Export, eid))


@router.get("/exports/{eid}/file")
def get_export_file(eid: str, download: int = 0, r: TenantRepo = Depends(repo)):
    e = r.get(models.Export, eid)
    if e.status != "done":
        raise HTTPException(409, "Export noch nicht fertig")
    a = r.get(models.Analysis, e.analysis_id)
    p = r.get(models.Player, a.player_id)
    ext = svc.EXPORT_EXT[e.kind]
    nice = {"coach_video": "Coach-Video", "session_video": "Session-Video", "report_pdf": "Report",
            "positions": "Positionen"}[e.kind]
    fname = re.sub(r"[^A-Za-z0-9_-]+", "_", f"{p.name}_{nice}{'_gespiegelt' if e.mirror else ''}") + f".{ext}"
    return FileResponse(get_storage().local_path(e.storage_key),
                        media_type={"pdf": "application/pdf", "jpg": "image/jpeg"}.get(ext, "video/mp4"),
                        filename=fname, content_disposition_type="attachment" if download else "inline")


@router.get("/jobs/{jid}")
def get_job(jid: str, ctx: RequestContext = Depends(get_context)):
    job = get_job_runner().get(jid)
    if job is None or job.tenant_id != ctx.tenant_id:
        raise HTTPException(404, "Job nicht gefunden")
    return job.to_dict()


# ---------------- Phase 2: Coach-Kommentare (API vorhanden, UI folgt) ----------------
class CommentIn(BaseModel):
    text: str = Field(min_length=1, max_length=2000)
    swing_index: Optional[int] = None


@router.get("/analyses/{aid}/comments")
def list_comments(aid: str, r: TenantRepo = Depends(repo)):
    r.get(models.Analysis, aid)
    return [c.model_dump() for c in r.list(models.Comment, models.Comment.analysis_id == aid,
                                           order_by=models.Comment.created_at)]


@router.post("/analyses/{aid}/comments")
def add_comment(aid: str, body: CommentIn, ctx: RequestContext = Depends(get_context), r: TenantRepo = Depends(repo)):
    ctx.require("coach")
    r.get(models.Analysis, aid)
    c = r.add(models.Comment(tenant_id=ctx.tenant_id, analysis_id=aid, author_user_id=ctx.user.id,
                             text=body.text, swing_index=body.swing_index))
    return c.model_dump()
