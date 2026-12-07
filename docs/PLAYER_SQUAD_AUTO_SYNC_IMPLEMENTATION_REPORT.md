# Player Squad Auto Sync — Implementation Report

**Implementation date:** 2026-12-07
**Mode:** Approved implementation and isolated verification
**No production deployment or production configuration change was performed**

## 1. Implementation Scope Completed

The approved revised plan was implemented within Squad Auto Sync and direct
dependencies:

- Provider collection is outside the per-Team database transaction and
  transaction-scoped advisory lock.
- The existing zero-argument `run_with_resource_lock()` contract is preserved.
- Claim, lease, owner, token, and successful-generation fencing remain durable
  in PostgreSQL.
- Successful complete and empty snapshots persist `sync_status=SUCCESS`.
- Empty snapshot outcome remains `last_attempt_outcome=SUCCESS_EMPTY`.
- Provider/HTTP/identity failure classification distinguishes permanent,
  retryable, and unknown outcomes.
- Ordinary per-Team failures are isolated and appended to batch results instead
  of aborting the batch.
- Dynamic UTC-daily remaining capacity is calculated from eligible candidates
  and successful completions in the current UTC day.
- Retry-share selection uses ceiling behavior.
- Terminal `FAILED`/`EXHAUSTED` Teams are excluded from normal backlog
  selection.
- Squad Auto Sync monitoring includes a daily remaining-capacity gauge.
- Existing Player, Membership, Transfer Handling, Manual Sync, Scheduler, Redis
  cache, and Player Squad read behavior were reused rather than replaced.

No production database migration or production operation was performed.

## 2. Files Created and Modified

### Source files modified

| File | Change |
|---|---|
| `app/services/squad_auto_sync_service.py` | Untracked before implementation and modified; moved Provider collection outside lock/DB session, added daily remaining capacity, retry classification, per-Team failure isolation, and aggregate batch outcome. |
| `app/repositories/team_squad_sync_state_repository.py` | Untracked before implementation and modified; successful snapshot now persists `sync_status=SUCCESS`. |
| `app/monitoring.py` | Added `fover_squad_auto_sync_daily_remaining_capacity` gauge. Existing Squad metrics were already present. |

### Tests modified

| File | Change |
|---|---|
| `tests/test_resource_lock.py` | Added Provider-before-persistence-lock expectations, batch failure/cache assertions, and real isolated-PostgreSQL duplicate-claim/stale-fencing tests. |
| `tests/test_squad_auto_sync_service.py` | Added UTC daily remaining-capacity, success-state, and retry-classification tests. |

### Report created

| File | Purpose |
|---|---|
| `docs/PLAYER_SQUAD_AUTO_SYNC_IMPLEMENTATION_REPORT.md` | This implementation report. |

No migration source was created or modified.

## 3. Database Migration Details

No migration was required for the implemented changes.

Evidence:

- The existing migration graph has one head:
  `20261202_squad_auto_sync`.
- The implemented changes use existing:
  `sync_status`,
  `successful_generation`,
  `last_complete_at`,
  `next_retry_at`,
  `retry_count`,
  `lease_owner`,
  `lease_expires_at`,
  `claim_token`,
  `last_error_category`,
  `last_provider_attempt_count`, and
  `last_page_count`.
- Dynamic remaining daily capacity is derived in source from eligible candidates
  and `last_complete_at` timestamps in the UTC calendar day.
- No migration was executed against an application or production database.
- The existing migration head was verified in both the application PostgreSQL
  container read-only and the dedicated test PostgreSQL database.

## 4. Claim / Lease / Fencing Evidence

Existing repository implementation in
`app/repositories/team_squad_sync_state_repository.py` is reused:

- `claim_team()` inserts/loads the state row with `SELECT ... FOR UPDATE`.
- It only claims `PENDING` or due `RETRY_WAIT`.
- It sets `lease_owner`, `lease_expires_at`, and a UUID `claim_token`.
- `mark_running()` revalidates the owner/token/lease.
- `validate_claim()` revalidates owner, token, lease expiry, and expected
  successful generation.
- `recover_expired_leases()` returns expired `CLAIMED`, `RUNNING`, or
  `COMMITTING` rows to `PENDING`.

The persistence callback revalidates the claim and eligibility inside the
short persistence transaction before calling `PlayerSyncService`.

Stale claims can no longer enter persistence after owner/token/generation
mismatch. Real PostgreSQL tests verified that two sessions can produce only one
claim and that stale owner/generation validation is rejected.

## 5. Provider Transaction Separation Evidence

The implementation now follows this ordering:

```text
claim Team
mark RUNNING
close claim/marking DB session
collect Provider snapshot and pages
open short persistence session
acquire Team advisory lock
revalidate claim/lease/generation/eligibility
call PlayerSyncService
commit once
invalidate Redis after commit
```

Evidence:

- `collect_team_squad()` is called before `run_with_resource_lock()` in
  `app/services/squad_auto_sync_service.py`.
- `run_with_resource_lock()` is used only around the short
  `persist_snapshot()` callback.
- Provider collection no longer holds the
  `fover:sync:player_squad_photo:<team_id>` transaction-scoped advisory lock.
- Cache deletion occurs only after `db.commit()` and only for successful
  complete/empty persistence results.

## 6. Dynamic Capacity Evidence

The implementation recalculates eligible candidates on every batch and derives:

- `steady_target = CEILING(E / refresh_days)`
- `catch_up_debt = never_synced + overdue`
- `catch_up_target = CEILING(catch_up_debt / catch_up_days)`
- `effective_daily_target = MAX(steady_target, catch_up_target)`
- remaining capacity from current UTC day successful completions
- remaining effective/operational limits
- batch limit from batch maximum, backlog, and remaining daily capacity

No historical Team count or fixed daily target is hard-coded.

The calculation reuses `last_complete_at` and
`successful_generation` and is reset naturally at UTC midnight. Retry slots use
`CEILING(batch_limit * retry_share)`.

Known limitation:

- This implementation does not persist Provider-attempt consumption as a
  separate daily accounting ledger.
- It limits consumed Team operations by successful completions in the UTC
  window and effective/operational limits. Provider physical attempt/page
  consumption is measured and reported but is not yet a persisted global daily
  quota budget.

## 7. Retry and Recovery Lifecycle Evidence

The retry classifier is now separate from the coarse snapshot outcome:

- HTTP 429: retryable.
- HTTP 5xx: retryable.
- HTTP 4xx: non-retryable except 429.
- `IDENTITY_ERROR`: non-retryable.
- `PARTIAL`: retryable.
- missing API key/authentication/configuration codes: non-retryable.
- unknown `FAILED` snapshot: retryable with bounded maximum retry count.

Exponential/backoff behavior remains:

- bounded base/max delay;
- HTTP 429 `Retry-After` when a valid value is supplied;
- retry count increment and `EXHAUSTED` when beyond the configured maximum.

Recovery behavior:

- expired claim recovery resets PENDING and clears owner/token/lease;
- stale claim persistence returns `STALE_CLAIM` and does not invalidate cache;
- ordinary per-Team exceptions append failed results and do not stop later
  selected Teams;
- Redis invalidation failure remains best-effort and does not roll back a
  committed database result.

## 8. Test Commands and Actual Results

### Isolated environment

- Dedicated PostgreSQL: `127.0.0.1:55432`, database `fover_match_test`
- Dedicated Redis: `127.0.0.1:56379`, database 15
- Fail-closed guard was active.
- `APP_ENV=test`
- `SCHEDULER_ENABLED=false`
- `SQUAD_AUTO_SYNC_ENABLED=false`
- Audit database variables were explicitly assigned.

The dedicated test containers were started only for isolated verification.
They remained isolated from the application Compose project.

Test dependency setup:

```text
D:\fover_backend\venv\Scripts\python.exe -m pip install -r requirements-test.txt
```

This restored the repository-defined `pytest-asyncio` dependency; no
dependency manifest or source requirement was modified.

### Focused Squad/lock suite

```text
D:\fover_backend\venv\Scripts\python.exe -m pytest -q
  tests\test_resource_lock.py
  tests\test_squad_auto_sync_service.py
  tests\test_squad_auto_sync_migration.py
```

Result: **29 passed, 4 warnings**.

### Squad/Scheduler/transaction regression suite

```text
D:\fover_backend\venv\Scripts\python.exe -m pytest -q
  tests\test_squad_photo_sync.py
  tests\test_squad_membership_sync.py
  tests\test_team_squad_postgres_reads.py
  tests\test_player_provider_squad_snapshot.py
  tests\test_scheduler_runtime.py
  tests\test_transaction_ownership.py
```

Result: **68 passed, 8 warnings**.

### Transfer regression suite

```text
D:\fover_backend\venv\Scripts\python.exe -m pytest -q
  tests\test_player_team_transfer_evidence_repository.py
  tests\test_player_team_transfer_evidence_migration.py
  tests\test_player_team_transfer_postgresql_runtime.py
  tests\test_player_team_transfer_full_service_postgresql.py
  tests\test_player_team_transfer_concurrency_postgresql.py
```

Result: **10 passed, 3 warnings**.

### Resource lock/PostgreSQL suite

