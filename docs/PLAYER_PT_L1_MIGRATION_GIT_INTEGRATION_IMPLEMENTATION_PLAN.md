# PT-L1 Migration Git Integration Implementation Plan

**Status:** Separate implementation plan — not authorized for execution
**Design reference:** `PLAYER_PT_L1_MIGRATION_GIT_INTEGRATION_RESOLUTION_DESIGN.md`

## 1. Implementation Objective

Make the existing PT-L1 snapshot identity feature reproducible from a clean
Git checkout without:

- deleting or recreating the existing PT-L1 migration;
- introducing another migration;
- changing the existing PT-L1 `down_revision`;
- modifying already-applied migration behavior;
- losing existing staged, unstaged, or untracked work;
- assuming any target database is at the local Alembic head.

The implementation must integrate the existing verified source/model/repository
changes, the existing PT-L1 migration and parent migration, and the required
tests into a traceable Git change.

## 2. Scope and Exclusions

### In scope

- Existing PT-L1 digest/model/repository/service changes.
- Existing `20261213_pt_l1_snapshot_identity.py`.
- Existing `20261211_match_event_team_fk.py`.
- Required PT-L1 tests and `.gitignore` tracking exceptions.
- Git integration and clean-checkout verification.
- Isolated migration and application verification after approval.

### Explicit exclusions

- No new migration.
- No migration deletion or recreation.
- No arbitrary `down_revision` change.
- No reset, clean, rebase, force-push, or history rewrite.
- No Production access or migration.
- No database schema/data modification outside an approved isolated test
  environment.
- No unrelated Match Event repair work.
- No broader Duplicate/Bootstrap source changes.
- No staging/commit operation before separate approval.

## 3. Prerequisites

Before implementation:

1. User approval of this Implementation Plan.
2. Approval to integrate the existing PT-L1 prerequisite.
3. Current branch, HEAD, status, staged diff, unstaged diff, ignored files, and
   checksums captured.
4. Exact ownership of every core file confirmed.
5. Existing migration file compared with any recovered Git object, if recovery
   becomes possible.
6. Current source graph verified with `python -m alembic heads/history`.
7. Target database metadata established by an authorized read-only procedure.
8. Isolated test database/Redis configuration confirmed.
9. A dedicated temporary worktree or isolated clone available for integration.

No implementation should begin while the current worktree has unresolved
ownership conflicts.

## 4. Exact File-Level Changes

### 4.1 Files to integrate without editing

These current worktree versions are the implementation inputs:

| File | Required change already present |
|---|---|
| `app/models/team_squad_sync_state.py` | Add nullable digest/version columns and positive-version check |
| `app/repositories/team_squad_sync_state_repository.py` | Accept/persist digest/version and conditionally advance generation |
| `app/services/player_sync_service.py` | Canonical digest helper, duplicate/bootstrap classification, and success parameters |
| `alembic/versions/20261213_pt_l1_snapshot_identity.py` | Existing PT-L1 migration; preserve unchanged |
| `alembic/versions/20261211_match_event_team_fk.py` | Existing parent migration; preserve unchanged |
| `tests/test_squad_membership_sync.py` | Digest/unit test support and assertions |
| `tests/test_squad_auto_sync_migration.py` | PT-L1 migration metadata/upgrade test |
| `tests/test_squad_auto_sync_service.py` | Digest/version success-state test support |

The future implementation must compare these files with the current worktree
before copying. It must not overwrite a newer or differently owned version.

### 4.2 Tracking change

`.gitignore` or an equivalent explicit exception must make the required test
files trackable:

- `tests/test_squad_auto_sync_migration.py`
- `tests/test_squad_auto_sync_service.py`

The exact `.gitignore` edit must be minimal and must not unignore unrelated
tests.

### 4.3 Files that must not be deleted or modified

- `alembic/versions/20261213_pt_l1_snapshot_identity.py`
- `alembic/versions/20261211_match_event_team_fk.py`
- Existing staged `.gitignore` changes unrelated to the test exception.
- Existing staged PostgreSQL test files.
- `app/services/player_team_membership_service.py`
- Existing unrelated Match Event, retry-recovery, audit, repair, and
  operational files.

The current two planning documents are deliverables for this phase and are
not application source changes.

## 5. Step-by-Step Implementation Sequence

### Step 1 — Freeze and classify the current state

1. Record current branch and HEAD.
2. Capture `git status --short`, `git diff`, `git diff --cached`, and
   ignored-file state.
3. Record checksums for all core PT-L1 files.
4. Mark unrelated staged/unstaged/untracked files as protected.
5. Confirm no required core file is owned by a separate approved change.

