# API Usage Tracking — Phase 3 Implementation Report

**Implementation date:** 2026-12-15
**Mode:** Phase 3 implementation
**Final verdict:** **COMPLETE WITH TEST LIMITATIONS**

## 1. Executive Summary

Phase 3 attempt-event persistence was implemented.

The implementation adds:

- `ProviderRequestEvent` SQLAlchemy model;
- `provider_request_events` PostgreSQL table migration;
- `ProviderRequestEventRepository`;
- fail-open persistence observer;
- independent async session persistence;
- default observer configuration for API and Worker processes;
- duplicate attempt prevention;
- retry relationship preservation;
- safe quota UNKNOWN defaults;
- focused mock-only and PostgreSQL test coverage.

The implementation does not add:

- `provider_usage_daily`;
- `provider_quota_snapshots`;
- Prometheus metrics;
- daily aggregation;
- quota parsing;
- admin API;
- alerting.

No live Provider request was made. No database migration or database write was
executed. No database credentials, container, Redis, environment, staging,
commit, or Git history operation was performed.

The project database remains at:

```text
20261213_pt_l1_snapshot
```

The new migration is present in source but has not been applied.

## 2. Approved Schema Implemented

The Phase 3 migration creates only:

```text
provider_request_events
```

The table implements the approved attempt-event fields:

- `attempt_id`;
- `logical_operation_id`;
- `retry_of_attempt_id`;
- `attempt_number`;
- `provider`;
- `method`;
- `endpoint`;
- `parameter_fingerprint`;
- `normalized_parameters`;
- `origin_module`;
- `origin_function`;
- `trigger_type`;
- `scheduler_job`;
- `correlation_id`;
- `request_id`;
- `started_at`;
- `duration_ms`;
- `http_status`;
- `outcome`;
- `failure_category`;
- `retry_after`;
- `quota_measurement_status`;
- `quota_source`;
- `provider_remaining_quota`;
- `provider_quota_limit`;
- `provider_quota_unit`;
- `credit_cost`;
- `credit_measurement_source`;
- `tracking_status`;
- `created_at`;
- `updated_at`.

Phase 3 writes:

- `quota_measurement_status = UNKNOWN`;
- `tracking_status = NORMAL`;
- quota/credit fields remain `NULL`.

No daily usage or quota snapshot table was created.

## 3. Files Created

### Source

- `app/models/provider_request_event.py`
- `app/repositories/provider_request_event_repository.py`
- `app/services/provider_request_persistence.py`
- `alembic/versions/20261215_api_usage_tracking.py`

### Tests

- `tests/test_provider_request_event_postgresql.py`

The test file is ignored/untracked by the current repository and was not
staged.

## 4. Files Modified

### Source

- `app/models/__init__.py`
- `app/services/base/football_client.py`
- `app/main.py`
- `worker.py`

### Tests

- `tests/test_football_api_client_diagnostics.py`

The test file is ignored/untracked by the current repository and was not
staged.

## 5. Alembic Migration Details

Migration identity:

```text
revision = "20261215_api_usage_tracking"
down_revision = "20261213_pt_l1_snapshot"
```

The current source graph reports exactly one head:

```text
20261215_api_usage_tracking
```

The migration:

- creates `provider_request_events`;
- creates the approved primary key;
- creates the self-FK retry relationship;
- creates attempt-number, method, outcome, trigger, quota-status, and
  tracking-status checks;
- creates all five approved lookup indexes;
- drops indexes and table on downgrade.

The migration was not executed.

The project database remains at `20261213_pt_l1_snapshot`; the event table
does not exist in the project database.

## 6. Repository Implementation

`ProviderRequestEventRepository.persist()`:

- validates attempt and logical operation UUIDs;
- converts valid correlation/request IDs to UUID or `NULL`;
- parses `Retry-After` numeric or HTTP-date values;
- inserts one row;
- uses PostgreSQL `ON CONFLICT DO NOTHING`;
- returns `True` for an inserted row;
- returns `False` for a duplicate attempt.

The repository does not commit or roll back.

It uses the caller's `AsyncSession`.

The repository does not own transaction boundaries.

## 7. Observer Persistence Flow

The Phase 2 observer boundary is connected to:

```text
provider_request_persistence.persist_provider_request_attempt()
```

The observer:

1. opens an independent `async_session`;
2. calls `ProviderRequestEventRepository.persist()`;
3. commits the independent transaction;
4. logs and suppresses persistence failures.

The API process configures the observer during production lifespan startup.

The Worker process configures the observer before scheduler startup.

Test and non-production contexts do not configure the default observer.

## 8. Duplicate Prevention

Database duplicate prevention is enforced by:

```text
PRIMARY KEY (attempt_id)
```

Repository insertion uses:

```text
ON CONFLICT DO NOTHING
```

The repository returns `False` for a duplicate attempt.

No Python-only duplicate check is relied upon.

## 9. Transaction and Fail-Open Behavior

Persistence uses an independent async session.

It does not join the core Provider request transaction.

If PostgreSQL is unavailable:

- persistence logs a warning;
- the original Provider response remains unchanged;
- the original Provider exception remains unchanged;
- the Provider request is not retried by the persistence observer;
- scheduler/API behavior is not changed.

If a retry attempt's previous event is missing:

- the retry relationship is omitted;
- `tracking_status` is set to `DEGRADED`;
- the current attempt remains independently persisted.

This is a documented limitation for a failed prior persistence write.

## 10. Test Execution and Results

### 10.1 Phase 3 mock-only tests

Direct test-function execution:

```text
PHASE3_MOCK_TESTS_PASS=6
```

Covered:

- repository insert and duplicate prevention;
- invalid attempt identity;
- persistence failure fail-open;
- independent session commit;
- migration upgrade/downgrade structure;
- default observer configuration.

### 10.2 Phase 2 regression

Direct test-function execution:

```text
PHASE2_REGRESSIONS_PASS=7
```

Covered:

- one event per success;
- retry event sequence;
- timeout classification;
- missing attribution;
- concurrent attribution isolation;
- observer failure fail-open;
- original exception preservation.

### 10.3 Existing client regression

Direct test-function execution:

```text
EXISTING_CLIENT_REGRESSIONS_PASS=4
```

Covered:

- exception sanitization;
- HTTP failure diagnostics;
- missing API key behavior.

### 10.4 Static verification

Passed:

- `python -m compileall -q`;
- model/migration column comparison;
- Alembic heads/history;
- targeted `git diff --check`.

### 10.5 PostgreSQL test limitation

Real PostgreSQL integration tests were not executed.

Current process variables are unset:

- `APP_ENV`;
- `DATABASE_URL`;
- `TRANSFER_AUDIT_TEST_DATABASE_URL`;
- `INJURY_AUD02_TEST_DATABASE_URL`;
- `REDIS_URL`;
- `TEST_POSTGRES_PASSWORD`.

The repository-wide guard was not bypassed or weakened.

The project database was inspected read-only and remains at
`20261213_pt_l1_snapshot`.

No migration or database write was executed.

## 11. Database Isolation Evidence

The isolated test container and database identity are documented by the
existing test environment audit.

The current process cannot satisfy the guard.

The PostgreSQL test file:

```text
tests/test_provider_request_event_postgresql.py
```

uses `TRANSFER_AUDIT_TEST_DATABASE_URL`, asserts
`fover_transfer_audit_test`, and cleans only the generated attempt ID.

It was not executed.

## 12. Phase 1 / Phase 2 Regression Results

Phase 1 context behavior remains intact.

Phase 2 attempt events remain intact.

The persistence integration does not change:

- request frequency;
- retry count;
- timeout;
- authentication;
- response payload;
- exception propagation;
- cache behavior;
- scheduler timing.

## 13. Known Limitations

1. PostgreSQL migration and repository tests were not executed.
2. Project database migration remains unapplied.
3. The test guard environment is unavailable.
4. A failed previous attempt persistence write can only degrade the retry
   relationship.
5. Provider quota fields remain `UNKNOWN` and `NULL`.
6. No daily usage or quota snapshot table was created.
7. No real Provider request was made.

## 14. Final Verdict

**COMPLETE WITH TEST LIMITATIONS**

Phase 3 attempt-event persistence is implemented:

- model;
- migration;
- repository;
- independent-session observer;
- fail-open behavior;
- duplicate prevention;
- retry relationship handling;
- API/Worker observer configuration.

Mock-only repository, observer, migration, and Phase 2 regression tests passed.

Real PostgreSQL migration/repository tests remain blocked by the
unverified isolated test environment and were not executed.
