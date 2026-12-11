from datetime import timedelta

from sqlalchemy.orm import Session

from pingmori.infrastructure.db import now
from pingmori.infrastructure.probe import ProbeResult
from pingmori.worker import tick


def create(client, headers, **data):
    response = client.post("/api/v1/monitors", headers=headers, json={"name": "Demo", **data})
    assert response.status_code == 201, response.text
    return response.json()


def read(client, headers, endpoint):
    return client.get("/api/v1/" + endpoint, headers=headers).json()


def test_auth_and_dashboard(client, admin_headers):
    assert client.get("/").status_code == 200
    assert client.get("/api/v1/monitors").status_code == 401
    assert client.get("/healthz").json() == {"status": "ok"}
    assert read(client, admin_headers, "summary")["monitors"] == 0


def test_request_validation(client, admin_headers):
    for data in (
        {"name": " ", "kind": "heartbeat"},
        {"name": "Demo", "kind": "http"},
        {"name": "Demo", "kind": "heartbeat", "url": "https://example.com"},
    ):
        assert client.post("/api/v1/monitors", headers=admin_headers, json=data).status_code == 422

    monitor = create(client, admin_headers, kind="job")
    response = client.post(
        f"/api/v1/monitors/{monitor['id']}/events",
        headers={"X-Monitor-Key": monitor["ingest_key"]},
        json={"run_id": "run-1", "event_id": "1", "event": "invalid"},
    )
    assert response.status_code == 422


def test_http_down_deduplicated_and_recovered(client, engine, admin_headers):
    create(client, admin_headers, kind="http", url="https://example.com/health", interval=10)
    start = now()

    def down(*_):
        return ProbeResult(False, 10, 503, "HTTP 503")

    def up(*_):
        return ProbeResult(True, 20, 200, "HTTP 200")

    with Session(engine) as db:
        tick(db, start, down)
        tick(db, start + timedelta(seconds=11), down)
        tick(db, start + timedelta(seconds=22), up)
    incidents = read(client, admin_headers, "incidents")
    assert len(incidents) == 1 and incidents[0]["closed_at"]
    assert len(read(client, admin_headers, "notifications")) == 2
    assert read(client, admin_headers, "monitors")[0]["status"] == "healthy"


def test_heartbeat_timeout_and_recovery(client, engine, admin_headers):
    m = create(client, admin_headers, kind="heartbeat", interval=10, grace=2)
    path = f"/api/v1/monitors/{m['id']}/heartbeat"
    assert client.post(path, headers={"X-Monitor-Key": "wrong"}).status_code == 401
    with Session(engine) as db:
        tick(db, now() + timedelta(seconds=20))
    assert read(client, admin_headers, "incidents")[0]["closed_at"] is None
    assert client.post(path, headers={"X-Monitor-Key": m["ingest_key"]}).status_code == 200
    assert read(client, admin_headers, "incidents")[0]["closed_at"] is not None
    assert "ingest_key" not in read(client, admin_headers, "monitors")[0]


def test_job_lifecycle_and_event_dedup(client, engine, admin_headers):
    m = create(client, admin_headers, kind="job", timeout=10)
    path = f"/api/v1/monitors/{m['id']}/events"
    headers = {"X-Monitor-Key": m["ingest_key"]}

    def send(event, event_id):
        return client.post(
            path, headers=headers, json={"run_id": "run-1", "event": event, "event_id": event_id}
        )

    assert send("completed", "invalid").status_code == 409
    assert send("queued", "1").json()["status"] == "queued"
    assert send("started", "2").json()["status"] == "running"
    assert send("started", "2").status_code == 200
    assert send("failed", "2").status_code == 409
    with Session(engine) as db:
        tick(db, now() + timedelta(seconds=20))
    assert read(client, admin_headers, "jobs")[0]["status"] == "timed_out"
    assert send("completed", "3").json()["status"] == "completed"
    assert len(read(client, admin_headers, "jobs")) == 1
    assert read(client, admin_headers, "incidents")[0]["closed_at"]


def test_queue_timeout_and_failure(client, engine, admin_headers):
    m = create(client, admin_headers, kind="job", queue_timeout=10)
    path = f"/api/v1/monitors/{m['id']}/events"
    h = {"X-Monitor-Key": m["ingest_key"]}
    assert (
        client.post(
            path, headers=h, json={"run_id": "queued", "event": "queued", "event_id": "1"}
        ).status_code
        == 200
    )
    with Session(engine) as db:
        tick(db, now() + timedelta(seconds=20))
    assert "queue timeout" in read(client, admin_headers, "incidents")[0]["reason"]
    assert (
        client.post(
            path, headers=h, json={"run_id": "fail", "event": "started", "event_id": "2"}
        ).status_code
        == 200
    )
    assert (
        client.post(
            path, headers=h, json={"run_id": "fail", "event": "failed", "event_id": "3"}
        ).status_code
        == 200
    )
    assert len(read(client, admin_headers, "incidents")) == 2


def test_key_rotation(client, admin_headers):
    m = create(client, admin_headers, kind="heartbeat")
    base = f"/api/v1/monitors/{m['id']}"
    new = client.post(base + "/rotate-key", headers=admin_headers).json()["ingest_key"]
    assert (
        client.post(base + "/heartbeat", headers={"X-Monitor-Key": m["ingest_key"]}).status_code
        == 401
    )
    assert client.post(base + "/heartbeat", headers={"X-Monitor-Key": new}).status_code == 200


def test_pause_and_resume(client, engine, admin_headers):
    m = create(client, admin_headers, kind="heartbeat", interval=10, grace=0)
    base = f"/api/v1/monitors/{m['id']}"
    assert client.post(base + "/pause", headers=admin_headers).json()["enabled"] is False
    assert read(client, admin_headers, "summary")["monitors"] == 0
    with Session(engine) as db:
        tick(db, now() + timedelta(seconds=20))
    assert read(client, admin_headers, "incidents") == []
    assert client.post(base + "/resume", headers=admin_headers).json()["enabled"] is True