### Step 2 — Establish exact migration provenance

1. Search reachable refs and object history for an exact PT-L1 migration.
2. If a historical Git object exists, compare it byte-for-byte with the current
   untracked migration.
3. If no exact object exists, preserve the current untracked migration as the
   original prerequisite and document that provenance.
4. Do not recreate or rename the migration.

### Step 3 — Create an isolated integration worktree

1. Create a dedicated temporary worktree or isolated clone from the approved
   current HEAD.
2. Do not reset or clean the current worktree.
3. Copy only the core files from Step 4.
4. Preserve current worktree staged/unstaged changes in place.

### Step 4 — Integrate the existing PT-L1 files

1. Copy the existing model/repository/service versions.
2. Copy the existing PT-L1 migration unchanged.
3. Copy the existing parent migration unchanged.
4. Copy the required test versions.
5. Apply the minimal `.gitignore` exception.
6. Review every diff for accidental unrelated changes.

No source logic change is required by this plan if the current worktree files
are complete and verified. Any content discrepancy requires separate review.

### Step 5 — Verify source/migration consistency

1. Confirm model and migration field names/types/nullability match.
2. Confirm model and migration constraint names/expressions match.
3. Confirm service/repository use version `1`.
4. Confirm `down_revision` remains
   `20261211_match_event_team_fk`.
5. Confirm `revision` remains `20261213_pt_l1_snapshot`.
6. Confirm no duplicate migration or revision ID exists.

### Step 6 — Prepare the Git change

1. Stage only the core PT-L1 files and minimal test tracking exception.
2. Inspect the staged diff and staged file list.
3. Verify no unrelated staged change was included.
4. Commit only after explicit approval.

Recommended commit grouping:

- One PT-L1 prerequisite commit containing source/model/repository,
  migrations, required tests, and the minimal tracking exception.

Source and migration must be committed together so no released intermediate
commit leaves the ORM/schema incompatible.

### Step 7 — Verify commit history and clean checkout

1. Verify the commit contains every required file.
2. Verify no required file is missing.
3. Verify the migration parent chain.
4. Create a clean checkout of the resulting commit.
5. Run the verification matrix in Section 8.
6. Confirm no unrelated worktree change was lost.

### Step 8 — Integrate back to the approved main worktree

Use a separate explicit method that preserves the current staged and unstaged
changes. Do not use reset, clean, checkout, or broad revert commands.

The exact integration method must be selected after the isolated worktree
verification and approved separately.

## 6. Migration Handling

### Preserve

- `20261213_pt_l1_snapshot_identity.py`
- Revision `20261213_pt_l1_snapshot`
- Down revision `20261211_match_event_team_fk`
- The two nullable columns and positive-version check

### Do not do

- Do not create a replacement migration.
- Do not change `down_revision`.
- Do not add `IF NOT EXISTS` guards without a separate approved migration
  compatibility design.
- Do not modify an already-applied migration.
- Do not stamp or skip revisions without current authorized target metadata.

### Target sequencing

Before any target apply:

1. Read current Alembic revision and schema metadata.
2. Confirm whether `20261211_match_event_team_fk` is applied.
3. Confirm whether `20261213_pt_l1_snapshot` is applied.
4. Confirm whether the digest columns/check exist.
5. Determine the supported baseline.
6. Apply only through the approved isolated/staging/production sequence.

Production remains `NOT VERIFIED`.

## 7. Git Integration Sequence

Future Git operations must preserve the current worktree:

1. Capture current state.
2. Use an isolated worktree or clone.
3. Copy only approved PT-L1 files.
4. Inspect staged/unstaged diffs.
5. Stage only approved files.
6. Commit in the isolated worktree.
7. Verify clean checkout.
8. Integrate the approved commit using a method that does not overwrite
   existing staged or unstaged work.

No `git reset`, `git clean`, rebase, cherry-pick, merge, force-push, or
history rewrite is authorized by this plan.

If ordinary additive integration is impossible because the current worktree
already contains overlapping changes, stop and obtain a separate approval
for the specific history operation required.

## 8. Verification Matrix

### Migration metadata

| Check | Command/evidence | Acceptance |
|---|---|---|
| Single head | `python -m alembic heads` | Exactly `20261213_pt_l1_snapshot` |
| History | `python -m alembic history --verbose` | PT-L1 follows `20261211_match_event_team_fk` |
| Revision uniqueness | Source graph inspection | No duplicate revision IDs |
| Parent existence | Source graph inspection | Every parent exists |
| Branch/dependency | Migration metadata | `branch_labels=None`, `depends_on=None` |

### Isolated migration upgrade

