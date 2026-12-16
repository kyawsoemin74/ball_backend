# Admin Usage API — Implementation Report

**Implementation date:** 2026-12-16
**Phase:** 5 / Step 1
**Scope:** Read-only Admin Usage API

## 1. Implementation Summary

The approved Admin Usage API has been implemented.

Added endpoints:

- `GET /api/admin/provider-usage/summary`
- `GET /api/admin/provider-usage/daily`
- `GET /api/admin/provider-usage/endpoints`
- `GET /api/admin/provider-usage/origins`
- `GET /api/admin/provider-usage/details`

The implementation follows the approved reporting data sources:

- `provider_usage_daily` for summary, daily, and endpoint reporting;
- `provider_request_events` for origin, scheduler-job, and attempt-detail
  reporting.

No migration, quota extraction, alert, UI, scheduler, or tracking change was
implemented.

## 2. Files Created and Modified

### Created

- `app/api/admin_usage.py`
- `app/schemas/provider_usage.py`
- `app/services/provider_usage_report_service.py`
- `app/repositories/provider_usage_report_repository.py`
- `tests/test_admin_usage_api.py`
- `tests/test_provider_usage_report_service.py`
- `tests/test_provider_usage_report_repository.py`
- `tests/test_provider_usage_report_postgresql.py`

### Modified

- `app/main.py`
  - imported and registered `admin_usage_router`;
  - registered it at `/api/admin/provider-usage`.
- `.gitignore`
  - ignored `.env.test`;
  - added explicit allowlist entries for the new test files.

### Reused without modification

- `app/core/security.py`;
- `app/api/deps.py`;
- `app/db/__init__.py`;
- `app/models/provider_request_event.py`;
- `app/models/provider_usage_daily.py`;
- `provider_usage_daily` repository/service;
- `provider_request_event` repository;
- `isolated_test_guard.py`;
- `pytest.ini`.

## 3. Implemented API Endpoints

### Usage summary

`GET /api/admin/provider-usage/summary`

Uses `provider_usage_daily` and returns total attempts, successes, failures,
retries, unknown-quota attempt count, duration sum/max, and UTC range fields.

### Daily usage

`GET /api/admin/provider-usage/daily`

Uses `provider_usage_daily` and returns grouped UTC-date totals.

### Endpoint breakdown

`GET /api/admin/provider-usage/endpoints`

Uses `provider_usage_daily`, groups by endpoint, and supports offset/limit
pagination.

### Origin and scheduler breakdown

`GET /api/admin/provider-usage/origins`

Uses `provider_request_events` and groups by origin module, origin function,
trigger type, and scheduler job.

### Attempt details

`GET /api/admin/provider-usage/details`

Uses `provider_request_events`, applies a bounded UTC timestamp range, and
returns allowlisted attempt fields with stable ordering and pagination.

## 4. Authentication and Authorization

Every endpoint uses `Depends(get_current_active_admin)` directly.

Verified behavior:

- unauthenticated request: HTTP 401;
- valid non-admin request: HTTP 403;
- valid admin request: HTTP 200.

No second authentication mechanism or role hierarchy was introduced.

## 5. Data Sources Used

| Reporting surface | Source |
|---|---|
| Summary | `provider_usage_daily` |
| Daily | `provider_usage_daily` |
| Endpoint | `provider_usage_daily` |
| Origin/scheduler | `provider_request_events` |
| Attempt details | `provider_request_events` |

No route performs application-side aggregation over ledger records.

## 6. Service and Repository Responsibilities

`ProviderUsageReportService`:

- validates date ranges;
- applies UTC and range limits;
- validates provider, trigger, outcome, and bounded string filters;
- validates pagination;
- delegates to the repository;
- maps database rows to Pydantic responses.

`ProviderUsageReportRepository`:

- builds bounded SQL queries;
- uses database-side aggregation;
- applies UTC timestamp/date boundaries;
- excludes sensitive fields from detail selects;
- counts and paginates origin/detail records;
- uses stable ordering.

API routes remain thin and contain no SQL.

## 7. Date Filtering and Pagination

Implemented:

