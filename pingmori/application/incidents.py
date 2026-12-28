from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from pingmori.infrastructure.db import now
from pingmori.infrastructure.models import Incident, JobRun, Monitor, Notification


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
        kind = "open"
        message = f"OPEN | {monitor.name}: {reason}"
    elif reason is None and incident is not None:
        incident.closed_at = at
        kind = "recovered"
        message = f"RECOVERED | {monitor.name}"
    else:
        return

    db.add(
        Notification(
            incident_id=incident.id, kind=kind, message=message, created_at=at, next_attempt=at
        )
    )
