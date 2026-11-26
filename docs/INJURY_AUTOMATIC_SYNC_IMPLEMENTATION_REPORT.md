# Injury Automatic Sync Implementation Report

## 1. Executive Summary

Implementation status: **PARTIAL**

The approved design has been implemented for:

- Scheduler job reliability settings.
- Candidate filtering for invalid historical and unsupported retry states.
- Retry failure timestamp validation.
- Structured scheduler execution logs and metrics.
- Cache invalidation outcome counting.
- Zero-candidate, partial-success, and failed execution classification.
- Focused unit and scheduler test coverage.

PostgreSQL integration testing remains incomplete because
`INJURY_AUD02_TEST_DATABASE_URL` is not configured.

The local Docker runtime was not restarted or redeployed. Source and test
verification was completed, but runtime evidence for the newly changed source
is UNVERIFIED.

No migration was created. Historical records were not changed.

## 2. Approved Design Compliance

Preserved behavior:

- Dedicated Worker owns scheduling.
- 15-minute refresh interval.
- Maximum 20 candidates.
- Only `NS` / `api-football` matches are candidates.
- Shared `sync_initial_ingestion()` orchestration remains unchanged.
- 2-minute claim lease remains unchanged.
- UUID claim-token fencing remains unchanged.
- SUCCESS_EMPTY remains non-destructive.
- No automatic RECOVERED or INACTIVE inference was introduced.

Approved implementation values added:

- `coalesce=True`
- `misfire_grace_time=900`
- `UNSUPPORTED` and `IDENTITY_ERROR` excluded from automatic candidate selection.

## 3. Phase 1 — Scheduler Reliability

Status: **PASS**

Files changed:

- `app/services/scheduler.py`
- `tests/test_scheduler_runtime.py`

Functions changed:

- `LiveUpdateScheduler.start()`

Implemented:

- Preserved 15-minute interval.
- Preserved `max_instances=1`.
- Added `coalesce=True`.
- Added `misfire_grace_time=900`.
- Preserved one global `refresh_injuries` registration.

Tests:

- Scheduler registration test passed.
- Exact interval test passed.
- `max_instances=1` test passed.
- Coalesce test passed.
- Misfire grace test passed.

## 4. Phase 2 — Retry State Reliability

Status: **PARTIAL**

Files changed:

- `app/repositories/injury_repository.py`
- `tests/test_injury_repository.py`

Functions changed:

- `InjuryRepository.get_due_refresh_match_ids()`
- `InjuryRepository.fail_sync_attempt()`

Implemented:

- FAILED/NULL retry states are excluded from normal candidate selection.
- SUCCESS/SUCCESS_EMPTY with NULL `last_success_at` or NULL due-time are not
  selected by the success-refresh branch.
- `UNSUPPORTED` and `IDENTITY_ERROR` are excluded from candidate selection.
- `fail_sync_attempt()` requires a timezone-aware Python datetime for
  `next_eligible_at`.
- Existing claim and fixture fencing remains unchanged.
- Existing retry backoff implementation remains unchanged.

No historical database update was performed.

Tests:

- Retry boundaries passed.
- Retry-After tests passed.
- Failure count guard tests passed.
- Claim fencing tests passed.
- Stale claim tests passed.
- Candidate SQL tests passed.

Remaining:

- Historical FAILED/NULL records remain unchanged.
- A dedicated repair operation still requires separate approval.

## 5. Phase 3 — Runtime Observability

Status: **PASS**

Files changed:

- `app/services/scheduler.py`
- `tests/test_scheduler_runtime.py`

Functions changed:

- `_refresh_injuries_job()`

Implemented structured fields:

- `job_name`
- `execution_id`
- `started_at`
- `completed_at`
- `duration_ms`
- `candidate_matches`
- `attempted`
- `provider_calls`
- `succeeded`
- `empty`
- `failed`
- `skipped`
- `cache_invalidated`
- `cache_invalidation_failed`
- `execution_status`

Added log events:

- `INJURY_REFRESH_STARTED`
- `INJURY_REFRESH_COMPLETE`
- `INJURY_REFRESH_FAILED`
- `INJURY_CACHE_INVALIDATION_FAILED`

Execution status:

- `SUCCESS`: no candidate or callback failure and no cache failure.
- `PARTIAL_SUCCESS`: candidate failure or cache invalidation failure.
- `FAILED`: outer callback/session/candidate-query failure.

