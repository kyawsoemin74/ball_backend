# Admin Usage API — Minimal Fix Implementation Plan

**Project:** Fover Backend
**Scope:** Two verified defect fixes only
**Status:** Plan preparation only

## A. Executive Summary

Two defects require minimal implementation changes:

1. **Date-range HTTP status mismatch**
   - Over-limit aggregate/detail ranges currently raise a generic `ValueError`.
   - `app/api/admin_usage.py` converts every such `ValueError` into HTTP 400.
   - The approved contract requires HTTP 422 for over-limit ranges.
   - Inverted ranges remain HTTP 400.
   - Malformed date values remain FastAPI/Pydantic HTTP 422.

2. **Attempt-detail quota status mapping**
   - `ProviderUsageReportRepository.get_details()` already selects
     `quota_measurement_status AS quota_status`.
   - `ProviderUsageReportService.get_details()` ignores that value and
     hardcodes `quota_status="UNKNOWN"`.
   - The fix is to map the repository value into the response and allow both
     existing persisted values: `UNKNOWN` and `VERIFIED`.

No migration or database data change is expected.

## B. Verified Root Causes

### Defect A — Date range HTTP status

**Current source**

- `app/services/provider_usage_report_service.py`
  - `ProviderUsageReportService.validate_dates()`
- `app/api/admin_usage.py`
  - `_invalid_range()`
  - all five route handlers catch `ValueError`.

**Current behavior**

`validate_dates()` produces two semantically different failures using the
same generic `ValueError` type:

```text
start_date must be on or before end_date
date range cannot exceed 366 days
date range cannot exceed 31 days
```

Every route catches `ValueError` and calls `_invalid_range()`, which always
returns:

```text
HTTP 400
```

**Why this violates the approved contract**

The implementation plan explicitly defines:

- inverted range: HTTP 400;
- aggregate range over 366 days: HTTP 422;
- origin/detail range over 31 days: HTTP 422;
- malformed date input: HTTP 422;
- limit and offset failures: HTTP 422.

The current generic mapping makes semantic over-limit ranges return HTTP 400
on all five endpoints.

**Evidence**

The live audit observed HTTP 400 for long ranges on all five routes and
documented this in
`docs/ADMIN_USAGE_API_INTEGRATION_AUDIT_REPORT.md`.

### Defect B — Quota status mapping

**Current source**

- `app/models/provider_request_event.py`
  - `quota_measurement_status` has a check constraint:
    `IN ('VERIFIED', 'UNKNOWN')`.
- `app/repositories/provider_usage_report_repository.py`
  - `get_details()` selects
    `quota_measurement_status AS quota_status`.
- `app/services/provider_usage_report_service.py`
  - `get_details()` creates `ProviderUsageAttemptDetail` and sets
    `quota_status="UNKNOWN"` directly.
- `app/schemas/provider_usage.py`
  - `ProviderUsageAttemptDetail.quota_status` is currently
    `Literal["UNKNOWN"]`.

**Current behavior**

The repository returns a database value, but the service discards it and
always emits `UNKNOWN`.

**Why this violates the approved contract**

The current model supports both `VERIFIED` and `UNKNOWN`. A stored
`VERIFIED` value must remain `VERIFIED`; hardcoding is loss of persisted
data and the audit identified it as a defect.

The fix does not infer or calculate quota. It only maps an already-persisted
schema value.

## C. Minimal Change Specification

### Defect A — Minimal change

**Files expected to change**

- `app/services/provider_usage_report_service.py`
- `app/api/admin_usage.py`
- `tests/test_provider_usage_report_service.py`
- `tests/test_admin_usage_api.py`

**Functions expected to change**

1. `ProviderUsageReportService.validate_dates()`
2. `_invalid_range()` or the route-level exception mapping

**Recommended minimal behavior**

- Keep current range calculations and limits unchanged.
- Preserve reversed-range detection as HTTP 400.
- Introduce a small specific exception only for date range-limit exceeded,
  or provide a typed result/exception code that distinguishes:
  - reversed range;
  - over-limit range.
- Catch the over-limit exception in `app/api/admin_usage.py` and return HTTP
  422.
- Keep malformed date handling in FastAPI/Pydantic as HTTP 422.
- Preserve endpoint response structures and UTC calculations.

The exact exception name is not part of the public API and may be selected
with the smallest existing convention.

**Explicitly unchanged**

- 366-day aggregate limit;
- 31-day origins/details limit;
- UTC boundaries;
- endpoint paths;
- Pydantic date parsing;
- response JSON structure;
- existing 401/403 behavior;
- limit/offset validation.

### Defect B — Minimal change

**Files expected to change**

