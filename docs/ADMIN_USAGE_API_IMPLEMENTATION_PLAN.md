# Admin Usage API — Implementation Plan

**Project:** Fover Backend
**Phase:** 5 / Step 1
**Status:** Implementation plan only
**Implementation:** Not authorized

## 1. Files to Create

### API

- `app/api/admin_usage.py`
  - admin usage router;
  - GET summary/daily/endpoints/origins/details routes;
  - existing admin dependency;
  - no SQL.

### Schemas

- `app/schemas/provider_usage.py`
  - query and response Pydantic models;
  - pagination and usage item structures;
  - UTC date fields;
  - safe detail fields.

### Service

- `app/services/provider_usage_report_service.py`
  - date-range validation;
  - filter normalization;
  - pagination validation;
  - repository delegation;
  - response mapping.

### Repository

- `app/repositories/provider_usage_report_repository.py`
  - database-side summary/daily/endpoint queries;
  - event-ledger origin and detail queries;
  - bounded UTC timestamp ranges;
  - stable ordering and pagination.

### Tests

- `tests/test_admin_usage_api.py`
- `tests/test_provider_usage_report_repository.py`
- `tests/test_provider_usage_report_service.py`
- `tests/test_provider_usage_report_postgresql.py`

Where repository convention or `.gitignore` requires existing ignored test
files to be allowed, only the relevant test paths should be added to
`.gitignore`, without changing the test guard.

## 2. Files to Modify

- `app/main.py`
  - import `admin_usage_router`;
  - register it with `/api/admin/provider-usage`.

- `app/models/__init__.py`
  - no model registration change is expected unless the design introduces a
    response-only model.

- `.gitignore`
  - only if a planned test file is excluded by an existing broad test
    ignore pattern.

- No migration file.
- No existing provider request or Phase 4 aggregation file.
- No existing LIVE scheduler file.

## 3. Ordered Implementation Steps

1. Add Pydantic query/response schemas.
2. Add `ProviderUsageReportRepository`.
3. Add `ProviderUsageReportService`.
4. Add `app/api/admin_usage.py`.
5. Register the router in `app/main.py`.
6. Add unit tests for date/filter/pagination validation.
7. Add repository tests for SQL and source selection.
8. Add API tests for authentication and response redaction.
9. Add isolated PostgreSQL integration tests.
10. Run the isolated test suite through `isolated_test_guard.py`.
11. Review actual query plans only after isolated verification.

Do not add migrations or index changes in the initial implementation.

### 3.1 Phase boundaries and dependencies

The implementation shall be executed in dependency order:

1. **Contract types**
   - add schemas before repository/service/API code;
   - no database or migration change.
2. **Read repository**
   - implement read-only SQL after schemas exist;
   - no write methods.
3. **Reporting service**
   - depend on repository interfaces;
   - no SQL.
4. **FastAPI router**
   - depend on service methods;
   - register in `app/main.py`.
5. **Unit and API tests**
   - depend on router/service/repository code.
6. **Isolated PostgreSQL verification**
   - run only after normal guard passes;
   - no migration execution before identity verification.
7. **Final regression review**
   - run existing usage and admin API suites.

No phase may be skipped to avoid PostgreSQL or authentication verification.

### 3.2 Implemented-contract freeze

Before code starts, implementation will freeze:

- exact endpoint paths;
- exact Pydantic field names;
- 366-day aggregate range;
- 31-day detail and origin range;
- `limit=50`, `limit <= 200`;
- `offset >= 0`;
- UTC date-only inputs;
- 401/403 existing auth behavior;
- no returned quota or credit fields beyond `quota_status="UNKNOWN"`.

## 4. Repository Implementation Details

### Summary

- query `provider_usage_daily`;
- `SUM` attempts, successes, failures, retries, unknown quota, duration;
- `MAX(duration_ms_max)`;
- optional provider/endpoint/origin/trigger filters;
- exact UTC date range.

### Daily

- query `provider_usage_daily`;
- `GROUP BY usage_date`;
- optional provider/endpoint/origin/trigger filters;
- order by `usage_date ASC`.

### Endpoints

