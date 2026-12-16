# Match Events Team ID Repair — Implementation Plan

**Prepared:** 2026-12-11
**Status:** Read-only implementation plan
**Scope:** Historical repair of 463 `match_events.team_id` rows and approved addition of Team foreign-key protection

## 1. Executive Summary

The live database independently confirms:

- `match_events`: 979 rows
- Invalid Team references: 463 rows
- Affected matches: 33
- Distinct invalid provider Team IDs: 49
- All 463 IDs resolve to exactly one match-side local Team
- All 463 Event Team names match the resolved local Team name
- `match_events.team_id`: integer, non-null
- No foreign key on `match_events.team_id`
- No index on `match_events.team_id`
- Live Alembic revision: `20261202_squad_auto_sync`
- Repository migration head: `20261202_squad_auto_sync`

The implementation plan is to:

1. Take and verify a pre-change database backup.
2. Generate a fresh read-only mapping report.
3. Require exactly 463 eligible rows and zero ambiguity/unresolved rows.
4. Disable or coordinate Event sync operations for the affected matches.
5. Repair only verified Event IDs in one caller-controlled database transaction.
6. Verify 0 invalid rows remain.
7. Apply a separate Alembic migration that adds:
   - `fk_match_events_team_id_teams`
   - `ix_match_events_team_id`
8. Run application, API, sync, and isolated PostgreSQL tests.

No implementation or data mutation is proposed as part of this planning task.

### Scope boundary

The Event canonical identity freeze is approved and contains:

- `match_events.team_id` means canonical `teams.team_id`
- provider Team ID resolution belongs in `EventSyncService`
- historical repair is separate
- the freeze explicitly leaves database schema unchanged

Evidence:

- `docs/EVENT_TEAM_ID_CANONICAL_IDENTITY_DESIGN_FREEZE.md`
- `app/services/event_sync_service.py`
- `app/repositories/event_repository.py`

Therefore the historical repair is within the separate approved repair scope. The addition of a Foreign Key is an additional schema decision because the freeze explicitly documents that no foreign key or index is part of the canonical identity implementation.

**Required approval decision:** Approve the separate Team FK migration as an explicit data-integrity follow-up, or remove it from deployment scope.

## 2. Current-State Evidence

### Live database

Verified read-only on PostgreSQL 15.19:

```sql
SELECT current_database(), current_user, version();
SELECT * FROM alembic_version;
```

Actual results:

- Database: `fover_db`
- Migration revision: `20261202_squad_auto_sync`
- PostgreSQL: 15.19

### Match-event schema

Live `match_events.team_id`:

- Integer
- `NOT NULL`
- No foreign key
- No Team index

Live table constraints:

- `pk_match_events`
- `fk_match_events_match_id_matches`
- `fk_match_events_player_id_players`
- `fk_match_events_assist_id_players`

Evidence:

- `app/models/match_event.py`
- Live `information_schema.columns`
- Live `pg_constraint`
- Live `pg_indexes`

### Team schema

Live `teams.team_id`:

- Integer primary key
- Provider identity unique constraint:
  - `uq_teams_provider_provider_id`
- Provider ID indexed
- 133 Teams in the live database

Evidence:

- `app/models/team.py`
- `alembic/versions/a7b8c9d0e1f2_add_team_master_fields.py`
- Live `pg_constraint`
- Live `pg_indexes`

### Historical mapping evidence

Source:

- `docs/MATCH_EVENTS_TEAM_ID_ROOT_CAUSE_INVESTIGATION.md`
- Live read-only database joins
- Git history

Confirmed mapping result:

- 49 provider IDs
- 463 event rows
- 33 matches
- 233 rows resolve to home sides
- 230 rows resolve to away sides
- 463 event Team names match resolved Team names
- 0 ambiguous rows
- 0 unresolved rows

## 3. Scope and Non-Scope

### In scope

