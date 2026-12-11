from datetime import timedelta
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from pingmori.db import get_db, iso, now
from pingmori.models import Check, Incident, JobRun, Monitor, Notification
from pingmori.schemas import JobInput, MonitorCreate
from pingmori.security import check_ingest, digest, parse_target, require_admin, token
from pingmori.service import record_job, set_incident

app = FastAPI(title="Pingmori", version="0.1.0")
Db = Annotated[Session, Depends(get_db)]


def admin(authorization: Annotated[str | None, Header()] = None) -> None:
    require_admin(authorization)


Admin = Depends(admin)


def get_monitor(db: Session, monitor_id: str, lock: bool = False) -> Monitor:
    query = select(Monitor).where(Monitor.id == monitor_id)
    if lock:
        query = query.with_for_update()
    monitor = db.scalar(query)
    if monitor is None:
        raise HTTPException(404, "Monitor not found")
    return monitor


def monitor_dict(m: Monitor) -> dict:
    return {
        "id": m.id,
        "name": m.name,
        "kind": m.kind,
        "url": m.url,
        "interval": m.interval,
        "timeout": m.timeout,
        "grace": m.grace,
        "queue_timeout": m.queue_timeout,
        "status": m.status,
        "enabled": m.enabled,
        "created_at": iso(m.created_at),
        "last_seen": iso(m.last_seen),
    }


def job_dict(j: JobRun) -> dict:
    return {
        "id": j.id,
        "monitor_id": j.monitor_id,
        "run_id": j.external_id,
        "status": j.status,
        "created_at": iso(j.created_at),
        "started_at": iso(j.started_at),
        "last_seen": iso(j.last_seen),
        "finished_at": iso(j.finished_at),
    }


@app.get("/healthz")
def health(db: Db):
    db.execute(text("SELECT 1"))
    return {"status": "ok"}


@app.get("/api/v1/monitors", dependencies=[Admin])
def list_monitors(db: Db):
    return [
        monitor_dict(m) for m in db.scalars(select(Monitor).order_by(Monitor.created_at.desc()))
    ]


@app.post("/api/v1/monitors", dependencies=[Admin], status_code=201)
def create_monitor(data: MonitorCreate, db: Db):
    if data.url:
        try:
            parse_target(data.url)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
    key = token() if data.kind != "http" else None
    m = Monitor(**data.model_dump(), key_hash=digest(key) if key else None)
    db.add(m)
    db.commit()
    return {**monitor_dict(m), "ingest_key": key}


@app.post("/api/v1/monitors/{monitor_id}/pause", dependencies=[Admin])
def pause(monitor_id: str, db: Db):
    m = get_monitor(db, monitor_id, lock=True)
    m.enabled = False
    m.status = "paused"
    db.commit()
    return monitor_dict(m)


@app.post("/api/v1/monitors/{monitor_id}/resume", dependencies=[Admin])
def resume(monitor_id: str, db: Db):
    m = get_monitor(db, monitor_id, lock=True)
    if not m.enabled:
        m.enabled = True
        m.status = "pending"
        m.next_check = now()
        if m.kind == "heartbeat":
            m.last_seen = now()  # Restart the grace window after maintenance.
    db.commit()
    return monitor_dict(m)


@app.post("/api/v1/monitors/{monitor_id}/rotate-key", dependencies=[Admin])
def rotate(monitor_id: str, db: Db):
    m = get_monitor(db, monitor_id, lock=True)
    if m.kind == "http":
        raise HTTPException(400, "HTTP monitors have no key")
    key = token()
    m.key_hash = digest(key)
    db.commit()
    return {"ingest_key": key}


@app.get("/api/v1/monitors/{monitor_id}/checks", dependencies=[Admin])
def checks(monitor_id: str, db: Db):
    get_monitor(db, monitor_id)
    rows = db.scalars(
        select(Check)
        .where(Check.monitor_id == monitor_id)
        .order_by(Check.created_at.desc())
        .limit(100)
    )
    return [
        {
            "ok": r.ok,
            "latency_ms": r.latency_ms,
            "status_code": r.status_code,
            "detail": r.detail,
            "created_at": iso(r.created_at),
        }
        for r in rows
    ]


