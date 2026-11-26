# Injury Automatic Sync Technical Design

## 1. Executive Summary

This document proposes reliability, observability, retry-state, cache, test, and
historical-data-recovery improvements for the existing Injury automatic sync.
It does not implement or change the approved architecture or lifecycle.

The existing architecture is preserved:

```text
Worker -> Scheduler -> InjurySyncService -> InjuryProvider/Service
       -> InjuryRepository -> PostgreSQL
```

Confirmed current behavior:

- The dedicated Worker owns the scheduler.
- `refresh_injuries` runs every 15 minutes.
- One execution at a time is allowed.
- Candidate count is limited to 20.
- Only `NS` / `api-football` matches are candidates.
- `sync_initial_ingestion()` is shared by manual and automatic sync.
- Claims use a UUID `claim_token` and a 2-minute lease.
- Provider requests occur after claim commit and outside persistence locks.
- `SUCCESS_EMPTY` is a valid outcome that does not delete observations.
- Provider omission is not treated as recovery.

The design separates normal retry handling from historical repair. It does not
authorize an UPDATE/DELETE or migration in this phase.

## 2. Audit Findings Reference

Confirmed audit findings:

- `refresh_injuries` is registered once in
  `app/services/scheduler.py`.
- The Worker container owns scheduling and the API container disables the
  scheduler.
- `max_instances=1` is configured, but `coalesce` and
  `misfire_grace_time` are not.
- A 15-minute execution log was not present in the latest Worker log window.
- The database currently has 99 observations and 35 tracking records.
- Status counts in the latest audit were: 9 FAILED, 2 PENDING, 13 SUCCESS,
  11 SUCCESS_EMPTY.
- Six tracking records have NULL `next_eligible_at`.
- Two FAILED records have NULL `next_eligible_at` and failure count zero.
- Two PENDING claims were present, including one stale claim and one future
  claim.
- The isolated AUD02 PostgreSQL database is unavailable.

## 3. Current Architecture

### Scheduler

`worker.py` starts `scheduler_service.start_scheduler()`. The service starts
the global `LiveUpdateScheduler`. The scheduler registers
`refresh_injuries` in `LiveUpdateScheduler.start()`.

Relevant files:

- `worker.py`
- `scheduler_service.py`
- `app/services/scheduler.py`
- `app/core/config.py`

### Automatic synchronization

`LiveUpdateScheduler._refresh_injuries_job()`:

1. Reads up to 20 due local Match IDs.
2. Calls `sync_initial_ingestion()` for each Match.
3. Commits persisted outcomes.
4. Invalidates the Match Injury cache key.
5. Logs aggregate metrics.

Relevant file:

- `app/services/scheduler.py`,
  `_refresh_injuries_job()`

### Shared sync orchestration

`InjurySyncService.sync_initial_ingestion()`:

1. Starts from a clean session state.
2. Reloads and validates the Match.
3. Checks the sync state and due-time.
4. Claims the fixture with a UUID token.
5. Commits the claim.
6. Calls `InjuryService.prepare_initial_ingestion()`.
7. Persists success, empty, failure, or rejection state.

Relevant files:

- `app/services/injury_sync_service.py`
- `app/services/injury_service.py`
- `app/providers/injury_provider.py`
- `app/repositories/injury_repository.py`

## 4. Target Architecture

The target architecture does not add a scheduler or service:

```text
Worker (only scheduler owner)
  -> APScheduler refresh_injuries
  -> due-candidate repository query
  -> existing resource lock
  -> existing UUID claim
  -> existing provider request
  -> existing repository persistence
  -> commit
  -> cache invalidation
  -> structured log + existing Prometheus counters
```

Proposed changes add:

- Explicit APScheduler settings.
- A normal-state retry invariant.
- NULL retry-state classification.
- Structured execution logs.
- Cache invalidation outcome in the execution summary.
- Regression tests.

No redundant runtime table or new monitoring service is required.

## 5. Scheduler Reliability Design

### Proposed APScheduler configuration

The proposed job configuration is:

```python
self.scheduler.add_job(
    self._refresh_injuries_job,
    trigger=IntervalTrigger(minutes=15),
    id="refresh_injuries",
    name="Refresh Fixture Injuries",
    max_instances=1,
    coalesce=True,
    misfire_grace_time=900,
)
```

