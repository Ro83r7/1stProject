"""Hintergrund-Jobs (Tracking, Bewertung, Exporte).

Phase 1: ``ThreadJobRunner`` – ein Thread-Pool im selben Prozess.
Phase 2: ``QueueJobRunner`` (z. B. Redis/RQ, Celery oder Cloud-Worker mit GPU).
Jobs bekommen nur IDs übergeben und lesen alles Weitere aus DB/Storage –
dadurch sind sie ohne Umbau in einen separaten Worker-Prozess verschiebbar.
"""
from __future__ import annotations

import threading
import time
import traceback
import uuid
from abc import ABC, abstractmethod
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from typing import Any, Callable

from ..config import settings


@dataclass
class Job:
    id: str
    tenant_id: str
    kind: str
    ref_id: str
    status: str = "queued"  # queued | running | done | error
    progress: float = 0.0
    message: str = "Wartet …"
    error: str | None = None
    created_at: float = field(default_factory=time.time)
    finished_at: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class JobContext:
    """Wird an Job-Funktionen übergeben, um Fortschritt zu melden."""

    def __init__(self, job: Job):
        self.job = job

    def progress(self, value: float, message: str | None = None) -> None:
        self.job.progress = max(0.0, min(1.0, value))
        if message:
            self.job.message = message


JobFn = Callable[[JobContext], None]


class JobRunner(ABC):
    @abstractmethod
    def submit(self, tenant_id: str, kind: str, ref_id: str, fn: JobFn) -> Job: ...

    @abstractmethod
    def get(self, job_id: str) -> Job | None: ...


class ThreadJobRunner(JobRunner):
    def __init__(self, workers: int):
        self._pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="swing-job")
        self._jobs: dict[str, Job] = {}
        self._lock = threading.Lock()

    def submit(self, tenant_id: str, kind: str, ref_id: str, fn: JobFn) -> Job:
        job = Job(id=uuid.uuid4().hex, tenant_id=tenant_id, kind=kind, ref_id=ref_id)
        with self._lock:
            self._jobs[job.id] = job

        def run() -> None:
            job.status = "running"
            job.message = "Läuft …"
            try:
                fn(JobContext(job))
                job.status = "done"
                job.progress = 1.0
                job.message = "Fertig"
            except Exception as exc:  # noqa: BLE001 – Fehler an UI melden
                traceback.print_exc()
                job.status = "error"
                job.error = f"{type(exc).__name__}: {exc}"
                job.message = "Fehler"
            finally:
                job.finished_at = time.time()

        self._pool.submit(run)
        return job

    def get(self, job_id: str) -> Job | None:
        return self._jobs.get(job_id)


_runner: JobRunner | None = None


def get_job_runner() -> JobRunner:
    global _runner
    if _runner is None:
        if settings.job_backend != "thread":
            raise NotImplementedError(f"Job-Backend '{settings.job_backend}' ist Phase 2")
        _runner = ThreadJobRunner(settings.worker_threads)
    return _runner
