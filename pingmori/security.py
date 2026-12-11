import hashlib
import hmac
import ipaddress
import secrets
import socket
from urllib.parse import urlsplit

from fastapi import HTTPException

from pingmori.config import settings


def token() -> str:
    return secrets.token_urlsafe(32)


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def require_admin(authorization: str | None) -> None:
    expected = f"Bearer {settings().admin_token}"
    if not hmac.compare_digest((authorization or "").encode(), expected.encode()):
        raise HTTPException(401, "Invalid admin token")


def check_ingest(key: str | None, stored: str | None) -> None:
    if not key or not stored or not hmac.compare_digest(digest(key), stored):
        raise HTTPException(401, "Invalid monitor key")


def parse_target(url: str):
    if any(ord(c) <= 32 or ord(c) >= 127 for c in url) or "\\" in url:
        raise ValueError("URL must be ASCII and percent-encoded")
    try:
        p = urlsplit(url)
        port = p.port if p.port is not None else (443 if p.scheme == "https" else 80)
    except ValueError as exc:
        raise ValueError("Invalid URL") from exc
    if (
        p.scheme not in {"http", "https"}
        or not p.hostname
        or p.username is not None
        or p.password is not None
        or p.fragment
        or port != (443 if p.scheme == "https" else 80)
    ):
        raise ValueError("Use a public HTTP(S) URL without credentials, fragments or custom ports")
    return p, port


def public_ip(host: str, port: int) -> str:
    # Reject the entire DNS answer if any address is non-public. Pin the chosen IP at connect time.
    addresses = {
        str(entry[4][0]) for entry in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    }
    if not addresses:
        raise ValueError("No DNS records")
    for value in addresses:
        ip = ipaddress.ip_address(value)
        if (
            not ip.is_global
            or ip.is_multicast
            or ip.is_reserved
            or getattr(ip, "ipv4_mapped", None)
            or getattr(ip, "sixtofour", None)
            or getattr(ip, "teredo", None)
            or (ip.version == 6 and ip in ipaddress.ip_network("64:ff9b::/96"))
        ):
            raise ValueError("Non-public IP address blocked")
    return sorted(addresses, key=lambda value: (":" in value, value))[0]
