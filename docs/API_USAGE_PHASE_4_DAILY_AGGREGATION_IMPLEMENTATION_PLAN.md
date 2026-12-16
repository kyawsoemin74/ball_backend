# API Usage Phase 4 — Daily Aggregation Implementation Plan

**Project:** Fover Backend  
**Phase:** 4 — Daily Usage Aggregation  
**Plan date:** 2026-12-15  
**Status:** Planning only — implementation not authorized

## 1. Objective and Scope

Phase 4 shall implement durable daily summaries derived exclusively from
`provider_request_events`.

The phase has four goals:

1. count actual outbound HTTP attempts;
2. count retries, successes, and failures accurately;
3. preserve endpoint, provider, origin-module, and trigger breakdowns;
4. make aggregation repeatable and recoverable for historical dates.

Phase 4 does not make Provider API requests. It does not change the existing
retry policy or cache behavior. It does not estimate credits or provider quota.

## 2. Current Architecture and Existing Components

### 2.1 Current event ledger

`ProviderRequestEvent` provides the source data:

- `attempt_id`;
- `logical_operation_id`;
- `retry_of_attempt_id`;
- `attempt_number`;
- `provider`;
- `method`;
- `endpoint`;
- `origin_module`;
- `origin_function`;
- `trigger_type`;
- `scheduler_job`;
- `started_at`;
- `duration_ms`;
- `http_status`;
- `outcome`;
- `failure_category`;
- `quota_measurement_status`;
- `tracking_status`;
- `created_at`;
- `updated_at`.

The ledger's actual outcome values are:

- `HTTP_SUCCESS`;
- `HTTP_ERROR`;
- `TIMEOUT`;
- `TRANSPORT_ERROR`;
- `INVALID_RESPONSE`.

Cache hits do not reach the HTTP client and therefore do not create ledger
events.

### 2.2 Current persistence flow

The current source-of-truth flow is:

```text
FootballAPIClient
  -> _execute_http_attempt()
  -> ProviderRequestAttemptEvent
  -> provider_request_persistence observer
  -> ProviderRequestEventRepository
  -> provider_request_events
```

The persistence service uses an independent async session and commits
independently of the provider operation. Observer failure is fail-open.

### 2.3 Current migration state

The source Alembic head is:

```text
20261215_api_usage_tracking
```

Its parent is:

```text
20261213_pt_l1_snapshot
```

The Phase 4 migration shall be a normal child of
`20261215_api_usage_tracking`.

### 2.4 Scheduler conventions

The existing `LiveUpdateScheduler` uses APScheduler jobs in
`app/services/scheduler.py`, with `max_instances=1`. Several jobs use
postgreSQL advisory locks for cross-worker protection.

Phase 4 shall reuse those conventions without changing existing provider
sync intervals or live synchronization behavior.

## 3. Proposed Database Schema

### 3.1 Recommended grain

The daily rollup shall use the existing approved technical-design grain:

```text
(usage_date, provider, endpoint, origin_module, trigger_type)
```

This is the simplest grain that preserves the required future reporting
dimensions:

- provider;
- normalized endpoint;
- origin module;
- trigger type;
- UTC usage date.

`origin_function` and `scheduler_job` are attempt-level details and do not
need to be retained in the first daily table. Endpoint/dashboard ranking can
be based on the approved grain. If a future requirement needs scheduler-job
or function-level reporting, a later child-detail rollup can be added
without changing this table grain.

### 3.2 Proposed `provider_usage_daily` table

