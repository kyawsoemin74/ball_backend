# Duplicate / Bootstrap Bypass — Concurrency Root-Cause Audit

**Audit type:** Read-only source and test audit
**Date:** 2026-12-14
**Scope:** PT-L1 complete-squad present/omission reconciliation, duplicate/bootstrap behavior, transfer evidence and current membership locking. No code, tests, database rows, roles, or containers were changed. No tests were run.

## Executive Finding

The omission-vs-appearance locking gap is confirmed. `record_complete_squad()` acquires transaction-scoped advisory locks for Players present in the snapshot, but obtains omitted current memberships and calls `_reconcile_team_a_omission()` without acquiring their corresponding Player lock. Team A and Team B snapshots lock different per-Team sync-state rows, so those row locks do not serialize the same Player across Teams.

The absence of a shared Player lock permits concurrent evidence decisions and membership closure to race. The one-PENDING partial unique index prevents multiple committed PENDING rows for one provider/Player but does not serialize the state machine: `create_pending()` performs `ON CONFLICT DO UPDATE`, so competing observations can overwrite evidence fields. The existing set-based close operation also does not honor application advisory locks.

Separately, a duplicate Team B snapshot takes the already-confirmed bypass path: it locks present Players, then uses generic `_upsert_present_membership()` instead of transfer-aware reconciliation. That helper can close the old Team and upsert Team B without confirmed evidence. The concurrency correction must be implemented together with the previously approved duplicate/bootstrap correction.

## Lock and Transaction Evidence

### Lock primitive

