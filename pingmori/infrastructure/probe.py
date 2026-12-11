import http.client
import socket
import ssl
import time
from dataclasses import dataclass

from pingmori.security import parse_target, public_ip


@dataclass(frozen=True)
class ProbeResult:
    ok: bool
    latency_ms: int | None
    status_code: int | None
    detail: str


class PinnedHTTP(http.client.HTTPConnection):
    def __init__(self, host: str, port: int, ip: str, timeout: float):
        super().__init__(host, port, timeout=timeout)
        self.ip = ip

    def connect(self) -> None:
        self.sock = socket.create_connection((self.ip, self.port), self.timeout)


class PinnedHTTPS(PinnedHTTP):
    def connect(self) -> None:
        super().connect()
        assert self.sock is not None
        self.sock = ssl.create_default_context().wrap_socket(self.sock, server_hostname=self.host)


def probe(url: str, timeout: int) -> ProbeResult:
    start = time.monotonic()
    conn = None
    try:
        p, port = parse_target(url)
        assert p.hostname is not None
        ip = public_ip(p.hostname, port)
        cls = PinnedHTTPS if p.scheme == "https" else PinnedHTTP
        conn = cls(p.hostname, port, ip, timeout)
        path = p.path or "/"
        if p.query:
            path += "?" + p.query
        conn.request("GET", path, headers={"User-Agent": "Pingmori/0.1", "Connection": "close"})
        response = conn.getresponse()
        code = response.status
        # Never follow redirects, read response bodies, or forward credentials.
        return ProbeResult(
            200 <= code < 300, round((time.monotonic() - start) * 1000), code, f"HTTP {code}"
        )
    except ValueError:
        return ProbeResult(False, None, None, "Invalid or blocked destination")
    except (OSError, http.client.HTTPException):
        return ProbeResult(False, None, None, "Network, DNS, TLS or HTTP error")
    finally:
        if conn is not None:
            conn.close()
