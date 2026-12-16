# API Usage Tracking & Monitoring — Current Status Report

**Review date:** 2026-12-15  
**Review mode:** Read-only source, test, documentation, and live database review  
**Scope:** API Usage Tracking & Monitoring implementation only

## 1. Executive Summary

The implementation is now past the Phase 1-3 foundation and is partially
complete.

Verified current implementation includes:

- A task-local `ContextVar` request-origin model with `UNATTRIBUTED`
  fallback.
- API and scheduled-job attribution dependencies.
- Central outbound attempt instrumentation in `FootballAPIClient`.
- Separate events for actual HTTP attempts and retry attempts.
- A `ProviderRequestEvent` model, repository, migration, and independent
  persistence session.
- API and Worker default observer startup wiring.
- A live `fover_db` revision at `20261215_api_usage_tracking`.
- A live `public.provider_request_events` table with persisted application
  events.
- Existing Prometheus provider request/retry/duration metrics.

Verified live database evidence found 176 event rows at the time of review:

- 117 attempt-number 1 rows;
- 30 attempt-number 2 rows;
- 29 attempt-number 3 rows;
- 27 `HTTP_SUCCESS` rows;
- 92 `TIMEOUT` rows;
- 57 `TRANSPORT_ERROR` rows;
- 176 rows with `quota_measurement_status='UNKNOWN'`;
- Worker-scheduler origins only in the reviewed live distribution:
  `sync_live_matches` and `refresh_injuries`.

Not implemented or only source-level are:

- `provider_usage_daily`;
- `provider_quota_snapshots`;
- verified quota extraction;
- daily rollup generation;
- admin usage reporting API;
- configurable usage/quota alerts;
- dedicated origin-attributed request metrics.

The isolated PostgreSQL test remains blocked because
`TRANSFER_AUDIT_TEST_DATABASE_URL` and the other approved test variables are
unset.

## 2. Overall Completion Status

**Overall verdict: `IMPLEMENTATION PARTIALLY COMPLETE`**

The core ledger pipeline is implemented and live runtime evidence confirms
Worker scheduler attempts are persisted. The remaining implementation is
primarily reporting and monitoring: daily aggregation, quota snapshots,
admin APIs, and alerts. Real-time isolated PostgreSQL repository verification
is also not fully proven.

No numeric completion percentage is claimed because there is no approved
quantitative completion formula for these phases.

## 3. Component-by-Component Status Table

