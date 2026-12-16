# Admin Usage API — Final Post-Implementation Integration Audit

**Audit date:** 2026-12-16
**Scope:** the two approved minimal fixes only
**Mode:** read-only audit

## A. Executive Summary

Both approved fixes are present in the current source and the relevant
regression suites pass.

Defect A:

- over-limit date ranges now use typed `DateRangeLimitExceededError`;
- the router returns HTTP 422 for over-limit ranges;
- reversed ranges use `ReversedDateRangeError` and return HTTP 400;
- malformed dates remain FastAPI/Pydantic HTTP 422;
- the 366-day and 31-day limits remain unchanged.

Defect B:

- repository details select persisted `quota_measurement_status`;
- service details map `row["quota_status"]` directly;
- response schema accepts `UNKNOWN` and `VERIFIED`;
- no hardcoded attempt-detail fallback remains.

The isolated test environment passed the guard and the controlled database
checks.

## B. Defect A Results

### Source inspection

Confirmed:

- `ProviderUsageReportService.validate_dates()` raises
  `ReversedDateRangeError` for reversed ranges;
- `validate_dates()` raises `DateRangeLimitExceededError` for range limits;
- `_invalid_range()` maps the over-limit exception to HTTP 422;
- reversed range maps to HTTP 400;
- all five routes catch `ValueError` and call `_invalid_range()`.

Existing limits remain:

- aggregate endpoints: 366 calendar days;
- origins/details: 31 calendar days.

### Live HTTP route behavior

Actual `TestClient` checks:

| Endpoint | Valid | Maximum/boundary | Over-limit | Reversed | Malformed |
|---|---:|---:|---:|---:|---:|
| Summary | 200 | 200 | 422 | 400 | 422 |
| Daily | 200 | 200 | 422 | 400 | 422 |
| Endpoints | 200 | 200 | 422 | 400 | 422 |
| Origins | 200 | 200 | 422 | 400 | 422 |
| Details | 200 | 200 | 422 | 400 | 422 |

The live valid/over/reversed/malformed checks passed for all five routes.

Direct arithmetic verification confirmed:

- `2025-01-01` through `2026-01-01` is accepted as 366 days;
- one more day is rejected as over 366;
- `2025-12-01` through `2025-12-31` is accepted as 31 days;
- `2025-12-01` through `2026-01-01` is rejected as over 31;
- reversed ranges raise `ReversedDateRangeError`.

### Remaining issue

The API uses `HTTP_422_UNPROCESSABLE_ENTITY`, which generates a deprecation
warning in the current FastAPI version. It returns HTTP 422 correctly.
Replacing it with `HTTP_422_UNPROCESSABLE_CONTENT` is optional cleanup and
is outside the two accepted defects.

## C. Defect B Results

### Data flow

`provider_request_events.quota_measurement_status`

→ repository selects:

```text
quota_measurement_status AS quota_status
```

→ service constructs `ProviderUsageAttemptDetail`

→ schema `Literal["UNKNOWN", "VERIFIED"]`

→ FastAPI detail response.

### Database constraint

The model and database constraint permit:

- `UNKNOWN`;
- `VERIFIED`.

### Isolated database/API verification

Controlled records were created and cleaned in
`fover_transfer_audit_test`.

The live detail API returned:

```text
UNKNOWN -> "UNKNOWN"
VERIFIED -> "VERIFIED"
```

No numeric quota or credit field was exposed.

The controlled audit rows were cleaned. Cleanup counts showed zero remaining
controlled endpoint records.

## D. Integration Results

### API contract

All five routes remain registered at:

- `/api/admin/provider-usage/summary`;
- `/api/admin/provider-usage/daily`;
- `/api/admin/provider-usage/endpoints`;
- `/api/admin/provider-usage/origins`;
- `/api/admin/provider-usage/details`.

Response structures and pagination remained unchanged.

### Authentication and authorization

Actual route checks:

- unauthenticated: HTTP 401;
- non-admin: HTTP 403;
- admin: HTTP 200.

### Data integrity

Existing source data was not modified.

Controlled query/API audit data was cleaned.

No record duplication or loss was detected in the relevant test results.

### UTC and pagination

The 366/31 range arithmetic remains inclusive by day count.

Event detail ranges remain:

```text
started_at >= start_date UTC midnight
started_at < end_date + 1 day UTC midnight
```

Detail sorting remains:

```text
started_at DESC, attempt_id DESC
```

### Security

No response exposed:

- API keys;
- credentials;
- tokens;
- normalized parameters;
- parameter fingerprints;
- provider quota numeric fields.

## E. Regression Results

| Suite | Previous Result | Current Result | Verdict |
|---|---|---|---|
| Admin Usage | 25 passed | 25 passed | PASS |
| PostgreSQL | 2 passed | 2 passed | PASS |
| Phase 4 / Scheduler | 20 passed | 20 passed | PASS |
| API Usage Regression | 32 passed | 32 passed | PASS |

Commands used with explicit `.env.test` loading:

```text
pytest tests/test_admin_usage_api.py tests/test_provider_usage_report_service.py tests/test_provider_usage_report_repository.py tests/test_provider_usage_report_postgresql.py -q
pytest tests/test_provider_usage_daily.py tests/test_provider_usage_daily_postgresql.py tests/test_scheduler_runtime.py -q
pytest tests/test_football_api_client_diagnostics.py tests/test_provider_request_event_postgresql.py -q
```

All suites passed.

## F. Git Scope Audit

Scoped implementation files:

- `app/api/admin_usage.py`
- `app/services/provider_usage_report_service.py`
- `app/schemas/provider_usage.py`
- `tests/test_admin_usage_api.py`
- `tests/test_provider_usage_report_service.py`
- `tests/test_provider_usage_report_repository.py`
- `tests/test_provider_usage_report_postgresql.py`

No migration or unrelated application file was changed as part of this fix.

The worktree already contains unrelated existing modifications. This audit
did not revert or overwrite any of them.

## G. Database and Safety

Verified environment:

- isolated PostgreSQL: `fover_transfer_audit_test`;
- isolated role/owner: `fover_transfer_audit_test`;
- Redis: DB 15;
- Redis key count remained 0;
- `isolated_test_guard.py` remained enabled;
- `.env.test` was loaded explicitly for test processes.

No:

- `fover_db` write;
- production database write;
- migration;
- schema change;
- operational Redis change;
- Docker/API/Worker restart;
- application source fix outside scope.

Controlled audit records were cleaned and no controlled endpoint record
remained.

## H. Findings

1. Defect A is fixed.
2. Defect B is fixed.
3. Exact 366/31-day boundaries are unchanged and over-limit behavior is 422.
4. Reversed ranges remain 400.
5. Malformed dates remain 422.
6. Stored UNKNOWN and VERIFIED values are preserved.
7. Existing regressions pass.
8. No new migration or schema change exists.

Non-blocking limitation:

- using the deprecated `HTTP_422_UNPROCESSABLE_ENTITY` alias generates
  warnings in this FastAPI version. HTTP status is still correct.

## I. Final Verdict

**PASS**
