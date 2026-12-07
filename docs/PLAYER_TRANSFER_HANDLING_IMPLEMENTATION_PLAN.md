# FOVER PLAYER SYSTEM - PHASE 1

# Transfer Handling Implementation Plan

## 1. Executive Summary

Phase 1 adds evidence-backed Player Team transfer reconciliation to the existing Squad synchronization flow.

The implementation will preserve:

- Provider -> Service -> SyncService -> Repository -> Database.
- Existing Player identity resolution.
- Existing Squad snapshot validation.
- Existing Team Squad omission generations.
- Existing Player-level advisory locks.
- Existing public Squad APIs and Flutter contracts.
- Existing Frozen Match, Standing, Team, League, and Odds modules.

The implementation will add:

- A durable transfer-evidence SQLAlchemy model.
- A dedicated evidence repository.
- PENDING, CONFIRMED, CANCELLED, and REJECTED transfer state transitions.
- Lazy 7-day evidence expiry.
- Atomic old-membership close/new-membership creation.
- Duplicate PENDING and duplicate CONFIRMED prevention.
- Unit and PostgreSQL integration coverage.

No Squad Auto Sync, season-aware membership, public transfer API, Player Profile Refresh, Provider transport, Redis behavior, Scheduler job, or Flutter change is in scope.

## 2. Approved Design Decisions

The implementation must preserve the following approved decisions.

### PENDING creation

PENDING is created or updated when either:

- A complete Team B Squad contains the exact local Player and exact Provider identity, or
- A complete Team A Squad omits the exact local Player and exact Provider identity.

### Confirmation

Confirmation requires:

- Valid complete Team B evidence containing the Player.
- Two distinct successful complete Team A omission generations.
- Both Team A generations are newer than the previously accepted generation.
- No same-generation repetition counts twice.
- No older generation overwrites newer evidence.
- Partial, failed, invalid, or stale snapshots do not count.
- No newer valid Team A snapshot has reported the Player.

### Cancellation

A newer valid complete Team A snapshot containing the Player cancels PENDING.

The cancellation reason must be preserved.

### Membership protection

While a valid PENDING evidence record exists:

- Ordinary omission-based closure of the old Team membership must be withheld.
- No automatic ordinary closure may run before transfer confirmation.

On confirmation:

- Close Team A membership.
- Create Team B membership.
- Preserve historical Team A membership.
- Mark evidence CONFIRMED.
- Store old and new membership IDs.

### Expiration

Expiration is lazy.

`expires_at = last_observed_at + 7 days`.

During the next valid reconciliation:

- Set status to `CANCELLED`.
- Set `cancellation_reason = STALE_EVIDENCE`.
- Set `cancelled_at`.
- Leave membership state unchanged.

No Scheduler, Worker job, or wall-clock background process is required.

### REJECTED

REJECTED is used only for exact identity mismatch or unsafe/unreconcilable evidence.

It is not used for ordinary timeout or expiry.

### Conflicting evidence

If both Teams validly report the Player:

- Do not confirm.
- Preserve unresolved evidence.
- Do not invent transfer history.

### Identity

Matching is exact on:

- Local `player_id`.
- Provider namespace.
- Provider Player ID.

No approximate matching is allowed.

### Repeated transfers

A -> B -> C and A -> B -> A require separate transfer evidence and historical membership rows.

## 3. Verified Current Architecture

The actual implementation has:

- Player master identity in [app/models/player.py](/D:/fover_backend/app/models/player.py).
- Team membership in [app/models/player_team_membership.py](/D:/fover_backend/app/models/player_team_membership.py).
- Squad sync state in [app/models/team_squad_sync_state.py](/D:/fover_backend/app/models/team_squad_sync_state.py).
- Squad snapshot orchestration in [app/services/player_sync_service.py](/D:/fover_backend/app/services/player_sync_service.py).
- Membership orchestration in [app/services/player_team_membership_service.py](/D:/fover_backend/app/services/player_team_membership_service.py).
- Membership SQL in [app/repositories/player_team_membership_repository.py](/D:/fover_backend/app/repositories/player_team_membership_repository.py).
- Squad sync state SQL in [app/repositories/team_squad_sync_state_repository.py](/D:/fover_backend/app/repositories/team_squad_sync_state_repository.py).
- PostgreSQL advisory locks in [app/services/resource_lock.py](/D:/fover_backend/app/services/resource_lock.py).
- Manual admin Squad sync in [app/api/admin_player_sync.py](/D:/fover_backend/app/api/admin_player_sync.py).
- Model registration in [app/models/__init__.py](/D:/fover_backend/app/models/__init__.py).

