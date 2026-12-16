# Player Transfer Handling - PT-L1 Duplicate Membership Fix Plan

## 1. Executive Summary

This document prepares a separate implementation plan only for the confirmed duplicate current
membership defect.

Verified root cause:

- Transfer confirmation closes the Team A membership and creates or reuses the Team B membership.
- PENDING evidence becomes CONFIRMED.
- `_reconcile_team_b_appearance()` returns only a boolean.
- `record_complete_squad()` later reloads evidence and no longer finds PENDING.
- The ordinary present-Player loop processes the same Player again and attempts another current
  membership upsert.
- PostgreSQL rejects the duplicate with `uq_player_team_membership_one_current`.

Recommended smallest safe fix:

- Propagate an explicit reconciliation outcome from `_reconcile_team_b_appearance()`.
- Record Players already reconciled or confirmed during the current snapshot operation.
- Skip ordinary membership upsert for those Players.
- Keep `_try_confirm_transfer()` atomic and preserve existing PENDING evidence behavior.
- Keep `uq_player_team_membership_one_current` unchanged.
- Do not change PT-L1 snapshot digest or generation rules.

No source code, test, migration, database record, or container change is authorized by this plan.

## 2. Reference Audit and Verified Root Cause

Primary reference:

- `docs/PLAYER_TRANSFER_HANDLING_PT_L1_DUPLICATE_MEMBERSHIP_ROOT_CAUSE_AUDIT.md`

Related runtime evidence:

- `docs/PLAYER_TRANSFER_HANDLING_PT_L1_LIFECYCLE_WORKER_RECOVERY_VERIFICATION.md`
- `docs/PLAYER_TRANSFER_HANDLING_PT_L1_SYNTHETIC_RUNTIME_CONCURRENCY_VERIFICATION.md`

Verified evidence:

- A synthetic Team B snapshot raised:
  `uq_player_team_membership_one_current`.
- The failing SQL attempted `is_current=true` for a Player with an existing current membership.
- An A -> B -> A synthetic fixture reproduced the same unique violation.
- The 41-test required suite passed, but it does not prove complete real A -> B -> C/A -> B -> A
  lifecycle confirmation.

The exact source path is:

```text
Team B appearance reconciliation
  -> PENDING evidence updated
  -> _try_confirm_transfer()
  -> close Team A membership
  -> upsert Team B membership
  -> evidence becomes CONFIRMED
  -> return to record_complete_squad()
  -> reload PENDING evidence returns none
  -> ordinary present-Player upsert runs again
  -> duplicate current membership constraint violation
```

## 3. Existing Execution Flow

### 3.1 Confirmation

`_try_confirm_transfer()` is at
`app/services/player_team_membership_service.py:159-284`.

It:

1. verifies PENDING state and generation evidence;
2. resolves old/current/target memberships;
3. closes the old membership;
4. upserts the new membership;
5. confirms evidence;
6. returns `True`.

The boolean result indicates success only. It does not identify:

- Player ID,
- target Team,
- newly created versus reused membership,
- CONFIRMED, REJECTED, CANCELLED, or not-ready state.

### 3.2 Team B appearance reconciliation

`_reconcile_team_b_appearance()` is at
`app/services/player_team_membership_service.py:290-367`.

It reloads PENDING evidence and calls `_try_confirm_transfer()`, but returns that boolean to
`record_complete_squad()`.

The caller currently ignores the return:

- `app/services/player_team_membership_service.py:551-565`

### 3.3 Ordinary present-Player processing

The ordinary loop is at
`app/services/player_team_membership_service.py:619-648`.

It defers a Player only while `_get_pending_transfer()` returns PENDING evidence for that Player
and Team combination.

After `_try_confirm_transfer()` changes evidence to CONFIRMED:

- `_get_pending_transfer()` returns `None`;
- no PENDING deferral is added;
- ordinary `upsert_current_squad_membership()` executes again.

### 3.4 Repository behavior

`upsert_current_squad_membership()` is at
`app/repositories/player_team_membership_repository.py:106-143`.

It is a SELECT-first application method, not PostgreSQL-native UPSERT:

- SELECT current membership for the target Team;
- UPDATE the target row if found;
- otherwise add a new ORM row and flush.

The repository does not:

- query and close the Player's current row at another Team,
- use `ON CONFLICT`,
- catch a partial unique-index conflict,
- serialize cross-Team transition with an explicit lock itself.

This is not the primary root; it is a contributing idempotency weakness.

### 3.5 Database protection

