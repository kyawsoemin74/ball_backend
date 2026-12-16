# API Usage Tracking & Monitoring — Final Technical Design

**Design date:** 2026-12-14
**Mode:** Design only
**Design verdict:** **DESIGN COMPLETE — READY FOR IMPLEMENTATION PLAN REVIEW**

## A. Executive Summary

This design establishes centralized, evidence-based tracking for every
outbound API-Football HTTP request made by Fover.

The recommended architecture uses:

1. a single instrumentation point inside `FootballAPIClient`;
2. a `ContextVar`-based request origin context;
3. one attempt record per actual HTTP request;
4. a fail-open PostgreSQL tracking sink;
5. low-cardinality Prometheus metrics;
6. daily PostgreSQL rollups;
7. optional provider quota snapshots;
8. admin-only dashboard API contracts.

The design preserves existing synchronization behavior. It does not change
request frequency, cache policy, retry policy, scheduler behavior, or provider
business logic.

The current source has two request paths:

- `FootballAPIClient.request()`;
- `FootballAPIClient.request_with_metadata()`.

Both paths must share one internal attempt-execution function. This prevents
double-counting and ensures future provider modules are automatically tracked.

The design does not assume a current API-Football quota, remaining balance,
or credit cost. Those values are reported only when a verified provider
response/header/account source provides them.

## B. Existing Architecture Assessment

### B.1 Current request lifecycle

```text
Scheduler / API / Manual Trigger
  -> Service or SyncService
  -> Provider implementation
  -> FootballAPIClient
  -> API-Football
  -> response / exception
  -> database or cache
```

The current centralized HTTP client is:

- `app/services/base/football_client.py`
- `FootballAPIClient`

Provider implementations call `client.get()`, `client.post()`, or
`client.get_with_metadata()`.

### B.2 Current tracking

Current Prometheus metrics are:

- `fover_provider_requests_total`
- `fover_provider_request_duration_seconds`
- `fover_provider_retries_total`

These metrics are:

- process-local;
- endpoint/status based;
- not attributed to module or scheduler job;
- not durable;
- not a request ledger.

Current `PROVIDER_REQUESTS` increments at final outcome, not at each actual
HTTP attempt. `PROVIDER_RETRIES` increments for retry attempts. The current
metrics therefore cannot prove:

- initial request count;
- actual HTTP attempt count;
- logical operation count;
- caller module;
- scheduler job;
- retry relationship;
- daily/monthly usage.

### B.3 Current database state

Read-only inspection found:

- project database: `fover_db`;
- Alembic revision: `20261213_pt_l1_snapshot`;
- no provider request usage table;
- no provider quota table;
- only `odds_provider_cooldown` as a provider-related operational table.

The current source graph has one head:

```text
20261213_pt_l1_snapshot
```

The usage-tracking migration would be a future child of the current accepted
head. Exact revision ID and migration file are intentionally not selected in
this design.

### B.4 Current cache architecture

Redis cache keys and TTLs exist in:

- `app/cache.py`
- `app/services/cache_service.py`
- module-specific services.

The current cache is not a provider usage ledger. Cache hits do not call
`FootballAPIClient`, so they must be excluded from provider request counts.

Cache hit/miss telemetry should be added at the cache service boundary, not
inside the provider client.

## C. Current Tracking Gaps

1. No durable provider request event ledger.
2. No request origin attribution.
3. No logical-operation versus HTTP-attempt distinction.
4. No retry relationship.
5. No module or scheduler-job labels.
6. No provider-reported quota snapshot.
7. No durable daily/monthly rollups.
8. No dashboard API.
9. No tracking-failure visibility.
10. No cache hit/miss usage attribution.
11. No reliable account/quota identity.
12. No current Provider request cost mapping.

These gaps are evidence limitations, not proof of excessive usage.

## D. Proposed Architecture

### D.1 Central instrumentation point

All outbound API-Football HTTP attempts pass through:

```text
FootballAPIClient._execute_request_attempt()
```

The design keeps `request()` and `request_with_metadata()` as public entry
points but makes them call the same private attempt executor.

The attempt executor:

1. reads the current `ProviderRequestContext`;
2. creates a unique attempt ID;
3. emits a start observation;
4. performs the HTTP request;
5. extracts verified outcome and allowlisted quota metadata;
6. emits an outcome observation;
7. returns the existing payload/response contract.

Provider implementations and sync services do not implement independent
tracking.

### D.2 Tracking sinks

The design uses two sinks:

1. **Prometheus sink** — immediate, low-overhead counters and durations.
2. **PostgreSQL sink** — durable attempt events and rollups.

The PostgreSQL sink is fail-open:

- tracking failure does not fail the Provider operation;
- tracking failure is logged and counted;
- Prometheus remains the immediate fail-safe observation;
- tracking gaps are reported as `tracking_status=DEGRADED`.

No Redis dependency is required for tracking.

### D.3 Request context

Use Python `ContextVar`:

```text
ProviderRequestContext(
    logical_operation_id,
    origin_module,
    origin_function,
    trigger_type,
    scheduler_job,
    correlation_id,
    request_id,
)
```

The context is set at:

- scheduler callback entry;
- API route/manual entry;
- recovery entry;
- a top-level sync service logical operation.

The context is reset on exit. Async task context is preserved automatically.

An explicit context is preferable to call-stack inspection. The central client
does not infer origin from arbitrary endpoint names.

If origin context is absent, the client records:

- `origin_module=UNKNOWN`;
- `origin_function=UNKNOWN`;
- `attribution_status=MISSING`.

The client does not invent an origin.

### D.4 Logical operation

One business operation has one `logical_operation_id`.

For example:

```text
sync fixture 123
  logical_operation_id = L
  attempt 1 = A1
  attempt 2 = A2
  attempt 3 = A3
```

The request context is reused across nested Provider calls in the same
operation. A provider call made outside an explicit operation receives a new
logical operation ID.

### D.5 Attempt identity

Every actual HTTP attempt receives:

- `attempt_id` UUID;
- `attempt_number` starting at 1;
- `retry_of_attempt_id` for retry attempts.

The attempt ID is the database uniqueness key. It prevents systematic
double-counting across workers.

## E. Request Lifecycle

### E.1 Start observation

Before each outbound HTTP attempt:

1. generate `attempt_id`;
2. normalize endpoint path;
3. normalize parameters;
4. calculate parameter fingerprint;
5. create a `STARTED` event in PostgreSQL using an independent session;
6. increment an immediate attempt counter in Prometheus.

The database write is fail-open. A tracking write failure is not allowed to
prevent the Provider request.

### E.2 HTTP execution

The existing HTTP behavior remains unchanged:

- timeout;
- retry count;
- status handling;
- response JSON handling;
- `Retry-After` handling.

No request frequency or retry policy changes.

### E.3 Outcome observation

After each attempt:

1. update the event by `attempt_id`;
2. record HTTP status;
3. record outcome category;
4. record duration;
5. record retry relationship;
6. extract verified quota metadata;
7. increment outcome metrics.

The event is updated in a separate transaction. A worker restart may leave
an event in `STARTED`; a recovery sweep marks stale started events as
`UNKNOWN_OUTCOME` and does not infer success.

### E.4 Final logical outcome

The client returns the existing response contract. The tracking layer also
records the logical operation's final outcome:

- `SUCCESS`;
- `FAILED`;
- `TIMEOUT`;
- `PROVIDER_ERROR`;
- `INVALID_RESPONSE`;
- `TRACKING_DEGRADED`.

The logical operation summary is derived from attempt events, not a separate
counter.

## F. Request Counting Semantics

### F.1 Definitions

