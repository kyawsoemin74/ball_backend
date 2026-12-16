# Duplicate / Bootstrap Reconciliation Bypass — Implementation Plan

**Status:** Proposed; implementation requires separate user approval.
**Scope:** The confirmed duplicate/bootstrap present-player bypass only.
**Design reference:** [Player Duplicate/Bootstrap Bypass Design](./PLAYER_DUPLICATE_BOOTSTRAP_BYPASS_DESIGN.md).

## 1. Implementation Boundary

Do not change approved business rules, transfer evidence schema, migrations, production configuration, roles, containers, or scheduler behavior.

Expected code/test files:

1. [`app/services/player_sync_service.py`](../app/services/player_sync_service.py) — snapshot classification and reconciliation policy passed to the membership service.
2. [`app/services/player_team_membership_service.py`](../app/services/player_team_membership_service.py) — present-player path, non-advancing behavior, and guard against generic cross-Team closure.
3. [`app/repositories/player_team_membership_repository.py`](../app/repositories/player_team_membership_repository.py) — list current candidate Player IDs and restrict generation initialization/closure to the locked candidate set.
4. [`app/repositories/player_team_transfer_evidence_repository.py`](../app/repositories/player_team_transfer_evidence_repository.py) — scope snapshot-triggered expiry to locked Player IDs so it does not mutate evidence outside the shared lock protocol.
5. [`tests/test_squad_membership_sync.py`](../tests/test_squad_membership_sync.py) — focused unit regressions for duplicate/bootstrap dispatch and membership behavior.
6. [`tests/test_player_team_transfer_full_service_postgresql.py`](../tests/test_player_team_transfer_full_service_postgresql.py) — isolated PostgreSQL end-to-end state assertions for lifecycle and bypass scenarios, including rollback injection.
7. [`tests/test_player_team_transfer_concurrency_postgresql.py`](../tests/test_player_team_transfer_concurrency_postgresql.py) — real PostgreSQL races, ordering, lock-independence, and unique-index regression coverage.

No migration or unique-index change is authorized. The evidence repository is included only to scope expiry writes to locked Player IDs. The existing PostgreSQL lock helper is intended to be reused, not replaced. The concurrency tasks below amend the original implementation boundary only as required to close the verified omission race.

## 2. Ordered Implementation Steps

### Step 1 — Preserve explicit snapshot classification

In `PlayerSyncService.sync_team_squad()`:

- Retain the canonical digest and duplicate check.
- Retain the existing distinction between a first-ever generation-zero bootstrap and an existing-state bootstrap with prior successful generations.
- Pass an explicit policy (for example, advancing vs non-advancing) to `record_complete_squad()` instead of using one boolean to mean both “advance omission evidence” and “skip transfer-aware present reconciliation.”
- Keep the successful generation unchanged for duplicate/existing-state bootstrap snapshots and continue recording the accepted digest/version as today.

Do not make duplicate snapshots advance the generation to work around the defect.

### Step 2 — Keep one authoritative present-player reconciliation path

In `PlayerTeamMembershipService.record_complete_squad()`:

- When `evidence_repository` is configured, route every present Player through `_reconcile_present_player()`, including duplicate and existing-state bootstrap snapshots.
- Preserve the explicit no-evidence compatibility mode. Keep its current-Team conflict precheck; do not call `_reconcile_present_player()` without an evidence repository and do not permit cross-Team writes in that mode.
- Gate `_reconcile_team_a_omission()`, `initialize_unobserved_memberships()`, and `close_memberships_missing_for_two_generations()` on an advancing snapshot only.
- Continue calling `expire_due()` as currently required by the freshness policy.
- Ensure a duplicate/bootstrap observation reuses the same generation. It must not populate a new Team A omission generation.

In `_reconcile_present_player()`:

- Preserve normal current-Team refresh and the existing Team A reappearance cancellation.
- For a different current Team, create/update PENDING evidence and preserve the current membership; do not use a generic cross-Team upsert.
- Keep contradictory Team evidence rejected.
- Permit `_try_confirm_transfer()` only when persisted evidence satisfies the existing full validation: PENDING status, old/new Teams, distinct valid Team A omission generations, Team B evidence, freshness, and membership consistency. A duplicate/bootstrap observation must not supply a missing Team A generation or use its unchanged generation as a second omission.
- Preserve the closed-membership workflow only when its existing generation checks prove the required prior distinct successful generations; add tests before changing that logic.

### Step 3 — Make generic membership upsert safe by construction

In `_upsert_present_membership()`:

- Remove its implicit “close current membership at another Team, then upsert” behavior.
- Restrict it to same-Team refreshes or a permitted initial membership with no conflicting current membership.
- On a conflicting current Team, raise the repository-standard identity conflict or return a typed non-transition outcome. Do not silently close a different Team.
- Keep the confirmed transfer transition in `_try_confirm_transfer()`, where close-old, upsert-new, and evidence confirmation remain within the existing nested transaction scope.

If existing Team A reappearance encounters a current row already at Team B despite PENDING evidence, fail safely and roll back; do not silently repair inconsistent state. A repair policy is outside this plan.

### Step 4 — Add focused tests

Add unit coverage in `test_squad_membership_sync.py` for:

- Non-advancing duplicate and bootstrap modes retaining the generation and not entering omission advancement/closure.
- Reconciliation of a present Player not using a cross-Team generic upsert.
- Same-Team idempotent refresh remaining supported.
- Team A reappearance still cancelling matching PENDING evidence on a non-advancing snapshot.
- The no-evidence compatibility mode retaining its cross-Team conflict guard.

Add isolated PostgreSQL service tests in `test_player_team_transfer_full_service_postgresql.py` for:

1. Duplicate Team B snapshot while PENDING and fewer than two Team A omission generations.
2. Duplicate Team B snapshot after exactly one valid Team A omission.
3. Existing-state bootstrap Team B snapshot while Team A is current.
4. Duplicate/bootstrap Team A reappearance while evidence is PENDING.
5. Second distinct Team A omission completing confirmation when valid Team B evidence exists.
6. Normal A→B, A→B→C, and confirmed A→B→A return behavior remaining intact.
7. Contradictory Team evidence not moving the current membership.
8. Injected database failure during close/upsert/evidence confirmation rolling back all transition writes.

Each test must assert the complete relevant state: current membership count/team, historical rows, evidence status/reason/generation fields, and successful generation/digest. Do not assert only a helper call or flag.

## 3. Database and Transaction Impact

- **Schema/migration:** None. No migration is proposed or required by the verified source defect.
- **Existing data:** No backfill or cleanup. Historical membership rows and transfer evidence remain unchanged except for normal runtime transitions under the corrected rules.
- **Transaction:** Keep the existing `sync_team_squad()` savepoint and caller-owned commit/rollback. Keep the confirmed close-old/upsert-new/evidence-confirmed writes atomic. Unexpected database exceptions must propagate so API/worker transaction owners roll back.
- **Concurrency:** The added concurrency amendment below is approved for planning. It closes the Team A omission/Team B appearance gap without a global lock. Do not weaken the unique current-membership index.

## 4. Rollback Strategy

If implementation fails verification:

1. Do not reset or checkout the repository.
2. Revert only the specific hunks introduced for this approved change in the planned source, repository, and test files.
3. Preserve all pre-existing staged, unstaged, and untracked work.
4. Do not downgrade migrations or alter databases; this plan adds no migration.
5. Re-run the focused tests after the targeted source rollback.

## 5. Verification Commands

Run only after implementation approval and after the isolated PostgreSQL environment/guard is independently verified. Do not substitute a general or production database and do not bypass the guard.

Focused unit regressions:

```powershell
.\.venv\Scripts\python.exe -m pytest -p isolated_test_guard -q tests\test_squad_membership_sync.py
```

Unit membership and auto-sync regressions:

```powershell
.\.venv\Scripts\python.exe -m pytest -p isolated_test_guard -q tests\test_squad_membership_sync.py tests\test_squad_auto_sync_service.py
```

Isolated PostgreSQL lifecycle, bypass, concurrency, and rollback coverage:

```powershell
.\.venv\Scripts\python.exe -m pytest -p isolated_test_guard -q tests\test_player_team_transfer_full_service_postgresql.py tests\test_player_team_transfer_concurrency_postgresql.py
```

Review the exact patch and whitespace:

```powershell
git --no-pager diff -- app/services/player_sync_service.py app/services/player_team_membership_service.py tests/test_squad_membership_sync.py tests/test_player_team_transfer_full_service_postgresql.py
git diff --check
```

These are proposed commands only; none were run for this plan.

## 6. Acceptance Criteria

Implementation is acceptable only when:

- Duplicate snapshots retain the existing generation and cannot create an additional Team A omission generation.
- Existing-state bootstrap retains its generation and cannot bypass evidence-backed cross-Team transition.
- Every complete-snapshot present Player with an evidence repository uses the authoritative transfer-aware reconciliation path; the no-evidence compatibility path remains guarded against cross-Team writes.
- A generic membership helper cannot close a different Team’s current membership.
- Team A reappearance cancels matching PENDING evidence and retains exactly one current Team A membership.
- A PENDING Team A membership is not prematurely closed.
- A transfer is confirmed only when all existing evidence rules pass, including two distinct successful Team A omission generations and seven-day freshness.
- Duplicate/current same-Team processing remains idempotent.
- A→B, A→B→C, and A→B→A continue to pass with historical memberships preserved.
- Contradictory evidence does not cause a transition.
- Injected transition failure leaves no partial membership/evidence writes.
- The existing unique current-membership index is unchanged.
- Only the planned files are changed; no database, migration, environment, container, or scheduler changes occur.

## 7. Risks, Assumptions, and Approval Questions

- **Verified:** The current fallback invokes an upsert that closes another Team’s current row without confirming evidence.
- **Verified:** The current duplicate/bootstrap unit tests check generation behavior but not production membership/evidence outcomes.
- **Assumption requiring approval:** A non-advancing present Team B observation may create or refresh PENDING Team B evidence, but it may not create omission generations. This allows valid evidence accumulation while preserving duplicate idempotency.
- **Assumption requiring approval:** If persisted Team A evidence already contains two distinct valid omission generations, evaluating confirmation when a valid Team B observation arrives does not mean that the duplicate/bootstrap snapshot independently supplied the required omissions. The transition must still pass all existing `_try_confirm_transfer()` checks.
- **Unverified:** Whether any caller relies on the current generic cross-Team upsert for data repair. No such behavior is part of the approved transfer rules; inconsistent existing data should fail safely and be handled by a separately approved repair process.
- **Unverified:** Exact exception injection point and fixture cleanup for the proposed PostgreSQL rollback test; implement the test against the existing isolated fixture patterns without weakening guards.

**Plan readiness:** Ready for user review and approval. No implementation has started.

## Concurrency Implementation Tasks

**Amendment status:** This section supersedes the earlier statement that the Team A omission/Team B appearance lock gap was outside scope. It expands Problem #1 only to the same-Player concurrency required to enforce the existing transfer rules.

### Methods/files to change

1. `PlayerSyncService.sync_team_squad()` in `app/services/player_sync_service.py`.
2. `PlayerTeamMembershipService.record_complete_squad()`, `_reconcile_team_a_omission()`, `_upsert_present_membership()`, and `record_current_squad()` in `app/services/player_team_membership_service.py`; preserve `_reconcile_present_player()` and `_try_confirm_transfer()` as the evidence-aware path.
3. `PlayerTeamMembershipRepository.get_current_memberships_for_team()`, `initialize_unobserved_memberships()`, and `close_memberships_missing_for_two_generations()` in `app/repositories/player_team_membership_repository.py`.
4. `PlayerTeamTransferEvidenceRepository.expire_due()` in `app/repositories/player_team_transfer_evidence_repository.py`.
5. Real-PostgreSQL regression cases in `tests/test_player_team_transfer_concurrency_postgresql.py` and end-to-end membership/evidence assertions in `tests/test_player_team_transfer_full_service_postgresql.py`; add only focused dispatch/guard cases to `tests/test_squad_membership_sync.py`.

Do not modify `app/services/resource_lock.py` unless the implementation proves its existing key/transaction behavior inadequate. Reuse its current `acquire_resource_lock(db, "player", f"{provider}:{player_id}", blocking=True)` API and exact canonical identity `fover:sync:player:<provider>:<player_id>`.

### Lock acquisition and shared behavior

- Keep the Team sync-state `SELECT ... FOR UPDATE` first, as the generation allocator.
- Update `record_current_squad()` to resolve/deduplicate its full local Player ID set and acquire its locks in the same ascending numeric order before membership writes. Its current production rebuild caller passes one Player per invocation, but the method accepts multiple IDs and must not retain an input-order deadlock path.
- Query current Team membership candidate IDs without treating those rows as locked.
- Build one deduplicated lock set containing every present Player ID plus all current-Team IDs that could be omitted.
- Acquire the complete set of per-Player transaction-scoped advisory locks in ascending numeric `player_id` order. Do not lock present IDs first and omission IDs second.
- Re-read current Team memberships and evidence after acquiring locks. Only reconcile omission candidates from the acquired set that are still current at the Team. If an ID appears after the initial candidate query and was not locked, defer its omission/closure to a later complete generation; do not acquire a late lock out of order.
- Restrict `initialize_unobserved_memberships()` and `close_memberships_missing_for_two_generations()` to the acquired candidate Player IDs. The set-based close update must never touch a membership whose Player lock was not acquired.
- Scope `expire_due()` to the acquired Player IDs for this snapshot. Expired evidence remains ineligible because the present/omission reconciliation checks `expires_at`; other Players are lazily expired when next observed. Do not introduce a global lock or mutate unrelated Players outside the lock protocol.
- Keep evidence reads/updates, membership reads/writes, and transfer confirmation in the same outer database transaction. Preserve the existing unique current-membership index as a final integrity guard.
- Keep the no-evidence compatibility mode guarded against cross-Team writes; do not call evidence methods when its repository is absent.

