# Injury False-Success Minimal Fix Report

**Date:** 2026-11-18 (UTC+06:30)  
**Scope:** Prevent invalid Injury provider snapshots from being ingested or marked successful.  
**Final verdict:** **PASS**

## 1. Root cause

Before the fix, `InjuryProvider._classify_payload` validated fixture identity only when an item contained a dictionary `fixture` with an `id`. Items without that shape were appended to an otherwise successful provider result.

`InjuryService.prepare_initial_ingestion` then used `continue` for malformed, fixture-less, invalid-ID, and mismatched items. This could produce `state="success"` with no rows, or with only a subset of the response. `InjurySyncService.sync_initial_ingestion` persisted `SUCCESS` and the resulting row count; the API committed that state. Since subsequent attempts are blocked only by an existing `SUCCESS`, the invalid snapshot could prevent retry.

The empty HTTP 200 and HTTP 204 paths were already distinct from successful initial ingestion in the SyncService/API flow: they return `success_empty`/`UNSUPPORTED`, persist no sync state, and the API rolls back. That behavior is preserved.

## 2. Minimal changes

| File | Change |
|---|---|
| [injury_provider.py](../app/providers/injury_provider.py) | Reject any response item without a fixture dictionary and `id`; preserve invalid-ID and fixture-mismatch classifications. A bad item invalidates the entire provider result and exposes no partial records. |
| [injury_service.py](../app/services/injury_service.py) | Prevalidate the full successful record list before Player/Team lookups or row construction. Reject malformed, missing, invalid, or mismatched fixture identities; also reject a `success` result with no records. No invalid item is silently skipped. |
| [test_injury_provider.py](../tests/test_injury_provider.py) | Cover missing/non-dictionary fixture identity, missing and null fixture IDs, and a mixed valid/invalid provider snapshot. |
| [test_injury_service.py](../tests/test_injury_service.py) | Cover whole-snapshot rejection for fixture-less, malformed, mismatched, mixed, and empty-success results; preserve valid ingestion coverage. |
| [test_injury_sync_service.py](../tests/test_injury_sync_service.py) | Verify a `FAILED` initial attempt is retryable, and a later genuine success blocks duplicate ingestion. |
| [test_injury_sync_api.py](../tests/test_injury_sync_api.py) | Verify `invalid_response` returns HTTP 502 while committing only the retryable `FAILED` marker; `success_empty` rolls back. |
| [test_injury_postgresql_aud02.py](../tests/test_injury_postgresql_aud02.py) | Add real-PostgreSQL coverage for valid ingestion, invalid/mixed snapshots, failed-state retry, duplicate protection, empty 200, and 204. |
| [.gitignore](../.gitignore) | Add narrow exceptions for the four updated Injury unit/API test files; the existing broad `tests/*` rule otherwise hid them. Existing ignore rules were preserved. |

No changes were made to the API route, repository, schema, migration, Match/Team/League/Standing/Odds modules, schedulers, frontend, or Injury lifecycle rules.

## 3. Validation and failure behavior

The provider now rejects missing fixture identity as `invalid_response` with `missing_fixture_identity`. A non-dictionary item remains `malformed_response`; invalid IDs and mismatched IDs remain `invalid_response` with their respective error codes.

The service independently validates every record before constructing any rows. If the provider result claims success but has no records, it returns `invalid_response` with `empty_success_response`. A valid provider result proceeds only when every record has a valid fixture ID matching the requested provider fixture.

Invalid snapshots follow the existing SyncService failure path: acquire the existing per-Match lock, revalidate Match identity, persist `FAILED` (not `SUCCESS`), and leave Injury rows untouched. The API owns the transaction and commits this failure marker so the attempt remains observable and retryable; it returns HTTP 502. Only a genuine successful ingestion persists `SUCCESS`. Empty HTTP 200 and 204 continue to persist neither `SUCCESS` nor `SUCCESS_EMPTY`, and do not alter Injury lifecycle state.

Provider HTTP remains outside DB transactions and resource locks. Valid record insertion and the successful sync-state update remain atomic. No repository transaction ownership or duplicate rollback logic was introduced.

## 4. Test and regression results

### Focused Injury tests

Exact command:

