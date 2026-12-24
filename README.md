# Pingmori

**Never miss a signal.** A lightweight, Python-first monitoring application for HTTP endpoints, scheduled tasks, and background jobs.

Pingmori helps developers detect unavailable APIs, missed heartbeats, and failed or stuck background jobs from a single dashboard. It combines a FastAPI backend, a dedicated monitoring worker, a browser dashboard, and a Python SDK for application integration.

## Features

- **HTTP monitoring:** periodically check public HTTP(S) endpoints and record availability and response times.
- **Heartbeat monitoring:** detect missed signals from cron jobs and scheduled tasks.
- **Background job monitoring:** track job execution events and detect failures, queue delays, and heartbeat timeouts.
- **Incident management:** record incidents and recoveries, with email notifications or local logging.

## Technology stack

| Component | Technology |
| --- | --- |
| Backend | Python 3.12, FastAPI, Pydantic |
| Database | PostgreSQL 17, SQLite (local development) |
| ORM and migrations | SQLAlchemy 2, Alembic |
| Frontend | HTML, CSS, JavaScript |
| Python SDK | HTTPX |
| Dependency management | uv |
| Code quality | Ruff, Pyright |
| Testing | pytest, pytest-cov |
| Infrastructure | Docker Compose, GitHub Actions |

## Project status

Pingmori is currently an early-stage, single-workspace MVP intended for local development and private testing. It is not ready for public deployment.

## Quick start (Windows PowerShell)

### Option A — Docker Desktop (PostgreSQL)

```powershell
Copy-Item .env.example .env
# Edit .env: replace the admin token with a random value and change DB password consistently.
docker compose up --build
```

Open http://localhost:8000 and enter `PINGMORI_ADMIN_TOKEN` from `.env`. The API and worker start after migrations. API documentation: http://localhost:8000/docs. Docker binds the API to loopback only. No SMTP account is required: notices appear in the dashboard as `logged` until SMTP is configured. Stop using `docker compose down`; add `-v` only if you intend to erase the database.

To populate the dashboard with sample monitors and job events, run this command in a second terminal:

```powershell
docker compose exec api python -m examples.demo
```

### Option B — uv + SQLite (no Docker)

Install uv from https://docs.astral.sh/uv/getting-started/installation/ (Windows: `winget install --id=astral-sh.uv -e`). In the repository root:

```powershell
uv python install 3.12
uv sync
$env:PINGMORI_DATABASE_URL = 'sqlite:///./pingmori.db'
$env:PINGMORI_ADMIN_TOKEN = 'replace-with-a-long-random-token'
uv run alembic upgrade head
uv run uvicorn pingmori.api:app --host 127.0.0.1 --port 8000
```

In a second PowerShell terminal, **set the same two environment variables** and run:

```powershell
uv run python -m pingmori.worker
```

Optional third terminal (same admin token):

```powershell
uv run python -m examples.demo
```

This creates an HTTP check, a heartbeat monitor, a successful job, a failed job and a stuck job. The stuck job is detected in roughly 15 seconds plus worker scheduling delay. The HTTP result depends on your internet access. Repeated runs create new monitors. For a quick smoke test, `/healthz` checks database connectivity. Use `/readyz` to include worker health.

For macOS/Linux, use `cp .env.example .env` for Docker or `export NAME=value` for environment variables. All commands run from the repo root.

## Worker health

Run `uv run alembic upgrade head` before starting the API and worker. Docker Compose runs this migration automatically. Pingmori expects one worker per database.

| Endpoint | Access | Meaning |
| --- | --- | --- |
| `GET /healthz` | Public | Existing database connectivity check. |
| `GET /readyz` | Public | Returns 200 only when the worker is healthy. Returns 503 for a missing, failed or stale cycle, or a database read failure. |
| `GET /api/v1/worker-health` | Admin bearer token | Returns the current snapshot with HTTP 200, including unhealthy states. A failed database read returns 503. |

An external monitor can poll `/readyz`. The worker cannot send its own outage notification while it is stopped. Use this endpoint to check readiness, since restarting the API alone cannot fix a stopped worker.

The worker records a result after checking monitors, processing notifications and cleaning up expired checks. A monitored URL returning 503 is a valid observation. An unhandled exception in the worker cycle records a failure. If the database cannot be written, the worker logs the error and retries.

The API reads the latest cycle from the database and calculates the state on each request.

- `pending` means no cycle has been recorded.
- `healthy` means the last cycle succeeded recently.
- `failed` means the last cycle raised an exception recently.
- `stale` means the latest result is at least `PINGMORI_WORKER_STALE_SECONDS` seconds old (default 30). A slow cycle can also become stale.

Set the threshold above the polling interval plus the longest expected cycle, including sequential HTTP timeouts and SMTP delivery. Restart the API after changing this setting. With Docker Compose, recreate the service to reload its environment.

Example response after recovery, with timestamps in UTC

