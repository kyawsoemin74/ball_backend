# PT-L1 Migration Git Integration Resolution Design

**Audit date:** 2026-12-14
**Mode:** Read-only design
**Design verdict:** **DESIGN COMPLETE WITH BLOCKERS**

## 1. Executive Summary

The verified PT-L1 snapshot identity feature requires durable canonical snapshot
identity. The current worktree contains the required model, repository, and
service changes, plus an existing untracked migration:
`alembic/versions/20261213_pt_l1_snapshot_identity.py`.

The current committed baseline (`old-working`, `HEAD=4a4af03`) does not contain
the digest/model/service changes or the PT-L1 migration. The current
worktree's Alembic source graph is valid and reports one head:
`20261213_pt_l1_snapshot`. The PT-L1 migration has a linear parent:
`20261211_match_event_team_fk`, which is itself untracked and absent from the
committed baseline.

The safest design is to preserve the existing PT-L1 migration unchanged,
preserve its existing `down_revision`, and integrate the required existing
source/model/repository/migration/test files into a future Git change. Do not
create a duplicate migration. Do not change `down_revision` merely to remove
the Match Event ordering dependency. A future change must also make the
ignored PT-L1 tests trackable.

This design does not authorize implementation. Exact Git authorship and
chronology remain unverified, and Production migration state remains
`NOT VERIFIED`.

## 2. Verified Root Cause

The current Git baseline lacks the earlier PT-L1 snapshot identity prerequisite,
while the later working tree contains it:

1. `TeamSquadSyncState` is missing digest/version fields at `HEAD`.
2. `TeamSquadSyncStateRepository.record_success()` at `HEAD` only increments
   `successful_generation`.
3. `PlayerSyncService.sync_team_squad()` at `HEAD` derives a generation from
   the current counter without durable snapshot identity.
4. The current worktree adds:
   - `last_accepted_snapshot_digest`
   - `snapshot_digest_version`
   - canonical digest generation and duplicate classification
   - digest/version persistence
5. The current worktree adds the PT-L1 migration that creates those database
   objects.

The earlier PT-L1 plan explicitly required persistent digest/version state and
a migration. Its implementation report says the migration was created. Later
PT-L1 and Duplicate/Bootstrap plans assumed that migration already existed and
prohibited adding another migration. The current Git baseline therefore does
not reproduce the prerequisite that those plans assume.

The root cause is Git integration/provenance, not a need for a second
migration:

- The required source/model/repository changes are modified but not committed.
- The existing migration files are untracked.
- The current commit does not contain the migration or the source changes.
- The ignored test files are not reproducible from a clean checkout.
- No reachable Git ref inspected contains an equivalent migration or digest
  implementation.

The exact author, original commit, and original timestamp cannot be proven
because the migration files have no Git history and the current source changes
are uncommitted.

## 3. Current Repository and Git State

### 3.1 Branch and HEAD

- Branch: `old-working`
- HEAD: `4a4af0375b16775e2c605142800a439cb5a4afa8`
- Commit subject: `auto sync`

### 3.2 Relevant worktree state

The worktree already contains staged, unstaged, and untracked changes.
Relevant PT-L1 files are:

| File | Current Git state | PT-L1 role |
|---|---|---|
| `app/models/team_squad_sync_state.py` | Modified, unstaged | Digest/version model columns and check |
| `app/repositories/team_squad_sync_state_repository.py` | Modified, unstaged | Persist and compare digest/version |
| `app/services/player_sync_service.py` | Modified, unstaged | Canonical digest, duplicate classification, success parameters |
| `tests/test_squad_membership_sync.py` | Modified, unstaged | Digest/unit regression coverage |
| `alembic/versions/20261213_pt_l1_snapshot_identity.py` | Untracked | Existing PT-L1 migration |
| `alembic/versions/20261211_match_event_team_fk.py` | Untracked | Existing linear parent migration |

The following test files exist in the worktree but are ignored by `.gitignore`
and are not tracked:

- `tests/test_squad_auto_sync_migration.py`
- `tests/test_squad_auto_sync_service.py`

