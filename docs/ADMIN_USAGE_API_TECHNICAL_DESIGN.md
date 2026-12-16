# Admin Usage API — Technical Design

**Project:** Fover Backend
**Phase:** 5 / Step 1
**Status:** Design and audit only
**Implementation:** Not authorized

## 1. Existing Architecture Findings

### 1.1 Authentication and authorization

The existing authentication dependency chain is:

```text
OAuth2PasswordBearer
  -> get_current_user
  -> get_current_active_user
  -> get_current_active_admin
```

`get_current_active_admin()` is the existing role gate. It returns HTTP 401
when authentication fails and HTTP 403 when an authenticated user is not an
admin.

Admin routers currently use `Depends(get_current_active_admin)` directly or
through `current_active_admin` from `app/api/deps.py`.

### 1.2 Router integration

Existing admin routers are registered in `app/main.py` with `/api/admin`
prefixes:

- `/api/admin/leagues`;
- `/api/admin/player-sync`.

The usage reporting API shall follow this convention with a dedicated
`admin_usage_router` registered at `/api/admin/provider-usage`.

### 1.3 Existing data flow

The current provider usage data flow is:

```text
FootballAPIClient
  -> provider_request_events
  -> provider_usage_daily
```

The event ledger is the source of actual attempt-level truth. The daily table
is the source of precomputed UTC-day totals.

### 1.4 Existing pagination

The repository has offset/limit pagination conventions. News uses
`limit`, `offset`, and a `total` count. Match listing uses `skip` and `limit`.

For this API, offset/limit should be reused for simplicity:

- `limit`: default 50, maximum 200;
- `offset`: default 0, minimum 0.

Detail queries should use stable ordering and a bounded date range.

### 1.5 Existing response style

FastAPI/Pydantic `response_model` is used throughout. Existing APIs commonly
return direct dictionaries or Pydantic models and use HTTP 400/422 for
invalid input and 401/403/404 for authorization/not-found errors.

## 2. Proposed Endpoints

All endpoints require `get_current_active_admin`.

### 2.1 Usage summary

```http
GET /api/admin/provider-usage/summary
```

Purpose: totals for an UTC date range.

Query parameters:

| Parameter | Type | Default | Rules |
|---|---|---|---|
| `start_date` | date | 7 days ago in UTC | UTC `YYYY-MM-DD` |
| `end_date` | date | yesterday UTC | UTC `YYYY-MM-DD` |
| `provider` | string | none | exact allowlisted provider, bounded length |
| `endpoint` | string | none | normalized endpoint path |
| `origin_module` | string | none | exact origin module |
| `trigger_type` | string | none | approved trigger vocabulary |

Data source: `provider_usage_daily`.

Example response:

```json
{
  "timezone": "UTC",
  "start_date": "2026-12-10",
  "end_date": "2026-12-15",
  "provider": "api-football",
  "attempt_count": 176,
  "success_count": 27,
  "failure_count": 149,
  "retry_count": 59,
  "unknown_quota_attempt_count": 176,
  "quota_status": "UNKNOWN",
  "duration_ms_sum": 102500,
  "duration_ms_max": 30000
}
```

### 2.2 Daily usage

```http
GET /api/admin/provider-usage/daily
```

Purpose: grouped UTC-date totals.

Query parameters:

- `start_date`;
- `end_date`;
- `provider`;
- `endpoint`;
- `origin_module`;
- `trigger_type`.

Maximum range: 366 calendar days, or a project-approved smaller value if
selected by implementation.

Data source: `provider_usage_daily`.

Example response:

```json
{
  "timezone": "UTC",
  "start_date": "2026-12-14",
  "end_date": "2026-12-15",
  "items": [
    {
      "usage_date": "2026-12-14",
      "attempt_count": 90,
      "success_count": 12,
      "failure_count": 78,
      "retry_count": 29
    },
    {
      "usage_date": "2026-12-15",
      "attempt_count": 86,
      "success_count": 15,
      "failure_count": 71,
      "retry_count": 30
    }
  ]
}
```

### 2.3 Endpoint breakdown

```http
GET /api/admin/provider-usage/endpoints
```

Purpose: attempt totals for normalized provider endpoints.

Query parameters:

- `start_date`;
- `end_date`;
- `provider`;
- `origin_module`;
- `trigger_type`;
- `limit`: default 50, maximum 200;
- `offset`: default 0.