- query `provider_usage_daily`;
- `GROUP BY endpoint`;
- sum existing counters;
- order by attempt count descending and endpoint ascending;
- offset/limit.

### Origins

- query `provider_request_events`;
- `GROUP BY origin_module, origin_function, trigger_type, scheduler_job`;
- UTC bounded timestamp range;
- counts:
  - actual attempts: `COUNT(*)`;
  - retries: `attempt_number > 1`;
  - success: `outcome = 'HTTP_SUCCESS'`;
  - failure: `outcome <> 'HTTP_SUCCESS'`.
- offset/limit.

### Details

- select only approved columns;
- never select `normalized_parameters`;
- apply UTC `[start, end+1day)` bounds;
- apply optional filters;
- stable ordering;
- `LIMIT`/`OFFSET`;
- separate `COUNT(*)` for total.

## 5. Service Implementation Details

The service will:

- normalize date strings to UTC `date`;
- reject inverted ranges;
- enforce range size limits;
- validate outcome and trigger filters;
- cap limit at 200;
- reject negative offset;
- convert repository rows to Pydantic responses;
- set `timezone="UTC"`;
- preserve `UNKNOWN` quota status without exposing numeric quota fields.

The service must not aggregate event rows into summary or endpoint totals.

## 6. API Implementation Details

The router will:

- use existing `get_current_active_admin`;
- use `Depends(get_db)` for repository operations;
- define exact GET paths and response models;
- use FastAPI `Query()` validation;
- return HTTP 422 for Pydantic/FastAPI validation errors;
- return HTTP 400 for valid-shaped but semantically invalid date ranges;
- return no write response or cache mutation.

No API route will contain SQL or raw event serialization.

### 6.1 Error behavior

Use existing FastAPI/Pydantic conventions:

- missing or invalid bearer token: existing 401;
- authenticated non-admin: existing 403;
- malformed date or malformed filter format: HTTP 422;
- inverted date range: HTTP 400;
- aggregate range over 366 days: HTTP 422;
- origin/detail range over 31 days: HTTP 422;
- negative offset or limit outside `1..200`: HTTP 422;
- no matching rows: HTTP 200 with empty `items` and a zero/false summary.

The API shall not expose SQL exceptions or database identifiers in error
responses. It shall log exceptions without SQL parameters or credentials.

### 6.2 Paginated response consistency

Endpoint, origin, and detail responses shall use:

```json
{
  "timezone": "UTC",
  "start_date": "YYYY-MM-DD",
  "end_date": "YYYY-MM-DD",
  "total": 0,
  "limit": 50,
  "offset": 0,
  "items": []
}
```

Offset pagination remains the initial implementation. It is not a cursor
contract and shall not imply stable keyset semantics.

## 7. Unit Tests

Tests will cover:

- valid and inverted date ranges;
- maximum date range;
- UTC date normalization;
- limit and offset bounds;
- outcome validation;
- trigger validation;
- summary mapping;
- daily mapping;
- endpoint mapping;
- origin mapping;
- details mapping;
- quota status remains `UNKNOWN`;
- no sensitive fields in detail models.

## 8. API Integration Tests

Tests will cover:

- valid admin access returns 200;
- missing token returns 401;
- valid non-admin returns 403;
- invalid date range returns 400/422;
- oversized range returns 422;
- endpoint/origin/outcome filters produce expected results;
- empty result sets;
- detail pagination;
- response JSON excludes `normalized_parameters`;
- response JSON excludes credentials and quota values.

## 9. Admin Permission Tests

Reuse `get_current_active_admin` in tests:

- unauthenticated request;
- inactive admin;
- non-admin active user;
- active admin;
- 401/403 headers and existing response conventions.

Do not introduce a parallel role or scope system.

## 10. Repository and PostgreSQL Tests

Use `isolated_test_guard.py` and the dedicated transfer-audit database.

Tests will verify:

- daily summary counts reconcile;
- daily grouping totals reconcile;
- endpoint grouping totals reconcile;
- origin/function/scheduler grouping reconciles;
- detail counts match the event ledger;
- retry count uses `attempt_number > 1`;
- no logical operation is counted as an HTTP attempt;
- UTC midnight assignment;
- `UNATTRIBUTED` is preserved;
- unknown quota status remains unknown;
- offset/limit returns stable data;
- no raw parameters are selected.