This is a design recommendation, not an approved implementation value.

**OPEN DECISION:** Confirm whether 900 seconds is the desired misfire grace
period. The 900-second value aligns with the 15-minute interval and prevents
multiple missed executions from accumulating.

### Configuration behavior

- `coalesce=True`: merge multiple missed executions into one execution.
- `misfire_grace_time=900`: execute only if the job is no more than one interval
  late.
- `max_instances=1`: prevent overlapping Injury executions.
- 15-minute interval remains unchanged.
- At most 20 candidates are processed per execution.

Older missed executions that exceed the grace period are not replayed. The next
scheduled interval handles future work normally.

### Startup

- Only `worker.py` should call `start_scheduler()`.
- The API's `SCHEDULER_ENABLED=false` setting remains authoritative.
- Worker startup should register exactly one `refresh_injuries` job.
- Worker health remains dependent on scheduler startup.

**OPEN DECISION:** The current code does not gate startup through
`SCHEDULER_ENABLED`; dedicated Worker ownership already provides the runtime
separation. Future approval may add an explicit settings gate, but this is not
required for the design freeze.

### Restart

- The scheduler starts fresh after worker restart.
- PostgreSQL claims preserve stale claim records.
- The claim lease is still the source of stale ownership recovery.
- Missed executions are coalesced according to the proposed settings.

### Database failure

- Candidate query failure is returned through the existing outer exception
  path.
- The existing `SCHEDULER_JOB_ERRORS` counter is incremented.
- No provider request should occur if candidate selection fails.

### Provider timeout

- Provider timeout remains outside transaction and resource-lock scope.
- The timeout result enters the normal failure/persistence path.
- Claim state is converted to FAILED only under claim-token fencing.

### Scheduler callback exception

- Exceptions affecting one candidate must not prevent the remaining candidates.
- Exceptions before candidate iteration are treated as job-level FAILED.
- Candidate-level exceptions remain rolled back and counted as failed/skipped
  according to the execution classification below.

### Graceful shutdown

- Existing `stop_scheduler()` remains in the Worker shutdown path.
- Shutdown must not wait for provider/API calls to return by itself.
- In-flight transaction scope remains controlled by SQLAlchemy sessions.
- The claim lease protects subsequent retry workers.

## 6. Retry State Machine

### States

| Current state | Valid NULL due-time | Valid due-time | Active claim |
|---|---:|---:|---:|
| PENDING | Only transient/lease transition | Yes | Yes during lease |
| SUCCESS | No | Yes | No |
| SUCCESS_EMPTY | No | Yes | No |
| FAILED | No under normal operation | Yes | No |
| UNSUPPORTED | Design-specific; no provider loop | Open decision | No |
| IDENTITY_ERROR | Open decision | Open decision | No |

The normal invariant is:

```text
PERSISTED FAILED -> next_eligible_at IS NOT NULL
PERSISTED SUCCESS -> next_eligible_at IS NOT NULL
PERSISTED SUCCESS_EMPTY -> next_eligible_at IS NOT NULL
PERSISTED claim -> claim_token IS NOT NULL
                  AND next_eligible_at IS NOT NULL
                  AND next_eligible_at is the lease deadline
```

### Normal failure transition

The existing flow should remain:

```text
PENDING or prior state
  -> provider/failure preparation
  -> calculate failure_count
  -> calculate retry_at
  -> fail_sync_attempt()
  -> FAILED
  -> clear claim_token
  -> persist non-NULL next_eligible_at
```

The repository must continue to increment `consecutive_failure_count` only
inside the claim-token-fenced UPDATE.

No permanent exhaustion state is introduced.

### Approved retry calculation

Existing policy:

| Existing failure count before attempt | Base delay |
|---:|---:|
| 0 | 30 minutes |
| 1 | 1 hour |
| 2 | 2 hours |
| 3+ | 6 hours |

Retry-After is valid only in the existing bounded parser. The final retry time
is:

```text
max(normal_retry_time, valid_provider_retry_after_time)
```

This behavior remains in `InjurySyncService._retry_at()`.

### Success transition

On `SUCCESS` or `SUCCESS_EMPTY`:

- Clear `claim_token`.
- Set `last_attempt_at`.
- Set `last_success_at`.
- Reset `consecutive_failure_count` to zero.
- Set `next_eligible_at` using the kickoff refresh policy.
- Preserve existing observations.

`SUCCESS_EMPTY` does not reconcile or delete observations.

### State transition table

| From | Event | To | Claim | Failure count | Due-time |
|---|---|---|---|---:|---|
| None | Claim | PENDING | Set | Preserved or reset for fixture change | Lease deadline |
| PENDING | Success | SUCCESS | Cleared | 0 | Refresh schedule |
| PENDING | Valid empty | SUCCESS_EMPTY | Cleared | 0 | Refresh schedule |
| PENDING | Provider/validation failure | FAILED | Cleared | +1 | Backoff |
| PENDING | Fixture change | IDENTITY_ERROR or next claim | Cleared where rejected | Preserve or reset per fixture policy | Re-eligible |
| PENDING | Match not NS | Not eligible | Cleared | Unchanged | No provider |
| FAILED | Retry due | PENDING | Set | Preserved | Lease deadline |
| SUCCESS | Retry due | PENDING | Set | 0 | Lease deadline |
| SUCCESS_EMPTY | Retry due | PENDING | Set | 0 | Lease deadline |

## 7. NULL Retry State Handling

### Meaning of NULL

- `PENDING`:
  - NULL due-time is not normal.
  - No lease deadline can be enforced.
  - The record should not be allowed to remain PENDING indefinitely.
  - The claim may be considered stale for safe recovery.
- `SUCCESS`:
  - NULL due-time is invalid for normal scheduling.
  - Scheduler logic should derive or repair the due-time from
    `last_success_at` and Match kickoff.
- `SUCCESS_EMPTY`:
  - Same as SUCCESS.
- `FAILED`:
  - NULL due-time is invalid.
  - It must not be treated as ordinary immediately due retry state.
- `UNSUPPORTED` / `IDENTITY_ERROR`:
  - **OPEN DECISION:** The design freeze should define whether these states
    receive retry scheduling.
  - They must not silently consume normal candidate capacity without an
    approved policy.

### Candidate selection rule

Before implementation approval, the exact candidate predicate should distinguish:

1. Valid due state:
   - State has no claim, or claim is expired.
   - Due-time is non-NULL and <= now, or the success scheduling predicate says
     due.
2. Stale claim:
   - PENDING or claim_token present.
   - `next_eligible_at` NULL or <= now.
3. Invalid NULL normal state:
   - FAILED/SUCCESS/SUCCESS_EMPTY with NULL `next_eligible_at`.
   - Exclude from normal provider candidate selection until safe handling is
     implemented.
   - Emit a bounded error/metric for operator visibility.
4. Historical anomaly:
   - Do not automatically UPDATE historical rows.

This requires repository candidate-query work and separate historical repair
approval.

### Historical NULL handling

- Preserve rows.
- Do not send provider requests until a safe repair or one-time reconciliation
  decision exists.
- Record/label invalid state in structured logs.
- Never let invalid rows repeatedly displace valid candidate records.
- The separate repair plan below defines future approved mutation.

## 8. Claim and Stale Claim Recovery

The existing two-minute claim lease is retained.

Claim acquisition remains:

```text
claimable if:
  - fixture identity changed, OR
  - claim_token is NULL and eligible, OR
  - claim_token is present and lease is NULL or expired
```

Requirements:

- Active claim cannot be stolen.
- Claim ownership is scoped to local Match ID, provider, provider fixture ID,
  and exact UUID token.
- Provider requests occur after claim commit.
- Persistence success/failure WHERE clauses include fixture and claim token.
- If ownership changes during provider work, the old worker receives
  `stale_claim` and rolls back.
- Stale claims should set a new UUID and new two-minute lease before provider
  request.
- PENDING + NULL lease should be reclaimable as stale.
- Fixture identity changes must reset prior fixture success/failure semantics
  and use the new fixture claim.

No claim record is permanently blocked by an abandoned lease.

## 9. Runtime Observability

### Required execution log

Every Injury job execution should log one structured summary:

```json
{
  "job_name": "refresh_injuries",
  "execution_id": "<UUID>",
  "started_at": "<UTC ISO-8601>",
  "completed_at": "<UTC ISO-8601>",
  "duration_ms": 0,
  "candidate_matches": 0,
  "attempted": 0,
  "provider_calls": 0,
  "succeeded": 0,
  "empty": 0,
  "failed": 0,
  "skipped": 0,
  "cache_invalidated": 0,
  "cache_invalidation_failed": 0,
  "invalid_retry_states": 0,
  "execution_status": "SUCCESS"
}
```

Metric meanings:

- `candidate_matches`: due IDs returned by repository, maximum 20.
- `attempted`: candidate IDs for which sync orchestration was invoked.
- `provider_calls`: attempts that reached provider-result preparation.
- `succeeded`: genuine SUCCESS persistence outcomes.
- `empty`: SUCCESS_EMPTY persistence outcomes.
- `failed`: provider/validation/persistence failures and callback exceptions.
- `skipped`: lock conflict, already completed, retry scheduled, ineligible,
  stale claim, or match missing.
- `cache_invalidated`: committed outcomes where cache deletion succeeded.
- `cache_invalidation_failed`: committed outcomes where deletion failed.
- `invalid_retry_states`: candidates or encountered states excluded because
  retry state is invalid.
- `execution_status`: classification below.

### Execution outcomes

| Status | Meaning |
|---|---|
| SUCCESS | No callback-level failure and no candidate failure |
| PARTIAL_SUCCESS | Job completed, but one or more candidates failed or cache invalidation failed |
| FAILED | Candidate query, session setup, or outer callback itself failed |

Zero candidates:

- Successful callback.
- `execution_status=SUCCESS`.
- `candidate_matches=0`, `attempted=0`, and provider call counts zero.
- A periodic job with no candidates is normal.

### Existing monitoring reuse

Reuse:

- `fover_scheduler_up`
- `fover_scheduler_job_runs_total`
- `fover_scheduler_job_errors_total`
- `fover_cache_delete_failures_total`
- existing logging/event listener architecture

The design does not require a new PostgreSQL runtime table or monitoring service.

The existing `PROVIDER_REQUESTS`, `PROVIDER_DURATION`, and `SYNC_*` metrics may
also be used if the Injury flow already emits them after implementation.

## 10. Cache Invalidation

### Existing key

The existing Match-based key remains:

```text
make_cache_key("match", local_match_id, "injuries")
```

No fixture ID is added to the key. The API GET path currently reads database
records directly and is already filtered by local Match, provider, and fixture.

### Required behavior

1. Database outcome commits successfully.
2. Then delete the Match Injury cache key.
3. A cache deletion failure does not roll back or alter the committed database
   transaction.
4. Log `INJURY_CACHE_INVALIDATION_FAILED` with Match ID.
5. Count cache failure in the execution summary.

### Outcomes requiring invalidation

Invalidate after committed:

- SUCCESS
- SUCCESS_EMPTY
- already_completed when sync state or due-time was adjusted
- provider/invalid/identity/not-eligible outcome, if a persisted state or
  cache candidate can change

`SUCCESS_EMPTY` requires invalidation because an existing cached Injury
response may otherwise remain stale, even though observations are preserved.

Cache invalidation after `PENDING` claim or provider failure that does not
change API-visible persisted data is not required except where the existing
manual/automatic policy intentionally re-fetches metadata.

## 11. Manual vs Automatic Consistency

Both paths continue to call:

```text
sync_initial_ingestion(db, local_match_id)
```

### Manual during automatic claim

- Manual call reads the active claim.
- `_is_attempt_due()` sees the claim lease.
- If the lease is active, manual sync returns `retry_scheduled`.
- It does not provider-request or change the claim.
- Manual route invalidates cache only for supported outcome categories.

### Automatic during manual claim

- Candidate query sees active claim and normally excludes or defers it.
- If both selected concurrently, PostgreSQL claim upsert/token fencing prevents
  stale ownership from persisting.
- The loser returns `retry_scheduled` or `stale_claim`.

### Transaction ownership

- Manual route owns its FastAPI session transaction.
- Scheduler callback owns one callback session.
- Claim commit occurs before provider request.
- Persistence and sync-state update occur under the same persistence callback
  transaction.
