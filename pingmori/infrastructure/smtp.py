import logging
import smtplib
import ssl
from email.message import EmailMessage
from typing import Literal

from pingmori.config import settings

log = logging.getLogger(__name__)


def send_notification(message: str) -> Literal["sent", "logged"]:
    cfg = settings()
    if not (cfg.smtp_host and cfg.smtp_from and cfg.smtp_to):
        log.info("%s", message)
        return "logged"

    msg = EmailMessage()
    msg["Subject"] = "Pingmori incident update"
    msg["From"] = cfg.smtp_from
    msg["To"] = cfg.smtp_to
    msg.set_content(message)
    with smtplib.SMTP(cfg.smtp_host, cfg.smtp_port, timeout=10) as smtp:
        if cfg.smtp_starttls:
            smtp.starttls(context=ssl.create_default_context())
        if cfg.smtp_username:
            smtp.login(cfg.smtp_username, cfg.smtp_password)
        smtp.send_message(msg)
    return "sent"
