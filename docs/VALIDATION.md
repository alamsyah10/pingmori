# Validation of this snapshot

Executed in Python 3.13.5 with preinstalled dependencies (target Python 3.12 is configured but not exercised here):

- `python -m pytest --cov=pingmori --cov=pingmori_sdk --cov-report=term`: 22 passed; 81% combined statement coverage (rounded).
- `node --check pingmori/static/app.js`: passed.
- `python -m compileall -q pingmori pingmori_sdk migrations examples tests`: passed.
- SQLite Alembic upgrade, schema drift check, downgrade: passed.

Not executed successfully: Docker Compose/PostgreSQL (not installed); external probes/SMTP; Ruff/Pyright (not installed and dependency registry unavailable); full Chromium UI test (local navigation blocked by environment policy). `uv lock` failed because the registry could not be reached. The CI workflow is supplied but has not run; formatting check is advisory initially. Run `uv run ruff check . --fix`, `uv run ruff format .`, `uv run pyright` after installing dependencies and resolve any reported issues, then make formatting mandatory in CI. Generate and commit the lockfile before deployment. No production readiness or public SaaS security claim is made.
