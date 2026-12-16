# API Usage Phase 4 — Daily Aggregation Implementation Report

**Implementation date:** 2026-12-15  
**Scope:** Phase 4 daily usage aggregation only  
**Migration status:** Migration created; not applied

## 1. Implementation Summary

Phase 4 daily usage aggregation has been implemented according to the approved
plan.

The implementation adds:

- `ProviderUsageDaily` SQLAlchemy model.
- Alembic migration `20261215_provider_usage_daily`.
- `ProviderUsageDailyRepository`.
- `ProviderUsageDailyAggregationService`.
- UTC date-range and recent-date recovery entry points.
- Recompute-by-date aggregation using a transaction.
- PostgreSQL transaction-scoped advisory locking.
- APScheduler registration for `aggregate_provider_usage_daily`.
- Focused mock/unit and PostgreSQL test coverage.

The implementation does not make Provider API-Football requests, estimate
credits, parse quota, or create quota snapshot/dashboard/alert components.

## 2. Files Created and Modified

### Created

- `app/models/provider_usage_daily.py`
- `app/repositories/provider_usage_daily_repository.py`
- `app/services/provider_usage_daily_aggregation_service.py`
- `alembic/versions/20261215_provider_usage_daily.py`
- `tests/test_provider_usage_daily.py`
- `tests/test_provider_usage_daily_postgresql.py`

### Modified

- `app/models/__init__.py`
  - registered `ProviderUsageDaily`.
- `app/services/scheduler.py`
  - registered the UTC daily aggregation job;
  - added recent-date recovery execution and failure handling;
  - added the job to `EXPECTED_JOB_IDS`.
- `tests/test_scheduler_runtime.py`
  - added the new scheduler job to the expected set and concurrency assertions.

No operational migration was applied. No database record or schema was
modified during implementation or testing.

## 3. Database Model and Migration Details

### Model

`ProviderUsageDaily` uses the approved composite primary key:

```text
(usage_date, provider, endpoint, origin_module, trigger_type)
```

Implemented fields include:

- usage date;
- provider;
- endpoint;
- origin module;
- trigger type;
- attempt count;
- retry count;
- success count;
- failure count;
- HTTP error count;
- timeout count;
- transport error count;
- invalid response count;
- duration sum and maximum;
- unknown quota attempt count;
- created and updated timestamps.

The model has:

- non-negative count constraints;
- success/failure reconciliation constraint;
- failure/outcome reconciliation constraint;
- trigger vocabulary constraint;
- usage/provider, usage/origin, and usage/endpoint indexes.

No credit or provider quota value is stored.

### Migration

Migration identity:

```text
revision = "20261215_provider_usage_daily"
down_revision = "20261215_api_usage_tracking"
```

The migration creates `provider_usage_daily`, its composite primary key,
constraints, and three indexes.

The migration:

- does not modify existing event data;
- does not backfill the table;
- downgrades by dropping only `provider_usage_daily`.

Alembic graph verification found exactly one head:

```text
20261215_provider_usage_daily
  parent: 20261215_api_usage_tracking
```

The migration was not executed against `fover_db`.

## 4. Aggregation Logic

The repository recomputes one UTC date per transaction:

1. delete existing rows for that date;
2. aggregate matching `provider_request_events`;
3. insert the recomputed dimensions and totals.

The source query uses:

```text
(started_at AT TIME ZONE 'UTC')::date
```

and `started_at`, not `created_at`, as the daily attribution timestamp.

Counting rules:

- one ledger row equals one actual HTTP attempt;
- `attempt_number > 1` equals a retry;
- `HTTP_SUCCESS` equals success;
- all remaining existing outcomes equal failure;
- outcome-specific counts reconcile to failure count;
- cache hits are excluded because they do not enter the ledger;
- quota unknown rows are counted only in the unknown-attempt counter.

No logical operation is counted as an HTTP attempt.

## 5. Idempotency and Concurrency Protection

Aggregation is recomputing rather than append-only.

For each date:

- existing rows are deleted and regenerated in one transaction;
- reruns do not add duplicate rows;
- stale dimension groups are removed;
- an empty date produces no synthetic groups.

Concurrency protection has two layers:

- APScheduler `max_instances=1`;
- PostgreSQL transaction-scoped advisory locking by
  `fover:sync:usage_daily:<UTC-date>`.

The lock uses Fover's existing `pg_try_advisory_xact_lock` and
`hashtextextended` resource-lock convention.

Lock contention skips recomputation for that date. Service and repository SQL
execute in the transaction, and the service commits only after successful
recomputation. A SQL failure raises and rolls back the transaction.

## 6. Scheduler Integration

A new job was registered:

```text
id="aggregate_provider_usage_daily"
trigger=UTC CronTrigger(hour=0, minute=10)
max_instances=1
coalesce=True
misfire_grace_time=3600
```

Each run reaggregates the current UTC date and the preceding 7 UTC dates.
This provides recovery for late events and normal missed executions.

The job:

- uses only local `provider_request_events`;
- does not call `FootballAPIClient`;
- does not make API-Football requests;
- does not alter existing live synchronization schedules;
- increments existing scheduler success/error metrics.

## 7. Tests Executed and Actual Results

### Phase 4 and scheduler test run

Command:

```text
python -m pytest -c /dev/null tests/test_provider_usage_daily.py tests/test_provider_usage_daily_postgresql.py tests/test_scheduler_runtime.py -q
```

Actual result:

- `19 passed`
- `1 skipped`
- `3 Pydantic deprecation warnings`

The skipped test is the dedicated PostgreSQL integration test.

### Existing API Usage regression run

Command:

```text
python -m pytest -c /dev/null tests/test_football_api_client_diagnostics.py tests/test_provider_request_event_postgresql.py -q
```

Actual result:

- `30 passed`
- `2 skipped`
- `3 Pydantic deprecation warnings`

Both skips are isolated PostgreSQL tests requiring approved environment values.

### Additional verification

- Python compile check passed for all Phase 4 source/test/migration files.
- Alembic graph verification passed and produced one head.
- Alembic migration parent-chain verification passed.

## 8. PostgreSQL Integration Status

**BLOCKED — APPROVED ISOLATED ENVIRONMENT UNAVAILABLE**

The dedicated PostgreSQL test URL is unset:

- `TRANSFER_AUDIT_TEST_DATABASE_URL`

The new PostgreSQL test is designed to use the approved
`fover_transfer_audit_test` database and will skip if configuration is absent.

The test guard was not modified or bypassed.

Confirmed by source and unit tests:

- migration structure;
- UTC SQL grouping;
- retry/success/failure SQL filters;
- unknown-quota filter;
- delete-and-reinsert recomputation;
- service lock and rollback behavior;
- scheduler registration.

Not yet confirmed by real PostgreSQL execution:

- physical migration shape;
- real aggregate insert results;
- concurrent lock behavior;
- database transaction rollback;
- late-event rerun behavior;
- empty-day cleanup.

The operational `fover_db` was not used for tests or migration execution.

## 9. Known Limitations

1. Isolated PostgreSQL integration remains blocked.
2. No migration backfill was executed.
3. No live or historical rollup rows were generated.
4. No admin API or reporting output was added.
5. Quota information remains intentionally unknown.
6. The UTC rollup does not expose Myanmar-local date conversion.
7. The model stores no `origin_function` or `scheduler_job` breakdown.

## 10. Remaining Work

No Phase 5 implementation is included.

Before Phase 4 can be operationally verified:

1. Restore approved isolated PostgreSQL test environment.
2. Run `test_provider_usage_daily_postgresql.py`.
3. Apply the migration only through the normal approved deployment process.
4. Run the aggregation service against a dedicated or approved database.
5. Verify real daily totals against source ledger events.
6. Perform explicit historical backfill only if separately approved.

## 11. Final Verdict

**IMPLEMENTATION COMPLETE WITH TEST LIMITATIONS**
