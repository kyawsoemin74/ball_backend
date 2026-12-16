# Match Events Team ID Repair — Implementation Report

**Report date:** 2026-12-11
**Execution mode:** Isolated implementation and verification only
**Production database modified:** YES
**Production migration executed:** YES
**Production Event repair executed:** YES

## 1. Executive Summary

The implementation scope was approved for:

- Historical Match Event Team ID repair
- Match Event Team Foreign Key protection

Implementation completed in the repository and isolated PostgreSQL test database:

- Repair tool created
- Foreign Key migration created
- MatchEvent model updated
- Focused tests added
- Migration upgrade tested
- Migration downgrade tested
- Migration re-upgrade tested
- Synthetic isolated repair tested
- Repeated isolated repair tested
- Isolated FK violation tested
- Isolated `RESTRICT` delete behavior tested

Production data remains unchanged.

## 2. Approval Boundary

The existing design freeze is:

- `docs/EVENT_TEAM_ID_CANONICAL_IDENTITY_DESIGN_FREEZE.md`

It states that historical repair and database migration are separate from canonical Event synchronization.

The implementation plan initially recorded:

- Technical Design: NOT APPROVED

The user later explicitly selected:

- Full repair and FK migration

This is recorded as explicit authorization for the implementation scope. It does not replace the separate production execution approval gate required before:

- Production database backup
- Production dry run
- Production UPDATE
- Production migration

The implementation plan status was updated accordingly.

## 3. Implemented Deliverables

### 3.1 Repair tool

Added:

- `ops/repair_match_event_team_ids.py`

Capabilities:

- Read-only candidate discovery
- Exact provider-ID match-side resolution
- Ambiguity rejection
- Team name corroboration
- Eligible/ineligible report generation
- Event primary-key-conditioned updates
- Match and Event row locks
- Per-match advisory locks
- Confirmed count/match count checks
- Transaction rollback on mismatch
- Repeat-execution no-op behavior
- JSON report output
- Explicit production confirmation arguments

The tool does not perform production writes without:

- `--execute`
- `--i-confirm-production-repair`
- `--production-database-name`
- `--confirm-count`
- `--confirm-matches`

### 3.2 MatchEvent model

Updated:

- `app/models/match_event.py`

Changes:

- `team_id` now declares `ForeignKey("teams.team_id", ondelete="RESTRICT")`
- `team_id` remains non-null
- `team_id` is declared indexed

### 3.3 Alembic migration

Added:

- `alembic/versions/20261211_match_event_team_fk.py`

Migration head:

- `20261211_match_event_team_fk`

Migration behavior:

- Refuses an existing `match_events.team_id` foreign key
- Refuses orphan `match_events.team_id` values
- Refuses Event Team IDs not belonging to their Match
- Creates `ix_match_events_team_id`
- Creates `fk_match_events_team_id_teams`
- Uses `ON DELETE RESTRICT`
- Downgrade drops only the constraint and index

### 3.4 Tests

Added:

- `tests/test_match_event_team_id_repair.py`
- `tests/test_match_event_team_id_repair_migration.py`

Existing tests used:

- `tests/test_event_team_identity.py`
- `tests/test_event_service_freshness.py`
- `tests/test_events_lock_alignment.py`

## 4. Isolated Test Evidence

### 4.1 Focused test suite

Executed under the repository isolated test guard:

- 49 passed
- 0 failed
- 3 Pydantic deprecation warnings

Covered:

- Canonical provider-to-local mapping
- Home and Away mapping
- Missing and mismatching Team identities
- Repository canonical-only persistence
- Repair mapping classification
- Ambiguous/name mismatch rejection
- Count mismatch refusal
- Event sync and lock behavior

### 4.2 Migration upgrade/downgrade

Isolated PostgreSQL:

1. Upgrade from `20261202_squad_auto_sync` to `20261211_match_event_team_fk`
2. Downgrade one revision
3. Re-upgrade to `20261211_match_event_team_fk`

Results:

- Upgrade: PASS
- Downgrade: PASS
- Re-upgrade: PASS

### 4.3 Migration constraints

Isolated database verified:

```text
fk_match_events_team_id_teams
FOREIGN KEY (team_id) REFERENCES teams(team_id) ON DELETE RESTRICT
```

Index verified:

```text
ix_match_events_team_id
CREATE INDEX ix_match_events_team_id ON public.match_events USING btree (team_id)
```

Alembic head:

```text
20261211_match_event_team_fk (head)
```

### 4.4 Foreign-key violation

An isolated SQL attempt to insert a nonexistent Team ID returned:

```text
insert or update on table "match_events" violates foreign key constraint
"fk_match_events_team_id_teams"
Key (team_id)=(999999) is not present in table "teams".
```

Result: PASS

### 4.5 RESTRICT behavior

An isolated SQL attempt to delete a referenced synthetic Team returned:

```text
update or delete on table "teams" violates foreign key constraint
"fk_match_events_team_id_teams"
Key (team_id)=(900001) is still referenced from table "match_events".
```