| Component | Status | Evidence |
|---|---|---|
| ContextVar request attribution | `IMPLEMENTED AND VERIFIED` | Task-local context, nested restore, async isolation, and fallback are implemented and covered by passing mock tests |
| API route attribution | `IMPLEMENTED BUT NOT FULLY VERIFIED` | Dependency exists and is attached to selected API/v2/admin routers; no live API-origin event was observed in the reviewed database sample |
| Scheduler job attribution | `IMPLEMENTED AND VERIFIED` | 13 scheduler callbacks use `provider_request_context_for_scheduler`; live event rows show scheduler module, function, job, and `SCHEDULED` type |
| Central HTTP attempt instrumentation | `IMPLEMENTED AND VERIFIED` | Both public request methods use `_execute_http_attempt()` and emit one event per HTTP attempt |
| Retry numbering/relationships | `IMPLEMENTED AND VERIFIED` | Passing tests cover sequence/relationships; live rows show attempt numbers 1-3 |
| Cache hit exclusion | `PARTIALLY IMPLEMENTED` | Central instrumentation is only inside the HTTP client, so cache hits do not create HTTP events; cache-hit attribution is not explicitly counted or exposed |
| `ProviderRequestEvent` model | `IMPLEMENTED AND VERIFIED` | Model exists and live 31-column schema matches the migration |
| Migration and live schema | `IMPLEMENTED AND VERIFIED` | Live revision is target, table exists, constraints/indexes match; migration identity is verified |
| Repository | `IMPLEMENTED AND VERIFIED` | Source implementation exists; mock repository tests pass; live table receives events |
| Independent-session persistence | `IMPLEMENTED AND VERIFIED` | Persistence service uses `async_session()` and commits independently |
| Fail-open persistence | `IMPLEMENTED AND VERIFIED` | Persistence exceptions are caught and logging is fail-open; mock test passes |
| API startup observer | `IMPLEMENTED BUT NOT FULLY VERIFIED` | Lifespan wiring exists; live API-origin events were not observed |
| Worker startup observer | `IMPLEMENTED AND VERIFIED` | Worker wiring exists and live scheduler-origin rows show Worker persistence |
| Actual request counts | `IMPLEMENTED AND VERIFIED` | Live ledger rows and live origin/outcome counts are available |
| Retry counts | `IMPLEMENTED AND VERIFIED` | `attempt_number` and `retry_of_attempt_id` are stored; live rows show retry attempts |
| Origin breakdown | `IMPLEMENTED AND VERIFIED` | Live data distinguishes scheduler module/function/job; API-origin runtime is not yet confirmed |
| Endpoint breakdown | `IMPLEMENTED AND VERIFIED` | Endpoint is stored and live rows show `/fixtures` and `/injuries` |
| Success/failure tracking | `IMPLEMENTED AND VERIFIED` | Outcome and failure category are persisted |
| Provider quota/credits | `BLOCKED` | All live rows intentionally remain `UNKNOWN`; no verified provider header semantics or credit mapping exists |
| Prometheus provider metrics | `IMPLEMENTED BUT NOT FULLY VERIFIED` | Existing method/path/status/retry/duration metrics exist and are used by the client; no origin-attributed attempt metric and no dedicated tracking-failure metric |
| Daily usage aggregation | `NOT IMPLEMENTED` | No `provider_usage_daily` model/repository/job exists |
| Usage rollups | `NOT IMPLEMENTED` | No rollup implementation or rollup test was found |
| Admin usage dashboard API | `NOT IMPLEMENTED` | No usage API/router is present |
| Configurable alerts | `NOT IMPLEMENTED` | No usage or quota alert configuration exists |
| Quota monitoring | `BLOCKED` | Quota snapshot table and extraction are absent; provider semantics are unverified |
| Operational error monitoring | `PARTIALLY IMPLEMENTED` | Existing HTTP/provider and scheduler metrics/logging exist, but tracking-specific health metrics are absent |
| Isolated PostgreSQL integration | `BLOCKED` | 2 PostgreSQL test cases skip due unset dedicated test URL/environment |

## 4. Verified Implementation Evidence

### Source and schema

- `app/services/provider_request_context.py` implements `ContextVar`,
  nested restore, `UNATTRIBUTED`, scheduler attribution, and async isolation.
- `app/services/base/football_client.py` centralizes outbound requests and
  emits one event for each actual attempt.
- `app/models/provider_request_event.py`,
  `app/repositories/provider_request_event_repository.py`, and
  `app/services/provider_request_persistence.py` implement the event ledger.
- `alembic/versions/20261215_api_usage_tracking.py` creates the event table,
  primary key, self-FK, checks, and five lookup indexes.
- `app/main.py` configures the persistence observer in API lifespan startup.
- `worker.py` configures it before scheduler startup.
- `app/models/__init__.py` registers `ProviderRequestEvent`.

### Live database

Read-only evidence from `fover_db` established:

- Revision: `20261215_api_usage_tracking`.
- Table exists with 31 columns.
- Live constraints and indexes match the migration/model.
- 176 event rows exist at review time.
- The live origin breakdown is currently limited to:
  - `_sync_live_matches_job`;
  - `_refresh_injuries_job`.
- All live rows have `quota_measurement_status='UNKNOWN'`.

This confirms that the Worker persistence pipeline currently writes real
scheduler events. It does not prove all API routes or all Provider modules
have live-origin coverage.

## 5. Incomplete Components