@app.post("/api/v1/monitors/{monitor_id}/heartbeat")
def heartbeat(monitor_id: str, db: Db, x_monitor_key: Annotated[str | None, Header()] = None):
    m = get_monitor(db, monitor_id, lock=True)
    check_ingest(x_monitor_key, m.key_hash)
    if m.kind != "heartbeat" or not m.enabled:
        raise HTTPException(409, "Monitor not accepting heartbeats")
    m.last_seen = now()
    m.status = "healthy"
    set_incident(db, m, None)
    db.commit()
    return {"status": "ok"}


@app.post("/api/v1/monitors/{monitor_id}/events")
def event(
    monitor_id: str, data: JobInput, db: Db, x_monitor_key: Annotated[str | None, Header()] = None
):
    m = get_monitor(db, monitor_id, lock=True)
    check_ingest(x_monitor_key, m.key_hash)
    if m.kind != "job" or not m.enabled:
        raise HTTPException(409, "Monitor not accepting job events")
    try:
        run = record_job(db, m, data)
        db.commit()
    except (ValueError, IntegrityError) as exc:
        db.rollback()
        raise HTTPException(
            409, str(exc) if isinstance(exc, ValueError) else "Conflicting event; retry"
        ) from exc
    return job_dict(run)


@app.get("/api/v1/jobs", dependencies=[Admin])
def jobs(db: Db):
    return [
        job_dict(j)
        for j in db.scalars(select(JobRun).order_by(JobRun.created_at.desc()).limit(100))
    ]


@app.get("/api/v1/incidents", dependencies=[Admin])
def incidents(db: Db):
    rows = db.execute(
        select(Incident, Monitor.name).join(Monitor).order_by(Incident.opened_at.desc()).limit(100)
    )
    return [
        {
            "id": i.id,
            "monitor_id": i.monitor_id,
            "monitor_name": name,
            "run_id": i.run_id,
            "reason": i.reason,
            "opened_at": iso(i.opened_at),
            "closed_at": iso(i.closed_at),
        }
        for i, name in rows
    ]


@app.post("/api/v1/incidents/{incident_id}/acknowledge", dependencies=[Admin])
def acknowledge(incident_id: str, db: Db):
    incident = db.get(Incident, incident_id)
    if not incident:
        raise HTTPException(404, "Incident not found")
    get_monitor(db, incident.monitor_id, lock=True)
    db.refresh(incident)
    if incident.run_id is None:
        raise HTTPException(409, "HTTP and heartbeat incidents close automatically on recovery")
    if incident.closed_at is None:
        incident.closed_at = now()
    db.commit()
    return {"status": "acknowledged"}


@app.get("/api/v1/notifications", dependencies=[Admin])
def notifications(db: Db):
    return [
        {
            "message": n.message,
            "state": n.state,
            "attempts": n.attempts,
            "created_at": iso(n.created_at),
        }
        for n in db.scalars(
            select(Notification).order_by(Notification.created_at.desc()).limit(100)
        )
    ]


@app.get("/api/v1/summary", dependencies=[Admin])
def summary(db: Db):
    since = now() - timedelta(hours=24)
    count = db.scalar(select(func.count()).select_from(Check).where(Check.created_at >= since)) or 0
    ok = (
        db.scalar(
            select(func.count())
            .select_from(Check)
            .where(Check.created_at >= since, Check.ok.is_(True))
        )
        or 0
    )
    latency = db.scalar(select(func.avg(Check.latency_ms)).where(Check.created_at >= since))
    return {
        "monitors": db.scalar(
            select(func.count()).select_from(Monitor).where(Monitor.enabled.is_(True))
        ),
        "open_incidents": db.scalar(
            select(func.count()).select_from(Incident).where(Incident.closed_at.is_(None))
        ),
        "uptime_24h": round(ok / count * 100, 2) if count else None,
        "latency_24h": round(float(latency)) if latency is not None else None,
        "checks_24h": count,
    }


STATIC = Path(__file__).parent / "static"
app.mount("/assets", StaticFiles(directory=STATIC), name="assets")


@app.get("/", include_in_schema=False)
def dashboard():
    return FileResponse(
        STATIC / "index.html",
        headers={
            "Content-Security-Policy": "default-src 'self'; script-src 'self'; style-src 'self'; frame-ancestors 'none'; base-uri 'none'",
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store",
        },
    )
