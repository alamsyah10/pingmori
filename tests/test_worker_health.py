from datetime import datetime, timedelta

import pytest
from sqlalchemy import delete
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from pingmori import worker
from pingmori.application import worker_health
from pingmori.config import settings
from pingmori.infrastructure.db import iso
from pingmori.infrastructure.models import WorkerHealth

DETAIL = "/api/v1/worker-health"


def test_startup_and_access_control(client, admin_headers):
    assert client.get("/healthz").json() == {"status": "ok"}
    assert client.get("/readyz").status_code == 503
    assert client.get(DETAIL).status_code == 401
    response = client.get(DETAIL, headers=admin_headers)
    assert response.status_code == 200
    assert response.json() == {
        "status": "pending",
        "last_success_at": None,
        "last_failure_at": None,
        "last_error": None,
        "stale_threshold_seconds": settings().worker_stale_seconds,
    }


def test_stopped_worker_and_recovery(client, engine, admin_headers, monkeypatch):
    start = datetime(2026, 1, 1)
    clock = start
    monkeypatch.setattr(worker_health, "now", lambda: clock)
    monkeypatch.setattr(settings(), "worker_stale_seconds", 12)
    with Session(engine) as db:
        worker.run_cycle(db)
    clock = start + timedelta(seconds=11)
    assert client.get("/readyz").status_code == 200
    clock = start + timedelta(seconds=12)
    assert client.get("/readyz").status_code == 503
    assert client.get("/healthz").json() == {"status": "ok"}
    snapshot = client.get(DETAIL, headers=admin_headers).json()
    assert snapshot["status"] == "stale"
    assert snapshot["stale_threshold_seconds"] == 12
    assert snapshot["last_success_at"] == iso(start)
    with Session(engine) as db:
        worker.run_cycle(db)
    assert client.get("/readyz").json() == {"status": "ready"}
    assert client.get(DETAIL, headers=admin_headers).json()["last_success_at"] == iso(clock)


@pytest.mark.parametrize("stage", ["tick", "deliver"])
def test_failed_cycle_and_recovery(client, engine, admin_headers, monkeypatch, stage):
    with Session(engine) as db:
        worker.run_cycle(db)
    before = client.get(DETAIL, headers=admin_headers).json()["last_success_at"]

    def fail(db):
        # Even an uncommitted delete must be rolled back before recording failure.
        db.execute(delete(WorkerHealth))
        raise RuntimeError("sensitive data")

    with monkeypatch.context() as patch:
        patch.setattr(worker, stage, fail)
        with Session(engine) as db, pytest.raises(RuntimeError):
            worker.run_cycle(db)

    assert client.get("/readyz").status_code == 503
    response = client.get(DETAIL, headers=admin_headers)
    assert "sensitive data" not in response.text
    failed = response.json()
    assert failed["status"] == "failed"
    assert failed["last_error"] == "RuntimeError"
    assert failed["last_success_at"] == before
    assert failed["last_failure_at"] is not None

    with Session(engine) as db:
        worker.run_cycle(db)
    recovered = client.get(DETAIL, headers=admin_headers).json()
    assert recovered["status"] == "healthy"
    assert recovered["last_error"] is None
    assert recovered["last_failure_at"] == failed["last_failure_at"]
    assert client.get("/readyz").status_code == 200


def test_first_cycle_failure(client, engine, admin_headers, monkeypatch):
    def fail(db):
        raise ValueError("cannot run")

    monkeypatch.setattr(worker, "tick", fail)
    with Session(engine) as db, pytest.raises(ValueError):
        worker.run_cycle(db)
    snapshot = client.get(DETAIL, headers=admin_headers).json()
    assert snapshot["status"] == "failed"
    assert snapshot["last_success_at"] is None
    assert client.get("/readyz").status_code == 503


def test_unavailable_database(client, admin_headers, monkeypatch):
    def unavailable(*args, **kwargs):
        raise SQLAlchemyError("sensitive data")

    monkeypatch.setattr(Session, "get", unavailable)
    for path in ("/readyz", DETAIL):
        response = client.get(path, headers=admin_headers)
        assert response.status_code == 503
        assert "sensitive data" not in response.text


def test_down_target_is_a_successful_cycle(client, engine, admin_headers, monkeypatch):
    from pingmori.infrastructure.probe import ProbeResult

    monitor = client.post(
        "/api/v1/monitors",
        headers=admin_headers,
        json={"name": "Demo", "kind": "http", "url": "https://example.com"},
    )
    assert monitor.status_code == 201
    tick = worker.tick
    monkeypatch.setattr(
        worker,
        "tick",
        lambda db: tick(db, checker=lambda *_: ProbeResult(False, 2, 503, "HTTP 503")),
    )
    monkeypatch.setattr(settings(), "smtp_host", "")
    with Session(engine) as db:
        worker.run_cycle(db)
    assert client.get("/api/v1/monitors", headers=admin_headers).json()[0]["status"] == "down"
    assert client.get(DETAIL, headers=admin_headers).json()["status"] == "healthy"
    assert client.get("/readyz").status_code == 200
