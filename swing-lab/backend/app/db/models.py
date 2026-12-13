"""Datenmodell – von Beginn an mandantenfähig.

Hierarchie:
    Tenant (Organisation / Club / Coach) ─┬─ Membership (User + Rolle)
                                          ├─ Player ── TrainingSession ─┬─ Video (Perspektive, Format)
                                          │                             └─ Analysis ── Export
                                          └─ Comment (Phase 2: Coach-Kommentare)

Jede fachliche Tabelle trägt ``tenant_id``; Zugriffe laufen ausschließlich über
``db.repo.TenantRepo``, das den Filter erzwingt.
"""
from __future__ import annotations

import time
import uuid
from typing import Optional

from sqlmodel import Field, SQLModel


def new_id() -> str:
    return uuid.uuid4().hex[:16]


def now() -> float:
    return time.time()


class Tenant(SQLModel, table=True):
    id: str = Field(default_factory=new_id, primary_key=True)
    slug: str = Field(index=True, unique=True)
    name: str
    brand_name: str
    accent_color: str = "#1FB57A"
    default_sport: str = "golf"
    created_at: float = Field(default_factory=now)


class User(SQLModel, table=True):
    id: str = Field(default_factory=new_id, primary_key=True)
    email: str = Field(index=True, unique=True)
    display_name: str
    created_at: float = Field(default_factory=now)


class Membership(SQLModel, table=True):
    id: str = Field(default_factory=new_id, primary_key=True)
    tenant_id: str = Field(index=True, foreign_key="tenant.id")
    user_id: str = Field(index=True, foreign_key="user.id")
    role: str = "owner"  # owner | coach | player


class Player(SQLModel, table=True):
    id: str = Field(default_factory=new_id, primary_key=True)
    tenant_id: str = Field(index=True, foreign_key="tenant.id")
    name: str
    height_cm: float = 180.0
    handedness: str = "right"  # right | left
    build: str = ""  # slim | slim_athletic | athletic | strong ("" = unbekannt)
    wingspan_cm: Optional[float] = None  # Spannweite (Fingerspitze–Fingerspitze)
    role_model: str = ""  # Pro-Vorbild-ID ("" = automatisch bester Körperbau-Match)
    user_id: Optional[str] = Field(default=None, foreign_key="user.id")  # Phase 2: Spieler-Login
    created_at: float = Field(default_factory=now)


class TrainingSession(SQLModel, table=True):
    id: str = Field(default_factory=new_id, primary_key=True)
    tenant_id: str = Field(index=True, foreign_key="tenant.id")
    player_id: str = Field(index=True, foreign_key="player.id")
    sport: str = "golf"
    kind: str = "clip"  # clip | range_session
    title: str = ""
    created_at: float = Field(default_factory=now)


class Video(SQLModel, table=True):
    id: str = Field(default_factory=new_id, primary_key=True)
    tenant_id: str = Field(index=True, foreign_key="tenant.id")
    session_id: str = Field(index=True, foreign_key="trainingsession.id")
    perspective: str = "face_on"  # face_on | down_the_line | other  (Mehrkamera: mehrere Videos pro Session)
    camera_label: str = ""
    original_filename: str = ""
    original_key: str = ""
    proxy_key: str = ""
    fps: float = 0.0
    frame_count: int = 0
    width: int = 0
    height: int = 0
    duration_s: float = 0.0
    created_at: float = Field(default_factory=now)


class Analysis(SQLModel, table=True):
    id: str = Field(default_factory=new_id, primary_key=True)
    tenant_id: str = Field(index=True, foreign_key="tenant.id")
    session_id: str = Field(index=True, foreign_key="trainingsession.id")
    video_id: str = Field(index=True, foreign_key="video.id")
    player_id: str = Field(index=True, foreign_key="player.id")
    sport: str = "golf"
    # created → tracking → awaiting_review → evaluating → done | error
    status: str = "created"
    engine_requested: str = "auto"  # auto | mediapipe | mock
    engine_used: str = ""
    frame_step: int = 3
    height_cm: float = 180.0
    handedness: str = "right"
    mode: str = "clip"  # clip | range_session
    tracking_key: str = ""
    results_key: str = ""
    swing_count: int = 0
    session_score: Optional[float] = None
    session_label: str = ""
    error: str = ""
    job_id: str = ""
    created_at: float = Field(default_factory=now)
    updated_at: float = Field(default_factory=now)


class Export(SQLModel, table=True):
    id: str = Field(default_factory=new_id, primary_key=True)
    tenant_id: str = Field(index=True, foreign_key="tenant.id")
    analysis_id: str = Field(index=True, foreign_key="analysis.id")
    kind: str  # coach_video | session_video | report_pdf
    mirror: bool = False  # an der Hochachse gespiegelt (Linkshänder ↔ Rechtshänder)
    status: str = "queued"  # queued | running | done | error
    storage_key: str = ""
    job_id: str = ""
    error: str = ""
    created_at: float = Field(default_factory=now)


class Comment(SQLModel, table=True):
    """Phase 2: Coach-Kommentare pro Analyse/Schwung (API vorhanden, UI folgt)."""

    id: str = Field(default_factory=new_id, primary_key=True)
    tenant_id: str = Field(index=True, foreign_key="tenant.id")
    analysis_id: str = Field(index=True, foreign_key="analysis.id")
    swing_index: Optional[int] = None
    author_user_id: str = Field(foreign_key="user.id")
    text: str
    created_at: float = Field(default_factory=now)