| Term | Meaning |
|---|---|
| Logical operation | One intended business action |
| HTTP attempt | One actual outbound HTTP request |
| Retry attempt | An HTTP attempt after a prior failed attempt |
| Cache hit | Redis/local response returned without outbound HTTP |
| Cache miss | A lookup requiring an outbound Provider request |

### F.2 Counting rule

For one logical operation:

```text
Initial HTTP request -> timeout
Retry 1 -> timeout
Retry 2 -> success
```

The tracking output is:

- logical operations: 1;
- actual HTTP attempts: 3;
- retry attempts: 2;
- final successful outcome: 1;
- failed attempts: 2.

The initial attempt is not a retry. A failed attempt is never counted as a
successful request.

### F.3 Cache rule

Cache hits do not enter `provider_request_events`.

Cache hit/miss counters are separate and must not increment Provider request
counters.

### F.4 Double-counting prevention

- attempt IDs are UUIDs;
- database unique constraint is `attempt_id`;
- only the central client writes request events;
- provider wrappers do not write tracking records;
- metrics are incremented once in the central attempt executor;
- retry counters are separate from attempt counters.

## G. Module & Endpoint Attribution

### G.1 Origin fields

Every event records:

- `origin_module`;
- `origin_function`;
- `trigger_type`;
- `scheduler_job`;
- `correlation_id`;
- `request_id`.

Allowed trigger types:

- `SCHEDULED`;
- `MANUAL`;
- `USER_TRIGGERED`;
- `RECOVERY`;
- `RETRY`;
- `OTHER`.

### G.2 Attribution source

Explicit context is the source of truth.

Scheduler callbacks set:

- trigger `SCHEDULED`;
- scheduler job ID;
- logical operation ID.

API routes set:

- trigger `USER_TRIGGERED` or `MANUAL`;
- request ID;
- correlation ID.

Recovery callbacks set:

- trigger `RECOVERY`.

The central client sets `RETRY` only for a retry attempt, while preserving
the original logical operation.

### G.3 Unknown attribution

If context is absent:

- `attribution_status=UNKNOWN`;
- module/function fields are `UNKNOWN`;
- a `fover_provider_attribution_missing_total` metric increments.

The design does not guess a module from an endpoint path.

### G.4 Future modules

A future module uses the same `provider_request_context()` context manager
and central client. It does not implement a second tracker.

## H. PostgreSQL Data Model

The design uses three minimal tables.

### H.1 `provider_request_events`

Purpose: durable, attempt-level event ledger.

| Column | Type | Notes |
|---|---|---|
| `attempt_id` | UUID | Primary key |
| `logical_operation_id` | UUID | Indexed |
| `retry_of_attempt_id` | UUID | Nullable, self-reference |
| `attempt_number` | INTEGER | >= 1 |
| `provider` | VARCHAR(50) | `api-football` |
| `method` | VARCHAR(10) | GET/POST |
| `endpoint` | VARCHAR(120) | normalized path only |
| `parameter_fingerprint` | CHAR(64) | SHA-256 |
| `normalized_parameters` | JSONB | allowlisted, sanitized |
| `origin_module` | VARCHAR(100) | explicit context |
| `origin_function` | VARCHAR(120) | explicit context |
| `trigger_type` | VARCHAR(30) | allowed enum |
| `scheduler_job` | VARCHAR(100) | nullable |
| `correlation_id` | UUID | nullable |
| `request_id` | UUID | nullable |
| `started_at` | TIMESTAMPTZ | indexed |
| `duration_ms` | INTEGER | nullable until outcome |
| `http_status` | INTEGER | nullable |
| `outcome` | VARCHAR(30) | STARTED/SUCCESS/FAILED/... |
| `failure_category` | VARCHAR(50) | nullable |
| `retry_after` | TIMESTAMPTZ | nullable |
| `quota_measurement_status` | VARCHAR(30) | VERIFIED/UNKNOWN |
| `quota_source` | VARCHAR(50) | nullable |
| `provider_remaining_quota` | NUMERIC | nullable |
| `provider_quota_limit` | NUMERIC | nullable |
| `provider_quota_unit` | VARCHAR(30) | nullable |
| `credit_cost` | NUMERIC | nullable |
| `credit_measurement_source` | VARCHAR(50) | nullable |
| `tracking_status` | VARCHAR(30) | NORMAL/DEGRADED |
| `created_at` | TIMESTAMPTZ | server default |
| `updated_at` | TIMESTAMPTZ | server default |

