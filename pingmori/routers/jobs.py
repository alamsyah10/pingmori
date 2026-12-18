from typing import Annotated

from fastapi import APIRouter, Header, HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from pingmori.application.jobs import record_job
from pingmori.dependencies import Admin, Db, get_monitor
from pingmori.infrastructure.db import iso
from pingmori.infrastructure.models import JobRun
from pingmori.schemas.jobs import JobInput
from pingmori.security import check_ingest

router = APIRouter()


def job_dict(job: JobRun) -> dict:
    return {
        "id": job.id,
        "monitor_id": job.monitor_id,
        "run_id": job.external_id,
        "status": job.status,
        "created_at": iso(job.created_at),
        "started_at": iso(job.started_at),
        "last_seen": iso(job.last_seen),
        "finished_at": iso(job.finished_at),
    }


@router.post("/api/v1/monitors/{monitor_id}/events")
def event(
    monitor_id: str, data: JobInput, db: Db, x_monitor_key: Annotated[str | None, Header()] = None
):
    monitor = get_monitor(db, monitor_id, lock=True)
    check_ingest(x_monitor_key, monitor.key_hash)
    if monitor.kind != "job" or not monitor.enabled:
        raise HTTPException(409, "Monitor not accepting job events")
    try:
        run = record_job(db, monitor, data)
        db.commit()
    except (ValueError, IntegrityError) as exc:
        db.rollback()
        raise HTTPException(
            409, str(exc) if isinstance(exc, ValueError) else "Conflicting event; retry"
        ) from exc
    return job_dict(run)


@router.get("/api/v1/jobs", dependencies=[Admin])
def jobs(db: Db):
    return [
        job_dict(job)
        for job in db.scalars(select(JobRun).order_by(JobRun.created_at.desc()).limit(100))
    ]
