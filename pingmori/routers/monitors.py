from typing import Annotated

from fastapi import APIRouter, Header, HTTPException
from sqlalchemy import select

from pingmori.application.incidents import set_incident
from pingmori.dependencies import Admin, Db, get_monitor
from pingmori.infrastructure.db import iso, now
from pingmori.infrastructure.models import Check, Monitor
from pingmori.schemas.monitors import MonitorCreate
from pingmori.security import check_ingest, digest, parse_target, token

router = APIRouter()


def monitor_dict(monitor: Monitor) -> dict:
    return {
        "id": monitor.id,
        "name": monitor.name,
        "kind": monitor.kind,
        "url": monitor.url,
        "interval": monitor.interval,
        "timeout": monitor.timeout,
        "grace": monitor.grace,
        "queue_timeout": monitor.queue_timeout,
        "status": monitor.status,
        "enabled": monitor.enabled,
        "created_at": iso(monitor.created_at),
        "last_seen": iso(monitor.last_seen),
    }


@router.get("/api/v1/monitors", dependencies=[Admin])
def list_monitors(db: Db):
    return [
        monitor_dict(monitor)
        for monitor in db.scalars(select(Monitor).order_by(Monitor.created_at.desc()))
    ]


@router.post("/api/v1/monitors", dependencies=[Admin], status_code=201)
def create_monitor(data: MonitorCreate, db: Db):
    if data.url:
        try:
            parse_target(data.url)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
    key = token() if data.kind != "http" else None
    monitor = Monitor(**data.model_dump(), key_hash=digest(key) if key else None)
    db.add(monitor)
    db.commit()
    return {**monitor_dict(monitor), "ingest_key": key}


@router.post("/api/v1/monitors/{monitor_id}/pause", dependencies=[Admin])
def pause(monitor_id: str, db: Db):
    monitor = get_monitor(db, monitor_id, lock=True)
    monitor.enabled = False
    monitor.status = "paused"
    db.commit()
    return monitor_dict(monitor)


@router.post("/api/v1/monitors/{monitor_id}/resume", dependencies=[Admin])
def resume(monitor_id: str, db: Db):
    monitor = get_monitor(db, monitor_id, lock=True)
    if not monitor.enabled:
        monitor.enabled = True
        monitor.status = "pending"
        monitor.next_check = now()
        if monitor.kind == "heartbeat":
            monitor.last_seen = now()
    db.commit()
    return monitor_dict(monitor)


@router.post("/api/v1/monitors/{monitor_id}/rotate-key", dependencies=[Admin])
def rotate(monitor_id: str, db: Db):
    monitor = get_monitor(db, monitor_id, lock=True)
    if monitor.kind == "http":
        raise HTTPException(400, "HTTP monitors have no key")
    key = token()
    monitor.key_hash = digest(key)
    db.commit()
    return {"ingest_key": key}


@router.get("/api/v1/monitors/{monitor_id}/checks", dependencies=[Admin])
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
            "ok": row.ok,
            "latency_ms": row.latency_ms,
            "status_code": row.status_code,
            "detail": row.detail,
            "created_at": iso(row.created_at),
        }
        for row in rows
    ]


@router.post("/api/v1/monitors/{monitor_id}/heartbeat")
def heartbeat(monitor_id: str, db: Db, x_monitor_key: Annotated[str | None, Header()] = None):
    monitor = get_monitor(db, monitor_id, lock=True)
    check_ingest(x_monitor_key, monitor.key_hash)
    if monitor.kind != "heartbeat" or not monitor.enabled:
        raise HTTPException(409, "Monitor not accepting heartbeats")
    monitor.last_seen = now()
    monitor.status = "healthy"
    set_incident(db, monitor, None)
    db.commit()
    return {"status": "ok"}
