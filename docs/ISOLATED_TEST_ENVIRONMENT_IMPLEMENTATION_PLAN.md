# Isolated Test Environment Implementation Plan

**Planning status: audit and planning only; no implementation is authorized.**

## 1. Executive Summary

The Match Test Failure Fix currently has no positively verified isolated
PostgreSQL or Redis test environment. Runtime pytest verification is blocked,
not failed.

A safe environment should use a separate Docker Compose project with:

- a dedicated PostgreSQL 15 container and temporary test volume/database,
- a dedicated Redis 7 container and temporary test volume,
- dedicated host ports,
- explicit `DATABASE_URL` and `REDIS_URL` process variables,
- a pytest session guard that rejects application database/Redis targets,
- Alembic initialization limited to the dedicated test database,
- pytest dependency overrides and cache patches for fake-only Match tests,
- cleanup that removes only the dedicated test project/containers/volumes.

This plan does not authorize container creation, Docker operations, `.env`
changes, source changes, migrations, or pytest execution.

## 2. Verified Current Environment

### VERIFIED FACT

- Current branch: `old-working`.
- HEAD: `767774d0081eefd4432f8cecdcf97aff8d384765`.
- `docker-compose.yml` is the main stack and has fixed container names
  `fover_postgres`, `fover_redis`, `fover_api`, and `fover_worker`
  ([docker-compose.yml:1](../docker-compose.yml#L1)).
- PostgreSQL uses persistent volume `postgres_data`
  ([docker-compose.yml:47](../docker-compose.yml#L47)).
- Redis uses persistent volume `redis_data`
  ([docker-compose.yml:61](../docker-compose.yml#L61)).
- Both PostgreSQL and Redis are currently running application containers.
- The PostgreSQL container currently publishes port `5432`.
- The Redis container currently publishes port `6379`.
- Docker Compose project volumes currently include
  `fover_backend_postgres_data` and `fover_backend_redis_data`.
- Docker network `fover_backend_default` exists.
- `.env` sets `DATABASE_URL=postgresql://fover_user:242374@localhost:5432/fover_db`
  and `REDIS_URL=redis://localhost:6379/0`
  ([.env:6](../.env#L6)).
- `app/db/__init__.py` uses `DATABASE_URL` or a localhost `fover_db` fallback
  ([app/db/__init__.py:11](../app/db/__init__.py#L11)).
- PostgreSQL URLs are converted to `postgresql+asyncpg://` for SQLAlchemy
  ([app/db/__init__.py:12](../app/db/__init__.py#L12)).
- Alembic prioritizes `DATABASE_URL`, with `alembic.ini` as a fallback
  ([alembic/env.py:61](../alembic/env.py#L61)).
- `alembic.ini` falls back to
  `postgresql://fover_user:242374@localhost:5432/fover_db`
  ([alembic.ini:1](../alembic.ini#L1)).
- Pydantic settings load `.env` and allow normal process environment variables
  to override configured values
  ([app/core/config.py:9](../app/core/config.py#L9)).
- Redis both has sync and async clients built from `settings.REDIS_URL`
  ([app/redis.py:8](../app/redis.py#L8),
  [app/redis.py:15](../app/redis.py#L15)).
- Cache helpers call the module-level Redis clients
  ([app/cache.py:100](../app/cache.py#L100)).
- `pytest.ini` contains only `asyncio_mode = auto`
  ([pytest.ini:1](../pytest.ini#L1)).
- No root `tests/conftest.py` or pytest database/Redis fixture exists.
- `requirements.txt` includes SQLAlchemy, asyncpg, Alembic, redis, and httpx.
- `requirements.txt` does not declare pytest or pytest-asyncio. The active
  Windows environment has pytest 9.0.3 and pytest-asyncio 1.4.0, while CI
  installs pytest separately
  ([.github/workflows/docker-compose-up.yml:27](../.github/workflows/docker-compose-up.yml#L27)).
- No `requirements-test.txt` or other test-only dependency manifest exists.
- No dedicated test override file was found.
- No isolated test PostgreSQL database or Redis instance was verified.
- No project virtual environment was found.

### OBSERVED

- The existing `docker-compose.local.yml` only overrides API upload paths and
  does not provide test database or Redis isolation
  ([docker-compose.local.yml:1](../docker-compose.local.yml#L1)).
- `docker-compose.production.yml` only overrides upload configuration and
  does not isolate test infrastructure
  ([docker-compose.production.yml:1](../docker-compose.production.yml#L1)).
- `tests/test_api.py` has a module-level `TestClient(app)` and uses many
  `app.dependency_overrides[get_db]` fake-db contexts.
- The Match H2H unit cases corrected by the implementation use
  `fake_has_h2h(match, db)` and FakeDB/service patches.
- The implementation did not add a test database fixture.

## 3. Outstanding Verification Requirements

The implementation plan and report identify these remaining requirements:

1. H2H mock signatures must be verified at runtime.
2. The stored-H2H fixture must return HTTP 200 and `has_h2h=true`.
3. The cross-season fixture must return HTTP 200 and
   `has_standings=false`.
4. Redis must not affect Match test call order or state.
5. Relevant Match and H2H tests must be run safely.
6. League Current Season focused tests must remain passing.
7. Combined and full suites should be run only after earlier isolation checks
   pass.
8. The report must record exact command, environment target, pass/fail/skip
   counts, and tracebacks.

## 4. Isolation Risks

### PostgreSQL risk

**HIGH.** SQLAlchemy and Alembic can silently use `fover_db` unless a test
process variable is explicitly set:

- SQLAlchemy fallback: [app/db/__init__.py:11](../app/db/__init__.py#L11).
- Alembic fallback: [alembic.ini:1](../alembic.ini#L1).
- Alembic environment override: [alembic/env.py:61](../alembic/env.py#L61).

A test URL is not safe merely because it contains `test`. The implementation
must verify hostname, port, database name, and role identity before pytest
starts.

### Redis risk

**HIGH.** Pydantic loads `.env`, so an unset process `REDIS_URL` can become
the shared localhost Redis URL. Module-level sync/async clients may be created
before individual tests patch functions.

The implementation must set `REDIS_URL` explicitly and preferably run tests
against a separate Redis container or patch Redis clients before use.

### Shared-data risk

**MEDIUM/HIGH.** Tests containing real database dependencies can migrate,
insert, update, or delete if they override `get_db` incorrectly or rely on
`async_session`.

Every test-stage command must first prove the target and require explicit test
database/Redis variables.

### Migration risk

**MEDIUM.** Alembic must migrate only the dedicated test database. A migration
failure must stop the sequence before pytest. The migration command must be
run with `DATABASE_URL` explicitly set to the dedicated test URL.

### Docker risk

**MEDIUM.** The existing compose uses fixed container names and persistent
volumes. Reusing it or its project can attach test traffic to application
containers.

The test stack must use a separate Compose project name and no fixed container
name/value collision with the application stack.

## 5. Proposed PostgreSQL Test Setup

### Architecture

Add a dedicated test Compose override or isolated test compose file for
verification use. The exact file name may be approved in implementation:

- Compose project: `fover_match_test`
- PostgreSQL container: generated, not fixed
- PostgreSQL database: `fover_match_test`
- PostgreSQL role: `fover_match_test`
- Host port: `55432` (not `5432`)
- Container port: `5432`
- Volume: temporary named volume
  `fover_match_test_postgres_data`
- Network: dedicated Compose network

Example test target shape:

```text
postgresql://fover_match_test:<generated-password>@127.0.0.1:55432/fover_match_test
```

The password is a test-only value and must not appear in committed source,
final reports, or logs. If host environment variables are used, set them only
for the test process.

### Mandatory setup sequence

1. Start only the dedicated PostgreSQL service.
2. Wait for PostgreSQL readiness.
3. Verify the target with read-only SQL:
   - server port,
   - `current_database()`,
   - `current_user`,
   - test database ownership,
   - absence of application tables or records when a fresh database is required.
4. Set `DATABASE_URL` to the dedicated test URL for Alembic and pytest.
5. Run `alembic upgrade head` against the dedicated database.
6. Re-check `alembic_version` and schema readiness.
7. Run pytest with the same `DATABASE_URL`.

### Safety guard

Implementation should add a pytest session fixture or import guard that verifies:

- host is `127.0.0.1` or the dedicated Docker service name,
- port is exactly `55432` for the Windows-host runner,
- database name is exactly `fover_match_test`,
- role name is exactly `fover_match_test`,
- no URL host points to a production/domain target,
- `APP_ENV=test`,
- the effective `app.db.DATABASE_URL` equals the approved test URL,
- the effective SQLAlchemy engine target is the same host, port, database,
  and role,
- the effective Pydantic `settings.REDIS_URL` and Redis clients target
  `127.0.0.1:56379/15`.

If verification fails, pytest setup must stop before collection and no
database/Redis fixture may initialize.

## 6. Proposed Redis Test Isolation

### Runner location

**Chosen architecture: Windows host runner.**

Pytest will run from the repository on the Windows host, not inside an
application or dedicated test runner container. PostgreSQL and Redis remain
separate Docker containers on loopback host ports:

- PostgreSQL: `127.0.0.1:55432`
- Redis: `127.0.0.1:56379`

This avoids container-name DNS assumptions and requires the test process to
use loopback addresses. The effective URL must never use `postgres`,
`redis`, `fover_postgres`, or `fover_redis`.

### Preferred architecture

Use a dedicated Redis 7 container for the test project:

- Compose project: `fover_match_test`
- Host port: `56379`
- Container port: `6379`
- Redis DB: `15`
- Named volume: not required; use a temporary anonymous volume or no volume
- Network: dedicated Compose network

Test target shape:

```text
redis://127.0.0.1:56379/15
```

### Alternative

If dedicated Redis is unavailable, use a fake cache fixture in a test-only
dependency override. This may be acceptable for H2H/Fixture unit tests, but
the final Match API and cache regression stages require proof that production
Redis code can operate against isolated Redis.

### Mandatory setup sequence

1. Start only the dedicated Redis container.
2. Verify `PING` on the dedicated host/port.
3. Set `REDIS_URL` to the dedicated Redis target before app imports.
4. Verify `SELECT 15` and a test-only key round-trip.
5. Delete only that test key, not shared application Redis.
6. Add pytest cleanup to delete only keys under a dedicated test prefix.

### Cache isolation guard

Tests that intentionally patch `football_service.get_cached_match_events`,
`get_normalized_h2h`, Odds, H2H, and CacheService should remain fake-only.

Tests that do not patch Redis should use `REDIS_URL` with dedicated Redis DB 15
and reject the host/port used by `fover_redis`.

## 7. Environment Variable Strategy

Set variables before importing `app.main` or any module that creates Redis
clients.

Planned test process variables:

```text
APP_ENV=test
DATABASE_URL=<dedicated test PostgreSQL URL>
REDIS_URL=<dedicated test Redis URL>
SCHEDULER_ENABLED=false
SQUAD_AUTO_SYNC_ENABLED=false
PYTHONPATH=<repository root>
```

`APP_ENV`, `SCHEDULER_ENABLED`, and `SQUAD_AUTO_SYNC_ENABLED` are all
supported Pydantic settings fields
([app/core/config.py:13](../app/core/config.py#L13),
[app/core/config.py:43](../app/core/config.py#L43),
[app/core/config.py:44](../app/core/config.py#L44)).
Pydantic environment variables are parsed with normal boolean conversion.

- Set `APP_ENV=test`; this is recognized by `Settings.validate_production_secrets`.
- Set `SCHEDULER_ENABLED=false` to prevent scheduler startup behavior.
- Set `SQUAD_AUTO_SYNC_ENABLED=false`; this disables the Squad Auto Sync
  worker/service gate
  ([app/services/scheduler.py:526](../app/services/scheduler.py#L526)).

Do not modify `.env`. Use process environment variables or a pytest
`tests/conftest.py` loaded before test modules.

The pytest session guard must run before test collection or no later than
session startup. It must explicitly fail if:

- `DATABASE_URL` remains unset or uses `fover_db`,
- `REDIS_URL` remains unset or uses port `6379`,
- environment values point to the existing Docker container names
  `fover_postgres` or `fover_redis`,
- an application URL appears in the effective Pydantic settings.

No credential values should be included in reports or logs.

### Temporary credential generation

Implementation will generate test credentials only in the process environment
and dedicated Compose variable scope:

1. Generate a cryptographically random 32-byte password using
   `System.Security.Cryptography.RandomNumberGenerator`.
2. Encode it in URL-safe base64 or hex; hex requires no URL escaping.
3. Set `POSTGRES_USER=fover_match_test`.
4. Set `POSTGRES_DB=fover_match_test`.
5. Set `POSTGRES_PASSWORD=<hex-random-value>` for the temporary container.
6. Set `TEST_POSTGRES_PASSWORD=<same-hex-random-value>` only in the pytest shell.
7. Construct `DATABASE_URL` in memory using the same role, database, password,
   host `127.0.0.1`, and port `55432`.
8. Export `DATABASE_URL` and `REDIS_URL` only to the test process shell.

No password should be written to `.env`, `.env.example`, Docker Compose source,
source code, test code, reports, or Git.

At cleanup, the shell variables should be cleared explicitly. A random
credential is disposable; the dedicated database volume should be removed
instead of reused across runs.

### Pytest dependency handling

Add a test-only manifest, for example `requirements-test.txt`, containing:

```text
-r requirements.txt
pytest>=8.3,<10
pytest-asyncio>=0.24,<2
```

Do not add pytest or pytest-asyncio to `requirements.txt` for the runtime
application image. Install test dependencies only in the development/CI test
runner environment.

The chosen versions must be confirmed against the repository's Python 3.11 CI
and Windows test runtime. The active Windows environment already has pytest
9.0.3 and pytest-asyncio 1.4.0; this is evidence that those packages are
available locally, not proof that the ranges above are fully compatible with
the CI or application dependency set.

## 8. Migration and Schema Initialization

The first implementation step is infrastructure, not source/test behavior.

Planned sequence:

1. Create the dedicated test containers.
2. Verify readiness and target identity.
3. Export `DATABASE_URL` for Alembic.
4. Run:

```powershell
$env:DATABASE_URL = "<dedicated-test-postgresql-url>"
python -m alembic upgrade head
```

5. Read-only verify:

```sql
SELECT version_num FROM alembic_version;
SELECT to_regclass('public.matches');
SELECT to_regclass('public.league_seasons');
SELECT to_regclass('public.standings');
SELECT to_regclass('public.match_h2h');
```

6. Do not run migrations again unless schema reset is explicitly performed
   against the dedicated test database.

Downgrade/cleanup must operate only on the dedicated test database and
Compose project. Schema reset should be achieved by destroying the dedicated
test volume, not SQL cleanup against application PostgreSQL.

## 9. Proposed Test Execution Sequence

### Pre-collection guard

Before collection, implementation must provide a test-only guard that:

1. Sets the test environment variables before importing `app`, `app.main`,
   `app.db`, `app.redis`, or `app.core.config`.
2. Checks `DATABASE_URL` before application module import.
3. Imports `app.db` and `app.core.config` only after the raw target checks pass.
4. Parses and compares `app.db.DATABASE_URL`, `settings.DATABASE_URL` if
   added, `settings.REDIS_URL`, `app.redis.sync_redis`, and
   `app.redis.async_redis` target metadata.
5. Performs an actual loopback PostgreSQL read-only identity query and Redis
   `PING`/`INFO` target check.
6. Verifies `current_database()`, `current_user`, and server address/port.
7. Raises `pytest.UsageError` or aborts session startup on any mismatch.

The guard must not create application sessions, run migrations, or alter data.
It may verify targets using read-only SQL and Redis key round-trip operations
only after the dedicated Redis DB is approved.

If the guard cannot verify every target, pytest exits without collection.

No test command should run until all startup guards pass.

### Stage 1 - Collection and import

```powershell
$env:DATABASE_URL = "<dedicated-test-postgresql-url>"
$env:REDIS_URL = "<dedicated-test-redis-url>"
$env:PYTHONPATH = "D:\fover_backend"
python -m pytest tests/test_api.py --collect-only -q
```

Expected:

- test module imports,
- no application DB/Redis connection,
- no provider request,
- no migration.

Stop if collection imports a real engine or Redis client despite the guard.

### Stage 2 - Individual H2H mock tests

Run:

```powershell
python -m pytest tests/test_api.py `
  -k "test_has_events_db_row_exists_sets_true_without_fallback_call or test_has_events_db_empty_and_fallback_payload_sets_true or test_has_events_db_empty_and_api_events_sets_true or test_has_events_db_empty_and_no_events_sets_false" `
  -q --tb=short
```

Expected: 4 passes.

### Stage 3 - H2H parameterized tests

Run both parameterized test functions:

```powershell
python -m pytest tests/test_api.py `
  -k "test_has_events_uses_event_service_fallback_for_all_statuses or test_has_events_returns_false_when_event_service_fallback_is_empty_for_all_statuses" `
  -q --tb=short
```

Expected: 18 passes.

### Stage 4 - Stored-H2H fixture

```powershell
python -m pytest tests/test_api.py::test_finished_match_availability_flags_persist_with_stored_data -q --tb=short
```

Expected:

- HTTP 200,
- `has_h2h=true`,
- no provider request,
- no Redis mutation outside the dedicated test Redis target.

### Stage 5 - Cross-season standings fixture

```powershell
python -m pytest tests/test_api.py::test_finished_match_has_standings_does_not_cross_seasons -q --tb=short
```

Expected:

- HTTP 200,
- `has_standings=false`,
- no call-count or SQL-text behavior in the fixture.

### Stage 6 - Relevant Match module

```powershell
python -m pytest tests/test_api.py -k "h2h or standings or availability or match" -q --tb=short
```

Run only after Stages 2-5 pass.

### Stage 7 - Match API module

```powershell
python -m pytest tests/test_api.py -q --tb=short
```

The module remains ignored/untracked and must not be treated as a committed
CI baseline. It may be used for local verification only.

### Stage 8 - H2H/Match service suites

Use the repository's dedicated H2H and Match test modules once they are
identified and isolated, for example `tests/test_h2h_v2.py` and relevant
service tests. The exact selection must be confirmed before execution.

### Stage 9 - League focused suites

Run the existing League read, API, and cache suites:

- `tests/test_league_read_service.py`
- `tests/test_league_current_season_api.py`
- `tests/test_league_cache_versioning.py`

Only after the dedicated database/Redis environment is confirmed.

### Stage 10 - Combined and full suites

Combined Match/League tests should run before the full suite.

The full suite is not permitted until:

- environment guards pass,
- migration is confirmed,
- no test intentionally uses the application URL,
- Redis isolation is confirmed,
- Stages 2-9 pass or failures are separately classified.

## 10. Cleanup and Rollback Strategy

### Project and resource verification

Before startup and cleanup, implementation must render and inspect the
dedicated Compose configuration:

```powershell
docker compose -p fover_match_test -f docker-compose.match-test.yml config
docker compose -p fover_match_test -f docker-compose.match-test.yml config --format json
docker compose -p fover_match_test -f docker-compose.match-test.yml ps -a
```

The approved file must contain only dedicated test services and must not
reference `postgres_data`, `redis_data`, `fover_backend_postgres_data`,
`fover_backend_redis_data`, or any application service/container name.

Verified application Compose project evidence:

- project name: `fover_backend`,
- project labels: `com.docker.compose.project=fover_backend`,
- PostgreSQL container: `fover_postgres`,
- Redis container: `fover_redis`,
- application volume names: `fover_backend_postgres_data`,
  `fover_backend_redis_data`,
- application network: `fover_backend_default`.

Implementation must reject startup if the rendered test configuration:

- renders project name `fover_backend`,
- renders container names `fover_postgres` or `fover_redis`,
- references an application volume name,
- publishes ports `5432`, `6379`, or application service ports,
- includes API/worker/exporter/monitoring services,
- omits the dedicated test network or temporary test volume declaration.

### Normal cleanup

After verification, implementation should remove only the dedicated
`fover_match_test` Compose project:

```powershell
docker compose -p fover_match_test -f docker-compose.match-test.yml down -v --remove-orphans
```

The cleanup command must not use the current `fover_backend` project name.

Before and after cleanup, inspect exact project labels:

```powershell
docker ps -a --filter "label=com.docker.compose.project=fover_match_test"
docker volume ls --filter "label=com.docker.compose.project=fover_match_test"
docker network ls --filter "label=com.docker.compose.project=fover_match_test"
docker inspect fover_match_test-postgres-1 fover_match_test-redis-1
```

Do not rely on container-name heuristics. Names and labels must agree with
the dedicated project. The names above are illustrative; implementation must
derive and verify names from rendered Compose output.

Cleanup should remove only:

- dedicated test PostgreSQL container,
- dedicated test Redis container,
- dedicated test network,
- test-only volumes.

Do not:

- run `docker compose down -v` without `-p fover_match_test`,
- stop `fover_postgres`,
- stop `fover_redis`,
- stop `fover_api`,
- stop `fover_worker`,
- delete `fover_backend_postgres_data`,
- delete `fover_backend_redis_data`.

### Rollback

If implementation infrastructure causes unexpected state:

1. Stop only the dedicated test project.
2. Remove only its test-only containers/network/volume.
3. Restore shell variables to unset or a known safe non-test value.
4. Leave `.env`, `.env.example`, application Compose, and application
   containers unchanged.
5. Leave `tests/test_api.py` and implementation reports unchanged unless the
   implementation step is separately approved.

No application database cleanup, Redis FLUSHDB, migration downgrade, or
Docker application-service restart is authorized.

## 11. Production Safety Measures

The implementation plan must enforce all of the following:

- no default database URL fallback,
- no test URL based only on `.env`,
- no fixed application container names,
- no application host ports,
- no persistent application volumes,
- no shared Redis DB,
- no migration unless target identity is verified,
- no provider/API/sync job execution,
- no test cleanup command that lacks the dedicated Compose project,
- no test run if guard checks fail,
- no environment file modification.

Recommended final guard:

```python
# Session-start pseudocode
assert APP_ENV == "test"
assert database_name == "fover_match_test"
assert database_port in {55432} or dedicated host is approved
assert redis_port == 56379
assert redis_db == 15
```

The concrete implementation must use exact values from an approved test
Compose configuration, not this illustrative port/name combination.

## 12. Verification Criteria and Expected Evidence

### Infrastructure verification

Record:

- Docker Compose project name,
- container IDs/names,
- PostgreSQL host/port/database/user,
- Redis host/port/database,
- Alembic revision,
- readiness output,
- no connection to `fover_postgres` or `fover_redis`.

Do not record passwords or secrets.

### Test verification

For each test stage, record:

- exact command,
- effective environment target shape,
- passed count,
- failed count,
- skipped count,
- exact traceback or failure output,
- relationship to implementation.

Expected evidence:

- H2H direct tests: pass,
- H2H parameterized tests: pass,
- stored-H2H fixture: HTTP 200 and `has_h2h=true`,
- standings fixture: HTTP 200 and `has_standings=false`,
- no stale mock-signature `TypeError`,
- no Redis-state-dependent result,
- League focused suites: pass,
- combined Match/League suite: pass or independently classified,
- full suite: pass or exact remaining failures documented.

## 13. Required Implementation Components

Before runtime verification, separate implementation approval should authorize:

1. A dedicated test Docker Compose override/file.
2. A pytest session fixture or test guard.
3. Test environment variables supplied by shell/CI, not `.env`.
4. Test-only PostgreSQL and Redis startup/readiness commands.
5. Alembic migration execution against only the test database.
6. A test-only dependency manifest declaring pytest and pytest-asyncio,
   without adding test-only packages to production `requirements.txt`.
7. Target-specific cache cleanup and Redis key prefix isolation.
8. Report result updates.

No database, container, source, test, migration, or runtime modification is
part of this audit.

## 13A. Revision Report

### Corrections and evidence

| Correction | Revision |
|---|---|
| PostgreSQL role consistency | The database and role are now both `fover_match_test`. The example URL and the mandatory guard use that exact role name; no `fover_test_*` wildcard remains. |
| Exact Compose project name | Verified existing application project name is `fover_backend`. The dedicated project name is `fover_match_test`; cleanup must use `-p fover_match_test` and a dedicated compose file. |
| Container/volume label verification | Existing application containers and volumes were inspected with `com.docker.compose.project=fover_backend`; volume labels include `fover_backend_postgres_data` and `fover_backend_redis_data`. The test plan requires label-based inspection before startup and cleanup. |
| No application volume reference | The test Compose plan now forbids `postgres_data`, `redis_data`, `fover_backend_postgres_data`, and `fover_backend_redis_data`, and requires rendered-config rejection checks. |
| Rendered Compose review | The plan requires `docker compose config` and JSON config inspection before startup and `ps`/label inspection before cleanup. |
| Broad cleanup avoidance | Broad Docker prune/system commands and unscoped `docker compose down -v` are forbidden. Cleanup is limited to the dedicated project, containers, network, and test volume. |
| Effective SQLAlchemy target | The guard must verify `DATABASE_URL`, `app.db.DATABASE_URL`, engine metadata, role, database, host, and port before collection. |
| Effective Redis target | The guard must verify Pydantic `settings.REDIS_URL`, sync Redis target, async Redis target, host, port, and DB 15. |
| Application fallback prevention | Raw environment checks reject unset URLs, `fover_db`, application container names, application ports, and production hosts before app import. |
| Pre-import/pre-collection guard | The plan requires test-only environment setup and target guards to execute before importing `app` modules or test modules. |
| Fail closed | Any target, host, role, database, Redis, or effective-settings mismatch aborts pytest session startup. |
| pytest dependencies | Test-only dependencies will use a separate manifest such as `requirements-test.txt`; production `requirements.txt` remains unchanged. |
| Runner location | Windows host runner is explicitly selected. PostgreSQL uses `127.0.0.1:55432`; Redis uses `127.0.0.1:56379/15`. |
| Settings recognition | `APP_ENV`, `SCHEDULER_ENABLED`, and `SQUAD_AUTO_SYNC_ENABLED` are verified Pydantic settings fields. `APP_ENV=test`, scheduler false, and Squad Auto Sync false are documented. |
| Temporary credentials | Temporary passwords are generated locally from cryptographic randomness, passed through process variables and Compose interpolation, and never written to source or reports. |

### Revision audit evidence

- `docker compose -p fover_backend config --format json` confirmed the existing
  project name, application container names, loopback ports, and rendered
  volume names.
- Docker label inspection confirmed
  `com.docker.compose.project=fover_backend`.
- Docker volume label inspection confirmed four application-project volumes,
  including `fover_backend_postgres_data` and
  `fover_backend_redis_data`.
- No dedicated `fover_match_test` containers or volumes were present.
- No dedicated test Compose file is currently present.
- Existing application settings expose `APP_ENV`, `SCHEDULER_ENABLED`, and
  `SQUAD_AUTO_SYNC_ENABLED`.
- The active Windows environment reports pytest 9.0.3 and pytest-asyncio 1.4.0.
- No test body execution is authorized for this planning revision.
- An audit-only collect-only command was inadvertently run during evidence
  gathering; it imported the test module and collected 69 tests but did not
  execute test bodies or run migrations.

## 14. Unknowns and Blockers

UNKNOWN:

- Whether Docker Desktop can start an additional PostgreSQL/Redis project on
  this machine.
- Whether the host ports `55432` and `56379` are available.
- Whether existing test files require PostgreSQL/Redis beyond dedicated fake
  fixture overrides.
- Whether pytest-asyncio is installed in the active interpreter.
- Whether a clean dedicated database migration completes with the current
  Alembic graph.
- Whether tests outside `tests/test_api.py` can remain isolated.

### Revision-specific blocker

The dedicated test Compose file, PostgreSQL/Redis containers, credentials,
pytest guard, and test dependency manifest do not exist. The revised plan is
ready for implementation approval, but the environment is not ready for pytest
execution until those components are provisioned under a separate approved
implementation phase.

BLOCKED:

- Runtime pytest verification is blocked until dedicated infrastructure and
  guard fixtures are approved and established.
- Migration verification is blocked by the absence of an isolated database.
- Redis runtime verification is blocked by the absence of a dedicated Redis
  instance.

## 15. Final Recommendation

**READY FOR IMPLEMENTATION APPROVAL**

The proposed environment is sufficient for safe planning, with these approval
conditions:

1. Create only a dedicated test Compose project with PostgreSQL and Redis.
2. Add explicit test environment guards before pytest collection.
3. Add no fallback that can connect to `fover_db` or shared Redis.
4. Run migrations only after target identity verification.
5. Execute tests in the staged sequence documented above.
6. Preserve existing application containers, volumes, `.env`, and worktree
   changes.

If the dedicated container and port strategy cannot be approved, alternative
verification must use a formally provisioned external test database and Redis
instance with equivalent guards.
