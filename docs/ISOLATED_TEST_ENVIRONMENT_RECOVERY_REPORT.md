# Isolated Test Environment Recovery Report

**Recovery date:** 2026-12-15
**Scope:** Docker and isolated PostgreSQL/Redis test-environment recovery only

## 1. Initial Docker Desktop Failure

The earlier reported failure was:

```text
Docker Desktop is unable to start
```

The Compose interpolation result:

```text
The "version" attribute is obsolete
```

was a separate warning and was not the primary startup failure.

## 2. Root Cause Identified

The historical startup failure could not be reproduced during this recovery
session.

Current evidence establishes:

- Docker Desktop status is `running`;
- Docker Engine is available;
- Docker CLI returns server and container information;
- WSL 2 and the Docker Desktop distribution are running;
- disk space is available;
- the Docker context `desktop-linux` is active;
- Docker Desktop backend processes are running;
- Docker test containers are running and healthy.

The exact root cause of the earlier Docker Desktop startup failure remains
UNKNOWN. No destructive repair was performed because the failure is no longer
present and no verified data-loss-causing cause was identified.

## 3. Diagnostic Evidence

Diagnostic results:

- Docker CLI version and server version are available;
- Docker Engine server version is 29.8.0;
- Docker Desktop is running;
- WSL status reports Ubuntu stopped and Docker Desktop distribution running;
- `com.docker.service` is manually configured and stopped, but the Docker
  Desktop backend and Engine are running;
- C: has approximately 1 GB reported free and D: has ample free space;
- Docker Desktop startup logs contain repeated historical backend exits, but
  no current startup failure was reproduced.

The obsolete `version` warning in the Match Test Compose file was observed
only as a warning and is not evidence of the startup failure.

## 4. Repair Actions Performed

No repair action was required or performed:

- no containers were restarted by this recovery task;
- no operational API or Worker service was restarted;
- no volume was deleted or recreated;
- no Docker prune command was used;
- no WSL distribution was removed or recreated;
- no Docker Desktop reset or reinstall was performed;
- no application, migration, or database file was changed.

Docker Desktop and the test containers were already running when the final
readiness checks were completed.

## 5. Docker Desktop and Engine Status

**Docker Desktop: RUNNING**

- Docker Desktop status: `running`;
- Docker Engine: available;
- Docker context: `desktop-linux`;
- Docker Desktop operating system: Docker Desktop WSL 2;
- test container ports:
  - PostgreSQL `127.0.0.1:55432`;
  - Redis `127.0.0.1:56379`.

## 6. Test PostgreSQL Status

**PostgreSQL: HEALTHY**

The test container is:

- name: `fover_match_test-postgres-1`;
- Compose project: `fover_match_test`;
- image: `postgres:15-alpine`;
- host port: `127.0.0.1:55432`;
- server port: `5432`;
- status: running and healthy;
- readiness: accepting connections.

Read-only database identities:

| Database | Owner/login role | Status |
|---|---|---|
| `fover_match_test` | `fover_match_test` | Exists |
| `fover_transfer_audit_test` | `fover_transfer_audit_test` | Exists |
| `fover_injury_audit_test` | `fover_injury_audit_test` | Exists |

The primary test database `fover_match_test` is separate from `fover_db`.
The audit database identities and owners were verified read-only.

Audit database revisions:

- `fover_transfer_audit_test`: `20261213_pt_l1_snapshot`;
- `fover_injury_audit_test`: `20261213_pt_l1_snapshot`.

The primary test database currently has no `alembic_version` table.

Role flags:

- `fover_match_test`: bootstrap test role, including login and administrative
  test-only flags;
- `fover_transfer_audit_test`: non-superuser, non-CREATEDB, non-CREATEROLE,
  non-replication, non-BYPASSRLS;
- `fover_injury_audit_test`: non-superuser, non-CREATEDB, non-CREATEROLE,
  non-replication, non-BYPASSRLS.

## 7. Test Redis Status

