"""Request-Kontext: wer (User) handelt in welchem Mandanten (Tenant) mit welcher Rolle.

MVP (AUTH_MODE=dev): kein Login. Der Mandant wird über den Header
``X-Tenant`` (Slug) gewählt, Default = "default"; der lokale Dev-User ist
Owner aller Mandanten, die er anlegt.
Phase 2 (AUTH_MODE=oidc): Token prüfen → user_id, Membership → Rolle.
Nur diese Datei ändert sich dafür.
"""
from __future__ import annotations

from dataclasses import dataclass

from fastapi import Depends, Header, HTTPException, Query
from sqlmodel import Session, select

from ..config import settings
from ..db import models
from ..db.database import get_session

ROLE_RANK = {"player": 1, "coach": 2, "owner": 3}


@dataclass(frozen=True)
class RequestContext:
    tenant: models.Tenant
    user: models.User
    role: str

    @property
    def tenant_id(self) -> str:
        return self.tenant.id

    def require(self, min_role: str) -> None:
        if ROLE_RANK.get(self.role, 0) < ROLE_RANK[min_role]:
            raise HTTPException(403, f"Rolle '{min_role}' erforderlich")


def get_context(
    x_tenant: str | None = Header(default=None),
    tenant_q: str | None = Query(default=None, alias="tenant", description="Alternative zum Header (für <img>/<video>-URLs)"),
    s: Session = Depends(get_session),
) -> RequestContext:
    if settings.auth_mode != "dev":
        raise HTTPException(501, "Auth-Modus noch nicht implementiert (Phase 2)")
    slug = x_tenant or tenant_q or settings.default_tenant_slug
    tenant = s.exec(select(models.Tenant).where(models.Tenant.slug == slug)).first()
    if tenant is None:
        raise HTTPException(404, f"Mandant '{slug}' nicht gefunden")
    user = s.exec(select(models.User).where(models.User.email == "dev@localhost")).one()
    m = s.exec(
        select(models.Membership).where(
            models.Membership.tenant_id == tenant.id, models.Membership.user_id == user.id
        )
    ).first()
    if m is None:
        raise HTTPException(403, "Kein Zugriff auf diesen Mandanten")
    return RequestContext(tenant=tenant, user=user, role=m.role)