[`build_resource_identity()`](../app/services/resource_lock.py#L25) canonicalizes a resource key as `fover:sync:<type>:<identity>`. For a Player, callers use type `player` and identity `<provider>:<player_id>`, yielding:

```text
fover:sync:player:<provider>:<player_id>
```

[`acquire_resource_lock()`](../app/services/resource_lock.py#L41) uses PostgreSQL `pg_advisory_xact_lock(hashtextextended(...))` when `blocking=True`. The lock is transaction-scoped, works across processes using the same PostgreSQL instance, and is not manually released by `release_resource_lock()`; the caller transaction controls release.

The advisory lock coordinates only code paths that acquire the same resource key. It does not automatically protect ordinary SQL updates, bulk updates, or other processes that do not use the helper.

`PlayerTeamMembershipService.record_current_squad()` also uses the same Player key ([method](../app/services/player_team_membership_service.py#L74)), but currently acquires keys one-at-a-time in input order. The inspected `PlayerMasterRebuildService` caller passes one provider Player ID per invocation; the method itself accepts a list. If called with multiple IDs, its lock acquisition must also be sorted by local Player ID and completed before membership writes to satisfy the shared lock-order rule.

### Team snapshot and generation

[`PlayerSyncService.sync_team_squad()`](../app/services/player_sync_service.py#L547) opens `db.begin_nested()` and calls `TeamSquadSyncStateRepository.get_or_create_for_update()` ([repository](../app/repositories/team_squad_sync_state_repository.py#L24)), which locks the per-Team sync state with `SELECT ... FOR UPDATE`. This serializes generation allocation for the same Team; it does not coordinate Team A with Team B.

The method computes duplicate/bootstrap status from the digest and successful generation. Duplicates and existing-state bootstraps reuse the generation; first-ever generation-zero bootstrap and new distinct snapshots advance. It calls `record_complete_squad()` with `process_transfer_evidence=False` for duplicates/existing-state bootstrap ([caller](../app/services/player_sync_service.py#L721), [flag](../app/services/player_sync_service.py#L802)).

### Present-player reconciliation

[`PlayerTeamMembershipService.record_complete_squad()`](../app/services/player_team_membership_service.py#L726) currently sorts the present Players and acquires blocking Player advisory locks for those IDs ([lock loop](../app/services/player_team_membership_service.py#L770)). With the evidence repository and `process_transfer_evidence=True`, it calls `_reconcile_present_player()` for each present Player ([branch](../app/services/player_team_membership_service.py#L788)).

[`_reconcile_present_player()`](../app/services/player_team_membership_service.py#L481) reads PENDING evidence and current membership, then creates/updates evidence, cancels applicable Team A reappearance evidence, rejects contradictory Teams, or invokes `_try_confirm_transfer()`. The common present path holds the corresponding Player lock.

### Team A omissions and bulk closure

For advancing snapshots, `record_complete_squad()` reads current memberships for the Team using [`get_current_memberships_for_team()`](../app/repositories/player_team_membership_repository.py#L146), which orders by Player ID but does not lock. The service calls [`_reconcile_team_a_omission()`](../app/services/player_team_membership_service.py#L654) for omitted Players without calling `acquire_resource_lock()` for them ([omission loop](../app/services/player_team_membership_service.py#L826)).

After omission handling, [`close_memberships_missing_for_two_generations()`](../app/repositories/player_team_membership_repository.py#L183) performs a set-based SQL update over matching current memberships. It does not acquire or check Player advisory locks. PENDING Player exclusions are computed in the service, but a concurrent evidence write can race with that computation.

### Evidence and transfer transition

[`create_pending()`](../app/repositories/player_team_transfer_evidence_repository.py#L48) uses an upsert with the partial unique PENDING index as its conflict target. The upsert may replace omission/Team B fields as competing Team A and Team B transactions reach the same row.

[`_try_confirm_transfer()`](../app/services/player_team_membership_service.py#L178) validates PENDING status, Team IDs, required evidence generations, freshness, and membership consistency, then closes the old membership, upserts the target, and confirms evidence within `_membership_transition_scope()`. It is called from both present-player evidence reconciliation and omission evidence reconciliation. Only the present-player caller is currently protected by the Player lock.

### Reappearance

Team A reappearance follows `_reconcile_present_player()` and cancels matching PENDING evidence. It takes the Player lock because it is a present Player. Therefore, reappearance versus a confirmation initiated by Team B present-player processing is serialized today, assuming both run through this service on the same PostgreSQL database.

However, a confirmation initiated by Team A omission is not protected by the same Player lock. The reappearance-vs-confirmation guarantee is therefore incomplete.

### Transaction ownership

The synchronization method uses a savepoint. The admin API commits on success and rolls back on exceptions ([`admin_player_sync.py`](../app/api/admin_player_sync.py#L67)). The auto-sync worker commits successful snapshot persistence and rolls back its failed transaction ([`squad_auto_sync_service.py`](../app/services/squad_auto_sync_service.py#L596)).

Advisory locks remain effective until the outer PostgreSQL transaction commits/rolls back. A retry must roll back the failed snapshot savepoint before re-reading state and must never retain partially mutated ORM evidence. The actual release/reacquisition semantics for locks acquired after a savepoint rollback have not yet been verified by a test in this repository.

## Required Scenario Analysis

| Scenario | Current ordering/locks | Possible incorrect outcome | Required safe outcome | Current guarantee |
|---|---|---|---|---|
| 1. Team A omission and Team B appearance simultaneously | Separate Team-state row locks. B acquires Player lock; A omission does not. Both can read/write the same PENDING evidence row. | `create_pending()` upsert can overwrite Team A omission or Team B fields; pending exclusion and closure can be computed against stale evidence. A duplicate B path can close A directly. | Serialize both decisions on the same Player lock. A remains current while PENDING; confirm only after distinct valid evidence. | **No.** |
| 2. Team A omission commits immediately before Team B appearance | A records PENDING omission and commits. B then acquires Player lock and observes PENDING evidence. | The ordinary evidence-aware B path is safe if evidence is still valid; duplicate B can bypass it and move membership early. | B updates the evidence-aware row; A remains current unless all confirmation evidence already exists. | **Partial.** Sequential ordinary path is safe; duplicate bypass is not. |
| 3. Team B appearance immediately before Team A omission | B locks Player, writes B evidence while retaining A; A then reads/updates evidence without lock. | A omission can overwrite B evidence fields; omission/current-membership close decisions are not serialized. | B evidence persists; A omission adds only its own distinct generation; pending A membership remains protected. | **No.** |
| 4. Two workers process the same Team A omission generation | Same Team-state row `FOR UPDATE` serializes service calls for that Team. Digest/generation classification prevents an identical accepted snapshot from advancing twice. Omitted Player locks are absent. | Same-Team normal callers are mostly serialized; direct service calls without state orchestration or cross-Team writes still lack Player protection. PENDING upsert index prevents duplicate rows, not field overwrite by competing paths. | Same-Team generation is allocated once; any evidence transition is also serialized by the shared Player lock. | **Partial.** Team generation lock helps; Player evidence lock is missing. |
| 5. Team A reappearance races with transfer confirmation | Reappearance and Team B present-driven confirmation both acquire the same Player lock. Omission-driven confirmation does not. | If omission confirms concurrently, reappearance may observe/modify stale PENDING or membership state. If B confirmation wins the present lock first, A later sees a confirmed transfer and can begin a valid return lifecycle; that is distinct from cancelling PENDING evidence. | Linearize on the Player lock: reappearance first cancels PENDING; confirmation first completes atomically and later A observation follows approved return-transfer rules. | **Partial.** Safe for present-vs-present; unsafe when omission triggers confirmation. |
| 6. Duplicate Team B snapshot while transfer evidence is PENDING | B locks present Player, but `process_transfer_evidence=False` selects direct generic membership upsert. A omission path may be unlocked. | Direct upsert closes current A and creates current B despite PENDING evidence and no two-generation confirmation; PENDING evidence is not cancelled/reconciled. | Route present Player through evidence-aware reconciliation; keep A current until valid confirmation. Duplicate generation must not advance omission evidence. | **No.** |

## Locking Alternatives

| Option | Cross-worker behavior | Deadlock and ordering | Performance and fit | Conclusion |
|---|---|---|---|---|
| Player-scoped lock shared by present and omitted paths | Serializes decisions for the same Player across API/worker processes sharing PostgreSQL. | Safe when the full set of IDs is acquired once in ascending order. Acquiring present then omitted IDs in separate phases can invert order and deadlock. | Uses the existing helper; one lock per affected Player; unrelated Players remain concurrent. | **Preferred strategy.** |
| Row-level `SELECT ... FOR UPDATE` on membership/evidence rows | Protects existing rows across workers. | No row exists for a first PENDING evidence insert; locking membership rows in one path and advisory locks in another creates lock-order inversion risk. | Requires repository query changes and deterministic row ordering; valuable supplementary protection after Player advisory lock. | Supplement only. |
| Transaction-scoped PostgreSQL advisory lock | Cross-process coordination; released at transaction end. Existing helper implements it. | Deterministic sorted multi-key order required. Hash collision is theoretically possible; lock identity remains namespaced. | Lowest architectural change; no schema. Blocking behavior fits current `AsyncSession` transaction ownership. | Use as primary lock primitive. |
| Existing lock plus partial unique current-membership index only | Prevents two committed current rows for one provider/Player. | Does not serialize transfer evidence or ensure the correct Team becomes current. | Minimal code but insufficient for state-machine safety. | Retain as final integrity backstop, not as the solution. |

### Recommendation

Use the existing **transaction-scoped per-Player advisory lock** for both present and omitted Players, with one sorted lock acquisition phase for the union of present IDs and preliminary omission candidates. Re-read state after acquiring locks. Restrict generation initialization, evidence expiry, and closure updates to that locked candidate set. Newly current memberships discovered after candidate enumeration should be left untouched for this generation rather than acquiring out-of-order locks or entering an unscoped bulk update.

The lock key must be exactly the existing canonical Player identity `fover:sync:player:<provider>:<player_id>`. Do not add a global lock. Use row locks only after advisory locks and in the same Player-ID order if implementation needs to lock concrete existing rows.

### Deadlock and retry policy

Blocking advisory acquisition waits on same-Player contention; it must not skip the snapshot or advance generations while waiting. Acquire the entire lock set in increasing numeric Player ID order.

For unexpected PostgreSQL `40P01` (deadlock) or `40001` (serialization failure), roll back the whole snapshot savepoint and retry the whole idempotent snapshot at most twice after the initial attempt, with bounded jitter. Recompute the digest/generation and reload evidence on each attempt. Do not retry domain conflicts or unclassified errors. Exhaustion propagates for outer transaction rollback and visible failure. The worker’s existing expired-lease recovery is the fallback after an exhausted database error; an API invocation returns an error and may be retried by its caller. Test savepoint rollback and advisory-lock reacquisition against real PostgreSQL before implementation is accepted.

## Concurrency Test Gaps

Current PostgreSQL tests cover duplicate PENDING creation, concurrent same-Team identical/different snapshots, empty snapshot concurrency, and controlled rollback/retry ([`test_player_team_transfer_concurrency_postgresql.py`](../tests/test_player_team_transfer_concurrency_postgresql.py#L163)). They do not prove omission-vs-appearance safety, unrelated Player independence, reappearance-vs-omission-confirmation serialization, or deadlock retry/savepoint lock release.

The amended plan requires real PostgreSQL tests for:

1. Concurrent Team A omission and Team B appearance.
2. A omission committed before B appearance.
3. B appearance committed before A omission.
4. Duplicate omission generation idempotency.
5. A reappearance racing with transfer confirmation.
6. Two workers processing the same Player.
7. Independent locks for unrelated Players.
8. A→B→C and A→B→A under the shared lock.
9. Existing unique current-membership index enforcement.
10. A retryable database deadlock/serialization error inside the savepoint.

No concurrency tests were run during this audit.