- Read-only fresh mapping verification
- Production database backup and restore verification
- Transaction-safe repair of the 463 identified event rows
- Post-repair orphan verification
- Alembic migration adding `match_events.team_id -> teams.team_id`
- Team FK index
- Isolated PostgreSQL tests
- Event API/sync compatibility verification
- Deployment stop conditions and rollback

### Out of scope

- Match or Team record repair
- Team ID reassignment or merge
- Event record deletion
- Event snapshot replacement
- Event player/assist changes
- Provider payload changes
- Team Master/provider mapping redesign
- Historical event backfill logic redesign
- Event cache redesign
- New provider identity fields
- UI or Flutter changes
- Any update that reaches beyond the 463 verified Event primary keys

## 4. Database Precondition Audit

### Precondition list

Before repair approval:

1. Confirm production database identity and migration revision.
2. Confirm `match_events.team_id` is integer and non-null.
3. Confirm `teams.team_id` is integer and primary key.
4. Confirm no existing `match_events.team_id` Foreign Key.
5. Confirm no unapproved migration is pending.
6. Freeze Event Sync writes for affected matches.
7. Generate and approve fresh dry-run output.
8. Verify backup and restore procedure.
9. Confirm database role can create index and constraint.
10. Confirm no active migration/deployment operation is in progress.

### Exact precondition queries

```sql
SELECT * FROM alembic_version;

SELECT
    column_name,
    data_type,
    is_nullable
FROM information_schema.columns
WHERE table_schema = 'public'
  AND table_name = 'match_events'
  AND column_name = 'team_id';

SELECT
    conname,
    pg_get_constraintdef(oid)
FROM pg_constraint
WHERE conrelid = 'match_events'::regclass
ORDER BY conname;

SELECT
    indexname,
    indexdef
FROM pg_indexes
WHERE tablename = 'match_events'
ORDER BY indexname;
```

### Required migration role

The migration role must be able to:

- Add an index
- Add a foreign key
- Inspect the table
- Acquire a table lock

The application role does not need migration privileges.

**Database precondition status:** VERIFIED from the currently available live database.

## 5. Backup and Recovery Strategy

### Backup procedure

Before the repair:

1. Create a custom-format PostgreSQL dump.
2. Record backup timestamp and checksum.
3. Encrypt/archive the dump according to existing backup procedures.
4. Store it separately from the database volume.
5. Record migration revision and event row counts in the backup metadata.

Repository evidence:

- `ops/backup/backup.py`
- `ops/backup/restore_verify.py`
- `ops/backup/role_verify.py`

Example verification commands, not to be executed during this task:

```powershell
pg_dump --format=custom --file=fover_pre_match_event_team_repair.dump "$env:DATABASE_URL"
pg_restore --list fover_pre_match_event_team_repair.dump
```

Do not expose credentials in logs or reports.

### Backup verification

Before repair approval:

1. Restore to a disposable isolated PostgreSQL database.
2. Confirm the migration revision.
3. Confirm critical tables exist.
4. Recount 979 Event rows.
5. Recount 463 invalid rows.
6. Confirm no `match_events.team_id` FK.
7. Run `restore_verify.py` against the disposable database.

Existing repository evidence:

- `ops/backup/restore_verify.py`

### Recovery if repair fails

Within the repair transaction:

- Any mapping failure or count mismatch triggers transaction rollback.
- No repair updates are committed.
- All per-match advisory locks and row locks are released by transaction end.
- Event Sync can resume after the failure investigation.

If a failure occurs after an isolated transaction commits:

- Stop further Event or deployment operations.
- Restore only from the verified pre-repair backup if the exact repair needs reversal.
- Restore to the disposable/recovery database first.
- Promote or swap only through the production recovery process.
- Do not reverse updates by provider-ID guesses.

### Recovery if migration fails

If the migration fails before constraint creation:

- The repair may remain committed if migration starts afterward.
- The migration transaction must roll back cleanly.
- Restore migration-free state only if required.
- Do not roll back the repair separately unless it is independently shown to be unsafe.

If the migration is applied and a later application issue occurs:

- A downgrade is expected to drop only:
  - `fk_match_events_team_id_teams`
  - `ix_match_events_team_id`
