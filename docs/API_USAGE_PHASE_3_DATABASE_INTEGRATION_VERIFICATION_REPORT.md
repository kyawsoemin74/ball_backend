# API Usage Tracking — Phase 3 Database Integration Verification Report

**Verification date:** 2026-12-15
**Mode:** Read-only database and source verification
**Final verdict:** **PASS WITH LIMITATIONS — PARTIAL VERIFICATION**

## 1. Executive Summary

Phase 3 database integration is verified at the source and operational-project-
database levels, with one important limitation:

- The source Alembic graph has one head:
  `20261215_api_usage_tracking`.
- The project database `fover_db` is currently at the same revision.
- The project database contains `public.provider_request_events`.
- The current read-only recheck found 31 columns and 9 rows.
- All 9 rows currently have `quota_measurement_status='UNKNOWN'`.
- The model, migration, repository, and persistence observer are internally
  consistent for the implemented Phase 3 fields and behavior.
- The database constraints and lookup indexes match the approved Phase 3
  migration.
- The API and Worker startup paths configure the persistence observer.
- Real isolated PostgreSQL integration tests were not executed because the
  fail-closed test guard cannot be satisfied in the current process.

This verification did not execute a migration, write database records,
restart containers, change credentials, alter environment variables, change
Git state, or make a live Provider request.

The prior Phase 3 implementation report is stale on one critical point. It
claimed that the project database remained at
`20261213_pt_l1_snapshot` and that the event table was absent. The current
project database is instead at `20261215_api_usage_tracking` and contains
the event table.

## 2. Verification Scope and Evidence Classes

### 2.1 Source evidence

The following current repository files were inspected:

- `app/services/base/football_client.py`
- `app/services/provider_request_persistence.py`
- `app/repositories/provider_request_event_repository.py`
- `app/models/provider_request_event.py`
- `app/models/__init__.py`
- `app/db/__init__.py`
- `app/main.py`
- `worker.py`
- `alembic/versions/20261215_api_usage_tracking.py`
- `tests/test_provider_request_event_postgresql.py`
- `isolated_test_guard.py`
- `pytest.ini`

### 2.2 Database evidence

Read-only SQL was executed against the running project PostgreSQL container.
No SQL statement performed an insert, update, delete, DDL operation, or
Alembic command.

The current database query returned:

```text
database = fover_db
alembic revision = 20261215_api_usage_tracking
provider_request_events row count = 9
distinct quota_measurement_status = {UNKNOWN}
```

A separate read-only query found 31 columns in
`public.provider_request_events`.

### 2.3 Test evidence

Current process environment inspection found all relevant test variables
unset:

- `APP_ENV`
- `DATABASE_URL`
- `TRANSFER_AUDIT_TEST_DATABASE_URL`
- `INJURY_AUD02_TEST_DATABASE_URL`
- `REDIS_URL`
- `TEST_DATABASE_URL`
- `TEST_POSTGRES_PASSWORD`
- `SCHEDULER_ENABLED`
- `SQUAD_AUTO_SYNC_ENABLED`

No isolated PostgreSQL test was executed during this verification.

## 3. Verification Matrix

| Phase | Result | Evidence | Limitation |
|---|---|---|---|
| A. Source persistence flow | VERIFIED | Central attempt boundary, observer, independent session, repository, commit, fail-open catch | No live Provider request was made |
| B. Migration/model consistency | VERIFIED | Source head matches project DB revision; 31 model/migration columns match | Static comparison, not migration execution |
| C. Repository semantics | VERIFIED | UUID validation, retry-parent lookup, `ON CONFLICT DO NOTHING`, retry-after parsing, UNKNOWN quota default | Repository behavior was not exercised against an isolated database |
| D. Startup wiring | VERIFIED | API lifespan and Worker configure the default observer | API production lifespan behavior was not runtime-tested |
| E. Project database integration | VERIFIED WITH LIMITATIONS | `fover_db` is at the Phase 3 revision and table exists with 9 rows | Project DB is operational-project infrastructure, not an isolated test DB |
| F. Isolated PostgreSQL integration | BLOCKED | Fail-closed guard requires explicit approved environment values | Required test variables are unset; role isolation is not proven |

## 4. Current Project Database Evidence

### 4.1 Alembic and table state

The current source Alembic head is:

```text
20261215_api_usage_tracking
```