Data source: `provider_usage_daily`, aggregated by `endpoint`.

Example response:

```json
{
  "timezone": "UTC",
  "start_date": "2026-12-14",
  "end_date": "2026-12-15",
  "total": 2,
  "limit": 50,
  "offset": 0,
  "items": [
    {
      "endpoint": "/fixtures",
      "attempt_count": 96,
      "success_count": 27,
      "failure_count": 69,
      "retry_count": 44
    },
    {
      "endpoint": "/injuries",
      "attempt_count": 80,
      "success_count": 0,
      "failure_count": 80,
      "retry_count": 15
    }
  ]
}
```

### 2.4 Origin breakdown

```http
GET /api/admin/provider-usage/origins
```

Purpose: module, function, trigger, and scheduler-job breakdown.

Query parameters:

- `start_date`;
- `end_date`;
- `provider`;
- `endpoint`;
- `origin_module`;
- `origin_function`;
- `scheduler_job`;
- `trigger_type`;
- `limit`;
- `offset`.

Data source: `provider_request_events`, with SQL `GROUP BY`.

The event ledger is required because `provider_usage_daily` does not retain
`origin_function` or `scheduler_job`.

Example response:

```json
{
  "timezone": "UTC",
  "start_date": "2026-12-14",
  "end_date": "2026-12-15",
  "total": 2,
  "limit": 50,
  "offset": 0,
  "items": [
    {
      "origin_module": "scheduler",
      "origin_function": "_sync_live_matches_job",
      "trigger_type": "SCHEDULED",
      "scheduler_job": "sync_live_matches",
      "attempt_count": 96,
      "success_count": 27,
      "failure_count": 69,
      "retry_count": 44
    },
    {
      "origin_module": "scheduler",
      "origin_function": "_refresh_injuries_job",
      "trigger_type": "SCHEDULED",
      "scheduler_job": "refresh_injuries",
      "attempt_count": 80,
      "success_count": 0,
      "failure_count": 80,
      "retry_count": 15
    }
  ]
}
```

Preserve `UNATTRIBUTED` exactly where it exists. Do not infer it from endpoint
or URL.

### 2.5 Attempt details

```http
GET /api/admin/provider-usage/details
```

Purpose: paginated actual HTTP attempt records.

Query parameters:

- `start_date`;
- `end_date`;
- `provider`;
- `endpoint`;
- `origin_module`;
- `origin_function`;
- `scheduler_job`;
- `trigger_type`;
- `outcome`;
- `failure_category`;
- `limit`;
- `offset`.

Data source: `provider_request_events`.

Example response:

```json
{
  "timezone": "UTC",
  "start_date": "2026-12-14",
  "end_date": "2026-12-15",
  "total": 176,
  "limit": 50,
  "offset": 0,
  "items": [
    {
      "attempt_id": "130b31be-1734-4e78-985c-2907e3bc3505",
      "logical_operation_id": "c9de5d11-e6a4-4e06-b125-59eafe675fca",
      "retry_of_attempt_id": null,
      "attempt_number": 1,
      "provider": "api-football",
      "method": "GET",
      "endpoint": "/fixtures",
      "started_at": "2026-12-14T18:52:26.996743Z",
      "duration_ms": 15000,
      "http_status": null,
      "outcome": "TRANSPORT_ERROR",
      "failure_category": "transport_error",
      "tracking_status": "NORMAL",
      "quota_status": "UNKNOWN",
      "origin_module": "scheduler",
      "origin_function": "_sync_live_matches_job",
      "trigger_type": "SCHEDULED",
      "scheduler_job": "sync_live_matches"
    }
  ]
}
```

Fields excluded:

- `normalized_parameters`;
- `parameter_fingerprint`;
- `correlation_id`;
- `request_id`;
- `retry_after`, unless a future explicit requirement defines safe exposure;
- provider quota values;
- credentials and headers.

## 3. Authentication and Authorization

Every usage endpoint shall include:

```python
Depends(get_current_active_admin)
```

Behavior:

- missing/invalid token: existing 401 response;
- valid non-admin: existing 403 response;
- valid admin: query only.

No public, cache-only, or unauthenticated alias is allowed.

The usage API must not reuse `get_current_active_user` or manual provider
request context as an authorization substitute.

## 4. Date and UTC Handling

