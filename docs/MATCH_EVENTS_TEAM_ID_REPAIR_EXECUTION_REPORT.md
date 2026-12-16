# Match Events Team ID Repair — Production Execution Report

**Execution date:** 2026-12-11
**Status:** COMPLETED
**Production database:** `fover_db`
**Production migration:** `20261211_match_event_team_fk`

## 1. Production Precondition Verification

Before repair:

- Total Event rows: 979
- Invalid Team ID rows: 463
- Affected matches: 33
- Distinct invalid IDs: 49
- Eligible mappings: 463
- Ineligible mappings: 0
- Ambiguous mappings: 0
- Unresolved mappings: 0
- Home-side mappings: 233
- Away-side mappings: 230
- Event Team name matches: 463
- Event Team name mismatches: 0
- Previous Alembic revision: `20261202_squad_auto_sync`

## 2. Backup and Restore Verification

A fresh custom-format PostgreSQL backup was created:

- Database: `fover_db`
- Artifact:
  `fover_pre_match_event_repair.dump`
- SHA256:
  `499C17874FBF440D94FCCF13903A1C6E091B16E4AA68B558878776F4AF6900D1`

The backup was restored to isolated PostgreSQL database:

- `fover_repair_restore_test`

Restored verification:

- Total Event rows: 979
- Invalid Team ID rows: 463
- Affected matches: 33
- Distinct IDs: 49
- Alembic revision: `20261202_squad_auto_sync`
- Foreign Key: absent before repair, as expected

## 3. Repair Execution

The repair was executed in one production transaction with:

- 33 per-match advisory locks
- 33 Match row locks
- 463 Event row locks
- Event primary-key and original-Team-ID predicates
- Count verification
- Post-update orphan/match-side verification

Final successful result:

- Updated records: 463
- Event rows unchanged: 979
- Invalid Team IDs after repair: 0
- Orphan Team references: 0
- Match-side mismatches: 0

## 4. Transaction Attempts

Two earlier attempts stopped before COMMIT:

1. A lock query used `DISTINCT` with `FOR UPDATE`, causing PostgreSQL to reject the statement.
2. A post-update `DO` block used an ambiguous PL/pgSQL/table variable name.

Both attempts were followed by read-only verification:

- Event rows: 979
- Invalid IDs: 463
- No successful repair updates

The third transaction corrected both issues and committed 463 updates.

## 5. Migration Execution

Migration applied:

- `20261211_match_event_team_fk`

Foreign Key:

- `fk_match_events_team_id_teams`
- `match_events.team_id -> teams.team_id`
- `ON DELETE RESTRICT`

Index:

- `ix_match_events_team_id`

Migration state after execution:

- Alembic revision: `20261211_match_event_team_fk`
- One valid migration head

## 6. Post-Repair Verification

Final database verification:

- Total Event rows: 979
- Invalid Team IDs: 0
- Orphan Team references: 0
- Match-side mismatches: 0
- Alembic revision: `20261211_match_event_team_fk`

API verification:

- `/health/live`: alive
- `/health/ready`: ready
- PostgreSQL: true
- Redis: true
- A sample Match Event API read returned canonical local Team IDs

## 7. Application Deployment Status

The repository and database changes are complete.

The running production container was not restarted or rebuilt. The existing container continues serving the database; the repository's updated MatchEvent model and migration file are ready for the normal deployment process.

## 8. Rollback Status

The pre-repair custom-format backup is preserved outside the production database.

Rollback boundaries:

- Database repair rollback can use the verified backup procedure
- Migration downgrade removes only the new FK and index
- Migration downgrade does not reverse repaired `team_id` values
- No automatic rollback was performed