The current staged state includes `.gitignore` and two PostgreSQL test files.
Those staged changes are pre-existing and unrelated to the digest migration
integration. They must not be reset, unstaged, overwritten, or folded into
this work without separate ownership review.

The current worktree also contains many unrelated modified/untracked files.
No untracked file should be assumed to belong to this task.

### 3.3 Git history search

No equivalent PT-L1 digest fields, migration revision, or migration file was
found in the reachable local or remote refs inspected. The current migration
files have no Git history. This establishes absence from reachable refs, not
proof that no unreachable historical object exists.

## 4. Migration Inventory

### 4.1 Existing PT-L1 migration

`alembic/versions/20261213_pt_l1_snapshot_identity.py`

- Revision: `20261213_pt_l1_snapshot`
- Down revision: `20261211_match_event_team_fk`
- `branch_labels`: `None`
- `depends_on`: `None`
- Upgrade:
  - add nullable `last_accepted_snapshot_digest VARCHAR(64)`
  - add nullable `snapshot_digest_version INTEGER`
  - add
    `ck_team_squad_sync_state_digest_version`:
    `snapshot_digest_version IS NULL OR snapshot_digest_version > 0`
- Downgrade:
  - drop the check constraint
  - drop `snapshot_digest_version`
  - drop `last_accepted_snapshot_digest`

The migration has no default, backfill, index, table, or unique constraint.
Existing rows receive `NULL` digest/version values. The migration is not
idempotent with `IF NOT EXISTS` guards; normal Alembic revision tracking is
the replay protection.

### 4.2 Parent migration

`alembic/versions/20261211_match_event_team_fk.py`

- Revision: `20261211_match_event_team_fk`
- Down revision: `20261202_squad_auto_sync`
- `branch_labels`: `None`
- `depends_on`: `None`
- Upgrade creates a Match Event Team foreign key and index after checking:
  - no existing Team FK
  - no orphan Team references
  - no Team IDs outside the owning match
- Downgrade removes the foreign key and index when present.

This migration is unrelated to PT-L1 DDL. It is a linear source-history
dependency because the PT-L1 migration uses it as `down_revision`.

### 4.3 Source graph

The current source graph contains 78 revisions and has one current head:

```text
20261213_pt_l1_snapshot (head)
  <- 20261211_match_event_team_fk
  <- 20261202_squad_auto_sync
  <- 20261127_transfer_evidence
  <- 20261127_team_squad_membership
```

`python -m alembic heads` reports exactly:

```text
20261213_pt_l1_snapshot (head)
```

The current source graph is structurally valid. This proves the source graph,
not that every target database has applied the same history.

## 5. Application Dependency and Digest Lifecycle

### 5.1 Digest generation

`app/services/player_sync_service.py`:

- `build_squad_snapshot_digest()` canonicalizes:
  - digest format version `1`
  - Provider Team ID
  - sorted unique Provider Player IDs
- Profile fields, Provider array order, HTTP metadata, timestamps, and retry
  count are excluded.
- The canonical JSON is SHA-256 hashed to a lower-case 64-character digest.

### 5.2 Duplicate classification and persistence

`PlayerSyncService.sync_team_squad()`:

1. Validates a complete or empty snapshot.
2. Builds the canonical digest.
3. Opens a nested transaction.
4. Calls `get_or_create_for_update()` for the Team sync-state row.
5. Reads prior digest/version.
6. Classifies:
   - same digest + version `1`: duplicate
   - prior digest `NULL` with positive existing generation: bootstrap
   - otherwise: distinct snapshot
7. Calls membership reconciliation with `advance_omission_evidence` set only
   for a genuinely advancing snapshot.
8. Calls `record_success()` with digest/version and generation advancement
   information.

`TeamSquadSyncStateRepository.record_success()`:

- Rechecks digest/version under the locked state row.
- Increments `successful_generation` only when advancement is required.
- Persists digest/version and success state.

### 5.3 Transaction, retry, and restart behavior

The complete snapshot savepoint contains:

- state row lock
- digest classification
- membership reconciliation
- digest/version persistence
- success-state update