- Cache invalidation occurs after commit.

Manual and automatic paths must not receive separate provider or persistence
implementations.

## 12. PostgreSQL Integration Test Design

### Isolation

Create a dedicated PostgreSQL database:

```text
fover_aud02_test
```

Required environment:

```text
INJURY_AUD02_TEST_DATABASE_URL
```

The URL must explicitly point to `fover_aud02_test`.

Procedure:

1. Start or provision a separate PostgreSQL test instance/container.
2. Verify `SELECT current_database()` equals `fover_aud02_test`.
3. Reject execution if the database name differs.
4. Apply migrations only to the test database.
5. Run the 11 existing AUD02 unittest scenarios.
6. Cleanup only rows owned by generated test Match/League IDs.
7. Dispose the SQLAlchemy engine.

The test database must not use `fover_db`, development data, or production
database storage.

### Required coverage

1. Candidate selection.
2. NS-only eligibility.
3. Batch limit of 20.
4. Concurrent claim protection.
5. Two-minute lease expiration.
6. Stale claim recovery.
7. Claim UUID fencing.
8. Fixture identity changes.
9. Retry backoff boundaries.
10. Retry-After handling.
11. FAILED with NULL retry timestamp.
12. SUCCESS and SUCCESS_EMPTY.
13. Transaction commit/rollback.
14. Cache invalidation after commit.
15. Manual/automatic claim conflict.

Additional tests should cover:

- `_refresh_injuries_job()` batch and outcome classification.
- Cache delete failure after commit.
- Job-level DB/outer exception.
- Zero-candidate execution.
- Invalid NULL retry state excluded from provider calls.

## 13. Historical Data Repair Plan

No repair is authorized by this design.

### FAILED/NULL records

Current evidence:

- Sync-state IDs 2 and 4.
- `sync_status=FAILED`.
- `next_eligible_at IS NULL`.
- `consecutive_failure_count=0`.
- No last success or error category.

Safe target, subject to approval:

- Set `next_eligible_at=last_attempt_at + 30 minutes`.
- If unavailable, set a bounded repair timestamp based on a read-only/pre-approved
  reference time.
- Preserve `last_attempt_at`.
- Preserve or set failure count consistently with the observed failure.
- Clear active claim token if present.

The exact repair timestamp is an **OPEN DECISION**. It should not be chosen
without owner approval because historical provider failure information is
incomplete.

### Other NULL due-time records

For each record, classify before mutation:

- PENDING: validate claim/lease and recover or clear stale claim.
- SUCCESS: derive due-time from `last_success_at` and Match kickoff.
- SUCCESS_EMPTY: derive due-time with the same approved refresh policy.
- FAILED: use the approved retry policy.
- UNSUPPORTED/IDENTITY_ERROR: require separate status policy.

### Stale PENDING claim

Current evidence:

- Sync-state ID 36 has a PENDING claim whose lease expired.

Safe future repair:

- Clear `claim_token`.
- Preserve sync status and timestamps.
- Set `next_eligible_at` to a safe past/due or approved retry boundary.
- Let normal claim recovery reclaim the record.

No automatic repair is proposed here.

### Future PENDING claim

Current evidence:

- Sync-state ID 8 has a future claim lease.

This is potentially valid. Target:

- Preserve as active PENDING while `next_eligible_at > now`.
- Reclaim only after `next_eligible_at <= now`.
- Verify fixture ID and Match provider before modification.

### Pre-repair verification

Before any approved repair:

```sql
BEGIN TRANSACTION READ ONLY;
SET LOCAL statement_timeout='10s';

SELECT sync_state_id, local_match_id, provider,
       provider_fixture_id, sync_status,
       consecutive_failure_count, claim_token,
       next_eligible_at, last_attempt_at,
       last_success_at, updated_at
FROM match_injury_sync_states
WHERE sync_state_id IN (<approved IDs>);

ROLLBACK;
```

The repair would require a separate read/write approval.

### Post-repair verification

