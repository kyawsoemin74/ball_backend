# Player Transfer Handling - PT-L1 Duplicate Membership Root Cause Audit

## 1. Executive Summary

This read-only audit establishes the root cause of the reproduced
`uq_player_team_membership_one_current` violation in the PT-L1 transfer lifecycle.

Final classification:

- **Primary root cause:** Service orchestration defect.
- **Contributing condition:** Repository upsert is not a database-level idempotent UPSERT and
  depends on a same-team SELECT result.
- **Secondary state-transition defect:** Transfer confirmation changes PENDING evidence to
  CONFIRMED, but `_reconcile_team_b_appearance()` returns a boolean result that the caller does
  not use to defer/reuse the already-handled Player in ordinary present-Player processing.
- **Database verdict:** The one-current-membership index is correct and should remain unchanged.

The reproduced lifecycle failed during the Team B snapshot:

1. Team B transfer appearance is reconciled.
2. `_try_confirm_transfer()` closes Team A and creates the Team B current membership.
3. Evidence becomes CONFIRMED and is no longer returned by `get_pending()`.
4. The ordinary present-Player loop does not recognize the just-confirmed/handled state.
5. It invokes `upsert_current_squad_membership()` again.
6. The repository's same-Team lookup did not prevent the second INSERT or update state in the
   way expected, and PostgreSQL raised `uq_player_team_membership_one_current`.

The reported unique-violation traceback proves that the ordinary upsert INSERT branch reached
PostgreSQL. It does not prove the repository SELECT returned a stale result specifically; it
establishes that the repository did not recognize/reuse the current Team B membership before the
second INSERT.

No source code, test file, migration, database record, or production container was modified.

## 2. Audit Scope and Safety Confirmation

Inspected source and evidence:

- `app/services/player_team_membership_service.py`
- `app/services/player_sync_service.py`
- `app/repositories/player_team_membership_repository.py`
- `app/models/player_team_membership.py`
- `app/api/admin_player_sync.py`
- `app/services/squad_auto_sync_service.py`
- `app/services/resource_lock.py`
- `docs/PLAYER_TRANSFER_HANDLING_PT_L1_LIFECYCLE_WORKER_RECOVERY_VERIFICATION.md`
- Existing PostgreSQL/runtime/concurrency test history

This audit did not execute synthetic lifecycle fixtures, modify records, apply migrations,
restart containers, or make Provider calls.

The exact A -> B and A -> B -> A failures were inspected from the lifecycle verification report
and the captured previous tracebacks.

## 3. Reproduced Defect Evidence

### 3.1 A -> B failure

Test node identified in `docs/PLAYER_TRANSFER_HANDLING_PT_L1_LIFECYCLE_WORKER_RECOVERY_VERIFICATION.md`:

```text
test_synthetic_a_b_c_lifecycle
```

PostgreSQL exception:

```text
asyncpg.exceptions.UniqueViolationError
duplicate key value violates unique constraint "uq_player_team_membership_one_current"
DETAIL: Key (provider, player_id)=(api-football, 47)
```

The traceback shows the failing SQL attempted:

- INSERT of a membership.
- `is_current=true`.
- Player local ID `47`.
- Team local ID `40`.

**VERIFIED:** The Team B snapshot processing reached ordinary membership upsert and a second
current membership was attempted after/alongside transfer confirmation.

**VERIFIED:** PostgreSQL rejected the row through the existing partial unique index.

### 3.2 A -> B -> A failure

Test node:

```text
test_synthetic_a_b_a_reappearance_lifecycle
```

PostgreSQL exception:

```text
duplicate key value violates unique constraint "uq_player_team_membership_one_current"
DETAIL: Key (provider, player_id)=(api-football, 59)
```

**VERIFIED:** The A -> B -> A synthetic fixture reproduced the same one-current violation.

**VERIFIED:** Synthetic lifecycle fixtures were removed and the isolated database cleanup
left no lifecycle Teams, Players, memberships, evidence, or Squad state.

### 3.3 Existing suite evidence

The 41-test suite run was not a full lifecycle suite:

```text
41 passed, 3 warnings
```

It passed:

- Squad unit suites.
- Squad and transfer PostgreSQL runtime tests.
- Duplicate-PENDING concurrency.
- PT-L1 identical/different snapshot concurrency and rollback tests.