Constraints:

- primary key `attempt_id`;
- check `attempt_number >= 1`;
- check `outcome` vocabulary;
- check `trigger_type` vocabulary;
- foreign key `retry_of_attempt_id` to the same table.

Indexes:

- `(logical_operation_id, started_at)`;
- `(started_at, endpoint)`;
- `(started_at, origin_module, origin_function)`;
- `(started_at, outcome)`;
- `(provider, started_at)`.

Retention:

- detailed events retained 30 days by default;
- configurable 7–90 days;
- old partitions/events deleted by an approved retention job.

### H.2 `provider_usage_daily`

Purpose: durable endpoint/module/day rollup.

| Column | Type |
|---|---|
| `usage_date` | DATE |
| `provider` | VARCHAR(50) |
| `endpoint` | VARCHAR(120) |
| `origin_module` | VARCHAR(100) |
| `trigger_type` | VARCHAR(30) |
| `attempt_count` | BIGINT |
| `retry_count` | BIGINT |
| `success_count` | BIGINT |
| `failure_count` | BIGINT |
| `duration_ms_sum` | BIGINT |
| `duration_ms_max` | INTEGER |
| `cache_hit_count` | BIGINT |
| `cache_miss_count` | BIGINT |
| `verified_credit_count` | NUMERIC |
| `unknown_credit_count` | BIGINT |
| `updated_at` | TIMESTAMPTZ |

Primary key:

```text
(usage_date, provider, endpoint, origin_module, trigger_type)
```

The rollup is generated from events. It does not store Player, Match, Team,
or request IDs.

Retention:

- 400 days by default;
- configurable.

### H.3 `provider_quota_snapshots`

Purpose: provider-reported quota/remaining-balance snapshots.

| Column | Type |
|---|---|
| `snapshot_id` | UUID |
| `provider` | VARCHAR(50) |
| `captured_at` | TIMESTAMPTZ |
| `source` | VARCHAR(50) |
| `measurement_status` | VARCHAR(30) |
| `quota_payload` | JSONB |
| `quota_unit` | VARCHAR(30) |
| `period_start` | TIMESTAMPTZ |
| `period_end` | TIMESTAMPTZ |
| `reset_at` | TIMESTAMPTZ |
| `created_at` | TIMESTAMPTZ |

The table stores only verified, allowlisted quota fields.

No historical 7,500-credit allocation is stored as a current quota.

### H.4 Transaction behavior

Tracking writes use an independent async session:

- no tracking write is joined to the core business transaction;
- no tracking write changes core commit/rollback;
- event start/outcome writes are separate transactions;
- database tracking failure is fail-open.

The design uses a bounded in-process queue only as an optional performance
optimization. The queue is not the source of truth. PostgreSQL event writes
remain the durable sink.

### H.5 Write volume

The expected event volume is:

```text
one row per actual HTTP attempt
```

For a typical request with retries:

```text
3 attempts -> 3 event rows
```

The table should be monthly partitioned if the event volume exceeds the
approved database capacity. Partitioning is an implementation decision
after load verification.

## I. Prometheus Metrics Design

### I.1 New metrics

```text
fover_provider_http_attempts_total
  labels: provider, endpoint, module, trigger, outcome

fover_provider_retry_attempts_total
  labels: provider, endpoint, module

fover_provider_request_duration_seconds
  labels: provider, endpoint, module

fover_provider_tracking_failures_total
  labels: sink, failure_category

fover_provider_attribution_missing_total
  labels: endpoint

fover_provider_cache_lookups_total
  labels: module, endpoint, result

fover_provider_quota_remaining
  labels: provider, unit

fover_provider_quota_unknown
  labels: provider
```

