# Isolated Test Environment Audit Report

**Audit date:** 2026-12-15
**Mode:** Read-only test infrastructure audit
**Final verdict:** **BLOCKED — DATABASE SAFETY CANNOT BE VERIFIED**

## 1. Executive Summary

The repository has a dedicated test Compose project and a fail-closed pytest
guard. The dedicated PostgreSQL container and Redis container are running,
with separate loopback host ports and dedicated Compose project labels.

The test infrastructure is not currently executable because the process
environment lacks:

- `APP_ENV`;
- `DATABASE_URL`;
- `TRANSFER_AUDIT_TEST_DATABASE_URL`;
- `INJURY_AUD02_TEST_DATABASE_URL`;
- `REDIS_URL`;
- `TEST_POSTGRES_PASSWORD`;
- scheduler-disable variables.

The primary test database and audit databases exist, but the audit-role
plaintext passwords are unavailable.

The most important safety issue is broader than missing environment values:

- the `fover_transfer_audit_test` role can CONNECT/TEMPORARY to unrelated
  test databases;
- the guard verifies only database identity and role privilege flags;
- the guard does not prove a role cannot connect to unrelated test databases;
- the current process cannot construct approved URLs without audit-role
  passwords.

The test environment therefore cannot be declared ready.

No test was executed. No database, credential, container, volume, source,
test code, environment variable, or Git state was modified.

## 2. Current Test Infrastructure Inventory

### 2.1 Dedicated test Compose project

`docker-compose.match-test.yml` defines:

| Resource | Configuration |
|---|---|
| Project | `fover_match_test` |
| PostgreSQL service | `postgres` |
| PostgreSQL image | `postgres:15-alpine` |
| Host binding | `127.0.0.1:55432 -> 5432` |
| PostgreSQL database | `fover_match_test` |
| PostgreSQL bootstrap role | `fover_match_test` |
| Named volume | `fover_match_test_postgres_data` |
| Redis service | `redis` |
| Redis host binding | `127.0.0.1:56379 -> 6379` |
| Redis storage | tmpfs, no persistent volume |

The project is separate from the operational `fover_backend` Compose project.

### 2.2 Running containers

Verified:

- `fover_match_test-postgres-1`, healthy;
- `fover_match_test-redis-1`, healthy;
- separate operational containers:
  `fover_postgres`, `fover_api`, `fover_worker`, `fover_redis`.

No container was restarted or modified.

### 2.3 Test databases

Read-only catalog inspection verified:

| Database | Owner | Allow connections |
|---|---|---|
| `fover_match_test` | `fover_match_test` | true |
| `fover_transfer_audit_test` | `fover_transfer_audit_test` | true |
| `fover_injury_audit_test` | `fover_injury_audit_test` | true |

The transfer audit database is empty and at:

```text
20261213_pt_l1_snapshot
```

The primary test database has no `alembic_version` table in the current
inspection, which is expected for a bare test container unless migrations
were applied.

## 3. Environment Variable Audit

### 3.1 Process, User, and Machine environment

Current process, User, and Machine values were checked without printing values.

| Variable | Process | User | Machine |
|---|---|---|---|
| `APP_ENV` | UNSET | UNSET | UNSET |
| `DATABASE_URL` | UNSET | UNSET | UNSET |
| `TRANSFER_AUDIT_TEST_DATABASE_URL` | UNSET | UNSET | UNSET |
| `INJURY_AUD02_TEST_DATABASE_URL` | UNSET | UNSET | UNSET |
| `REDIS_URL` | UNSET | UNSET | UNSET |
| `TEST_POSTGRES_PASSWORD` | UNSET | UNSET | UNSET |
| `TEST_DATABASE_URL` | UNSET | UNSET | UNSET |
| `SCHEDULER_ENABLED` | UNSET | UNSET | UNSET |
| `SQUAD_AUTO_SYNC_ENABLED` | UNSET | UNSET | UNSET |

### 3.2 Mandatory guard variables

`isolated_test_guard.py` requires:

- `APP_ENV=test`;
- `DATABASE_URL`;
- `TRANSFER_AUDIT_TEST_DATABASE_URL`;
- `INJURY_AUD02_TEST_DATABASE_URL`;
- `REDIS_URL`;
- `SCHEDULER_ENABLED=false` or `0`;
- `SQUAD_AUTO_SYNC_ENABLED=false` or `0`;
- `TEST_DATABASE_URL` unset.

