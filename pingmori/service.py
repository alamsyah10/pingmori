from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from pingmori.db import now
from pingmori.models import Incident, JobEvent, JobRun, Monitor, Notification
from pingmori.schemas import JobInput


def set_incident(
    db: Session,
    monitor: Monitor,
    reason: str | None,
    run: JobRun | None = None,
    at: datetime | None = None,
) -> None:
    at = at or now()
    run_id = run.id if run else None
    incident = db.scalar(
        select(Incident).where(
            Incident.monitor_id == monitor.id,
            Incident.run_id == run_id,
            Incident.closed_at.is_(None),
        )
    )
    if reason and incident is None:
        incident = Incident(monitor_id=monitor.id, run_id=run_id, reason=reason, opened_at=at)
        db.add(incident)
        db.flush()
        db.add(Notification(incident_id=incident.id, message=f"OPEN | {monitor.name}: {reason}"))
    elif reason is None and incident is not None:
        incident.closed_at = at
        db.add(Notification(incident_id=incident.id, message=f"RECOVERED | {monitor.name}"))


def record_job(
    db: Session, monitor: Monitor, payload: JobInput, at: datetime | None = None
) -> JobRun:
    at = at or now()
    existing = db.scalar(
        select(JobEvent).where(
            JobEvent.monitor_id == monitor.id, JobEvent.event_id == payload.event_id
        )
    )
    if existing:
        previous = db.get(JobRun, existing.run_id)
        assert previous is not None
        if previous.external_id != payload.run_id or existing.kind != payload.event:
            raise ValueError("Event ID already used with different content")
        return previous
    run = db.scalar(
        select(JobRun).where(JobRun.monitor_id == monitor.id, JobRun.external_id == payload.run_id)
    )
    event = payload.event
    if run is None:
        if event not in {"queued", "started"}:
            raise ValueError("First event must be queued or started")
        run = JobRun(
            monitor_id=monitor.id,
            external_id=payload.run_id,
            status="queued" if event == "queued" else "running",
            created_at=at,
            started_at=at if event == "started" else None,
            last_seen=at,
        )
        db.add(run)
        db.flush()
    else:
        allowed = {
            "queued": {"started", "failed"},
            "running": {"heartbeat", "completed", "failed"},
            "timed_out": {"started", "heartbeat", "completed", "failed"},
        }
        if event not in allowed.get(run.status, set()):
            raise ValueError(f"Cannot accept {event} for {run.status} run")
        if event in {"started", "heartbeat"}:
            if event == "heartbeat" and run.started_at is None:
                raise ValueError("Run has not started")
            run.status = "running"
            run.started_at = run.started_at or at
        else:
            if event == "completed" and run.started_at is None:
                raise ValueError("Run has not started")
            run.status = event
            run.finished_at = at
        run.last_seen = at
    db.add(
        JobEvent(
            monitor_id=monitor.id,
            run_id=run.id,
            event_id=payload.event_id,
            kind=event,
            created_at=at,
        )
    )
    monitor.last_seen = at
    if event == "failed":
        set_incident(db, monitor, f"Job {run.external_id} failed", run, at)
    else:
        set_incident(db, monitor, None, run, at)
    return run


def expire_jobs(db: Session, monitor: Monitor, at: datetime) -> None:
    runs = db.scalars(
        select(JobRun).where(
            JobRun.monitor_id == monitor.id, JobRun.status.in_(["queued", "running"])
        )
    )
    for run in runs:
        limit = monitor.queue_timeout if run.status == "queued" else monitor.timeout
        if at >= run.last_seen + timedelta(seconds=limit):
            reason = "queue timeout" if run.status == "queued" else "heartbeat timeout"
            run.status = "timed_out"
            set_incident(db, monitor, f"Job {run.external_id}: {reason}", run, at)
