# FOVER Phase 2 — Implementation Report

**Report date:** 2026-12-18  
**Mode:** Implementation and isolated verification; no Production operation  
**Implementation status:** PARTIALLY COMPLETE WITH EVIDENCE GAPS

## 1. Implementation Summary

The approved Phase 2 design was resumed from the existing partial implementation.
The core Event Sync canonical identity path, repository participant guard,
historical repair classifier, follow-up migration revision, and disposable test
configuration are implemented. The implementation also preserves repeated
Provider Event payload entries and does not use fingerprint rejection or
deduplication.

The implementation has **not** established a complete PostgreSQL/PostgreSQL
transaction proof. The disposable pre-FK repair/migration phase passed, but
full-schema savepoint and follow-up-migration integration remain untested.

## 2. Previously Completed Work

The recovered session had already implemented or added:

- Positive Event Team ID validation.
- Exact provider identity resolution before local canonical persistence.
- Match participant validation in `EventSyncService`.
- `EventRepository` canonical-ID and Match/Team defensive checks.
- Team identity lock/revalidation support.
- EventSync nested-savepoint orchestration.
- A full mutually exclusive repair classifier and digest report.
- A follow-up Alembic integrity revision.
- Disposable Compose, guard, role, sentinel, and runner configuration.
- Focused unit tests for Event identity, repair classification, and repository
  behavior.

## 3. Newly Completed Work

The resumed work corrected or completed:

- Match/Provider fixture identity is read before provider Event retrieval.
- The exact `(provider, provider_id)` lookup is repeated after Team row locking.
- Ambiguous provider identity fails closed.
- The repository acquires the existing Event transaction lock before Match
  validation and locks the Match and Team rows in the approved write boundary.
- Repair execution uses sorted Match/Team/Match-Event lock order and `FOR SHARE`
  for Match/Team identity stability.
- Repair has fresh digest, no-ineligible, exact update, postcondition,
  report, and `COMMIT_UNKNOWN` handling.
- The isolated PostgreSQL runner creates run-scoped containers, network,
  volume, database roles, sentinel, and pre-FK schema.
- PostgreSQL repair/migration tests use the disposable run-scoped target.
- The broad `tests/*` ignore rule now explicitly permits the three required
  Phase 2 PostgreSQL test files.

## 4. Files Changed

### Source and repository

- `app/services/event_sync_service.py`
- `app/repositories/event_repository.py`
- `app/repositories/team_repository.py`
- `app/services/resource_lock.py`
- `app/db/resource_lock.py`
- `app/db/__init__.py`
- `app/core/config.py`

### Repair and migration

- `ops/repair_match_event_team_ids.py`
- `alembic/versions/20261218_event_team_integrity.py`
- `alembic/env.py`

### Isolated test environment

- `isolated_test_guard.py`
- `docker-compose.match-test.yml`
- `ops/run_isolated_event_tests.ps1`
- `.gitignore`

### Tests

- `tests/test_event_team_identity.py`
- `tests/test_match_event_team_id_repair.py`
- `tests/test_match_event_team_id_repair_migration.py`
- `tests/test_event_team_identity_postgresql.py`
- `tests/test_match_event_team_id_repair_postgresql.py`
- `tests/test_match_event_team_id_repair_migration_postgresql.py`

### Report

- `docs/PHASE_2_IMPLEMENTATION_REPORT.md`

Pre-existing untracked Phase 1/2 design and approval files were preserved and
were not modified by this implementation pass.

## 5. Design Requirements Implemented

| Requirement | Status |
|---|---|
| Provider identity resolved with exact `(provider, provider_id)` | IMPLEMENTED |
| Positive/non-bool Provider Team ID validation | IMPLEMENTED |
| Missing/ambiguous provider identity fail closed | IMPLEMENTED |
| Match participant validation before persistence | IMPLEMENTED |
| Complete Team validation before Player writes | IMPLEMENTED |
| EventRepository Match/Team defensive validation | IMPLEMENTED |
| Match → Team → Event lock ordering | IMPLEMENTED |
| Repeated identical Events preserved | IMPLEMENTED |
| Eight mutually exclusive repair classifications | IMPLEMENTED |
| LEFT JOIN and NULL-safe repair evidence | IMPLEMENTED |
| All-eligible repair gate | IMPLEMENTED |
| Fresh digest and stale-plan rejection | IMPLEMENTED |
| Locked reclassification and conditional updates | IMPLEMENTED |
| Complete rollback on repair failure | IMPLEMENTED |
| `COMMIT_UNKNOWN` reconciliation state | IMPLEMENTED |
| EventSync savepoint around Player/Event writes | IMPLEMENTED |
| Caller-owned root transaction preserved | IMPLEMENTED |
| Follow-up migration with bounded preflight diagnostics | IMPLEMENTED |
| Dedicated per-run PostgreSQL/role/sentinel setup | IMPLEMENTED |
| No fallback to `DATABASE_URL` or `fover_db` in test guard | IMPLEMENTED |