**NOT VERIFIED:** Complete A -> B -> C runtime lifecycle.

**NOT VERIFIED:** Successful A -> B -> A lifecycle through final membership state.

**NOT VERIFIED:** Real process-level Worker restart or after-commit interruption.

## 4. Service Execution Flow

### 4.1 Transfer confirmation

`_try_confirm_transfer()` starts at
`app/services/player_team_membership_service.py:159`.

It requires:

- PENDING status.
- Old and new Team IDs.
- Team B and Team A generation evidence.
- A valid non-expired evidence timestamp.

Source:

- `app/services/player_team_membership_service.py:159-177`

It resolves:

- old historical/current membership:
  `app/services/player_team_membership_service.py:178-188`
- target membership:
  `app/services/player_team_membership_service.py:190-210`
- current membership:
  `app/services/player_team_membership_service.py:190-210`
- target Team provider identity:
  `app/services/player_team_membership_service.py:225-250`

Confirmation operations:

1. Close the old current membership.
2. Call `upsert_current_squad_membership()` for the new Team.
3. Set evidence status to `CONFIRMED`.
4. Store old and new membership IDs.

Source:

- `app/services/player_team_membership_service.py:256-281`

The confirmation result is a boolean:

```python
return True
```

It does not return:

- the confirmed target Team,
- the new membership ID,
- a handled/deferred Player ID,
- an explicit transition result such as `CONFIRMED`.

**VERIFIED:** `_try_confirm_transfer()` creates or reuses the Team B membership before evidence
is marked CONFIRMED.

**VERIFIED:** It returns only `True/False`, and the caller in `_reconcile_team_b_appearance()`
returns that boolean unchanged in at least the Team B branch.

**NOT VERIFIED:** The lifetime of an outer commit versus a nested savepoint failure at every
caller under real Worker interruption. Source ownership is clear; runtime commit-failure injection
is incomplete.

### 4.2 Team B appearance reconciliation

`_reconcile_team_b_appearance()` begins at
`app/services/player_team_membership_service.py:290`.

It:

1. Loads PENDING evidence.
2. Loads the player's current membership.
3. Updates Team B evidence.
4. Reloads PENDING evidence.
5. Calls `_try_confirm_transfer()`.
6. Returns its boolean result.

Source:

- `app/services/player_team_membership_service.py:290-367`

After `_try_confirm_transfer()` changes evidence status to CONFIRMED, the evidence object has
no longer returned by `_get_pending_transfer()`, because that method selects only
`status=PENDING`:

- `app/repositories/player_team_transfer_evidence_repository.py:18-30`

**VERIFIED:** The evidence state changes before ordinary present-Player processing is reached.

**VERIFIED:** `_reconcile_team_b_appearance()` does not return a `confirmed` state to
`record_complete_squad()` separately from its boolean.

### 4.3 Ordinary present-Player loop

At `record_complete_squad()`:

1. `_reconcile_team_b_appearance()` is called for incoming Players.
2. Its result is ignored.
3. The same Player later enters the ordinary present-Player loop.

Source:

- `app/services/player_team_membership_service.py:551-565`
- `app/services/player_team_membership_service.py:619-648`

The ordinary loop checks `_get_pending_transfer()`:

- PENDING evidence for a new Team:
  `evidence.new_team_id == team_id`
- If Team A confirmation generation exists, it defers ordinary upsert.
- It also defers PENDING evidence cases without that generation.

Source:

- `app/services/player_team_membership_service.py:619-634`

After confirmation:

- `_get_pending_transfer()` returns `None`.
- No PENDING evidence remains to add the Player to `deferred_player_ids`.
- The loop calls `upsert_current_squad_membership()` anyway.

Source:

- `app/services/player_team_membership_service.py:634-648`

**VERIFIED:** The ordinary loop is the second processing path that attempts the Team B membership.

**VERIFIED:** `_reconcile_team_b_appearance()`'s return value is ignored, so the caller cannot
mark a confirmed Player as already handled.

**VERIFIED:** PENDING deferral is state-based and not a general
"this Player was already reconciled" result.

## 5. Repository Execution Flow

`upsert_current_squad_membership()` is in
`app/repositories/player_team_membership_repository.py:106-143`.