All API date inputs are UTC calendar dates.

For `provider_usage_daily`:

```text
usage_date >= start_date
usage_date <= end_date
```

For `provider_request_events`:

```text
started_at >= start_date midnight UTC
started_at < (end_date + 1 day) midnight UTC
```

The service must validate `start_date <= end_date`.

Recommended bounded ranges:

- summary/daily/endpoints/origins: maximum 366 days;
- detail: maximum 31 or 90 days.

A 31-day detail limit is safer for full ledger scans. The implementation plan
can choose 31 as the initial default, because it is both bounded and sufficient
for recent attempt investigations.

The response always includes `timezone: "UTC"`.

## 5. Data Source Strategy

| Endpoint | Primary data source | Reason |
|---|---|---|
| summary | `provider_usage_daily` | preaggregated request totals |
| daily | `provider_usage_daily` | UTC date rollups |
| endpoints | `provider_usage_daily` | endpoint totals already aggregated |
| origins | `provider_request_events` | function and scheduler job not retained in daily table |
| details | `provider_request_events` | actual attempt records and retry relationships |

Summary and daily totals must not query raw events. They must not duplicate
rollup logic in the API route.

## 6. Service and Repository Responsibilities

### 6.1 Repository

Create:

```text
app/repositories/provider_usage_report_repository.py
```

Responsibilities:

- construct bounded SQL queries;
- aggregate `provider_usage_daily` for summary/daily/endpoints;
- aggregate `provider_request_events` for origins;
- paginate and count actual details;
- apply allowlisted filters;
- preserve UTC date boundaries;
- return row/aggregate data only.

The repository must not interpret HTTP responses or Provider quota.

### 6.2 Service

Create:

```text
app/services/provider_usage_report_service.py
```

Responsibilities:

- validate date range and pagination;
- normalize filter values;
- enforce provider and outcome vocabularies;
- call repository methods;
- map database rows to Pydantic response structures;
- provide a consistent `timezone="UTC"` field;
- add no application-side aggregation for ledger-scale datasets.

### 6.3 API router

Create:

```text
app/api/admin_usage.py
```

Responsibilities:

- declare HTTP GET routes;
- declare FastAPI query parameters;
- enforce `get_current_active_admin`;
- call the service;
- map validation errors to HTTP 400 or 422;
- expose response models.

No route should contain SQL or aggregation calculations.

## 7. Schemas

Create:

```text
app/schemas/provider_usage.py
```

Suggested response types:

- `ProviderUsageSummaryResponse`;
- `ProviderUsageDailyItem`;
- `ProviderUsageDailyResponse`;
- `ProviderUsageEndpointItem`;
- `ProviderUsageEndpointResponse`;
- `ProviderUsageOriginItem`;
- `ProviderUsageOriginResponse`;
- `ProviderUsageAttemptDetail`;
- `ProviderUsageDetailsResponse`;
- `ProviderUsageErrorResponse`.

Use Pydantic v2 `BaseModel` and `model_config = ConfigDict(from_attributes=True)`
where ORM conversion is needed.

## 8. Pagination and Filtering

Pagination:

- `limit=50`, `limit >= 1`, `limit <= 200`;
- `offset >= 0`;
- detail count may use `COUNT(*)` and a data query in two statements;
- origin and endpoint breakdown use `COUNT(*) OVER()` or a separate count
  query if simpler.

Stable detail ordering:

```text
started_at DESC, attempt_id DESC
```

The API must not expose a cursor that users can manipulate into cross-filter
identity. Offset pagination is acceptable for the initial admin API.

Filter validation:

- outcome must use the existing outcome vocabulary;
- trigger type must use the existing trigger vocabulary;
- provider must be bounded and allowlisted if future providers are known;
- endpoint must match the existing normalized path format;
- origin, function, and scheduler job names must be bounded strings;
- date strings must parse exactly as UTC dates.

## 9. Database Query Strategy

### 9.1 Summary

Aggregate `provider_usage_daily`:

- `SUM(attempt_count)`;
- `SUM(success_count)`;
- `SUM(failure_count)`;
- `SUM(retry_count)`;
- `SUM(quota_unknown_attempt_count)`;
- `SUM(duration_ms_sum)`;
- `MAX(duration_ms_max)`.

Filter with date and optional provider/endpoint/origin/trigger columns.

### 9.2 Daily