| Column | Proposed type | Notes |
|---|---|---|
| `usage_date` | `DATE NOT NULL` | Canonical UTC reporting date |
| `provider` | `VARCHAR(50) NOT NULL` | Provider identity |
| `endpoint` | `VARCHAR(120) NOT NULL` | Normalized endpoint path |
| `origin_module` | `VARCHAR(100) NOT NULL` | Explicit origin or `UNATTRIBUTED` |
| `trigger_type` | `VARCHAR(30) NOT NULL` | Existing trigger vocabulary |
| `attempt_count` | `BIGINT NOT NULL` | Count of all ledger attempts |
| `retry_count` | `BIGINT NOT NULL` | Attempts where `attempt_number > 1` |
| `success_count` | `BIGINT NOT NULL` | `outcome = HTTP_SUCCESS` |
| `failure_count` | `BIGINT NOT NULL` | All non-success outcomes |
| `http_error_count` | `BIGINT NOT NULL` | `outcome = HTTP_ERROR` |
| `timeout_count` | `BIGINT NOT NULL` | `outcome = TIMEOUT` |
| `transport_error_count` | `BIGINT NOT NULL` | `outcome = TRANSPORT_ERROR` |
| `invalid_response_count` | `BIGINT NOT NULL` | `outcome = INVALID_RESPONSE` |
| `duration_ms_sum` | `BIGINT NOT NULL` | Sum of non-null attempt durations |
| `duration_ms_max` | `INTEGER NOT NULL` | Maximum non-null attempt duration |
| `quota_unknown_attempt_count` | `BIGINT NOT NULL` | Attempts with `quota_measurement_status='UNKNOWN'` |
| `created_at` | `TIMESTAMPTZ NOT NULL` | Server default UTC now |
| `updated_at` | `TIMESTAMPTZ NOT NULL` | Server default UTC now; updated on rerun |

Add server defaults of zero for every count and use database check constraints
to prevent negative values.

### 3.3 Primary and unique protection

The primary key shall be:

```text
(
    usage_date,
    provider,
    endpoint,
    origin_module,
    trigger_type
)
```

No separate surrogate key is required. This also makes reruns and conflict
updates deterministic.

### 3.4 Required constraints

Create checks for:

- non-negative `attempt_count`;
- non-negative `retry_count`;
- non-negative `success_count`;
- non-negative `failure_count`;
- non-negative HTTP outcome counts;
- non-negative `duration_ms_sum`;
- non-negative `duration_ms_max`;
- non-negative `quota_unknown_attempt_count`;
- `attempt_count = success_count + failure_count`;
- `http_error_count + timeout_count + transport_error_count +
  invalid_response_count = failure_count`.

The final two constraints must be enforced only if zero and NULL semantics
remain consistent. `NULL` event durations should not become zero or negative
values: PostgreSQL aggregation can sum only non-NULL durations, and
`duration_ms_max` should be 0 when no duration exists.

No credit or provider quota column shall be implemented in Phase 4.

### 3.5 Recommended indexes

At minimum:

- primary-key index for `usage_date/provider/endpoint/module/trigger`;
- `(usage_date, provider)`;
- `(usage_date, origin_module)`;
- `(usage_date, endpoint)`.

No index should include high-cardinality IDs or parameter fingerprints.

### 3.6 Cache and quota fields

Cache hits are excluded because they never enter
`provider_request_events`. Phase 4 shall not create false cache counters.

Quota remains unknown. `quota_unknown_attempt_count` may be retained as a
ledger measurement-status total, but it must never be labeled or interpreted
as a credit count. Provider remaining balance, quota limit, and credits remain
out of scope.

## 4. Aggregation Rules

### 4.1 Request counting

Each row in `provider_request_events` represents one actual outbound HTTP
attempt. Therefore:

```text
attempt_count = count(attempt_id)
```

Do not count logical operations and do not count cache hits.

A retry attempt is a row where:

```text
attempt_number > 1
```

An attempt with `retry_of_attempt_id IS NOT NULL` and `attempt_number > 1`
is also a retry, but the numeric rule is sufficient and more robust.

The relationship to the original attempt remains in the event ledger and
must not be reconstructed as an additional count.

### 4.2 Success and failure counts

For each aggregation group:

- `HTTP_SUCCESS` increments `success_count`;
- every other existing outcome increments `failure_count`;
- outcome-specific counts must map as:
  - `HTTP_ERROR` -> `http_error_count`;
  - `TIMEOUT` -> `timeout_count`;
  - `TRANSPORT_ERROR` -> `transport_error_count`;
  - `INVALID_RESPONSE` -> `invalid_response_count`.

Do not add a new outcome category.

HTTP 429 responses are represented by `HTTP_ERROR` plus
`failure_category='rate_limit'` in the ledger. Phase 4 should not invent a
separate outcome category; it may expose the existing outcome and failure
category in a future breakdown.

### 4.3 Duration totals

For each event with a non-null `duration_ms`:

- add it to `duration_ms_sum`;
- update `duration_ms_max`.

Events with no duration contribute no duration sum or maximum.

### 4.4 Quota status

Count only:

```text
quota_measurement_status = 'UNKNOWN'
```

The table must not calculate credits or infer provider request cost.

## 5. Date and Timezone Rules

