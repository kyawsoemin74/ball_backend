# Admin Usage API — Integration Audit Report

**Audit date:** 2026-12-16
**Scope:** Admin Usage API and direct reporting dependencies
**Database:** isolated `fover_transfer_audit_test`
**Final evidence source:** source inspection, mock/unit tests, isolated PostgreSQL,
and FastAPI `TestClient` runtime with an isolated database session

## 1. Executive Summary

The five Admin Usage routes and their direct service/repository path are
implemented and match the actual data sources.

Verified:

- all five GET routes are registered;
- admin authorization is enforced by the existing `get_current_active_admin`
  dependency;
- summary/daily/endpoints use `provider_usage_daily`;
- origins/details use `provider_request_events`;
- direct SQL and API totals matched in a controlled isolated dataset;
- retries, successes, failures, UTC dates, pagination, and missing attribution
  were preserved;
- controlled test records were cleaned;
- no migration or operational database/Redis change occurred.

One approved-contract defect was demonstrated:

- semantic date-range maximum violations return HTTP 400;
- the implementation plan specifies HTTP 422 for ranges exceeding 366 or
  31 days.

One additional conservative implementation concern was identified:

- detail rows receive `quota_status="UNKNOWN"` because the service hardcodes
  that value instead of mapping the repository's `quota_status` result.

Current live data remains unknown-quota-only, so this concern is not triggered
by the current dataset, but it is a future data-fidelity risk if verified quota
status is introduced.

## 2. Audit Scope

The audit covered:

- `app/api/admin_usage.py`;
- `app/schemas/provider_usage.py`;
- `app/services/provider_usage_report_service.py`;
- `app/repositories/provider_usage_report_repository.py`;
- `app/main.py`;
- `app/core/security.py`;
- `ProviderUsageDaily`;
- `ProviderRequestEvent`;
- Admin Usage unit/API tests;
- Phase 4 and API Usage regression tests;
- isolated PostgreSQL data and FastAPI `TestClient` behavior.

No source changes or migration operations were performed.

## 3. Source Code Findings

### 3.1 Route architecture

The routes are thin. They:

- declare GET paths;
- accept FastAPI query parameters;
- call `ProviderUsageReportService`;
- return Pydantic response models;
- use `get_current_active_admin`.

They contain no SQL or Phase 4 recomputation logic.

### 3.2 Service architecture

`ProviderUsageReportService`:

- validates date ranges;
- validates provider, trigger, outcome, endpoint, origin, and paging values;
- delegates to the repository;
- maps database rows into Pydantic models;
- sets UTC in response models.

### 3.3 Repository architecture

`ProviderUsageReportRepository`:

- reads `provider_usage_daily` for summary/daily/endpoints;
- reads `provider_request_events` for origins/details;
- uses SQL aggregation and bounded UTC timestamp filters;
- does not select raw JSONB parameters or parameter fingerprints;
- orders details by `started_at DESC, attempt_id DESC`.

## 4. Five Endpoint Inventory

| Path | Method | Data source | Authentication |
|---|---|---|---|
| `/api/admin/provider-usage/summary` | GET | `provider_usage_daily` | `get_current_active_admin` |
| `/api/admin/provider-usage/daily` | GET | `provider_usage_daily` | `get_current_active_admin` |
| `/api/admin/provider-usage/endpoints` | GET | `provider_usage_daily` | `get_current_active_admin` |
| `/api/admin/provider-usage/origins` | GET | `provider_request_events` | `get_current_active_admin` |
| `/api/admin/provider-usage/details` | GET | `provider_request_events` | `get_current_active_admin` |

All five routes were present in the runtime route inventory.

## 5. Endpoint-by-Endpoint Functional Results

### Summary

Live isolated result:

- HTTP 200;
- direct SQL attempt count matched API attempt count;
- success/failure/retry counts matched;
- unknown quota count matched;
- UTC and end-date values matched.

### Daily

Live isolated result:

- HTTP 200;
- one row for `2098-01-01`;
- one row for `2098-01-02`;
- direct event-derived UTC totals matched.

