# Player Transfer Handling - PT-L1 Failed Test Expectation Review

## 1. Executive Summary

This audit independently reran the three previously specified suites under the dedicated
`fover_match_test` Docker environment using the repository fail-closed `isolated_test_guard.py`.

Result:

```text
33 collected
31 passed
2 failed
3 warnings
```

The exact failed tests are:

1. `tests/test_squad_membership_sync.py::test_empty_snapshot_advances_generation_and_reconciles_membership`
2. `tests/test_squad_membership_sync.py::test_partial_between_complete_snapshots_does_not_advance_generation`

Final classifications:

| Test | Classification | Root result |
|---|---|---|
| `test_empty_snapshot_advances_generation_and_reconciles_membership` | STALE TEST EXPECTATION | It expects an existing-counter bootstrap snapshot to increment; approved PT-L1 semantics preserve the counter and establish the first digest |
| `test_partial_between_complete_snapshots_does_not_advance_generation` | STALE TEST EXPECTATION | It expects identical repeated empty snapshots to advance twice; approved PT-L1 semantics require no repeated increment |

No implementation defect or regression was demonstrated. The relevant PostgreSQL/PT-L1 focused
suite passed `6` tests. The test suite is currently red only because of the two obsolete
assertions described below.

Production readiness recommendation: **NOT READY** for deployment review until the test-only
expectations are separately approved and the exact suite passes again. This is not a claim that
application code is ready for production; it reflects the remaining failing test gate.

## 2. Exact Two Failed Test Names

### Failed Test 1

```text
tests/test_squad_membership_sync.py::test_empty_snapshot_advances_generation_and_reconciles_membership
```

### Failed Test 2

```text
tests/test_squad_membership_sync.py::test_partial_between_complete_snapshots_does_not_advance_generation
```

## 3. Full Failure Evidence

### 3.1 Reproduction command

The following exact suite command was executed through Python 3.14 with pytest 9.1.0:

```text
pytest -vv
tests/test_squad_membership_sync.py
tests/test_squad_auto_sync_service.py
tests/test_squad_auto_sync_migration.py
--tb=long
```

The environment was explicitly configured for:

- `APP_ENV=test`
- `SCHEDULER_ENABLED=false`
- `SQUAD_AUTO_SYNC_ENABLED=false`
- isolated PostgreSQL host `127.0.0.1:55432`
- isolated Redis host `127.0.0.1:56379/15`
- dedicated transfer and injury audit databases

### 3.2 Test 1 assertion failure

Test source:

- `tests/test_squad_membership_sync.py:307-337`

Relevant fixture:

```python
states = FakeStateRepository(generation=2)
```

Relevant assertion:

```python
assert result["generation"] == 3
```

Actual:

```text
assert 2 == 3
```

Full pytest evidence:

```text
tests/test_squad_membership_sync.py:337:
AssertionError: assert 2 == 3
```

The result was `SUCCESS_EMPTY`, but `generation` remained `2`.

### 3.3 Test 2 assertion failure

Test source:

- `tests/test_squad_membership_sync.py:359-400`

Sequence:

1. First complete empty snapshot.
2. Partial snapshot.
3. Second complete empty snapshot identical to the first.

Relevant assertions:

```python
assert first["generation"] == 1
assert partial["outcome"] == "PARTIAL"
assert second["generation"] == 2
```

Actual:

```text
assert 1 == 2
```

Full pytest evidence:

```text
tests/test_squad_membership_sync.py:400:
AssertionError: assert 1 == 2
```

The partial snapshot did not advance; the third snapshot was recognized as duplicate and did not
advance after the first accepted empty snapshot.

### 3.4 Reproducibility

Both failures reproduced in two separate isolated reruns. They are deterministic and not affected
by warnings or infrastructure.

## 4. Root Cause of Each Failure

### 4.1 Test 1 root cause

`FakeStateRepository(generation=2)` creates an existing Team Squad state counter:

- `successful_generation = 2`
- `last_accepted_snapshot_digest = None`
- `snapshot_digest_version = None`

This is the PT-L1 migration/bootstrap state for an existing Team row:

- the counter already exists,
- no historical digest exists,
- the first complete snapshot establishes the digest baseline,
- the existing counter is preserved,
- transfer-evidence omission processing is skipped for bootstrap.

Relevant implementation:

- `app/services/player_sync_service.py:713-741`

Actual branch:

```python
is_bootstrap = previous_digest is None
...
elif is_bootstrap and current_generation > 0:
    generation = current_generation
    advance_generation = False
```

Relevant approved plan:

- `docs/PLAYER_TRANSFER_HANDLING_PT_L1_ROOT_CAUSE_FIX_PLAN.md`
- Section 7.1 existing counter/digest-null bootstrap behavior
- Preserve `successful_generation`
- Set the digest
- Do not interpret bootstrap replay as a second Team A omission

Therefore the test's expected `3` is pre-PT-L1 behavior, not approved behavior.