### I.2 Label restrictions

Allowed labels:

- provider;
- normalized endpoint;
- module enum;
- trigger enum;
- outcome enum;
- failure category.

Forbidden labels:

- request ID;
- logical operation ID;
- Player ID;
- Match ID;
- Team ID;
- arbitrary query string;
- raw parameters;
- API key.

### I.3 Metrics separation

Prometheus is for:

- real-time request attempt counts;
- retry counts;
- durations;
- tracking failures;
- cache lookup counts;
- verified quota gauges.

PostgreSQL is for:

- detailed event history;
- logical operation relationships;
- parameter fingerprints;
- module/function attribution;
- daily/monthly history;
- quota snapshot history.

The existing metrics remain for compatibility. The new attempt metric is
the authoritative current request count.

## J. Provider Quota Tracking

### J.1 Data source semantics

The design distinguishes:

| Source | Meaning |
|---|---|
| `PROVIDER_REPORTED` | Verified Provider response/header value |
| `LOCALLY_COUNTED` | Fover request attempts |
| `ESTIMATED` | A documented calculation with explicit assumptions |
| `UNKNOWN` | No verified measurement |

No value is invented.

### J.2 Quota extraction

The client may extract quota fields only from a verified allowlist.

The allowlist is configuration:

- header name;
- semantic field;
- unit;
- period.

The initial configuration is empty until actual response headers are verified.

The design does not assume that:

- remaining requests equals remaining credits;
- a daily limit equals a monthly limit;
- one endpoint has one fixed credit cost;
- a quota header is always present.

### J.3 Quota display

The dashboard shows:

- `measurement_status`;
- `source`;
- `unit`;
- `limit`;
- `remaining`;
- `period`;
- `captured_at`.

If unavailable:

```text
remaining_quota = UNKNOWN
```

The historical 7,500 allocation is never used as a current quota.

## K. Dashboard API Contracts

All routes require `current_active_admin`.

### K.1 Summary

```text
GET /api/admin/provider-usage/summary
    ?from=ISO8601&to=ISO8601
```

Response:

```json
{
  "period": {"from": "...", "to": "..."},
  "request_attempts": 0,
  "retry_attempts": 0,
  "successful_attempts": 0,
  "failed_attempts": 0,
  "logical_operations": 0,
  "cache_hit_rate": null,
  "quota": {"status": "UNKNOWN"},
  "tracking_status": "NORMAL"
}
```

### K.2 Module usage

```text
GET /api/admin/provider-usage/modules
```

Returns module, attempt count, retry count, failure count, duration, and
percentage of counted attempts.

### K.3 Endpoint usage

```text
GET /api/admin/provider-usage/endpoints
```

Returns endpoint, attempt count, retry count, success/failure, and module
breakdown.

### K.4 Timeline

```text
GET /api/admin/provider-usage/timeline
    ?granularity=hour|day|month
```

Returns time buckets and request/retry/failure counts.

### K.5 Quota

```text
GET /api/admin/provider-usage/quota
```

Returns the latest verified quota snapshot or `UNKNOWN`.

### K.6 Errors

```text
GET /api/admin/provider-usage/errors
```

Returns failure category, endpoint, module, count, and first/latest time.

All response fields distinguish:

- actual local request count;
- actual provider-reported quota;
- estimated credit use;
- unknown credit use.

## L. Alerting Design

Alerts are informational and configurable. They never block requests.

### L.1 Alert types

1. high daily usage;
2. unexpected usage spike;
3. quota approaching exhaustion;
4. excessive retry ratio;
5. repeated endpoint failure;
6. unusual module consumption;
7. tracking sink failure;
8. missing quota information.

### L.2 Configuration

Thresholds are configuration values:

- daily request threshold;
- spike ratio;
- quota remaining percentage;
- retry ratio;
- failure ratio;
- tracking failure count;
- evaluation window.