## 6. Tests Executed and Exact Results

### Unit and transaction suite

Command family:

```text
.venv\Scripts\python.exe -m pytest
  -o addopts=''
  -p no:isolated_test_guard
  ...
```

Result:

- **117 passed**, 0 failed.
- Covered Event identity, repair classification, migration metadata, final-match
  orchestration, lock alignment, and transaction ownership.

### Disposable PostgreSQL pre-FK suite

The per-run runner created and destroyed:

- one run-scoped Docker Compose project;
- one run-scoped PostgreSQL container and named volume;
- one run-scoped Redis container;
- separate migration-owner and application roles;
- a run-specific sentinel;
- a minimal pre-FK PostgreSQL schema.

PostgreSQL pre-FK repair/migration result:

- **5 passed**
- **1 skipped**

The skipped case is the follow-up-migration/full-head scenario, which requires
a separately populated full-schema disposable database.

### Disposable runner full unit phase

After the pre-FK database phase:

- **99 passed**
- **0 failed**

### Python and migration checks

- `python -m compileall` passed for changed application, operation, migration,
  and test modules.
- `python -m alembic heads` returned:
  `20261218_event_team_integrity (head)`.
- `git diff --check` passed.
- PowerShell runner syntax parsing passed.

## 7. Tests Not Executed

- Real PostgreSQL savepoint rollback test for Player/Event/finalization writes
  remains **NOT TESTED**.
- Real PostgreSQL Team provider identity mutation locking under the EventSync
  implementation remains **NOT TESTED**.
- Follow-up migration upgrade/fail-fast/downgrade/re-upgrade against a populated
  full application schema remains **NOT TESTED**.
- A full Alembic upgrade to the current head inside a disposable database
  remains **NOT TESTED**.
- Production repair/migration behavior remains **NOT TESTED**.

## 8. Migration Verification

- `20261211_match_event_team_fk.py` was not modified.
- Follow-up revision:
  `20261218_event_team_integrity`
- Down revision:
  `20261215_provider_usage_daily`
- The follow-up revision has bounded `IS DISTINCT FROM` preflights for orphan
  Team references, missing Matches, participant mismatches, and incomplete
  participant context.
- It verifies existing FK/index/provider-identity constraint definitions.
- Downgrade is intentionally empty because the revision owns no schema object.
- A real follow-up migration pass was not completed in this implementation
  environment.

## 9. Disposable Database Identity and Safety

A successful per-run PostgreSQL run used:

- Docker Desktop Linux engine;
- run-scoped Compose project, network, volume, and containers;
- loopback host;
- a random database/run ID;
- separate migration-owner and application roles;
- a per-run sentinel;
- automatic cleanup of containers, network, and volume.

No credential values are included in this report. The runner removes generic
`DATABASE_URL` and prohibited test variables before setup and verifies target
identity.

## 10. Remaining Limitations and Blockers

- The existing full Alembic graph could not be used safely as a disposable
  pre-FK fixture; the runner therefore used a minimal real PostgreSQL schema
  and explicitly tested only the legacy repair/FK-migration boundary.
- Full Event savepoint/PostgreSQL tests are present but require a full
  application schema and verified restricted app role.
- The follow-up migration needs full-schema upgrade/fail-fast/downgrade testing
  before migration acceptance.
- The isolated guard should be rerun with a complete schema and migration head
  before a future implementation phase claims PostgreSQL completion.
- Production migration deployment status remains unknown and was not queried.

## 11. Git Diff Summary

Final worktree state included:

- 12 modified tracked files;
- 7 newly untracked implementation/test/report files;
- no source diff whitespace errors;
- pre-existing untracked audit/design reports preserved.

## 12. Production Status

**Production was not accessed, queried, modified, repaired, migrated, or
deployed.**

No Docker persistent test volume was reused. Every database-backed run used
the run-scoped disposable Compose setup and was cleaned up.