- aggregate range limit: 366 calendar days;
- origin/detail range limit: 31 calendar days;
- default limit: 50;
- maximum limit: 200;
- offset must be non-negative;
- UTC daily date comparisons use `usage_date`;
- event timestamp comparisons use `[start midnight UTC, end+1 day midnight UTC)`;
- details ordered by `started_at DESC, attempt_id DESC`.

Inverted ranges return HTTP 400.

Malformed date/filter values follow FastAPI/Pydantic HTTP 422 behavior.

## 8. Sensitive Data Protection

The attempt-detail query does not select or expose:

- `normalized_parameters`;
- `parameter_fingerprint`;
- `correlation_id`;
- `request_id`;
- `retry_after`;
- provider quota values;
- credentials or headers.

The response retains:

- attempt and logical-operation IDs;
- retry relationship;
- provider/method/endpoint;
- timestamp/outcome/failure/status fields;
- origin and scheduler attribution;
- `quota_status="UNKNOWN"`.

No API key or secret was added to source or report output.

## 9. Tests Executed with Exact Commands

### Admin Usage unit/API tests

Command:

```text
pytest tests/test_provider_usage_report_service.py tests/test_provider_usage_report_repository.py tests/test_admin_usage_api.py -q
```

Result:

- `10 passed`;
- `0 failed`;
- `12 Pydantic/FastAPI warnings`.

### Isolated PostgreSQL Admin Usage test

Command:

```text
pytest tests/test_provider_usage_report_postgresql.py -q
```

Result:

- `1 passed`;
- `0 failed`;
- database: isolated `fover_transfer_audit_test`.

The test used test-owned events and cleaned only its own attempt IDs and
daily date. It verified identity, summary, daily, endpoint, origin, detail,
idempotent recomputation, and sensitive-column exclusion.

### Phase 4 and Scheduler regressions

Command:

```text
pytest tests/test_provider_usage_daily.py tests/test_provider_usage_daily_postgresql.py tests/test_scheduler_runtime.py -q
```

Result:

- `20 passed`;
- `0 failed`;
- `0 skipped`;
- `3 Pydantic deprecation warnings`.

### Existing API Usage regressions

Command:

```text
pytest tests/test_football_api_client_diagnostics.py tests/test_provider_request_event_postgresql.py -q
```

Result:

- `32 passed`;
- `0 failed`;
- `0 skipped`;
- `3 Pydantic deprecation warnings`.

### Route inventory

Five routes were confirmed:

- `/api/admin/provider-usage/summary`;
- `/api/admin/provider-usage/daily`;
- `/api/admin/provider-usage/endpoints`;
- `/api/admin/provider-usage/origins`;
- `/api/admin/provider-usage/details`.

## 10. Exact Test Results and Skipped Tests

- Admin Usage unit/API: 10 passed.
- Isolated PostgreSQL Admin Usage: 1 passed.
- Phase 4/scheduler: 20 passed.
- Existing API Usage: 32 passed.
- No focused test was skipped.

No production runtime test was run.

## 11. PostgreSQL Integration Evidence

The isolated PostgreSQL test passed against:

- database `fover_transfer_audit_test`;
- owner/role `fover_transfer_audit_test`;
- isolated loopback test host/port;
- existing Phase 4 migration revision.

Verified real-PostgreSQL behavior:

- summary totals;
- retry and success/failure counts;
- repeated recomputation;
- daily grouping;
- endpoint grouping;
- origin grouping;
- attempt detail reads;
- no returned sensitive fields.

## 12. Regression Results

Phase 4 and existing API Usage tests passed unchanged.

No provider tracking, aggregation, scheduler interval, or LIVE sync behavior
was modified.

## 13. Alembic Migration Status

No migration was created or applied.

Current isolated test migration revision remained:

```text
20261215_provider_usage_daily
```

No operational `fover_db` migration occurred.

## 14. Git Working-Tree Status

Before and during implementation the worktree contained unrelated existing
changes.

New scoped implementation files are untracked/modified as listed in this
report.

No commit or push was created.

No unrelated existing change was reverted or overwritten.

## 15. Remaining Limitations

- Production runtime verification was not performed.
- Offset pagination may become inefficient for deep result pages.
- Scheduler-job filtering may benefit from a future index only if measured
  query plans demonstrate insufficient performance.
- No provider quota or credit values are calculated or exposed.
- No API-Football request was made.

## 16. Final Verdict

**PASS**
