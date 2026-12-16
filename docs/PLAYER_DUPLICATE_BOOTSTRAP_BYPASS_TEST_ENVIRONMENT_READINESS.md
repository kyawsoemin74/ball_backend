# Duplicate / Bootstrap Bypass — Isolated Test Environment Readiness

**Audit type:** Read-only environment/configuration audit
**Date:** 2026-12-14
**Verdict:** **BLOCKED**

The isolated PostgreSQL and Redis infrastructure is running and identified, and the two audit databases/owners exist. The current PowerShell process has none of the required pytest database/Redis URLs or explicit test-mode settings. Therefore no actual process URL target can be verified and the fail-closed pytest guard cannot pass. No pytest command was run because the guard itself writes and deletes a Redis probe key.

## Verified Isolation Infrastructure

| Component | Read-only evidence | Result |
|---|---|---|
| Test PostgreSQL container | `fover_match_test-postgres-1`, Compose project `fover_match_test`, service `postgres`, `postgres:15-alpine`; dedicated network `fover_match_test_network`; loopback mapping `127.0.0.1:55432` to container port `5432` | **Verified test-only target** |
| Test Redis container | `fover_match_test-redis-1`, Compose project `fover_match_test`, service `redis`; same isolated test network; loopback mapping `127.0.0.1:56379` | **Verified test-only target** |
| Redis database 15 | `redis-cli -n 15 ping` returned `PONG` | **Reachable** |
| Primary test database | `fover_match_test`, owned by `fover_match_test`; database catalog read using a read-only transaction from within the test PostgreSQL container | **Exists; owner verified** |
| Transfer audit database | `fover_transfer_audit_test`, owned by `fover_transfer_audit_test`; Alembic revision `20261213_pt_l1_snapshot` | **Exists; owner/revision verified** |
| Injury audit database | `fover_injury_audit_test`, owned by `fover_injury_audit_test`; Alembic revision `20261213_pt_l1_snapshot` | **Exists; owner/revision verified** |
| Audit-role privileges | `fover_transfer_audit_test` and `fover_injury_audit_test` catalog flags show not superuser, not CREATEDB, not CREATEROLE, not replication, not BYPASSRLS | **Restricted roles verified** |
| Primary test-role privileges | `fover_match_test` has PostgreSQL superuser privileges inside the isolated test container | **Test-only, high privilege** |
| Separation from application stack | Test PostgreSQL/Redis use project/network `fover_match_test` / `fover_match_test_network`; application PostgreSQL/Redis use project/network `fover_backend` / `fover_backend_default` | **Network/project separation verified** |

Database catalog inspection used the test container’s local PostgreSQL administrative identity only for read-only metadata and `BEGIN READ ONLY` transactions. The current test URL credentials were unavailable, so no TCP authentication as the dedicated audit roles was attempted. The URL targets and audit-role authentication are consequently **not verified**.

No application/production database connection was made. No production `.env` file or production credential was inspected. No container, database, role, setting, or data was modified.

## Required Environment Variables and Target Status

The environment-variable requirements below come from [`isolated_test_guard.py`](../isolated_test_guard.py), [`pytest.ini`](../pytest.ini), the two PostgreSQL test files, and [`docker-compose.match-test.yml`](../docker-compose.match-test.yml). Secret values and complete URLs are intentionally omitted.