`uq_player_team_membership_one_current` is a partial unique index on:

- `provider`
- `player_id`
- `WHERE is_current IS TRUE`

Source:

- `app/models/player_team_membership.py:16-26`

It correctly prevents two current membership rows. It must remain unchanged.

## 4. Proposed Corrected Execution Flow

Add one operation-local reconciliation outcome to `record_complete_squad()`.

For each incoming Player:

1. Load PENDING evidence.
2. Cancel reappearance if Team A equals Team old Team.
3. For Team B appearance reconciliation:
   - PENDING evidence update;
   - transfer confirmation attempt;
   - explicit outcome from reconciliation.
4. If the outcome is `CONFIRMED` or `ALREADY_RECONCILED`, add the Player ID to the operation
   deferred set.
5. Ordinary present-Player processing skips the deferred Player.
6. The existing transfer confirmation remains the only code that closes Team A and creates Team B.
7. Normal Squad behavior continues unchanged for Players not confirmed in this snapshot.

For a non-confirmed PENDING Player, the existing PENDING deferral remains.

For a rejected/cancelled/expired Player, ordinary processing must follow existing behavior:

- reappearance cancellation in Team A is not ordinary-upserted as a transfer;
- reject/expired state must not be treated as a successful confirmation.

The implementation should define a structured result rather than Boolean for new state
handoff. The exact type can be a small immutable dataclass or enum+result tuple, but it must
distinguish at least:

- `CONFIRMED`
- `PENDING_UPDATED`
- `PENDING_CREATED`
- `CANCELLED`
- `REJECTED`
- `NOT_RECONCILED`

The minimum implementation may expose only:

```text
player_id
reconciled_for_present_processing
confirmation_completed
```

but a structured reconciliation result is preferable for regressions and future callers.

## 5. Fix Options Comparison

### Option 1 — Explicit Confirmation/Handled-Player Set

| Evaluation | Required Explanation |
|---|---|
| Change location | `app/services/player_team_membership_service.py`: `_try_confirm_transfer()`, `_reconcile_team_b_appearance()`, `record_complete_squad()` |
| Mechanism | Propagate confirmation/handled status and add confirmed Players to the present-loop deferred set |
| Scope | One service file |
| Transaction | Existing outer transaction/savepoint remains unchanged |
| Concurrency | Existing Player advisory locks and Team state locking remain responsible for serialization |
| Retry | Rollback leaves no state; committed retry sees terminal CONFIRMED evidence and must not ordinary-upsert |
| Lifecycle | Preserves A -> B, A -> B -> C, and A -> B -> A state transitions |
| Risks | Callers must interpret the structured result correctly; PENDING vs terminal evidence must remain distinct |
| Testability | Direct unit result checks plus real PostgreSQL confirmation/retry tests |

This is the recommended option.

### Option 2 — Repository Cross-Team Transition

| Evaluation | Required Explanation |
|---|---|
| Change location | `app/repositories/player_team_membership_repository.py::upsert_current_squad_membership()` |
| Mechanism | SELECT current row; close cross-Team row; update/create target row in same repository call |
| Scope | Repository plus tests; service confirmation may also need cleanup |
| Transaction | Could remain inside the outer transaction |
| Concurrency | Requires explicit row locking and conflict handling |
| Retry | Better general idempotency but can overlap confirmation state transitions |
| Lifecycle | Broad ordinary-snapshot behavior could change |
| Risks | High: ordinary Squad presence might close a current membership outside transfer evidence rules |
| Testability | Requires A/B/C/A return, rollback, concurrency, and ordinary sync regressions |

This is not recommended as the primary fix because it broadens repository responsibility and can
cross into approved transfer evidence ownership.

### Option 3 — Ordinary Loop Target-Current-Membership Check

| Evaluation | Required Explanation |
|---|---|
| Change location | Ordinary present-Player loop in `record_complete_squad()` |
| Mechanism | Before ordinary upsert, load target current membership or terminal evidence |
| Scope | One service method |
| Transaction | Existing transaction boundary |
| Concurrency | Target membership lookup may be race-sensitive without explicit locking |
| Retry | Terminal evidence and membership can be rechecked |
| Lifecycle | Could skip confirmed Player upsert |
| Risks | A stale/missing/CONFIRMED evidence lookup could mask incorrect state |
| Testability | Requires state consistency and evidence assertions |

This is less explicit than a reconciliation result and should not be the primary fix.

## 6. Recommended Minimal Fix

Implement Option 1.

