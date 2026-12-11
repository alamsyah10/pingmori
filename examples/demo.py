"""Create three monitors and send sample events. Run from repo root with -m examples.demo."""

import os
from uuid import uuid4

import httpx

from pingmori_sdk import Pingmori

BASE = os.getenv("PINGMORI_BASE_URL", "http://localhost:8000")
ADMIN = os.getenv("PINGMORI_ADMIN_TOKEN", "local-dev-only-token")


def create(**data):
    response = httpx.post(
        f"{BASE}/api/v1/monitors",
        json=data,
        headers={"Authorization": f"Bearer {ADMIN}"},
        timeout=5,
    )
    response.raise_for_status()
    return response.json()


def main():
    create(name="Public demo API", kind="http", url="https://example.com/", interval=30)
    cron = create(name="Daily backup", kind="heartbeat", interval=60, grace=10)
    Pingmori(BASE, cron["id"], cron["ingest_key"]).heartbeat()
    monitor = create(name="Report generator", kind="job", timeout=15, queue_timeout=15)
    sdk = Pingmori(BASE, monitor["id"], monitor["ingest_key"])
    for state in ("completed", "failed", None):
        run_id = str(uuid4())
        sdk.event(run_id, "queued")
        sdk.event(run_id, "started")
        if state:
            sdk.event(run_id, state)
    print("Demo created. One job will time out after about 15 seconds plus worker delay.")


if __name__ == "__main__":
    main()
