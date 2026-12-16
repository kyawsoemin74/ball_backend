# Player Transfer Handling - PT-L1 New Duplicate Membership Fix Design

## 1. Executive Summary

This design addresses the unresolved duplicate current-membership defect during a complete
Squad reconciliation.

The current implementation has two competing present-Player paths:

1. Team B/transfer reconciliation in `_reconcile_team_b_appearance()`.
2. Ordinary present-Player upsert in `record_complete_squad()`.

Both paths can execute for the same Player in the same snapshot. A PENDING transfer may confirm
membership in the first path, become CONFIRMED, and then leave the same Player eligible for the
ordinary upsert path.

Recommended architecture:

- A Player is reconciled exactly once as present in `record_complete_squad()`.
- `_reconcile_team_b_appearance()` becomes a typed reconciliation step, not a boolean side effect
  that the caller cannot interpret.
- `_try_confirm_transfer()` owns Team A close/Team B create/CONFIRMED evidence only.
- The present-Player reconciliation function decides whether ordinary upsert is required.
- If transfer confirmation occurs, ordinary upsert is not executed for that Player.
- The existing one-current partial unique index remains the final integrity guard.
- No migration is required.

This design differs from both failed attempts:

- It does not rely on terminal evidence lookup visibility.
- It does not depend on a handled-Player set accumulated after evidence state changes.
- It makes the present-Player reconciliation decision once and propagates a typed outcome.

## 2. Audit Documents Reviewed

- `docs/PLAYER_TRANSFER_HANDLING_PT_L1_SECOND_FAILURE_ROOT_CAUSE_AUDIT.md`
- `docs/PLAYER_TRANSFER_HANDLING_PT_L1_DUPLICATE_MEMBERSHIP_FIX_IMPLEMENTATION_REPORT.md`
- `docs/PLAYER_TRANSFER_HANDLING_PT_L1_DUPLICATE_MEMBERSHIP_FIX_PLAN.md`
- `docs/PLAYER_TRANSFER_HANDLING_PT_L1_LIFECYCLE_WORKER_RECOVERY_VERIFICATION.md`
- `docs/PLAYER_TRANSFER_HANDLING_PT_L1_SYNTHETIC_RUNTIME_CONCURRENCY_VERIFICATION.md`

No temporary implementation or temporary test source was used as an active implementation.

## 3. Source Files and Exact Line References

Current source locations:

- `app/services/player_team_membership_service.py`
  - `_try_confirm_transfer()`: lines 160-284
  - `_reconcile_team_b_appearance()`: lines 291-367
  - `record_complete_squad()`: lines 492-665
  - present-Player loop: lines 619-648
- `app/repositories/player_team_membership_repository.py`
  - current membership lookup: lines 45-80
  - close current membership: lines 82-95
  - repository upsert: lines 106-143
- `app/repositories/player_team_transfer_evidence_repository.py`
  - PENDING lookup: lines 20-30
  - PENDING upsert: lines 48-111
  - Team B evidence update: lines 113-140
  - confirmation: lines 237-250
- `app/models/player_team_membership.py`
  - one-current partial unique index: lines 16-26
- `app/models/player_team_transfer_evidence.py`
  - state constraints/indexes: lines 13-130
- `app/services/player_sync_service.py`
  - service call and nested transaction: lines 790-815
- `app/api/admin_player_sync.py`
  - outer commit/rollback: lines 59-100
- `app/services/squad_auto_sync_service.py`
  - outer commit/rollback: lines 610-635

## 4. Previous Fix Attempts

### 4.1 First attempt

First attempt:

- propagate an explicit Team B reconciliation result;
- track confirmed Player IDs;
- add IDs to `deferred_player_ids`;
- skip ordinary upsert.

Actual first traceback:

- PostgreSQL raised `uq_player_team_membership_one_current`.
- Constraint key: `(provider, player_id)=(api-football, 47)`.
- The ordinary present-Player loop reached `upsert_current_squad_membership()`.
- `db.flush()` attempted the duplicate INSERT.

Why this mechanism did not work in the temporary implementation:

- The exact `_reconcile_team_b_appearance()` result and whether `_try_confirm_transfer()` returned
  `True` are not preserved in the available traceback.
- The temporary handled-state set was not proven to contain the Player before ordinary processing.
- The stack therefore shows that ordinary upsert still reached its SQL flush.

Evidence confidence:

- Duplicate SQL path: **VERIFIED**
- Exact result propagation failure: **NOT VERIFIED**

### 4.2 Second attempt

Second attempt:

- add a terminal CONFIRMED evidence lookup;
- skip ordinary upsert if evidence referred to the target Team.

Actual second traceback:

- PostgreSQL raised the same one-current constraint.
- Constraint key: `(provider, player_id)=(api-football, 77)`.
- The ordinary loop still reached `upsert_current_squad_membership()`.

Why this mechanism failed:

- A terminal evidence lookup is secondary state, not an operation-local reconciliation result.
- The temporary source and trace do not prove whether evidence was CONFIRMED, visible, or targeted
  at the exact ordinary-loop check.
- The ordinary loop remained a competing second membership write.

Evidence confidence:

- Duplicate SQL path: **VERIFIED**
- Exact terminal evidence visibility failure: **NOT VERIFIED**

## 5. First Failure Root Cause

**VERIFIED:** The failure occurred after A -> B evidence reconciliation reached the ordinary
present-Player upsert.

**INFERRED:** The temporary handled-state propagation did not cover or defer the Player before
the ordinary upsert.

**NOT VERIFIED:** Whether `_try_confirm_transfer()` returned false, a result did not propagate,
or an implementation branch failed to add the Player ID.

The failure is not attributable to PT-L1 digest/generation logic.

## 6. Second Failure Root Cause

**VERIFIED:** The second attempt still reached the ordinary present-Player upsert and
`db.flush()` under the one-current constraint.

**INFERRED:** The terminal evidence lookup was not a reliable primary state handoff for this
same-snapshot operation.

**NOT VERIFIED:** Exact evidence row visibility and identity at the terminal-evidence query.

The failure is the same ordinary upsert path, not a separate new constraint defect.

## 7. Failure Comparison

| Investigation | First attempt | Second attempt |
|---|---|---|
| Intended prevention | Operation-local handled Player set | Terminal CONFIRMED evidence lookup plus handled state |
| Actual execution path | Confirmation reconciliation followed by ordinary present-Player upsert | Same |
| Exact failure stage | Ordinary `upsert_current_squad_membership()` `db.flush()` | Same |
| Actual failed operation | INSERT for target Team B current membership | INSERT for target Team B current membership |
| Why prevention failed | Explicit result/Player set not proven to reach ordinary loop | Terminal evidence did not reliably produce a skip |
| Evidence confidence | Duplicate path confirmed; propagation detail not fully verified | Duplicate path confirmed; terminal evidence visibility not fully verified |

Shared root:

- The present-Player reconciliation decision is split across Team B evidence reconciliation and
  ordinary membership upsert.

Separate uncertainty:

- Whether the temporary implementation returned/wrapped the confirmation state correctly.
- Whether the terminal evidence lookup saw the in-snapshot CONFIRMED state.

## 8. Verified Root Cause

**VERIFIED:** The Player is processed twice for membership state in the same snapshot:

1. Transfer confirmation creates or reuses Team B membership.
2. Ordinary present-Player processing executes membership upsert again.

**VERIFIED:** `_reconcile_team_b_appearance()` returns boolean and its caller ignores the value.

**VERIFIED:** `_try_confirm_transfer()` and evidence confirmation are in the same nested
transaction/savepoint as ordinary Squad reconciliation.

**VERIFIED:** The repository performs a SELECT-first INSERT/UPDATE and is not a database-native
atomic UPSERT.

**VERIFIED:** The database constraint correctly rejects the invalid second current row.

**NOT VERIFIED:** The exact SQLAlchemy identity-map/flush state immediately before the duplicate
INSERT.

## 9. Root Cause Confidence and Remaining Unknowns

High confidence:

- Transfer confirmation can create Team B.
- The ordinary present loop can run afterward.
- The ordinary loop can call `upsert_current_squad_membership()`.
- PostgreSQL rejects the second current row.

Unknown:

- Which temporary implementation branch prevented the handled set from being added.
- Whether terminal evidence was visible at that exact loop position.
- Exact retry/commit/identity-map behavior in the failed temporary test.

No fix should rely on resolving these unknowns as database evidence after the fact.

## 10. Architectural Alternatives

### Option A — Explicit reconciliation outcome propagation

Pros:

- Directly communicates confirmation or PENDING/PENDING-created state.
- Small function-scope change.

Why previous implementation was not sufficient:

- The first attempt did not prove that the Player ID/result reached the ordinary loop.
- Boolean/outcome propagation can still leave a second code path if it is not the only
  present-Player reconciliation decision.

It should not be the sole mechanism.

### Option B — Single authoritative membership reconciliation path

Recommended.

The service should decide once per present Player:

- normal membership upsert;
- PENDING transfer evidence update/creation;
- transfer confirmation;
- reappearance cancellation;
- no membership write.

One present-Player reconciliation call should own the complete state transition.

The ordinary present-Player loop should consume that result, not independently process
membership afterward.

### Option C — Existing database state as a safety check

A target-Team current-membership SELECT can prevent an accidental second row.

Limitations:

- It is not enough to prove transfer confirmation rules.
- It can race unless locking/serialization is explicit.
- It could only update/reuse a target membership without preserving PENDING/evidence semantics.

It is a defensive check, not the primary fix.

### Option D — Repository-level idempotency

The repository should remain unchanged unless implementation proves a separate repository defect.

Reasons:

- Ordinary cross-Team upsert semantics are owned by transfer evidence logic.
- Broad repository cross-Team closing could create a PENDING/CANCELLED/CONFIRMED architecture
  bypass.
- `ON CONFLICT` would need to update/close other current rows correctly.
- Catching and ignoring IntegrityError would hide legitimate transaction bugs.

The unique constraint remains the final safeguard.

### Option E — Split present and omitted reconciliation

This is part of Option B.

Present Players are reconciled by one authoritative path.

Omitted Players are reconciled afterward only for Team A omission evidence.

This prevents present and transfer paths from competing for the same Player.

## 11. Recommended Fix Architecture

Recommended: **Option B with a typed reconciliation outcome**.

Implement one function that reconciles a present Player:

```text
reconcile_present_player(
    db,
    team,
    player,
    snapshot generation,
    observed time,
)
```

It returns a typed outcome:

```text
NORMAL_UPSERT
PENDING_CREATED
PENDING_UPDATED
TRANSFER_CONFIRMED
REAPPEARED_CANCELLED
REJECTED
NO_WRITE
```

The `record_complete_squad()` present-Player loop must call this function once and use its outcome
to determine the final state. It must not call `_reconcile_team_b_appearance()` and then run
ordinary upsert in a separate branch for the same Player.

The existing `_try_confirm_transfer()` remains responsible for atomic Team A close, Team B
upsert, and evidence confirmation.

## 12. Detailed Execution Flow

### 12.1 PENDING evidence

For a present Player:

1. Load PENDING evidence.
2. If evidence belongs to original Team:
   - cancel PENDING reappearance;
   - return `REAPPEARED_CANCELLED`;
   - upsert/retain original Team membership normally.
3. If evidence has another new Team:
   - reject conflicting evidence;
   - return `REJECTED`;
   - perform no ordinary cross-Team upsert.
4. If evidence is for this Team:
   - update Team B evidence;
   - try confirmation;
   - if confirmed:
     - `_try_confirm_transfer()` closes/creates/CONFIRMs;
     - return `TRANSFER_CONFIRMED`;
     - do not ordinary-upsert.
   - if not confirmed:
     - return `PENDING_UPDATED`;
     - do not ordinary-upsert.

### 12.2 No PENDING evidence

For a present Player:

1. Load current membership.
2. If current Team equals snapshot Team:
   - return `NORMAL_UPSERT`;
   - update current row.