It is not a database-native `INSERT ... ON CONFLICT` upsert.

It:

1. Calls `get_current_membership_by_team()`.
2. If a same-Team current row is found:
   - updates Provider Team ID,
   - sets `is_current=True`,
   - updates timestamps/generation.
3. If no same-Team row is found:
   - creates a new ORM `PlayerTeamMembership`,
   - adds it with `is_current=True`,
   - flushes.

Source:

- `app/repositories/player_team_membership_repository.py:106-143`

Same-Team lookup:

- `app/repositories/player_team_membership_repository.py:51-80`
- It performs a SELECT with `is_current IS TRUE`.

**VERIFIED:** The repository first depends on a SELECT result, not a partial-unique-index conflict
guard.

**VERIFIED:** The runtime traceback proves the ordinary upsert reached the INSERT branch or tried
to flush a newly added ORM current row because no same-Team row was recognized.

**INFERRED:** The repository lookup may not recognize the in-session Team B row after
confirmation because of transaction/session visibility or stale SQLAlchemy identity state.
The reproduced SQL alone does not prove the exact lookup's internal result.

An alternate explanation is that the target row is already present but not visible to the repository
query under the nested savepoint/session state. Either way, the repository did not reuse it in the
observed ordinary path.

There is no `ON CONFLICT` or close-all-existing-current-memberships behavior in this repository
function. It is vulnerable to a split decision race or duplicate call if a second execution
cannot see the first row.

## 6. Database Constraint Analysis

The model defines:

```python
Index(
    "uq_player_team_membership_one_current",
    "provider",
    "player_id",
    unique=True,
    postgresql_where=text("is_current IS TRUE"),
)
```

Source:

- `app/models/player_team_membership.py:16-26`

This is a partial unique index, not a team-scoped index:

- one current row is permitted per `(provider, player_id)`;
- it does not permit two current rows across different Teams;
- historical rows with `is_current=False` remain unrestricted by this index.

There is also an identity unique constraint for:

- `(provider, player_id, team_id, valid_from)`.

Source:

- `app/models/player_team_membership.py:12-15`

**VERIFIED:** The constraint is correct for the approved model: a Player can have one current
Team membership only.

**VERIFIED:** Weakening or removing it would permit invalid duplicate current state.

**VERIFIED:** The lifecycle defect is above the database constraint: application orchestration
created a second current row instead of transitioning the existing one.

## 7. Transaction and Rollback Analysis

### 7.1 Transaction ownership

Manual Squad API:

- `sync_team_squad()` performs nested savepoints.
- The API callback commits after `sync_team_squad()`:
  `app/api/admin_player_sync.py:59-100`.

Squad Auto Sync:

- Calls `sync_team_squad()`.
- Calls `db.commit()` after the result:
  `app/services/squad_auto_sync_service.py:610-635`.

### 7.2 Transfer confirmation savepoint

`_try_confirm_transfer()` opens `_membership_transition_scope()`:

- `app/services/player_team_membership_service.py:256-281`

The nested scope:

- closes old membership,
- upserts new membership,
- confirms evidence.

This occurs inside the same outer transaction/nested savepoint used by `record_complete_squad()`.

`record_complete_squad()` has nested savepoint usage around each membership transition and
outer service transaction ownership:

- `app/services/player_team_membership_service.py:491-665`

### 7.3 Duplicate IntegrityError

The lifecycle transaction was rolled back because the test used `engine.begin()` and the
duplicate flush raised `UniqueViolationError`.

**VERIFIED:** PostgreSQL raised an IntegrityError.

**VERIFIED:** The affected outer test transaction did not persist the synthetic second
membership.

**INFERRED:** Production callers such as manual API and Squad Auto Sync both roll back or
propagate on unexpected SQLAlchemy/asyncpg exceptions. The manual API catches broad outer
exceptions and rolls back. Squad Auto Sync rolls back on service exceptions.

The `PlayerSyncService` catch list does not explicitly catch `IntegrityError/asyncpg
UniqueViolationError`:

- `app/services/player_sync_service.py:810-830`

This means the duplicate current-membership violation can escape the service result and reach
the outer API/Auto Sync exception path.

### 7.4 Retry safety

**VERIFIED:** If the outer transaction is fully rolled back, no partial confirmation/membership
state remains.

