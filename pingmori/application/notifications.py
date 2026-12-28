import logging
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from pingmori.infrastructure.models import Incident, Notification

log = logging.getLogger(__name__)
MAX_FAILURES = 5


def deliver_pending(
    db: Session,
    send: Callable[[str], Literal["sent", "logged"]],
    clock: Callable[[], datetime],
) -> None:
    due = select(Notification.id).where(
        Notification.state == "pending", Notification.next_attempt <= clock()
    )
    ids = list(db.scalars(due.order_by(Notification.created_at, Notification.id).limit(20)))
    for notice_id in ids:
        # Re-read each incident just before delivery. On PostgreSQL the row lock
        # serializes a concurrent recovery or acknowledgement with this attempt.
        row = db.execute(
            select(Notification, Incident.closed_at)
            .join(Incident)
            .where(Notification.id == notice_id, Notification.state == "pending")
            .execution_options(populate_existing=True)
            .with_for_update(of=Incident)
        ).one_or_none()
        if row is None:
            db.commit()
            continue
        notice, closed_at = row
        if notice.kind == "open" and closed_at is not None:
            notice.state = "skipped"
        else:
            try:
                notice.state = send(notice.message)
            except (OSError, ValueError):
                # SMTPException is an OSError. Unexpected errors fail the worker cycle.
                log.exception("Notification delivery failed")
                notice.attempts += 1
                if notice.attempts >= MAX_FAILURES:
                    notice.state = "failed"
                else:
                    notice.next_attempt = clock() + timedelta(seconds=30 * 2**notice.attempts)
        db.commit()
