from typing import Annotated

from fastapi import Depends, Header, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from pingmori.infrastructure.db import get_db
from pingmori.infrastructure.models import Monitor
from pingmori.security import require_admin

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