Tests:

- Mixed outcome test passed.
- Zero-candidate test passed.
- Cache failure test passed.
- Execution fields test passed.

## 6. Phase 4 — Cache and PostgreSQL Testing

### Cache invalidation

Status: **PASS**

Implemented behavior:

- Existing key remains `make_cache_key("match", local_match_id, "injuries")`.
- Cache deletion occurs only after scheduler commit.
- Cache deletion failure does not roll back the database transaction.
- Cache failure increments `cache_invalidation_failed`.
- SUCCESS, SUCCESS_EMPTY, and persisted supported outcomes invalidate cache.
- Manual Sync cache behavior remains unchanged.

Tests:

- Cache invalidation after commit passed.
- Cache failure after commit passed.
- Rollback behavior was covered by existing scheduler tests.
- SUCCESS_EMPTY behavior passed in existing service/provider tests.

### PostgreSQL integration testing

Status: **BLOCKED**

`INJURY_AUD02_TEST_DATABASE_URL` is not configured in:

- API container
- Worker container
- Host process

The 11 `tests/test_injury_postgresql_aud02.py` tests remain skipped.

No test database was created.
No development or production database was used.

## 7. Phase 5 — Runtime Verification

Status: **UNVERIFIED**

Read-only runtime evidence:

- Local Docker context: Docker Desktop.
- Worker container: running and healthy.
- API container: running and healthy.
- Worker has `SCHEDULER_ENABLED=true`.
- API has `SCHEDULER_ENABLED=false`.
- PostgreSQL container: healthy, database `fover_db`.
- Existing logs prove historical 15-minute Injury executions.
- Database has 162 observations and 46 tracking records.
- 2 historical FAILED/NULL retry records remain.

Existing worker logs did not contain newly added
`INJURY_REFRESH_STARTED` or structured execution fields because containers
were not restarted or redeployed.

No Docker restart, provider request, scheduler trigger, or manual sync was
performed.

Runtime acceptance for the changed source remains UNVERIFIED.

## 8. Exact Files Changed

Implementation files:

- `app/services/scheduler.py`
- `app/repositories/injury_repository.py`

Test files:

- `tests/test_scheduler_runtime.py`
- `tests/test_injury_repository.py`

Documentation files:

- `docs/INJURY_AUTOMATIC_SYNC_DESIGN.md`
- `docs/INJURY_AUTOMATIC_SYNC_IMPLEMENTATION_REPORT.md`

No unrelated existing worktree files were modified by this implementation.

## 9. Database and Migration Impact

- No migration created.
- No migration executed.
- No schema changed.
- No historical record changed.
- No sync-state record changed.
- No provider request was made.
- No scheduler or manual sync was triggered.

## 10. Test Results

Focused implementation suite:

- 68 passed
- 3 warnings

Related Injury API/provider/migration suite:

- 127 passed
- 11 skipped
- 4 warnings

Resource lock and scheduler regression suite:

- 28 passed
- 3 warnings

Python compilation:

- Changed modules compiled successfully.

`git diff --check`:

- Passed.

## 11. Regression Results

Existing scheduler, resource-lock, Injury provider, repository, service,
API, and migration tests passed without weakening assertions.

No regression defect was found.

## 12. Remaining Issues

- Isolated PostgreSQL integration environment unavailable.
- 11 AUD02 tests remain skipped.
- Runtime container has not loaded the changed source.
- Historical FAILED/NULL rows remain intentionally unchanged.
- A stale PENDING claim remains eligible for normal lease recovery.

## 13. Known Limitations

- No runtime execution proof for the newly changed source.
- No Redis cache invalidation outcome proof.
- No isolated PostgreSQL concurrency verification.
- No provider request verification.
- Historical repair is not implemented.
- No migration or database constraint was added.

## 14. Rollback Instructions

Revert only these implementation hunks if rollback is approved:

- APScheduler options in `LiveUpdateScheduler.start()`.
- Candidate-state filters in
  `InjuryRepository.get_due_refresh_match_ids()`.
- `next_eligible_at` guard in `InjuryRepository.fail_sync_attempt()`.
- Structured fields in `_refresh_injuries_job()`.
- Added tests in:
  - `tests/test_scheduler_runtime.py`
  - `tests/test_injury_repository.py`

No database rollback is required because no database mutation occurred.
