# Audit Test Databases Setup Report

Completed: 2026-12-05

## 1. Executive Summary

Two independent PostgreSQL audit databases were provisioned inside the
verified `fover_match_test` Docker Compose project:

- `fover_injury_audit_test`, owned by login role `fover_injury_audit_test`
- `fover_transfer_audit_test`, owned by login role `fover_transfer_audit_test`

Both use the isolated PostgreSQL endpoint at `127.0.0.1:55432`. Each database
was independently migrated to Alembic head `20261202_squad_auto_sync`, and
the database identities, owners, role privileges, and required tables were
verified. The fail-closed pytest guard now requires and validates both audit
URLs independently. The injury, transfer, background-worker, and combined
regression tests passed under Python 3.14.

**Verdict: PASS WITH LIMITATIONS.** Python 3.11 was not available locally and
CI was not triggered; the full repository suite was outside this setup task.

## 2. Read-Only Preflight Evidence

### Worktree

The worktree already contained extensive modified and untracked files before
implementation, including existing changes to `app/main.py`, `pytest.ini`,
`.gitignore`, Alembic configuration, test environment files, and numerous
reports. Relevant existing diffs were inspected before editing. No existing
changes were reverted, staged, committed, or overwritten.

The existing `.gitignore` pattern `tests/*` ignores most local test files.
No force-add or `.gitignore` change was made; those test files remain in the
workspace but may not appear in ordinary `git status` output.

### Test infrastructure identity

| Resource | Verified identity |
|---|---|
| Test PostgreSQL | Container `fover_match_test-postgres-1`, ID `6a27d51a56e9`, Compose project `fover_match_test`, service `postgres`, image `postgres:15-alpine`, healthy |
| Test PostgreSQL host binding | Loopback `127.0.0.1:55432`; server reports port `5432` |
| Test Redis | Container `fover_match_test-redis-1`, ID `ed7f200f64b2`, Compose project `fover_match_test`, service `redis`, healthy |
| Test Redis target | Loopback `127.0.0.1:56379`, database index `15` |
| Application PostgreSQL | Separate `fover_backend` project container `fover_postgres`, ID `49541349134e` |
| Application Redis | Separate `fover_backend` project container `fover_redis`, ID `d563cb4d0526` |

The test database credential was read from the verified test PostgreSQL
container configuration in memory. No `.env` credentials were used. A live
connection confirmed `fover_match_test`, role/owner `fover_match_test`, and
the expected server port. The target audit database names and matching roles
were absent before provisioning. The application PostgreSQL and Redis
containers had different Compose project labels and container identities.

### Test requirements found

- [tests/test_injury_postgresql_aud02.py](../tests/test_injury_postgresql_aud02.py)
  uses `INJURY_AUD02_TEST_DATABASE_URL` and requires `leagues`, `matches`,
  `match_injuries`, and `match_injury_sync_states`.
- [tests/test_player_team_transfer_postgresql_runtime.py](../tests/test_player_team_transfer_postgresql_runtime.py),
  [tests/test_player_team_transfer_full_service_postgresql.py](../tests/test_player_team_transfer_full_service_postgresql.py),
  and
  [tests/test_player_team_transfer_concurrency_postgresql.py](../tests/test_player_team_transfer_concurrency_postgresql.py)
  use `TRANSFER_AUDIT_TEST_DATABASE_URL` and require `players`, `teams`,
  `player_team_memberships`, `team_squad_sync_state`, and
  `player_team_transfer_evidence`.

The audit tests contained assertions for the former shared database name
`fover_aud02_test`; these were changed to the two requested database names.
The migration graph had one head, `20261202_squad_auto_sync`.

## 3. Database and Role Configuration

| Purpose | Database | Owner/login role | Address | Role privileges |
|---|---|---|---|---|
| Injury audit | `fover_injury_audit_test` | `fover_injury_audit_test` | `127.0.0.1:55432` | Not superuser; no CREATEDB, CREATEROLE, replication, or BYPASSRLS |
| Transfer audit | `fover_transfer_audit_test` | `fover_transfer_audit_test` | `127.0.0.1:55432` | Not superuser; no CREATEDB, CREATEROLE, replication, or BYPASSRLS |

Each database is separately addressable and independently owned. Its schema
and Alembic revision state are separate from `fover_match_test`. Both roles
were created only in the isolated test PostgreSQL instance; the guard rejects
other hosts, ports, database names, and role names.

Distinct cryptographically random role passwords were used for provisioning
and test execution. They were never printed or included in this report,
source, or `.env`; the temporary DPAPI-protected session file used during the
work was removed after verification. To rerun tests later, supply new
credentials securely or rotate the test-only role passwords through the
isolated test PostgreSQL administrator.