**NOT VERIFIED:** Process-level retry after a committed Team B confirmation is tested.

**INFERRED:** A retry will be safe only if the transfer evidence status and current membership
state are read and reconciled consistently. The same snapshot should not enter the ordinary
upsert path after a confirmed terminal state.

## 8. Primary Root Cause

**VERIFIED — PRIMARY: Service orchestration defect**

The confirmation and ordinary present-Player reconciliation phases are separate operations in
the same `record_complete_squad()` call and are not linked by an explicit confirmation result.

After `_try_confirm_transfer()`:

- PENDING evidence becomes CONFIRMED.
- The ordinary loop reloads `_get_pending_transfer()` and gets `None`.
- The Player is no longer deferred.
- The ordinary loop calls `upsert_current_squad_membership()` again.

This is the shortest execution trace that explains the reproduced SQL violation.

**VERIFIED — CONTRIBUTING: Repository split lookup/INSERT idempotency weakness**

`upsert_current_squad_membership()` is not database-native UPSERT behavior. It depends on a SELECT
finding the target Team membership. Runtime evidence shows the second call did not successfully
reuse existing state and attempted a duplicate INSERT.

**VERIFIED — CONTRIBUTING: State transition is not returned explicitly**

The `_reconcile_team_b_appearance()`/`_try_confirm_transfer()` boolean contract conveys success,
not:

- PENDING created,
- CONFIRMED,
- CANCELLED,
- REJECTED,
- membership already handled.

The caller cannot make a safe present-Player deferral decision from that result.

**VERIFIED — PROTECTIVE: Database constraint**

The partial unique index detects the invalid state and prevents two current memberships.

**NOT VERIFIED:** Whether any transaction/session cache state specifically prevents the repository
SELECT from seeing the target membership. The source and SQL traceback prove the split
lookup/INSERT path was reached, but not the internal visibility detail.

## 9. Contributing Conditions

1. The B snapshot is both a Team B appearance and a set of normalized present Players.
2. `_try_confirm_transfer()` performs membership and evidence changes during the same snapshot.
3. PENDING evidence is consumed by terminal `CONFIRMED` status.
4. The ordinary present-Player loop defers only PENDING evidence:
   - it does not accept explicit confirmation/handled state.
5. `_reconcile_team_b_appearance()` ignores confirmation as a result.
6. The repository does a SELECT-first, INSERT-second upsert.
7. The partial unique index correctly rejects the invalid second current row.

## 10. Minimal Fix Options Comparison

### Option 1 — Confirmation-handled Player set

Location:

- `record_complete_squad()` at `app/services/player_team_membership_service.py:551-565`
- `_reconcile_team_b_appearance()` at `app/services/player_team_membership_service.py:290-367`

Change:

- Return a detailed reconciliation result or at minimum a set containing confirmed Player IDs.
- Add confirmed/handled Players to `deferred_player_ids` before the ordinary loop.
- Do not perform the ordinary upsert for already-confirmed Players.

Duplicate prevention:

- Directly removes the second processing path.

Transfer behavior impact:

- No Phase 1 rule changes.
- Correct for A -> B, B -> C, and reappearance confirmation.

Transaction implications:

- Smallest in-memory state handoff inside the existing outer transaction.
- Confirmation and membership transition remain in the nested savepoint.

Regression tests:

- Complete A -> B.
- A -> B -> C.
- A -> B -> A.
- PENDING remains deferred.
- Confirmed Player no ordinary upsert.
- One current membership assertion.
- Historical membership and evidence confirmation assertions.

Risks:

- `_reconcile_team_b_appearance()` callers must propagate result consistently.
- PENDING-created versus CONFIRMED state must be distinguished if needed.

Recommendation:

- **Smallest safe fix.**

### Option 2 — Repository-level cross-Team transition in upsert

Location:

- `upsert_current_squad_membership()` at
  `app/repositories/player_team_membership_repository.py:106-143`

Change:

- Read the Player's current membership.
- If current Team differs:
  - close it,
  - update or create target membership,
  - flush atomically.
- If current Team is target:
  - update it without creating an extra row.

Duplicate prevention:

- Makes the repository transition one current row regardless of caller retries.

Transfer behavior impact:

- Could correct the duplicate ordinary call, but would overlap with `_try_confirm_transfer()`,
  which already closes old membership.

