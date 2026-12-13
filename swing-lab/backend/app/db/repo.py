"""Mandantengebundenes Repository: jede Abfrage wird automatisch auf tenant_id gefiltert."""
from __future__ import annotations

from typing import Type, TypeVar

from fastapi import HTTPException
from sqlmodel import Session, SQLModel, select

from . import models

T = TypeVar("T", bound=SQLModel)


class TenantRepo:
    def __init__(self, s: Session, tenant_id: str):
        self.s = s
        self.tenant_id = tenant_id

    def get(self, model: Type[T], obj_id: str) -> T:
        obj = self.s.get(model, obj_id)
        if obj is None or getattr(obj, "tenant_id", None) != self.tenant_id:
            raise HTTPException(404, f"{model.__name__} nicht gefunden")
        return obj

    def list(self, model: Type[T], *where, order_by=None, limit: int | None = None) -> list[T]:
        q = select(model).where(model.tenant_id == self.tenant_id, *where)  # type: ignore[attr-defined]
        if order_by is not None:
            q = q.order_by(order_by)
        if limit:
            q = q.limit(limit)
        return list(self.s.exec(q))

    def add(self, obj: T) -> T:
        if getattr(obj, "tenant_id", None) != self.tenant_id:
            raise ValueError("tenant_id passt nicht zum Kontext")
        if hasattr(obj, "updated_at"):
            obj.updated_at = models.now()  # type: ignore[attr-defined]
        self.s.add(obj)
        self.s.commit()
        self.s.refresh(obj)
        return obj

    def delete(self, obj: SQLModel) -> None:
        self.s.delete(obj)
        self.s.commit()