The outer caller owns the transaction and commit. The admin endpoint and
Squad Auto Sync both commit after `sync_team_squad()`. A rollback releases
the state row lock and leaves no partial accepted digest/generation.

The service retries `40P01` and `40001` up to three attempts with bounded
jitter. The retry is a full nested savepoint attempt, so a failed attempt
does not persist the digest or generation.

Process restart behavior depends on the durable digest/version columns.
The current in-memory or membership-only state cannot reconstruct the exact
last accepted roster identity reliably.

### 5.4 Required source files

Core digest feature files:

- `app/services/player_sync_service.py`
- `app/models/team_squad_sync_state.py`
- `app/repositories/team_squad_sync_state_repository.py`

Required migration files:

- `alembic/versions/20261213_pt_l1_snapshot_identity.py`
- `alembic/versions/20261211_match_event_team_fk.py`

Required test files:

- `tests/test_squad_membership_sync.py`
- `tests/test_squad_auto_sync_migration.py`
- `tests/test_squad_auto_sync_service.py`

The current broader PT-L1 membership/concurrency work is not required to
create the digest columns. `app/services/player_team_membership_service.py`
and the PostgreSQL transfer test files must remain outside this migration
integration unless separately approved.

## 6. Clean-Checkout Reproducibility

### 6.1 Current HEAD

A clean checkout of `4a4af03` cannot reproduce the PT-L1 digest feature:

- `TeamSquadSyncState` has no digest/version fields.
- `TeamSquadSyncStateRepository.record_success()` has no digest parameters.
- `PlayerSyncService` has no digest helper or duplicate classification.
- `20261213_pt_l1_snapshot_identity.py` is absent.
- `20261211_match_event_team_fk.py` is absent.
- `tests/test_squad_auto_sync_migration.py` is absent and ignored.
- `tests/test_squad_auto_sync_service.py` is absent and ignored.

The current HEAD can import and run the baseline application, but it cannot
build the approved PT-L1 snapshot identity behavior.

### 6.2 Achievable future state

Clean-checkout reproducibility is achievable by integrating the existing
verified files, without a new migration:

1. Track the existing PT-L1 source/model/repository changes.
2. Track the existing PT-L1 migration unchanged.
3. Track the existing parent migration unchanged.
4. Make the required PT-L1 tests trackable by correcting `.gitignore` or
   adding explicit exceptions.
5. Verify a clean checkout with the current Alembic graph and targeted tests.

No source or migration change is authorized by this design.

## 7. Resolution Options

### Option 1 — Preserve and integrate the existing migration

**Technical correctness:** Best fit. It preserves the existing schema objects
and the already-developed digest lifecycle.

**Git history:** No historical Git object is available in reachable refs.
The current untracked file becomes the source of the future tracked migration.
The provenance must be documented honestly.

**Alembic:** The current `down_revision` remains valid and the source graph
has one head.

**Clean checkout:** Achievable once source/model/repository/migration/tests
are tracked.

**Deployment:** No new migration is required. Existing target databases must
be checked before applying or skipping the revision.

**Rollback:** App rollback must precede schema downgrade. Downgrade loses
digest metadata.

**New migration:** No.

### Option 2 — Recover the migration from a Git branch or commit

**Technical correctness:** Could preserve original authorship if an exact
Git object were found.

**Git history:** No equivalent object was found in reachable refs.

**Alembic:** No effect if the exact file is recovered.

**Clean checkout:** Achievable.

**Deployment:** Lower provenance uncertainty if exact recovery succeeds.

**Rollback:** Same migration safety constraints.

**New migration:** No.

**Verdict:** Not currently possible from verified refs.

### Option 3 — Recreate an equivalent migration

**Technical correctness:** Could reproduce the schema, but would create a
second migration object or a replacement identity.

**Git history:** Loses the existing migration provenance and risks duplicate
revision IDs or an extra migration.

**Alembic:** Could create multiple heads or a duplicate schema operation.

**Clean checkout:** Technically possible, but not acceptable under the
mandatory rules.

**Deployment:** High risk for databases that have already applied the existing
revision.

