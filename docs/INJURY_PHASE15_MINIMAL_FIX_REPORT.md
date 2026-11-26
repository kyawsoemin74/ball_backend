# Injury Phase 15 Minimal Fix Report

## 1. Executive Summary

Phase 15 remediation was implemented for the two scoped findings:

- Invalid nested `player` or `team` provider structures are rejected before persistence preparation.
- Match deletion no longer cascades into `match_injuries`; the match foreign key uses `ON DELETE SET NULL`.

The focused unit suite passed. Direct PostgreSQL verification against `fover_aud02_test` confirmed that deleting a Match preserves the injury row and nulls `local_match_id`.

## 2. Root Cause

### AUD-05: Invalid Nested Provider Payload

The provider validated fixture identity but did not reject malformed nested `player` or `team` objects. The service also converted non-object nested values to `{}` and normalized their IDs. This allowed structurally invalid snapshots to reach row preparation and could produce `SUCCESS`.

### AUD-03: Injury History Cascade Deletion

`match_injuries.local_match_id` used `ON DELETE CASCADE` in both SQLAlchemy and the original migration. Deleting a Match therefore deleted all related injury history rows.

## 3. Exact Files Changed

- `app/providers/injury_provider.py`
- `app/services/injury_service.py`
- `app/models/injury.py`
- `alembic/versions/20261119_protect_injury_history_match_fk.py`
- `tests/test_injury_provider.py`
- `tests/test_injury_service.py`
- `tests/test_injury_migration.py`
- `tests/test_injury_postgresql_aud02.py`
- `docs/INJURY_PHASE15_MINIMAL_FIX_REPORT.md`

No historical migration was modified.

## 4. Provider Validation Changes

`InjuryProvider._classify_payload` now validates the entire snapshot before it returns success:

- Every record must remain a JSON object.
- `fixture` must be an object containing an identity.
- `player` must be an object.
- `team` must be an object.
- Nested `id` values must be positive integers or digit-only strings, not booleans or arbitrary objects.
- Valid records and malformed records cannot be partially accepted.
- Existing fixture mismatch and missing fixture behavior is preserved.
- Unknown Player and Team identities remain unresolved because missing or unknown identities still do not create masters.

`InjuryService._provider_fixture_record_error` and `_provider_nested_record_error` perform corresponding snapshot-wide validation before row preparation. Invalid snapshots continue through the existing `invalid_response` / `FAILED` path and are retryable.

## 5. Injury History Protection

The Match-to-Injury foreign key now uses `ON DELETE SET NULL`:

- SQLAlchemy: `ForeignKey("matches.local_match_id", ondelete="SET NULL")`
- SQLAlchemy column: `local_match_id` is nullable.
- PostgreSQL migration: drop the old CASCADE FK, make the column nullable, and create the SET NULL FK.

The Player and Team nullable foreign keys remain unchanged and continue to use `RESTRICT`.

## 6. Migration Details

Revision:

- `20261119_protect_injury_history_match_fk`
- Parent: `20261118_create_injury_tables`

Upgrade:

- Drops `match_injuries_local_match_id_fkey`.
- Makes `match_injuries.local_match_id` nullable.
- Recreates the constraint with `ON DELETE SET NULL`.

Downgrade:

- Drops the protected constraint.
- Raises an explicit PostgreSQL exception if any historical row has `local_match_id IS NULL`.
- Restores the original `NOT NULL`/CASCADE shape only when no orphaned Match references exist.

This downgrade guard avoids creating a downgrade that silently discards retained history.

## 7. Transaction and Rollback Verification

The existing provider and sync transaction boundaries were not redesigned. No new commits or rollbacks were introduced.

The model and migration changes do not modify the caller-owned transaction behavior of InjurySyncService or ResourceLock.

## 8. Unit Test Results

Command:

```text
.venv\Scripts\python.exe -m pytest tests/test_injury_provider.py tests/test_injury_service.py tests/test_injury_sync_service.py tests/test_injury_migration.py -q
```

Result:

- 106 passed
- 3 Pydantic deprecation warnings
- 0 failed
- Exit code 0

Relevant broader regression command:

```text
.venv\Scripts\python.exe -m pytest tests/test_injury_provider.py tests/test_injury_service.py tests/test_injury_sync_service.py tests/test_injury_api.py tests/test_injury_sync_api.py tests/test_injury_migration.py tests/test_injury_repository.py tests/test_match_transaction_improvement.py tests/test_transaction_ownership.py -q
```

Result:

- 161 passed
- 7 warnings
- 0 failed
- Exit code 0

## 9. PostgreSQL Test Results

Database verification target:

- `fover_aud02_test`
- Production target `fover_db` was not used for writes.

Direct disposable PostgreSQL verification established:

```text
current_database() = fover_aud02_test
```

Before remediation:

```text
FOREIGN KEY ... REFERENCES matches(local_match_id) ON DELETE CASCADE
```

After remediation:

```text
FOREIGN KEY ... REFERENCES matches(local_match_id) ON DELETE SET NULL
```

Scoped PostgreSQL write test:

1. Inserted test league ID `19015001`.
2. Inserted test Match ID `19015001`.
3. Inserted test Injury row for fixture `19015002`.
4. Deleted the test Match.
5. Confirmed the Injury row remained.
6. Confirmed `local_match_id` was `NULL`.
7. Removed scoped test rows.

Downgrade SQL was manually exercised safely after removing all test rows:

- Restored CASCADE shape to verify SQL validity.
- Restored SET NULL shape and revision state afterward.
- Final test database state remains on the protected revision.

The Python PostgreSQL integration suite could not complete from the host environment because the PostgreSQL container has no published host port and direct container-IP access timed out. It reported connection `TimeoutError`, not a database assertion failure. Direct `psql` verification in `fover_aud02_test` succeeded.

## 10. Migration Status

Alembic head:

```text
20261119_protect_injury_history_match_fk
```

Disposable database final migration state:

```text
20261119_protect_injury_history_match_fk
```

Production database migration state was not changed.

## 11. Compile and Diff Verification

```text
.venv\Scripts\python.exe -m compileall -q app tests
```

Result: exit code 0.

```text
git diff --check
```

Result: exit code 0.

## 12. Production Database Safety Verification

Verified:

- No writes were executed against `fover_db`.
- The only direct PostgreSQL writes were in `fover_aud02_test`.
- Current database was checked as `fover_aud02_test`.
- No production Injury, Match, Player, or Team rows were deleted or altered.
- No broad `TRUNCATE CASCADE` was executed.
- No live API-Football request or scheduler operation was run.
- No production migration was applied.

## 13. Remaining Risks

- The host-driven Python PostgreSQL integration suite needs a reachable test database port or container-network execution.
- The migration should receive normal disposable Alembic upgrade/downgrade testing in the same network environment before deployment.
- The sync-state table still uses CASCADE for Match deletion; it is transient synchronization metadata, not historical Injury data.
- Existing historical rows remain attached to Matches where the new migration has not been deployed.
- The provider audit does not introduce automatic recovery-date or missing-record lifecycle logic.

## 14. Final Verdict
## 14. Phase 15.1 PostgreSQL Recovery

Previous Phase 15 status was BLOCKED because the host-run test used an unreachable database route.

Root cause:

- The PostgreSQL container did not publish host port 5432.
- The earlier host-run URL used 127.0.0.1 or the container IP rather than a supported container-network route.
- The Windows host and Docker network therefore could not provide a reliable direct asyncpg connection.

Recovery:

- Ran the integration suite in the existing API Docker image on `fover_backend_default`.
- Used container DNS hostname `fover_postgres`.
- Used `fover_aud02_test` as the only permitted database.
- Added a test URL database-name guard and retained `SELECT current_database()` assertions.
- Added no production configuration or application behavior changes.

Database safety:

- All PostgreSQL tests asserted `current_database() = fover_aud02_test`.
- No `fover_db` or `postgres` writes were performed.

Integration results:

- 11 PostgreSQL integration tests passed.
- Match deletion preserved the scoped Injury row and set `local_match_id` to NULL.
- Malformed nested payload snapshots were covered and did not persist partial records.
- Valid unknown Player/Team identities remained supported.
- Transaction and resource-lock scenarios passed.

Migration verification:

- Alembic head remains `20261119_protect_injury_history_match_fk`.
- Disposable database migration state is the same protected revision.
- Actual PostgreSQL FK definition is `ON DELETE SET NULL`.

Cleanup:

- Test Matches and Leagues were cleaned by the suite.
- The remaining explicit `phase15-player` / `phase15-team` history fixture was removed by identifier-scoped cleanup.
- Final disposable database injury count is 0.
- Sync-state count is 0.

Regression and environment verification:

- Broader host regression suite: 157 passed.
- Focused PostgreSQL suite: 11 passed.
- `compileall`: passed.
- `git diff --check`: passed.

## 15. Final Verdict

**PASS — Both High-Severity Findings Remediated**