No arbitrary threshold is hard-coded.

### L.3 Alert output

Alerts contain:

- alert type;
- period;
- provider;
- endpoint/module when applicable;
- measured value;
- configured threshold;
- measurement source;
- first/last observation.

Alerts do not disable synchronization or change scheduler intervals.

## M. Security Design

### M.1 Secret protection

Never persist:

- API key;
- authorization header;
- password;
- bearer token;
- cookie;
- raw request headers.

The tracker stores only:

- normalized path;
- allowlisted parameters;
- parameter fingerprint;
- verified quota fields.

### M.2 Parameter sanitization

Only approved parameter names are stored:

- `fixture`;
- `team`;
- `league`;
- `season`;
- `date`;
- `ids`;
- `live`;
- `page`.

Unknown parameters are represented by:

```text
parameter_fingerprint
```

and are not stored as raw JSON.

### M.3 Access control

Usage dashboard routes require `current_active_admin`.

Database usage tables are accessible only by the application database role.

### M.4 Retention

Detailed events:

- 30-day default;
- configurable.

Daily summaries:

- 400-day default;
- configurable.

Quota snapshots:

- 400-day default;
- configurable.

## N. Failure Handling

### N.1 Provider succeeds, tracking persistence fails

- Provider operation succeeds;
- core response is unchanged;
- Prometheus attempt/outcome metrics are emitted;
- tracking failure is logged;
- database event is missing;
- dashboard reports degraded tracking.

### N.2 Timeout and multiple retries

- one attempt event per HTTP attempt;
- retry relationship is preserved;
- final outcome is the last attempt;
- failed attempts remain failed;
- no cache hit is counted.

### N.3 Worker restart during request

- a `STARTED` event may remain;
- Prometheus counters may reset;
- recovery marks stale events `UNKNOWN_OUTCOME`;
- no success is inferred.

### N.4 Multiple workers

- attempt IDs are UUIDs;
- database uniqueness prevents duplicate event insertion;
- each worker writes its own attempt;
- no shared in-memory counter is used.

### N.5 Redis unavailable

- cache lookup fails;
- provider request may proceed;
- cache hit/miss telemetry is degraded;
- provider request tracking remains independent.

### N.6 PostgreSQL unavailable

- tracking writes fail-open;
- core Provider request continues;
- Prometheus is the only immediate observation;
- tracking status is degraded.

### N.7 Prometheus unavailable

- PostgreSQL event tracking continues;
- dashboard remains available;
- metrics endpoint gap is reported.

### N.8 Quota information missing

- quota status is `UNKNOWN`;
- no remaining balance is estimated;
- alerts may report missing quota information.

### N.9 Unexpected Provider response

- outcome is `INVALID_RESPONSE`;
- failure category is explicit;
- core response behavior remains unchanged.

### N.10 New module uses FootballAPIClient

- central client tracks it automatically;
- context must identify module/function;
- missing context creates an attribution gap metric.

## O. Performance & Scalability Analysis

### O.1 Recommended persistence model

Use a **hybrid, fail-open model**:

- immediate Prometheus counters;
- asynchronous bounded PostgreSQL event queue;
- independent database session for start/outcome writes;
- batch flush for high volume.

The queue is not a substitute for PostgreSQL durability. The event start write
must be attempted before HTTP. If the queue or database is unavailable,
tracking is degraded but core operation continues.

### O.2 Trade-offs

| Approach | Benefit | Trade-off |
|---|---|---|
| Synchronous DB write | strongest durability | adds latency and DB contention |
| Buffered queue | low overhead | possible restart loss |
| Prometheus only | fastest | process-local and no history |
| Hybrid | best balance | requires failure/degradation design |

The hybrid model is recommended.

### O.3 Database contention

- independent session pool;
- batch inserts;
- no core transaction;
- no row lock on the core operation;
- no per-module tracking table.

### O.4 Queue limits

