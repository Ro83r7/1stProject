"""Storage-Abstraktion mit strikter Mandantentrennung.

Jeder Schlüssel beginnt mit ``tenants/<tenant_id>/…`` – Assets verschiedener
Organisationen liegen also physisch getrennt. Phase 2: ``S3Storage`` /
``R2Storage`` implementieren dieselbe Schnittstelle (signierte URLs statt
lokaler Pfade).
"""
from __future__ import annotations

import shutil
from abc import ABC, abstractmethod
from pathlib import Path
from typing import BinaryIO

from ..config import settings


def tenant_key(tenant_id: str, *parts: str) -> str:
    safe = [p.strip("/").replace("..", "") for p in parts if p]
    return "/".join(["tenants", tenant_id, *safe])


class StorageBackend(ABC):
    @abstractmethod
    def save_stream(self, key: str, stream: BinaryIO) -> int: ...

    @abstractmethod
    def save_bytes(self, key: str, data: bytes) -> None: ...

    @abstractmethod
    def read_bytes(self, key: str) -> bytes: ...

    @abstractmethod
    def exists(self, key: str) -> bool: ...

    @abstractmethod
    def local_path(self, key: str) -> Path:
        """Lokaler Pfad für Verarbeitung (Cloud-Backends laden hier in einen Cache)."""

    @abstractmethod
    def delete_prefix(self, prefix: str) -> None: ...


class LocalStorage(StorageBackend):
    def __init__(self, root: Path):
        self.root = root
        self.root.mkdir(parents=True, exist_ok=True)

    def _p(self, key: str) -> Path:
        p = (self.root / key).resolve()
        if not str(p).startswith(str(self.root.resolve())):
            raise ValueError("Ungültiger Storage-Key")
        return p

    def save_stream(self, key: str, stream: BinaryIO) -> int:
        p = self._p(key)
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, "wb") as f:
            shutil.copyfileobj(stream, f, length=1024 * 1024)
        return p.stat().st_size

    def save_bytes(self, key: str, data: bytes) -> None:
        p = self._p(key)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)

    def read_bytes(self, key: str) -> bytes:
        return self._p(key).read_bytes()

    def exists(self, key: str) -> bool:
        return self._p(key).exists()

    def local_path(self, key: str) -> Path:
        p = self._p(key)
        p.parent.mkdir(parents=True, exist_ok=True)
        return p

    def delete_prefix(self, prefix: str) -> None:
        p = self._p(prefix)
        if p.is_dir():
            shutil.rmtree(p)
        elif p.exists():
            p.unlink()


_storage: StorageBackend | None = None


def get_storage() -> StorageBackend:
    global _storage
    if _storage is None:
        if settings.storage_backend != "local":
            raise NotImplementedError(f"Storage-Backend '{settings.storage_backend}' ist Phase 2")
        _storage = LocalStorage(settings.data_dir / "assets")
    return _storage