The current project database `fover_db` reports:

```text
20261215_api_usage_tracking
```

The table `public.provider_request_events` exists and currently contains
9 rows.

The current row-status query found only:

```text
UNKNOWN
```

No row was found with `VERIFIED` quota status in the current recheck.

The database row count is mutable and should not be treated as a permanent
fixture. The current value is 9 at the time of this read-only query.

### 4.2 Schema shape

The current project database table has 31 columns.

The model and migration contain the same 31 fields:

1. `attempt_id`
2. `logical_operation_id`
3. `retry_of_attempt_id`
4. `attempt_number`
5. `provider`
6. `method`
7. `endpoint`
8. `parameter_fingerprint`
9. `normalized_parameters`
10. `origin_module`
11. `origin_function`
12. `trigger_type`
13. `scheduler_job`
14. `correlation_id`
15. `request_id`
16. `started_at`
17. `duration_ms`
18. `http_status`
19. `outcome`
20. `failure_category`
21. `retry_after`
22. `quota_measurement_status`
23. `quota_source`
24. `provider_remaining_quota`
25. `provider_quota_limit`
26. `provider_quota_unit`
27. `credit_cost`
28. `credit_measurement_source`
29. `tracking_status`
30. `created_at`
31. `updated_at`

### 4.3 Constraints

The current project database contains:

- `ck_provider_request_events_attempt_number`
- `ck_provider_request_events_method`
- `ck_provider_request_events_outcome`
- `ck_provider_request_events_quota_status`
- `ck_provider_request_events_tracking_status`
- `ck_provider_request_events_trigger_type`
- `fk_provider_request_events_retry_of`
- `provider_request_events_pkey`

### 4.4 Indexes

The current project database contains:

- `ix_provider_request_events_logical_operation`
- `ix_provider_request_events_provider_started`
- `ix_provider_request_events_started_endpoint`
- `ix_provider_request_events_started_origin`
- `ix_provider_request_events_started_outcome`
- `provider_request_events_pkey`

The primary-key index is expected in addition to the five approved lookup
indexes.

## 5. Source Persistence Flow

### 5.1 Attempt creation

`FootballAPIClient._execute_http_attempt()` creates one attempt execution:

- captures task-local attribution;
- creates a safe attempt ID;
- normalizes allowed request parameters;
- hashes the full parameter payload;
- records UTC start time and duration;
- executes one `httpx` request;
- captures response or exception;
- extracts `Retry-After` when available.

The public `request()` and `request_with_metadata()` methods both use this
central attempt boundary.

### 5.2 Attempt event emission

`FootballAPIClient._emit_attempt_event()` constructs
`ProviderRequestAttemptEvent` and invokes the configured observer.

Observer exceptions are caught and logged. Instrumentation failure does not
change the Provider response or Provider exception returned by the client.

The observer is optional. If no observer is configured, attempt persistence
does not occur.

### 5.3 Persistence observer

`persist_provider_request_attempt()`:

1. opens an independent `async_session`;
2. creates `ProviderRequestEventRepository`;
3. calls `repository.persist(db, event)`;
4. commits the independent session;
5. catches and logs persistence exceptions without raising.

The independent session preserves fail-open behavior for the original
Provider request.

### 5.4 Startup wiring

The API process configures the observer in `app.main.lifespan()` when
`APP_ENV` is not `test`.

The Worker process calls
`configure_provider_request_persistence()` before scheduler startup.

This establishes the default observer for API and Worker processes.

## 6. Repository and Transaction Semantics

`ProviderRequestEventRepository.persist()`:

- validates `attempt_id` and `logical_operation_id` as UUIDs;
- converts valid correlation/request IDs to UUID or `NULL`;
- validates an optional retry parent;
- parses numeric `Retry-After` seconds relative to `started_at`;
- parses HTTP-date `Retry-After` values;
- inserts one event row;
- uses PostgreSQL `ON CONFLICT DO NOTHING` on `attempt_id`;
- returns `True` only when one row was inserted;
- returns `False` for a duplicate attempt.

If `retry_of_attempt_id` refers to a missing prior event:

- the retry relationship is omitted;
- `tracking_status` is set to `DEGRADED`;
- the current event remains independently persisted.

The repository does not commit or roll back. The persistence service owns
the transaction boundary.

The repository explicitly writes:

```text
quota_measurement_status = UNKNOWN
```

