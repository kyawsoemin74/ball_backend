# Alembic Migration Git Integration Report

**Integration date:** 2026-12-14
**Mode:** Git integration and read-only verification
**Final verdict:** **SUCCESS — GIT INTEGRATION COMPLETE**

## 1. Initial Git State

Initial state:

- Branch: `old-working`
- HEAD: `4a4af0375b16775e2c605142800a439cb5a4afa8`
- Existing staged, unstaged, and untracked changes were present.
- Existing staged changes included `.gitignore` and two PostgreSQL test files.
- Existing unstaged source/document changes were present.
- The two PT-L1 migration files were untracked.

The initial migration files were:

- `alembic/versions/20261211_match_event_team_fk.py`
- `alembic/versions/20261213_pt_l1_snapshot_identity.py`

Neither migration file was present in:

- current `HEAD`;
- the index;
- any reachable Git ref inspected;
- any Git object inspected by `git rev-list --all --objects`.

No unrelated file was included in the migration commit.

## 2. Migration File Verification

### Match Event parent migration

`alembic/versions/20261211_match_event_team_fk.py`

- Revision: `20261211_match_event_team_fk`
- Down revision: `20261202_squad_auto_sync`
- `branch_labels`: `None`
- `depends_on`: `None`
- Upgrade:
  - inspect existing Team foreign keys;
  - reject an existing Team foreign key;
  - reject orphan Match Event Team references;
  - reject Team IDs that do not belong to the owning match;
  - create `ix_match_events_team_id`;
  - create `fk_match_events_team_id_teams`.
- Downgrade:
  - drop the foreign key when present;
  - drop the index when present.

### PT-L1 migration

`alembic/versions/20261213_pt_l1_snapshot_identity.py`

- Revision: `20261213_pt_l1_snapshot`
- Down revision: `20261211_match_event_team_fk`
- `branch_labels`: `None`
- `depends_on`: `None`
- Upgrade:
  - add nullable `last_accepted_snapshot_digest VARCHAR(64)`;
  - add nullable `snapshot_digest_version INTEGER`;
  - add
    `ck_team_squad_sync_state_digest_version`:
    `snapshot_digest_version IS NULL OR snapshot_digest_version > 0`.
- Downgrade:
  - drop the check constraint;
  - drop `snapshot_digest_version`;
  - drop `last_accepted_snapshot_digest`.

No migration content was modified.

## 3. Migration Dependency Verification

The relevant chain is:

```text
20261202_squad_auto_sync
  -> 20261211_match_event_team_fk
  -> 20261213_pt_l1_snapshot
```

Source graph validation confirmed:

- no duplicate revision IDs;
- no missing parent revisions;
- no broken dependency chain;
- no orphan migration;
- no multiple heads;
- no incorrect PT-L1 `down_revision`.

The current source graph reports exactly one head:

```text
20261213_pt_l1_snapshot
```

The Match Event parent migration is linear ordering, not a PT-L1 DDL
dependency. No merge migration was necessary.

## 4. Integration Decision

**SAFE TO INTEGRATE**

The decision was supported by:

- exact migration revision and parent metadata;
- complete upgrade/downgrade source inspection;
- no equivalent migration revision in another branch or commit;
- no duplicate schema operation;
- no missing dependency;
- project database schema matching the PT-L1 migration;
- project database Match Event parent schema matching the parent migration;
- no unrelated file ownership conflict for the two migration files.

The existing migration contents and revision identifiers were preserved.

## 5. Exact Files Staged and Committed

Only these two files were staged and committed:

- `alembic/versions/20261211_match_event_team_fk.py`
- `alembic/versions/20261213_pt_l1_snapshot_identity.py`

The commit was created using `git commit --only`, so the pre-existing staged
`.gitignore` and PostgreSQL test changes were not included.

Commit:

```text
690a3d4e856ff9c4b5bfe4c60fabd465fe51194f
```

Commit message:

```text
Track PT-L1 migration history

Co-authored-by: Copilot <223556219+Copilot@users.noreply.github.com>
```

Commit contents:

```text
A alembic/versions/20261211_match_event_team_fk.py
A alembic/versions/20261213_pt_l1_snapshot_identity.py
```

The original migration blobs were preserved:

```text
20261211_match_event_team_fk.py:
  4a392161e61ee3df59d999fdf8efbf78b51466ad

20261213_pt_l1_snapshot_identity.py:
  599a5d98aa78e812c1bc7e7f33ce55fb49a8ba02
```

## 6. Clean Checkout Verification

A separate detached worktree was created from commit:

```text
690a3d4e856ff9c4b5bfe4c60fabd465fe51194f
```

The verification worktree:

- had an empty `git status --porcelain`;
- tracked both migration files;
- contained both files at the original blob hashes;
- was removed after verification.

The clean worktree's tracked index entries were:

```text
100644 4a392161e61ee3df59d999fdf8efbf78b51466ad
  alembic/versions/20261211_match_event_team_fk.py

100644 599a5d98aa78e812c1bc7e7f33ce55fb49a8ba02
  alembic/versions/20261213_pt_l1_snapshot_identity.py
```

The clean worktree therefore reproduces the committed migration contents.

## 7. Alembic Graph Verification

Read-only commands were run from the separate clean worktree:

```text
python -m alembic heads --verbose
python -m alembic branches --verbose
python -m alembic history --verbose
```

Results:

- `alembic heads --verbose` reported exactly:
  `20261213_pt_l1_snapshot (head)`;
- `alembic branches --verbose` loaded the complete graph;
- `alembic history --verbose` showed:

```text
20261202_squad_auto_sync
  -> 20261211_match_event_team_fk
  -> 20261213_pt_l1_snapshot
```

No duplicate revision ID or missing parent was found.

No Alembic upgrade, downgrade, or stamp command was run.

## 8. Docker Database Compatibility

The project Docker database was queried read-only:

```sql
SELECT version_num FROM alembic_version;
```

Result:

```text
20261213_pt_l1_snapshot
```

PT-L1 schema objects were verified:

- `last_accepted_snapshot_digest` nullable `VARCHAR(64)`;
- `snapshot_digest_version` nullable `INTEGER`;
- check constraint
  `ck_team_squad_sync_state_digest_version`.

Parent migration objects were verified:

- foreign key `fk_match_events_team_id_teams`;
- index `ix_match_events_team_id`;
- zero orphan Match Event Team references;
- zero Match Event Team IDs outside the owning match.

The committed migration files accurately represent the schema already present
in the project Docker database.

No database write or migration command was executed.

## 9. Production Verification Limitations

Production migration status remains **NOT VERIFIED**.

This integration:

- did not connect to Production;
- did not inspect Production credentials;
- did not run a Production migration;
- did not infer Production revision state.

Production deployment and migration verification require a separate
authorized task.

## 10. Existing Git Changes

The migration commit did not alter existing staged or unstaged work.

Existing staged changes remain:

- `.gitignore`;
- `tests/test_player_team_transfer_concurrency_postgresql.py`;
- `tests/test_player_team_transfer_full_service_postgresql.py`.

Existing unstaged and untracked changes remain in place.

No reset, clean, rebase, checkout, merge, force-push, or history rewrite was
performed.

## 11. Unresolved Issues

- Production migration status remains unverified.
- The project Docker database is not a Production database.
- No migration upgrade/downgrade was executed against the project database.
- Clean checkout verification proves Git/source reproducibility, not a
  target database upgrade path.
- The Match Event parent migration may still require precondition review on
  databases that are at `20261202_squad_auto_sync`.

## 12. Final Verdict

**SUCCESS — GIT INTEGRATION COMPLETE**

Both existing PT-L1 migration files are now tracked in commit
`690a3d4e856ff9c4b5bfe4c60fabd465fe51194f`.

The original revision IDs, parent relationship, and migration contents were
preserved. A separate clean worktree reproduced the complete Alembic graph
with exactly one head:

```text
20261213_pt_l1_snapshot
```

The project Docker database revision and PT-L1/parent schema objects were
verified read-only and match the committed migration history.
