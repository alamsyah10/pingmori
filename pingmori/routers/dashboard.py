from datetime import timedelta
from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from sqlalchemy import func, select, text
from sqlalchemy.exc import SQLAlchemyError

from pingmori.application.worker_health import WorkerSnapshot, worker_snapshot
from pingmori.dependencies import Admin, Db
from pingmori.infrastructure.db import iso, now
from pingmori.infrastructure.models import Check, Incident, Monitor, Notification

router = APIRouter()
STATIC = Path(__file__).resolve().parents[1] / "static"


@router.get("/healthz")
def health(db: Db):
    db.execute(text("SELECT 1"))
    return {"status": "ok"}


def read_worker_health(db: Db) -> WorkerSnapshot:
    try:
        return worker_snapshot(db)
    except SQLAlchemyError as exc:
        raise HTTPException(503, "Worker health unavailable") from exc


@router.get("/readyz", responses={503: {"description": "Worker or database unavailable"}})
def ready(db: Db):
    if read_worker_health(db).status != "healthy":
        raise HTTPException(503, "Worker not ready")
    return {"status": "ready"}


@router.get("/api/v1/worker-health", dependencies=[Admin])
def worker_health(db: Db) -> WorkerSnapshot:
    return read_worker_health(db)


@router.get("/api/v1/notifications", dependencies=[Admin])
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


@router.get("/api/v1/summary", dependencies=[Admin])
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


@router.get("/", include_in_schema=False)
def dashboard():
    return FileResponse(
        STATIC / "index.html",
        headers={
            "Content-Security-Policy": "default-src 'self'; script-src 'self'; style-src 'self'; frame-ancestors 'none'; base-uri 'none'",
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store",
        },
    )