### 5.1 Canonical reporting date

The canonical rollup date shall be UTC.

Use:

```sql
(started_at AT TIME ZONE 'UTC')::date
```

Do not use the server local timezone or Myanmar timezone for aggregation.

The aggregation interval shall be half-open:

```text
[UTC midnight, next UTC midnight)
```

This avoids DST ambiguity because the ledger timestamps are timezone-aware and
the reporting date is UTC.

### 5.2 Persistence timing

An event is assigned to a reporting date from `started_at`, not `created_at`.
This correctly attributes late persistence to the provider request's actual
start time.

If a request crosses midnight, each attempt belongs to the UTC date of its
own `started_at`.

### 5.3 Display timezone

UTC remains the storage/reporting truth. Myanmar or another local timezone
may be converted in a future dashboard API. That API would require a separate
timezone transformation and must not alter stored rollup dates.

## 6. Idempotency and Duplicate Protection

### 6.1 Recompute model

Aggregation shall be **recomputing**, not append-only.

For each target UTC date:

1. acquire a transaction-scoped aggregation lock;
2. delete existing `provider_usage_daily` rows for that date;
3. aggregate all matching `provider_request_events`;
4. insert the recomputed rows;
5. commit atomically.

This is preferred over an upsert-only strategy because it removes stale
dimension rows when source events are corrected or deleted and it makes reruns
independent of prior partial state.

### 6.2 Database locking

Use PostgreSQL transaction-scoped `pg_try_advisory_xact_lock` through
`hashtextextended` for each date:

```text
fover:usage-daily:<YYYY-MM-DD>
```

Reuse Fover's existing resource lock convention if the aggregation identity
can be passed through `build_resource_identity("usage-daily", date)`.

The lock must be acquired only in the aggregation transaction and the
transaction must own the delete, aggregate, and insert operations. If lock
acquisition fails, skip that date and record contention rather than starting
a second aggregation.

This protection supplements `max_instances=1` and protects against concurrent
API/Worker/manual runs.

### 6.3 Partial failure

The delete and insert operations shall use one transaction. A SQL or service
failure rolls back both operations, preserving the previous complete daily
rows.

Do not use a separate in-memory completion flag or commit-before-read state.

### 6.4 Duplicate reruns

A rerun of the same date produces the same totals because the daily rows are
deleted and recomputed from source events.

The primary-key conflict protection is retained for defensive repository
upserts, but the recompute transaction is the authoritative idempotency
mechanism.

## 7. Late Event and Recovery Strategy

### 7.1 Late-arriving events

Late event persistence is handled by rerunning the event `started_at` date.

The scheduled job should reaggregate:

- yesterday's UTC date;
- a configurable-but-bounded lookback of recent dates, recommended for Phase
  4 to be 7 UTC calendar days.

A longer lookback must be supplied explicitly for historical recovery.

### 7.2 Manual rerun

The aggregation entry point shall accept an optional date range:

```text
aggregate_provider_usage_daily(from_date, to_date)
```

It shall normalize the inclusive date range, process dates oldest-first,
and return per-date status.

Only approved operational entry points may call it; no dashboard or endpoint
is required in Phase 4.

### 7.3 Missed scheduler executions

On startup or successful scheduled execution:

1. aggregate yesterday;
2. reaggregate the previous 7 UTC dates;
3. identify no missing state from the result; source event reaggregation is
   authoritative.

This recovers normal missed runs without an additional state table.

If the service has been stopped for more than 7 days, the operational entry
point must accept an explicit historical range.

### 7.4 Empty days

An empty day shall have no rows in `provider_usage_daily`. It shall not create
zero-valued combinations.

Rerunning an empty date first deletes stale rows for that date, leaving no
row. This is useful for date corrections and deletions.

## 8. Service and Repository Design

The existing architecture shall be followed:

```text
Sync/Aggregation Orchestration
  -> Daily Usage Aggregation Service
  -> Daily Usage Repository
  -> PostgreSQL
```

No Provider implementation or HTTP client call is required.

### 8.1 `DailyUsageRepository`

Recommended file:

```text
app/repositories/provider_usage_daily_repository.py
```

Responsibilities:

- acquire/release transaction lock through Fover's existing lock helper;
- delete existing rows for one date;
- execute one grouped SQL aggregation;
- insert recomputed rows;
- get a daily row or date summary for future tests/reporting;
- never call the HTTP client;
- never commit or roll back.

