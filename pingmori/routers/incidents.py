from fastapi import APIRouter, HTTPException
from sqlalchemy import select

from pingmori.dependencies import Admin, Db, get_monitor
from pingmori.infrastructure.db import iso, now
from pingmori.infrastructure.models import Incident, Monitor

router = APIRouter()


@router.get("/api/v1/incidents", dependencies=[Admin])
def incidents(db: Db):
    rows = db.execute(
        select(Incident, Monitor.name).join(Monitor).order_by(Incident.opened_at.desc()).limit(100)
    )
    return [
        {
            "id": incident.id,
            "monitor_id": incident.monitor_id,
            "monitor_name": name,
            "run_id": incident.run_id,
            "reason": incident.reason,
            "opened_at": iso(incident.opened_at),
            "closed_at": iso(incident.closed_at),
        }
        for incident, name in rows
    ]


@router.post("/api/v1/incidents/{incident_id}/acknowledge", dependencies=[Admin])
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
