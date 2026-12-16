# API Usage Tracking & Monitoring — Detailed Implementation Plan

**Plan date:** 2026-12-14
**Status:** Planning only — not implementation authorization
**Authoritative design:** `API_USAGE_TRACKING_MONITORING_FINAL_TECHNICAL_DESIGN.md`

## A. Executive Summary

This plan converts the approved API Usage Tracking & Monitoring design into
file-level implementation tasks.

The implementation is intentionally centered on the existing
`FootballAPIClient`:

- one central HTTP attempt executor;
- one `ContextVar` origin context;
- one PostgreSQL attempt-event sink;
- existing Prometheus infrastructure;
- one daily rollup;
- one quota snapshot table;
- admin-only usage APIs;
- configurable informational alerts.

No source code, migration, database record, container, or external Provider
request is authorized by this plan.

The current repository is not yet ready for implementation:

1. the current `HEAD=4a4af03` does not contain the PT-L1 migration files
   that the current source graph and project database have;
2. the exact API usage migration revision ID is not selected;
3. current Provider quota header semantics are not verified;
4. current request volume is unknown;
5. the isolated test environment is not configured for the required test
   guard.

The plan is therefore **NOT READY — BLOCKING ISSUES** for implementation.
The plan itself is complete and can be approved independently.

## B. Approved Design Reference

The authoritative design is:

- `docs/API_USAGE_TRACKING_MONITORING_FINAL_TECHNICAL_DESIGN.md`

This plan does not change:

- request frequency;
- retry policy;
- cache TTL;
- scheduler interval;
- Provider response behavior;
- synchronization transaction ownership;
- API request blocking or throttling.

The design's three database tables are mandatory:

- `provider_request_events`;
- `provider_usage_daily`;
- `provider_quota_snapshots`.

No additional usage table is proposed.

## C. Existing Codebase Gap Analysis

### C.1 Reusable components

| Component | Reuse |
|---|---|
| `FootballAPIClient` | Central outbound HTTP boundary |
| `FootballAPIResponse` | Existing metadata response contract |
| `_sanitize_endpoint()` | Endpoint normalization |
| `_sanitize_exception_message()` | Secret-safe exception sanitization |
| `_provider_error_code()` | Provider error extraction |
| `_provider_error_message()` | Provider error extraction |
| `app.monitoring` | Existing Prometheus registry |
| `app.db.async_session` | Independent tracking sessions |
| `app.cache` / `CacheService` | Existing cache hit/miss infrastructure |
| `current_active_admin` | Existing admin authorization |
| `app.models.__init__` | Model registration convention |
| `app.main` | Router registration convention |

### C.2 Required modifications

| Existing file | Required change |
|---|---|
| `app/services/base/football_client.py` | Refactor request and metadata paths to one attempt executor; add tracking calls |
| `app/monitoring.py` | Add low-cardinality usage metrics |
| `app/core/config.py` | Add tracking, queue, retention, and alert configuration |
| `app/services/scheduler.py` | Enter provider origin context for scheduled jobs |
| `app/api/deps.py` | Add reusable API request context dependency |
| `app/cache.py` | Reuse existing cache hit/miss metrics and add provider cache context where supported |
| `app/models/__init__.py` | Register new SQLAlchemy models |
| `app/main.py` | Include the admin usage router |

### C.3 Existing responsibilities that remain unchanged

- `FootballAPIClient.request()` remains the public payload-returning method.
- `FootballAPIClient.request_with_metadata()` remains the metadata-returning
  method.
- `Provider` implementations continue to call `client.get()`,
  `client.post()`, or `client.get_with_metadata()`.
- Existing retry counts and behavior remain unchanged.
- Existing scheduler intervals remain unchanged.
- Existing cache TTLs remain unchanged.
- Existing core transactions remain owned by existing services.

### C.4 Multiple Provider clients

The source search found no direct outbound `httpx` request outside
`app/services/base/football_client.py`.

Provider implementations use the central `FootballAPIClient`:

- fixture;
- event;
- statistics;
- lineup;
- H2H;
- odds;
- standing;
- player;
- team;
- coach;
- injury;
- league;
- venue;
- referee.

No separate Provider client integration is required.

### C.5 Current tracking conflict

`request()` and `request_with_metadata()` currently duplicate HTTP attempt
logic. The implementation must refactor both into one private attempt executor
without changing the public contracts.

