# Player Transfer Handling - PT-L1 Implementation Report

## 1. Executive Summary

This report documents the implementation of the approved PT-L1 fix described in
`docs/PLAYER_TRANSFER_HANDLING_PT_L1_ROOT_CAUSE_FIX_PLAN.md`.

The implementation adds persisted canonical Squad snapshot identity, duplicate snapshot detection,
and conditional generation advancement. It does not implement PT-L2, PT-L3, or PT-L4.

Implementation status:

- Snapshot digest: IMPLEMENTED
- Generation idempotency: IMPLEMENTED
- Empty Squad digest: IMPLEMENTED
- Bootstrap behavior: IMPLEMENTED
- Migration: CREATED, NOT APPLIED
- Unit/PostgreSQL tests: RUNTIME VERIFICATION INCOMPLETE

No production database, production Docker container, live Provider endpoint, Scheduler,
Worker configuration, migration application, or production record was changed.

## 2. Approved Fix Plan Reference

Authoritative implementation plan:

- `docs/PLAYER_TRANSFER_HANDLING_PT_L1_ROOT_CAUSE_FIX_PLAN.md`

Related reviewed evidence:

- `docs/PLAYER_TRANSFER_HANDLING_AUDIT_FINDINGS_REVIEW.md`
- `docs/PLAYER_TRANSFER_HANDLING_CODE_LOGIC_VERIFICATION.md`
- `docs/PLAYER_TRANSFER_HANDLING_IMPLEMENTATION_PLAN.md`
- `docs/PLAYER_TRANSFER_HANDLING_IMPLEMENTATION_REPORT.md`

## 3. Root Cause Addressed

Before the fix, every complete or empty snapshot used:

```text
generation = successful_generation + 1
```

and `record_success()` unconditionally incremented `successful_generation`.

The fix persists a canonical membership digest and digest version and compares it with the accepted
Team snapshot state before selecting a generation.

## 4. Implemented Snapshot Identity Strategy

The implementation uses a canonical membership-set SHA-256 digest.

Canonical input:

- fixed digest version `1`,
- Team Provider ID,
- sorted unique Provider Player IDs.

Implementation:

- `PlayerSyncService.build_squad_snapshot_digest()`:
  `app/services/player_sync_service.py:83-108`

Canonical behavior:

- Player array order does not affect the digest.
- Provider Player profile fields do not affect the digest.
- Repeated identical membership sets produce the same digest.
- Empty Squads use the same canonical representation with an empty Player ID list.

The digest is a lower-case hexadecimal SHA-256 string. HTTP status, retry count, page count,
retry-after, response time, and Provider request metadata are excluded.

## 5. Canonicalization and Digest Rules

Provider Player IDs are:

- read from normalized Player provider IDs,
- converted to strings,
- stripped,
- deduplicated,
- sorted numerically,
- encoded in a JSON canonical object.

The canonical object includes:

```json
{
  "digest_version": 1,
  "provider_player_ids": ["71", "72"],
  "team_provider_id": "700"
}
```

The JSON object is serialized with sorted keys and compact separators before SHA-256 hashing.

## 6. Generation Advancement Behavior

Generation selection occurs inside the existing `begin_nested()` transaction after acquiring the
Team Squad state with `get_or_create_for_update()`:

- `app/services/player_sync_service.py:713-741`
- `app/repositories/team_squad_sync_state_repository.py:24-38`

Cases:

### First complete snapshot

- A state row with no digest and `successful_generation = 0` increments to generation 1.
- The digest and version 1 are persisted with success state.

### Existing state without historical digest

- An existing counter greater than zero establishes the digest.
- The counter is preserved.
- Transfer evidence omission processing is skipped for bootstrap.
- This prevents migration/bootstrap replay from manufacturing an omission generation.

### Identical repeated snapshot

- No generation increment occurs.
- Transfer evidence omission/Team B processing is skipped.
- Team A reappearance PENDING cancellation is preserved.
- Membership rows for present Players are still reconciled without transfer evidence generation
  processing.
- Ordinary omission closure is skipped.

### Genuine different membership

- The counter increments exactly once.
- The new digest is persisted.
- Existing membership and transfer evidence reconciliation runs with the new generation.

### Invalid, partial, or failed snapshot

- No membership reconciliation.
- No digest update.
- No generation increment.

## 7. Empty Squad Behavior

Valid `SUCCESS_EMPTY` snapshots canonicalize with an empty Provider Player ID list.

Repeated valid empty snapshots:

- do not increment `successful_generation`,
- do not create repeated omission evidence,
- do not run ordinary omission closure.

A transition from a non-empty accepted digest to an empty digest is treated as a distinct
membership snapshot and advances the generation once.

Invalid, malformed, partial, or mismatched empty/missing responses remain rejected and do not
reach digest or generation logic.

## 8. Transaction and Concurrency Implementation

The implementation preserves the existing outer transaction and nested savepoint ownership.

Team state locking:

- `get_or_create_for_update()` uses PostgreSQL `SELECT FOR UPDATE`.
- Digest comparison, generation selection, membership reconciliation, digest persistence, and
  success-state update remain in the same nested transaction.
- Concurrent identical snapshots serialize on the Team state row and do not increment twice.
- Concurrent different memberships serialize and produce one accepted transition per Team state
  lock.

The implementation rechecks duplicate digest in `record_success()` before incrementing:

- `app/repositories/team_squad_sync_state_repository.py:82-109`

Existing Team-level resource locks and Squad claim validation remain unchanged.

No `resource_lock.py` change was made.

## 9. Database and Migration Changes

Model changes:

- `app/models/team_squad_sync_state.py`
- Added `last_accepted_snapshot_digest String(64), nullable`
- Added `snapshot_digest_version Integer, nullable`
- Added positive digest-version check constraint.

Migration:

- `alembic/versions/20261213_pt_l1_snapshot_identity.py`
- Revision: `20261213_pt_l1_snapshot`
- Down revision: `20261211_match_event_team_fk`
- Adds digest and version columns.
- Adds a positive-version check constraint.
- Downgrade drops the constraint and both columns.

No migration was applied.

Existing `successful_generation` values are not reset or rewritten.

## 10. Changed Files Inventory

### Application source

- `app/models/team_squad_sync_state.py`
- `app/repositories/team_squad_sync_state_repository.py`
- `app/services/player_sync_service.py`
- `app/services/player_team_membership_service.py`

### Migration

- `alembic/versions/20261213_pt_l1_snapshot_identity.py`

### Tests

- `tests/test_squad_membership_sync.py`
- `tests/test_squad_auto_sync_service.py`
- `tests/test_squad_auto_sync_migration.py`

No unrelated application module was intentionally changed.

Existing unrelated dirty working-tree files were preserved.

## 11. Test Cases Added or Modified

Tests and/or assertions added for:

- identical complete snapshot no generation increment,
- profile-only snapshot changes producing the same digest,
- Player order independence,
- migration upgrade/downgrade column and parent behavior,
- fake Squad state support for persisted digest fields.

Existing tests continue to cover:

- partial/failed snapshot no generation,
- valid empty snapshot,
- identity conflict rollback,
- Squad Auto Sync success state.

No real PostgreSQL, Redis, Provider, Worker, or Scheduler test was executed.

## 12. Test Execution Results

| Exact command | Result | Environment/output |
|---|---|---|
| `.\\.venv\\Scripts\\python.exe -m compileall -q app tests/test_squad_membership_sync.py tests/test_squad_auto_sync_service.py tests/test_squad_auto_sync_migration.py alembic/versions/20261213_pt_l1_snapshot_identity.py` | PASS | Changed Python files compiled successfully |
| `.\\.venv\\Scripts\\python.exe -m alembic heads` | PASS | One head: `20261213_pt_l1_snapshot` |
| `.\\.venv\\Scripts\\python.exe -c "...build_squad_snapshot_digest..."` | PASS | `PT_L1_DIGEST_ORDER_PROFILE_PASS` |
| `.\\.venv\\Scripts\\python.exe -m pytest -q tests/test_squad_membership_sync.py tests/test_squad_auto_sync_service.py tests/test_squad_auto_sync_migration.py` | NOT EXECUTED | Blocked before collection: `APP_ENV` was not explicitly test |
| Same targeted pytest command with `APP_ENV=test` | NOT EXECUTED | Guard blocked: `INJURY_AUD02_TEST_DATABASE_URL` was not explicitly configured |
| PostgreSQL transfer integration tests | NOT EXECUTED | Positive isolated test database, Redis, container identity, and ports unavailable |

Unit tests were not reported as passed. They exist and were compiled but could not be executed
under the repository's isolated environment guard.

## 13. Migration Graph Verification

Alembic reports the PT-L1 migration as the sole head:

```text
20261213_pt_l1_snapshot (head)
```

Down revision is the current prior head:

```text
20261211_match_event_team_fk
```

The migration graph was inspected and a new head was verified. The migration was not applied.

## 14. Regression Results

Static regression review confirms:

- Admin manual Squad Sync still calls `sync_team_squad()`.
- Squad Auto Sync still calls `sync_team_squad()` and owns the outer commit.
- Existing complete/partial/failed validation remains ahead of digest logic.
- Existing `record_success()` call is the only production success advancement path found.
- Membership and evidence reconciliation remains in the existing service/repository flow.
- PENDING/CONFIRMED database constraints are unchanged.
- `resource_lock.py` is unchanged.

Runtime regression success is not claimed because the guarded test suite was not executed.

## 15. Remaining Blockers

- `INJURY_AUD02_TEST_DATABASE_URL` unavailable/configuration blocked.
- `TRANSFER_AUDIT_TEST_DATABASE_URL` unavailable/configuration blocked.
- `DATABASE_URL`, Redis DB 15, and isolated container identity unavailable.
- PostgreSQL concurrency, rollback, retry, restart, and migration runtime tests remain unexecuted.

## 16. Known Limitations

- Canonical payload digest establishes identical membership and different membership identity;
  it does not establish Provider snapshot chronology.
- No Provider snapshot ID or trustworthy Provider timestamp/sequence was found.
- Bootstrap uses the first post-deployment snapshot without backfilling historical digest identity.
- The implementation does not fix omitted-Player advisory-lock coverage.
- The implementation does not redesign stale Provider response ordering.

These limitations are preserved from the approved fix plan.

## 17. Deployment Requirements

Deployment requires separate approval and:

1. migration upgrade,
2. application deployment,
3. isolated verification,
4. bootstrap monitoring,
5. no migration or application action against production without authorization.

No deployment was performed.

## 18. Rollback Strategy

Application rollback restores the prior implementation behavior.

Migration rollback:

1. drops the digest-version check constraint,
2. drops `snapshot_digest_version`,
3. drops `last_accepted_snapshot_digest`,
4. preserves `successful_generation`,
5. preserves Transfer Evidence and Membership rows.

No migration downgrade was executed.

## 19. Final Implementation Verdict

**IMPLEMENTED — RUNTIME VERIFICATION INCOMPLETE**

The approved PT-L1 source implementation and migration are present. Compilation and migration
head verification pass. Required guarded unit and PostgreSQL runtime verification could not execute
because the positive isolated test environment is unavailable.