- bounded queue;
- queue full -> drop tracking event, increment failure metric;
- never block the Provider request;
- never retry indefinitely.

### O.5 Worker safety

- no shared process memory;
- no single-worker counter;
- UUID attempt identity;
- database unique key.

## P. Migration & Integration Impact

### P.1 Migration

A future migration will add:

- `provider_request_events`;
- `provider_usage_daily`;
- `provider_quota_snapshots`.

It must be a normal child of the approved current Alembic head. Exact revision
ID and parent are selected during implementation approval.

No existing migration is modified.

### P.2 Source integration

Minimal integration points:

- `app/services/base/football_client.py`;
- a shared provider context module;
- scheduler callback entry;
- API/manual trigger entry;
- cache service hit/miss telemetry;
- admin usage routes;
- monitoring metrics.

No provider endpoint implementation needs separate tracking.

### P.3 Existing behavior

The design does not change:

- request frequency;
- retry count;
- cache TTL;
- scheduler interval;
- provider response handling;
- business transaction ownership.

### P.4 Current worktree

The current worktree contains unrelated staged/unstaged/untracked changes.
No source or migration change is authorized by this design.

## Q. Risks and Trade-offs

1. **Queue loss on restart** — mitigated by attempt start write and
   Prometheus counters.
2. **Database write overhead** — mitigated by bounded queue and batching.
3. **Tracking database outage** — core request continues; observability gap.
4. **Quota header ambiguity** — report UNKNOWN until verified.
5. **Attribution missing** — explicit context required; unknown is visible.
6. **Daily summary lag** — event table remains authoritative.
7. **Retention deletion** — deletion policy is approved and configurable.
8. **High-cardinality metrics** — strict label allowlist.
9. **Migration history** — exact migration parent is determined separately.

## R. Implementation Dependencies

Required before implementation:

1. approve this design;
2. approve a separate implementation plan;
3. verify current Provider response quota headers;
4. verify current Alembic head and target database;
5. approve table names and retention;
6. approve dashboard authorization;
7. approve alert thresholds;
8. verify database capacity and write volume.

No implementation dependency should be inferred from historical usage.

## S. Verification Requirements

### S.1 Counting verification

Verify:

- initial attempt count;
- retry attempt count;
- final outcome;
- logical operation count;
- cache hit exclusion;
- no duplicate attempt IDs.

### S.2 Attribution verification

Verify:

- scheduler job;
- API/manual trigger;
- recovery trigger;
- module/function;
- unknown attribution metric.

### S.3 Database verification

Verify:

- event uniqueness;
- daily summary reconciliation;
- retention;
- quota snapshot source;
- tracking failure behavior.

### S.4 Worker verification

Verify:

- multiple workers do not double-count;
- restart leaves a recoverable `STARTED` event;
- PostgreSQL outage does not break core request.

### S.5 Dashboard verification

Verify:

- request count vs credit use distinction;
- endpoint/module ranking;
- hourly/daily/monthly aggregation;
- admin authorization;
- unknown quota display.

### S.6 Security verification

Verify:

- no API key in events/logs;
- no raw authorization header;
- no sensitive parameters;
- admin-only access.

## T. Final Technical Recommendations

1. Instrument `FootballAPIClient` once at the actual HTTP attempt level.
2. Use `ContextVar` origin context, not call-stack guessing.
3. Store one event per actual attempt with UUID uniqueness.
4. Use fail-open PostgreSQL tracking with immediate Prometheus counters.
5. Keep cache hit/miss telemetry separate from provider request counts.
6. Store only verified quota information; otherwise show UNKNOWN.
7. Use one detailed event table, one daily rollup, and one quota snapshot table.
8. Preserve existing retry, cache, scheduler, and business behavior.
9. Add dashboard and alerts only after measurement is verified.

The design satisfies the required visibility boundary: it establishes reliable
measurement without implementing throttling, blocking, shared budget
enforcement, scheduler changes, or provider request cancellation.