Minimal change set:

1. Define a reconciliation outcome that includes confirmation state.
2. Return that outcome from `_reconcile_team_b_appearance()`.
3. Capture confirmed/handled Player IDs in `record_complete_squad()`.
4. Add those IDs to the existing `deferred_player_ids` set before ordinary upsert.
5. Preserve PENDING deferral and all existing omission/reappearance/expiry logic.
6. Do not modify repository or database constraint.

The repository may remain unchanged for this defect if the service guarantees that no confirmed
Player reaches the ordinary upsert twice. This is the smallest fix because it removes the
double-processing orchestration path rather than adding broad repository transition logic.

## 7. Exact Files and Functions to Change

### 7.1 `app/services/player_team_membership_service.py`

Functions:

- `_try_confirm_transfer()`
- `_reconcile_team_b_appearance()`
- `record_complete_squad()`

Why:

- `_try_confirm_transfer()` and `_reconcile_team_b_appearance()` need an explicit result.
- `record_complete_squad()` needs the operation-local handled/deferred set.

Required behavior changes:

- Confirmation completion is visible to the caller.
- Confirmed Player is excluded from ordinary upsert.
- Existing PENDING/evidence/cancellation behavior remains.

No change required:

- `_reconcile_team_a_omission()` business rules.
- 7-day evidence expiry.
- `uq_player_team_membership_one_current`.
- PT-L1 digest/generation state.

Test proof:

- Unit test with PENDING confirmed in one call.
- Assert ordinary upsert is not called for the confirmed Player.
- Assert target membership is created once and evidence is CONFIRMED.

### 7.2 `tests/test_squad_membership_sync.py`

Why:

- Add direct unit coverage for confirmation + ordinary present-Player behavior.

Required test assertions:

- `_reconcile_team_b_appearance()` returns confirmation state.
- `record_complete_squad()` defers confirmed Player.
- no ordinary membership upsert call after confirmation.
- existing PENDING and reappearance tests remain passing.

No unrelated test changes.

### 7.3 `tests/test_player_team_transfer_postgresql_runtime.py`

Why:

- Add or extend real PostgreSQL confirmation test to execute the Team B present-Player path.

Required assertions:

- exactly one PENDING becomes CONFIRMED;
- exactly one Team B current membership;
- Team A historical membership;
- no unique-constraint violation.

### 7.4 `tests/test_player_team_transfer_full_service_postgresql.py`

Why:

- Add service-level A -> B lifecycle coverage.

Required assertions:

- real `PlayerSyncService.sync_team_squad()` path;
- real membership/evidence/repository objects;
- no duplicate ordinary upsert.

### 7.5 Optional transfer concurrency test

File:

- `tests/test_player_team_transfer_concurrency_postgresql.py`

Why:

- Add confirmation concurrency and retry cases after implementation.

No repository or migration test is needed unless implementation choices expand.

## 8. Detailed Implementation Steps

1. Introduce a small reconciliation outcome or tuple in the membership service module.
2. Keep `_try_confirm_transfer()` atomic inside `_membership_transition_scope()`.
3. Modify `_reconcile_team_b_appearance()` to return:
   - explicit confirmation result on successful confirmation;
   - PENDING/PENDING-created/CANCELLED/REJECTED/NOT-RECONCILED outcomes for other branches.
4. In `record_complete_squad()`, initialize `reconciled_player_ids` or
   `confirmed_player_ids`.
5. Capture the reconciliation outcome for each incoming Player.
6. Add confirmed/handled Player IDs to `deferred_player_ids`.
7. Preserve PENDING evidence deferral in the ordinary loop.
8. In the ordinary loop:
   - skip deferred confirmed/handled Players;
   - ordinary-upsert all other eligible present Players.
9. Preserve old membership close, evidence confirm, and historical membership behavior.
10. Run unit tests before PostgreSQL tests.

## 9. Transaction and Concurrency Safety

### 9.1 Transaction ownership

Keep existing owner:

- manual API: commit in callback;
- Squad Auto Sync: commit after `sync_team_squad()`;
- nested savepoint: membership/evidence confirmation.

The new deferral set is in-memory only for the current `record_complete_squad()` call.

### 9.2 Concurrency

The fix should use existing:

- Team resource lock;
- Player advisory lock for present IDs;
- state row lock;
- database unique constraint.

No new global lock is required.

Concurrent identical/different snapshots still require real PostgreSQL verification.

### 9.3 Rollback

If `_try_confirm_transfer()` or ordinary processing raises:

- nested savepoint rolls back transfer-related membership/evidence changes;
- outer transaction caller rolls back or raises;
- no partial confirmation state should remain.

### 9.4 Retry

After rollback:

- PENDING evidence remains or is retried according to outer rollback;
- no state is committed.

After successful commit:

- evidence should be CONFIRMED;
- current membership should be Team B;
- replay should not ordinary-upsert or confirm again.

## 10. Regression Test Implementation Plan

### 10.1 Direct duplicate regression

Create one real PostgreSQL test that:

1. creates Team A, Team B, and P1;
2. creates Team A current membership;
3. processes A omission generations;
4. processes B containing P1;
5. asserts one P1 current membership at B;
6. asserts no unique constraint violation;
7. asserts PENDING is CONFIRMED.

### 10.2 A -> B

Assert:

- Team A current row closed;
- Team B current row current;
- historical Team A row preserved;
- evidence CONFIRMED;
- exactly one current row.

### 10.3 A -> B -> C

Add a complete two-stage test:

1. transfer P1 A -> B;
2. B omission generations;
3. C appearance;
4. confirm B -> C;
5. Team A and Team B historical;
6. Team C only current.

### 10.4 A -> B -> A

Add:

1. transfer P2 A -> B;
2. return Team A appearance;
3. PENDING is CANCELLED;
4. exactly one Team A current membership;
5. no duplicate INSERT.

### 10.5 Existing behavior

Preserve tests for:

- PENDING evidence,
- duplicate snapshot generation,
- reappearance cancellation,
- 7-day expiry,
- ordinary Squad synchronization,
- historical memberships.

## 11. Test Execution Order

1. Run focused unit test.
2. Run `tests/test_squad_membership_sync.py`.
3. Run Squad Auto Sync and migration suites.
4. Run transfer repository runtime tests.
5. Run A -> B PostgreSQL test.
6. Run A -> B -> C/A -> B -> A tests.
7. Run concurrency and rollback tests.
8. Run the complete required six-file suite.
9. Run compileall and git diff check.

All tests require the positive isolated guard and real `fover_transfer_audit_test`.

## 12. Acceptance Criteria

The implementation is acceptable only if:

1. Team B confirmation creates exactly one current membership.
2. Ordinary present-Player processing does not reprocess confirmed Player.
3. Team A historical membership is preserved.
4. PENDING evidence becomes CONFIRMED once.
5. A -> B -> C final state has only Team C current.
6. A -> B -> A return cancels PENDING and restores Team A.
7. No `uq_player_team_membership_one_current` violation occurs.
8. 7-day expiry, duplicate PENDING, digest, and generation behavior remain unchanged.
9. Transaction rollback leaves no partial confirmation.
10. Concurrent/retry tests pass or remaining limitations are explicit.

## 13. Rollback Strategy

Application rollback:

- Restore previous application binary.
- No migration rollback is required unless other PT-L1 schema changes are present.
- Preserve evidence and membership rows.

If the fix is faulty in production:

- pause Squad Sync;
- preserve PENDING/CONFIRMED evidence;
- do not manually rewrite generations;
- do not remove the unique constraint;
- forward-fix with a corrected reconciliation result.

## 14. Deployment Considerations

Deployment should:

1. stop mixed old/new semantic processing;
2. deploy migration if not already applied;
3. deploy application;
4. smoke-test PENDING/confirmed A -> B;
5. resume Squad Sync.

No migration should be added by this fix if the PT-L1 migration already exists.

## 15. Out-of-Scope Items

This plan does not include:

- PT-L1 digest/generation redesign;
- PT-L3 snapshot chronology;
- PT-L2 omitted-Player advisory locking;
- PT-L4 startup recovery;
- database constraint removal;
- migration creation;
- Provider/Scheduler/Worker redesign.

## 16. Remaining Risks and Evidence Gaps

1. `_try_confirm_transfer()` currently returns boolean and no handled-state metadata.
2. Existing unit mocks may not assert `_reconcile_team_b_appearance()` result.
3. Real A -> B -> C and retry tests are required.
4. Concurrent Team B appearance and Team A omission need runtime evidence.
5. The exact SQLAlchemy visibility mechanism for the repository lookup was not proven.
6. Confirmed evidence retry after committed confirmation needs explicit test coverage.

## 17. Approval Checklist

**DESIGN / IMPLEMENTATION PLAN COMPLETE — AWAITING USER APPROVAL**

Implementation should not begin until separately authorized.
