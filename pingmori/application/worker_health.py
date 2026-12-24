from typing import Literal

from pydantic import BaseModel
from sqlalchemy.orm import Session

from pingmori.config import settings
from pingmori.infrastructure.db import iso, now
from pingmori.infrastructure.models import WorkerHealth

# Pingmori runs a single monitoring worker per installation.
WORKER_ID = 1


class WorkerSnapshot(BaseModel):
    status: Literal["pending", "healthy", "failed", "stale"] = "pending"
    last_success_at: str | None = None
    last_failure_at: str | None = None
    last_error: str | None = None
    stale_threshold_seconds: int


def record_cycle(db: Session, error: Exception | None = None) -> None:
    row = db.get(WorkerHealth, WORKER_ID)
    if row is None:
        row = WorkerHealth(id=WORKER_ID)
        db.add(row)
    if error is None:
        row.last_success_at = now()
        row.last_error = None
    else:
        row.last_failure_at = now()
        # Exception messages may contain SQL parameters, credentials or monitored URLs.
        row.last_error = type(error).__name__[:128]


def worker_snapshot(db: Session) -> WorkerSnapshot:
    row = db.get(WorkerHealth, WORKER_ID)
    threshold = settings().worker_stale_seconds
    snapshot = WorkerSnapshot(stale_threshold_seconds=threshold)
    if row is None:
        return snapshot

    snapshot.last_success_at = iso(row.last_success_at)
    snapshot.last_failure_at = iso(row.last_failure_at)
    snapshot.last_error = row.last_error
    # A stopped worker cannot report its own death. Evaluate age on every read.
    finished = row.last_failure_at if row.last_error else row.last_success_at
    if finished is not None:
        if (now() - finished).total_seconds() >= threshold:
            snapshot.status = "stale"
        else:
            snapshot.status = "failed" if row.last_error else "healthy"
    return snapshot