Verified database state at baseline:

- Alembic head: `20261127_team_squad_membership`
- Player rows: `1811`
- Team rows: `133`
- Membership rows: `37`
- Current memberships: `37`
- Historical memberships: `0`
- Duplicate current membership groups: `0`
- No transfer evidence table
- No transfer evidence columns

The Git working tree is dirty. Existing user changes must not be overwritten.

## 4. Pre-Implementation Baseline

### Phase 0 objective

Capture and protect the baseline before implementation.

### Exact baseline tasks

1. Record `git status --short --branch`.
2. Record Alembic heads.
3. Record Docker migration revision.
4. Record Player, Team, membership, current membership, historical membership counts.
5. Confirm no transfer evidence table exists.
6. Confirm no duplicate current memberships exist.
7. Confirm existing partial unique membership index exists.
8. Identify baseline Squad tests.

### Files involved

- No source files.
- No database files.
- Read-only Git and Docker commands only.

### Acceptance criteria

- Existing dirty files are identified and not modified.
- Alembic head is recorded.
- Docker database migration matches `20261127_team_squad_membership`.
- Baseline membership counts are recorded.
- No transfer evidence table exists.

### Rollback

No rollback is required because no file or database state is changed.

## 5. Exact File Change List

### Existing files requiring changes

#### [app/services/player_sync_service.py](/D:/fover_backend/app/services/player_sync_service.py)

Existing responsibility:

- Validates complete/empty/partial/failed snapshots.
- Upserts Players.
- Calls membership reconciliation.
- Records successful generation state.

Required implementation:

- Pass Team, provider Team ID, successful generation, and observation timestamp to membership transfer reconciliation.
- Prevent partial/failed snapshots from creating or updating transfer evidence.
- Preserve existing snapshot outcome classification.
- Continue existing nested transaction ownership.

Dependencies:

- Transfer evidence repository.
- Transfer reconciliation service/method.
- Membership repository.

Affected tests:

- [tests/test_squad_membership_sync.py](/D:/fover_backend/tests/test_squad_membership_sync.py)
- [tests/test_squad_photo_sync.py](/D:/fover_backend/tests/test_squad_photo_sync.py)

#### [app/services/player_team_membership_service.py](/D:/fover_backend/app/services/player_team_membership_service.py)

Existing responsibility:

- Detects current membership conflicts.
- Creates/updates membership.
- Initializes omission generations.
- Closes memberships missing for two generations.

Required implementation:

- Add PENDING creation/evaluation.
- Add Team A omission tracking.
- Add Team B appearance tracking.
- Add duplicate-generation checks.
- Add Team A reappearance cancellation.
- Add lazy expiry.
- Add confirmation orchestration.
- Withhold existing ordinary omission closure when valid PENDING exists.
- Recheck exact identity and membership under Player lock.

Dependencies:

- Transfer evidence repository.
- Membership repository.
- Existing resource lock.

Affected tests:

- [tests/test_player_team_membership_service.py](/D:/fover_backend/tests/test_player_team_membership_service.py)
- [tests/test_squad_membership_sync.py](/D:/fover_backend/tests/test_squad_membership_sync.py)
- New transfer unit tests.

#### [app/repositories/player_team_membership_repository.py](/D:/fover_backend/app/repositories/player_team_membership_repository.py)

Existing responsibility:

- Current membership lookup.
- Membership upsert.
- Two-generation omission closure.
- Squad projection.

Required implementation:

- Add atomic close-old/create-new transfer method.
- Add historical old membership lookup.
- Add duplicate current membership recheck.
- Add PENDING-aware ordinary closure query or parameter.
- Link old/new membership IDs to evidence updates through the service transaction.

No transfer evidence CRUD belongs here.

Dependencies:

- Transfer evidence repository.
- Existing membership model.

Affected tests:

