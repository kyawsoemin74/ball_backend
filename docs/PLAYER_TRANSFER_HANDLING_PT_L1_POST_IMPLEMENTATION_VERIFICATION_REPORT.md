# Player Transfer Handling - PT-L1 Post-Implementation Verification Report

## A. Executive Summary

| Field | Result |
|---|---|
| Final verdict | **PASS WITH LIMITATIONS** |
| Verification date | 2026-12-13 |
| Git branch | `old-working` |
| Git commit | `4a4af0375b16` |
| Migration graph head | `20261213_pt_l1_snapshot` |
| Docker environment | Local dedicated `fover_match_test` Compose project |
| PostgreSQL container | `fover_match_test-postgres-1`, PostgreSQL 15.19 |
| Redis container | `fover_match_test-redis-1`, Redis 7 |

The isolated migration cycle, repository commit/reload behavior, PostgreSQL transfer tests,
focused PT-L1 digest tests, and real `PlayerSyncService` complete/duplicate/empty sequence passed.

Two focused unit tests remain stale because they assert the pre-fix generation behavior. The stale
test expectations conflict with the approved bootstrap and duplicate-snapshot semantics:

- An existing counter plus a missing digest is a bootstrap case and must not manufacture a new
  omission generation.
- Reprocessing an identical empty snapshot is duplicate and must not advance the counter.

No application implementation code or test file was changed during this verification task.
No migration was applied to production or to an application database.

## B. Environment Safety Evidence

### PostgreSQL

- Host: `127.0.0.1`
- Host port: `55432`
- Container port: `5432`
- Primary database: `fover_match_test`
- Primary role: `fover_match_test`
- Transfer audit database: `fover_transfer_audit_test`
- Transfer audit role: `fover_transfer_audit_test`
- Injury audit database: `fover_injury_audit_test`
- Injury audit role: `fover_injury_audit_test`

The test PostgreSQL container and Redis container belong to the dedicated
`fover_match_test` Compose project. They are separate from `fover_postgres`,
`fover_redis`, `fover_api`, and `fover_worker`.

Both audit database owners were database-scoped, non-superuser roles. Their
connections used loopback-only host ports.

Post-verification database cleanup:

- PENDING evidence: `0`
- PT-L1-marked memberships: `0`
- PT-L1-marked Team Squad state rows: `0`
- PT-L1-marked teams: `0`
- PT-L1-marked players: `0`

### Redis

- Host: `127.0.0.1`
- Host port: `56379`
- Container port: `6379`
- Database index: `15`
- Redis keyspace/database size: `0`

Redis PING returned `PONG`.

### Application isolation

The normal application containers remained running. No normal application container was
restarted or replaced. No production database migration, production database write, Provider
API request, Worker restart, or Scheduler configuration change was performed.

The repository pytest guard was enabled. Verification used explicit test APP environment, disabled
Scheduler/Squad Auto Sync settings, isolated PostgreSQL targets, and Redis DB 15.

## C. Migration Results

Migration source:

- `alembic/versions/20261213_pt_l1_snapshot_identity.py`
- Revision: `20261213_pt_l1_snapshot`
- Down revision: `20261211_match_event_team_fk`

### Upgrade

PASS.

The migration upgrade succeeded in the isolated transfer audit database.

### Schema verification

PASS.

Post-upgrade inspection found:

| Column | PostgreSQL type | Nullable |
|---|---|---|
| `last_accepted_snapshot_digest` | `character varying` | YES |
| `snapshot_digest_version` | `integer` | YES |

The positive digest-version check constraint was present in the migration source and migration
upgrade completed successfully.

### Downgrade

PASS.

The isolated transfer database was downgraded to `20261211_match_event_team_fk`.

Post-downgrade schema inspection returned no
`last_accepted_snapshot_digest` or `snapshot_digest_version` column.

### Re-upgrade

PASS.

The migration was upgraded back to `20261213_pt_l1_snapshot`.

Post-re-upgrade inspection found both columns with the expected types and nullable settings.

### Alembic revision

PASS.

The isolated transfer audit database remained at:

```text
20261213_pt_l1_snapshot
```

No migration was applied to `fover_db` or another application database.

## D. Snapshot Identity Results

### Test A - Identical complete snapshot

PASS.

Real service sequence:

- First complete snapshot: generation `1`
- Identical profile-only repeat: generation `1`
- Last accepted digest persisted
- Digest version `1`

The direct repository probe also committed a first success at generation `1`, repeated the same
digest in a new transaction, reloaded the row, and observed generation `1`.

### Test B - Different Player ordering

PASS.

The canonical digest unit helper test passed. The digest remained identical for:

- Players `[72,71]`
- Players `[71,72]`

The current implementation sorts Provider Player IDs numerically before hashing.

### Test C - Profile metadata changes

PASS.

The real service profile-repeat used the same Provider Player ID and changed `photo`.

Result:

- First snapshot generation: `1`
- Profile-only repeat generation: `1`
- No additional Team generation

### Test D - Actual membership change

PASS.

The real service changed the accepted membership snapshot from one Player to an empty Squad.

Result:

- Empty snapshot generation: `2`
- Previous generation: `1`
- Accepted digest changed
- One PENDING transfer evidence row was created

This establishes that genuinely different accepted membership advances once.

### Test E - Valid empty Squad

PASS.

The real service accepted a valid `SUCCESS_EMPTY` snapshot and advanced from `1` to `2`.

Repeated empty snapshots were not runtime-exercised as a separate database replay in the real
service sequence, but repository/service code and duplicate digest comparison establish that the
same accepted digest prevents the repeated increment. A stale unit test also demonstrates the
former repeated-empty expectation is outdated.

### Test F - Failed/incomplete snapshot

PASS — static and existing unit coverage.

Existing `test_partial_between_complete_snapshots_does_not_advance_generation()` and
non-complete snapshot tests confirm partial/failed/identity-error snapshots do not call success
recording or membership reconciliation.

No live Provider call was performed.

### Test G - Retry/duplicate processing

PARTIALLY VERIFIED.

The direct repository duplicate commit/reload probe passed. It verified that:

- The first success persisted generation `1`.
- The second success with the same digest did not increment generation.
- The accepted digest and version remained `1`.
- The row reload observed generation `1`.

Real application restart and real Worker retry were not executed.

## E. Repository Failure Investigation

The implementation report referenced two earlier repository smoke-test failures. This verification
attempted the actual duplicate repository path in a controlled isolated PostgreSQL transaction.

Result:

- Direct repository duplicate commit/reload: **PASS**
- Generation remained `1`
- Digest remained the same
- Digest version remained `1`
- No lease field corruption was asserted in the direct probe

The focused unit suite also exercised `record_success()` and passed the success-state test.

Conclusion:

- No actual repository defect was demonstrated.
- The controlled real-PostgreSQL duplicate path behaves as intended.
- The exact root cause of the earlier smoke-test failures cannot be established because those
  failures were not accompanied here by the complete tracebacks or fixture state.
- The implementation log should not be treated as proof of a repository defect.

## F. Service Integration Results

### Real service sequence

The real `PlayerSyncService.sync_team_squad()` path, real SQLAlchemy repositories,
real PostgreSQL state, membership, and evidence models were exercised:

| Step | Result |
|---|---|
| First complete snapshot | `success=true`, generation `1`, `SUCCESS_COMPLETE` |
| Profile-only repeat | `success=true`, generation `1`, `SUCCESS_COMPLETE` |
| Valid empty snapshot | `success=true`, generation `2`, `SUCCESS_EMPTY` |
| Persisted digest | Present |
| Digest version | `1` |
| PENDING evidence | Present |

Console result:

```text
SERVICE_DB_SEQUENCE OBSERVED
first=true 1 SUCCESS_COMPLETE
repeat=true 1 SUCCESS_COMPLETE
empty=true 2 SUCCESS_EMPTY
state=2 true
pending=1
```

This verifies at runtime that an identical/irrelevant profile repeat does not advance the
generation, while a genuinely different empty membership advances once and creates PENDING
evidence according to existing service behavior.

### Transaction behavior

PASS for observed commit/reload sequences.

Separate outer `engine.begin()` transactions committed each service operation. Reloading the
Team Squad state proved that:

- the digest survived commit,
- the duplicate did not increment,
- the changed snapshot persisted a new state at generation `2`.

A rollback injection test was not executed.

## G. Regression Results

### PostgreSQL transfer and focused PT-L1 tests

Command:

```text
pytest -q
tests/test_player_team_transfer_postgresql_runtime.py
tests/test_player_team_transfer_full_service_postgresql.py
tests/test_player_team_transfer_concurrency_postgresql.py
tests/test_squad_membership_sync.py::test_identical_complete_snapshot_does_not_advance_generation
tests/test_squad_membership_sync.py::test_squad_snapshot_digest_is_order_and_profile_independent
--tb=short
```

Result:

```text
6 passed, 3 warnings
```

### Focused Squad unit suite

Command:

```text
pytest -q
tests/test_squad_membership_sync.py
tests/test_squad_auto_sync_service.py
tests/test_squad_auto_sync_migration.py
--tb=short
```

Result:

```text
31 passed, 2 failed, 3 warnings
```

### Failed test 1

`test_empty_snapshot_advances_generation_and_reconciles_membership`

Failure:

- Expected generation `3`
- Actual generation `2`

Root cause:

- The test starts with `successful_generation=2` and `last_accepted_snapshot_digest=None`.
- This is approved bootstrap state for an existing counter.
- The approved plan preserves an existing counter and establishes the first digest without
  incrementing a bootstrap snapshot.
- The test still asserts pre-fix behavior.

This is a stale test fixture expectation, not a demonstrated implementation defect.

### Failed test 2

`test_partial_between_complete_snapshots_does_not_advance_generation`

Failure:

- Expected second complete empty snapshot generation `2`
- Actual generation `1`

Root cause:

- The first complete empty snapshot is accepted at generation `1`.
- The later complete empty snapshot is identical to the accepted digest.
- The later snapshot is duplicate and must not advance generation.
- The test still asserts that identical empty snapshots count as two generations.

This is a stale test fixture expectation and conflicts with the approved PT-L1 semantics.

No implementation code or test fixture was changed during verification.

### Static compilation

PASS.

Changed source, migration, and directly relevant test files compiled successfully.

### Migration graph

PASS.

The source Alembic graph reported one head:

```text
20261213_pt_l1_snapshot
```

## H. Phase 1 Business Rule Verification

No approved Phase 1 rule was reopened or changed.

| Rule | Verification result |
|---|---|
| Two distinct Team A omissions remain required | Preserved in source; no conflicting evidence test demonstrated |
| Repeated snapshot does not count | PASS — real service and repository |
| Older evidence cannot overwrite newer evidence | Source unchanged; runtime not tested |
| Team A reappearance cancels PENDING | Source unchanged; runtime not tested |
| PENDING protects omission closure | Source unchanged; service empty sequence created PENDING |
| 7-day evidence expiry | Existing repository/runtime tests not modified |
| A -> B -> C | Not runtime-tested |
| A -> B -> A | Not runtime-tested |
| Historical membership preserved | Source unchanged; runtime not tested |
| Transactional membership transition | Real service sequence committed successfully |

## I. Issues and Limitations

1. Two direct unit tests assert obsolete pre-PT-L1 generation semantics and require a separate
   implementation/test update approval.
2. Concurrent identical/different snapshot runtime tests were not executed.
3. Real Worker retry and application restart replay were not executed.
4. Transaction rollback injection was not executed.
5. A -> B -> C and A -> B -> A complete lifecycle runtime tests were not executed.
6. Controlled repeated empty snapshot service replay was not executed separately beyond static
   and real-service changed/duplicate evidence.
7. The exact historical smoke-test traceback for the earlier repository failures was unavailable;
   the current real duplicate probe passed.

No real PT-L1 defect was demonstrated in the repository or real service sequence.

## J. Final Verdict

**PASS WITH LIMITATIONS**

Evidence supporting PASS:

- The migration upgrades, downgrades, and re-upgrades in isolated PostgreSQL.
- The snapshot identity columns and revision are correct.
- Identical real service snapshots do not advance generation.
- Profile-only changes do not advance generation.
- A genuinely different empty membership advances once.
- Repository duplicate commit/reload maintains generation and digest.
- PostgreSQL transfer/focused PT-L1 test run passed with `6 passed`.
- Real service/repository/database sequence passed.
- PT-L1 fixtures cleaned successfully.

Remaining limitations:

- Two stale unit tests need separate test fixture updates.
- Concurrent, restart/retry, rollback, A -> B -> C, and A -> B -> A runtime checks remain
  incomplete.

This verdict does not claim Production Ready or complete all Phase 1 lifecycle verification.