```powershell
$files = Get-ChildItem tests -File -Filter 'test_injury_*.py' |
  Where-Object { $_.Name -ne 'test_injury_postgresql_aud02.py' } |
  ForEach-Object { $_.FullName }
& .\.venv\Scripts\python.exe -m pytest -q $files
```

**Result:** 111 passed, 0 failed, 4 existing Pydantic deprecation warnings; exit code 0.

### Transaction/resource-lock/Match regression tests

Exact command:

```powershell
& .\.venv\Scripts\python.exe -m pytest -q tests\test_resource_lock.py tests\test_transaction_ownership.py tests\test_match_transaction_improvement.py tests\test_match_hybrid_transactions.py
```

**Result:** 36 passed, 0 failed, 7 Pydantic deprecation warnings; exit code 0.

### Compile and whitespace checks

```powershell
& .\.venv\Scripts\python.exe -m compileall -q app tests
git diff --check
```

**Result:** Both passed.

## 5. PostgreSQL integration verification

The current workspace sources and test file were staged temporarily in the API container and imported into a separate Python process. The stale container test copy was not executed. The test URL was derived from the API URL by changing only the database path to `fover_aud02_test` and selecting `asyncpg`.

Before test writes, the runner asserted:

- active `current_database()` equals exactly `fover_aud02_test`;
- active role is `user`, host is `postgres:5432`, and revision is `20261118_create_injury_tables`;
- the deterministic Match/fixture/League/Injury/sync-state ID range is empty;
- the named test triggers/functions are absent; and
- no other session is connected to the test database.

The API and Worker targets were independently verified as `postgres:5432/fover_db`.

The current workspace files were staged temporarily using:

```powershell
Get-Content -Raw D:\fover_backend\app\providers\injury_provider.py |
  docker exec -i fover_api sh -c "cat > /tmp/injury_provider_phase13_workspace.py"
Get-Content -Raw D:\fover_backend\app\services\injury_service.py |
  docker exec -i fover_api sh -c "cat > /tmp/injury_service_phase13_workspace.py"
Get-Content -Raw D:\fover_backend\tests\test_injury_postgresql_aud02.py |
  docker exec -i fover_api sh -c "cat > /tmp/test_injury_postgresql_phase13_workspace.py"
```

**Exact test invocation:** `$runner | docker exec -i fover_api python -` in PowerShell, with the Python runner supplied on stdin. The runner asserted the database identity before loading `PostgreSQLAud02IntegrationTests`; it removed the three temporary files after completion.

**PostgreSQL result:** 10 passed, 0 failed, 0 skipped; exit code 0.

The suite includes the existing insert rollback, sync-state rollback, commit failure, concurrent same-Match sync, lock recovery, provider boundary, and provider-failure scenarios, plus `test_invalid_snapshots_fail_and_retry`. The new real-PostgreSQL scenario verified:

- all-valid records persist atomically as one Injury plus `SUCCESS`;
- duplicate initial sync after success returns `already_completed` without another provider call;
- fixture-less, mixed valid/fixture-less, fixture-mismatched, and malformed snapshots persist no Injury rows and only a retryable `FAILED` state;
- retry after `FAILED` succeeds, after which duplicate protection applies; and
- HTTP 200 empty and HTTP 204 persist neither Injury rows nor sync state.

No live API-Football request or deployed Manual Sync endpoint call was made.

## 6. Database and worktree safety

After the run, read-only PostgreSQL checks confirmed:

- all audit-created rows in the reserved ID range were cleaned up;
- no named test triggers or functions remained;
- no test-database connections remained open;
- the test database stayed at revision `20261118_create_injury_tables`; and
- `fover_db` remained at the same revision with 0 Injury rows and 2 `SUCCESS_EMPTY` sync-state rows, matching the prior recorded state.

No migration was run and no production write was performed. Existing unrelated worktree changes were preserved. `git diff --check` passed.

## 7. Remaining limitations and verdict

Provider response validity is now based on each record’s fixture identity and response shape. This change does not establish provider snapshot completeness for empty responses; empty 200 and 204 remain unsupported as complete snapshots. No automatic synchronization or lifecycle inference was introduced.

**Final verdict: PASS** — invalid or partially invalid snapshots cannot produce `SUCCESS` or partially persist records; retry, duplicate protection, transaction rollback, and resource-lock behavior pass the required PostgreSQL verification.
