# Test Credentials and Environment Recovery Report

**Recovery date:** 2026-12-15
**Scope:** Isolated test credentials and process-specific test environment only

## 1. Initial Blocker Summary

Before recovery:

- Docker and the isolated test containers were running and healthy.
- `APP_ENV` and all required PostgreSQL/Redis test variables were unset.
- The two audit-role plaintext passwords were unavailable.
- `isolated_test_guard.py` rejected the environment before collection.

Operational `fover_db` was not modified during recovery.

## 2. Exact Guard Requirements

`isolated_test_guard.py` requires:

- `APP_ENV=test`;
- `DATABASE_URL` targeting `fover_match_test` on loopback host
  `127.0.0.1:55432`, using role `fover_match_test`;
- `TRANSFER_AUDIT_TEST_DATABASE_URL` targeting
  `fover_transfer_audit_test` on the same isolated host;
- `INJURY_AUD02_TEST_DATABASE_URL` targeting
  `fover_injury_audit_test` on the same isolated host;
- `REDIS_URL` targeting `127.0.0.1:56379/15`;
- `SCHEDULER_ENABLED=false` or `0`;
- `SQUAD_AUTO_SYNC_ENABLED=false` or `0`;
- `TEST_DATABASE_URL` unset;
- both audit roles as non-superuser, non-CREATEDB, non-CREATEROLE,
  non-replication, and non-BYPASSRLS.

The primary test role and Redis targets must match the dedicated test
container. No query parameters or alternate hosts/ports are permitted.

## 3. Existing Test Database Role Audit

Read-only and role-identity verification established:

| Database | Owner | Login role status |
|---|---|---|
| `fover_match_test` | `fover_match_test` | Existing test bootstrap role |
| `fover_transfer_audit_test` | `fover_transfer_audit_test` | Restricted login role |
| `fover_injury_audit_test` | `fover_injury_audit_test` | Restricted login role |

The existing primary test role remains an isolated test bootstrap role. The
audit roles were reset to:

- login enabled;
- not superuser;
- not CREATEDB;
- not CREATEROLE;
- not replication;
- not BYPASSRLS.

Cross-database connection privileges were restricted:

- `fover_transfer_audit_test` may connect to its own database;
- `fover_injury_audit_test` may connect to its own database;
- the transfer role was rejected when connecting to the injury database;
- the injury role was rejected when connecting to the transfer database;
- unrelated test databases do not grant PUBLIC CONNECT/TEMPORARY to audit
  roles.

No operational database role or permission was changed.

## 4. Existing Credential Recovery Result

Existing audit-role plaintext passwords were not recoverable from:

- process or Windows environment variables;
- Windows Credential Manager;
- the dedicated container configuration;
- existing test setup documentation;
- approved local test configuration names.

The primary `fover_match_test` container credential was recovered in memory
for test configuration. It was not printed or stored in documentation.

**Result:** existing audit credentials were not recovered; test-only
credentials were provisioned.

## 5. New Test-Only Credential Provisioning

Strong random test-only passwords were generated in memory and assigned only
to:

- `fover_transfer_audit_test`;
- `fover_injury_audit_test`.

Existing audit databases and volumes were preserved. No database, migration,
schema, table, record, or Redis key was changed or deleted.

Passwords are stored only in the git-ignored `.env.test` process-local file.
They are not included in source or reports.

## 6. Database Permission and Isolation Verification

Live dedicated-test connections verified:

- primary role connected to `fover_match_test`;
- transfer role connected to `fover_transfer_audit_test`;
- injury role connected to `fover_injury_audit_test`;
- transfer role could not connect to `fover_injury_audit_test`;
- injury role could not connect to `fover_transfer_audit_test`;
- role and database owners matched;
- audit role privilege flags matched the guard requirements.

No connection resolved to `fover_db`.

## 7. Environment Configuration Changes

Created:

- `.env.test` — git-ignored process-local test environment file.

The file contains only test-process configuration, including:

- `APP_ENV=test`;
- primary and audit PostgreSQL URLs;
- isolated Redis URL;
- disabled scheduler variables;
- test PostgreSQL Compose password interpolation value.

`TEST_DATABASE_URL` was not created and remains unset.

No production `.env`, global Windows environment variable, Compose file,
Docker volume, or operational configuration was changed.

## 8. Redis Isolation Verification

The existing isolated Redis service returned:

```text
PING => PONG
DB 15 DBSIZE => 0
```

Redis DB 15 is the approved test target. No Redis keys were modified or
flushed.

## 9. `isolated_test_guard.py` Result

**PASS**

The normal pytest configuration loaded `isolated_test_guard.py`.

It accepted:

- test environment mode;
- primary test database URL;
- transfer audit database URL;
- injury audit database URL;
- Redis DB 15;
- disabled scheduler settings;
- restricted audit roles;
- unset `TEST_DATABASE_URL`.

The guard did not print credentials or connection strings.

## 10. Pytest Collection Result

Minimal readiness collection result:

```text
tests/test_provider_usage_daily_postgresql.py::test_provider_usage_daily_recompute_and_empty_day
1 test collected in 0.03s
```

Collection passed through the normal project pytest configuration.

No PostgreSQL test body or migration was executed.

## 11. Files Created or Modified

Created:

- `.env.test` — git-ignored local test credentials and variables.

Modified:

- `.gitignore` — added `.env.test`.

Not modified:

- `isolated_test_guard.py`;
- `pytest.ini`;
- Docker Compose files;
- application source;
- Alembic migrations;
- production `.env`;
- Git history.

## 12. Git Ignore and Secret Protection Verification

`git check-ignore -v` confirms `.env.test` is ignored.

The recovery report contains no password, database URL, API key, or token.

## 13. Operational Database Safety Confirmation

Operational safety is confirmed:

- no connection was made to `fover_db`;
- no operational database role was changed;
- no operational database record or schema was changed;
- no operational migration was applied;
- no production Redis database was changed;
- no Docker volumes or containers were deleted or recreated.

## 14. Remaining Blockers

No environment blocker remains for the minimal readiness gate.

Potential future verification prerequisites remain separate:

- transfer audit database migration state is historical and may need the
  Phase 4 migration through the separate verification task;
- real PostgreSQL integration tests have not run;
- no test migration or test data was inserted.

## 15. Next Recommended Task

Proceed only to the separate Phase 4 Database Integration Verification task,
with the normal guarded test configuration.

Do not execute that task from this recovery task.

## Final Verdict

**READY — TEST CREDENTIALS AND ENVIRONMENT RESTORED**