The current metrics increment only at a terminal outcome. The new attempt
metric must be added separately; existing metrics remain for compatibility.

### C.6 Current database conflict

The current source graph reports one head:

```text
20261213_pt_l1_snapshot
```

The current project database is at that revision.

However, `HEAD=4a4af03` lacks the PT-L1 migration files. The current usage
migration cannot be safely committed until the PT-L1 migration integration
is resolved.

### C.7 Current quota conflict

No verified API-Football quota header names or semantics are available.

The implementation must:

- keep quota extraction disabled until verified;
- report `UNKNOWN`;
- never use the historical 7,500-credit value.

## D. File-by-File Change Plan

### D.1 Existing files to modify

#### `app/services/base/football_client.py`

Modify:

- `FootballAPIClient.request()`
- `FootballAPIClient.request_with_metadata()`
- `FootballAPIClient.get()`
- `FootballAPIClient.get_with_metadata()`
- `FootballAPIClient.post()`

Create within the class:

- `_execute_request_attempt()`
- `_build_attempt_context()`
- `_record_attempt_started()`
- `_record_attempt_outcome()`
- `_extract_verified_quota()`

Preserve:

- `FootballAPIResponse`
- existing public return contracts;
- existing retry loop semantics;
- existing HTTP timeout;
- existing exception sanitization;
- existing Provider error extraction.

No provider wrapper should be changed.

#### `app/monitoring.py`

Add:

- `PROVIDER_HTTP_ATTEMPTS`
- `PROVIDER_RETRY_ATTEMPTS`
- `PROVIDER_TRACKING_FAILURES`
- `PROVIDER_ATTRIBUTION_MISSING`
- `PROVIDER_CACHE_LOOKUPS`
- `PROVIDER_QUOTA_REMAINING`
- `PROVIDER_QUOTA_UNKNOWN`

Keep:

- `PROVIDER_REQUESTS`
- `PROVIDER_DURATION`
- `PROVIDER_RETRIES`

Existing metrics remain compatible.

#### `app/core/config.py`

Add only the configuration required by the approved design:

- tracking enable/disable;
- bounded queue size;
- batch size;
- flush interval;
- event retention days;
- daily summary retention days;
- quota snapshot retention days;
- alert thresholds;
- alert evaluation window;
- quota header allowlist configuration.

Do not hard-code the historical 7,500-credit allocation.

#### `app/services/scheduler.py`

Add a reusable scheduled-job wrapper that enters
`provider_request_context()`:

- trigger type `SCHEDULED`;
- scheduler job ID;
- a new logical operation ID;
- origin module/function.

Apply it to all 13 registered Provider-capable jobs:

- `sync_live_matches`;
- `finalize_due_matches`;
- `recover_league_identities`;
- `sync_daily_fixtures`;
- `repair_daily_matches`;
- `refresh_standings`;
- `refresh_odds`;
- `refresh_lineups`;
- `refresh_events`;
- `refresh_statistics`;
- `refresh_h2h`;
- `refresh_injuries`;
- `sync_squad_auto`.

The wrapper must not alter interval, coalesce, max-instance, or callback
semantics.

#### `app/api/deps.py`

Add:

- `provider_request_context_dependency()`;
- a manual/admin context dependency factory.

The dependency must use the resolved route endpoint's module/function and
request ID. It must not infer origin from endpoint path text.

#### `app/api/admin_player_sync.py`

Enter `MANUAL` provider context for:

- `sync_team_squad_photos`.

#### `app/api/admin_leagues.py`

Enter `MANUAL` provider context for provider-capable admin routes.

#### `app/api/leagues.py`

Enter `USER_TRIGGERED` or `MANUAL` context for:

- top-scorers reads;
- league sync;
- standing sync.

#### `app/api/matches.py`

Enter context for all routes that can call a Provider:

- live match routes;
- fixture/date routes;
- events;
- lineup;
- H2H;
- odds;
- statistics;
- season/date sync;
- manual H2H/odds/lineup/events/statistics sync.

#### `app/api/teams.py`

Enter context for Provider-capable reads:

- team details;
- team statistics;
- any route that can fall through to a Provider call.

#### `app/api/v2/player_contracts.py`

Enter context for:

- top-scorers read;
- squad read when it can fall through to Provider behavior.

#### `app/cache.py`