```json
{
  "status": "healthy",
  "last_success_at": "2026-12-24T01:00:10Z",
  "last_failure_at": "2026-12-24T01:00:05Z",
  "last_error": null,
  "stale_threshold_seconds": 30
}
```

A successful cycle clears `last_error` and retains the most recent failure time. Only the exception class is stored in `last_error`. The table holds a single snapshot. It does not keep a failure history.

To test on a local Docker Compose instance, start with a healthy worker. Stop only the worker and wait longer than the configured threshold. Restart it and allow one successful cycle.

```powershell
curl.exe -i http://localhost:8000/readyz
docker compose stop worker
Start-Sleep -Seconds 35  # Default threshold plus a small margin
curl.exe -i http://localhost:8000/healthz  # 200 while the database is reachable
curl.exe -i http://localhost:8000/readyz   # 503
docker compose start worker
Start-Sleep -Seconds 5
curl.exe -i http://localhost:8000/readyz   # 200 after the next successful cycle
```

## Supported functionality

- HTTP GET checks (2xx success, no redirects); history, latency and 24-hour sample-based uptime.
- Heartbeat monitoring (expected interval plus grace) and recovery notifications.
- Job events: queued, started, heartbeat, completed, failed; queue and heartbeat timeout detection; late recovery; deduplication by event ID.
- Open/recovered incident records; manual acknowledgement of job incidents.
- Monitor creation, pause/resume, key rotation; monitor-scoped hashed ingestion keys.
- SMTP notification delivery or local log fallback with durable outbox and limited retries.
- Dashboard auto-refresh, recent runs, incidents, checks, notification history; Swagger/OpenAPI.
- SQLite for local development and PostgreSQL configuration for Docker; Alembic migration.

## SDK integration

The SDK is source code in `pingmori_sdk/`, not a published package. Import it from this checkout, or copy/package the module in your demo app. A key is returned once on creation or rotation; don't commit it. Use separate monitors/keys for different jobs.

```python
import os
from pingmori_sdk import Pingmori

pulse = Pingmori("http://localhost:8000", os.environ["MONITOR_ID"], os.environ["MONITOR_KEY"])


@pulse.track
def generate_report():
    return "report.csv"


generate_report()
```

For SQS or other async queues, use the same external run ID and **stable unique event IDs** across retries:

```python
pulse.event("run-123", "queued", "run-123-queued")
pulse.event("run-123", "started", "run-123-started")
pulse.event("run-123", "heartbeat", "run-123-heartbeat-1")
pulse.event("run-123", "completed", "run-123-completed")
```

A heartbeat monitor instead uses `pulse.heartbeat()`. An SDK delivery failure is logged and does not raise an HTTP error into business logic. Delivery is synchronous with a short timeout, not durable and not guaranteed. `track` wraps synchronous functions only; a long-running job needs periodic explicit heartbeat events. A timed-out job can recover through a late valid event. Failed runs are terminal; use a fresh run ID for a retry. Pausing disables new ingest and checks; existing incidents remain, and pending jobs may time out on resume. For production, use HTTPS and environment-managed secrets.

## Development tooling

```powershell
uv run ruff check . --fix
uv run ruff format .
uv run pyright
uv run python -m pytest --cov=pingmori --cov=pingmori_sdk
uv run alembic check
```

uv manages project dependencies; Ruff handles lint and formatting; Pyright handles static typing; pytest + pytest-cov cover behavior. GitHub Actions contains quality checks and a PostgreSQL migration smoke test. Generate and commit `uv.lock` once online (`uv lock`), then change CI and Docker sync to `uv sync --locked` and copy the lockfile into the Docker build. The provided snapshot has dependency ranges, not a verified dependency lock.

## Architecture

```text
 Browser dashboard -- admin bearer --> FastAPI ----> PostgreSQL
 Customer Python app -- monitor key --> event API --> PostgreSQL
 Public endpoint <--- pinned HTTP GET --- worker <--> PostgreSQL
                                           |
                                           +------> SMTP (optional)
```

One worker process polls due monitors and checks stale jobs. Database transactions serialize job events and incident updates by locking the monitor row in PostgreSQL. No Redis, Celery, Kubernetes, or Node build required. The dashboard is served by the API container.

See [technical design](docs/DESIGN.md) for implementation details and trade-offs.

## Validation and known limitations

Local tests use in-memory SQLite and mocked HTTP probes. SQLite migrations were exercised; Docker, live PostgreSQL, external HTTP probes and SMTP were not verified in the build environment. JavaScript syntax was checked. The admin token is a shared secret, not user authentication. Do not expose this build to the public internet. See DESIGN.md for security and scaling work.

See [validation results](docs/VALIDATION.md) for executed checks and environment limitations.

## Documentation

- [System Design](docs/DESIGN.md)
- [Validation](docs/VALIDATION.md)
- [Development Roadmap](docs/ROADMAP.md)