The repository shall receive an `AsyncSession` and own SQL only.

### 8.2 `DailyUsageAggregationService`

Recommended file:

```text
app/services/provider_usage_daily_aggregation_service.py
```

Responsibilities:

- validate date range;
- open independent async sessions;
- acquire the date lock;
- call the repository;
- commit or rollback through the transaction owner;
- map source aggregate results to model values;
- log structured aggregation status;
- handle contention and failure.

The service should not know APScheduler trigger details.

### 8.3 Aggregation orchestration entry point

Recommended entry points:

```text
aggregate_provider_usage_daily_for_date(usage_date)
aggregate_provider_usage_daily_range(from_date, to_date)
recover_recent_provider_usage_daily()
```

These functions may live in the aggregation service or a small service module.
No new class hierarchy is necessary.

The repository does not commit. The orchestration transaction owner commits
after repository success and rolls back on failure.

## 9. Scheduler Integration

### 9.1 Job recommendation

Register a new APScheduler job in `LiveUpdateScheduler.start()`:

```text
id="aggregate_provider_usage_daily"
name="Aggregate Daily Provider Usage"
trigger=CronTrigger(hour=0, minute=10, timezone=timezone.utc)
max_instances=1
coalesce=True
misfire_grace_time=3600
```

The job should run shortly after UTC midnight. UTC is recommended to match
the ledger and to avoid local DST rules.

### 9.2 Concurrency

Use all three layers:

1. APScheduler `max_instances=1`;
2. transaction-scoped PostgreSQL advisory lock per date;
3. recompute transaction in the repository.

Do not rely only on scheduler state.

### 9.3 Failure handling

The job shall:

- log one structured job lifecycle result;
- increment the existing scheduler job error metric;
- not raise a Provider request;
- retry missed recent dates on the next successful run;
- avoid replacing a known-good aggregate unless a recomputation transaction
  commits successfully.

The existing scheduler event listener can remain the common lifecycle hook.

### 9.4 Recovery

Each run should reaggregate:

- current UTC date, if needed for partial-day visibility;
- the previous UTC date;
- the 7 preceding UTC dates.

For this plan, historical dates beyond the lookback require an explicit
service call or approved operational script; no shell or dashboard work is
included in Phase 4.

## 10. Alembic Migration Plan

### 10.1 Proposed revision

Recommended:

```text
revision = "20261215_provider_usage_daily"
down_revision = "20261215_api_usage_tracking"
```

If revision naming is constrained to avoid multiple revisions on the same
date, the approved implementation should choose the next repository-standard
date/slug identifier and preserve this parent.

No migration file or database change is created by this plan.

### 10.2 Upgrade

The migration shall:

1. create `provider_usage_daily`;
2. create the composite primary key;
3. add all count/check constraints;
4. create the approved indexes;
5. add server defaults for timestamps and counts;
6. leave existing event data unchanged.

The migration does not backfill data. Backfill is performed by the Phase 4
aggregation service after migration, subject to explicit operational
approval.

### 10.3 Downgrade

Downgrade shall:

1. drop indexes;
2. drop `provider_usage_daily`;
3. leave `provider_request_events` untouched.

Downgrade permanently removes aggregated rows but does not alter application
event history.

### 10.4 Graph validation

Implementation shall verify:

- exactly one source head before migration creation;
- no duplicate revision ID;
- parent is the current target migration;
- migration graph history contains no branch;
- live database revision is `20261215_api_usage_tracking` before deployment.

The migration must not be stamped or applied as part of implementation planning.

### 10.5 Database compatibility

The migration is additive and should not modify existing application tables.
PostgreSQL `DATE`, `BIGINT`, and `TIMESTAMPTZ` types are compatible with the
existing event model.

## 11. Testing Strategy

### 11.1 Mock/unit tests

Mock/unit tests shall cover:

1. correct daily grouping;
2. success and failure counts;
3. each existing outcome count;
4. retry count by `attempt_number > 1`;
5. endpoint and origin-module breakdown;
6. trigger breakdown;
7. UTC date assignment;
8. duplicate rerun produces replacement totals;
9. stale group removal on rerun;
10. empty-day rerun removes stale rows;
11. late event assigned to `started_at` date;
12. unknown quota attempt counting;
13. transaction rollback;
14. lock contention skips duplicate execution;
15. service date-range validation;
16. scheduler registration and lock parameters.