**Redis: HEALTHY**

The test Redis container is:

- name: `fover_match_test-redis-1`;
- Compose project: `fover_match_test`;
- host port: `127.0.0.1:56379`;
- database index: `15`;
- PING: `PONG`;
- key count in DB 15: `0`.

No Redis write or data cleanup was performed.

## 8. Test Database Names, Owners, and Isolation Evidence

The isolated PostgreSQL network and volume exist:

- network: `fover_match_test_network`;
- volume: `fover_match_test_postgres_data`.

The test container is on a separate Compose project/network from
`fover_backend`.

Operational isolation evidence:

- no operational `fover_db` connection was used;
- no migration or write command was executed against test or production
  databases;
- test databases and roles are separate from `fover_db`;
- loopback host bindings restrict PostgreSQL and Redis access to localhost.

## 9. Environment Variable Configuration Status

| Variable | Status |
|---|---|
| `APP_ENV` | UNSET |
| `DATABASE_URL` | UNSET |
| `TRANSFER_AUDIT_TEST_DATABASE_URL` | UNSET |
| `INJURY_AUD02_TEST_DATABASE_URL` | UNSET |
| `REDIS_URL` | UNSET |
| `TEST_DATABASE_URL` | UNSET |
| `TEST_POSTGRES_PASSWORD` | UNSET |
| `SCHEDULER_ENABLED` | UNSET |
| `SQUAD_AUTO_SYNC_ENABLED` | UNSET |

No global Windows environment variable was changed.

No `.env` test configuration was created or modified.

Credential status:

- the primary `fover_match_test` container credential exists inside the
  test container configuration;
- the audit-role plaintext passwords are not available from existing
  approved configuration;
- no audit passwords were printed or persisted.

## 10. `isolated_test_guard.py` Result

The normal pytest configuration loaded `isolated_test_guard.py`.

Minimal collection probe result:

```text
ERROR: Isolated test environment guard:
APP_ENV must be explicitly set to test.
Exit code: 4
```

The guard remains fail-closed and no test database migration or write was
performed.

The full guard also requires:

- explicit `DATABASE_URL`;
- both audit database URLs;
- isolated Redis URL;
- both scheduler settings disabled;
- `TEST_DATABASE_URL` unset.

## 11. Configuration Files Changed

No configuration file was changed during recovery.

No Docker Compose file, `.env`, `.env.example`, `isolated_test_guard.py`,
`pytest.ini`, migration, application source, or Git state was modified.

## 12. Operational Database Safety Confirmation

Operational safety is confirmed:

- Docker Desktop and test containers are running;
- the operational `fover_db` container is separate;
- no operational database connection was used for test setup;
- no operational database record was modified;
- no migration was applied;
- no test database migration or record was modified.

## 13. Remaining Blockers

1. `APP_ENV=test` is not set for the test process.
2. `DATABASE_URL` is not set to the isolated primary test database.
3. `TRANSFER_AUDIT_TEST_DATABASE_URL` is unset.
4. `INJURY_AUD02_TEST_DATABASE_URL` is unset.
5. `REDIS_URL` is not set to Redis DB 15.
6. Scheduler settings are not explicitly disabled.
7. `TEST_POSTGRES_PASSWORD` is required only for recreating/interpolation of
   the test Compose primary PostgreSQL service; it is currently unset.
8. The audit-role plaintext passwords are unavailable and cannot be
   reconstructed safely.

## 14. Final Readiness Verdict

**PARTIALLY READY — SOME TEST SERVICES UNAVAILABLE**

Docker Desktop is running, Docker Engine is available, and the dedicated
PostgreSQL/Redis test containers are healthy. Database infrastructure exists
and is isolated from the operational project.

However, the guarded test process is not ready because process environment
variables and the audit-role credentials required by
`isolated_test_guard.py` are missing. Therefore, the environment cannot safely
proceed to Phase 4 PostgreSQL integration verification.

No Phase 4 migration or test database data was changed.