### Deadlock handling and retry

- Blocking transaction-scoped advisory locks serialize same-Player operations across workers; ordinary contention waits and does not skip evidence processing.
- Use the lock hierarchy: existing caller/team lock → Team sync-state row → all Player advisory locks sorted ascending → membership/evidence row access and writes in Player-ID order → caller commit/rollback.
- Wrap only the complete snapshot savepoint in a bounded retry for PostgreSQL SQLSTATE `40P01` (deadlock detected) and `40001` (serialization failure): initial attempt plus at most two retries with bounded jitter. Retry the whole snapshot/savepoint, never a partial membership write.
- Classify retryable SQLSTATEs through the database exception cause chain because `acquire_resource_lock()` may wrap PostgreSQL errors in `ResourceLockAcquisitionError`; do not retry an unclassified wrapper or arbitrary exception.
- Recompute digest/generation and reload evidence on each attempt. Do not retry domain conflicts or unclassified errors. Exhaustion propagates to the caller, which rolls back its transaction; keep failure visible. Verify via PostgreSQL that rollback to the savepoint releases transaction-scoped locks acquired during the failed attempt and that retry reacquires them.
- For the worker, exhausted database retries leave the transaction rolled back and the previously committed claim subject to existing lease recovery. For the admin API, the request fails and a caller retry re-enters through the same digest/generation checks. Do not add a separate retry framework or alter scheduler configuration as part of this amendment.

### Required real-PostgreSQL concurrency tests

Use independent connections/transactions and synchronization barriers, not timing-only sleeps. Assert current membership count/team, historical rows, PENDING/CONFIRMED/CANCELLED evidence and omission generations after each committed ordering.

1. Concurrent Team A omission and Team B appearance for the same Player: serialize; no premature Team A closure or invalid confirmation.
2. Team A omission commits, then Team B appearance: exactly one omission generation and current A until confirmation requirements are met.
3. Team B appearance commits, then Team A omission: pending evidence is reconciled, one omission generation is recorded, and current A is protected.
4. Reprocessing the identical Team A omission digest/generation does not count twice.
5. Team A reappearance races with a Team B appearance that can confirm transfer: serialize to either cancellation-before-confirmation or confirmation-before-a new valid return-evidence lifecycle; never partial membership/evidence state.
6. Two concurrent workers process the same Player from different Team snapshots: they acquire the same Player lock and leave at most one current membership.
7. Two separate transactions hold locks for unrelated Player IDs concurrently, proving no global Player lock.
8. A→B→C and A→B→A still preserve history and one current membership.
9. In a rolled-back test transaction, prove the unique current-membership index remains present and prevents duplicate current rows.
10. Force a retryable database deadlock/serialization error inside the savepoint; verify rollback, bounded retry, generation idempotency, and final evidence/membership integrity.

### Concurrency acceptance criteria

- Every present and omitted Player whose transfer/member state is read or written holds the same provider/Player transaction advisory lock.
- All locks for one snapshot are acquired once in numeric Player-ID order before evidence/membership decisions.
- Revalidation after locks prevents stale candidate reads from closing a membership that moved to another Team.
- Generation initialization, omission evidence, expiry, and closure are limited to locked candidate IDs.
- Same-Player operations serialize across separate PostgreSQL workers; unrelated Players do not require a shared global lock.
- A retryable database failure rolls back the entire snapshot savepoint and retries at most twice; unknown errors fail closed.
- The original duplicate/bootstrap requirements and all existing PT-L1 business rules remain satisfied.
- No migration or unique-index change is made.

### Concurrency rollback strategy

If lock or retry changes fail verification, revert only the newly added hunks in the methods/repositories/tests listed in this amendment. Preserve all pre-existing staged, unstaged, and untracked changes. Do not change database state, downgrade migrations, or modify the original plan sections except to retain this clearly labeled amendment.

**Amended plan status:** Ready for user review and approval. No implementation has started.