The guard also imports application settings and validates:

- `settings.APP_ENV`;
- `settings.REDIS_URL`;
- `app.db.DATABASE_URL`;
- SQLAlchemy engine URL;
- sync and async Redis client targets.

### 3.3 Optional/non-guard variables

`TEST_POSTGRES_PASSWORD` is used by Docker Compose interpolation when the
test container is created. It is not required by the current pytest guard
because the container already exists.

It is not an approved source for audit-role passwords.

### 3.4 `.env.example`

`.env.example` contains:

- `APP_ENV`;
- `DATABASE_URL`;
- `REDIS_URL`;
- scheduler settings.

It does not contain the two audit database URL names.

The repository's production `.env` was not read.

## 4. Pytest Configuration Audit

### 4.1 `pytest.ini`

`pytest.ini` contains:

```text
asyncio_mode = auto
addopts = -p isolated_test_guard
```

The guard is loaded automatically before test-module collection.

### 4.2 `conftest.py`

No `conftest.py` or `pyproject.toml` was found in the repository.

Database fixtures are test-module-local.

### 4.3 Guard behavior

The guard:

1. requires explicit test environment values;
2. rejects `TEST_DATABASE_URL`;
3. validates database URL host, port, database, role, password, and query;
4. validates Redis host, port, DB index, and no credentials;
5. imports application settings and Redis clients;
6. validates live PostgreSQL identity and role flags;
7. validates Redis connectivity with a temporary key.

The guard is fail-closed.

### 4.4 Guard limitation

The guard verifies database identity and role privilege flags, but it does
not prove that the audit role cannot CONNECT to unrelated test databases.

The `fover_transfer_audit_test` role currently has:

- CONNECT/TEMPORARY on `fover_match_test`;
- CONNECT/TEMPORARY on `fover_injury_audit_test`;
- CREATE only on `fover_transfer_audit_test`.

This is a database-safety gap for strict role isolation.

## 5. Database Fixture Audit

### 5.1 PostgreSQL test modules

The relevant test modules:

- `tests/test_player_team_transfer_full_service_postgresql.py`;
- `tests/test_player_team_transfer_concurrency_postgresql.py`;
- `tests/test_player_team_transfer_postgresql_runtime.py`;
- `tests/test_injury_postgresql_aud02.py`.

They:

- read dedicated URL variables;
- validate database name;
- assert `current_database()`;
- create fixture-owned rows;
- clean fixture-owned rows in `finally` blocks.

### 5.2 Cleanup scope

The transfer tests delete only fixture-owned:

- evidence rows;
- memberships;
- sync-state rows;
- Players;
- Teams.

The injury tests delete only their generated match/league fixture IDs.

No test uses global `TRUNCATE` or database drop.

### 5.3 Safety limitation

The cleanup is safe only if:

- the database URL is verified;
- the fixture IDs are unique;
- the role cannot access operational databases.

The current guard cannot prove the role cannot connect to unrelated test
databases. It also cannot run because audit-role credentials are unavailable.

## 6. Docker Infrastructure Audit

### 6.1 Dedicated test infrastructure

The dedicated test Compose project already exists.

It provides:

- separate PostgreSQL container;
- separate Redis container;
- loopback-only host bindings;
- dedicated network;
- dedicated named PostgreSQL volume;
- Redis tmpfs.

This is the minimum safe infrastructure already available.

### 6.2 Operational infrastructure

The operational Compose project uses:

- `fover_postgres`;
- `fover_redis`;
- `fover_db`;
- internal network;
- persistent volume.

The test project is separate and should not be reused for operational data.

### 6.3 Infrastructure gap

No infrastructure gap is proven for a dedicated test container.

The blocker is:

- missing process configuration;
- missing audit-role plaintext passwords;
- incomplete role-scope isolation.

No container restart or volume change is required for the current audit.

## 7. Exact Root Causes

### Issue I-001 — Missing test guard environment

Classification:

```text
MISSING_ENVIRONMENT_VARIABLE
TEST_GUARD_FAILURE
```

Evidence:

- Process/User/Machine variables are unset.
- `pytest.ini` loads `isolated_test_guard`.
- Guard fails before test collection.

Impact:

- no pytest test can collect;
- mock-only Phase 1 tests are blocked.

Safest resolution:

- supply approved process-only test values;
- do not persist secrets in source or `.env`.