| Variable | Required state | Current PowerShell process | Target verified? |
|---|---|---:|---|
| `APP_ENV` | Explicitly `test` | Not configured | No |
| `DATABASE_URL` | Explicit primary URL to host `127.0.0.1`, port `55432`, database/role `fover_match_test`; no query options | Not configured | No; database exists but process URL is absent |
| `TRANSFER_AUDIT_TEST_DATABASE_URL` | URL to host `127.0.0.1`, port `55432`, database/role `fover_transfer_audit_test`; no query options | Not configured | No; database/owner exist but process URL is absent |
| `INJURY_AUD02_TEST_DATABASE_URL` | URL to host `127.0.0.1`, port `55432`, database/role `fover_injury_audit_test`; no query options | Not configured | No; database/owner exist but process URL is absent |
| `REDIS_URL` | Isolated Redis URL to `127.0.0.1:56379`, database index `15`, no credentials/query/fragment | Not configured | No; container responds on DB 15, but process URL/client target is absent |
| `SCHEDULER_ENABLED` | Explicitly `false` or `0` | Not configured | Not applicable |
| `SQUAD_AUTO_SYNC_ENABLED` | Explicitly `false` or `0` | Not configured | Not applicable |
| `TEST_DATABASE_URL` | Must be unset; guard rejects it | Unset | **Yes; required unset state** |
| `TEST_POSTGRES_PASSWORD` | Required by Compose only if creating/recreating the test PostgreSQL service; not read by pytest guard when the existing container is running | Not configured | Not applicable to current test execution; do not start/recreate containers in this task |

### Test-specific variable usage

- `tests/test_squad_membership_sync.py` and `tests/test_squad_auto_sync_service.py` do not directly read the audit database URL, but `pytest.ini` loads the global guard for every pytest invocation. The guard requires **all** listed primary/audit PostgreSQL URLs and the isolated Redis URL before collection.
- `tests/test_player_team_transfer_full_service_postgresql.py` and `tests/test_player_team_transfer_concurrency_postgresql.py` read `TRANSFER_AUDIT_TEST_DATABASE_URL` and assert that it names `fover_transfer_audit_test`.
- The guard independently requires `INJURY_AUD02_TEST_DATABASE_URL`, even when the four requested tests do not use the injury database.
- The guard explicitly disables scheduler and squad auto-sync and rejects an application-level fallback target.

`app.core.config.Settings` also declares `FOOTBALL_API_KEY`, `JWT_SECRET_KEY`, and `GOOGLE_CLIENT_ID` as required settings and loads `.env` by default. These values were not inspected. A safe test process must satisfy these imports using approved test-only process values or an approved test-only configuration source; do not rely on an unreviewed application `.env`.

## Guard Behavior and Why It Was Not Run

[`pytest.ini`](../pytest.ini) contains `addopts = -p isolated_test_guard`, so the guard is active by default. It checks explicit test mode, scheduler flags, forbidden `TEST_DATABASE_URL`, exact database/role/host/port identities, database ownership and audit-role privileges, and effective SQLAlchemy/Redis client targets.

With the current process values, the guard would stop because `APP_ENV` is absent (and would subsequently reject missing required URLs). The guard’s Redis verification is not read-only: it `PING`s, sets a random short-lived key in Redis DB 15, reads it, and deletes it. Because this task prohibits changing database/container state and requires read-only readiness checks, the pytest guard was **not invoked**. Its safety behavior was reviewed statically from source.

## Safe Configuration Availability

No currently configured process environment or named, approved local test-only secrets file/setup script was identified for loading all required values into one PowerShell process. Existing setup documentation says credentials must be supplied through an approved secure local source but does not identify a usable current source or provide a verified process-scoped setup command. The historical test passwords are not available in this PowerShell process; no password recovery or rotation was attempted.

The user/admin must provide the test-only URLs and other required test settings through an approved secure source before test readiness can be re-evaluated. Keep `TEST_DATABASE_URL` unset. Do not substitute values from application `.env`, production services, or the production database. This audit does not create an environment file or set any variables.

## Readiness Verdict

**BLOCKED.** The infrastructure is partially ready, but the test-process URLs, explicit test flags, audit-role connection verification, effective Redis-client target, and guard pass are not established. The exact blockers are:

1. Missing `APP_ENV=test`, `DATABASE_URL`, both audit URLs, `REDIS_URL`, `SCHEDULER_ENABLED=false`, and `SQUAD_AUTO_SYNC_ENABLED=false` in the current process.
2. No verified secure source to load the required test credentials/settings into that process.
3. No audit-role TCP authentication or effective application client-target verification.
4. The pytest guard has not passed; pytest was not run.

Fresh readiness should be verified only after the test-only values are supplied in a single PowerShell process and before running tests. Do not run Compose start/recreate commands or migrations as part of this readiness recheck.