- Membership repository/unit tests.
- PostgreSQL integration tests.

#### [app/repositories/team_squad_sync_state_repository.py](/D:/fover_backend/app/repositories/team_squad_sync_state_repository.py)

Existing responsibility:

- Records Squad successful generation.
- Locks sync state rows.
- Supplies latest successful generation.

Required implementation:

- Add any helper needed to query authoritative successful generation.
- No change to existing Provider or transport behavior.
- No automatic Scheduler.

Dependencies:

- Existing Squad Sync state model.

#### [app/models/__init__.py](/D:/fover_backend/app/models/__init__.py)

Required implementation:

- Register `PlayerTeamTransferEvidence`.

No new registration file is needed.

#### [tests/test_squad_membership_sync.py](/D:/fover_backend/tests/test_squad_membership_sync.py)

Required implementation:

- Extend existing snapshot/omission tests.
- Add PENDING and cancellation integration unit cases.
- Preserve existing rollback assertions.

### New files

#### [app/models/player_team_transfer_evidence.py](/D:/fover_backend/app/models/player_team_transfer_evidence.py)

New SQLAlchemy model.

Must contain:

- Primary key `transfer_id`.
- Provider.
- Player foreign key.
- Old/new Team foreign keys.
- Status.
- Observation, confirmation, cancellation, rejection timestamps.
- Cancellation/rejection reasons.
- Team B generations and timestamps.
- Team A omission generations and timestamps.
- Old/new membership IDs.
- 7-day `expires_at`.
- Created/updated timestamps.

No Provider Transfer Date field.

No Season ID.

#### [app/repositories/player_team_transfer_evidence_repository.py](/D:/fover_backend/app/repositories/player_team_transfer_evidence_repository.py)

New evidence repository.

Responsibilities:

- PENDING lookup.
- PENDING create/update.
- Generation monotonicity update.
- Cancellation persistence.
- REJECTED persistence.
- Lazy expiry evaluation.
- CONFIRMED persistence.
- Idempotency checks.
- Constraint handling.

No membership write operations.

#### Alembic migration

Create exactly one new migration under `alembic/versions/`.

The generated filename/revision will depend on the implementation-time Alembic revision ID, but it must have a direct parent of `20261127_team_squad_membership`.

The migration will:

- Create `player_team_transfer_evidence`.
- Create foreign keys.
- Create status check constraint.
- Create old/new Team inequality check.
- Create partial PENDING index.
- Create confirmed duplicate-prevention index.
- Create lookup indexes.
- Create expiration index.

No data backfill.

No existing membership modification.

#### New transfer tests

Preferred existing test file:

- [tests/test_squad_membership_sync.py](/D:/fover_backend/tests/test_squad_membership_sync.py)

Separate test file only if the existing file becomes too broad:

- `tests/test_player_team_transfer_evidence.py`

PostgreSQL integration tests can be added only under the project's existing real-database test convention.

No test file should mutate production Docker data.

## 6. Database Migration Plan

### Migration sequence

1. Create the table.
2. Create primary key.
3. Create foreign keys.
4. Create status and old/new Team check constraints.
5. Create standard indexes.
6. Create PENDING partial unique index.
7. Create CONFIRMED duplicate-prevention index.

### Recommended constraints

```text
old_team_id != new_team_id
status IN ('PENDING','CONFIRMED','CANCELLED','REJECTED')
PENDING requires expires_at
CONFIRMED requires confirmed_at and old/new membership IDs
CANCELLED requires cancelled_at and cancellation_reason
REJECTED requires rejected_at and rejection_reason
```

### Partial PENDING index

One PENDING record per exact Provider/Player:

```text
UNIQUE(provider, player_id) WHERE status = 'PENDING'
```

### Confirmed duplicate-prevention index

Prevent replay for the exact evidence combination:

```text
UNIQUE(provider, player_id, old_team_id, new_team_id,
       team_a_confirmation_generation, team_b_last_generation)
WHERE status = 'CONFIRMED'
```

The final implementation may use a similar unique key with `transfer_id` excluded.

### Migration verification

Use read-only queries after migration in a separate explicit authorization phase:

- Table exists.
- Foreign keys exist.
- Status check exists.
- PENDING partial index exists.
- Confirmed duplicate index exists.
- Existing membership rows remain unchanged.
- No transfer evidence is backfilled.

### Downgrade

Downgrade only:

- Drops indexes.
- Drops transfer table.

It must not modify existing membership history.

## 7. Implementation Phases

### Phase 0 — Pre-Implementation Baseline

Objective:

- Protect existing work and capture baseline.

Tasks:

- Record Git status.
- Record Alembic head.
- Record Docker migration and counts.
- Confirm no transfer table exists.
- Confirm duplicate membership baseline.

Dependencies:

- Read-only access.

Acceptance:

- Baseline is recorded.
- No changes made.

---

### Phase 1 — Database and Model Foundation

Objective:

- Add transfer evidence persistence structure.

Files:

- New model.
- New migration.
- [app/models/__init__.py](/D:/fover_backend/app/models/__init__.py).

Tasks:

- Implement model fields.
- Register model.
- Add migration.
- Add constraints/indexes.
- Verify upgrade/downgrade.

Dependencies:

- Completed baseline.
- Owner approval to proceed.

Acceptance:

- Migration creates only transfer evidence structure.
- Existing membership rows unchanged.
- Constraints enforce status and team difference.
- PENDING and CONFIRMED duplicates prevented.

Rollback:

- Downgrade drops the new table only.

---

### Phase 2 — Transfer Evidence Repository

Objective:

- Separate evidence persistence from membership persistence.

Files:

- New evidence repository.
- New repository unit tests.

Tasks:

- PENDING lookup/create/update.
- Generation monotonicity.
- Lazy expiry.
- Cancellation persistence.
- REJECTED persistence.
- CONFIRMED persistence.
- Duplicate constraint handling.

Dependencies:

- Phase 1 model/migration.

Acceptance:

- Evidence CRUD is isolated.
- Older generations are ignored.
- Duplicate PENDING blocked.
- Duplicate CONFIRMED blocked.
- Expiry changes status only.

Rollback:

- Repository code can be removed without changing Provider or membership modules.

---

### Phase 3 — Transfer Reconciliation Service

Objective:

- Implement PENDING/CANCELLED/CONFIRMED/REJECTED evaluation.

Files:

- [app/services/player_team_membership_service.py](/D:/fover_backend/app/services/player_team_membership_service.py)
- New evidence repository.
- Existing Squad sync state methods.

Tasks:

- PENDING creation from Team B or Team A.
- Team A omission tracking.
- Team B appearance tracking.
- Two distinct successful generation validation.
- Reappearance cancellation.
- Lazy 7-day expiration.
- Contradictory Team evidence handling.
- Identity mismatch handling.

Dependencies:

- Phase 2.

Acceptance:

- PENDING starts in both sync orders.
- Two distinct omission generations required.
- Repeated/older generations ignored.
- Partial/failed snapshots ignored.
- Reappearance cancels PENDING.
- Contradiction does not confirm.
- Expiry leaves membership unchanged.

Rollback:

- Remove reconciliation calls if existing Squad conflict behavior must be restored.

---

### Phase 4 — Membership Transition Integration

Objective:

- Atomically close old membership and create new membership.

Files:

- [app/repositories/player_team_membership_repository.py](/D:/fover_backend/app/repositories/player_team_membership_repository.py)
- [app/services/player_team_membership_service.py](/D:/fover_backend/app/services/player_team_membership_service.py)
- [app/services/player_sync_service.py](/D:/fover_backend/app/services/player_sync_service.py)

Tasks:

- Withhold ordinary omission closure while valid PENDING exists.
- Recheck current membership.
- Close old membership.
- Set historical validity.
- Create new membership.
- Link old/new membership IDs in evidence.
- Mark CONFIRMED.
- Use Player lock and nested transaction.

Dependencies:

- Phase 3.
- Existing savepoint behavior.

Acceptance:

- Confirmation is atomic.
- Rollback restores previous state.
- Only one current membership remains.
- Historical old membership preserved.
- Repeated transfer works.

Rollback:

- Transaction rollback.
- Feature can remain inactive until repository changes are complete.

---

### Phase 5 — Player Sync Integration

Objective:

- Feed transfer reconciliation validated Squad snapshot data.

Files:

- [app/services/player_sync_service.py](/D:/fover_backend/app/services/player_sync_service.py)

Tasks:

- Pass Team ID/provider Team ID.
- Pass successful generation.
- Pass observation timestamp.
- Pass complete/empty/partial/failed outcome.
- Continue not modifying Provider transport.

Dependencies:

- Phase 4.

Acceptance:

- Only complete snapshots reach transfer evidence.
- Same successful generation cannot advance evidence twice.
- Partial/failed snapshots do not mutate transfer evidence.

Rollback:

- Remove transfer reconciliation call and restore direct membership reconciliation.

---

### Phase 6 — Unit Tests

Objective:

- Validate state-machine and edge behavior.

New/changed tests:

- [tests/test_squad_membership_sync.py](/D:/fover_backend/tests/test_squad_membership_sync.py)
- [tests/test_player_team_membership_service.py](/D:/fover_backend/tests/test_player_team_membership_service.py)
- New transfer evidence unit test file if needed.

Tests:

- PENDING from Team B.
- PENDING from Team A.
- Two distinct generations.
- Duplicate generation.
- Older generation.
- Partial/failed.
- Empty complete Squad.
- Reappearance cancellation.
- 7-day expiry.
- Both Teams reporting.
- Identity mismatch.
- Previously closed membership.
- A -> B -> C.
- A -> B -> A.

---

### Phase 7 — PostgreSQL Integration Tests

Objective:

- Validate database and transaction behavior.

Recommended isolated database convention:

- Existing project integration-test convention.
- Docker PostgreSQL only.

Tests:

- Migration upgrade/downgrade.
- Foreign keys.
- Status constraints.
- Partial PENDING index.
- Duplicate CONFIRMED prevention.
- Atomic close/open.
- Rollback.
- One current membership.
- Concurrent Team sync.
- Worker restart evidence persistence.
- Team sync order independence.
- Historical row preservation.

No production database mutation.

---

### Phase 8 — Regression Verification

Objective:

- Verify existing behavior remains intact.

Run existing read-only or non-destructive test suites first:

- [tests/test_squad_membership_sync.py](/D:/fover_backend/tests/test_squad_membership_sync.py)
- [tests/test_player_team_membership_service.py](/D:/fover_backend/tests/test_player_team_membership_service.py)
- [tests/test_team_squad_postgres_reads.py](/D:/fover_backend/tests/test_team_squad_postgres_reads.py)
- [tests/test_squad_photo_sync.py](/D:/fover_backend/tests/test_squad_photo_sync.py)
- [tests/test_player_identity_resolution_service.py](/D:/fover_backend/tests/test_player_identity_resolution_service.py)

Verify:

- Existing public APIs unchanged.
- Existing omission closure unchanged unless PENDING exists.
- Existing Player identity behavior unchanged.
- Frozen modules unchanged.

No destructive test suite is run without a separate isolated test database.

---

### Phase 9 — Production Readiness Verification

Objective:

- Prepare controlled verification only.

Tasks:

- Review migration.
- Review Git diff.
- Review test results.
- Verify constraints.
- Verify rollback procedure.
- Verify no frozen module changes.
- No production migration.
- No production sync.
- No Provider call.

Production execution requires separate explicit authorization.

## 8. Transaction and Locking Plan

### Confirmation transaction sequence

1. Acquire existing blocking Player advisory lock.
2. Load PENDING evidence.
3. Revalidate exact Player identity.
4. Revalidate Team B evidence.
5. Revalidate two Team A omission generations.
6. Revalidate expiration and latest observations.
7. Recheck current membership.
8. Close old membership.
9. Create new membership.
10. Update evidence to CONFIRMED.
11. Store old/new membership IDs.
12. Commit once.

### Failure handling

Any exception after step 8:

- Roll back old membership closure.
- Roll back new membership creation.
- Roll back evidence status.
- Keep PENDING or prior valid state.

### Concurrent synchronization

- Same Player is serialized by existing Player advisory lock.
- Team A and Team B sync order is handled by persistent evidence.
- Lock contention skips or waits according to existing lock semantics.
- No additional lock system is required.

### Worker restart

PENDING evidence is in PostgreSQL.

A Worker restart loses no evidence.