**Rollback:** Ambiguous.

**New migration:** Yes, prohibited.

**Verdict:** Reject.

### Option 4 — Change the PT-L1 `down_revision`

**Technical correctness:** Could remove the linear Match Event parent, but
it does not remove the parent migration from the repository graph.

**Git history:** Editing an existing migration revision reference is a
history/schema compatibility decision.

**Alembic:** A bare parent change can create another head or break existing
revision tracking.

**Clean checkout:** Not proven safe.

**Deployment:** High risk for databases already at the existing PT-L1
revision.

**Rollback:** Incompatible with existing Alembic version rows.

**New migration:** Not required, but the change is unjustified.

**Verdict:** Reject without an approved graph-resolution plan.

## 8. Recommended Architecture and Migration Strategy

Recommend **Option 1: preserve and integrate the existing PT-L1 migration**
as the original prerequisite.

The existing migration is technically consistent with the model and repository:

- Model and migration define the same two columns.
- Model and migration define the same positive-version check.
- Service/repository use the same field names and version `1`.
- The migration has no extra table/index/schema object.

The recommended strategy:

1. Preserve `20261213_pt_l1_snapshot_identity.py` unchanged.
2. Preserve `revision=20261213_pt_l1_snapshot`.
3. Preserve `down_revision=20261211_match_event_team_fk`.
4. Preserve `20261211_match_event_team_fk.py` unchanged.
5. Integrate the existing model/service/repository changes as one logically
   grouped PT-L1 prerequisite change.
6. Track the required PT-L1 tests and make ignored test files reproducible.
7. Do not create a second migration.
8. Do not stamp, skip, or alter an already-applied revision without current
   authorized target metadata.

If exact Git recovery becomes possible before implementation, recover the
exact file and compare it byte-for-byte to the current untracked file. If the
files differ, do not overwrite either without separate approval.

## 9. Git Integration Design

### 9.1 Ownership boundaries

Core integration files:

- `app/models/team_squad_sync_state.py`
- `app/repositories/team_squad_sync_state_repository.py`
- `app/services/player_sync_service.py`
- `alembic/versions/20261213_pt_l1_snapshot_identity.py`
- `alembic/versions/20261211_match_event_team_fk.py`
- `tests/test_squad_membership_sync.py`
- `tests/test_squad_auto_sync_migration.py`
- `tests/test_squad_auto_sync_service.py`

The future integration must not include unrelated staged test files,
Match Event repair changes, retry-recovery files, unrelated audit documents,
or the broader duplicate-membership source changes unless separately
approved.

### 9.2 Safe future sequence

The future implementation sequence should:

1. Capture current branch, HEAD, `git status`, staged diff, unstaged diff,
   ignored file list, and file checksums.
2. Create a dedicated temporary worktree or isolated clone from the current
   HEAD. Do not reset or clean the current worktree.
3. Copy only the verified core PT-L1 files into that isolated worktree.
4. Reconcile `.gitignore` or add explicit test exceptions only for the
   required PT-L1 test files.
5. Verify model/migration/source consistency and Alembic head metadata.
6. Prepare a logically grouped commit or commits in the isolated worktree.
7. Verify `git diff`, `git status`, commit history, and clean checkout.
8. Apply the approved result back to the main worktree using a separate,
   explicit integration method that preserves pre-existing staged and
   unstaged changes.

No staging, committing, reset, clean, rebase, cherry-pick, merge, or
force-push is authorized by this design.

### 9.3 Commit grouping

Recommended future grouping:

- One PT-L1 prerequisite commit containing:
  - model/repository/service changes
  - existing PT-L1 migration
  - existing parent migration
  - required PT-L1 tests and `.gitignore` exception

The source and migration should be committed together so no intermediate
commit leaves the model/service incompatible with the schema. If separate
commits are required, the first commit must remain internally consistent and
must not be released as a standalone application version.

## 10. Alembic Safety Design

### 10.1 Required metadata checks

Before any future apply:

- `python -m alembic heads` must return one head:
  `20261213_pt_l1_snapshot`