- It must not restore provider IDs or modify Event records.

**Current backup status:** DEFINED, but the production backup automation and RPO remain unverified from the prior recovery audit.

## 6. Dry-Run Mapping Design

### Mapping data source

For each candidate Event row:

- Event primary key: `match_events.id`
- Match ID: `match_events.match_id`
- Current Team ID: `match_events.team_id`
- Home Team local ID: `matches.home_team_id`
- Away Team local ID: `matches.away_team_id`
- Home provider ID: `home_team.provider_id`
- Away provider ID: `away_team.provider_id`
- Event Team name
- Match provider fixture ID
- Event timestamps

### Fresh mapping query

```sql
WITH candidates AS (
    SELECT
        e.id AS event_id,
        e.match_id,
        e.team_id AS current_team_id,
        e.team_name,
        e.type,
        e.detail,
        e.created_at,
        e.updated_at,
        m.provider_fixture_id,
        m.home_team_id,
        m.away_team_id,
        ht.provider_id AS home_provider_id,
        ht.team_id AS resolved_home_team_id,
        ht.name AS home_team_name,
        at.provider_id AS away_provider_id,
        at.team_id AS resolved_away_team_id,
        at.name AS away_team_name
    FROM match_events e
    JOIN matches m ON m.local_match_id = e.match_id
    LEFT JOIN teams ht ON ht.team_id = m.home_team_id
    LEFT JOIN teams at ON at.team_id = m.away_team_id
    WHERE NOT EXISTS (
        SELECT 1
        FROM teams t
        WHERE t.team_id = e.team_id
    )
       OR (
            e.team_id <> m.home_team_id
            AND e.team_id <> m.away_team_id
       )
),
classified AS (
    SELECT
        c.*,
        CASE
            WHEN c.current_team_id::text = c.home_provider_id
             AND c.current_team_id::text <> c.away_provider_id
            THEN c.resolved_home_team_id
            WHEN c.current_team_id::text = c.away_provider_id
             AND c.current_team_id::text <> c.home_provider_id
            THEN c.resolved_away_team_id
            ELSE NULL
        END AS resolved_team_id,
        CASE
            WHEN c.current_team_id::text = c.home_provider_id
             AND c.current_team_id::text <> c.away_provider_id
            THEN 'HOME'
            WHEN c.current_team_id::text = c.away_provider_id
             AND c.current_team_id::text <> c.home_provider_id
            THEN 'AWAY'
            ELSE 'AMBIGUOUS_OR_UNRESOLVED'
        END AS resolution_side
    FROM candidates c
)
SELECT * FROM classified
ORDER BY match_id, event_id;
```

### Eligibility rules

An Event is eligible only if:

1. Event ID and match ID exist.
2. Current Team ID is exactly the provider ID of one match side.
3. The provider ID does not also match the other side.
4. The resolved local Team exists.
5. The resolved Team equals the match home or away Team.
6. Event Team name matches the resolved Team name.
7. The row is still the original provider-ID value.

### Dry-run output

Produce and preserve:

- Total candidate rows
- Eligible rows
- Ineligible rows
- Home-side mappings
- Away-side mappings
- Ambiguous mappings
- Unresolved mappings
- Duplicate Event IDs
- Conflicting mappings
- Current invalid count
- Mapping hash or checksum

### Approval thresholds

The repair may proceed only if:

- Candidate rows: exactly 463
- Eligible rows: exactly 463
- Ineligible rows: 0
- Ambiguous rows: 0
- Unresolved rows: 0
- Distinct mapping IDs: 49
- Affected matches: 33
- All Team names match

If any count differs:

- Do not update any record.
- Preserve the report.
- Stop and re-open investigation/approval.

**Dry-run status:** DEFINED

## 7. Controlled Repair Procedure

### One-transaction design

The preferred design is one database transaction containing all approved repairs.

The transaction must:

1. Re-run the eligibility query.
2. Acquire all 33 per-match Event advisory locks.
3. Row-lock the 33 Match rows and 463 Event rows.
4. Revalidate each mapping.
5. Execute only approved `UPDATE` statements.
6. Verify update count.
7. Recount invalid rows.
8. Commit only if every check passes.

### Lock procedure

The existing `resource_lock` system uses:

- `_RESOURCE_PREFIX = "fover:sync"`
- Lock identity: `fover:sync:events:<match_id>`
- Transaction-scoped PostgreSQL advisory lock

Evidence:

- `app/services/resource_lock.py`
- Event sync call sites in `app/api/matches.py`
- Scheduler and fixture/finalization Event sync call paths

The repair procedure should call `pg_try_advisory_xact_lock(hashtextextended(..., 0))` for each affected match.

Stop condition:

- If any lock is unavailable, do not wait indefinitely or partially repair.
- Roll back and stop.

### Update predicate

Every update must use:

- Event primary key
- Match ID
- Expected original provider-ID value
- Optional Team name precondition

Example shape:

```sql
UPDATE match_events
SET team_id = :resolved_local_team_id
WHERE id = :event_id
  AND match_id = :match_id
  AND team_id = :current_provider_team_id;
```

Do not use a broad `UPDATE match_events SET team_id = ...` that is not keyed by Event ID.

### Count validation

Before commit:

- Actual updated rows: exactly 463
- Eligible mapping rows: exactly 463
- Event count: 979
- Invalid rows after update: 0
- No other Event field changed
- No Event row deleted or inserted

The last condition is verified by:

- Event primary-key set before/after
- Event count before/after
- Min/max or checksum of non-`team_id` columns

### Repeatability

The procedure is repeatable by design:

- If a row already has the resolved local Team ID, it is `ALREADY_REPAIRED`, not updated.
- If `team_id` differs from both expected provider ID and expected local ID, stop.
- If a row contains a provider ID that is no longer the match-side provider ID, stop.
- An already-repaired full run reports 463 already-repaired and 0 updates required.

No partial repair is committed.

### Interrupted transaction

PostgreSQL interruption or process termination will:

- Roll back all uncommitted repair updates
- Release advisory locks
- Leave event snapshots unchanged
- Require a fresh dry run before retry

## 8. Alembic Migration Plan

### Revision structure

Add one new revision after the current head:

- Revision ID: proposed by the implementation branch
- `down_revision = "20261202_squad_auto_sync"`

Do not create or execute the revision in this plan.

### Upgrade plan

Before creating the constraint:

1. Inspect existing foreign keys.
2. Count orphan Team references.
3. Count invalid match-side relationships.
4. Stop if either count is nonzero.

Precondition SQL:

```sql
SELECT count(*)
FROM match_events e
LEFT JOIN teams t ON t.team_id = e.team_id
WHERE t.team_id IS NULL;
```

This must return 0.

Also verify:

```sql
SELECT count(*)
FROM match_events e
JOIN matches m ON m.local_match_id = e.match_id
WHERE e.team_id <> m.home_team_id
  AND e.team_id <> m.away_team_id;
```

The approved FK repair scope should require 0.

Migration steps:

1. Create `ix_match_events_team_id`.
2. Add `fk_match_events_team_id_teams`.
3. Use `ON DELETE RESTRICT`.
4. Keep `team_id` non-null.
5. Do not use `CASCADE`.

Postgres foreign key shape:

```text
match_events.team_id -> teams.team_id
ON DELETE RESTRICT
ON UPDATE NO ACTION
```

The Team DELETE behavior should be `RESTRICT` because an Event historical record must not be deleted by a Team deletion.

### Index decision

Create `ix_match_events_team_id` because:

- PostgreSQL does not automatically index the child FK column
- Team deletion/reference checks benefit from an index
- Event Team filtering benefits from an index
- The table is small now, but this prevents future full scans

### Downgrade plan

Downgrade:

1. Drop `fk_match_events_team_id_teams`.
2. Drop `ix_match_events_team_id`.
3. Do not alter `match_events.team_id`.
4. Do not delete or restore Event rows.