Preserve existing cache hit/miss metrics. Add provider-specific cache lookup
telemetry only when a provider request context is available.

Do not change cache key or TTL behavior.

#### `app/models/__init__.py`

Import the new provider usage model classes.

#### `app/main.py`

Import and include `admin_provider_usage_router`.

### D.2 New source files

#### `app/services/provider_request_context.py`

Create:

- `ProviderRequestContext` dataclass;
- `provider_request_context()` context manager;
- `get_provider_request_context()`;
- `new_logical_operation_id()`.

The context must preserve `ContextVar` values across async tasks and reset
on exit.

#### `app/services/provider_usage_tracking.py`

Create:

- bounded in-process queue;
- queue producer;
- queue consumer;
- fail-open tracking result;
- event start/outcome write coordinator;
- tracking failure metric integration.

This file is the only tracking persistence coordinator.

#### `app/models/provider_usage.py`

Create SQLAlchemy models:

- `ProviderRequestEvent`;
- `ProviderUsageDaily`;
- `ProviderQuotaSnapshot`.

No existing model is reused for request events.

#### `app/repositories/provider_usage_repository.py`

Create repository classes:

- `ProviderRequestEventRepository`;
- `ProviderUsageDailyRepository`;
- `ProviderQuotaSnapshotRepository`.

Methods:

- start event;
- update event outcome;
- mark stale started events;
- upsert daily rollup;
- latest quota snapshot;
- usage summary/module/endpoint/timeline/error queries.

#### `app/services/provider_usage_service.py`

Create read-side service for dashboard queries and aggregation contracts.

#### `app/services/provider_usage_alert_service.py`

Create configurable alert evaluation:

- high daily usage;
- usage spike;
- quota warning;
- retry ratio;
- failure ratio;
- tracking failure;
- missing quota.

Alerts use structured logs and Prometheus gauges/counters only.

#### `app/schemas/provider_usage.py`

Create Pydantic response schemas for:

- summary;
- module usage;
- endpoint usage;
- timeline;
- quota;
- error usage;
- tracking health.

#### `app/api/admin_provider_usage.py`

Create admin routes:

- `GET /api/admin/provider-usage/summary`;
- `GET /api/admin/provider-usage/modules`;
- `GET /api/admin/provider-usage/endpoints`;
- `GET /api/admin/provider-usage/timeline`;
- `GET /api/admin/provider-usage/quota`;
- `GET /api/admin/provider-usage/errors`;
- `GET /api/admin/provider-usage/health`.

Use `current_active_admin`.

### D.3 New tests

Proposed test files:

- `tests/test_provider_request_context.py`
- `tests/test_provider_usage_tracking.py`
- `tests/test_provider_usage_client_integration.py`
- `tests/test_provider_usage_repository_postgresql.py`
- `tests/test_provider_usage_concurrency_postgresql.py`
- `tests/test_provider_usage_migration.py`
- `tests/test_provider_usage_admin_api.py`
- `tests/test_provider_usage_alert_service.py`
- `tests/test_provider_usage_regression.py`

Tests must use the isolated test database and guard.

## E. Database & Migration Plan

### E.1 Current migration prerequisites

Before creating the usage migration:

1. resolve PT-L1 Git integration;
2. ensure the current accepted head is tracked and reproducible;
3. verify current database revision;
4. verify current source graph has one head;
5. approve the exact migration revision ID.

The exact revision ID must not be invented.

### E.2 Migration strategy

Migration file:

```text
alembic/versions/<approved_revision>_provider_usage_tracking.py
```

The exact revision ID is selected during implementation approval.

The current accepted parent is:

```text
20261213_pt_l1_snapshot
```

This parent is used only after PT-L1 source/migration integration is
confirmed.

The migration creates:

- `provider_request_events`;
- `provider_usage_daily`;
- `provider_quota_snapshots`;
- required indexes;
- required checks;
- required self-foreign-key.

No existing table or migration is modified.

### E.3 `provider_request_events`

Upgrade:

- create table;
- create primary key `attempt_id`;
- create check constraints;
- create self-FK `retry_of_attempt_id`;
- create indexes.

Downgrade:

- drop indexes;
- drop table.

No existing row is modified.

### E.4 `provider_usage_daily`

Upgrade:

- create table;
- create composite primary key;
- create checks for non-negative counts;
- create indexes for time/provider queries.

