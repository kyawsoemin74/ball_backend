# API Usage Tracking — Phase 1 Implementation Report

**Implementation date:** 2026-12-15
**Mode:** Phase 1 implementation
**Final verdict:** **COMPLETE WITH TEST LIMITATIONS**

## 1. Executive Summary

Phase 1 centralized request attribution was implemented.

The implementation adds:

- a task-local `ContextVar` attribution module;
- synchronous and asynchronous context managers;
- explicit `UNATTRIBUTED` fallback;
- nested context restoration;
- scheduler callback attribution;
- API route attribution;
- central `FootballAPIClient` attribution reads;
- focused mock-only tests.

The implementation does not add:

- PostgreSQL usage event storage;
- Alembic migration;
- Prometheus request metrics;
- quota parsing;
- daily aggregation;
- admin usage API;
- alerting;
- credit estimation.

No live Provider request was made. No database, migration, Redis, container,
environment, credential, staging, commit, or Git history operation was
performed.

The repository-wide pytest guard remains unavailable because required test
environment values and audit-role credentials are unset. The new mock-only
tests were executed directly with a fake in-memory settings module and
controlled HTTP responses.

## 2. Implemented Architecture

### 2.1 Central attribution module

Added:

```text
app/services/provider_request_context.py
```

The module provides:

- `ProviderRequestContext`;
- `provider_request_context()` synchronous context manager;
- `async_provider_request_context()` asynchronous context manager;
- `get_provider_request_context()`;
- `provider_request_context_for_scheduler()`;
- trigger constants;
- explicit `UNATTRIBUTED` context.

The context is immutable and task-local.

### 2.2 Context fields

The context stores:

- `origin_module`;
- `origin_function`;
- `trigger_type`;
- `scheduler_job`;
- `correlation_id`;
- `request_id`;
- `logical_operation_id`.

Aliases are provided:

- `origin` -> `origin_module`;
- `operation` -> `origin_function`.

Missing context resolves to:

```text
origin_module = UNATTRIBUTED
origin_function = UNATTRIBUTED
trigger_type = OTHER
logical_operation_id = generated UUID
```

### 2.3 Context lifecycle

Both context managers:

- set a `ContextVar`;
- use a token;
- reset the previous context in `finally`;
- support nested contexts;
- preserve async task isolation.

## 3. Attribution Context API

### 3.1 Synchronous usage

```python
with provider_request_context(
    origin_module="fixture",
    origin_function="sync_full_season",
    trigger_type="SCHEDULED",
):
    ...
```

### 3.2 Asynchronous usage

```python
async with async_provider_request_context(
    origin_module="league",
    origin_function="sync_all_leagues",
    trigger_type="MANUAL",
):
    ...
```

### 3.3 Scheduler decorator

```python
@provider_request_context_for_scheduler("refresh_events")
async def _refresh_events_job(...):
    ...
```

The decorator:

- sets `origin_module="scheduler"`;
- sets `origin_function` to the callback function name;
- sets `trigger_type="SCHEDULED"`;
- sets `scheduler_job` to the job ID;
- creates one logical operation ID;
- resets context after success or exception.

## 4. FootballAPIClient Integration

Modified:

```text
app/services/base/football_client.py
```

At the start of each actual attempt in:

- `FootballAPIClient.request()`;
- `FootballAPIClient.request_with_metadata()`.

The client calls:

```text
FootballAPIClient._get_request_attribution()
```

The helper reads `get_provider_request_context()`.

Existing behavior remains unchanged:

- public request contracts;
- authentication;
- timeout;
- retry count;
- retry delay;
- exception handling;
- response format;
- Provider request frequency.

No logging, metrics, database persistence, or quota parsing was added.

## 5. Origin Coverage Inventory

### 5.1 Scheduler origins

All 13 registered Provider-capable scheduler callbacks are decorated:

- `sync_squad_auto`;
- `finalize_due_matches`;
- `sync_live_matches`;
- `recover_league_identities`;
- `sync_daily_fixtures`;
- `repair_daily_matches`;
- `refresh_standings`;
- `refresh_odds`;
- `refresh_lineups`;
- `refresh_events`;
- `refresh_statistics`;
- `refresh_h2h`;
- `refresh_injuries`.

### 5.2 API origins

Router-level user-triggered context was added to:

- `app/api/matches.py`;
- `app/api/leagues.py`;
- `app/api/teams.py`;
- `app/api/v2/player_contracts.py`;
- `app/api/v2/matches.py`.

Router-level manual context was added to:

- `app/api/admin_leagues.py`;
- `app/api/admin_player_sync.py`.

Manual sync routes in `matches.py` and `leagues.py` receive nested manual
context in addition to the router-level user context.

### 5.3 Missing origin behavior