## 4. Migration and Schema Verification

The Alembic graph reported one head: `20261202_squad_auto_sync`. The command
`py -3.14 -m alembic upgrade head` was run separately for each database with
`DATABASE_URL` set to that database's owner role. A live identity check was
performed immediately before each migration. Both upgrades succeeded.

Post-migration checks reported:

| Database | `current_database()` | `current_user` | Owner | Server port | Alembic revision |
|---|---|---|---|---:|---|
| `fover_injury_audit_test` | `fover_injury_audit_test` | `fover_injury_audit_test` | `fover_injury_audit_test` | 5432 | `20261202_squad_auto_sync` |
| `fover_transfer_audit_test` | `fover_transfer_audit_test` | `fover_transfer_audit_test` | `fover_transfer_audit_test` | 5432 | `20261202_squad_auto_sync` |

Required tables were present in each database. After the final combined test
run, all audit test fixture counts were zero:

- Injury database: `leagues=0`, `matches=0`, `match_injuries=0`,
  `match_injury_sync_states=0`.
- Transfer database: `players=0`, `teams=0`, `player_team_memberships=0`,
  `team_squad_sync_state=0`, `player_team_transfer_evidence=0`.

## 5. Guard Integration and Safety Checks

[isolated_test_guard.py](../isolated_test_guard.py) is automatically loaded
by the existing `pytest.ini` configuration. It now:

- Requires explicit `APP_ENV=test`, disabled scheduler and Squad Auto Sync
  settings, and explicit primary PostgreSQL and Redis targets.
- Requires both audit URL variables before collection.
- Validates the primary database against the exact test host, port, database,
  and role; validates each audit URL independently against its own exact
  host, port, database, and role.
- Rejects unexpected query parameters, `TEST_DATABASE_URL`, wrong database
  names, wrong roles, wrong hosts/ports, and missing passwords.
- Connects to each PostgreSQL target and checks database, current role,
  server port, database owner, and audit-role privilege flags.
- Confirms the application SQLAlchemy and Redis clients still use the primary
  isolated test targets. It does not substitute the primary test database for
  either audit database.
- Does not print URLs or passwords.

The application settings singleton is checked before the scheduler settings
environment overrides are removed, preserving independent `Settings()`
defaults. [app/main.py](../app/main.py) now avoids starting the notification
worker and WebSocket Redis broker when `APP_ENV=test`; the scheduler setting
is also required to be disabled by the guard. The focused startup test
confirmed neither worker starts in the test application lifecycle.

Guard rejection checks exited with pytest usage error code 4 before
collection when:

- `APP_ENV` was absent.
- Required audit URLs were absent.
- The injury URL pointed to the transfer database.
- The transfer URL pointed to the injury database.

## 6. Files Changed

- [isolated_test_guard.py](../isolated_test_guard.py): independently require
  and verify the three PostgreSQL targets and restrict audit roles.
- [app/main.py](../app/main.py): suppress background-worker startup only in
  the explicit test environment; pre-existing changes in this file were
  preserved.
- [tests/test_injury_postgresql_aud02.py](../tests/test_injury_postgresql_aud02.py):
  assert the injury database name and clean up its uniquely marked orphaned
  history fixture after verifying history retention.
- [tests/test_player_team_transfer_postgresql_runtime.py](../tests/test_player_team_transfer_postgresql_runtime.py):
  assert the transfer database name and close the old membership through the
  existing repository before creating a new current membership, respecting
  the unique-current-membership constraint.
- [tests/test_player_team_transfer_full_service_postgresql.py](../tests/test_player_team_transfer_full_service_postgresql.py):
  assert the transfer database name, create a unique test Player required by
  the evidence foreign key, and clean up only that test's fixtures in
  `finally`.
- [tests/test_player_team_transfer_concurrency_postgresql.py](../tests/test_player_team_transfer_concurrency_postgresql.py):
  assert the transfer database name.
- [tests/test_isolated_background_worker_guard.py](../tests/test_isolated_background_worker_guard.py):
  verify the test application does not start either background worker.
- This report.

No business logic, dependency manifest, Compose file, `.env`, production
database, or production Redis configuration was changed. No migration source
was modified; existing migrations were applied only to the two new audit
databases.

## 7. Exact Commands and Results

Test-running pytest commands below ran through the automatic fail-closed
guard with Python 3.14 and explicit primary, injury, transfer, and Redis
targets. The negative pre-collection probes intentionally omitted or
mispointed audit URLs to verify rejection. No passwords or full connection
URLs are recorded here.