Downgrade:

- drop table.

### E.5 `provider_quota_snapshots`

Upgrade:

- create table;
- create primary key;
- create check for measurement status;
- create index `(provider, captured_at)`.

Downgrade:

- drop table.

### E.6 Migration safety

The migration must:

- use normal Alembic revision tracking;
- have no `IF NOT EXISTS` guard;
- have no existing-data backfill;
- have no destructive downgrade beyond the three new tables;
- preserve existing application tables.

The migration must be tested:

- clean isolated database;
- supported baseline upgrade;
- existing database upgrade;
- downgrade;
- re-upgrade;
- model/migration consistency.

## F. Phase-by-Phase Implementation Tasks

### Phase 1 — Centralized Request Attribution

Objective:

- establish explicit origin context for every outbound request.

Existing files:

- `app/services/scheduler.py`
- `app/api/deps.py`
- provider-capable API modules.

New files:

- `app/services/provider_request_context.py`

Tasks:

1. add `ProviderRequestContext`;
2. add `provider_request_context()` context manager;
3. add `get_provider_request_context()`;
4. add scheduler wrapper;
5. add API dependency;
6. add manual/recovery context entry;
7. add missing-context metric.

Acceptance:

- every scheduled/API/manual/recovery request has explicit context;
- context resets after exit;
- async tasks preserve context;
- missing context is visible and not guessed.

Rollback:

- remove context entry; central client continues with `UNKNOWN`.

### Phase 2 — Centralized FootballAPIClient Instrumentation

Objective:

- count every actual HTTP attempt exactly once.

Existing files:

- `app/services/base/football_client.py`
- `app/providers/base/football_api_client.py` only if protocol annotations
  require adjustment.

New files:

- none beyond Phase 1 tracking types.

Tasks:

1. extract one private `_execute_request_attempt()`;
2. preserve public `request()` and `request_with_metadata()` contracts;
3. generate attempt ID;
4. start/outcome tracking calls;
5. separate retry attempt IDs;
6. preserve HTTP status/error behavior;
7. sanitize endpoint/parameters;
8. emit metrics once.

Acceptance:

- initial request is attempt 1;
- retries are attempts 2+;
- no attempt is counted twice;
- public response contract is unchanged;
- tracking failure does not affect Provider response.

Rollback:

- restore public request methods to prior behavior;
- keep no tracking writes.

### Phase 3 — PostgreSQL Usage Event Storage

Objective:

- persist attempt events and allowlisted quota fields.

Existing files:

- `app/models/__init__.py`
- `app/core/config.py`
- `app/db/__init__.py` only if session factory changes are required.

New files:

- `app/models/provider_usage.py`
- `app/repositories/provider_usage_repository.py`
- `app/services/provider_usage_tracking.py`
- migration.

Tasks:

1. create model/repository;
2. create migration;
3. create bounded queue;
4. create independent session writes;
5. create start/outcome update;
6. create stale-start recovery;
7. create retention job;
8. create fail-open error handling.

Acceptance:

- one event per actual attempt;
- unique `attempt_id`;
- retry relationship retained;
- core operation succeeds if tracking database fails;
- stale started events become `UNKNOWN_OUTCOME`.

Rollback:

- disable tracking configuration;
- app rollback before migration downgrade;
- migration downgrade removes only the three new tables.

### Phase 4 — Prometheus Metrics Integration

Objective:

- add low-cardinality real-time metrics.

Existing files:

- `app/monitoring.py`
- `app/services/base/football_client.py`
- `app/cache.py`.

Tasks:

1. add attempt/retry/error/duration metrics;
2. add attribution-missing metric;
3. add tracking-failure metric;
4. add cache lookup metric;
5. enforce label allowlist;
6. keep existing metrics compatible.

Acceptance:

- no high-cardinality labels;
- metrics reconcile with event attempts;
- cache hits are not Provider attempts;
- tracking failure is visible.

Rollback:

- disable new metric labels/series without changing request behavior.

### Phase 5 — Daily Usage Aggregation & Quota Snapshots

Objective:

- produce durable daily/module/endpoint summaries.

Existing files:

- `app/core/config.py`
- `app/services/provider_usage_tracking.py`.

New files:

- repository/service methods from Phase 3.

Tasks:

