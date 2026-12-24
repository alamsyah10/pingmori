import logging
import smtplib
import ssl
import time
from collections.abc import Callable
from datetime import datetime, timedelta
from email.message import EmailMessage

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from pingmori.application.incidents import set_incident
from pingmori.application.jobs import expire_jobs
from pingmori.application.worker_health import record_cycle
from pingmori.config import settings
from pingmori.infrastructure.db import SessionLocal, now
from pingmori.infrastructure.models import Check, Monitor, Notification
from pingmori.infrastructure.probe import ProbeResult, probe

log = logging.getLogger(__name__)


def tick(
    db: Session, at: datetime | None = None, checker: Callable[[str, int], ProbeResult] = probe
) -> None:
    at = at or now()
    # Single worker by design; HTTP requests are outside DB transactions.
    ids = list(db.scalars(select(Monitor.id).where(Monitor.enabled.is_(True))))
    db.rollback()
    for mid in ids:
        m = db.get(Monitor, mid)
        if m is None:
            continue
        if m.kind == "http" and m.next_check <= at:
            assert m.url is not None
            url, timeout = m.url, m.timeout
            db.rollback()
            result = checker(url, timeout)
            m = db.scalar(select(Monitor).where(Monitor.id == mid).with_for_update())
            if m is None or not m.enabled:
                db.rollback()
                continue
            checked_at = at
            m.last_seen = checked_at
            m.next_check = checked_at + timedelta(seconds=m.interval)
            m.status = "healthy" if result.ok else "down"
            db.add(
                Check(
                    monitor_id=mid,
                    ok=result.ok,
                    latency_ms=result.latency_ms,
                    status_code=result.status_code,
                    detail=result.detail,
                    created_at=checked_at,
                )
            )
            set_incident(db, m, None if result.ok else result.detail, at=checked_at)
        elif m.kind != "http":
            db.rollback()
            m = db.scalar(select(Monitor).where(Monitor.id == mid).with_for_update())
            if m is None or not m.enabled:
                db.rollback()
                continue
            if m.kind == "heartbeat":
                last = m.last_seen or m.created_at
                if at >= last + timedelta(seconds=m.interval + m.grace):
                    m.status = "down"
                    set_incident(db, m, "Heartbeat overdue", at=at)
            else:
                expire_jobs(db, m, at)
        db.commit()


def deliver(db: Session) -> None:
    cfg = settings()
    pending = list(
        db.scalars(
            select(Notification)
            .where(Notification.state == "pending", Notification.next_attempt <= now())
            .order_by(Notification.created_at)
            .limit(20)
        )
    )
    for notice in pending:
        try:
            if cfg.smtp_host and cfg.smtp_from and cfg.smtp_to:
                msg = EmailMessage()
                msg["Subject"] = "Pingmori incident update"
                msg["From"] = cfg.smtp_from
                msg["To"] = cfg.smtp_to
                msg.set_content(notice.message)
                with smtplib.SMTP(cfg.smtp_host, cfg.smtp_port, timeout=10) as smtp:
                    if cfg.smtp_starttls:
                        smtp.starttls(context=ssl.create_default_context())
                    if cfg.smtp_username:
                        smtp.login(cfg.smtp_username, cfg.smtp_password)
                    smtp.send_message(msg)
                notice.state = "sent"
            else:
                log.info("%s", notice.message)
                notice.state = "logged"
        except (OSError, smtplib.SMTPException, ValueError):
            log.exception("Notification delivery failed")
            notice.attempts += 1
            notice.state = "failed" if notice.attempts >= 5 else "pending"
            notice.next_attempt = now() + timedelta(seconds=30 * 2**notice.attempts)
        db.commit()


def run_cycle(db: Session) -> None:
    try:
        tick(db)
        deliver(db)
        db.execute(delete(Check).where(Check.created_at < now() - timedelta(days=7)))
        record_cycle(db)
        db.commit()
    except Exception as exc:
        # Discard unfinished work before writing the failure in a new transaction.
        db.rollback()
        record_cycle(db, error=exc)
        db.commit()
        raise


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    log.info("Pingmori single monitoring worker started")
    while True:
        try:
            with SessionLocal() as db:
                run_cycle(db)
        except Exception:
            log.exception("Worker cycle failed; retrying")
        time.sleep(settings().worker_interval)


if __name__ == "__main__":
    main()