### Migration lock and downtime

The table is 979 rows now, but migration lock behavior should still be reviewed.

Pre-apply:

- Confirm no Event Sync writes
- Confirm no bulk event backfill
- Run precondition queries
- Create index before constraint
- Apply migration in one maintenance window

Stop conditions:

- Nonzero orphan Team count
- Nonzero invalid match-side Team count
- Existing constraint name conflict
- Unexpected lock timeout
- Migration transaction failure

### Migration failure

If migration fails:

- Alembic transaction rolls back migration DDL.
- Event data repair remains separate and may remain committed.
- Do not attempt a broad repair to make migration pass.
- Restore migration state or re-run only after preconditions are restored.

## 9. Application Compatibility Plan

### Current implementation

No functional gap was found in canonical synchronization:

- `EventSyncService` resolves provider IDs through `TeamRepository`
- It validates match home/away membership
- `EventRepository` requires explicit `canonical_team_id`
- `EventService` serializes stored canonical IDs
- GET Event API reads persisted data
- Historical backfill refuses existing snapshot repair

Evidence:

- `app/services/event_sync_service.py`
- `app/repositories/event_repository.py`
- `app/services/event_service.py`
- `app/api/matches.py`
- `tests/test_event_team_identity.py`

### Model compatibility

If the FK migration is approved, the ORM model should be updated in implementation to declare the FK:

```python
team_id = Column(
    Integer,
    ForeignKey("teams.team_id", ondelete="RESTRICT"),
    nullable=False,
    index=True,
)
```

This is a one-file model alignment only. It is not a resolver or business-logic change.

### No unnecessary refactor

No refactor is proposed for:

- `EventProvider`
- `EventService`
- Team resolver
- cache
- scheduler
- fixture sync
- historical backfill policy

Only application verification is required unless implementation discovery identifies an actual gap.

### API verification

Verify:

- Event GET response still returns local Team IDs.
- Event Team names remain correct.
- Event sync result canonicalizes Team ID.
- No provider Team ID appears in the canonical `team_id` field.
- Timeline rendering uses the same local Team ID for both sides.

## 10. Test and Verification Plan

Tests must use the existing isolated test guard and approved PostgreSQL/Redis infrastructure.

Evidence:

- `isolated_test_guard.py`
- `docker-compose.match-test.yml`

Never weaken `APP_ENV=test`, scheduler-disable, squad-disable, database approval, or Redis isolation checks.

### Unit and integration tests

Add or extend tests for:

1. Valid provider ID to local Team mapping
2. Invalid provider ID rejection
3. Home-side mapping
4. Away-side mapping
5. Ambiguous provider mapping rejection
6. Missing Team rejection
7. Match-side mismatch rejection
8. Foreign key violation handling
9. Transaction rollback
10. Interrupted repair recovery
11. Already-repaired row handling
12. Duplicate execution protection
13. Event sync replacement remains idempotent
14. Event API canonical Team ID response

Likely files:

- `tests/test_event_team_identity.py`
- `tests/test_event_service_freshness.py`
- `tests/test_events_lock_alignment.py`
- Proposed migration test in `tests/test_match_event_team_repair_migration.py`
- Proposed repair test in `tests/test_match_event_team_repair.py`

### Foreign-key tests

The isolated PostgreSQL test must verify:

- A valid local Team ID succeeds.
- A nonexistent Team ID is rejected.
- Deleting a Team referenced by Event rows fails under `RESTRICT`.
- `team_id` cannot be null.
- Duplicate Event rows are not created.

### Repair tests

Use synthetic Match/Team/Event fixtures:

- Exactly 463-shaped rows are not needed.
- Cover 1, 33, and 463-row batch shapes.
- Verify expected-update count.
- Verify no non-`team_id` Event fields change.
- Verify already-repaired rerun.
- Verify mismatched original value stops update.
- Verify transaction rollback on count mismatch.
- Verify advisory lock conflict stops repair.

### Event API tests

Verify:

- Canonical Team ID is serialized.
- Provider ID is not substituted.
- Historical Event snapshot remains readable.
- Timeline rendering is unaffected.

### Test execution status

Before implementation approval:

- Run the isolated test suite.
- Record PASS/FAIL/BLOCKED.
- Do not bypass safety guard failures.

## 11. Production Deployment Sequence

### 1. Predeployment approval

Required approvals:

- Technical design
- Data repair
- Foreign Key migration
- Backup/restore status
- Deployment window
- Operator executing the repair

### 2. Stop or gate Event Sync

- Pause scheduler Event refresh for affected matches.
- Block manual Event sync if needed.
- Confirm no administrative historical repair is running.

### 3. Predeployment backup

- Create custom-format dump.
- Verify checksum.
- Restore to disposable database.
- Recount evidence.

### 4. Fresh dry run

- Run the read-only mapping report.
- Record report checksum.
- Require exact thresholds.
- Obtain explicit approval.

### 5. Controlled repair

- Run the repair tool or approved SQL procedure in one transaction.
- Acquire 33 match advisory locks.
- Verify 463 updates.
- Verify invalid count 0.
- Commit.

Stop if:

- Counts differ
- Any lock is unavailable
- Any mapping is ambiguous
- Any Team record is missing
- Any current Team ID changed
- Any event row has unexpected content

### 6. Post-repair verification

Run:

```sql
SELECT count(*) AS invalid_team_ids
FROM match_events e
JOIN matches m ON m.local_match_id = e.match_id
LEFT JOIN teams t ON t.team_id = e.team_id
WHERE t.team_id IS NULL
   OR (e.team_id <> m.home_team_id AND e.team_id <> m.away_team_id);
```

Expected: 0.

Also verify:

- Event count unchanged at 979
- 33 affected matches unchanged
- Only Team IDs changed
- No Event primary keys changed
- No other table changed

### 7. Alembic migration

- Apply the separate migration.
- Use current backup.
- Verify constraint and index.
- Verify Alembic revision.

Stop if:

- Migration precondition fails
- Constraint creation fails
- Existing orphan rows remain
- Lock acquisition times out

### 8. Application compatibility

- Run Event API smoke verification.
- Run Event sync against isolated or production-approved read-only/controlled match.
- Confirm canonical Team IDs.
- Verify cache invalidation.

### 9. Health checks

- API `/health/live`
- API `/health/ready`
- PostgreSQL health
- Redis health
- Worker scheduler metric
- Event API for the 33 repaired matches

### 10. Final integrity audit

Run:

- Invalid Team count
- FK violation count
- Orphan check
- Event row count
- Match count
- Alembic revision
- Application log review

## 12. Failure and Rollback Strategy

| Failure | Response |
|---|---|
| Dry-run count differs | Stop; preserve report; no updates |
| Mapping ambiguous | Stop; do not infer |
| Home/Away mismatch | Stop; investigate match/Team mapping |
| Team missing | Stop; no update |
| Concurrent sync lock unavailable | Stop; no partial repair |
| Event row changed during repair | Stop; rollback transaction |
| Update count differs | Stop; rollback transaction |
| Process interruption | Transaction rolls back; reacquire approval/dry run |
| Migration constraint fails | Roll back migration DDL; leave repair state isolated |
| Post-migration API failure | Roll back migration DDL if caused by constraint; otherwise application rollback |
| Unexpected Event loss | Restore verified backup |

### Rollback boundaries

The first rollback boundary is the repair transaction.

If the transaction is still active:

- Rollback
- Release all locks
- No data is changed

After the repair transaction commits:

- A migration rollback is insufficient to reverse repaired data.
- Reverse repair requires a separately approved procedure.
- Preferred rollback is pre-repair backup restore.
- Do not perform broad reverse updates without a row-by-row approved mapping.

### Duplicate/partial repair prevention

- One transaction
- Per-row expected-current-value predicate
- One preapproved mapping report
- Per-match advisory locks
- Post-update count verification
- No record deletion
- Repeatable already-repaired handling