```sql
BEGIN TRANSACTION READ ONLY;
SET LOCAL statement_timeout='10s';

SELECT count(*) AS invalid_failed_null_due
FROM match_injury_sync_states
WHERE sync_status='FAILED' AND next_eligible_at IS NULL;

SELECT count(*) AS invalid_claim_state
FROM match_injury_sync_states
WHERE claim_token IS NOT NULL
  AND next_eligible_at IS NULL;

SELECT sync_state_id, sync_status,
       consecutive_failure_count, next_eligible_at,
       claim_token
FROM match_injury_sync_states
WHERE sync_state_id IN (<approved IDs>);

ROLLBACK;
```

The repair procedure needs a rollback plan:

- Record pre-repair row values.
- Repair in one bounded transaction.
- Verify invariants before commit.
- Roll back on mismatch.
- Do not use a broad UPDATE across all NULL states.

## 14. Implementation Phases

### Phase 1 — Scheduler Reliability

Likely files:

- `app/services/scheduler.py`
- `app/services/scheduler.py`
- `tests/test_scheduler_runtime.py`

Functions:

- `LiveUpdateScheduler.start()`
- `_refresh_injuries_job()`

Database impact: None.

Migration: NO.

Tests:

- Job interval remains 900 seconds.
- `max_instances=1`.
- Recommended coalesce and misfire settings are present.
- Only dedicated Worker starts the job.

Acceptance:

- One Injury job executes at a time.
- Missed executions coalesce.
- Old missed executions exceed grace and do not queue repeatedly.

Rollback:

- Restore previous APScheduler job arguments.

Dependencies: None.

### Phase 2 — Retry State Reliability

Likely files:

- `app/services/injury_sync_service.py`
- `app/repositories/injury_repository.py`
- `tests/test_injury_sync_service.py`
- `tests/test_injury_repository.py`

Functions:

- `_retry_at()`
- `_is_attempt_due()`
- `fail_sync_attempt()`
- `complete_sync_attempt()`
- `claim_sync_attempt()`
- `get_due_refresh_match_ids()`

Database impact:

- Invalid historical rows remain unchanged unless separate repair approval.

Migration:

- NO for application invariants.
- MAYBE for a future database check constraint or repair migration, requiring
  separate approval.

Tests:

- Every FAILED persistence has non-NULL due-time.
- Retry-After extension.
- Count reset on success.
- NULL state exclusion.
- Stale claim reclaim.

Acceptance:

- Normal failure always persists a valid retry timestamp.
- Invalid NULL failed records do not receive repeated provider requests.

Rollback:

- Revert repository/candidate predicate changes.
- No historical UPDATE should be implicit in code deployment.

Dependencies:

- Phase 1 not strictly required, but observability from Phase 3 helps diagnosis.

### Phase 3 — Runtime Observability

Likely files:

- `app/services/scheduler.py`
- `app/monitoring.py`
- `tests/test_scheduler_runtime.py`

Functions:

- `_refresh_injuries_job()`
- `_handle_scheduler_event()`

Database impact: None.

Migration: NO.

Tests:

- Zero candidates returns SUCCESS.
- Mixed provider outcomes return PARTIAL_SUCCESS.
- Outer exception returns FAILED.
- Cache failure remains database-success but PARTIAL_SUCCESS.
- Execution ID and timestamps are present.

Acceptance:

- Operators can identify each current execution.
- Repeat executions are visible at 15-minute intervals.

Rollback:

- Remove structured fields/logging additions only.
- Existing metrics remain backward compatible.

Dependencies:

- No database repair required.

### Phase 4 — PostgreSQL Integration Testing

Likely files:

- `tests/test_injury_postgresql_aud02.py`
- `docker-compose.yml` or separate test compose/documentation
- `alembic/` test setup

Database impact:

- Creates only isolated `fover_aud02_test`.

Migration:

- NO product migration.
- Test migrations may be applied to the isolated database.

Acceptance:

- All 11 existing AUD02 tests pass.
- Added coverage passes for NULL retry state and cache outcome.

Rollback:

- Drop only the isolated test database/container after approval.

Dependencies:

- Retry and candidate design should be frozen first.

### Phase 5 — Runtime Verification

Likely files:

- No source changes required unless observability metrics identify a defect.

Database impact: Read-only verification.

Migration: NO.

Acceptance:

- Worker registration is visible.
- Worker health is healthy.
- Repeated `INJURY_REFRESH_*` logs exist.
- Database timestamps correlate.
- Cache invalidation success/failure is visible.
- No duplicate job execution.

Rollback:

- No mutation; stop verification if isolation cannot be established.

Dependencies:

- Phases 1-4.

## 15. File-Level Change Proposal

Proposed future files:

| File | Proposed change |
|---|---|
| `app/services/scheduler.py` | Explicit APScheduler settings; structured Injury execution summary; cache outcome metrics |
| `app/monitoring.py` | Optional bounded Injury execution metrics or cache failure metrics |
| `app/repositories/injury_repository.py` | Candidate NULL-state handling and stale claim predicate guards |
| `app/services/injury_sync_service.py` | Retry invariant and NULL-state guards |
| `tests/test_scheduler_runtime.py` | Scheduler and callback execution regression tests |
| `tests/test_injury_repository.py` | Candidate/claim/retry repository tests |
| `tests/test_injury_sync_service.py` | Retry, stale claim, NULL state, success reset tests |
| `tests/test_injury_postgresql_aud02.py` | New isolated PostgreSQL coverage |
| `docs/INJURY_AUTOMATIC_SYNC_DESIGN.md` | This design document |

Files explicitly not targeted:

- Match, Odds, League, Team, Player master, Flutter, and unrelated scheduler
  modules remain unchanged.
- Injury model lifecycle is unchanged.

## 16. Database Impact

### Normal implementation

- No required schema migration.
- Existing `match_injury_sync_states` fields are sufficient.
- Repository query, application guards, and tests are the primary changes.

### Possible future migration

No migration is required unless an owner approves a database constraint for:

- FAILED with non-NULL `next_eligible_at`.
- PENDING claim consistency.
- Repair/backfill of historical records.

No migration is approved in this phase.

## 17. Risks and Open Decisions

Open decisions:

1. Confirm `coalesce=True`.
2. Confirm `misfire_grace_time=900`.
3. Confirm whether `UNSUPPORTED` and `IDENTITY_ERROR` are immediately retryable.
4. Confirm historical repair timestamps and target failure counts.
5. Confirm whether candidate selection should exclude NULL records immediately
   or assign safe in-memory eligibility.
6. Confirm whether cache invalidation should be retried later as durable pending
   work.

Risks:

- Historical NULL FAILED records may repeatedly consume candidate slots.
- PENDING stale claims are recoverable but timing may depend on database clocks.
- Cache deletion failure does not change database correctness.
- A worker restart can observe stale claims and still execute at the next interval.
- Provider timeout duration can reduce throughput for 20 candidates.
- APScheduler default misfire behavior is currently implicit.

## 18. Acceptance Criteria

Automatic Injury Sync is reliable when:

- Only the Worker registers the 15-minute job.
- `coalesce`, `misfire_grace_time`, and `max_instances` are explicit.
- No normal FAILED row persists with NULL retry due-time.
- Invalid NULL retry rows do not repeatedly request provider data.
- Stale claims are reclaimable and old claim tokens cannot persist.
- Retry-After extends retry time.
- Success resets failure count.
- SUCCESS_EMPTY preserves observations and invalidates cache.
- Structured logs prove repeated execution.
- Database timestamps correlate with execution logs.
- Cache success/failure is visible.
- Manual and automatic paths produce consistent outcomes.
- All existing and new focused tests pass against an isolated PostgreSQL DB.

## 19. Rollback Strategy

- Scheduler settings: restore previous job arguments.
- Retry candidate logic: restore repository predicate and rerun unit tests.
- Observability: remove added fields/log lines without changing state.
- Historical repair: separate transaction rollback or restore captured rows.
- Test database: remove only the isolated test database/container.
- No source or database rollback is performed in this design phase.

## 20. Explicit Non-Goals

This design does not:

- Change the Injury lifecycle model.
- Infer recovery or deactivate omitted rows.
- Introduce a history table or redundant runtime state table.
- Change the 15-minute interval or 20-candidate limit.
- Change manual sync architecture.
- Change provider API contracts.
- Modify MATCH, Odds, Team, League, or Flutter code.
- Repair historical records.
- Create or apply migrations.
- Trigger a provider, scheduler, manual sync, or database mutation.