### Endpoints

Live isolated result:

- HTTP 200;
- `/fixtures`, `/injuries`, and `/events` were returned;
- total and endpoint counts matched direct SQL.

### Origins

Live isolated result:

- HTTP 200;
- scheduler, fixture, and `UNATTRIBUTED` origins were returned;
- retry/success/failure totals matched direct SQL.

### Details

Live isolated result:

- HTTP 200;
- five detail rows for the controlled range;
- first and second pages of size 1 both returned one item;
- total remained 4 for a date containing four events;
- sorting was consistent;
- no parameter fingerprint or normalized parameter was returned.

## 6. Database Data Integrity Comparison

Controlled dataset:

- five event rows;
- one retry attempt;
- two successful attempts;
- three failed attempts;
- endpoints `/fixtures`, `/injuries`, `/events`;
- origins scheduler, fixture, and `UNATTRIBUTED`;
- scheduler jobs sync-live, refresh-injuries, and refresh-events.

Direct SQL summary:

```text
attempt_count = 5
success_count = 2
failure_count = 3
retry_count = 2
```

API summary:

```text
attempt_count = 5
success_count = 2
failure_count = 3
retry_count = 2
```

Direct and API endpoint totals matched:

| Endpoint | Attempts | Success | Failure | Retry |
|---|---:|---:|---:|---:|
| `/fixtures` | 2 | 1 | 1 | 1 |
| `/injuries` | 2 | 1 | 1 | 1 |
| `/events` | 1 | 0 | 1 | 0 |

Direct and API origin totals matched, including `UNATTRIBUTED`.

Daily direct SQL:

| UTC date | Attempts | Success | Failure | Retry |
|---|---:|---:|---:|---:|
| 2098-01-01 | 4 | 2 | 2 | 1 |
| 2098-01-02 | 1 | 0 | 1 | 1 |

The API daily response matched both rows.

## 7. Counting Semantics

Verified:

- each event row is one actual HTTP attempt;
- `attempt_number > 1` defines retries;
- `HTTP_SUCCESS` is success;
- all other existing outcomes are failure;
- logical operation IDs do not increment attempt totals;
- cache hits are not inserted into the event ledger and were not counted.

No credits or quota estimates were returned.

## 8. UTC Boundary Results

Controlled timestamps included:

- `2098-01-01 23:59:30 UTC`;
- `2098-01-02 00:00:30 UTC`.

Direct SQL and API daily totals assigned:

- pre-midnight event to `2098-01-01`;
- post-midnight retry event to `2098-01-02`.

Detail range filtering uses:

```text
started_at >= start_date midnight UTC
started_at < end_date + 1 day midnight UTC
```

No off-by-one UTC issue was found.

## 9. Pagination Results

Verified in the live TestClient:

- default date filtering and limit/offset are accepted;
- page 1 of details returned one row;
- page 2 returned one row;
- total remained stable;
- detail ordering is `started_at DESC, attempt_id DESC`;
- limit 201 was rejected by FastAPI with HTTP 422;
- negative or oversized limits are constrained by source validation.

Offset pagination is stable for a static dataset. Concurrent inserts can
still shift offset pages, as is standard for offset pagination.

## 10. Authorization and Security Results

Runtime checks:

| Check | Result |
|---|---|
| Unauthenticated summary | 401 |
| Unauthenticated daily/endpoints/origins/details | 401 |
| Non-admin summary/daily/endpoints/origins/details | 403 |
| Admin all five | 200 |
| Inverted date range | 400 |
| Limit 201 | 422 |
| Empty range | 200, zero summary |

No API key, authorization header, password, token, JSONB parameter, or
parameter fingerprint was returned.

The detail response includes attempt and logical-operation UUIDs, which the
approved design allows for authorized administrators.

## 11. Read-only and Operational Safety Results

Source inspection confirmed:

- all routes use GET;
- no route performs insert/update/delete;
- no route calls API-Football;
- no route invokes aggregation or scheduler methods;
- no migration is invoked.

