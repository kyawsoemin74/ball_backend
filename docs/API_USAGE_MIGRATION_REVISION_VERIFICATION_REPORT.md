# API Usage Migration Revision Verification Report

**Verification date:** 2026-12-15
**Mode:** Read-only verification
**Final verdict:** **VERIFIED — READY FOR IMPLEMENTATION PLAN APPROVAL**

## A. Executive Summary

This report verifies the migration identity for the future API Usage Tracking
& Monitoring migration.

Current verified state:

- branch: `old-working`;
- HEAD: `690a3d4e856ff9c4b5bfe4c60fabd465fe51194f`;
- PT-L1 integration commit `690a3d4` is the current HEAD;
- both PT-L1 migration files are tracked;
- current source graph has exactly one head:
  `20261213_pt_l1_snapshot`;
- no duplicate revision IDs;
- no missing parent revisions;
- no untracked or ignored migration file affects the graph;
- project Docker database `fover_db` is at
  `20261213_pt_l1_snapshot`;
- no API Usage tables currently exist.

The approved design requires one migration that creates:

- `provider_request_events`;
- `provider_usage_daily`;
- `provider_quota_snapshots`.

The proposed migration identity is:

```text
revision = "20261215_api_usage_tracking"
down_revision = "20261213_pt_l1_snapshot"
```

The proposed revision ID is a candidate for explicit implementation-plan
approval. It is not a created migration and no migration file was modified.

Production migration state remains **NOT VERIFIED**.

## B. Git Verification

### B.1 Current branch and HEAD

- Branch: `old-working`
- HEAD: `690a3d4e856ff9c4b5bfe4c60fabd465fe51194f`
- Commit subject: `Track PT-L1 migration history`
- Commit is one commit ahead of `4a4af03`.

The PT-L1 integration commit is:

```text
690a3d4e856ff9c4b5bfe4c60fabd465fe51194f
```

The current HEAD is exactly that commit.

### B.2 PT-L1 commit and files

The current branch contains the PT-L1 commit as its HEAD.

Both migration files are tracked:

- `alembic/versions/20261211_match_event_team_fk.py`
- `alembic/versions/20261213_pt_l1_snapshot_identity.py`

The current worktree contains no untracked or ignored Alembic migration file.

### B.3 Working tree

Existing staged, unstaged, and untracked changes remain present.

Relevant existing staged changes include:

- `.gitignore`;
- `tests/test_player_team_transfer_concurrency_postgresql.py`;
- `tests/test_player_team_transfer_full_service_postgresql.py`.

No migration file is staged or modified by this verification.

### B.4 Newer migration check

No newer migration has been added since the PT-L1 integration commit.

The current graph remains 78 revisions, with the same PT-L1 head.

## C. Alembic Graph Verification

### C.1 Commands

Read-only commands were run:

```text
python -m alembic heads --verbose
python -m alembic branches --verbose
python -m alembic history --verbose
```

No upgrade, downgrade, or stamp command was run.

### C.2 Current head

`alembic heads --verbose` reports exactly:

```text
20261213_pt_l1_snapshot (head)
```

### C.3 Parent chain

The relevant chain is:

```text
20261202_squad_auto_sync
  -> 20261211_match_event_team_fk
  -> 20261213_pt_l1_snapshot
```

### C.4 Graph checks

| Check | Result |
|---|---|
| Revision files parsed | 78 |
| Head count | 1 |
| Current head | `20261213_pt_l1_snapshot` |
| Duplicate revision IDs | 0 |
| Missing parent revisions | 0 |
| Multiple heads | No |
| Orphan migration | No |
| Untracked migration affecting graph | No |
| Ignored migration affecting graph | No |

The current source graph is complete and internally consistent.

## D. Database Verification

### D.1 Project Docker database identity

Read-only project database query:

```text
database: fover_db
role: user
owner: user
server port: 5432
```

The database is the project Docker `fover_postgres` database.

### D.2 Current Alembic revision

Read-only query:

```sql
SELECT version_num FROM alembic_version;
```

Result:

```text
20261213_pt_l1_snapshot
```

The database revision is represented by the current Git migration graph.

### D.3 API Usage schema check

The project database has no tables named:

- `provider_request_events`;
- `provider_usage_daily`;
- `provider_quota_snapshots`.

No existing API Usage schema object conflicts with the approved design.

### D.4 Production limitation

Production migration state remains **NOT VERIFIED**.

No Production database or credential was accessed.

## E. API Usage Migration Requirements

The approved technical design and implementation plan require one migration
to create three tables.

### E.1 `provider_request_events`

Purpose:

- durable attempt-level Provider request event ledger.

Required objects:

- primary key `attempt_id`;
- self-FK `retry_of_attempt_id`;
- check `attempt_number >= 1`;
- outcome vocabulary check;
- trigger-type vocabulary check;
- indexes for:
  - logical operation/time;
  - started time/endpoint;
  - started time/module/function;
  - started time/outcome;
  - provider/start time.

### E.2 `provider_usage_daily`

Purpose:

- endpoint/module/day rollup.

Required objects:

- composite primary key:
  `(usage_date, provider, endpoint, origin_module, trigger_type)`;
- non-negative count checks;
- time/provider query indexes.

### E.3 `provider_quota_snapshots`

Purpose:

- provider-reported quota/remaining-balance snapshots.

Required objects:

- primary key `snapshot_id`;
- measurement-status check;
- index `(provider, captured_at)`.

### E.4 Migration scope

The implementation plan requires one migration, not multiple migrations.

No existing migration currently provides any part of the three required
tables.

No backfill is required by the approved design.

## F. Revision Decision

### F.1 Proposed revision

```text
revision = "20261215_api_usage_tracking"
```

### F.2 Proposed down_revision

```text
down_revision = "20261213_pt_l1_snapshot"
```

### F.3 Evidence supporting the decision

The proposed revision ID:

- follows the repository's date-and-slug convention;
- is unique in the current graph;
- is not reused by an existing migration;
- has a timestamp component consistent with the current date.

The proposed parent:

- is the verified current Alembic head;
- is the current project Docker database revision;
- is represented by the tracked PT-L1 migration commit;
- has no additional branch or merge head.

### F.4 Why the parent is correct

The API Usage migration is intended to extend the main migration chain.
It must therefore point to the current verified head:

```text
20261213_pt_l1_snapshot
```

Using an older parent would create an unintended branch or require a merge.
Using a guessed or non-existent revision would break the graph.

The proposed revision ID is a candidate for explicit implementation-plan
approval. It is not a created migration.

## G. Risk Assessment

### G.1 Data integrity risks

- The migration creates only new tables.
- No existing row or table is modified.
- No existing data requires backfill.
- Existing application data remains unaffected.

### G.2 Migration execution risks

- The migration must be tested on clean and existing isolated databases.
- The parent must remain `20261213_pt_l1_snapshot`.
- The revision ID must remain unique.
- The migration must not be modified after application.

### G.3 Rollback considerations

Downgrade can drop only the three new tables and their objects.

Rollback is technically possible only after application rollback:

1. deploy application code that does not require usage tables;
2. verify no active process writes usage tables;
3. downgrade the migration;
4. verify existing application tables remain unchanged.

Downgrade permanently removes usage event/history data.

### G.4 Unresolved dependencies

- Exact revision ID requires explicit implementation-plan approval.
- Provider quota header semantics remain unverified.
- Isolated test credentials/environment remain unavailable.
- Production migration state remains unverified.

These dependencies do not change the verified parent revision.

## H. Final Verdict

**VERIFIED — READY FOR IMPLEMENTATION PLAN APPROVAL**

The current graph is healthy and has exactly one head:

```text
20261213_pt_l1_snapshot
```

The project Docker database is at the same revision and has no API Usage
tables. The approved design requires one migration creating the three usage
tables.

The proposed migration identity is:

```text
revision = "20261215_api_usage_tracking"
down_revision = "20261213_pt_l1_snapshot"
```

No migration file was created. No source, database, container, environment,
or Git state was modified.