- `python -m alembic history` must show the PT-L1 migration after
  `20261211_match_event_team_fk`
- Revision IDs must be unique.
- Every `down_revision` must exist.
- `branch_labels` and `depends_on` must remain `None` unless separately
  approved.

### 10.2 Supported baseline and deployment sequence

The supported baseline must be established from authorized target metadata:

1. Verify current target revision and schema.
2. Confirm whether `20261211_match_event_team_fk` is already applied.
3. Confirm whether `20261213_pt_l1_snapshot` is already applied.
4. Confirm whether the target database has the two columns/check.
5. Do not infer target state from source files or historical reports.

The current source ordering is:

```text
20261202_squad_auto_sync
  -> 20261211_match_event_team_fk
  -> 20261213_pt_l1_snapshot
```

If a target is at `20261202_squad_auto_sync`, the Match Event migration runs
before PT-L1. Its orphan/mismatch preconditions must be checked first.

### 10.3 Upgrade and existing data

- Existing `team_squad_sync_state` rows remain present.
- Existing generation counters remain unchanged.
- Existing digest/version values are `NULL`.
- First complete snapshot establishes digest/version while preserving a
  positive existing generation.
- No historical digest backfill is possible.

### 10.4 Downgrade

Downgrade must occur only after application rollback:

1. Roll the application back to code that does not require digest columns.
2. Verify no active process still writes digest/version.
3. Downgrade PT-L1 to `20261211_match_event_team_fk`.
4. Confirm the check and two columns are absent.
5. Preserve `successful_generation` and membership/evidence rows.

Downgrade permanently loses accepted digest/version metadata. Re-upgrade
cannot reconstruct it.

### 10.5 Environment distinction

| Environment | Current evidence |
|---|---|
| Current local source graph | Verified: one head, `20261213_pt_l1_snapshot` |
| Local database migration state | Not queried in this design |
| Isolated test database | Prior report recorded PT-L1 revision; current state was not independently rechecked |
| Staging | Not available or verified |
| Production | `NOT VERIFIED` |

No Production connection or migration is authorized.

## 11. Risks and Trade-offs

1. **Exact provenance unverified.** The migration file is untracked and no
   exact historical Git object was found.
2. **Clean checkout currently broken.** Current HEAD lacks PT-L1 source,
   migration, parent migration, and ignored tests.
3. **Parent migration coupling.** A database at `20261202_squad_auto_sync`
   encounters the unrelated Match Event migration before PT-L1.
4. **Already-applied migration risk.** Modifying an existing migration after
   application can invalidate target history.
5. **Ignored tests.** Existing test files are not reproducible from a clean
   checkout.
6. **Mixed worktree ownership.** Staged and unstaged changes are interleaved
   with unrelated work.
7. **Downgrade data loss.** Digest/version metadata is permanently removed.
8. **Historical environment conflicts.** Prior reports recorded revisions
   `20261202`, `20261211`, and `20261213` at different times.
9. **No current database verification.** Source graph validity is not a
   target database deployment guarantee.

## 12. Unverified Facts

- Exact authorship, original commit, and original timestamp of the migration.
- Whether an unreachable Git object contains the exact migration.
- Current isolated test database revision and schema.
- Current staging migration state.
- Current Production migration state.
- Whether any target database already applied `20261213_pt_l1_snapshot`.
- Whether any target database already has the columns/check without the
  Alembic revision row.
- Whether the current ignored test files are byte-for-byte the approved
  PT-L1 test versions.

These facts must remain `NOT VERIFIED` until authorized read-only evidence is
available.

## 13. Design Verdict

**DESIGN COMPLETE WITH BLOCKERS**

The recommended resolution is technically supported:

- Preserve the existing PT-L1 migration unchanged.
- Preserve its current `down_revision`.
- Integrate the existing source/model/repository changes.
- Track the parent migration and required tests.
- Create no new migration.

Implementation remains blocked by:

- exact Git provenance/chronology;
- current target database migration metadata;
- clean-checkout verification after integration;
- explicit approval of the separate Implementation Plan.

No source code, migration, database, test, or Git state was changed by this
design.
