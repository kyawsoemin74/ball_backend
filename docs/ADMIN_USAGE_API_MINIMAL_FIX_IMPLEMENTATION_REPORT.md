# Admin Usage API — Minimal Fix Implementation Report

**Implementation date:** 2026-12-16
**Scope:** Two approved defects only

## A. Executive Summary

Both approved defects were implemented.

### Defect A — Date range HTTP status

The service now distinguishes:

- reversed date ranges;
- date ranges exceeding the configured maximum.

The router maps:

- reversed ranges to HTTP 400;
- over-limit ranges to HTTP 422.

Malformed dates remain FastAPI/Pydantic HTTP 422 behavior.

### Defect B — Attempt detail quota status

The attempt detail schema now permits:

- `UNKNOWN`;
- `VERIFIED`.

The service now uses `row["quota_status"]` returned by the repository rather
than hardcoding `UNKNOWN`.

No migration or database schema change was made.

## B. Changed Files

### `app/services/provider_usage_report_service.py`

Changed:

- added `ReversedDateRangeError`;
- added `DateRangeLimitExceededError`;
- `validate_dates()` raises the specific exception for each semantic case;
- detail mapping uses repository `row["quota_status"]`.

### `app/api/admin_usage.py`

Changed:

- `_invalid_range()` distinguishes over-limit and reversed ranges;
- over-limit ranges return HTTP 422;
- reversed ranges return HTTP 400.

### `app/schemas/provider_usage.py`

Changed:

- `ProviderUsageAttemptDetail.quota_status` now allows
  `UNKNOWN` or `VERIFIED`.

### `tests/test_provider_usage_report_service.py`

Added/updated:

- over-limit exception tests;
- exact range boundary tests;
- `UNKNOWN` and `VERIFIED` detail mapping tests;
- unsupported quota status schema rejection test.

### `tests/test_admin_usage_api.py`

Added:

- HTTP 422 over-limit tests for all five routes;
- existing reversed-range HTTP 400 coverage retained.

### `tests/test_provider_usage_report_repository.py`

Updated:

- detail repository fixture to verify a repository-provided verified status
  is not altered.

### `tests/test_provider_usage_report_postgresql.py`

Added:

- isolated PostgreSQL test for stored `VERIFIED` detail mapping;
- existing isolated read test remains present.

No unrelated source file or migration was changed.

## C. Defect A Verification

Boundary behavior:

| Case | Expected | Result |
|---|---|---|
| Reversed range | 400 | Verified |
| Aggregate range 366 days | 200 | Verified |
| Aggregate range 367 days | 422 | Verified |
| Origins/detail range 31 days | 200 | Verified |
| Origins/detail range 32 days | 422 | Verified |
| Malformed date | 422 | Preserved by FastAPI/Pydantic |

Live and unit/API routing verified:

- summary over-limit: HTTP 422;
- daily over-limit: HTTP 422;
- endpoints over-limit: HTTP 422;
- origins over-limit: HTTP 422;
- details over-limit: HTTP 422.

## D. Defect B Verification

Model support:

- database check constraint permits `UNKNOWN` and `VERIFIED`;
- Pydantic schema now permits both values;
- unsupported persisted/schema values are rejected.

Verified mappings:

| Stored value | API value |
|---|---|
| `UNKNOWN` | `UNKNOWN` |
| `VERIFIED` | `VERIFIED` |

The repository SQL was not changed.

No numeric quota or credit field was added.

## E. Test Results

### Focused service, API, and repository suite

Command:

```text
pytest tests/test_provider_usage_report_service.py tests/test_admin_usage_api.py tests/test_provider_usage_report_repository.py -q
```

Result:

- `23 passed`;
- `0 failed`;
- Pydantic/FastAPI warnings only.

### Combined Admin Usage suite

Command:

```text
pytest tests/test_admin_usage_api.py tests/test_provider_usage_report_service.py tests/test_provider_usage_report_repository.py tests/test_provider_usage_report_postgresql.py -q
```

Result:

- `25 passed`;
- `0 failed`.

### Isolated PostgreSQL tests

Command:

```text
pytest tests/test_provider_usage_report_postgresql.py -q
```

Result:

- `2 passed`;
- `0 failed`;
- verified database cleanup.

### Phase 4 and Scheduler regression

Command:

```text
pytest tests/test_provider_usage_daily.py tests/test_provider_usage_daily_postgresql.py tests/test_scheduler_runtime.py -q
```

Result:

- `20 passed`;
- `0 failed`.

### API Usage regressions

Command:

```text
pytest tests/test_football_api_client_diagnostics.py tests/test_provider_request_event_postgresql.py -q
```

Result:

- `32 passed`;
- `0 failed`.

## F. Database and Migration Impact

- No migration created or applied.
- No schema changed.
- No database constraint changed.
- No production database write occurred.
- No operational Redis change occurred.
- Controlled isolated PostgreSQL test rows were cleaned.

## G. Safety Verification

- `.env.test` was loaded explicitly before guarded pytest execution.
- `isolated_test_guard.py` remained enabled.
- Primary and transfer audit databases were verified as isolated.
- No `fover_db` test write occurred.
- No Docker, API, Worker, Redis operational, or production service change
  occurred.

## H. Remaining Issues

- Existing Pydantic/FastAPI deprecation warnings remain unrelated to the two
  fixes.
- FastAPI currently exposes the deprecated
  `HTTP_422_UNPROCESSABLE_ENTITY` alias; it is used only to return the same
  HTTP 422 status.
- No live production runtime verification was performed.

## I. Final Verdict

**PASS**