## 13. Risks and Mitigations

| Risk | Severity | Mitigation |
|---|---|---|
| Provider/Team mapping changed | P1 | Fresh dry run and match-side revalidation |
| Concurrent Event Sync overwrites rows | P1 | Per-match advisory locks plus row locks |
| Incorrect Team update | P1 | Event ID/current value match predicate |
| Partial update | P1 | Single transaction and total count verification |
| Interrupted transaction | P1 | PostgreSQL transaction rollback |
| Migration orphan failure | P1 | Precondition query plus migration guard |
| Migration lock/downtime | P2 | Separate maintenance window and index timing |
| Foreign Key blocks legitimate Team deletion | P2 | `RESTRICT` is intentional and historical evidence protected |
| Backup restore failure | P1 | Verify restore before repair |
| Event count mismatch | P1 | Stop and rollback |
| Application mismatch | P1 | Canonical API/sync tests |
| Migration scope conflict with freeze | P2 | Explicit approval gate |

## 14. Explicit Approval Checklist

Before implementation:

- [ ] The Match Events Team ID Repair technical design is the authoritative approved design.
- [ ] The 463-row data repair is approved.
- [ ] The 49-ID mapping report is reapproved from the fresh dry run.
- [ ] The Foreign Key migration is explicitly approved.
- [ ] The `RESTRICT` delete behavior is accepted.
- [ ] The Team index is approved.
- [ ] Backup and restore verification pass.
- [ ] Event Sync is gated for affected matches.
- [ ] Isolated PostgreSQL test infrastructure is available.
- [ ] Migration lock/downtime window is approved.
- [ ] Rollback/stop owners are assigned.
- [ ] No implementation work has begun.

## 15. Proposed Commands for Future Approval

These commands are proposed only and must not be executed until explicit implementation approval.

### Repository verification

```powershell
& .\venv\Scripts\python.exe -m alembic heads
& .\venv\Scripts\python.exe -m alembic history
```

### Isolated test setup

```powershell
docker compose -f docker-compose.match-test.yml up -d
```

### Isolated test execution

```powershell
$env:APP_ENV="test"
$env:SCHEDULER_ENABLED="false"
$env:SQUAD_AUTO_SYNC_ENABLED="false"
$env:DATABASE_URL="postgresql+asyncpg://fover_match_test:<approved-password>@127.0.0.1:55432/fover_match_test"
$env:REDIS_URL="redis://127.0.0.1:56379/15"
$env:INJURY_AUD02_TEST_DATABASE_URL="postgresql+asyncpg://fover_injury_audit_test:<approved-password>@127.0.0.1:55432/fover_injury_audit_test"
$env:TRANSFER_AUDIT_TEST_DATABASE_URL="postgresql+asyncpg://fover_transfer_audit_test:<approved-password>@127.0.0.1:55432/fover_transfer_audit_test"
& .\venv\Scripts\python.exe -m pytest -q tests/test_event_team_identity.py tests/test_event_service_freshness.py tests/test_events_lock_alignment.py
```

The actual password values must come from the existing isolated test environment and must not be written to source or this report.

### Migration preview

Before execution only, after the migration is created:

```powershell
& .\venv\Scripts\python.exe -m alembic upgrade <new_revision> --sql
& .\venv\Scripts\python.exe -m alembic upgrade <new_revision>
```

The first command is SQL preview; it must be reviewed before the second command.

## 16. Implementation Plan Status

**Approval boundary resolved on 2026-12-11:** the user explicitly approved both
historical data repair and Foreign Key migration scope. The approved scope
overrides the historical-repair/FK exclusions in the prior canonical design
freeze only for this repair.

- **Technical Design:** APPROVED
- **Implementation Plan:** READY FOR REVIEW
- **Database Preconditions:** VERIFIED
- **Backup Strategy:** DEFINED
- **Dry-Run Strategy:** DEFINED
- **Migration Strategy:** DEFINED
- **Test Strategy:** DEFINED

No implementation has started.