### Issue I-002 — Missing audit-role credentials

Classification:

```text
MISSING_TEST_CREDENTIAL
DATABASE_TARGET_UNVERIFIED
```

Evidence:

- audit-role passwords are unavailable;
- test container contains only the primary bootstrap-role password;
- prior setup reports state temporary passwords were not retained.

Impact:

- `TRANSFER_AUDIT_TEST_DATABASE_URL` cannot be constructed;
- `INJURY_AUD02_TEST_DATABASE_URL` cannot be constructed;
- guard cannot authenticate audit roles.

Safest resolution:

- obtain separate approval for password rotation;
- reuse existing restricted roles;
- store new passwords in an approved secret store;
- inject URLs in memory for pytest.

### Issue I-003 — Audit role scope is broader than its database

Classification:

```text
DATABASE_PERMISSION_ERROR
DATABASE_TARGET_UNVERIFIED
```

Evidence:

- `fover_transfer_audit_test` can CONNECT/TEMPORARY to unrelated test
  databases;
- the guard verifies role flags but not database-specific CONNECT scope.

Impact:

- strict database isolation is not proven;
- cleanup or a test bug could reach another test database.

Safest resolution:

- separately approve permission-scope changes;
- revoke PUBLIC/role CONNECT/TEMPORARY on unrelated test databases;
- grant only the dedicated database privileges required.

### Issue I-004 — Primary test database migration state is not established

Classification:

```text
DATABASE_TARGET_UNVERIFIED
```

Evidence:

- primary test database identity is verified;
- `alembic_version` was absent at the current inspection.

Impact:

- tests requiring the primary database schema cannot be assumed ready.

Safest resolution:

- use an isolated database-specific migration verification;
- do not run migrations until separate approval.

### Issue I-005 — Test guard is overly broad for Phase 1

Classification:

```text
PYTEST_CONFIGURATION_ERROR
```

Evidence:

- `pytest.ini` loads the guard globally;
- the guard requires both audit database URLs and Redis;
- Phase 1 unit/context tests do not require PostgreSQL or Redis.

Impact:

- mock-only tests cannot collect without unrelated audit credentials.

Safest resolution:

- separately approve a test-scope-specific guard configuration or marker;
- do not weaken safety checks;
- do not bypass the guard.

## 8. Database Isolation Assessment

### 8.1 Proven isolation

Verified:

- dedicated test Compose project;
- loopback-only host ports;
- separate test database owners;
- restricted audit roles;
- separate test Redis DB 15;
- no operational `fover_db` target in the test Compose project.

### 8.2 Not proven

Not proven:

- audit role cannot connect to unrelated test databases;
- current process has approved test URLs;
- audit-role passwords are available;
- primary test database schema is migrated;
- test guard can authenticate all targets.

### 8.3 Safety verdict

**DATABASE SAFETY CANNOT BE VERIFIED**

The dedicated infrastructure is safe in principle, but strict test database
isolation is not proven until role scope and credentials are approved.

## 9. Credential & Configuration Requirements

### 9.1 Required process variables

For the current guard:

```text
APP_ENV=test
DATABASE_URL=<fover_match_test isolated URL>
TRANSFER_AUDIT_TEST_DATABASE_URL=<fover_transfer_audit_test isolated URL>
INJURY_AUD02_TEST_DATABASE_URL=<fover_injury_audit_test isolated URL>
REDIS_URL=redis://127.0.0.1:56379/15
SCHEDULER_ENABLED=false
SQUAD_AUTO_SYNC_ENABLED=false
```

`TEST_DATABASE_URL` must remain unset.

### 9.2 Credential separation

Separate:

- primary test role: `fover_match_test`;
- transfer audit role: `fover_transfer_audit_test`;
- injury audit role: `fover_injury_audit_test`;
- operational role: `user`.

Do not reuse operational credentials.

### 9.3 Secure storage

Use an approved DPAPI-protected local secret store or CI secret store.

Construct URLs in memory. Do not place secrets in:

- source;
- Git-tracked files;
- documentation;
- `.env`;
- command-line arguments.

## 10. API Usage Phase 1 Test Compatibility

The resulting test environment will support Phase 1 tests if:

- the guard can be configured safely;
- mock-only tests do not require live Provider requests;
- controlled `httpx` transport is used;
- concurrent `asyncio` tasks are isolated;
- retry attribution is tested through the existing client methods;
- missing context is tested.