1. `provider_usage_daily` is absent.
2. `provider_quota_snapshots` is absent.
3. No verified quota-header or account-balance extraction exists.
4. No daily usage rollup job or repository exists.
5. No admin usage dashboard API exists.
6. No usage/quota alerting exists.
7. No dedicated attempt-level Prometheus metric exists for origin or
   logical operation.
8. No live API-origin event was observed in the current database sample.
9. Cache-hit usage and cache attribution reporting are not implemented as an
   explicit usage feature.

## 6. Current Blockers

### B1: Real isolated PostgreSQL integration is not configured

The two PostgreSQL tests in
`tests/test_provider_request_event_postgresql.py` skip because
`TRANSFER_AUDIT_TEST_DATABASE_URL` is unset. This prevents isolated proof of:

- repository persistence;
- duplicate suppression;
- schema/index behavior;
- database-level retry relationships.

Live project database evidence compensates for some runtime persistence
verification but does not replace the isolated test database.

### B2: Provider quota semantics are unverified

No verified API-Football quota-header names or account-credit semantics are
available. All quota fields therefore remain `UNKNOWN`, as required.

### B3: Reporting layer is absent

The attempt ledger is the only completed database feature. The design's daily
rollups and admin/reporting surfaces do not exist.

## 7. Tests Actually Executed and Results

A targeted read-only-safe test run was executed:

```text
pytest -c /dev/null tests/test_football_api_client_diagnostics.py tests/test_provider_request_event_postgresql.py -q
```

Result:

- 30 tests passed.
- 2 PostgreSQL tests skipped.
- 3 Pydantic deprecation warnings.

The passing tests cover context behavior, HTTP attempt instrumentation,
retry events, fail-open persistence, repository SQL construction,
duplicate/invalid identity mock behavior, migration source structure, and
startup observer configuration.

They do not prove:

- live isolated PostgreSQL persistence;
- live API-origin attribution;
- live quota values;
- daily aggregation;
- dashboard APIs;
- alerting.

Existing reports also describe mock-only and source-verification work; those
results were treated as historical evidence, not as additional runtime passes.

## 8. Differences Between Documentation and Actual Code

### Phase 3 implementation report

The report says the migration was not executed and the project database
remained at `20261213_pt_l1_snapshot`. Current runtime evidence contradicts
that statement:

- current database: `fover_db`;
- current revision: `20261215_api_usage_tracking`;
- table exists;
- event rows are being persisted.

The report's migration and source description is otherwise consistent with
the migration file.

### Phase 3 database integration report

This report is closer to current runtime state but records 9 rows. The live
table now has 176 rows. It correctly documents unknown quota status and the
missing isolated test environment.

### Phase 1 and Phase 2 reports

The Phase 1 and Phase 2 implementation descriptions match the current source:

- `ContextVar` attribution exists;
- scheduler/API context dependencies exist;
- actual-attempt instrumentation exists;
- public request contracts remain centralized.

### Final technical design and implementation plan

The design and plan correctly require three usage tables and future reporting
components, but implementation stopped after the attempt-event ledger:

- event table implemented;
- usage-daily table absent;
- quota-snapshot table absent;
- rollups/admin/alerts absent.

## 9. Remaining Work

In implementation order:

1. Restore an approved isolated PostgreSQL test environment and run the
   event repository/schema tests.
2. Implement and verify `provider_usage_daily`.
3. Implement the daily rollup/scheduler job.
4. Implement provider quota snapshot support only after verified quota
   semantics are available.
5. Implement the admin usage dashboard API.
6. Implement configurable informational alerts.
7. Add dedicated low-cardinality tracking and origin metrics.
8. Verify API-origin propagation with live or isolated integration evidence.

## 10. Recommended Single Next Step

**Next task: implement and verify `provider_usage_daily` aggregation from the
persisted attempt ledger.**

This is the smallest implementation step that moves beyond the ledger and
creates a durable reporting foundation. It should use the existing event
schema, preserve actual HTTP attempt counts and retry counts, and not invent
quota/credit data.

## Final Verdict

**IMPLEMENTATION PARTIALLY COMPLETE**