It does not populate:

- `quota_source`
- `provider_remaining_quota`
- `provider_quota_limit`
- `provider_quota_unit`
- `credit_cost`
- `credit_measurement_source`

Those fields remain `NULL` unless a future phase supplies verified values.

## 7. Model, Migration, and Database Compatibility

The SQLAlchemy model and Alembic migration both define 31 fields and the
same approved constraints and indexes.

The migration identity is:

```text
revision = 20261215_api_usage_tracking
down_revision = 20261213_pt_l1_snapshot
```

The current project database is at the Phase 3 revision, and its live
constraint/index inventory matches the source migration.

The current project database has 9 rows, all with quota status `UNKNOWN`.
This is consistent with the repository's safe default and the approved
Phase 3 quota limitation.

## 8. Test and Database-Safety Assessment

### 8.1 Isolated test guard

`pytest.ini` loads `isolated_test_guard` before test collection.

The guard requires:

- `APP_ENV=test`;
- `DATABASE_URL`;
- `TRANSFER_AUDIT_TEST_DATABASE_URL`;
- `INJURY_AUD02_TEST_DATABASE_URL`;
- `REDIS_URL`;
- `SCHEDULER_ENABLED=false` or `0`;
- `SQUAD_AUTO_SYNC_ENABLED=false` or `0`;
- `TEST_DATABASE_URL` unset.

It validates approved host, port, database, role, password presence, and
live database identity.

The current process lacks the required values, so the guard is fail-closed
and prevents ordinary pytest collection.

### 8.2 Phase 3 PostgreSQL test

`tests/test_provider_request_event_postgresql.py` requires:

```text
TRANSFER_AUDIT_TEST_DATABASE_URL
```

It verifies:

- database identity is `fover_transfer_audit_test`;
- repository insert succeeds;
- duplicate insert is suppressed;
- stored normalized parameters are correct;
- the five approved lookup indexes exist.

The test was not executed because the required test URL is unset.

### 8.3 Existing recorded test evidence

Prior recorded test evidence reports:

- 6 passing Phase 3 mock-only tests;
- 7 passing selected Phase 2 regression tests;
- 4 passing existing client regression tests.

Those results are useful source-level evidence but are not a substitute for
the missing isolated PostgreSQL integration run.

## 9. Important Discrepancy With the Prior Report

The prior `docs/API_USAGE_PHASE_3_IMPLEMENTATION_REPORT.md` states:

```text
project database remains at 20261213_pt_l1_snapshot
provider_request_events does not exist
```

The current read-only database evidence contradicts that statement:

```text
project database = fover_db
revision = 20261215_api_usage_tracking
provider_request_events exists
row count = 9
quota status = UNKNOWN
```

The prior report is therefore stale and must not be used as current database
state evidence.

## 10. Remaining Risks and Limitations

1. **Isolated PostgreSQL integration is not proven.**
   The required test environment and approved URLs are unavailable in the
   current process.

2. **Project database is not a test database.**
   `fover_db` is operational-project infrastructure. It was inspected
   read-only, but it is not a safe target for destructive test cleanup.

3. **Production status is unverified.**
   The project database is not automatically equivalent to Production.

4. **Runtime startup was not exercised.**
   Source wiring is verified, but API/Worker process startup was not run.

5. **Row origin and exact timestamps were not inspected.**
   The current database evidence confirms table presence, row count, and
   quota status, but not the origin of each row.

6. **No live Provider request was made.**
   The database rows do not prove a particular Provider response or account
   quota behavior.

7. **Quota remains UNKNOWN.**
   The table and repository intentionally preserve quota values as unknown.
   This is correct for the current Phase 3 scope.

## 11. Required Next Action

The smallest safe next action is to restore the approved isolated test
environment, prove role/database isolation, and run only:

```text
tests/test_provider_request_event_postgresql.py
```

The test run must use the dedicated audit database and fail-closed guard.
It must not use `fover_db` or Production credentials.

No source change is required for this verification report.

## 12. Final Verdict

**PASS WITH LIMITATIONS — PARTIAL VERIFICATION**

The source implementation, migration/model compatibility, live project
database revision, event table shape, constraints, indexes, and UNKNOWN quota
state are verified.

The real isolated PostgreSQL integration test remains blocked by missing
approved test environment values and an unproven database-safety boundary.