No in-memory PENDING state is authoritative.

## 9. Migration and Rollback Plan

### Migration dependency

Direct parent:

```text
20261127_team_squad_membership
```

Revision ID will be generated by Alembic implementation tooling and should not be manually fabricated.

Migration name will be based on the final generated revision, for example:

```text
<revision>_add_player_team_transfer_evidence.py
```

### Upgrade

Create only:

- Evidence table.
- Constraints.
- Indexes.

### Downgrade

Drop only:

- Evidence indexes.
- Evidence table.

No existing membership data is modified.

## 10. Testing Strategy

### Unit test priority

1. PENDING creation.
2. PENDING updates.
3. Generation uniqueness.
4. Cancellation.
5. Lazy expiration.
6. Conflicting evidence.
7. Identity mismatch.
8. Already closed membership.
9. Repeated transfer history.

### Integration test priority

1. Atomic confirmation.
2. Duplicate PENDING.
3. Duplicate CONFIRMED.
4. One current membership.
5. Team sync order.
6. Concurrent synchronization.
7. Rollback.
8. Migration upgrade/downgrade.

## 11. Regression Strategy

Verify existing Squad behavior first:

- Complete snapshot.
- Empty snapshot.
- Partial snapshot.
- Failed snapshot.
- Duplicate Player identity.
- Omission closure.
- Player conflict.
- Public PostgreSQL read projection.
- Cache read behavior.

No frozen modules should have diff entries.

## 12. Rollback Strategy

### Code rollback

Use ordinary source-control rollback by file, because the working tree already contains user changes.

Do not reset or discard unrelated changes.

### Migration rollback

Downgrade the new evidence migration only.

Existing membership rows remain unchanged.

### Runtime rollback

Until implementation is promoted:

- Keep direct Squad conflict behavior if transfer reconciliation is disabled.
- Do not alter existing public APIs.
- Do not change Redis behavior.

## 13. Risks and Mitigations

| Risk | Mitigation |
|---|---|
| False PENDING | Only complete snapshots create evidence |
| False confirmation | Team B + two distinct Team A omission generations |
| Duplicate generation | Exact generation monotonicity and evidence fields |
| Duplicate PENDING | Partial unique index |
| Duplicate confirmed transfer | Partial confirmed unique index |
| Two current memberships | Existing partial unique index plus transaction recheck |
| Team sync order | Durable evidence keyed by exact Player/Teams |
| Worker restart | Evidence stored in PostgreSQL |
| Lazy expiry never evaluated | Evaluate on every next valid reconciliation |
| Already closed Team A | Link only when exact historical evidence can be reconstructed |
| Existing dirty Git state | Baseline and small reviewable patches |

## 14. Dependencies and Implementation Order

Dependency graph:

```text
Baseline
  -> Migration and model
  -> Evidence repository
  -> Transfer reconciliation service
  -> Membership transition repository
  -> Player Sync integration
  -> Unit tests
  -> PostgreSQL integration tests
  -> Regression tests
  -> Production readiness review
```

No phase should begin until its dependencies are complete.

Implementation units should be small:

1. Model/migration.
2. Evidence repository.
3. Reconciliation service.
4. Atomic membership transition.
5. Sync integration.
6. Tests.

## 15. Acceptance Criteria

1. A valid transfer can confirm.
2. Team sync order does not change the result.
3. Two distinct Team A omissions are mandatory.
4. Duplicate generations do not count.
5. Partial/failed snapshots cannot confirm.
6. Team A reappearance cancels PENDING.
7. Lazy expiry cancels PENDING with `STALE_EVIDENCE`.
8. PENDING withholds ordinary closure.
9. Confirmation is atomic.
10. One current membership remains per Provider/Player.
11. Historical membership remains intact.
12. A -> B -> C works.
13. A -> B -> A works.
14. Worker restart preserves PENDING.
15. Existing Player functionality remains intact.
16. Frozen modules remain unchanged.
17. Required tests pass.

## 16. Final Implementation Readiness Verdict

**IMPLEMENTATION PLAN READY**

The design is suitable for implementation.

One approved minor condition remains:

- 7-day expiry is lazy and evaluated during subsequent valid reconciliation.

No other owner decision blocks the implementation plan.

