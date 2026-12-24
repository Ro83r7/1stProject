"""API-Tests: Mandantentrennung + kompletter Workflow (Upload → Tracking → Bewertung → 4 Exporte) im MOCK-Modus."""
import time

import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def _wait(client, url, done, headers=None, timeout=180):
    t = time.time()
    while time.time() - t < timeout:
        r = client.get(url, headers=headers or {}).json()
        if r["status"] in done or r["status"] == "error":
            return r
        time.sleep(0.5)
    raise TimeoutError(url)


def test_tenant_isolation(client):
    t = client.post("/api/tenants", json={"name": "Club B", "brand_name": "Club B Academy", "accent_color": "#2E86DE"}).json()
    hb = {"X-Tenant": t["slug"]}
    pb = client.post("/api/players", json={"name": "Nur in B", "height_cm": 170}, headers=hb).json()
    names_default = [p["name"] for p in client.get("/api/players").json()]
    assert "Nur in B" not in names_default
    assert client.get(f"/api/players/{pb['id']}/history").status_code == 404  # fremder Mandant
    assert client.get(f"/api/players/{pb['id']}/history", headers=hb).status_code == 200
    assert client.get("/api/meta", headers=hb).json()["tenant"]["brand_name"] == "Club B Academy"


def test_full_workflow(client, blank_video):
    p = client.post("/api/players", json={"name": "Test Spieler", "height_cm": 182, "handedness": "right"}).json()
    with open(blank_video, "rb") as f:
        a = client.post("/api/analyses", data={"player_id": p["id"], "perspective": "face_on", "mode": "range_session",
                                               "frame_step": "3", "engine": "mock"},
                        files={"file": ("session.mp4", f, "video/mp4")}).json()
    a = _wait(client, f"/api/analyses/{a['id']}", {"awaiting_review"})
    assert a["status"] == "awaiting_review", a.get("error")
    assert a["tracking"]["stills"]
    still = a["tracking"]["stills"][0]["file"]
    assert client.get(f"/api/analyses/{a['id']}/stills/{still}").headers["content-type"] == "image/jpeg"
    assert client.post(f"/api/analyses/{a['id']}/exports", json={"kind": "report_pdf"}).status_code == 409

    client.post(f"/api/analyses/{a['id']}/evaluate")
    a = _wait(client, f"/api/analyses/{a['id']}", {"done"})
    assert a["status"] == "done" and a["results"]["session"]["score"] is not None

    for kind, mime in [("coach_video", "video/mp4"), ("session_video", "video/mp4"), ("report_pdf", "application/pdf"),
                       ("positions", "image/jpeg")]:
        e = client.post(f"/api/analyses/{a['id']}/exports", json={"kind": kind}).json()
        e = _wait(client, f"/api/exports/{e['id']}", {"done"}, timeout=300)
        assert e["status"] == "done", e["error"]
        r = client.get(f"/api/exports/{e['id']}/file")
        assert r.headers["content-type"].startswith(mime) and len(r.content) > 1000
        if kind == "report_pdf":
            assert r.content[:4] == b"%PDF"
