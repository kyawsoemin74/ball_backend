# API Usage Tracking — Phase 1 Implementation Readiness Report

**Report date:** 2026-12-15
**Mode:** Read-only implementation readiness
**Final verdict:** **READY WITH DOCUMENTED LIMITATIONS**

## 1. Executive Summary

Phase 1 can be implemented with a minimal `ContextVar` attribution layer
centered on the existing `FootballAPIClient`.

The current code has one actual outbound HTTP boundary:

- `app/services/base/football_client.py`
- `FootballAPIClient.request()`
- `FootballAPIClient.request_with_metadata()`

All inspected Provider wrappers use that client. There is no direct
`httpx` request outside the central client.

The approved design's `ContextVar` approach fits the current architecture:

- async task context is isolated;
- scheduler callbacks and API routes can set explicit context;
- retries remain inside the same async task;
- missing context can be represented as `UNATTRIBUTED`;
- no business service needs to implement a separate tracker.

Phase 1 is ready for separate implementation approval with limitations:

1. Provider quota remains `UNKNOWN`;
2. the isolated test database environment is unavailable;
3. the API Usage migration is not required for Phase 1;
4. no live Provider request is required for Phase 1 tests;
5. current request volume is unknown.

No source, migration, database, Redis, Prometheus configuration, environment,
container, Git staging, or live Provider state was changed.

## 2. Current Blocker Reassessment

| Item | Status | Evidence |
|---|---|---|
| PT-L1 migration Git integration | VERIFIED | HEAD is `690a3d4e856ff9c4b5bfe4c60fabd465fe51194f`; PT-L1 migration files are tracked |
| API Usage migration revision/parent | VERIFIED | Current head `20261213_pt_l1_snapshot`; proposed parent verified |
| Provider quota verification | BLOCKED | Controlled `/status` request timed out; quota remains UNKNOWN |
| Current Provider request volume | NOT VERIFIED | No durable usage ledger; current metrics are process-local |
| Isolated PostgreSQL test database | BLOCKED | Required process variables and audit credentials are unset |
| Existing Prometheus integration | VERIFIED | `app/monitoring.py` defines provider metrics and `/metrics` |
| FootballAPIClient request/retry behavior | VERIFIED | Central request and metadata paths inspected |
| Existing logging/metrics instrumentation | VERIFIED | Provider metrics and sanitized diagnostics inspected |

### 2.1 PT-L1 and migration status

Current HEAD:

```text
690a3d4e856ff9c4b5bfe4c60fabd465fe51194f
```

The PT-L1 integration commit is current HEAD.

The current Alembic head is:

```text
20261213_pt_l1_snapshot
```

The project Docker database is at the same revision.

### 2.2 Provider quota status

Provider quota remains `UNKNOWN`.

The controlled `/status` request failed during TLS handshake with
`ConnectTimeout`. No response body or headers were received.

No quota header parsing is required for Phase 1.

### 2.3 Isolated test environment

The current process lacks:

- `APP_ENV`;
- `DATABASE_URL`;
- `TRANSFER_AUDIT_TEST_DATABASE_URL`;
- `INJURY_AUD02_TEST_DATABASE_URL`;
- `REDIS_URL`;
- `TEST_POSTGRES_PASSWORD`.

Phase 1 tests can use mocks and controlled HTTP transport without a database.
Any PostgreSQL integration test remains blocked.

## 3. Verified Existing Architecture

### 3.1 Actual request lifecycle

```text
Scheduler / API / Manual Trigger
  -> Service / SyncService
  -> Provider implementation
  -> FootballAPIClient
  -> httpx.AsyncClient
  -> API-Football
  -> response / exception
  -> database / cache
```

### 3.2 Central HTTP boundary

`app/services/base/football_client.py`:

- `FootballAPIClient.request()`;
- `FootballAPIClient.request_with_metadata()`;
- `FootballAPIClient.get()`;
- `FootballAPIClient.get_with_metadata()`;
- `FootballAPIClient.post()`.

The client:

- uses direct `https://v3.football.api-sports.io`;
- uses `x-apisports-key`;
- creates a new `httpx.AsyncClient` per attempt;
- retries within the public request method;
- increments provider metrics at terminal outcome;
- reads only `Retry-After` in metadata responses.

### 3.3 Existing context support

The repository already uses `ContextVar` in:

- `app/services/team_sync_service.py`
- `_COACH_SYNC_BATCH`.

This proves the project already supports task-local context, but the existing
context is coach-batch-specific and must not be reused for Provider attribution.

The existing `MonitoringMiddleware` creates an HTTP `request_id`, but that
request ID is only stored in `request.state` and is not propagated to
`FootballAPIClient`.

### 3.4 Existing metrics

`app/monitoring.py` defines:

- `PROVIDER_REQUESTS`;
- `PROVIDER_DURATION`;
- `PROVIDER_RETRIES`.