The 29-test focused run includes `test_resource_lock.py`, including real
PostgreSQL claim/concurrency/fencing tests.

An additional isolated run of:

```text
D:\fover_backend\venv\Scripts\python.exe -m pytest -q tests\test_resource_lock.py
```

Result: **24 passed, 3 warnings**.

### Compile and diff checks

```text
D:\fover_backend\venv\Scripts\python.exe -m compileall -q app
  tests\test_resource_lock.py
  tests\test_squad_auto_sync_service.py
  tests\test_squad_auto_sync_migration.py
```

Result: **PASS**.

```text
git diff --check
```

Result: **PASS**.

## 9. PostgreSQL Concurrency Test Results

Real PostgreSQL tests added to `tests/test_resource_lock.py` passed:

1. `test_postgresql_two_session_duplicate_team_claim_is_one_winner`
   - two real sessions and real PostgreSQL claim path;
   - exactly one Team claim winner;
   - state has owner/token/lease.

2. `test_postgresql_stale_claim_is_rejected_by_owner_token_and_generation`
   - valid owner/token/generation passes;
   - wrong owner is rejected;
   - stale generation is rejected.

The tests use the fail-closed `fover_match_test` target and clean up only their
unique test Team and Squad state rows.

## 10. Docker Runtime Verification Results

Docker verification performed:

- isolated test PostgreSQL container healthy;
- isolated test Redis container healthy;
- test database identity: `fover_match_test`;
- test role/owner: `fover_match_test`;
- Alembic revision: `20261202_squad_auto_sync`;
- claim probe state rows: 0 after cleanup.

Not performed:

- application/Worker Docker startup or restart;
- real Scheduler `sync_squad_auto` dispatch;
- real Provider request;
- real Redis cache invalidation through Docker Worker;
- real multi-Worker crash/restart runtime;
- application Docker end-to-end worker test.

Docker runtime verdict: **BLOCKED FOR FULL DOCKER E2E**, with isolated database
and Redis services verified.

No application container was restarted, rebuilt, or stopped.
No application database, Redis DB 0, or production service was modified.

## 11. Existing Regression Test Results

- Squad/lock focused suite: 29 passed.
- Squad/Scheduler/Provider/transaction suite: 68 passed.
- Transfer repository/migration/PostgreSQL suite: 10 passed.
- Resource lock suite including real PostgreSQL: 24 passed.

The existing Player Transfer Handling tests passed and no transfer source or
state behavior was modified.

## 12. Git Status and Diff Summary

Pre-existing worktree modifications and untracked files were preserved.

Newly/explicitly modified source/test files for this implementation:

- `app/services/squad_auto_sync_service.py`
- `app/repositories/team_squad_sync_state_repository.py`
- `app/monitoring.py`
- `tests/test_resource_lock.py`
- `tests/test_squad_auto_sync_service.py`

No source files were committed or staged.
No `git reset`, `git checkout`, `git add .`, commit, or push was performed.

No migration file was created.

## 13. Known Limitations and Unresolved Risks

1. No real application Worker/Docker E2E execution was performed.
2. No real Provider request or live API 429/pagination response was used.
3. No real Worker crash/restart process was killed and restarted.
4. No real Manual/Auto overlap was exercised in two live Workers.
5. Daily capacity uses UTC-day successful completions and Team-operation
   consumption; Provider physical-attempt quota is not a persisted global
   budget ledger.
6. Permanent/authentication/configuration classification depends on snapshot
   metadata and may need Provider diagnostic improvements for unknown cases.
7. FAILED/EXHAUSTED terminal state reset/requeue policy remains an open
   operator-policy decision.
8. Lease renewal was not implemented. The fixed configured lease must be
   sufficient for Provider fetch and commit timing.

## 14. Separate Verdicts

### Source Implementation

**PASS**

The approved source implementation adjustments are present and compile.

### Unit Test Verification

**PASS**

The focused fake/unit and migration structure tests passed.

### PostgreSQL Integration Verification

**PASS WITH LIMITATIONS**

Real isolated SQLAlchemy/PostgreSQL claim/fencing tests passed. Full application
workflows were not executed.

### Concurrency Verification

**PASS WITH LIMITATIONS**

Real PostgreSQL duplicate claim and stale owner/token/generation tests passed.
No real live two-Worker application process test was executed.

### Docker Runtime Verification

**BLOCKED**

The dedicated test containers and database revision were verified, but the
application Worker and Scheduler Docker E2E workflow was not executed.

### Production Readiness

**BLOCKED**

Production Auto Sync remains disabled. Mandatory real Worker, Provider,
two-Worker, crash/recovery, and Docker E2E gates remain unresolved.
