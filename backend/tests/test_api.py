"""API contract: endpoints return the expected shapes."""
import pytest
from fastapi.testclient import TestClient


@pytest.fixture(scope="module")
def client():
    from app.main import app
    with TestClient(app) as c:
        yield c


def test_health_and_meta(client):
    assert client.get("/api/health").json()["ok"]
    m = client.get("/api/meta").json()
    assert m["mode"] == "offline" and len(m["zones"]) >= 8


def test_seeded_runs_exist(client):
    runs = client.get("/api/runs").json()
    ids = {r["id"] for r in runs}
    assert "seed-night_intruder" in ids and all(r["status"] == "completed" for r in runs)


def test_frames_query(client):
    rows = client.get("/api/frames", params={"run_id": "seed-repeat_vehicle", "object": "truck"}).json()
    assert rows and {"frame_id", "ts", "zone", "description", "detections"} <= rows[0].keys()


def test_alerts_entities_events(client):
    alerts = client.get("/api/alerts", params={"run_id": "seed-night_intruder"}).json()
    assert {a["rule_id"] for a in alerts} >= {"loitering", "restricted_zone_night"}
    assert {"severity", "message", "recommendation", "escalations"} <= alerts[0].keys()
    ents = client.get("/api/entities", params={"run_id": "seed-night_intruder"}).json()
    hoodie = next(e for e in ents if "hoodie" in e["label"])
    detail = client.get(f"/api/entities/{hoodie['id']}", params={"run_id": "seed-night_intruder"}).json()
    assert detail["sightings"]
    assert client.get("/api/events", params={"run_id": "seed-night_intruder"}).json()


def test_search_ask_summary(client):
    s = client.get("/api/search", params={"q": "person at the garage at night", "run_id": "seed-night_intruder"}).json()
    assert s["results"] and s["results"][0]["zone"] == "garage"
    a = client.post("/api/ask", json={"question": "What objects were in the video?"}).json()
    assert a["answer"] and isinstance(a["citations"], list)
    sm = client.get("/api/summary", params={"run_id": "seed-night_intruder"}).json()
    assert sm["one_sentence"] and len(sm["timeline"]) == 24


def test_inject_live_frame(client):
    r = client.post("/api/frames", json={"description": "person in red jacket climbing the fence",
                                         "zone": "perimeter", "ts": "2026-12-10T01:00:00"}).json()
    assert r["zone"]["zone_id"] == "perimeter"
    assert {a["rule_id"] for a in r["new_alerts"]} >= {"suspicious_behaviour", "restricted_zone_night"}


def test_ack_alert(client):
    a = client.get("/api/alerts", params={"run_id": "seed-night_intruder"}).json()[0]
    r = client.post(f"/api/alerts/{a['id']}/ack", params={"run_id": "seed-night_intruder"}).json()
    assert r["status"] == "acknowledged"


def test_replay_run_starts(client):
    r = client.post("/api/runs", json={"source": "scenario:normal_day", "speed": 20}).json()
    assert r["status"] == "running" and r["frames_total"] == 49