1. create daily rollup job;
2. reconcile event attempts to daily counts;
3. persist quota snapshots;
4. keep `UNKNOWN` status;
5. distinguish request count, verified quota, estimated credit, unknown.

Acceptance:

- daily summary reconciles to event table;
- no estimated credit is displayed as verified;
- missing quota remains `UNKNOWN`.

Rollback:

- disable rollup; event table remains source of truth.

### Phase 6 — Admin Usage API

Objective:

- expose authorized usage data.

Existing files:

- `app/api/deps.py`
- `app/main.py`

New files:

- `app/schemas/provider_usage.py`
- `app/services/provider_usage_service.py`
- `app/api/admin_provider_usage.py`

Tasks:

1. add summary route;
2. add module route;
3. add endpoint route;
4. add timeline route;
5. add quota route;
6. add error route;
7. add health route;
8. enforce admin auth.

Acceptance:

- admin authorization is required;
- request counts are separate from credit values;
- unknown quota is explicit;
- no secret or raw parameter is returned.

Rollback:

- remove router include; no core behavior changes.

### Phase 7 — Alerting & Operational Monitoring

Objective:

- inform operators without changing synchronization.

Existing files:

- `app/core/config.py`
- `app/monitoring.py`
- `app/services/scheduler.py` only if the alert evaluator is scheduled.

New files:

- `app/services/provider_usage_alert_service.py`.

Tasks:

1. add configurable thresholds;
2. evaluate high usage/spike;
3. evaluate retry/failure ratio;
4. evaluate quota warning;
5. evaluate tracking failure/missing quota;
6. emit structured log and metric;
7. never block or disable requests.

Acceptance:

- alert evaluation is informational;
- thresholds are configurable;
- no Provider request behavior changes.

Rollback:

- disable alert evaluation.

### Phase 8 — Integration & Production Verification

Objective:

- verify end-to-end tracking.

Tasks:

1. verify all Provider paths;
2. verify scheduler context;
3. verify manual/API context;
4. verify retry counting;
5. verify cache hit exclusion;
6. verify database failure behavior;
7. verify worker restart;
8. verify concurrent workers;
9. verify admin API;
10. verify retention.

Acceptance:

- event attempts reconcile to metrics;
- no double-counting;
- core synchronization remains unchanged;
- tracking failures are fail-open.

## G. Dependency Graph

```text
PT-L1 Git/migration integration
  -> usage migration parent
  -> usage models/repository

ProviderRequestContext
  -> scheduler/API context
  -> FootballAPIClient instrumentation

FootballAPIClient instrumentation
  -> Prometheus metrics
  -> tracking queue

Usage models/repository
  -> tracking queue
  -> daily aggregation
  -> quota snapshots

Daily aggregation + quota snapshots
  -> usage service
  -> admin API

Prometheus + usage service
  -> alert service
  -> dashboard/monitoring
```

Blocking dependencies:

- PT-L1 migration integration;
- exact migration revision ID;
- current target database revision;
- quota header verification;
- isolated test environment.

Parallelizable tasks:

- context module;
- model/repository design;
- metrics definitions;
- admin schema contracts;
- unit test scaffolding.

No phase should begin until the migration parent and target database state
are approved.

## H. Test Strategy

### H.1 Unit tests

Test:

- context lifecycle/reset;
- async context propagation;
- missing context;
- attempt ID generation;
- retry relationship;
- parameter sanitization;
- endpoint normalization;
- error classification;
- fail-open tracking;
- metrics label allowlist;
- daily aggregation;
- quota UNKNOWN behavior;
- alert threshold configuration.

### H.2 Integration tests

Test:

- `request()` instrumentation;
- `request_with_metadata()` instrumentation;
- public response contract;
- independent tracking session;
- event start/outcome update;
- model/migration consistency;
- Prometheus metrics;
- admin API authorization;
- cache hit exclusion.

### H.3 Failure tests

Test:

- tracking database unavailable;
- queue full;
- queue flush failure;
- Provider timeout;
- retry sequence;
- worker interruption;
- missing context;
- missing quota;
- unexpected Provider response;
- Prometheus unavailable.

### H.4 Concurrency tests

Test:

- simultaneous Provider requests;
- multiple workers;
- duplicate attempt insertion;
- concurrent daily aggregation;
- stale start recovery;
- no systematic double-counting.

### H.5 Regression tests

Run existing:

- `tests/test_football_api_client_diagnostics.py`
- `tests/test_phase7_observability.py`
- `tests/test_scheduler_runtime.py`
- `tests/test_cache_hardening.py`
- live match, fixture, event, odds, lineup, standing, H2H, player, team,
  coach, injury, and squad tests.

All database tests must use the isolated test database and guard.

### H.6 Verification commands

After isolated environment approval:

```text
python -m pytest -q tests/test_provider_request_context.py
python -m pytest -q tests/test_provider_usage_tracking.py
python -m pytest -q tests/test_provider_usage_client_integration.py
python -m pytest -q tests/test_provider_usage_repository_postgresql.py
python -m pytest -q tests/test_provider_usage_concurrency_postgresql.py
python -m pytest -q tests/test_provider_usage_admin_api.py
python -m pytest -q tests/test_provider_usage_migration.py
python -m pytest -q tests/test_football_api_client_diagnostics.py
python -m pytest -q tests/test_phase7_observability.py
python -m pytest -q tests/test_scheduler_runtime.py
python -m pytest -q tests/test_cache_hardening.py
```

No test command is authorized by this plan.

## I. Failure Handling & Recovery Plan

### I.1 Provider succeeds, tracking fails

- Provider response remains unchanged;
- Prometheus attempt/outcome is emitted;
- tracking failure metric increments;
- event may be missing;
- dashboard reports degraded tracking.

### I.2 Provider timeout/retries

- one event per attempt;
- retry relationship retained;
- failed attempts remain failed;
- final outcome is last attempt.

### I.3 Worker restart

- `STARTED` event may remain;
- recovery marks stale event `UNKNOWN_OUTCOME`;
- no success is inferred.

### I.4 Multiple workers

- attempt UUID is unique;
- database unique key prevents duplicate event;
- no shared memory counter.

### I.5 PostgreSQL unavailable

- tracking queue fails open;
- core Provider request continues;
- Prometheus remains immediate evidence;
- tracking degradation is visible.

### I.6 Redis unavailable

- cache lookup fails;
- Provider request may proceed;
- cache hit/miss telemetry is degraded;
- Provider attempt tracking remains independent.

### I.7 Prometheus unavailable

- PostgreSQL event tracking continues;
- dashboard remains available;
- metrics gap is reported.

### I.8 Missing quota

- status `UNKNOWN`;
- no remaining balance is estimated;
- alert reports missing quota information.

### I.9 Missing attribution

- origin fields `UNKNOWN`;
- attribution missing metric increments;
- no module is guessed.

### I.10 Queue limits

- bounded queue;
- queue full -> drop event and increment failure metric;
- never block Provider request;
- never retry indefinitely.

## J. Deployment & Rollback Plan

### J.1 Pre-deployment

1. resolve PT-L1 migration integration;
2. verify target database revision/schema;
3. verify isolated test database;
4. verify Provider quota header source;
5. approve exact migration revision ID;
6. verify current worktree preservation.

### J.2 Deployment sequence

1. deploy migration to isolated test database;
2. verify clean and existing upgrade;
3. deploy API container;
4. deploy worker container;
5. verify tracking metrics;
6. verify event persistence;
7. verify admin API;
8. verify no Provider behavior change.

The migration is deployed before application code so the application can
write events immediately.

### J.3 Rollback

1. stop new tracking deployment;
2. roll API/worker application back;
3. verify no process requires the new tables;
4. downgrade migration only after application rollback;
5. preserve event data if the migration is not downgraded.

Downgrade permanently removes usage event/history tables.

### J.4 Production restrictions

No Production migration, deployment, container restart, or Provider request
is authorized by this plan.

## K. Performance & Resource Estimates

Current Provider request volume is unknown. No current daily/monthly usage
is asserted.

### K.1 Event volume formula

```text
attempts = logical operations × average attempts per operation
```

For retries:

```text
retry attempts = failed attempts before final outcome
```

### K.2 Planning ranges

Because actual volume is unknown, implementation load tests should cover:

- 1,000 attempts/day;
- 10,000 attempts/day;
- 100,000 attempts/day.

These are test ranges, not current usage claims.

### K.3 Storage

Detailed events are retained 30 days by default.

Expected storage growth is:

```text
attempts/day × 30 × average event row size
```

The exact row size must be measured after migration.

### K.4 Database writes

One attempt produces:

- one start write;
- one outcome update.