| Check | Acceptance |
|---|---|
| Clean isolated database upgrade | Reaches `20261213_pt_l1_snapshot` |
| Existing supported baseline upgrade | Adds only the two columns/check |
| Existing positive generation | Generation remains unchanged |
| Existing rows | Digest/version are `NULL` |
| Constraint | Positive version accepted; zero/negative rejected |
| Downgrade | Removes check and columns; preserves generations/memberships/evidence |
| Re-upgrade | Recreates schema; historical digest values are not reconstructed |

### Snapshot identity

| Check | Acceptance |
|---|---|
| Digest persistence | Digest/version persisted in state row |
| Duplicate snapshot | No generation increment |
| Profile-only change | Same digest |
| Player order change | Same digest |
| Distinct membership | Exactly one generation increment |
| Empty snapshot | Canonical empty digest; repeated empty no increment |
| Bootstrap | Existing positive generation preserved; no false omission |
| Transaction rollback | Digest/generation/membership/evidence rollback together |
| Retry | Retryable SQLSTATEs retry; unclassified errors propagate |
| Process restart | Persisted digest survives restart |

### Git and clean checkout

| Check | Acceptance |
|---|---|
| Required files tracked | `git ls-files` contains every core file |
| No required file missing | Clean checkout imports model/service and finds migrations/tests |
| One head | Clean checkout Alembic head remains one |
| No unrelated loss | Protected staged/unstaged/untracked files remain unchanged |
| Diff check | `git diff --check` passes for the approved change |
| Current worktree | Pre-existing changes preserved |

No test or migration command is authorized during this design phase.

## 9. Rollback Strategy

### Application rollback

1. Stop new snapshot processing.
2. Deploy the prior application version.
3. Confirm no process requires digest/version columns.
4. Preserve membership, evidence, and generation rows.

### Schema rollback

Only after application rollback:

1. Verify target revision is `20261213_pt_l1_snapshot`.
2. Downgrade to `20261211_match_event_team_fk`.
3. Confirm the digest/version check and columns are absent.
4. Confirm `successful_generation` remains unchanged.

Downgrade permanently removes accepted digest/version metadata. Re-upgrade
cannot recover those values.

### Git rollback

Use a new revert commit in a separate approved operation. Do not reset,
rebase, clean, or rewrite history.

## 10. Acceptance Criteria

The implementation is acceptable only when:

1. The existing PT-L1 migration is preserved unchanged.
2. No duplicate migration or revision is created.
3. The PT-L1 migration's `down_revision` remains
   `20261211_match_event_team_fk`.
4. The parent migration is tracked and clean-checkout reproducible.
5. Model, migration, service, and repository field names/types match.
6. The source graph has exactly one head:
   `20261213_pt_l1_snapshot`.
7. Required tests are tracked and executable from a clean checkout.
8. Clean isolated database upgrade/downgrade/re-upgrade passes.
9. Digest duplicate/bootstrap/retry/rollback behavior passes.
10. Existing staged, unstaged, and untracked changes remain preserved.
11. No unrelated file is included in the approved change.
12. Production migration state remains `NOT VERIFIED` until separately checked.

## 11. Risks and Mitigations

| Risk | Mitigation |
|---|---|
| Exact migration provenance unknown | Preserve current file; compare any recovered object; document uncertainty |
| Existing migration already applied | Read target revision/schema; never modify or reapply blindly |
| Parent migration may fail on orphan Match Event rows | Verify preconditions before target upgrade |
| Downgrade loses digest metadata | Roll application back first; preserve accepted metadata if required |
| Ignored tests absent from clean checkout | Add minimal `.gitignore` exceptions and verify clean checkout |
| Mixed worktree ownership | Use isolated worktree and protected-file list |
| Source/schema mismatch | Compare model/migration/service/repository before commit |
| Multiple heads | Run Alembic heads/history before and after integration |
| Production status unknown | Keep Production `NOT VERIFIED`; no Production action |

## 12. Approval Checklist

Implementation may start only when the approver confirms:

- [ ] Existing PT-L1 migration is the source of truth.
- [ ] No new migration is authorized.
- [ ] Current `down_revision` remains unchanged.
- [ ] Parent migration is included in the clean-checkout integration.
- [ ] Required test files and minimal `.gitignore` exception are approved.
- [ ] Current staged/unstaged/untracked work is protected.
- [ ] Exact target database metadata procedure is approved.
- [ ] Isolated test environment is verified.
- [ ] Rollback and deployment sequencing are approved.
- [ ] Production remains out of scope.

**Approval gate:** explicit approval of this Implementation Plan is required
before any Git, source, migration, database, or test action.