This is not an implementation defect. The implementation also persists the digest and version
through `record_success()`:

- `app/repositories/team_squad_sync_state_repository.py:82-109`

### 4.2 Test 2 root cause

The test submits:

1. `SUCCESS_EMPTY` with digest E1,
2. `PARTIAL`, no accepted digest change,
3. `SUCCESS_EMPTY` with the same digest E1.

The implementation sequence is:

- first complete empty snapshot: no existing digest; counter increments `0 -> 1`;
- partial snapshot: no success state/digest update;
- repeated empty snapshot: existing digest equals snapshot digest;
- duplicate branch sets no increment.

Relevant implementation:

- `app/services/player_sync_service.py:713-741`
- `app/repositories/team_squad_sync_state_repository.py:82-109`

Relevant approved plan:

- `docs/PLAYER_TRANSFER_HANDLING_PT_L1_ROOT_CAUSE_FIX_PLAN.md`
- Section 7 generation semantics
- Section 8 repeated empty snapshots do not advance

Therefore the test's expected `2` on the repeated empty snapshot is pre-PT-L1 behavior.

## 5. Classification for Each Failure

### 5.1 Test 1 classification

**FINAL CLASSIFICATION: STALE TEST EXPECTATION**

Supporting evidence:

- The approved plan explicitly defines digest-null bootstrap state.
- The implementation preserves an existing counter.
- The implementation sets a digest and disables increment on bootstrap.
- The actual runtime behavior follows the plan.
- The test fixture uses a valid existing-counter/digest-null state.
- No affected membership or evidence code disagrees with the plan.

Not implementation defect:

- The result is `SUCCESS_EMPTY` and the accepted digest is established.
- A first post-migration snapshot should not invent a second omission generation.

Not regression:

- The old expected increment predates the PT-L1 fix.

Not test fixture/mock defect:

- The fixture represents the approved bootstrap state.
- The fixture should be retained and expected values/branches updated.

### 5.2 Test 2 classification

**FINAL CLASSIFICATION: STALE TEST EXPECTATION**

Supporting evidence:

- Repeated identical empty snapshots are explicitly duplicate under PT-L1.
- The approved plan says repeated empty snapshots do not advance the counter.
- The implementation compares the persisted/known digest before increment.
- The partial snapshot is also correctly excluded.

Not implementation defect:

- `first=1`, `partial=no success`, `second=1` follows digest semantics exactly.

Not test fixture/mock defect:

- The sequence is valid.
- The assertion and one of the fake-state branches are old.

Not regression:

- It is an intentional behavior change from the unfixed implementation.

## 6. Comparison with Approved PT-L1 Design

| Approved rule | Test 1 behavior | Test 2 behavior |
|---|---|---|
| Genuine new valid snapshot may advance | Not applicable; bootstrap is not genuine new history | First empty snapshot is genuinely new |
| Identical snapshot must not advance | Bootstrap must establish baseline | Repeated empty remains `1` |
| Player ordering no new identity | Not tested in this test | Not applicable |
| Profile metadata no new identity | Not tested in this test | Not applicable |
| Empty Squad semantics | Existing counter preserved for bootstrap | Repeated empty remains duplicate |
| Failed/incomplete snapshot no advance | Not applicable | Partial has no success/digest update |
| No artificial omission evidence | Bootstrap skips transfer evidence | Duplicate skips transfer evidence |

Existing Team A reappearance, PENDING omission protection, 7-day expiration, and transfer evidence
models remain unchanged.

## 7. Proposed Minimal Changes

No application code change is proposed.
No migration change is proposed.
No test change should be applied without separate approval.

### 7.1 Proposed change for Test 1

Exact test:

```text
tests/test_squad_membership_sync.py::test_empty_snapshot_advances_generation_and_reconciles_membership
```

Recommended test-only patch:

1. Rename the test to describe bootstrap behavior:

```text
test_empty_snapshot_bootstraps_existing_generation_without_increment
```

2. Change:

```python
assert result["generation"] == 3
```

to:

```python
assert result["generation"] == 2
assert states.state.successful_generation == 2
assert states.state.last_accepted_snapshot_digest is not None
assert states.state.snapshot_digest_version == 1
assert states.successes[-1]["advance_generation"] is False
```

3. If preserving the reconciliation assertion, the membership fake may record
`process_transfer_evidence`; assert the bootstrap call receives `False`.

Reason:

- `generation=2` is the preserved existing counter.
- Digest fields prove baseline establishment.
- `advance_generation=False` proves no counter increment.
- `process_transfer_evidence=False` proves no bootstrap artificial omission processing.

This test does not prove that every empty transition from a populated snapshot is distinct.
That behavior should remain covered by a separate first-empty/genuinely-changed test.

### 7.2 Proposed change for Test 2

Exact test:

```text
tests/test_squad_membership_sync.py::test_partial_between_complete_snapshots_does_not_advance_generation
```

Recommended test-only patch:

1. Rename the test to describe duplicate-empty behavior:

```text
test_partial_does_not_interrupt_and_repeated_empty_does_not_advance_generation
```

2. Change:

```python
assert second["generation"] == 2
```

to:

```python
assert second["generation"] == 1
assert membership.generations == [1, 1]
```

3. Add assertions that the second complete call passed:

```python
process_transfer_evidence=False
```

and that no duplicate success increment occurs.

Reason:

- The partial snapshot should not alter digest or counter.
- The repeated empty snapshot is duplicate and should remain at generation `1`.
- It must not create a second omission evidence generation.

## 8. Missing Test Coverage

The current suite has some coverage but missing cases:

### Covered

- partial/failed/identity-error snapshots,
- identity conflict rollback,
- profile-only/ordering duplicate behavior,
- one empty snapshot,
- one repeated complete non-empty snapshot,
- Squad success-state repository,
- migration structure.

### Missing or insufficient

1. Initial fresh snapshot (`counter=0`, digest null) accepted at generation `1`.
2. Existing counter/bootstrap snapshot (`counter>0`, digest null) preserves generation.
3. Repeated empty snapshot at service level.
4. Populated -> empty genuine membership change at service level.
5. Empty -> repeated empty duplicate at service level.
6. Empty -> populated genuine membership change.
7. Duplicate snapshot evidence/no omission PENDING assertion.
8. Concurrent duplicate snapshot in PostgreSQL.
9. Concurrent changed snapshot serialization.
10. Rollback/retry/restart replay.
11. Full A -> B -> C and A -> B -> A lifecycle.

The fake membership service tests can prove call arguments but cannot replace real PostgreSQL
commit/reload and evidence assertions.

## 9. Regression Verification Commands

After the separate test-only approval, run:

### Exact two proposed tests

```powershell
pytest -vv
tests/test_squad_membership_sync.py::test_empty_snapshot_bootstraps_existing_generation_without_increment
tests/test_squad_membership_sync.py::test_partial_does_not_interrupt_and_repeated_empty_does_not_advance_generation
--tb=long
```

The old node names remain valid until test-only changes are approved:

```powershell
pytest -vv
tests/test_squad_membership_sync.py::test_empty_snapshot_advances_generation_and_reconciles_membership
tests/test_squad_membership_sync.py::test_partial_between_complete_snapshots_does_not_advance_generation
--tb=long
```

### Related Squad unit suites

```powershell
pytest -q
tests/test_squad_membership_sync.py
tests/test_squad_auto_sync_service.py
tests/test_squad_auto_sync_migration.py
--tb=short
```

### PT-L1 and transfer PostgreSQL suites

```powershell
pytest -q
tests/test_player_team_transfer_postgresql_runtime.py
tests/test_player_team_transfer_full_service_postgresql.py
tests/test_player_team_transfer_concurrency_postgresql.py
tests/test_squad_membership_sync.py::test_identical_complete_snapshot_does_not_advance_generation
tests/test_squad_membership_sync.py::test_squad_snapshot_digest_is_order_and_profile_independent
--tb=short
```

### Existing Phase 1 regression discovery

Run relevant transfer/evidence tests:

```powershell
pytest -q
tests/test_player_team_transfer_evidence_repository.py
tests/test_player_team_transfer_evidence_migration.py
tests/test_squad_membership_sync.py
tests/test_player_team_transfer_postgresql_runtime.py
tests/test_player_team_transfer_full_service_postgresql.py
tests/test_player_team_transfer_concurrency_postgresql.py
--tb=short
```

### Migration verification

Against the isolated transfer audit database only:

```text
alembic current
alembic downgrade 20261211_match_event_team_fk
inspect team_squad_sync_state snapshot columns absent
alembic upgrade head
inspect both snapshot columns present
alembic current
```

All pytest commands require:

- `APP_ENV=test`
- `SCHEDULER_ENABLED=false`
- `SQUAD_AUTO_SYNC_ENABLED=false`
- exact primary test database URL
- exact isolated transfer audit URL
- exact isolated injury audit URL
- Redis URL `redis://127.0.0.1:56379/15`
- no `TEST_DATABASE_URL`

`isolated_test_guard.py` must remain enabled.

## 10. Production Readiness Recommendation

### NOT READY

This audit found no implementation defect and no regression in the tested PT-L1 behavior.
Both failures are reproducible stale expectations that conflict with the approved design.

However, the requested production-readiness gate is not satisfied because:

- the exact focused suite is currently red,
- the proposed test-only changes have not been approved,
- the proposed assertions have not been applied,
- the revised suite has not been rerun and verified.

Core runtime evidence is positive, including:

- migration cycle,
- real repository duplicate commit/reload,
- real service complete/profile-repeat/empty sequence,
- isolated PostgreSQL transfer/focused suite `6 passed`.

But these positive checks do not by themselves make the repository ready for a deployment review
while the directly relevant suite reports two failures.

The next authorized step is separate owner approval for the test-only assertion/fixture updates
listed above. No application code or test files were modified during this audit.
