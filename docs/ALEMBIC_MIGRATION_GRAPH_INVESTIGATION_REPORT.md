# Alembic Migration Graph Investigation Report

**Investigation date:** 2026-12-14
**Mode:** Read-only
**Final verdict:** **GIT INTEGRATION ISSUE**

## 1. Executive Summary

The current Alembic source graph is structurally valid:

- one current head:
  `20261213_pt_l1_snapshot`;
- no duplicate revision IDs;
- no missing parent revisions;
- no broken dependency chain;
- no orphan migration;
- no multiple heads;
- no incorrect `down_revision` in the PT-L1 chain.

The unresolved issue is Git integration:

- `HEAD=4a4af0375b16775e2c605142800a439cb5a4afa8` does not contain the
  PT-L1 migration files;
- the two PT-L1 migration files are untracked in the current worktree;
- no reachable Git ref or Git object inspected contains either migration file;
- a clean checkout of current `HEAD` therefore cannot reproduce the current
  worktree Alembic head.

The project Docker database `fover_db` is at
`20261213_pt_l1_snapshot` and contains the PT-L1 digest/version columns and
check constraint. That database is not Production. Its revision is represented
by the current worktree source, but not by the committed clean `HEAD`.

The `alembic current --verbose` command used the local fallback target
`localhost:5432/fover_db` and reported `20261009_odds_retry_state`. This is a
different local database target from the project Docker database and does not
show that the project database is at an unrepresented revision.

No migration, database, source, or Git state was modified.

## 2. Git State

### 2.1 Branch and HEAD

- Branch: `old-working`
- HEAD: `4a4af0375b16775e2c605142800a439cb5a4afa8`
- Commit subject: `auto sync`

### 2.2 Migration file tracking

Current migration inventory:

- tracked migration files: 76;
- untracked migration files: 2;
- source revisions parsed: 78.

Untracked files:

- `alembic/versions/20261211_match_event_team_fk.py`
- `alembic/versions/20261213_pt_l1_snapshot_identity.py`

Both files are absent from:

- current `HEAD`;
- the index;
- all reachable Git refs inspected;
- all Git objects inspected by `git rev-list --all --objects`.

The current worktree has no staged or unstaged change to either migration
file; both are simply untracked.

### 2.3 Clean-checkout consequence

A clean checkout of `HEAD=4a4af03` contains the migration chain through:

```text
20261202_squad_auto_sync
```

It does not contain:

```text
20261211_match_event_team_fk
20261213_pt_l1_snapshot
```

Therefore, a clean checkout cannot reproduce the current worktree head or the
PT-L1 schema.

## 3. Alembic Graph

### 3.1 Commands captured

Read-only commands:

```text
python -m alembic heads --verbose
python -m alembic branches --verbose
python -m alembic history --verbose
python -m alembic current --verbose
```

The commands did not execute upgrade, downgrade, or stamp.

### 3.2 Exact head

`alembic heads --verbose` reports:

```text
20261213_pt_l1_snapshot (head)
```

The head's parent is:

```text
20261211_match_event_team_fk
```

### 3.3 Relevant chain

```text
20261127_team_squad_membership
  -> 20261127_transfer_evidence
  -> 20261202_squad_auto_sync
  -> 20261211_match_event_team_fk
  -> 20261213_pt_l1_snapshot
```

### 3.4 Graph validation

Static source parsing and Alembic metadata both verified:

| Check | Result |
|---|---|
| Revision files parsed | 78 |
| Duplicate revision IDs | None |
| Missing parent revisions | None |
| Current source heads | One |
| PT-L1 `down_revision` | `20261211_match_event_team_fk` |
| Match Event `down_revision` | `20261202_squad_auto_sync` |
| PT-L1 `branch_labels` | `None` |
| PT-L1 `depends_on` | `None` |
| Match Event `branch_labels` | `None` |
| Match Event `depends_on` | `None` |

No orphan migration was found.

### 3.5 Branches

`alembic branches --verbose` shows the repository's existing branchpoints and
mergepoints. The graph contains merge migrations, including:

- `20260904_merge_team_identity_and_lineup_finalization`;
- `bafc6e79386f_merge_heads`;
- `341a7e7b8f4f_merge_all_heads`;
- `a6b80ac1fcae_merge_statistics_and_event_heads`;
- `d1e2f3a4b5c6_merge_countries_and_profile_heads`.

These are existing graph structure, not unresolved PT-L1 branches.

## 4. Database State

### 4.1 Project Docker database

Read-only query of `fover_postgres` / `fover_db`:

```sql
SELECT version_num FROM alembic_version;
```

Result:

```text
20261213_pt_l1_snapshot
```

The project database also has:

- `last_accepted_snapshot_digest` as nullable `VARCHAR(64)`;
- `snapshot_digest_version` as nullable `INTEGER`;
- check constraint
  `ck_team_squad_sync_state_digest_version`.

This database is the project Docker database, not Production.

### 4.2 Alembic current target

`alembic current --verbose` used the local fallback target from
`alembic.ini`:

```text
localhost:5432/fover_db
```

It reported:

```text
20261009_odds_retry_state
```

This local database is different from the project Docker database target.
It is represented by the current source graph and clean `HEAD`, but it is
behind the current source head.

The local `alembic current` result does not prove that the project Docker
database is at the wrong revision.

### 4.3 Database / Git comparison

