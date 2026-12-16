# Player Transfer Handling - PT-L1 Second Failure Root Cause Audit

## 1. Executive Summary

Final verdict: **ORIGINAL DEFECT STILL UNRESOLVED**

The previous fix attempt did not create a new, independent application defect. The exact
temporary tracebacks show that both lifecycle failures reached the ordinary present-Player
membership upsert after Team B/transfer confirmation processing.

First temporary traceback:

- Baseline implementation.
- Team B snapshot containing P1.
- P1 ordinary `upsert_current_squad_membership()` attempted.
- PostgreSQL raised `uq_player_team_membership_one_current`.

Second temporary traceback:

- Terminal-confirmed evidence lookup was temporarily added.
- The confirmed-evidence fallback did not prevent the same ordinary upsert.
- The failure remained `uq_player_team_membership_one_current`.

No test setup evidence disproves the fixture:

- The fixture created P1 at Team A.
- The fixture submitted two successful Team A omissions.
- It submitted a complete Team B snapshot containing P1.
- This is consistent with the approved A -> B evidence sequence.

The implementation changes and temporary lifecycle test were reverted. The one-current
constraint remains active and is not the source of the defect.

## 2. Audit Scope and Safety Confirmation

Inspected:

- Temporary output:
  `1797148587131-copilot-tool-output-9448-c16488cb-5c0f-4817-8469-1b44b9856836.txt`
- Temporary output:
  `1797148836537-copilot-tool-output-9448-f2cb423d-c241-4cdf-a599-9084225a4f70.txt`
- `docs/PLAYER_TRANSFER_HANDLING_PT_L1_DUPLICATE_MEMBERSHIP_ROOT_CAUSE_AUDIT.md`
- `docs/PLAYER_TRANSFER_HANDLING_PT_L1_DUPLICATE_MEMBERSHIP_FIX_PLAN.md`
- `docs/PLAYER_TRANSFER_HANDLING_PT_L1_DUPLICATE_MEMBERSHIP_FIX_IMPLEMENTATION_REPORT.md`
- `docs/PLAYER_TRANSFER_HANDLING_PT_L1_LIFECYCLE_WORKER_RECOVERY_VERIFICATION.md`
- `app/services/player_team_membership_service.py`
- `app/repositories/player_team_membership_repository.py`
- `app/repositories/player_team_transfer_evidence_repository.py`
- `app/services/player_sync_service.py`
- `app/models/player_team_membership.py`
- `tests/test_player_team_transfer_concurrency_postgresql.py`
- `tests/test_squad_membership_sync.py`

No source code, test, migration, database record, container, or production configuration was
changed during this audit.

## 3. Previous Implementation Reversion Verification

Current Git diff for the relevant implementation files shows no reconciliation result constants,
confirmed Player set, or terminal evidence lookup.

The current `PlayerTeamMembershipService.record_complete_squad()` still:

- calls `_reconcile_team_b_appearance()`;
- ignores its boolean return;
- reloads PENDING evidence;
- enters ordinary present-Player processing.

Relevant current source:

- `_reconcile_team_b_appearance()`:
  `app/services/player_team_membership_service.py:290-367`
- `record_complete_squad()`:
  `app/services/player_team_membership_service.py:491-665`
- ordinary present-Player upsert:
  `app/services/player_team_membership_service.py:619-648`

Current repository method:

- `get_confirmed` is absent;
- `get_pending` remains the only PENDING evidence selector.
- `upsert_current_squad_membership()` remains SELECT-first:
  `app/repositories/player_team_membership_repository.py:106-143`

Temporary lifecycle test functions are absent from
`tests/test_player_team_transfer_concurrency_postgresql.py`.

**VERIFIED:** The implementation attempt was reverted to baseline orchestration behavior.

**VERIFIED:** The implementation report is a documented artifact, not an application change.

## 4. Exact PostgreSQL Failure Evidence

Both temporary outputs contain an actual PostgreSQL unique violation.

### 4.1 First temporary output

Temporary file:

```text
1797148587131-copilot-tool-output-9448-c16488cb-5c0f-4817-8469-1b44b9856836.txt
```

Exact exception:

```text
asyncpg.exceptions.UniqueViolationError
duplicate key value violates unique constraint "uq_player_team_membership_one_current"
```

Exact constraint key:

```text
(provider, player_id)=(api-football, 47)
```

Exact source chain:

```text
record_complete_squad()
  -> ordinary present-Player loop
  -> upsert_current_squad_membership()
  -> db.flush()
  -> PostgreSQL unique violation
```

The failing SQL was an INSERT:

```sql
INSERT INTO player_team_memberships
(
  player_id,
  team_id,
  provider,
  provider_team_id,
  valid_from,
  valid_to,
  is_current,
  source,
  shirt_number,
  last_observed_at,
  last_seen_generation,
  end_reason
)
VALUES (...)
```

The INSERT parameters showed:

- Player local ID `47`
- Team B local ID `40`
- `is_current=true`

### 4.2 Second temporary output

Temporary file:

```text
1797148836537-copilot-tool-output-9448-f2cb423d-c241-4cdf-a599-9084225a4f70.txt
```

Exact exception:

```text
asyncpg.exceptions.UniqueViolationError
duplicate key value violates unique constraint "uq_player_team_membership_one_current"
```

Constraint key:

```text
(provider, player_id)=(api-football, 77)
```

The temporary source stack showed:

- `confirmed_player_ids`
- `_get_confirmed_transfer()`
- ordinary present-Player loop
- `upsert_current_squad_membership()`
- `db.flush()`

This is the stronger evidence that the terminal-evidence fallback did not prevent the ordinary
upsert in the Team B snapshot.

**VERIFIED:** The second failure is the same ordinary present-Player duplicate path.

**VERIFIED:** It is not a test assertion failure or missing fixture at collection.

**VERIFIED:** It is a PostgreSQL IntegrityError.

**NOT VERIFIED:** Why SQLAlchemy's confirmed-evidence query did not prevent the ordinary loop
in the second attempt. The temporary source and SQL state are unavailable in the current
reverted code.

## 5. A -> B Execution Timeline

Verified and reproducible timeline:

1. A current membership exists for P1.
2. Team A complete empty snapshot omits P1.
3. PENDING evidence is created for P1:
   - old Team A,
   - no/new Team B yet.
4. A second genuinely distinct Team A omission snapshot is processed.
5. PENDING evidence receives the second Team A generation.
6. Team B complete snapshot contains P1.
7. `_reconcile_team_b_appearance()` loads PENDING evidence.
8. Team B generation/evidence are updated.
9. `_try_confirm_transfer()` closes Team A.
10. `_try_confirm_transfer()` calls `upsert_current_squad_membership()` for Team B.
11. Evidence is confirmed.
12. Control returns to `record_complete_squad()`.
13. PENDING lookup no longer finds the terminal evidence.
14. Ordinary present-Player loop calls `upsert_current_squad_membership()` again.
15. PostgreSQL raises `uq_player_team_membership_one_current`.

Relevant source:

- `_try_confirm_transfer()`:
  `app/services/player_team_membership_service.py:159-284`
- `_reconcile_team_b_appearance()`:
  `app/services/player_team_membership_service.py:290-367`
- ordinary present-Player loop:
  `app/services/player_team_membership_service.py:619-648`
- repository upsert:
  `app/repositories/player_team_membership_repository.py:106-143`

## 6. Initial Database and Fixture State

Temporary fixture evidence:

- Synthetic Team A, Team B, and Team C records existed.
- One synthetic Player P1/P2 was initially current at Team A.
- No conflicting initial Team B membership existed.
- Team A omission snapshots used different complete membership digests.
- Team B snapshot contained P1.

This fixture represents the approved A -> B evidence sequence.

The first and second empty Team A snapshots provide:

- two successful distinct complete Team A omission generations;
- PENDING evidence protection;
- confirmation eligibility.

**VERIFIED:** The fixture reached A -> B Team B confirmation stage.

**INFERRED:** The temporary fixture did not include all final C-stage state; it failed before C.

**NOT VERIFIED:** Historical membership IDs and evidence rows after the failed snapshot could not
be inspected because the transaction rolled back and fixture cleanup removed the records.

## 7. Service Orchestration Analysis

`_reconcile_team_b_appearance()` returns a boolean. The caller ignores the result.

After `_try_confirm_transfer()`:

- PENDING evidence status becomes CONFIRMED.
- `_get_pending_transfer()` only selects PENDING rows.
- Ordinary present-Player loop reloads PENDING and gets `None`.
- There is no confirmed/handled state.
- Ordinary upsert runs.

The terminal-evidence lookup in the second attempt was intended to solve this, but:

- it was added as a second lookup;
- it may not have seen the newly confirmed row during the same snapshot/session;
- it did not cover or prevent all ordinary upsert branches;
- it was not proven in a complete lifecycle.

**VERIFIED:** The original orchestration defect remains.

**VERIFIED:** The terminal-evidence fallback did not pass the test.

## 8. Repository and SQL Analysis

`upsert_current_squad_membership()`:

1. calls `get_current_membership_by_team()`;
2. selects same-Team current membership;
3. updates if found;
4. otherwise adds an ORM row with `is_current=True`;
5. flushes.

Source:

- `app/repositories/player_team_membership_repository.py:106-143`

The repository is not a database-native UPSERT. It relies on an application SELECT and session
state.

In the trace:

- the ordinary loop reached the method;
- the method attempted a current-row INSERT;
- PostgreSQL rejected the partial unique index.

**VERIFIED:** The SQL failure occurred at repository `db.flush()`.

**INFERRED:** The same-Team lookup did not reuse the already-confirmed Team B row in the failing
transaction.

**NOT VERIFIED:** Exact SQLAlchemy identity-map or SELECT state immediately before
`upsert_current_squad_membership()`.

## 9. Transaction and Rollback Analysis

Manual API commits after `sync_team_squad()`:

- `app/api/admin_player_sync.py:59-100`

Squad Auto Sync commits after `sync_team_squad()`:

- `app/services/squad_auto_sync_service.py:610-635`

The lifecycle test used `engine.begin()` and explicitly committed after `sync_team_squad()`.

The unique violation occurred inside `db.flush()` before commit.

**VERIFIED:** The outer test transaction received no commit and rolled back the attempted
transition.

**VERIFIED:** The database unique constraint remained active.

**INFERRED:** Production callers would propagate/rollback the SQLAlchemy IntegrityError.

**NOT VERIFIED:** Real Worker after-commit or uncertain-commit retry behavior.

## 10. Original vs New Defect Comparison

| Area | Original defect | New PostgreSQL failure |
|---|---|---|
| Trigger | PENDING Team B appearance reaches confirmation | Same |
| Failure stage | Ordinary present-Player upsert | Ordinary present-Player upsert |
| Exception | `uq_player_team_membership_one_current` | Same exact constraint |
| Source location | `record_complete_squad()`/ordinary upsert | Same; temporary terminal-evidence attempt did not prevent it |
| Root cause | No explicit confirmation/handled state | Original root remains; fix attempt did not establish reliable handling |
| Fixture | Valid A -> B evidence sequence | Valid enough to reach the same confirmed-stage duplicate |
| Transaction | Outer snapshot transaction | Outer snapshot transaction/flush, rollback |

**VERIFIED:** The original defect was not resolved by the second attempt.

**VERIFIED:** The second failure is not explained by PT-L1 digest/generation rules.

**INFERRED:** The temporary terminal-evidence lookup was an incomplete fix mechanism because it
depended on a terminal evidence query that did not prove the in-snapshot handled state.

## 11. Primary Root Cause

**ORIGINAL DEFECT STILL UNRESOLVED**

Primary root:

- Transfer confirmation and ordinary present-Player reconciliation are not linked by an explicit
  operation-local handled state.

Contributing conditions:

- PENDING evidence becomes CONFIRMED and disappears from PENDING lookup.
- `_reconcile_team_b_appearance()` returns only boolean.
- Ordinary processing reloads PENDING and can proceed to upsert.
- Repository upsert is a SELECT-first INSERT/UPDATE, not an atomic database-native idempotency
  mechanism.

The terminal-evidence fallback used in the second attempt did not prove reliable in the same
transaction and did not prevent ordinary processing.

## 12. Contributing Conditions

1. Team B snapshot has P1 in both confirmation reconciliation and ordinary present-Player loop.
2. PENDING evidence becomes terminal CONFIRMED during the same call.
3. The caller ignores `_reconcile_team_b_appearance()` result.
4. `deferred_player_ids` is populated only from PENDING evidence.
5. Repository upsert is not a database-native conflict-safe operation.
6. Test A -> B omission generations are valid and place P1 into confirmation state.
7. Unique index enforcement exposes the orchestration error immediately.

## 13. VERIFIED / INFERRED / NOT VERIFIED

### VERIFIED

- Exact unique constraint violation.
- Failing stage is ordinary present-Player upsert.
- The second attempt added terminal evidence lookup but still failed.
- PENDING becomes CONFIRMED in transfer confirmation.
- Existing unique index remains active.
- Temporary implementation and lifecycle test are reverted.
- Existing unit suite is unaffected by the temporary test removal.

### INFERRED

- Terminal evidence lookup did not observe or was unable to prove the newly confirmed target
  membership in the same transaction.
- Repository same-Team lookup did not reuse or update the target Team row as expected.

### NOT VERIFIED

- Exact SQLAlchemy identity-map state immediately before the duplicate flush.
- A -> B -> C end state.
- A -> B -> A final state.
- Worker restart/recovery.
- Commit/response interruption behavior.

## 14. Minimal Fix Direction

Do not retry terminal evidence lookup as the primary fix.

A minimal fix must establish an operation-local fact immediately after `_try_confirm_transfer()`:

- Player already reconciled for this snapshot.
- Team B membership already handled.
- Ordinary present-Player upsert must skip this Player.

A structured reconciliation result from `_reconcile_team_b_appearance()` should be propagated to
`record_complete_squad()` and converted to `deferred_player_ids`.

Terminal evidence lookup may be a secondary validation, not the primary deferral mechanism.

Repository changes are not yet justified. The unique constraint should remain unchanged.

## 15. Remaining Evidence Gaps

1. Direct captured SQL before the duplicate insert.
2. Explicit PENDING/CONFIRMED status state immediately before ordinary loop.
3. Exact Team B membership row state before ordinary upsert.
4. A -> B -> C and A -> B -> A successful runtime tests.
5. Worker restart and uncertain commit.
6. Repository identity-map behavior.

## 16. Final Verdict

**ORIGINAL DEFECT STILL UNRESOLVED**

The second PostgreSQL failure is not evidence of a separate fixture defect and not evidence that
the original defect was fixed. It is the same ordinary present-Player duplicate-membership path
encountered after transfer confirmation.

The terminal evidence fallback did not reliably prevent the duplicate and should not be considered
the working fix.

No implementation changes are recommended without a separate approved fix design.