- `app/schemas/provider_usage.py`
- `app/services/provider_usage_report_service.py`
- `tests/test_provider_usage_report_service.py`
- `tests/test_provider_usage_report_repository.py`
- `tests/test_provider_usage_report_postgresql.py`
- `tests/test_admin_usage_api.py` only if detail response cases are added.

**Repository expected to change**

No repository SQL change is required. It already selects:

```text
quota_measurement_status AS quota_status
```

**Functions/fields expected to change**

1. `ProviderUsageAttemptDetail.quota_status`
   - change from `Literal["UNKNOWN"]`
   - to `Literal["UNKNOWN", "VERIFIED"]`.
2. `ProviderUsageReportService.get_details()`
   - replace `quota_status="UNKNOWN"`
   - with `quota_status=row["quota_status"]`.

No fallback should replace a valid persisted value.

**Explicitly unchanged**

- repository SQL;
- event model;
- database check constraint;
- no credit or numeric quota fields;
- no quota calculation;
- no quota snapshots;
- no database migration.

## D. Test Plan

### Defect A tests

1. Summary:
   - 366-day inclusive range returns 200;
   - 367-day range returns 422;
2. Daily:
   - boundary and over-limit behavior;
3. Endpoints:
   - boundary and over-limit behavior;
4. Origins:
   - 31-day inclusive range returns 200;
   - 32-day range returns 422;
5. Details:
   - 31-day inclusive range returns 200;
   - 32-day range returns 422;
6. Reversed range remains HTTP 400.
7. Invalid date strings remain HTTP 422.
8. Existing valid range/empty-range behavior remains HTTP 200.

### Defect B tests

1. Service unit test:
   - repository row `quota_status="UNKNOWN"` maps exactly;
   - repository row `quota_status="VERIFIED"` maps exactly.
2. Schema test:
   - both literals validate;
   - unsupported values fail validation.
3. Repository test:
   - detail query returns `quota_status` from
     `quota_measurement_status`;
   - no sensitive parameter columns are selected.
4. PostgreSQL test:
   - insert one controlled `UNKNOWN` event;
   - insert one controlled `VERIFIED` event;
   - verify detail repository/service values.
5. API test:
   - detail response contains the stored values and no quota numbers.

No test may estimate credits or modify real application records.

## E. Regression Commands

Load `.env.test` into the test process and preserve `isolated_test_guard.py`.

Use normal pytest commands:

```text
pytest tests/test_provider_usage_report_service.py tests/test_admin_usage_api.py -q
pytest tests/test_provider_usage_report_repository.py -q
pytest tests/test_provider_usage_report_postgresql.py -q
pytest tests/test_admin_usage_api.py tests/test_provider_usage_report_service.py tests/test_provider_usage_report_repository.py tests/test_provider_usage_report_postgresql.py -q
pytest tests/test_provider_usage_daily.py tests/test_provider_usage_daily_postgresql.py tests/test_scheduler_runtime.py -q
pytest tests/test_football_api_client_diagnostics.py tests/test_provider_request_event_postgresql.py -q
```

No `-c /dev/null` command should be used for guarded verification.

PostgreSQL test database identity must remain
`fover_transfer_audit_test`. Test cleanup must be scoped to test-owned UUIDs
and dates.

## F. Database and Migration Impact

- No schema change.
- No migration.
- No database write is required for implementation itself.
- Tests may insert and clean controlled isolated PostgreSQL records only.
- No production database write.
- No operational Redis change.
- No Phase 4 daily aggregation change.

## G. Rollback Strategy

Rollback should remove only:

1. the specific date-range exception/status mapping change;
2. the detail schema Literal expansion;
3. the detail service quota mapping change;
4. focused test additions.

Restore no existing provider event, migration, daily row, or scheduler state.

## H. Acceptance Criteria

Defect A passes when:

- all five endpoints return 422 for over-limit ranges;
- 366-day aggregate boundaries return 200;
- 31-day origin/detail boundaries return 200;
- reversed ranges remain 400;
- malformed dates remain 422;
- valid and empty ranges remain 200.

Defect B passes when:

- stored `UNKNOWN` returns `UNKNOWN`;
- stored `VERIFIED` returns `VERIFIED`;
- no persisted value is silently replaced;
- no numeric/quota/credit fields are added;
- existing detail response structure remains unchanged.

All existing relevant regressions must pass or be explicitly reported.

## I. Out-of-Scope Items

Not included:

- provider quota extraction;
- provider quota snapshots;
- API credit estimation;
- alerts;
- dashboard/UI;
- Phase 4 aggregation changes;
- provider request tracking changes;
- scheduler changes;
- migration creation;
- index creation;
- authentication redesign;
- pagination redesign;
- unrelated API refactoring.
