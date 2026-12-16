# Admin Usage API — Implementation Plan Verification Report

**Verification date:** 2026-12-16
**Approved design:** `docs/ADMIN_USAGE_API_TECHNICAL_DESIGN.md`
**Plan audited:** `docs/ADMIN_USAGE_API_IMPLEMENTATION_PLAN.md`
**Scope:** Plan verification only

## 1. Approved Design Consistency

The implementation plan is consistent with the approved technical design.

It preserves:

- existing `get_current_active_admin` authorization;
- all five proposed GET endpoint paths;
- UTC date ranges;
- `provider_usage_daily` for summary/daily/endpoints;
- `provider_request_events` for origin/details;
- offset/limit pagination;
- read-only behavior;
- exclusion of secrets, parameters, quota values, and credits;
- no migration requirement;
- no Phase 5 quota, alert, or UI expansion.

The plan was updated to freeze exact range limits:

- aggregate ranges: 366 calendar days;
- origin/detail ranges: 31 calendar days;
- default limit: 50;
- maximum limit: 200;
- offset must be non-negative.

## 2. Implementation Plan Audit Results

The plan covers all required areas:

| Design requirement | Plan coverage |
|---|---|
| Existing admin authentication | Covered |
| Router registration | Covered |
| Summary endpoint | Covered |
| Daily endpoint | Covered |
| Endpoint breakdown | Covered |
| Origin/scheduler breakdown | Covered |
| Attempt details | Covered |
| UTC date handling | Covered |
| Pydantic schemas | Covered |
| Service/repository responsibilities | Covered |
| Sensitive-data protection | Covered |
| Pagination limits | Covered |
| Database source selection | Covered |
| Error behavior | Covered |
| Unit/API/PostgreSQL tests | Covered |
| Migration requirements | Covered |
| Rollback considerations | Covered |

No contradiction with the approved design was found.

## 3. Exact Future Files Affected

### Create

| File | Responsibility |
|---|---|
| `app/api/admin_usage.py` | Read-only FastAPI routes; existing admin dependency |
| `app/schemas/provider_usage.py` | Query, filter, pagination, and response Pydantic models |
| `app/services/provider_usage_report_service.py` | Date/filter/pagination validation and repository delegation |
| `app/repositories/provider_usage_report_repository.py` | Database-side SQL, aggregation, and ledger pagination |
| `tests/test_admin_usage_api.py` | API auth, response, filter, and redaction tests |
| `tests/test_provider_usage_report_repository.py` | Repository source and query tests |
| `tests/test_provider_usage_report_service.py` | Service validation and mapping tests |
| `tests/test_provider_usage_report_postgresql.py` | Isolated PostgreSQL integration tests |

### Modify

| File | Responsibility |
|---|---|
| `app/main.py` | Import and register the new `/api/admin/provider-usage` router |
| `.gitignore` | Only if a future test file is excluded by an existing broad test ignore |

### Reuse without modification

| File | Responsibility |
|---|---|
| `app/core/security.py` | Existing `get_current_active_admin` dependency |
| `app/api/deps.py` | Existing admin alias convention |
| `app/db/__init__.py` | Existing async session and `get_db` |
| `app/models/provider_usage_daily.py` | Existing Phase 4 daily aggregate |
| `app/models/provider_request_event.py` | Existing attempt ledger |
| `app/repositories/provider_usage_daily_repository.py` | Existing aggregation repository |
| `app/services/provider_usage_daily_aggregation_service.py` | Existing aggregation service |
| `isolated_test_guard.py` | Existing fail-closed test guard |
| `pytest.ini` | Existing guard configuration |

No migration file is affected.

## 4. Endpoint Coverage

The final plan defines five admin-only GET endpoints:

1. `GET /api/admin/provider-usage/summary`
2. `GET /api/admin/provider-usage/daily`
3. `GET /api/admin/provider-usage/endpoints`
4. `GET /api/admin/provider-usage/origins`
5. `GET /api/admin/provider-usage/details`

For each endpoint the plan specifies:

- HTTP method and path;
- existing admin authentication dependency;
- query parameters;
- validation rules;
- response shape;
- empty-result behavior;
- date-range behavior;
- pagination, where applicable.

The origin endpoint uses raw events because the daily table does not retain
origin function or scheduler job.

## 5. Security Verification

The plan verifies:

- every route uses `get_current_active_admin`;
- missing/invalid credentials remain existing 401 behavior;
- non-admin users remain existing 403 behavior;
- response fields exclude `normalized_parameters`;
- credentials, tokens, API keys, and fingerprints are excluded;
- correlation/request IDs are not exposed in the initial contract;
- no quota/credit numbers are exposed;
- unknown quota is represented only as a status/count when applicable.

The plan also requires API exception responses to avoid SQL statements,
database identifiers, credentials, or SQL parameters.

## 6. Database and Performance Verification

Data sources are correctly separated:

- summary/daily/endpoints: `provider_usage_daily`;
- origins/details: `provider_request_events`.

Read behavior is database-side and bounded:

- aggregate range: 366 days;
- origin/detail range: 31 days;
- UTC timestamp bounds use `[start midnight UTC, end+1day midnight UTC)`;
- daily date ranges use inclusive `usage_date` comparisons;
- detail sorting is stable;
- offset/limit is bounded;
- no raw JSONB payload is selected.

Existing indexes cover:

- `(started_at, endpoint)`;
- `(started_at, origin_module, origin_function)`;
- `(started_at, outcome)`;
- `(provider, started_at)`;
- daily primary-key and usage indexes.

No scheduler-job or response-specific migration is proposed initially.

The plan is explicit that an index migration should be considered only after
isolated query-plan evidence shows insufficient bounded-query performance.

## 7. Test Coverage

The plan includes:

1. service unit tests;
2. repository query tests;
3. admin authentication tests;
4. unauthorized access tests;
5. API response-schema tests;
6. date-range and UTC boundary tests;
7. filtering and pagination tests;
8. sensitive-data exclusion tests;
9. isolated PostgreSQL integration tests;
10. existing API Usage regression tests.

The plan also adds exact test targets and requires normal
`isolated_test_guard.py` execution.

PostgreSQL tests must assert database identity before writes and clean only
test-owned records.

## 8. Migration Requirements

No migration is required for this implementation.

The Phase 3 event table and Phase 4 daily table already provide the required
source data. The existing event indexes are sufficient for bounded initial
queries.

No migration should be created, applied, or downgraded during implementation.

## 9. Dependencies and Rollback

Dependencies:

1. Pydantic schemas before repository/service/API;
2. repository before service;
3. service before router;
4. router before API tests;
5. isolated PostgreSQL setup before integration tests;
6. regression suite after implementation.

Rollback is source-only:

- remove router registration;
- remove router/module/schema/service/repository/test files;
- leave usage migrations, event data, daily aggregates, and scheduler jobs
  unchanged.

## 10. Remaining Limitations

1. The exact API response field names remain an implementation freeze decision
   but are fully specified at a structural level in the design.
2. Offset pagination may be slow for deep detail pages.
3. Scheduler-job filtering may require a future index only if query evidence
   demonstrates a problem.
4. No keyset pagination or correlation/request ID exposure is included.
5. Quota fields remain unknown and no credit estimates are included.

## 11. Final Verdict

**READY FOR IMPLEMENTATION**

The approved design and implementation plan are consistent. Exact files,
endpoint contracts, security, database sources, performance bounds,
tests, migration state, dependencies, rollback, and scope boundaries are
fully represented.
