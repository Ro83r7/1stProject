from __future__ import annotations

from contextlib import contextmanager
from typing import Iterator

from sqlmodel import Session, SQLModel, create_engine, select

from ..config import settings
from . import models

_engine = None


def get_engine():
    global _engine
    if _engine is None:
        settings.data_dir.mkdir(parents=True, exist_ok=True)
        connect_args = {"check_same_thread": False} if settings.db_url.startswith("sqlite") else {}
        _engine = create_engine(settings.db_url, connect_args=connect_args)
    return _engine


def init_db() -> None:
    engine = get_engine()
    SQLModel.metadata.create_all(engine)
    _add_missing_columns(engine)
    with Session(engine) as s:
        _seed(s)
        _recover_stale(s)


def _add_missing_columns(engine) -> None:
    """Mini-Migration für das MVP: neue Spalten in bestehenden SQLite-Tabellen ergänzen.
    (Phase 2 mit Postgres: Alembic-Migrationen.)"""
    from sqlalchemy import inspect, text
    insp = inspect(engine)
    with engine.begin() as conn:
        for table in SQLModel.metadata.sorted_tables:
            if not insp.has_table(table.name):
                continue
            have = {c["name"] for c in insp.get_columns(table.name)}
            for col in table.columns:
                if col.name in have:
                    continue
                default = col.default.arg if col.default is not None and not callable(col.default.arg) else None
                ddl = f'ALTER TABLE "{table.name}" ADD COLUMN "{col.name}" {col.type.compile(engine.dialect)}'
                if default is not None:
                    lit = int(default) if isinstance(default, bool) else default
                    ddl += f" DEFAULT {lit!r}" if not isinstance(lit, str) else f" DEFAULT '{lit}'"
                conn.execute(text(ddl))


@contextmanager
def session_scope() -> Iterator[Session]:
    with Session(get_engine(), expire_on_commit=False) as s:
        yield s


def get_session() -> Iterator[Session]:
    with Session(get_engine(), expire_on_commit=False) as s:
        yield s


def _seed(s: Session) -> None:
    """Legt Default-Mandant + Dev-User an (MVP ohne Login)."""
    tenant = s.exec(select(models.Tenant).where(models.Tenant.slug == settings.default_tenant_slug)).first()
    if tenant is None:
        tenant = models.Tenant(
            slug=settings.default_tenant_slug,
            name="Mein Coaching",
            brand_name=settings.default_brand_name,
            accent_color=settings.default_accent,
        )
        s.add(tenant)
    user = s.exec(select(models.User).where(models.User.email == "dev@localhost")).first()
    if user is None:
        user = models.User(email="dev@localhost", display_name="Coach (lokal)")
        s.add(user)
    s.commit()
    m = s.exec(
        select(models.Membership).where(
            models.Membership.tenant_id == tenant.id, models.Membership.user_id == user.id
        )
    ).first()
    if m is None:
        s.add(models.Membership(tenant_id=tenant.id, user_id=user.id, role="owner"))
        s.commit()


def _recover_stale(s: Session) -> None:
    """Jobs leben im MVP im Prozess – nach Neustart hängende Status zurücksetzen."""
    for a in s.exec(select(models.Analysis).where(models.Analysis.status.in_(["tracking", "evaluating"]))):
        a.status = "error"
        a.error = "Server wurde während der Verarbeitung neu gestartet – bitte erneut starten."
        s.add(a)
    for e in s.exec(select(models.Export).where(models.Export.status.in_(["queued", "running"]))):
        e.status = "error"
        e.error = "Server-Neustart während des Exports"
        s.add(e)
    s.commit()