The queue batches writes but does not remove the two lifecycle writes.

### K.5 Prometheus cardinality

The label allowlist prevents:

- request IDs;
- logical operation IDs;
- Player/Match/Team IDs;
- raw parameters.

### K.6 Memory

The queue is bounded by configuration.

Queue full behavior:

- drop event;
- increment tracking failure metric;
- never block core request.

## L. Risk Register

| Risk ID | Risk | Likelihood | Impact | Severity | Mitigation |
|---|---|---|---|---|---|
| API-IMP-01 | PT-L1 migration provenance prevents safe usage migration parent | High | High | CRITICAL | Resolve PT-L1 Git integration before migration |
| API-IMP-02 | Exact revision ID not selected | High | High | CRITICAL | Approve exact revision ID during implementation |
| API-IMP-03 | Attempt double-counting | Medium | High | HIGH | One central executor, UUID, unique key |
| API-IMP-04 | Missing attribution | Medium | High | HIGH | Explicit context, UNKNOWN metric |
| API-IMP-05 | Tracking persistence failure affects core request | Low | High | HIGH | Fail-open queue and independent session |
| API-IMP-06 | Worker restart loses queued event | Medium | Medium | HIGH | Attempt start write and stale recovery |
| API-IMP-07 | Database write overhead | Medium | Medium | MEDIUM | Bounded queue, batching, independent pool |
| API-IMP-08 | Async session leak | Low | High | HIGH | session context manager and lifecycle tests |
| API-IMP-09 | ContextVar propagation error | Medium | High | HIGH | async propagation tests |
| API-IMP-10 | High-cardinality metrics | Medium | Medium | MEDIUM | strict label allowlist |
| API-IMP-11 | Incorrect quota interpretation | Medium | High | HIGH | verified allowlist only, UNKNOWN otherwise |
| API-IMP-12 | Migration conflict | Medium | High | HIGH | exact parent, heads/history, clean checkout |
| API-IMP-13 | Retention deletes required history | Low | Medium | MEDIUM | configurable retention and approved cleanup |
| API-IMP-14 | Cache hit counted as Provider request | Low | High | HIGH | central client-only attempt events |
| API-IMP-15 | Current test environment unavailable | High | High | HIGH | isolated guard and approved credentials |

## M. Acceptance Criteria

Implementation is acceptable only when:

1. every actual outbound request passes the central attempt executor;
2. initial request and retry attempts are separately counted;
3. cache hits are excluded;
4. logical operation ID is distinct from attempt ID;
5. context is propagated through async scheduler/API/recovery paths;
6. missing attribution is visible;
7. event attempts are unique across workers;
8. tracking persistence failure does not fail core synchronization;
9. PostgreSQL event/repository/model/migration consistency passes;
10. daily rollups reconcile to event attempts;
11. quota remains `UNKNOWN` unless verified;
12. Prometheus labels are low-cardinality;
13. admin routes require admin authorization;
14. no API key or sensitive parameter is persisted;
15. no existing synchronization behavior changes;
16. clean checkout and migration graph are reproducible;
17. no Production database or container is changed.

## N. Implementation Checklist

- [ ] Resolve PT-L1 Git/migration integration.
- [ ] Verify current target database revision.
- [ ] Approve exact usage migration revision ID.
- [ ] Verify Provider quota header semantics or keep UNKNOWN.
- [ ] Verify isolated test environment.
- [ ] Add request context module.
- [ ] Add scheduler/API context entry.
- [ ] Refactor central client.
- [ ] Add tracking queue/sink.
- [ ] Add models/repository/migration.
- [ ] Add metrics.
- [ ] Add daily aggregation.
- [ ] Add quota snapshots.
- [ ] Add admin API.
- [ ] Add alert evaluator.
- [ ] Add unit/integration/concurrency tests.
- [ ] Verify clean checkout.
- [ ] Verify deployment and rollback.

## O. Final Implementation Readiness Verdict

**NOT READY — BLOCKING ISSUES**

The plan is complete, but implementation cannot begin safely because:

1. current `HEAD` does not contain the PT-L1 migration files;
2. exact usage migration revision ID and parent are not approved;
3. current Provider quota header semantics are not verified;
4. current request volume is unknown;
5. isolated test credentials/environment are unavailable.

These blockers are prerequisites, not reasons to bypass the design.

No implementation approval is granted by this plan.