3. If current Team differs:
   - create PENDING A -> B evidence;
   - return `PENDING_CREATED`;
   - do not ordinary-upsert.
4. If current membership is None:
   - preserve existing closed-membership/reappearance logic;
   - return `NORMAL_UPSERT` or `PENDING/CONFIRMED` according to existing rules.

### 12.3 Omissions

After present-Player decisions:

- iterate current memberships absent from the snapshot;
- run `_reconcile_team_a_omission()`;
- preserve PENDING/protection and closure behavior.

No omitted Player is ordinary-upserted.

### 12.4 Confirmation

`_try_confirm_transfer()` remains atomic:

1. close old Team A row;
2. upsert/reuse Team B row;
3. confirm evidence;
4. return a typed success/failure outcome.

The present-Player reconciliation function consumes the outcome and emits
`TRANSFER_CONFIRMED`, so ordinary upsert is not repeated.

## 13. Function-Level Change Plan

Potential exact changes:

| File | Function | Current responsibility | Proposed responsibility |
|---|---|---|---|
| `app/services/player_team_membership_service.py` | `_reconcile_present_player()` | None | One authoritative present-Player state decision |
| `app/services/player_team_membership_service.py` | `_try_confirm_transfer()` | Boolean transfer confirmation | Typed confirmation outcome plus existing atomic transition |
| `app/services/player_team_membership_service.py` | `_reconcile_team_b_appearance()` | Direct boolean Team B reconciliation | Delegate into present-Player reconciliation or become compatibility wrapper |
| `app/services/player_team_membership_service.py` | `record_complete_squad()` | Calls Team B reconciliation and later ordinary upsert separately | Calls `_reconcile_present_player()` once; omissions processed separately |
| `app/repositories/player_team_membership_repository.py` | `upsert_current_squad_membership()` | SELECT-first target upsert | No change unless implementation proves it needs a separate atomic update |
| `app/repositories/player_team_transfer_evidence_repository.py` | existing methods | PENDING/evidence state transitions | No change unless terminal evidence replay needs a dedicated query |
| `tests/test_squad_membership_sync.py` | membership service tests | Unit/service fake coverage | Typed outcome and no-double-upsert assertions |
| `tests/test_player_team_transfer_postgresql_runtime.py` | transfer runtime | Repository/confirmation probes | Real Team B present-Player + confirmation lifecycle |
| `tests/test_player_team_transfer_full_service_postgresql.py` | service-level PostgreSQL | Direct PENDING fixture | Real `PlayerSyncService.sync_team_squad()` A -> B/C/A |

The exact name `_reconcile_present_player()` is proposed, not existing.

No migration file is proposed.

## 14. Transaction and Concurrency Design

The complete present/omission reconciliation remains in the existing outer transaction.

Manual API:

- `sync_team_squad()` executes nested savepoints.
- API callback commits: `app/api/admin_player_sync.py:59-100`.

Squad Auto Sync:

- commit occurs after `sync_team_squad()`:
  `app/services/squad_auto_sync_service.py:610-635`.

Required transaction behavior:

- close old and create target membership in one nested `_membership_transition_scope()`;
- confirm evidence in the same nested scope;
- no ordinary upsert follows a `TRANSFER_CONFIRMED` outcome;
- rollback reverses close/create/evidence state;
- outer caller owns final commit.

An explicit flush remains in `_try_confirm_transfer()` through close/upsert/evidence repository
methods. No extra commit should be added inside the reconciliation.

Concurrency:

- existing Player advisory lock should continue to cover present Player operations;
- Team state row lock should continue to serialize complete snapshot state;
- the unique current-membership partial index remains the final guard;
- concurrent identical snapshot replay should reuse/refresh target current membership once;
- concurrent different snapshot replay should preserve local state-row serialization.

## 15. Database Integrity and Migration Impact

No migration is required.

Database constraints remain:

- one current membership per `(provider, player_id)`:
  `app/models/player_team_membership.py:16-26`;
- transfer status/terminal evidence constraints:
  `app/models/player_team_transfer_evidence.py:13-130`.

The fix is application orchestration, not schema integrity relaxation.