The operational `fover_db` will not be used.

### 10.1 Test commands

The implementation shall use the normal project pytest configuration and
`isolated_test_guard.py`:

```text
pytest tests/test_provider_usage_report_service.py tests/test_provider_usage_report_repository.py -q
pytest tests/test_admin_usage_api.py -q
pytest tests/test_provider_usage_report_postgresql.py -q
pytest tests/test_provider_usage_daily.py tests/test_provider_usage_daily_postgresql.py -q
pytest tests/test_football_api_client_diagnostics.py tests/test_provider_request_event_postgresql.py -q
pytest tests/test_scheduler_runtime.py -q
```

These are read-or-isolated-test targets. The first two can use mock/unit
fixtures. API tests may use dependency overrides only for the existing
`get_current_active_admin` and `get_db` dependencies, not to disable the
isolated-test guard.

PostgreSQL tests must assert current database identity before writes.

### 10.2 Database cleanup

PostgreSQL tests shall clean only records inserted by the test using unique
attempt IDs, logical operation IDs, dates, or fixture UUIDs.

No global `TRUNCATE`, broad `DELETE`, database drop, or volume deletion is
allowed.

## 11. Isolated PostgreSQL Verification

Before implementation test execution:

- require `APP_ENV=test`;
- require approved primary/audit URLs;
- require Redis DB 15;
- require scheduler flags disabled;
- keep `TEST_DATABASE_URL` unset;
- collect and run tests only through normal pytest guard.

No migration is needed before initial verification because Phase 4 has already
created `provider_usage_daily`.

## 12. Scheduler and Regression Verification

No scheduler behavior will be changed.

After implementation:

- verify existing Phase 4 job remains registered once;
- verify existing LIVE sync jobs remain unchanged;
- run Phase 4 unit/PostgreSQL tests;
- run API Usage regressions;
- run admin authentication tests.

## 13. Acceptance Criteria

Implementation is ready only when:

1. all five endpoints are read-only and admin-only;
2. summary/daily/endpoint reads use `provider_usage_daily`;
3. origin/details reads use `provider_request_events`;
4. raw attempt counts are correct;
5. retries are separate;
6. UTC date ranges are bounded and correct;
7. `UNATTRIBUTED` is preserved;
8. no normalized parameters or credentials are returned;
9. pagination is bounded;
10. unauthorized access returns 401/403;
11. no migration is required;
12. isolated PostgreSQL tests pass;
13. existing Phase 4 and LIVE scheduling behavior remain unchanged;
14. no quota/credit estimate is exposed.

### 13.1 Phase acceptance gates

| Phase | Acceptance gate |
|---|---|
| Schemas | all endpoint fields compile and reject invalid ranges/filters |
| Repository | all reads use the approved source table and bounded UTC filters |
| Service | all data mapping is database-side and no route-level aggregation exists |
| Router | all routes are read-only and protected by `get_current_active_admin` |
| Unit/API tests | authorization, validation, pagination, and redaction pass |
| PostgreSQL tests | exact totals and UTC filtering pass in the isolated database |
| Regression | existing usage and scheduler suites pass or disclose exact skips |

## 14. Migration Plan

No migration is required for Step 1.

The existing Phase 4 migration and event-ledger indexes are sufficient for the
initial implementation when date ranges are bounded.

Revisit `scheduler_job` indexing only if measured isolated or production query
plans show a real need.

## 14.1 Rollback considerations

There is no database migration to roll back.

Source rollback should remove only:

- the new router registration;
- the new API router module;
- the new schemas;
- the new service/repository modules;
- the new tests.

No existing usage event, daily aggregate, migration revision, or scheduler
job is changed as part of implementation.

## 15. Out-of-Scope Items

Not included:

- provider quota extraction or snapshots;
- usage alerts;
- Flutter UI;
- new Prometheus metrics;
- cache hit reporting;
- credit estimation;
- provider request tracking changes;
- LIVE sync scheduling changes;
- new migrations unless later approved.