No PostgreSQL database is required for Phase 1 context/client tests.

The existing test guard's global requirements make this currently difficult,
but no source change is required to prove the design.

## 11. Remediation Plan

### Group 1 — Configuration

| File/resource | Current problem | Proposed fix | Risk | Verification |
|---|---|---|---|---|
| Process environment | Required variables unset | Supply approved test-only values in memory | Secret exposure | Guard accepts exact targets |
| `pytest.ini` | Global guard requires unrelated audit URLs | Approve a scope-specific guard configuration or marker | Weakening safety | Tests run only with explicit isolated targets |
| `.env.example` | Audit URL names absent | Add variable-name-only examples, no secrets | Documentation drift | Variable names match guard |

### Group 2 — Infrastructure

| File/resource | Current problem | Proposed fix | Risk | Verification |
|---|---|---|---|---|
| `docker-compose.match-test.yml` | Existing test infrastructure is sufficient | Reuse; do not recreate | Data loss | Container identity and volume unchanged |
| Dedicated test PostgreSQL | Audit-role passwords unavailable | Rotate only after separate approval | Role credential change | New password connects only to dedicated database |
| Dedicated test Redis | Redis DB 15 is empty and accessible | Reuse; no change | Data loss | PING and DB 15 keyspace |

### Group 3 — Test Safety

| File/resource | Current problem | Proposed fix | Risk | Verification |
|---|---|---|---|---|
| `isolated_test_guard.py` | Audit role scope not fully proven | Add database privilege-scope verification | Guard change | Role cannot connect to unrelated test databases |
| PostgreSQL test fixtures | Cleanup is fixture-ID scoped | Preserve; verify unique IDs | Accidental deletion | Cleanup deletes only generated IDs |
| Audit roles | Broader CONNECT/TEMPORARY scope | Revoke unrelated database access after approval | Application test breakage | Dedicated database-only access |

### Group 4 — Verification

| File/resource | Current problem | Proposed fix | Risk | Verification |
|---|---|---|---|---|
| Guard | Cannot run | Supply approved process-only values | Incorrect target | Guard passes |
| Phase 1 tests | No test execution | Run controlled mock-only tests | Live Provider call | No external request |
| Database identity | Primary schema not established | Read-only identity/schema check | Migration state uncertainty | Expected database/revision verified |

## 12. Safety & Rollback Plan

### Safety

1. preserve operational `fover_db`;
2. use only `127.0.0.1:55432`;
3. validate database name and role;
4. keep `TEST_DATABASE_URL` unset;
5. verify audit-role privilege scope;
6. verify Redis DB 15;
7. run no live Provider request;
8. run no destructive SQL.

### Rollback

- remove process-only environment values;
- remove temporary secret-store entries;
- do not drop or recreate databases;
- do not remove volumes;
- restore prior role grants only through a separately approved operation;
- preserve existing test data.

## 13. Remaining Blockers

1. Required process variables are unset.
2. Audit-role plaintext passwords are unavailable.
3. Audit role database-scope isolation is not proven.
4. Primary test database migration state is not established.
5. The global test guard requires unrelated audit URLs for Phase 1 tests.
6. No test was executed.

## 14. Verification Commands

Read-only:

```text
docker ps
docker inspect fover_match_test-postgres-1
docker inspect fover_match_test-redis-1
docker exec fover_match_test-postgres-1 psql ...
docker exec fover_match_test-redis-1 redis-cli -n 15 ping
```

After approved configuration:

```text
python -m pytest -q tests/test_football_api_client_diagnostics.py
python -m pytest -q tests/test_phase7_observability.py
python -m pytest -q tests/test_scheduler_runtime.py
python -m pytest -q tests/test_cache_hardening.py
```

No destructive test command is authorized.

## 15. Final Disposition

**BLOCKED — DATABASE SAFETY CANNOT BE VERIFIED**

The dedicated test infrastructure exists and is structurally isolated from
the operational Compose project.

Database safety cannot be declared verified because:

- required test variables are absent;
- audit-role passwords are unavailable;
- the transfer audit role can connect to unrelated test databases;
- the test guard cannot authenticate or verify all targets.

The minimum safe remediation is:

1. separately approve audit-role password rotation;
2. restrict audit-role database access;
3. supply approved process-only test URLs;
4. verify the guard;
5. run only controlled mock-only Phase 1 tests.

No test, credential, database, container, source, or Git change was made.