## 16. Backward Compatibility

Public APIs:

- no response shape change is proposed;
- `sync_team_squad()` should remain the outer service API.

Squad Auto Sync:

- no Scheduler/job change;
- existing outer commit remains.

Repository callers:

- `upsert_current_squad_membership()` remains available and unchanged initially;
- it may still be used only for normal present-Player reconciliation.

Existing evidence:

- PENDING, CONFIRMED, CANCELLED, and REJECTED rows remain valid;
- replay after CONFIRMED should use normal target-current membership behavior;
- no migration or backfill.

## 17. Test Strategy

### Stage 1 — Direct duplicate prevention

- P1 at Team A.
- PENDING evidence to Team B.
- Team B complete snapshot.
- Confirm in `_try_confirm_transfer()`.
- assert ordinary upsert is not called for P1.
- assert one Team B current membership.

### Stage 2 — Real PostgreSQL A -> B

- execute real `PlayerSyncService.sync_team_squad()`;
- real repositories and transaction;
- assert Team A closure and Team B current membership;
- assert evidence CONFIRMED;
- assert no IntegrityError.

### Stage 3 — A -> B -> C

- complete A -> B;
- complete B omission generations;
- C appearance;
- assert A and B historical, C current.

### Stage 4 — A -> B -> A

- complete A -> B;
- Team A reappearance;
- assert PENDING cancelled and Team A current.

### Stage 5 — Rollback/retry

- inject nested savepoint failure;
- outer rollback;
- assert no partial Team B close/create/evidence;
- retry same snapshot;
- assert exactly one confirmation.

### Stage 6 — Concurrency

- two identical Team B snapshots;
- two different present snapshots;
- repeated empty snapshots;
- real PostgreSQL sessions and existing locks.

### Stage 7 — Existing suites

Exact commands:

```text
pytest -q tests/test_squad_membership_sync.py --tb=short
pytest -q tests/test_squad_auto_sync_service.py tests/test_squad_auto_sync_migration.py --tb=short
pytest -q tests/test_player_team_transfer_postgresql_runtime.py
pytest -q tests/test_player_team_transfer_full_service_postgresql.py
pytest -q tests/test_player_team_transfer_concurrency_postgresql.py --tb=short
```

No tests should mock the core transfer and membership logic.

## 18. Acceptance Criteria

The design is acceptable only if implementation:

1. reconciles a present Player once;
2. never ordinary-upserts after transfer confirmation in the same snapshot;
3. preserves PENDING/CONFIRMED/CANCELLED/REJECTED behavior;
4. preserves Team A close and Team B create;
5. preserves historical memberships;
6. keeps exactly one current membership;
7. passes real A -> B, A -> B -> C, A -> B -> A tests;
8. passes rollback/retry tests;
9. passes isolated concurrency tests;
10. adds no migration or constraint change.

## 19. Risks and Rollback Considerations

Risks:

- A typed outcome must cover all `_reconcile_team_b_appearance()` branches.
- Reappearance/cancellation must still execute ordinary Team A membership update.
- PENDING evidence creation must not ordinary-upsert.
- A failed confirmation must not mark the Player handled.
- Rollback must remove both membership and evidence changes.

Rollback:

- application-only forward fix is safest;
- no migration rollback is required;
- preserve evidence and membership records;
- pause Squad Sync if duplicate state is observed;
- do not remove the unique index.

## 20. Implementation Scope

Expected implementation files:

- `app/services/player_team_membership_service.py`
- `tests/test_squad_membership_sync.py`
- `tests/test_player_team_transfer_postgresql_runtime.py`
- `tests/test_player_team_transfer_full_service_postgresql.py`
- `tests/test_player_team_transfer_concurrency_postgresql.py`

No migration is proposed.

No repository or model change is proposed unless implementation evidence demonstrates a separate
SELECT/identity defect.

## 21. Explicit Approval Gate

**DESIGN COMPLETE — IMPLEMENTATION APPROVAL REQUIRED**

This design is not implementation authorization.

The next step requires explicit project-owner approval of the design and a separate implementation
plan before source or test code is changed.