| Command | Result |
|---|---|
| `py -3.14 -m alembic heads` | One head: `20261202_squad_auto_sync` |
| `py -3.14 -m alembic upgrade head` with injury `DATABASE_URL` | Passed |
| `py -3.14 -m alembic upgrade head` with transfer `DATABASE_URL` | Passed |
| `py -3.14 -m pytest --collect-only -q` without environment | Expected guard rejection before collection: `APP_ENV` missing |
| `py -3.14 -m pytest --collect-only -q tests\test_injury_postgresql_aud02.py` with explicit test app settings but no audit URLs | Expected guard rejection before collection: injury URL missing |
| `py -3.14 -m pytest --collect-only -q tests\test_injury_postgresql_aud02.py` with injury URL pointed at transfer DB | Expected guard rejection before collection |
| `py -3.14 -m pytest --collect-only -q tests\test_player_team_transfer_postgresql_runtime.py` with transfer URL pointed at injury DB | Expected guard rejection before collection |
| `py -3.14 -m pytest -q tests\test_injury_postgresql_aud02.py --tb=short` | **11 passed**; repeated after cleanup correction: **11 passed** |
| Same transfer test command, first attempt | **1 failed, 3 passed**; fixture inserted a second current membership before the old membership was closed |
| Same transfer test command, second attempt | **1 failed, 3 passed**; the corrected fixture needed an import for the existing membership repository |
| `py -3.14 -m pytest -q tests\test_player_team_transfer_postgresql_runtime.py tests\test_player_team_transfer_full_service_postgresql.py tests\test_player_team_transfer_concurrency_postgresql.py --tb=short` | Final result: **4 passed** |
| `py -3.14 -m pytest -q tests\test_isolated_background_worker_guard.py --tb=short` | **1 passed** |
| `py -3.14 -m pytest -q tests\test_injury_postgresql_aud02.py tests\test_player_team_transfer_postgresql_runtime.py tests\test_player_team_transfer_full_service_postgresql.py tests\test_player_team_transfer_concurrency_postgresql.py tests\test_isolated_background_worker_guard.py --tb=short` | Final combined result: **16 passed, 12 warnings** |
| `py -3.14 -m compileall -q isolated_test_guard.py app\main.py tests\test_injury_postgresql_aud02.py tests\test_player_team_transfer_postgresql_runtime.py tests\test_player_team_transfer_full_service_postgresql.py tests\test_player_team_transfer_concurrency_postgresql.py tests\test_isolated_background_worker_guard.py` | Passed |
| `git diff --check` | Passed |
| `py -0p` | Only Python 3.14 is installed locally |

The first transfer test attempt exposed a fixture conflict with
`uq_player_team_membership_one_current`; the test fixture was corrected to
close the existing membership before inserting the new current membership.
A second attempt exposed a missing test import after that correction; the
import was added. The final transfer run and final combined run passed. No
production behavior was changed to address either test failure.

The first standalone pre-stage probe used the SQLAlchemy driver-qualified
URL directly as an `asyncpg` DSN and failed before pytest ran. The probe was
corrected to normalize the scheme; subsequent target checks and pytest guard
checks passed.

Warnings in the passing tests are existing Pydantic and FastAPI deprecation
warnings; there were no test skips in the final combined run.

## 8. Application and Production Isolation

The existing `fover_match_test` database remained at revision
`20261202_squad_auto_sync`; its recorded baseline and final counts were
unchanged: `matches=2`, `match_injuries=0`,
`match_injury_sync_states=0`, `player_team_memberships=0`, and
`player_team_transfer_evidence=0`.

Application container IDs remained unchanged through final verification:

- PostgreSQL `fover_postgres`: `49541349134e`
- Redis `fover_redis`: `d563cb4d0526`
- API `fover_api`: `f5a2ed902747`
- Worker `fover_worker`: `c2393a8f1765`

All database migrations and audit test connections used the verified
`fover_match_test` PostgreSQL instance at the isolated loopback port. Redis
verification and pytest guard operations used only test Redis DB 15. No
application/production database or Redis connection was used. No application
container was restarted or rebuilt, and the isolated test containers,
volume, and network were left in place.

## 9. Remaining Limitations

- Python 3.11 compatibility remains unverified: only Python 3.14 is installed
  locally, and CI was not triggered.
- The full repository test suite was not run; verification was limited to the
  two audit test groups, the background-worker guard test, and their combined
  run.
- The temporary test-role passwords were not retained. Re-running these
  tests requires setting fresh credentials securely or rotating the
  test-only role passwords.
- Existing `.gitignore` rules ignore `tests/*`; no force-add or staging was
  performed. Ignored test changes are present in the workspace but may not
  be included automatically in a later patch/commit.
- The test Compose project remains running as requested. No container,
  volume, network, or database was removed.