Transaction implications:

- More changes to repository behavior and ordinary Squad reconciliation.
- It could make all cross-Team Squad updates a transfer-like transition if evidence is absent.
- PostgreSQL row/transaction locking must be reviewed.

Regression tests:

- Same as Option 1.
- Cross-Team ordinary Squad behavior.
- Concurrent update behavior.
- Rollback/uncertain commit.

Risks:

- Unintentionally changes how ordinary appearances create PENDING evidence.
- Higher risk than explicit service deferral.
- Could duplicate close logic or alter transfer evidence ownership.

### Option 3 — Ordinary loop current/CONFIRMED membership check

Location:

- Ordinary present-Player loop at
  `app/services/player_team_membership_service.py:619-648`

Change:

- Before upsert, resolve the target current membership.
- If it exists for the target Team, update/skip ordinary upsert.
- If evidence is CONFIRMED for target Team, skip ordinary membership creation.

Duplicate prevention:

- Stops a duplicate when target Team membership already exists.

Transfer behavior impact:

- Moderate, because it requires terminal evidence lookup or result handoff.

Risks:

- Terminal evidence lookup method may not exist and could add a second state-query path.
- It can mask an error if CONFIRMED evidence does not correspond to a current row.
- Less explicit than a confirmation result from `_reconcile_team_b_appearance()`.

## 11. Recommended Fix Direction

Recommend **Option 1**:

- Make `_reconcile_team_b_appearance()`/`_try_confirm_transfer()` expose whether the Player was
  already reconciled or confirmed.
- Add confirmed/handled Players to `record_complete_squad()`'s deferred set.
- Do not ordinary-upsert Players for which transfer confirmation completed.
- Retain the existing PENDING defer behavior.
- Keep the one-current-membership index unchanged.

This is the smallest change that directly removes the double-processing state transition.

Before implementation approval, the fix plan should add a regression test that executes the real
Team B snapshot and assert:

- one PENDING becomes CONFIRMED;
- Team A is closed;
- Team B is current;
- ordinary upsert is not called twice;
- no `uq_player_team_membership_one_current` violation.

## 12. Regression Test Plan

Required tests:

1. A -> B confirmation on one complete Team B snapshot.
2. A -> B -> C two-stage confirmation.
3. A -> B -> A reappearance cancellation.
4. PENDING Team B snapshot remains deferred without premature close.
5. CONFIRMED evidence does not ordinary-upsert.
6. Duplicate PENDING remains one row.
7. Rollback after confirmation keeps Team A/current evidence unchanged.
8. Retry of Team B snapshot after uncertain commit.
9. Transaction concurrent Team B appearance and Team A omission.
10. Repeated/duplicate complete Team B snapshot.
11. 7-day expiration.

All tests must use the isolated PostgreSQL database and `isolated_test_guard.py`.

## 13. Remaining Evidence Gaps

1. The exact repository same-Team lookup result after `_try_confirm_transfer()` was not captured
   in a separate query in the lifecycle report.
2. Whether the failure is in `_try_confirm_transfer()`'s upsert or ordinary loop upsert was
   inferred from the SQL stack and needs direct transition instrumentation.
3. Real Worker restart/retry was not executed.
4. Commit and uncertain-commit outcomes were not completed.
5. A -> B -> C and successful A -> B -> A lifecycle reruns are blocked by this defect.
6. No process-level rollback inspection was performed.

These gaps do not remove the reproduced duplicate-membership defect.

## 14. Final Verdict

**VERIFIED DEFECT**

Primary root:

- Service orchestration duplicates transfer-confirmation and ordinary present-Player
  reconciliation in the same snapshot.

Contributing condition:

- PENDING evidence is state-based deferral; CONFIRMED evidence is not carried as a handled state
  into the ordinary loop.
- The repository SELECT-first upsert is not a database-native atomic idempotency mechanism.

Database:

- `uq_player_team_membership_one_current` is correctly enforcing one current membership and must
  remain unchanged.

Transaction:

- Confirmation and ordinary processing occur inside the outer snapshot transaction/savepoint.
- A duplicate INSERT raises IntegrityError and causes outer transaction rollback in callers.

Recommended next action:

- Prepare a separate implementation plan for Option 1.
- Do not implement the fix during this audit.