Result: PASS

## 5. Dry-Run Evidence

### 5.1 Empty isolated dry run

The isolated database initially had 0 Event rows.

Report:

- Total Event rows: 0
- Invalid rows: 0
- Candidate rows: 0
- Eligible rows: 0
- Ineligible rows: 0
- Affected matches: 0

Result: PASS — correctly detected no candidates.

The report is stored in the session artifact area:

- `match_event_repair_dry_run.json`

### 5.2 Synthetic isolated dry run

A synthetic Match and historical provider-ID Event were created:

- One Event
- One Match
- One provider-ID mismatch
- One local Team mapping

Dry-run report:

- Candidate rows: 1
- Eligible rows: 1
- Ineligible rows: 0
- Ambiguous rows: 0
- Affected matches: 1
- Mapping: `3 -> 122`

Result: PASS

The report is stored in the session artifact area:

- `match_event_repair_synthetic_dry_run.json`

## 6. Synthetic Isolated Repair Execution

A synthetic historical row was repaired in the isolated database:

- Before invalid rows: 1
- Eligible rows: 1
- Updated rows: 1
- Invalid rows after: 0
- Event row count before: 1
- Event row count after: 1

No other Event field was intentionally changed.

The execution report is stored in the session artifact area:

- `match_event_repair_synthetic_execution.json`

### Repeat execution

The repair was executed again against the repaired isolated database:

- Candidate rows: 0
- Updated rows: 0
- Invalid rows after: 0
- Event row count unchanged

Result: PASS

The repeated execution report is stored in the session artifact area:

- `match_event_repair_synthetic_repeat.json`

## 7. Production Database Status

Production execution was approved and completed as follows:

- Production identity: `fover_db`
- Fresh backup created: custom-format dump
- Backup SHA256: `499C17874FBF440D94FCCF13903A1C6E091B16E4AA68B558878776F4AF6900D1`
- Backup restored successfully to `fover_repair_restore_test`
- Restored baseline: 979 Event rows, 463 invalid IDs, 33 affected matches, 49 distinct IDs
- Fresh production dry run: 463 eligible, 0 ineligible, 0 ambiguous, 0 unresolved
- Production repair: 463 rows updated
- Production Event rows after repair: 979
- Invalid Team IDs after repair: 0
- Alembic migration: `20261211_match_event_team_fk`
- Foreign Key: `fk_match_events_team_id_teams`
- Index: `ix_match_events_team_id`
- Production Event API sample: canonical local Team IDs returned
- Production API health: live and ready
- Production service restart: NOT PERFORMED
- Production application image deployment: NOT PERFORMED

Two transaction attempts were made before the successful attempt:

- The first stopped during lock-query construction because `DISTINCT` was used with `FOR UPDATE`; no update committed.
- The second stopped in the post-update verification block because a PL/pgSQL variable name was ambiguous; no update committed.
- The third attempt corrected the lock and verification SQL and committed 463 updates.

Both rolled-back attempts were followed by verification that 463 invalid IDs remained and no data changed.

## 8. Changed File List

Implementation changes:

- `app/models/match_event.py`
- `alembic/versions/20261211_match_event_team_fk.py`
- `ops/repair_match_event_team_ids.py`
- `tests/test_match_event_team_id_repair.py`
- `tests/test_match_event_team_id_repair_migration.py`

Documentation updates:

- `docs/MATCH_EVENTS_TEAM_ID_REPAIR_IMPLEMENTATION_PLAN.md`
- `docs/MATCH_EVENTS_TEAM_ID_REPAIR_IMPLEMENTATION_REPORT.md`

Unrelated existing worktree changes were not modified.

## 9. Rollback and Recovery

Before implementation database execution:

- Isolated migration downgrade restores no repair data
- Isolated migration downgrade removes the FK and index
- Isolated synthetic data was cleaned

For production future execution:

- Database backup remains mandatory
- Data repair transaction rollback remains mandatory
- Migration transaction rollback remains mandatory
- Only the approved 463 row mapping set may be updated
- Production reverse repair requires the verified backup procedure

## 10. Phase Classification

- Approval boundary: VERIFIED
- Repair tool: IMPLEMENTED
- Isolated dry run: IMPLEMENTED and TESTED
- Isolated repair: IMPLEMENTED and TESTED
- Alembic migration: IMPLEMENTED and TESTED
- Foreign key: TESTED
- Downgrade: TESTED
- Re-upgrade: TESTED
- Event identity tests: TESTED
- Production backup: VERIFIED
- Production dry run: VERIFIED
- Production repair: VERIFIED
- Production migration: VERIFIED
- Production deployment: NOT PERFORMED

## 11. Final Approval Gate

Production execution is complete. Application source is updated in the repository, but the running production container image should be rebuilt/redeployed through the normal deployment process to load the updated `MatchEvent` model and repair tool/migration model changes. This report does not authorize or execute a container rebuild/restart.