Direct `FootballAPIClient` calls without a context remain compatible and
resolve to explicit `UNATTRIBUTED`.

No incorrect module origin is inferred from a URL or call stack.

## 6. Retry and Async Concurrency Handling

### 6.1 Retry behavior

The existing retry loops were not changed.

Each attempt reads the current context. Retries within one public client call
therefore retain the same task-local context and logical operation ID.

### 6.2 Concurrent tasks

`ContextVar` is task-local.

Two concurrent tasks with different origin contexts remain isolated.

### 6.3 Exception cleanup

Context managers reset the previous token in `finally`.

An exception inside a nested context restores the parent context.

## 7. Tests Added

Focused tests were added to:

```text
tests/test_football_api_client_diagnostics.py
```

The test file is ignored by the current repository `.gitignore` and remains
untracked. It was not staged.

Added tests:

1. nested context restore and exception cleanup;
2. concurrent async context isolation;
3. scheduler decorator context;
4. known client attribution for payload and metadata methods;
5. missing attribution fail-open behavior;
6. retry attribution consistency.

The test file already contained two existing client regression tests:

- HTTP failure diagnostic;
- missing API key diagnostic.

## 8. Tests Executed

### 8.1 New mock-only tests

Direct test-function execution without the pytest guard:

```text
PHASE1_MOCK_TESTS_PASS=6
```

The tests used:

- controlled HTTP response objects;
- mocked `httpx.AsyncClient`;
- no live Provider request;
- no database;
- no Redis;
- no `.env` credential read.

### 8.2 Existing client regressions

Direct test-function execution:

```text
PHASE1_EXISTING_CLIENT_TESTS_PASS=2
```

The existing HTTP failure and missing API key diagnostic tests passed.

### 8.3 API route context

Direct dependency test:

```text
API_ROUTE_CONTEXT_TEST_PASS=1
```

It verified:

- route endpoint module/function;
- user-triggered type;
- request ID;
- context cleanup.

### 8.4 Static verification

Passed:

- `python -m compileall -q` for all Phase 1 source/test files;
- targeted `git diff --check`;
- `git diff --no-index --check` for the new context module and test file.

### 8.5 Pytest guard limitation

The repository-wide pytest guard could not be run because:

- `APP_ENV` is unset;
- `DATABASE_URL` is unset;
- audit database URLs are unset;
- Redis URL is unset;
- audit-role passwords are unavailable.

No guard bypass or weakening was attempted.

## 9. Backward Compatibility

Verified:

- `FootballAPIClient.request()` public payload contract remains unchanged;
- `FootballAPIClient.request_with_metadata()` public metadata contract remains
  unchanged;
- existing callers without attribution continue to work;
- missing context does not fail a Provider request;
- existing HTTP failure diagnostic behavior remains unchanged;
- existing missing API key behavior remains unchanged.

No retry count, timeout, authentication, cache, scheduler interval, or API
response contract was changed.

## 10. Regression Review

The complete Phase 1 diff was reviewed.

No unrelated business logic was changed.

No database or migration file was modified.

No Prometheus metric or quota parsing was added.

No Provider request frequency or retry policy was changed.

No scheduler registration, timing, or `max_instances` setting was changed.

No API response schema was changed.

## 11. Changed File Inventory

### New source file

- `app/services/provider_request_context.py`

### Modified source files

- `app/services/base/football_client.py`
- `app/services/scheduler.py`
- `app/api/deps.py`
- `app/api/matches.py`
- `app/api/leagues.py`
- `app/api/teams.py`
- `app/api/v2/player_contracts.py`
- `app/api/v2/matches.py`
- `app/api/admin_leagues.py`
- `app/api/admin_player_sync.py`

### Modified test file

- `tests/test_football_api_client_diagnostics.py`

The test file remains ignored/untracked by the current repository.

## 12. Remaining Limitations

1. Full pytest collection remains blocked by the repository-wide test guard.
2. PostgreSQL integration tests were not run.
3. Provider quota remains `UNKNOWN`.
4. No real Provider request was made.
5. Direct service calls without scheduler/API context resolve to
   `UNATTRIBUTED`.
6. A future phase must persist or expose attribution metadata; Phase 1 only
   establishes it.

## 13. Final Verdict

**COMPLETE WITH TEST LIMITATIONS**

Centralized ContextVar attribution is implemented and verified with:

- mock-only test execution;
- controlled HTTP responses;
- async concurrency tests;
- retry consistency;
- exception cleanup;
- API route dependency context;
- scheduler decorator context;
- existing client regression tests;
- compile and diff checks.

The repository-wide pytest guard could not be satisfied, but the guard was
not bypassed or weakened. The implementation is complete for Phase 1, with
test execution limited by the documented isolated environment blocker.