The metrics are endpoint/status based and have no module or scheduler
attribution.

### 3.5 Existing API and scheduler entry points

Scheduler callbacks are registered in `app/services/scheduler.py`.

API routes are defined in:

- `app/api/matches.py`;
- `app/api/leagues.py`;
- `app/api/teams.py`;
- `app/api/v2/player_contracts.py`;
- `app/api/admin_leagues.py`;
- `app/api/admin_player_sync.py`.

No existing request origin context is propagated to the central client.

## 4. Actual Provider Request Origin Inventory

### 4.1 Scheduled origins

| Scheduler job | Current callback | Provider modules |
|---|---|---|
| `sync_live_matches` | `_sync_live_matches_job()` | Fixture/live fixture sync |
| `finalize_due_matches` | `_finalize_due_matches_job()` | Finalization; may call fixture/provider services |
| `recover_league_identities` | `_recover_league_identities_job()` | League identity recovery |
| `sync_daily_fixtures` | `_sync_daily_fixtures_job()` | Fixture sync |
| `repair_daily_matches` | `_repair_daily_matches_job()` | Fixture sync |
| `refresh_standings` | `_refresh_standings_job()` | Standing sync |
| `refresh_odds` | `_refresh_odds_job()` | Odds sync |
| `refresh_lineups` | `_refresh_lineups_job()` | Lineup sync |
| `refresh_events` | `_refresh_events_job()` | Event sync |
| `refresh_statistics` | `_refresh_statistics_job()` | Statistics sync |
| `refresh_h2h` | `_refresh_h2h_job()` | H2H sync |
| `refresh_injuries` | `_refresh_injuries_job()` | Injury sync |
| `sync_squad_auto` | `_sync_squad_auto_job()` | Player/Squad sync |

`sync_squad_auto` is currently disabled in the live worker.

### 4.2 Manual/admin origins

Manual/admin Provider-capable routes include:

- `admin_player_sync.py::sync_team_squad_photos`;
- `admin_leagues.py` registration/sync routes;
- `matches.py` manual H2H, odds, lineup, event, statistics, season, and date
  sync routes;
- `leagues.py` manual league/standing sync routes.

### 4.3 User-triggered/read origins

Provider-capable read routes include:

- `teams.py` team fixtures, squad, statistics, standings, details;
- `leagues.py` top scorers, league details, standings;
- `matches.py` live, date, event, lineup, H2H, statistics, odds;
- `v2/player_contracts.py` team squad and top scorers;
- `v2/matches.py` H2H.

Read routes may use cache and database before Provider calls.

### 4.4 Direct/other origins

The central client is also constructed by:

- `CoachSyncService`;
- `VenueSyncService`;
- `RefereeSyncService`;
- `PlayerSyncService`;
- `SquadAutoSyncService`;
- `api/matches.py` injury provider construction;
- `scheduler.py` injury provider construction.

These paths need explicit module/function context or `UNATTRIBUTED`.

### 4.5 Origin classification

Phase 1 should use:

```text
SCHEDULED
MANUAL
USER_TRIGGERED
RECOVERY
RETRY
OTHER
```

The central client sets `RETRY` only for retry attempts while preserving the
original logical operation.

## 5. Phase 1 Proposed File Change Inventory

### 5.1 New file

#### `app/services/provider_request_context.py`

Create:

- `ProviderRequestContext` dataclass;
- `provider_request_context()` async context manager;
- `get_provider_request_context()`;
- `new_logical_operation_id()`.

Responsibility:

- hold task-local attribution;
- preserve context across async awaits;
- reset context on exit;
- expose explicit `UNATTRIBUTED` values.

Dependencies:

- Python `contextvars`;
- `contextlib.asynccontextmanager`;
- `uuid`.

Regression risk:

- context reset error;
- context leakage across concurrent tasks;
- incorrect logical operation reuse.

Tests:

- context lifecycle;
- concurrent isolation;
- nested context;
- exception cleanup;
- missing context.

### 5.2 Existing file

#### `app/services/base/football_client.py`

Modify only:

- `FootballAPIClient.request()`;
- `FootballAPIClient.request_with_metadata()`;
- `FootballAPIClient.get()`;
- `FootballAPIClient.get_with_metadata()`;
- `FootballAPIClient.post()`.

Add:

- `_current_provider_context()`;
- `_build_request_context()`;
- `_request_origin_fields()`.

No tracking persistence or quota parsing is required for Phase 1.

The client must:

- read current context;
- retain existing public response contract;
- attach origin metadata to a request-attempt object;
- preserve context across retry attempts;
- not fail if context is missing.

Regression risk:

- changed response contract;
- changed retry behavior;
- changed exception handling;
- accidental context mutation.

Tests:

- existing `test_football_api_client_diagnostics.py`;
- backward compatibility for `get`, `post`, and metadata calls;
- retry attribution consistency;
- missing context.

### 5.3 Existing file

#### `app/services/scheduler.py`

Add a reusable context wrapper for scheduler callbacks.

The wrapper should set:

- `trigger_type=SCHEDULED`;
- `scheduler_job=<job id>`;
- `origin_module="scheduler"`;
- `origin_function=<callback name>`;
- `logical_operation_id=<new UUID>`;
- `correlation_id=<execution UUID>`.

Apply it to Provider-capable scheduler callbacks only.

Do not change job interval, `max_instances`, coalesce, or lock behavior.

Regression risk:

- callback result contract change;
- context not reset after exception;
- nested callback context overwrite.

Tests:

- scheduler registration unchanged;
- context present for callback;
- context reset after callback;
- exception cleanup.

### 5.4 Existing file

#### `app/api/deps.py`

Add a dependency factory for API/manual request context:

- request ID from `request.state.request_id` if available;
- trigger type;
- origin module/function;
- logical operation ID.

Do not change existing `current_active_admin` or `current_active_user`
behavior.

Regression risk:

- dependency injection conflict;
- missing `request.state.request_id`;
- context lifecycle.

Tests:

- API dependency context;
- missing request ID;
- manual/admin route compatibility.

### 5.5 Existing API modules

Add context entry only to Provider-capable routes:

- `app/api/matches.py`;
- `app/api/leagues.py`;
- `app/api/teams.py`;
- `app/api/v2/player_contracts.py`;
- `app/api/admin_leagues.py`;
- `app/api/admin_player_sync.py`.

The exact context entry should be a small wrapper around existing route
execution. It must not change route response schemas or status codes.

Regression risk:

- route-level behavior change;
- duplicate context nesting;
- context missing on cache-hit-only paths.

Tests:

- route compatibility;
- context present on Provider call;
- cache hit does not create Provider attribution.

### 5.6 Existing file

#### `app/services/football.py`

No structural change is required for Phase 1.

It already owns one shared `FootballAPIClient` for Fixture, League, Standing,
Team, Odds, H2H, Lineup, Event, and Statistics services.

The central client can receive context without modifying this facade.

### 5.7 Existing files not required

Do not modify:

- provider wrapper files;
- repository files;
- database models;
- migration files;
- cache TTL code;
- scheduler intervals;
- route response schemas.

## 6. ContextVar Implementation Strategy

### 6.1 Recommended context object

```text
ProviderRequestContext(
    logical_operation_id,
    origin_module,
    origin_function,
    trigger_type,
    scheduler_job,
    correlation_id,
    request_id,
)
```

### 6.2 Context entry

Use:

```python
async with provider_request_context(...):
    ...
```

The context manager:

1. creates a new context or accepts an existing one;
2. sets a `ContextVar`;
3. resets the previous value on exit;
4. does not mutate an existing parent context.

### 6.3 Missing context

If no context exists:

- `origin_module="UNATTRIBUTED"`;
- `origin_function="UNATTRIBUTED"`;
- `trigger_type="OTHER"`;
- `logical_operation_id` is generated for the request;
- `attribution_status="UNATTRIBUTED"`.

This is explicit and fail-open.

### 6.4 Concurrent isolation

Python `ContextVar` is task-local and preserves values across async awaits.

Each concurrent task receives its own context. No shared mutable dictionary
is used.

### 6.5 Retry consistency

Retries occur inside the same public client call and same async task.

The context remains unchanged across retry attempts. The attempt object
retains:

- the original logical operation ID;
- origin module/function;
- scheduler/API trigger;
- retry attempt number.

No retry context reset is required.

### 6.6 Exception cleanup

The context manager's `finally` resets the `ContextVar`.

An exception in the business operation must not leave attribution active for
the next task.

## 7. Retry and Async Concurrency Handling

### 7.1 Actual attempts

Phase 1 does not persist attempts. It prepares the attribution object that
later phases will attach to actual HTTP attempts.

The public client currently executes:

- initial attempt;
- retry attempts.

Each attempt is within one `FootballAPIClient` call.

### 7.2 Retry attribution

All attempts in one public call share:

- logical operation ID;
- origin module;
- origin function;
- trigger type;
- scheduler job;
- request/correlation ID.

The retry attempt number is derived from the existing loop index.

### 7.3 Concurrent operations

No shared mutable context is used.

Tests must run:

- two concurrent `client.get()` calls;
- different origin contexts;
- one retrying call;
- one immediate call;
- verify no cross-contamination.

### 7.4 Existing call compatibility

Existing callers that do not set context continue to work.

The client must not raise when context is missing.

## 8. Test Plan

### 8.1 Unit tests

Add `tests/test_provider_request_context.py`:

- context set/reset;
- missing context;
- nested context;
- exception cleanup;
- concurrent isolation;
- logical operation ID;
- request/correlation IDs.

### 8.2 Client integration tests

Add `tests/test_provider_request_context_client.py`:

- `get()` uses context;
- `post()` uses context;
- `get_with_metadata()` uses context;
- retry attempts preserve context;
- missing context returns `UNATTRIBUTED`;
- public payload contract unchanged;
- metadata contract unchanged;
- exception diagnostics unchanged.

Use `httpx` mocks or the existing controlled async client test pattern.

No live Provider request.

### 8.3 Scheduler tests

Extend `tests/test_scheduler_runtime.py`:

- scheduled context is present;
- scheduler job ID is correct;
- context resets after callback;
- callback exception cleanup.

### 8.4 API tests

Use existing FastAPI test infrastructure:

- manual/admin route context;
- user-triggered route context;
- request ID propagation;
- missing request ID handling.

No database required if route dependencies are mocked.

### 8.5 Concurrency tests

Use `asyncio.gather()`:

- two different context values;
- one retrying request;
- one immediate request;
- verify no attribution leakage.

### 8.6 Existing regression tests

Run:

- `tests/test_football_api_client_diagnostics.py`;
- `tests/test_phase7_observability.py`;
- `tests/test_scheduler_runtime.py`;
- `tests/test_cache_hardening.py`.

No PostgreSQL test is required for Phase 1.

## 9. Isolated Test Environment Assessment

### 9.1 Current state

The isolated test container exists, but the current process environment is not
configured:

- `APP_ENV=UNSET`;
- `DATABASE_URL=UNSET`;
- `TRANSFER_AUDIT_TEST_DATABASE_URL=UNSET`;
- `INJURY_AUD02_TEST_DATABASE_URL=UNSET`;
- `REDIS_URL=UNSET`.

The test guard cannot be satisfied.

### 9.2 Phase 1 test suitability

Phase 1 unit and controlled HTTP tests do not require PostgreSQL.

They can run with:

- mocks;
- controlled `httpx.AsyncClient`;
- existing pytest collection.

The repository's global `isolated_test_guard.py` still requires explicit
environment values before collection. Therefore, the test runner cannot
currently execute even mock-only tests unless the guard is supplied with
approved test values.

This is a test-environment blocker for actual test execution, not a source
design blocker.

## 10. Regression Risk Assessment

| Risk | Likelihood | Impact | Mitigation |
|---|---|---|---|
| Public response contract changes | Low | High | Keep public methods unchanged |
| Retry behavior changes | Low | High | No retry loop modification |
| Context leakage | Medium | High | `ContextVar` + reset tests |
| Missing context raises | Low | High | fail-open UNATTRIBUTED |
| API route behavior changes | Medium | Medium | context wrapper only |
| Scheduler timing changes | Low | High | no interval/lock changes |
| Cache behavior changes | Low | High | no cache code change |
| Metrics changes | Low | Medium | Phase 1 does not add metrics |
| Credential exposure | Low | High | context contains no secrets |
| High-cardinality labels | Low | Medium | no metric labels in Phase 1 |

## 11. Phase 1 Acceptance Criteria

Phase 1 is acceptable only when:

1. every outbound Provider request can read explicit origin context;
2. missing context is represented as `UNATTRIBUTED`;
3. concurrent tasks cannot contaminate attribution;
4. retries retain the original logical operation and origin;
5. context resets after success or exception;
6. existing public client methods retain response contracts;
7. no Provider request is added;
8. no retry count/delay changes;
9. no cache/scheduler behavior changes;
10. no credential or sensitive parameter enters context;
11. existing diagnostic tests remain passing;
12. isolated mock-only tests can execute after guard configuration.

## 12. Implementation Dependencies

Before implementation approval:

1. approve this Phase 1 readiness report;
2. approve exact file-level scope;
3. approve context field names and trigger vocabulary;
4. verify isolated test guard configuration;
5. preserve current staged/unstaged work;
6. confirm no Provider quota parsing is included.

No migration or database change is required for Phase 1.

## 13. Remaining Blockers

1. Isolated test guard environment is unavailable.
2. Current request volume is unknown.
3. Provider quota remains `UNKNOWN`.
4. No real PostgreSQL test is required for Phase 1, but the global guard
   currently prevents test collection without environment values.
5. The exact API route context entry points require a separate implementation
   review to avoid modifying unrelated route behavior.

No blocker prevents a source-only Phase 1 design, but test execution remains
blocked.

## 14. Explicit Approval Request

Explicit project-owner approval is requested for:

- Phase 1 `ContextVar` attribution implementation;
- the file inventory in this report;
- the trigger vocabulary;
- the `UNATTRIBUTED` behavior;
- the test scope.

No implementation is authorized by this report.

The next phase must remain separately approved.
