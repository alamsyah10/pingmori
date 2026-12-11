"""Local MVP Python SDK. Not published to PyPI."""

import logging
from collections.abc import Callable
from functools import wraps
from typing import ParamSpec, TypeVar
from uuid import uuid4

import httpx

P = ParamSpec("P")
T = TypeVar("T")
log = logging.getLogger(__name__)


class Pingmori:
    def __init__(self, base_url: str, monitor_id: str, key: str, timeout: float = 2):
        self.url = f"{base_url.rstrip('/')}/api/v1/monitors/{monitor_id}"
        self.key = key
        self.timeout = timeout

    def _send(self, path: str, body: dict[str, str] | None = None) -> bool:
        try:
            response = httpx.post(
                self.url + path,
                json=body,
                headers={"X-Monitor-Key": self.key},
                timeout=self.timeout,
                follow_redirects=False,
                trust_env=False,
            )
            response.raise_for_status()
            return True
        except httpx.HTTPError:
            log.warning("Pingmori event delivery failed")
            return False

    def heartbeat(self) -> bool:
        return self._send("/heartbeat")

    def event(self, run_id: str, event: str, event_id: str | None = None) -> bool:
        return self._send(
            "/events", {"run_id": run_id, "event": event, "event_id": event_id or str(uuid4())}
        )

    def track(self, func: Callable[P, T]) -> Callable[P, T]:
        """Synchronous functions only; emit periodic job heartbeat manually for long jobs."""

        @wraps(func)
        def wrapped(*args: P.args, **kwargs: P.kwargs) -> T:
            run_id = str(uuid4())
            self.event(run_id, "started")
            try:
                result = func(*args, **kwargs)
            except BaseException:
                self.event(run_id, "failed")
                raise
            self.event(run_id, "completed")
            return result

        return wrapped
