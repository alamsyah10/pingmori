# Technical Design · v0.1

## Components and Trade-offs

- Synchronous SQLAlchemy 2 and FastAPI sync routes provide simple transaction management and a familiar ORM. FastAPI executes synchronous routes in a thread pool. Async database access may be introduced when performance measurements justify it.
- A dedicated single worker performs periodic monitoring. The polling interval is configurable, but HTTP probes are executed sequentially. Monitoring delays may increase with the number of checks and request timeouts. Bounded concurrency and database-backed job leasing are potential improvements for horizontal scaling.
- Monitor configurations, check results, job runs, immutable event IDs, incidents, and notification outbox entries are persisted. Job ingestion uses an explicit state machine and database uniqueness constraints. PostgreSQL row-level locks serialize per-monitor updates. SQLite is supported for local development and testing.
- HTTP uptime is calculated as the percentage of successful checks observed over the past 24 hours, rather than a time-weighted availability measurement. Uptime is unknown when no checks have been performed. The dashboard displays the latest 100 rows, and raw HTTP check results are retained for seven days. Other data currently has no automatic retention policy.
- Runtime timeout is measured from the last received job event, rather than the absolute execution duration. Queue timeout begins when a queued event is received. Events are timestamped by the server. Late events may recover timed-out jobs. Failed jobs are terminal, and their incidents can be acknowledged manually. Pingmori does not retry customer business jobs.
- Notifications use an outbox pattern with bounded retries. SMTP delivery may produce duplicate notifications if the worker crashes after sending but before committing the delivery state. Without SMTP configuration, notifications are logged locally. SMTP settings apply to the entire installation.

## Notification delivery

The worker processes up to 20 due notifications per cycle. Before each initial
attempt or retry, it checks the associated incident by ID. If the incident has
closed through recovery or manual acknowledgement, a pending `OPEN` becomes
`skipped` when due. It stays in history with its previous failure count.
A new outage on the same monitor has its own incident and delivery state.

A recovery still sends `RECOVERED` even if the original alert never reached
SMTP. A manual job acknowledgement closes the incident without generating a
recovery message. On PostgreSQL, the worker locks the incident row during the
attempt so a concurrent close waits for that attempt to finish. Messages already
accepted by SMTP can still arrive out of order.

`attempts` counts failed sends. After each of the first four failures, the
worker waits at least 60, 120, 240, then 480 seconds before retrying. The fifth
failure sets `failed`. Successful SMTP delivery sets `sent`. Without a configured
SMTP host, sender and recipient, the worker logs the message once and sets
`logged`. Only `pending` rows are eligible for another attempt.

## Security Boundary

The current version is intended for private installations and local development.

- A shared admin bearer token provides access to a single workspace.
- Monitor-specific ingestion tokens are randomly generated and hashed at rest.
- The dashboard stores the admin token in sessionStorage and must not execute untrusted scripts.
- Wildcard CORS is not enabled.
- Secrets must remain outside the repository.
- URLs containing credentials or other sensitive information must not be monitored.
- Custom request headers, request bodies, and private-network probes are not currently supported.

Outbound HTTP probes reject userinfo, unsupported ports, redirects, private, reserved, and multicast addresses, as well as mixed public/private DNS results. The validated IP address is pinned at socket connection time, and TLS hostname verification is performed. Response bodies are not read.

These measures provide defense in depth but do not constitute complete SSRF protection. DNS resolution and header reads may exceed the intended wall-clock timeout. Deployment-specific internal networks and routing behavior require additional egress controls.

Docker's shared network should not be considered a hardened security boundary.

## Future Technical Improvements

### Authentication and Access Control

- Account-based authentication using OIDC.
- Workspace membership and tenant-scoped queries.
- Role-based access control.
- Cross-tenant security testing.

### Monitoring and Reliability

- Bounded concurrent HTTP probes.
- Database-backed scheduling and job leasing.
- Durable SDK event delivery and retry mechanisms.
- Improved notification deduplication.
- Independent alerts based on external polling of `/readyz`.

### Security

- Production HTTPS configuration and secret rotation.
- Request size limits and rate limiting.
- Isolated probe execution and outbound network restrictions.
- Usage quotas and audit logging.
- Additional SSRF and network abuse testing.

### Testing and Data Management

- PostgreSQL integration testing.
- Browser end-to-end testing.
- Performance and load testing.
- Automated backups and restore verification.
- Configurable data retention policies.

## Known Limitations

The current release does not provide guarantees regarding production security, multi-tenant isolation, monitoring availability, uptime SLA, or regulatory compliance.