The controlled dataset was created and cleaned in the isolated audit
database.

Cleanup confirmation:

- audit 2097 event rows: `0`;
- audit 2098 event rows: `0`;
- audit 2097 daily rows: `0`;
- audit 2098 daily rows: `0`.

No operational database or Redis data was changed.

## 12. Regression Test Results

### Admin Usage suites

Command:

```text
pytest tests/test_admin_usage_api.py tests/test_provider_usage_report_service.py tests/test_provider_usage_report_repository.py tests/test_provider_usage_report_postgresql.py -q
```

Actual:

- `11 passed`;
- `0 failed`;
- `12 Pydantic/FastAPI warnings`.

### Phase 4 and Scheduler

Command:

```text
pytest tests/test_provider_usage_daily.py tests/test_provider_usage_daily_postgresql.py tests/test_scheduler_runtime.py -q
```

Actual:

- `20 passed`;
- `0 failed`;
- `0 skipped`.

### API Usage regressions

Command:

```text
pytest tests/test_football_api_client_diagnostics.py tests/test_provider_request_event_postgresql.py -q
```

Actual:

- `32 passed`;
- `0 failed`;
- `0 skipped`.

## 13. Actual SQL Evidence

Summary SQL:

```sql
SELECT
    COALESCE(SUM(attempt_count), 0),
    COALESCE(SUM(success_count), 0),
    COALESCE(SUM(failure_count), 0),
    COALESCE(SUM(retry_count), 0)
FROM provider_usage_daily
WHERE usage_date >= :start_date
  AND usage_date <= :end_date;
```

Event detail SQL filters:

```sql
WHERE started_at >= :start_at
  AND started_at < :end_at
ORDER BY started_at DESC, attempt_id DESC
LIMIT :limit OFFSET :offset;
```

Origin SQL grouped by:

```sql
origin_module,
origin_function,
trigger_type,
scheduler_job;
```

No sensitive JSONB or fingerprint column was selected in detail queries.

## 14. Issues Found

### Issue 1 — Semantic range-limit status mismatch

Files:

- `app/services/provider_usage_report_service.py`;
- `app/api/admin_usage.py`.

Evidence:

- summary/daily/endpoints exceeded range: HTTP 400;
- origins/details exceeded range: HTTP 400;
- HTTP 422 was required for range-limit violations in the approved
  implementation plan.

Impact:

- The API contract violates the documented error behavior.
- Clients may distinguish validation status differently.

Recommended smallest fix:

- in the router/service boundary, return HTTP 422 for
  `date range cannot exceed 366/31 days`;
- preserve HTTP 400 for inverted ranges.

### Issue 2 — Detail quota status mapping

Files:

- `app/services/provider_usage_report_service.py`;
- `app/repositories/provider_usage_report_repository.py`.

Evidence:

- repository selects `quota_measurement_status AS quota_status`;
- service ignores it and sets `quota_status="UNKNOWN"`.

Impact:

- current unknown-only data is accurate;
- a future verified status would be incorrectly reported as unknown;
- repository/service data mapping is not lossless.

Recommended smallest fix:

- map repository `quota_status` only when approved;
- preserve `UNKNOWN` if no verified status exists;
- do not expose numeric provider quota fields.

## 15. Limitations and Unverified Areas

- No live production runtime or production database was used.
- FastAPI `TestClient` was used with an isolated database session.
- No concurrent HTTP test repeated live requests against a live server.
- Direct advisory-lock concurrency was not re-run in this audit.
- Deep-offset pagination performance was not load-tested.
- Provider quota remains unknown in the current dataset.

## 16. Final Verdict

**FAIL**

Core integration, SQL totals, UTC behavior, pagination, authorization, security,
and regressions are substantially correct. However, the demonstrated
range-limit HTTP status mismatch with the approved implementation contract is
an integration defect, and detail quota-status mapping is not lossless.

The smallest safe next step is an implementation fix limited to semantic range
error codes and quota-status mapping, followed by rerunning the Admin Usage
suite and live route checks.
