import logging
import smtplib
from datetime import datetime, timedelta
from unittest.mock import MagicMock

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from pingmori import worker
from pingmori.application.incidents import set_incident
from pingmori.config import settings
from pingmori.infrastructure.models import Incident, JobRun, Monitor, Notification

START = datetime(2026, 1, 1, 9)


@pytest.fixture
def clock(monkeypatch):
    current = START
    monkeypatch.setattr(worker, "now", lambda: current)

    def advance(seconds):
        nonlocal current
        current += timedelta(seconds=seconds)
        return current

    return advance


@pytest.fixture
def smtp(monkeypatch):
    cfg = settings()
    monkeypatch.setattr(cfg, "smtp_host", "smtp.example.test")
    monkeypatch.setattr(cfg, "smtp_from", "alerts@example.test")
    monkeypatch.setattr(cfg, "smtp_to", "admin@example.test")
    monkeypatch.setattr(cfg, "smtp_username", "")
    monkeypatch.setattr(cfg, "smtp_starttls", False)
    transport = MagicMock()
    monkeypatch.setattr(smtplib, "SMTP", transport)
    return transport.return_value.__enter__.return_value


@pytest.fixture
def db(engine):
    with Session(engine, expire_on_commit=False) as session:
        yield session


def monitor(db, name="API", kind="heartbeat"):
    target = Monitor(name=name, kind=kind, interval=10, grace=0, timeout=10, queue_timeout=10)
    db.add(target)
    db.flush()
    return target


def test_skip_open_after_recovery(db, clock, smtp, client, admin_headers):
    target = monitor(db)
    smtp.send_message.side_effect = [smtplib.SMTPException("offline"), None, None]
    set_incident(db, target, "timeout", at=START)
    db.commit()
    worker.deliver(db)
    notice = db.scalars(select(Notification)).one()
    assert (notice.state, notice.attempts) == ("pending", 1)
    assert notice.next_attempt == START + timedelta(minutes=1)

    set_incident(db, target, None, at=clock(10))
    db.commit()
    worker.deliver(db)
    assert smtp.send_message.call_count == 2
    assert smtp.send_message.call_args.args[0].get_content().strip() == "RECOVERED | API"

    clock(50)
    worker.deliver(db)
    assert smtp.send_message.call_count == 2
    history = client.get("/api/v1/notifications", headers=admin_headers).json()
    assert [(n["message"], n["state"], n["attempts"]) for n in history] == [
        ("RECOVERED | API", "sent", 0),
        ("OPEN | API: timeout", "skipped", 1),
    ]


def test_retry_only_when_due_and_stop_after_five_failures(db, clock, smtp):
    smtp.send_message.side_effect = OSError("offline")
    set_incident(db, monitor(db), "timeout", at=START)
    db.commit()
    notice = db.scalars(select(Notification)).one()
    current = START
    for failures, delay in enumerate((60, 120, 240, 480), start=1):
        worker.deliver(db)
        assert (notice.state, notice.attempts) == ("pending", failures)
        assert notice.next_attempt == current + timedelta(seconds=delay)
        clock(delay - 1)
        worker.deliver(db)
        assert smtp.send_message.call_count == failures
        current = clock(1)

    worker.deliver(db)
    assert (notice.state, notice.attempts) == ("failed", 5)
    clock(3600)
    worker.deliver(db)
    assert smtp.send_message.call_count == 5


def test_unrelated_incident_succeeds_while_first_retries(db, clock, smtp):
    smtp.send_message.side_effect = [OSError("offline"), None, None]
    set_incident(db, monitor(db, "A"), "timeout", at=START)
    set_incident(db, monitor(db, "B"), "timeout", at=clock(1))
    db.commit()
    worker.deliver(db)
    a, b = db.scalars(select(Notification).order_by(Notification.created_at)).all()
    assert (a.state, b.state) == ("pending", "sent")
    clock(60)
    worker.deliver(db)
    assert (a.state, a.attempts) == ("sent", 1)
    clock(3600)
    worker.deliver(db)
    assert [call.args[0].get_content().strip() for call in smtp.send_message.call_args_list] == [
        "OPEN | A: timeout",
        "OPEN | B: timeout",
        "OPEN | A: timeout",
    ]


def test_smtp_success_with_tls_and_login(db, clock, smtp, monkeypatch):
    monkeypatch.setattr(settings(), "smtp_starttls", True)
    monkeypatch.setattr(settings(), "smtp_username", "user")
    monkeypatch.setattr(settings(), "smtp_password", "test-password")
    set_incident(db, monitor(db), "timeout", at=START)
    db.commit()
    worker.deliver(db)
    smtp.starttls.assert_called_once()
    smtp.login.assert_called_once_with("user", "test-password")
    smtp.send_message.assert_called_once()
    message = smtp.send_message.call_args.args[0]
    assert message["To"] == "admin@example.test"
    assert message["From"] == "alerts@example.test"
    assert message.get_content().strip() == "OPEN | API: timeout"
    notice = db.scalars(select(Notification)).one()
    assert (notice.state, notice.attempts) == ("sent", 0)


def test_local_logging_is_terminal(db, clock, smtp, caplog, monkeypatch):
    monkeypatch.setattr(settings(), "smtp_host", "")
    set_incident(db, monitor(db), "timeout", at=START)
    db.commit()
    with caplog.at_level(logging.INFO):
        worker.deliver(db)
        clock(60)
        worker.deliver(db)
    assert caplog.messages.count("OPEN | API: timeout") == 1
    smtplib.SMTP.assert_not_called()
    notice = db.scalars(select(Notification)).one()
    assert (notice.state, notice.attempts) == ("logged", 0)


def test_recovery_before_first_attempt_and_new_outage(db, clock, smtp):
    target = monitor(db)
    set_incident(db, target, "first", at=START)
    set_incident(db, target, None, at=clock(1))
    set_incident(db, target, "second", at=clock(1))
    db.commit()
    worker.deliver(db)
    notices = db.scalars(select(Notification).order_by(Notification.created_at)).all()
    assert [n.state for n in notices] == ["skipped", "sent", "sent"]
    assert [call.args[0].get_content().strip() for call in smtp.send_message.call_args_list] == [
        "RECOVERED | API",
        "OPEN | API: second",
    ]


def test_acknowledged_job_skips_retry_even_with_cached_incident(
    db, clock, smtp, client, admin_headers
):
    target = monitor(db, kind="job")
    run = JobRun(monitor_id=target.id, external_id="run-1", status="failed")
    db.add(run)
    db.flush()
    set_incident(db, target, "failed", run, at=START)
    db.commit()
    smtp.send_message.side_effect = OSError("offline")
    worker.deliver(db)
    incident = db.scalars(select(Incident)).one()
    db.commit()
    response = client.post(f"/api/v1/incidents/{incident.id}/acknowledge", headers=admin_headers)
    assert response.status_code == 200
    clock(60)
    worker.deliver(db)
    smtp.send_message.assert_called_once()
    notice = db.scalars(select(Notification)).one()
    assert (notice.state, notice.attempts) == ("skipped", 1)
