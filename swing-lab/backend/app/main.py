"""Swing Lab – FastAPI-App. Start: ``uvicorn app.main:app --host 0.0.0.0 --port 8000`` (siehe start.sh)."""
from __future__ import annotations

import threading
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .api.routes import router
from .config import settings
from .db.database import init_db
from .pipeline.pose.registry import mediapipe_status


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    # MediaPipe-Modell im Hintergrund vorbereiten (erster Start lädt ~9 MB)
    threading.Thread(target=mediapipe_status, daemon=True).start()
    yield


app = FastAPI(title="Swing Lab", version="0.1.0", lifespan=lifespan)
app.include_router(router)


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(settings.frontend_dir / "index.html", headers={"Cache-Control": "no-cache"})


app.mount("/", StaticFiles(directory=settings.frontend_dir), name="frontend")