No test shall treat cache hits or credit estimates as event counts.

### 11.2 PostgreSQL integration tests

The approved isolated test environment shall supply:

- `APP_ENV=test`;
- `TRANSFER_AUDIT_TEST_DATABASE_URL` targeting
  `fover_transfer_audit_test`;
- the existing fail-closed isolated test guard;
- no `TEST_DATABASE_URL`;
- Redis/scheduler variables as required by the guard.

PostgreSQL tests shall verify:

1. table/constraint/index migration shape;
2. real grouped aggregation;
3. primary-key conflict protection;
4. rerun replacement;
5. concurrent date-lock protection;
6. rollback behavior;
7. late-arriving event reaggregation;
8. historical date range;
9. UTC midnight boundaries;
10. empty-day cleanup;
11. unknown quota counts;
12. no Provider network request.

The operational `fover_db` shall not be used as a test database.

`isolated_test_guard.py` shall remain unchanged and may not be bypassed.

### 11.3 Test database setup

Before integration tests are run, the approved environment owner shall
prepare the dedicated test database and migration state. The test suite shall
clean only test-owned rows and shall verify database identity before use.

## 12. Implementation Order

1. Verify and freeze the UTC-day and rollup grain decision.
2. Add the SQLAlchemy model and model registration.
3. Add the Alembic migration and validate the graph/read-only database shape.
4. Add the repository aggregate/delete/upsert methods.
5. Add the aggregation service and date-range entry points.
6. Add unit tests using fake sessions and compiled SQL.
7. Restore the approved isolated PostgreSQL test environment.
8. Run PostgreSQL integration tests in the dedicated database.
9. Register the daily APScheduler job.
10. Run scheduler/runtime tests.
11. Perform a dry aggregation in a dedicated/approved environment.
12. Backfill only after explicit operational approval.

No implementation step authorizes direct database changes or live Provider calls.

## 13. Risks and Dependencies

### 13.1 Risks

- Reaggregation may be expensive for a wide historical range.
- Late event persistence can make a completed day's row stale until rerun.
- Concurrent runners require database lock protection.
- Rollup rows can diverge if reruns are partial or fail.
- UTC reporting may differ from operator's Myanmar local-date expectation.
- `origin_module=UNATTRIBUTED` data can be meaningful but should not be
  interpreted as an identified application module.

### 13.2 Dependencies

- current event ledger migration and table remain healthy;
- isolated PostgreSQL test credentials become available;
- exact migration revision convention remains approved;
- APScheduler process is available for the worker;
- no live Provider quota semantics are required for this phase.

## 14. Acceptance Criteria

Phase 4 is complete when:

1. `provider_usage_daily` exists only after migration approval;
2. actual ledger attempts map one-for-one to `attempt_count`;
3. retries are counted only when `attempt_number > 1`;
4. success and failure counts reconcile exactly;
5. outcome-specific counts reconcile to failure count;
6. endpoint/provider/module/trigger grouping is correct;
7. UTC date boundaries are tested;
8. rerunning a date replaces totals and removes stale dimensions;
9. concurrent reruns cannot partially update the same date;
10. late events are corrected by rerunning the `started_at` date;
11. empty days produce no synthetic rows;
12. no quota/credit value is inferred;
13. no cache hit is counted;
14. no provider API request is made by aggregation;
15. isolated PostgreSQL integration is proven in an approved test database;
16. scheduler registration does not alter existing sync schedules.

## 15. Explicit Out-of-Scope Items

This plan excludes:

- `provider_quota_snapshots`;
- verified quota-header parsing;
- provider credit calculation;
- admin usage APIs;
- Prometheus origin-attempt metrics;
- configurable alerts;
- cache-hit telemetry;
- retention/deletion jobs;
- dashboard timezone conversion;
- hourly/monthly rollups;
- migration execution;
- database backfill;
- application source changes;
- live Provider requests.

## Unresolved Decisions

No implementation blocker requires clarification for a basic UTC rollup.
One approval decision remains:

- whether the exact migration revision should be
  `20261215_provider_usage_daily` or the next repository-standard date/slug
  identifier.

The UTC reporting-date recommendation is ready to implement unless the
business explicitly requires Myanmar local-date rows instead.

**Final Verdict: IMPLEMENTATION PLAN READY FOR REVIEW**
