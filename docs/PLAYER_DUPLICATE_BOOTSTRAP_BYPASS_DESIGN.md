# Duplicate / Bootstrap Reconciliation Bypass — Design

**Status:** Design only; no implementation or tests were run for this document.
**Scope:** Complete-squad duplicate and bootstrap handling, present-player reconciliation, transfer evidence, cross-team membership writes, and directly related tests.
**Decision requested:** Approve or revise the proposed reconciliation policy before implementation.

## 1. Verified Source-Code Evidence

### Snapshot identity and classification

[`PlayerSyncService.build_squad_snapshot_digest`](../app/services/player_sync_service.py#L85) hashes the provider Team ID and sorted provider Player IDs. Names, photos, and input ordering do not affect the digest.

[`PlayerSyncService.sync_team_squad`](../app/services/player_sync_service.py#L547) accepts only `SUCCESS_COMPLETE` and `SUCCESS_EMPTY` snapshots for membership processing. It validates the provider Team identity and player list, resolves/upserts Players, and enters a database savepoint before loading the squad sync state ([savepoint and classification](../app/services/player_sync_service.py#L721)).

The current classification is:

- **Duplicate:** stored digest equals the new digest and the stored digest version is `1`. The successful generation is reused and not advanced.
- **Bootstrap with prior generations:** stored digest is absent while `successful_generation > 0`. The generation is reused and not advanced.
- **First-ever bootstrap:** stored digest is absent and `successful_generation == 0`. This is not `is_existing_state_bootstrap`; the first generation advances and evidence processing remains enabled.
- **New distinct snapshot:** digest differs and is not an existing-state bootstrap; generation advances.

The caller passes `process_transfer_evidence=False` for duplicates and existing-state bootstraps ([flag assignment](../app/services/player_sync_service.py#L802)).

### A. New complete snapshot

For a distinct, valid complete snapshot, the path is:

1. `sync_team_squad()` validates and normalizes the provider snapshot.
2. `upsert_player()` resolves each provider identity through the shared Player identity resolver ([method](../app/services/player_sync_service.py#L436)).
3. The service passes the advancing generation and `process_transfer_evidence=True` to `record_complete_squad()`.
4. `record_complete_squad()` locks the snapshot’s present Player IDs, expires due evidence, and calls `_reconcile_present_player()` for each present Player ([present path](../app/services/player_team_membership_service.py#L770), [reconciliation branch](../app/services/player_team_membership_service.py#L788)).
5. It processes omissions and closes eligible memberships only when the evidence-processing flag is true ([omission handling](../app/services/player_team_membership_service.py#L826), [closure](../app/services/player_team_membership_service.py#L857)).
6. It records the successful generation and digest within the same outer savepoint.

### B. Duplicate snapshot

The duplicate reuses the successful generation and sets `process_transfer_evidence=False`. `record_complete_squad()` still expires due evidence, but its `else` branch sends every present Player directly to `_upsert_present_membership()` rather than `_reconcile_present_player()` ([branch](../app/services/player_team_membership_service.py#L788)).

That helper closes a current membership at another Team with `end_reason="membership_reconciled"` and upserts the snapshot Team without requiring confirmed transfer evidence ([helper](../app/services/player_team_membership_service.py#L437)).

Omission processing, pending-membership protection, and ordinary two-generation closure are skipped on this branch. Thus, duplicate snapshots do not add omission generations, but their present-player writes can bypass the transfer state machine.

When `evidence_repository` is absent, `record_complete_squad()` has a separate precheck that rejects a Player already current at another Team before reaching the fallback. The production `PlayerSyncService` wires an evidence repository. The correction must retain the no-evidence compatibility guard and must not invoke evidence methods when no repository is configured.

### C. Bootstrap snapshot

An existing sync-state row with a positive successful generation and no stored digest is classified as `is_existing_state_bootstrap`. The current generation is retained, no generation advance occurs, and `process_transfer_evidence=False` is passed to the membership service. The same direct present-player upsert branch therefore applies.

A first-ever state with generation zero is different: it advances to generation one and follows normal evidence processing. This distinction must remain explicit in any correction.

The repository-wide call-site search found `record_complete_squad()` invoked from `sync_team_squad()` for provider snapshot processing. `_reconcile_team_b_appearance()` is defined but has no call site; the observed authoritative path is `_reconcile_present_player()`. The separate `record_current_squad()` path is not the duplicate/bootstrap snapshot path and retains its own current-Team conflict check.

### D. Team A omission

For advancing snapshots, `record_complete_squad()` enumerates current Team memberships absent from the complete snapshot and invokes `_reconcile_team_a_omission()` ([method](../app/services/player_team_membership_service.py#L654), [call site](../app/services/player_team_membership_service.py#L835)).

The first omission creates PENDING evidence. A following distinct generation sets the Team A confirmation generation; a gap resets the first-omission baseline. `_try_confirm_transfer()` is called after evidence changes. PENDING Player IDs are excluded from the bulk two-generation closure. Duplicate/bootstrap processing skips this omission path, so those snapshots do not add omission generations.

### E. Team B appearance

On the normal evidence-aware path, `_reconcile_present_player()`:

- creates PENDING evidence when a different Team is current;
- updates evidence for a matching PENDING target Team;
- rejects contradictory Team evidence;
- invokes `_try_confirm_transfer()` only through the evidence-aware path; and
- does not close the old membership merely because the Player appears at Team B.

The exceptional `current is None` path may use a previously closed membership and its generation history to reconstruct eligible prior omission evidence; this must continue to be checked against the approved distinct-generation rule.

### F. Team A reappearance

On the normal path, a present Player whose PENDING evidence names the snapshot Team as `old_team_id` has that evidence cancelled as a reappearance, then the membership is reconciled at Team A ([reappearance branch](../app/services/player_team_membership_service.py#L481)).

Duplicate and existing-state bootstrap snapshots bypass that branch. They may update membership rows directly while leaving applicable PENDING evidence unchanged.

### G. Cross-team membership upsert and transaction boundary

`_upsert_present_membership()` currently closes a current membership at another Team and upserts the target membership inside `_membership_transition_scope()`. That scope is a savepoint, but it does not itself verify transfer evidence. It is safe only when called under a condition that authorizes the transition; the duplicate/bootstrap branch does not provide that condition.

The overall sync is inside `db.begin_nested()` in `sync_team_squad()`. Identity conflicts roll back the savepoint; other exceptions propagate. The admin API commits on success and rolls back on exceptions ([API transaction owner](../app/api/admin_player_sync.py#L67)); the worker also owns its commit/rollback ([worker persistence path](../app/services/squad_auto_sync_service.py#L596)).

`_try_confirm_transfer()` is the evidence-backed transition: it checks PENDING status, both Teams, both evidence generations, freshness, historical membership, and conflicting current memberships before closing the old row, upserting the target row, and confirming evidence in a nested scope ([method](../app/services/player_team_membership_service.py#L178)).

## 2. Confirmed Root Cause

The defect is confirmed. `process_transfer_evidence` currently controls two different concerns:

1. whether omission generations and closure are processed; and
2. whether present Players use transfer-aware reconciliation.

When it is false, the implementation disables both concerns and substitutes an unrestricted cross-team membership upsert. The digest/generation logic correctly prevents duplicate or bootstrap snapshots from adding omission generations, but the fallback path can still close the old membership and create the new one without `_try_confirm_transfer()`.

The same bypass prevents normal PENDING reappearance cancellation. The current unit tests verify that duplicates/bootstrap do not advance generations, but the fake membership service does not exercise the production fallback branch:

- [`test_identical_complete_snapshot_does_not_advance_generation`](../tests/test_squad_membership_sync.py#L415) asserts the flag is false.
- [`test_empty_snapshot_bootstraps_existing_generation_without_increment`](../tests/test_squad_membership_sync.py#L318) asserts the same for an existing-state bootstrap.
- Existing PostgreSQL tests cover A→B, A→B→C, and pending A→B→A reappearance, but do not cover a duplicate or existing-state bootstrap snapshot against a current membership at another Team ([A→B](../tests/test_player_team_transfer_full_service_postgresql.py#L57), [A→B→C](../tests/test_player_team_transfer_full_service_postgresql.py#L367), [reappearance](../tests/test_player_team_transfer_full_service_postgresql.py#L603)).

## 3. Existing Approved Business Rules

Implementation must preserve, without reinterpretation:

1. Two distinct successful complete Team A omission generations are required for transfer confirmation.
2. Reprocessing one snapshot generation cannot count twice.
3. The canonical digest remains the duplicate-snapshot identity.
4. A newer valid Team A presence cancels applicable PENDING evidence.
5. PENDING evidence protects the old Team A membership from premature closure.
6. Evidence freshness remains seven days ([repository constant](../app/repositories/player_team_transfer_evidence_repository.py#L14)).
7. Membership transition remains atomic.
8. Historical membership rows remain preserved.
9. A→B→C and A→B→A remain supported.
10. Contradictory Team evidence cannot cause an unsafe confirmation.
11. There is at most one current membership per `(provider, player_id)`.
12. The existing unique database constraint/index is not changed.

## 4. Design Alternatives

### Option 1 — Guard the current fallback and special-case reappearance

Retain the separate `process_transfer_evidence=False` branch, but restrict its upsert to same-Team or genuinely new membership cases. Add a special PENDING lookup/cancel path for Team A reappearance.

**Advantages:** Smallest apparent code diff; little change to normal advancing snapshots.

**Trade-offs:** Preserves two present-player reconciliation paths. The special case can diverge from `_reconcile_present_player()` as transfer rules evolve. It also leaves more callers able to use the permissive low-level upsert unless that helper is separately guarded.

### Option 2 — One present-player path with an explicit snapshot policy (recommended)

Route every present Player from a complete valid snapshot through `_reconcile_present_player()`. Separate **generation advancement** from **present-player evidence reconciliation**:

- Advancing snapshots may process omission evidence and closure.
- Duplicate and existing-state bootstrap snapshots retain their existing generation and do not process omission generations or close absent memberships.
- All snapshots still use the authoritative present-player logic. It may update same-Team membership, handle applicable Team A reappearance, retain/create PENDING evidence for a conflicting Team B appearance, and reject contradictory evidence.
- A non-advancing snapshot cannot synthesize missing Team A omission generations. Transfer confirmation remains gated by the existing complete evidence checks in `_try_confirm_transfer()`.
- A duplicate may refresh/re-evaluate existing evidence only at its existing generation; it cannot manufacture a second distinct omission generation.
- The low-level `_upsert_present_membership()` must not close a current membership at another Team. Cross-team transition remains exclusively in the evidence-validated confirmation path.

**Advantages:** Restores one authoritative present-player reconciliation path and makes the distinction between an observation and a new evidence generation explicit. Prevents the same bypass from returning through another fallback.

**Trade-offs:** Slightly broader than a branch-only patch. Tests must define allowed non-advancing behavior for first-time Players, current membership at another Team, PENDING evidence, and a closed historical membership.

### Option 3 — Refactor the entire transfer state machine

Rework evidence persistence, omission tracking, confirmation, and membership persistence into a new orchestration abstraction.

**Advantages:** Could make all state transitions explicit in a larger redesign.

**Trade-offs:** Unnecessary scope and regression risk for this finding; no schema change is indicated by the verified defect.

### Proposed decision

Use **Option 2**, limited to the two service methods and focused tests. Do not redesign evidence storage, generation rules, locking, or migrations. With an evidence repository configured, every present Player uses `_reconcile_present_player()`. Preserve the explicit no-evidence compatibility mode: its existing cross-Team precheck remains in force, and it may only do non-conflicting same-Team/initial writes. Keep `_try_confirm_transfer()` as the sole authorized evidence-backed cross-team transition. A conflicting current membership must never be closed by the generic helper.

## 5. Required Regression Scenarios

“Current A” means the existing Team A membership remains current until the evidence-backed transition is valid. Historical rows are retained.

| Scenario | Expected membership state | Expected transfer evidence |
|---|---|---|
| 1. Duplicate Team B snapshot while evidence is PENDING, with fewer than two distinct Team A omissions | A remains the only current membership; no current B row | Remains PENDING; no new Team A generation |
| 2. Duplicate Team B snapshot after exactly one valid Team A omission | A remains current; no current B row | Remains PENDING; exactly one Team A omission generation |
| 3. Existing-state bootstrap Team B snapshot while A is current | A remains current; bootstrap does not directly move the Player | May create/update PENDING Team B evidence; cannot invent Team A omissions; no confirmation unless previously persisted evidence already satisfies all conditions |
| 4. Team A reappearance while A→B evidence is PENDING, including a duplicate/bootstrap digest | A remains current; no B current row | Applicable PENDING row becomes CANCELLED with reappearance reason |
| 5. New valid Team A omission generation | After first distinct omission, A remains current and protected. On the second consecutive distinct omission, a transfer confirms only if valid B evidence is present | First omission remains PENDING; second sets confirmation generation and either confirms atomically or remains pending if B evidence is absent |
| 6. A→B transfer | Exactly one current B membership; old A membership is closed, not deleted | CONFIRMED with both membership references and required evidence generations |
| 7. A→B→C | Exactly one current C membership; A and B rows remain historical | Separate confirmed A→B and B→C evidence records |
| 8. Confirmed A→B followed by a confirmed B→A return | Exactly one current A membership; prior A and B periods remain historical | A→B and B→A each have independently valid confirmation evidence |
| 9. Contradictory Team evidence (for example pending A→B followed by C) | No move to C; A remains current while protected by valid PENDING evidence | Conflicting evidence is REJECTED; no CONFIRMED row |
| 10. Transaction failure during membership transition | No partial close or new current row; pre-transition current membership remains | Evidence remains in its pre-transition state; never partially CONFIRMED |

## 6. Assumptions and Remaining Evidence Gaps

- **Verified:** A non-zero-generation state with no digest is treated as an existing-state bootstrap; a first-ever generation-zero snapshot is not sent down that non-advancing path.
- **Verified:** The digest includes the provider Team ID and provider Player IDs, not profile fields or list order.
- **Unverified:** Whether any production caller relies on the current direct cross-Team behavior as a recovery mechanism. No such reliance is part of the approved transfer rules; the implementation should not silently preserve it.
- **Unverified:** Behavior for an already-inconsistent database where PENDING evidence names Team A but the current membership is already at Team B. The proposed design fails safely rather than silently “repairing” that conflict; any repair policy requires separate approval.
- **Evidence gap:** Existing tests do not assert database state for duplicate/bootstrapped cross-Team snapshots or inject a failure during the membership/evidence transition.
- **No schema change is indicated.** Existing evidence and membership structures provide the required state and uniqueness protection.

## Concurrency Safety Amendment

**Amendment status:** Proposed following a read-only concurrency audit. This section supplements and supersedes only the original recommendation not to change locking. It does not alter the accepted PT-L1 business rules or the duplicate/bootstrap reconciliation design above.

### Verified race condition and execution paths

`PlayerSyncService.sync_team_squad()` locks the sync-state row for the snapshot Team through `TeamSquadSyncStateRepository.get_or_create_for_update()` (`SELECT ... FOR UPDATE`) inside its savepoint. It passes the complete set of present Player IDs to `PlayerTeamMembershipService.record_complete_squad()`. That service acquires transaction-scoped player advisory locks for **present** IDs, ordered by local player ID, before invoking `_reconcile_present_player()` and, on the evidence-aware path, `_try_confirm_transfer()` ([`player_sync_service.py`](../app/services/player_sync_service.py#L721), [`team_squad_sync_state_repository.py`](../app/repositories/team_squad_sync_state_repository.py#L24), [`player_team_membership_service.py`](../app/services/player_team_membership_service.py#L770)).

For omissions, `record_complete_squad()` reads current Team memberships and invokes `_reconcile_team_a_omission()` without acquiring the omitted Player’s advisory lock ([`player_team_membership_service.py`](../app/services/player_team_membership_service.py#L835), [`player_team_membership_service.py`](../app/services/player_team_membership_service.py#L654)). The repository query orders returned memberships by player ID, but ordering a read does not acquire a lock ([`player_team_membership_repository.py`](../app/repositories/player_team_membership_repository.py#L146)).

The advisory-lock identity is generated by `build_resource_identity("player", f"{provider}:{player_id}")`, producing the shared namespaced key `fover:sync:player:<provider>:<player_id>`. `acquire_resource_lock()` uses `pg_advisory_xact_lock(hashtextextended(...))` in blocking mode; protection is PostgreSQL transaction-scoped and shared across processes connected to the same database ([`resource_lock.py`](../app/services/resource_lock.py#L25)).

Both `sync_team_squad()` and `record_complete_squad()` run inside the caller’s database transaction. `sync_team_squad()` has an inner savepoint; API and worker callers own the outer commit/rollback ([`admin_player_sync.py`](../app/api/admin_player_sync.py#L67), [`squad_auto_sync_service.py`](../app/services/squad_auto_sync_service.py#L596)). A player advisory lock must be acquired before any transfer evidence or current-membership read/write for that Player and remain held until the enclosing transaction commits or rolls back.

The present code allows a Team A omission to read/update evidence or close a membership concurrently with a Team B appearance that does hold the Player lock. `create_pending()` is protected by the unique partial PENDING index, but its `ON CONFLICT DO UPDATE` can update the same PENDING row with competing observations; uniqueness alone does not serialize the transfer state-machine decisions ([`player_team_transfer_evidence_repository.py`](../app/repositories/player_team_transfer_evidence_repository.py#L48)). Bulk membership closure also updates matching current rows without consulting advisory locks ([`player_team_membership_repository.py`](../app/repositories/player_team_membership_repository.py#L183)).

### Required lock strategy

Use the existing **transaction-scoped per-Player advisory lock** for both present-player and omitted-player reconciliation. Do not introduce a global Player/Squad lock.

For each complete Team snapshot:

1. Retain the existing per-Team sync-state row lock. It serializes generation allocation for repeated processing of the same Team.
2. Read **Player IDs only** for current memberships of this Team; compute omission candidates by subtracting present IDs. Do not treat this preliminary read as locked state.
3. Form one lock set from all present IDs and all preliminary omission-candidate IDs. Deduplicate and acquire `("player", f"{provider}:{player_id}")` locks in ascending numeric `player_id` order. Do not acquire present locks first and omission locks later.
4. After the locks are held, re-read current Team memberships and the relevant evidence/current membership rows. Reconcile only the locked candidate IDs that are still current at this Team. A Player that became current at this Team after the initial ID read is not in the lock set: skip its omission/closure for this generation rather than acquiring a lower-ordered lock late or allowing a bulk update to close it.
5. Restrict generation initialization, omission evidence changes, and missing-membership closure to the locked candidate IDs. The existing set-based close update must not be allowed to update an unlocked membership. Restrict expiry work invoked from this snapshot to its locked Player IDs; the existing per-Player reconciliation already checks `expires_at` and can lazily mark stale evidence when that Player is next observed.
6. Process present Players and omission candidates in ascending numeric player ID order. Keep all membership/evidence writes inside the same transaction and preserve the existing one-current partial unique index.

The shared key coordinates Team A omission, Team B appearance, duplicate/bootstrap present reconciliation, Team A reappearance, and the legacy `record_current_squad()` path. `record_current_squad()` must acquire multiple keys in the same sorted order before writing. Same-Team snapshots continue to serialize through the existing Team-state row lock. Cross-Team operations on unrelated Players do not wait on one another.

### Lock ordering, transaction, deadlock, and retry policy

The required ordering is:

1. Existing caller/team-level synchronization lock, if any.
2. Team sync-state row lock for that Team.
3. The complete set of per-Player advisory locks, ascending by numeric Player ID.
4. Re-read/lock individual membership and evidence rows, if row-level locks are used, in the same ascending Player ID order.
5. Membership and evidence writes.
6. Outer transaction commit or rollback.

Never acquire a Player lock after beginning omission writes, and never acquire additional Player locks out of order. Row-level `FOR UPDATE` may be used for the evidence/current-membership rows after the advisory lock, but is supplementary: it cannot replace the advisory key for a first evidence insert because no evidence row exists yet.

Blocking advisory locks serialize ordinary contention; do not treat contention as a skipped reconciliation or advance a generation early. Deterministic sorted acquisition removes lock cycles among the new per-Player advisory locks. For an unexpected PostgreSQL deadlock (`40P01`) or serialization failure (`40001`), abort and roll back the **whole snapshot savepoint**, then retry the whole idempotent snapshot at most twice after the initial attempt, with bounded jitter. Never retry only the membership write or reuse partially mutated in-memory ORM evidence. If exhausted, propagate the failure so the outer transaction rolls back; API callers must see an error, and worker claims remain subject to the existing lease-recovery mechanism. The retry must reload the sync-state row and recompute duplicate/generation classification; the canonical digest and Team row lock prevent the same generation from being counted twice.

The retry wrapper must recognize SQLSTATE without logging connection data. If a database error cannot be classified safely, fail closed and propagate it rather than silently retrying an arbitrary transaction error.

### Locking alternatives considered

| Alternative | Cross-worker safety | Deadlock/order risk | Cost/compatibility | Assessment |
|---|---|---|---|---|
| Player-scoped lock shared by present and omitted paths | Safe when every same-Player state transition takes the same key | Low if the complete set is acquired in one numeric order; unsafe if omissions are locked after present players | Uses existing helper; one lock per affected Player; contention is limited to shared Players | **Preferred primary mechanism** |
| `SELECT ... FOR UPDATE` on membership rows | Cross-worker for rows that already exist | Does not serialize creation when the evidence/membership row is absent; opposite row/advisory acquisition order can deadlock | Requires repository query changes and deterministic row ordering | Useful only as supplementary protection after the shared advisory lock |
| Transaction-scoped PostgreSQL advisory locks | Cross-worker on the same PostgreSQL instance; transaction releases automatically | Hash collisions are theoretically possible; ordering still required for multiple keys | Existing `resource_lock.py` provides it; works with current architecture | Preferred lock primitive |
| Existing locks plus unique current-membership constraint only | Constraint prevents two current rows from committing | Does not serialize evidence decisions or prevent the wrong single current Team from being selected | Minimal code, but does not close this race | Insufficient alone |

### Required PostgreSQL concurrency regression scenarios

Use separate PostgreSQL connections and transactions; barriers/events should establish ordering rather than relying on timing sleeps. Assert both evidence and memberships after commit:

1. Race Team A omission and Team B appearance for one Player; prove serialization and only valid PENDING/CONFIRMED states.
2. Commit Team A omission, then process Team B appearance; A remains current until confirmation evidence is complete.
3. Commit Team B appearance, then process Team A omission; one omission generation is recorded, with no unsafe closure.
4. Re-submit the same omission digest/generation; the omission evidence generation does not advance twice.
5. Race Team A reappearance against a transfer confirmation; verify either serialized cancellation before confirmation or a valid completed transfer followed by new return evidence, with no partial state.
6. Run two workers against the same Player from different Team snapshots; both use the same lock key and preserve one-current membership.
7. Hold locks for two unrelated Player IDs from separate transactions simultaneously; demonstrate that one does not block the other.
8. Re-verify A→B→C and A→B→A histories under the new locks.
9. Assert the existing unique current-membership constraint/index remains present and still rejects a deliberately attempted duplicate-current insert in a rolled-back test transaction.

### Remaining concurrency evidence gaps

- The current PostgreSQL tests cover duplicate evidence creation, same-Team snapshot generation concurrency, and transaction rollback/retry, but not an omission-versus-appearance race or lock independence for unrelated Players ([`test_player_team_transfer_concurrency_postgresql.py`](../tests/test_player_team_transfer_concurrency_postgresql.py#L163)).
- No concurrency tests were run for this amendment.
- The database’s default transaction isolation and exact SQLSTATE shape for deadlocks must be confirmed by the new PostgreSQL tests. No production transaction was inspected or modified.
- The retry implementation must be tested against real PostgreSQL savepoint rollback to prove transaction-scoped advisory locks acquired inside the failed attempt are released/reacquired correctly.