Group `provider_usage_daily` by `usage_date`.

Filter date range and optional dimensions.

### 9.3 Endpoints

Group `provider_usage_daily` by `endpoint`.

Sort by `attempt_count DESC`, then `endpoint ASC`.

### 9.4 Origins

Group raw events by:

- `origin_module`;
- `origin_function`;
- `trigger_type`;
- `scheduler_job`.

Count each attempt. Retry count uses `attempt_number > 1`. Success/failure
counts use the existing outcome values.

### 9.5 Details

Query only allowlisted response columns. Filter on:

- UTC timestamp range;
- endpoint;
- origin;
- function;
- scheduler job;
- trigger;
- outcome;
- failure category;
- provider.

Use `LIMIT` and `OFFSET`.

Do not select or serialize JSONB `normalized_parameters`.

## 10. Performance Considerations

Existing useful indexes:

- event `(started_at, endpoint)`;
- event `(started_at, origin_module, origin_function)`;
- event `(started_at, outcome)`;
- event `(provider, started_at)`;
- event `(logical_operation_id, started_at)`;
- daily primary key and three daily indexes.

Missing index:

- no dedicated index starts with `scheduler_job`.
- no dedicated composite index starts with `(started_at, scheduler_job)`.

Do not add this index without implementation evidence or an approved migration.
The initial origin/details filter by `scheduler_job` can use the existing
started-time bounds and then filter by scheduler job. A migration may be
required only after query plans show that date-bounded scans are insufficient.

Details queries should always have a bounded UTC date range and should never
run an unlimited count or ledger scan.

## 11. Security and Data Exposure

No secret-bearing fields are returned:

- no API key;
- no authorization header;
- no normalized request parameters;
- no parameter fingerprint;
- no correlation/request IDs unless separately approved.

Attempt IDs and logical-operation IDs are UUID identifiers and may be returned
only if authorized admin access is sufficient. If their exposure is considered
unnecessary, omit both and retain retry relationship only by attempt ID.

Recommended initial response: return attempt and retry IDs because they support
investigation, but never return request payloads or credentials.

Log API failures without user secrets or SQL parameters.

## 12. Test Strategy

### Unit tests

- date validation;
- range limits;
- UTC conversion;
- filter allowlists;
- summary aggregation mapping;
- daily grouping mapping;
- endpoint grouping;
- origin grouping;
- detail response redaction;
- pagination bounds.

### Repository tests

- correct source table is used;
- daily range filters use `usage_date`;
- details use UTC timestamp bounds;
- retry count uses `attempt_number > 1`;
- success/failure classifications reconcile;
- no sensitive columns are selected;
- stable ordering and limit/offset.

### API integration tests

- admin 200 responses;
- missing token 401;
- valid non-admin 403;
- invalid date range 400/422;
- range limit 422;
- outcome/filter validation;
- no `normalized_parameters`;
- pagination behavior.

### PostgreSQL tests

Use the existing isolated transfer-audit database and
`isolated_test_guard.py`:

- insert controlled event rows;
- populate/verify daily rows;
- verify summary/daily/endpoint outputs;
- verify origin and detail outputs;
- verify retry relationships;
- verify UTC boundaries;
- verify unknown quota status;
- verify no raw sensitive fields.

The operational `fover_db` must never be used.

## 13. Alembic Migration Requirements

Step 1 requires no migration:

- the Phase 4 daily table exists;
- the event table indexes cover the proposed bounded reads;
- no response-specific column is required.

An index migration is only a future optimization if isolation/production query
plans demonstrate that `scheduler_job` filtering is not sufficiently bounded.

Do not create a migration as part of the initial Step 1 implementation unless
the implementation plan has explicitly approved an index and no schema issue
is discovered.

## 14. Risks and Unresolved Questions

1. The exact UTC range limit should be approved: 366 days for aggregates and
   31 days for details is recommended.
2. Daily rollups do not contain `origin_function` or `scheduler_job`, so origin
   and scheduler-job breakdown endpoints must query the raw ledger.
3. Raw ledger detail queries can become expensive even with date bounds.
4. Offset pagination can become slow for deep pages; keyset pagination is a
   future enhancement.
5. The first implementation should not expose correlation/request IDs unless
   separately classified as safe.
6. Quota fields remain `UNKNOWN`; no credit or quota response is recommended.

**Design status: COMPLETE**