| Target | Revision | Git/source representation |
|---|---|---|
| Clean `HEAD=4a4af03` | no PT-L1 migration file | ends at `20261202_squad_auto_sync` |
| Current worktree source | `20261213_pt_l1_snapshot` head | represented by two untracked files |
| Project Docker `fover_db` | `20261213_pt_l1_snapshot` | represented by current worktree source, not clean HEAD |
| Local fallback `fover_db` | `20261009_odds_retry_state` | represented by tracked source and clean HEAD |

The project database revision is not represented by a clean checkout of
current `HEAD`, but it is represented by the current worktree.

## 5. Root Cause Classification

### Finding G-001 — PT-L1 migration files are missing from Git

**Severity:** CRITICAL
**Classification:** VERIFIED FACT

Affected files:

- `alembic/versions/20261211_match_event_team_fk.py`
- `alembic/versions/20261213_pt_l1_snapshot_identity.py`

Evidence:

- both are untracked;
- neither is present in `HEAD`;
- neither is present in any reachable Git ref;
- neither is present in inspected Git objects;
- current source graph includes them only because they exist in the worktree.

Root cause:

The current Git baseline does not contain the PT-L1 migration prerequisite.
The current worktree contains the migration files, but Git does not preserve
them in a clean checkout.

Impact:

- clean checkout cannot reproduce PT-L1 schema;
- a clean checkout cannot run the current PT-L1 migration graph;
- deployment source and database history can diverge;
- the current project database's PT-L1 revision has no clean-checkout Git
  provenance.

### Finding G-002 — No multiple-head issue

**Severity:** INFO
**Classification:** VERIFIED FACT

`alembic heads --verbose` and static graph parsing both report one head:

```text
20261213_pt_l1_snapshot
```

No merge migration is required for the PT-L1 chain.

### Finding G-003 — No missing parent or broken dependency

**Severity:** INFO
**Classification:** VERIFIED FACT

The PT-L1 chain is:

```text
20261202_squad_auto_sync
  -> 20261211_match_event_team_fk
  -> 20261213_pt_l1_snapshot
```

Every parent exists. No duplicate revision ID or missing parent was found.

The Match Event parent is linear ordering, not a PT-L1 DDL dependency.

### Finding G-004 — No incorrect down_revision

**Severity:** INFO
**Classification:** VERIFIED FACT

The current PT-L1 `down_revision` is:

```text
20261211_match_event_team_fk
```

The parent exists and is the preceding source revision. Changing
`down_revision` would not resolve the Git integration problem and could
create a second head or break existing database history.

### Finding G-005 — Project database / clean HEAD mismatch

**Severity:** HIGH
**Classification:** VERIFIED FACT

The project Docker database is at `20261213_pt_l1_snapshot`, while clean
`HEAD=4a4af03` lacks the migration files required to represent that revision.

The database is not Production. Production migration status remains
`NOT VERIFIED`.

This mismatch is a Git integration issue, not evidence of an incorrect
Alembic graph.

## 6. Resolution Plan

### 6.1 Safest correction

Preserve the existing PT-L1 migration files unchanged and integrate them into
the Git change set:

1. preserve `20261213_pt_l1_snapshot_identity.py`;
2. preserve revision `20261213_pt_l1_snapshot`;
3. preserve down revision `20261211_match_event_team_fk`;
4. preserve `20261211_match_event_team_fk.py`;
5. track the required source/model/repository changes;
6. track required PT-L1 tests;
7. verify a clean checkout;
8. verify Alembic heads/history.

Do not:

- delete either migration;
- recreate an equivalent migration;
- create a duplicate migration;
- change `down_revision`;
- modify an already-applied migration;
- create a merge migration for PT-L1.

### 6.2 Why no merge migration is necessary

The source graph already has one head. PT-L1 is a normal linear child of the
Match Event migration. A merge migration would add an unnecessary revision
and could complicate existing database history.

### 6.3 Existing database application status

The project Docker database is at PT-L1 and has the PT-L1 schema objects.

Production status is **NOT VERIFIED**. This report does not establish that
Production has applied the PT-L1 migration.

### 6.4 Risks

- A clean checkout cannot reproduce the current database revision.
- A future commit that changes the PT-L1 migration after application could
  invalidate existing database history.
- A bare `down_revision` change could create multiple heads or break revision
  tracking.
- A new migration could duplicate the PT-L1 schema.
- The Match Event parent migration may fail its orphan/mismatch preconditions
  when a target database upgrades from `20261202_squad_auto_sync`.

### 6.5 Verification commands

After a future approved Git integration:

```text
git ls-files alembic/versions/20261211_match_event_team_fk.py
git ls-files alembic/versions/20261213_pt_l1_snapshot_identity.py
python -m alembic heads --verbose
python -m alembic branches --verbose
python -m alembic history --verbose
python -m alembic current --verbose
git diff --check
```

For an isolated database only:

```text
python -m alembic upgrade head
python -m alembic downgrade 20261211_match_event_team_fk
python -m alembic upgrade head
```

No migration command was executed for this investigation.

## 7. Final Verdict

**GIT INTEGRATION ISSUE**

The Alembic graph is healthy. The PT-L1 migration files are absent from the
current Git baseline and all inspected refs, but exist as untracked worktree
files. The project Docker database is already at PT-L1, while clean
`HEAD=4a4af03` cannot reproduce that migration history.

The safest correction is additive Git integration of the existing migration
files and required source changes, preserving revision and parent
relationships. No merge migration or `down_revision` change is required.
