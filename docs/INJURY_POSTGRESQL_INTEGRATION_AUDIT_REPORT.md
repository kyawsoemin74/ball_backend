# PostgreSQL Integration Audit — Injury Module (AUD-02)

**Audit date:** 2026-11-18 (local environment, UTC+06:30)  
**Mode:** Test-scoped writes to the disposable PostgreSQL database only; no source or test edits, migrations, live provider calls, or production writes.  
**Overall verdict:** **FAIL — TRANSACTION OR INTEGRATION DEFECT FOUND**

## 1. Scope and environment

The current workspace Injury service and PostgreSQL integration test module were inspected and exercised against the isolated Docker PostgreSQL test database.

| Target | Observed identity |
|---|---|
| PostgreSQL container | `fover_postgres`, PostgreSQL 15.19 |
| Test database | `fover_aud02_test`, role `user`, host `postgres:5432` |
| Test database Alembic revision | `20261118_create_injury_tables` |
| API database target | `postgres:5432/fover_db` |
| Worker database target | `postgres:5432/fover_db` |
| Production database after testing | `fover_db`, revision `20261118_create_injury_tables`, 0 Injury rows, 2 sync-state rows (`SUCCESS_EMPTY`) |

The runner derived the isolated URL from the API container’s configured URL by changing the database path to `fover_aud02_test` and selecting `asyncpg`. It opened a connection and asserted `current_database() = 'fover_aud02_test'`, the expected role, and the PostgreSQL host before any test writes. Credentials were not printed. The API and worker configurations were not changed.

## 2. Test-harness safety inspection

The workspace copy of [test_injury_postgresql_aud02.py](../tests/test_injury_postgresql_aud02.py) was used. Its writes are scoped to generated League and Match IDs. `cleanup_owned_rows` deletes Injury, sync-state, Match, and League rows only with equality predicates on those IDs. The harness creates three named failure triggers/functions and drops those exact objects in `finally` cleanup. No `TRUNCATE`, database recreation, or unrestricted `DELETE` occurs in this workspace test file.

Before execution, the reserved deterministic ID ranges were verified empty in the Match, League, Injury, and sync-state tables; corresponding provider fixture ID ranges were also empty. Trigger/function names were absent and there were no other connections to the test database.

**Important safety distinction:** The API image contained a stale copy of the test module that uses `TRUNCATE TABLE ... CASCADE`. That copy was not executed. To run the current test code, the inspected workspace test and `InjuryService` files were staged temporarily under `/tmp` in the API container and imported in a separate Python process. The temporary copies were removed after each run.

## 3. Commands and execution notes

Workspace sources were staged with:

```powershell
Get-Content -Raw D:\fover_backend\app\services\injury_service.py |
  docker exec -i fover_api sh -c "cat > /tmp/injury_service_aud02_workspace.py"
Get-Content -Raw D:\fover_backend\tests\test_injury_postgresql_aud02.py |
  docker exec -i fover_api sh -c "cat > /tmp/test_injury_postgresql_aud02_workspace.py"
```

The existing integration suite and the controlled payload probe were run through `docker exec -i fover_api python -` with a Python runner supplied on stdin. The runner:

- asserted the live test connection name before writes;
- imported the current workspace service and test files, not the stale image copies;
- used deterministic, prechecked IDs for cleanup;
- ran the nine existing `PostgreSQLAud02IntegrationTests` methods; and
- drove controlled provider payloads through the current Injury provider/service/sync service with a stub client, never making network requests.

The PostgreSQL checks were read-only `psql` queries:

```powershell
docker exec fover_postgres psql -X -A -F '|' -U user -d fover_aud02_test -c "<read-only verification query>"
docker exec fover_postgres psql -X -A -F '|' -U user -d fover_db -c "<read-only production verification query>"
```

`git diff --check` also completed successfully.

### Execution retries and errors

- The first runner attempt stopped before opening a database connection because the synchronous default driver was `psycopg2`; `create_async_engine` requires an async driver. No database writes occurred. The runner was corrected to use `asyncpg`.
- The first complete run passed all nine PostgreSQL tests and all seven controlled payload checks, but emitted an event-loop disposal warning because the supplemental engine was reused across separate event loops. The payload checks were repeated in one event loop.
- One intermediate one-loop attempt failed because the runner passed a payload factory instead of its generated-fixture payload. Its scenario `finally` cleanup ran; a subsequent corrected run passed all seven cases. Post-run checks found no remaining rows or connections in any reserved range.

These were runner/setup errors, not application test failures. They are reported here rather than omitted.

## 4. Existing PostgreSQL integration results

**Exact runner invocation:** `docker exec -i fover_api python -` with the workspace test module loaded from `/tmp/test_injury_postgresql_aud02_workspace.py` and its test URL set to `fover_aud02_test`.  
**Database:** `fover_aud02_test`  
**Result:** 9 passed, 0 failed, 0 skipped; exit code 0.

| Test | Expected/verified behavior | Result |
|---|---|---|
| `test_injury_insert_failure_rolls_back` | An Injury insertion failure leaves neither partial Injury rows nor sync state; the resource lock is available afterward. | PASS |
| `test_sync_state_failure_rolls_back_injury_records` | A sync-state persistence failure rolls back inserted Injury rows and releases the lock. | PASS |
| `test_provider_failure_never_persists_success_state` | Provider failure is not recorded as successful completion. | PASS |
| `test_commit_failure_propagates_through_api_and_rolls_back` | API-owned commit failure propagates and leaves no partial rows/state. | PASS |
| `test_concurrent_duplicate_initial_sync_is_serialized` | Two concurrent initial syncs for one local Match yield one `success`, one `lock_conflict`, one Injury row, and `SUCCESS` state. | PASS |
| `test_different_matches_do_not_share_resource_lock` | Independent Match identities do not contend on the same lock. | PASS |
| `test_resource_lock_recovers_after_persistence_exception` | A persistence exception releases the lock; a subsequent valid attempt succeeds. | PASS |
| `test_resource_lock_recovers_after_cancellation` | Cancellation releases the lock and leaves no partial Injury rows. | PASS |
| `test_provider_http_is_outside_transaction_and_resource_lock` | Provider stub observes no open DB transaction; provider event precedes the advisory-lock event; no Player/Team master rows are created. | PASS |

The suite exercised real PostgreSQL transactions, trigger-induced failures, transaction-scoped advisory locks, and cleanup. Provider calls were stubbed; no live API-Football request was made.

## 5. Controlled provider payload results

**Exact runner invocation:** `docker exec -i fover_api python -` with the current workspace service imported and a controlled in-memory provider client.  
**Database:** `fover_aud02_test`  
**Result:** 7 of 7 controlled scenarios completed; every seeded Match and League was cleaned up by exact ID.

| Controlled scenario | Expected safe handling | Actual PostgreSQL result | Verdict |
|---|---|---|---|
| Valid record with matching fixture ID | Persist one Injury and `SUCCESS`, count 1. | `success`; 1 Injury; `SUCCESS`, count 1. | PASS |
| Item with missing fixture identity | Reject incomplete identity; do not mark initial ingestion complete. | `success`; 0 Injuries; `SUCCESS`, count 0. | **FAIL — false success** |
| Malformed item (`None`) | Reject response; no Injury record or successful state. | `invalid_response`; 0 Injuries; `FAILED`. | PASS |
| Valid item mixed with fixture-less item | Reject incomplete response or surface partial-data failure. | `success`; 1 Injury; `SUCCESS`, count 1; invalid item silently omitted. | **FAIL — partial false success** |
| No usable record due to mismatched fixture | Reject response; no Injury and no successful state. | `invalid_response`; 0 Injuries; `FAILED`. | PASS |
| Empty HTTP 200 response | Do not infer a complete snapshot or persist successful initial state. | `success_empty`; 0 Injuries; no sync-state row. | PASS |
| HTTP 204 | Do not infer a complete snapshot or persist successful initial state. | `success_empty`; 0 Injuries; no sync-state row. | PASS |

The controlled client asserted every request used path `/injuries` and parameters `{"fixture": provider_fixture_id}`. It returned only in-memory payloads and made no network request.

## 6. Findings

### HIGH — AUD02-01: fixture-less provider items can create false successful completion

In [injury_provider.py](../app/providers/injury_provider.py), `_classify_payload` validates fixture identity only when an item has a dictionary `fixture` containing `id`. A dictionary item without that identity is appended to the provider result as a successful record. In [injury_service.py](../app/services/injury_service.py), `prepare_initial_ingestion` silently skips records that do not contain a valid matching fixture ID. In [injury_sync_service.py](../app/services/injury_sync_service.py), the remaining empty row list is still persisted with `sync_status="SUCCESS"` and `last_record_count=0`.

The real PostgreSQL controlled probe confirmed that an all-fixture-less response becomes committed `SUCCESS` with zero records. A mixed response likewise commits `SUCCESS` after silently dropping the invalid item. Subsequent initial sync attempts can then return `already_completed`, preventing a retry for the affected Match.

**Smallest proposed correction (not applied):** Treat a response item without valid fixture identity as an invalid/incomplete provider response instead of appending it and later skipping it. Ensure the invalid/incomplete response cannot persist `SUCCESS`. Keep the existing transaction, locking, and lifecycle boundaries unchanged.

### MEDIUM — AUD02-02: stale container test copy contains broad destructive SQL

The API image’s bundled test module is older than the workspace test and includes `TRUNCATE ... CASCADE` against multiple tables. It could erase unrelated data in whichever database it targets. It was not run. The workspace version used in this audit has ID-scoped cleanup and no `TRUNCATE`.

**Recommended action:** Do not execute the stale image copy; refresh the image/test mount or continue to run the reviewed workspace test only after the database-name and isolation assertions.

## 7. Post-test verification and production integrity

After the final run, read-only checks verified:

- `fover_aud02_test` remained at revision `20261118_create_injury_tables`.
- No Match, League, Injury, sync-state, or provider-fixture rows remained in the reserved audit ID ranges.
- The test database had 0 Injury rows and 0 sync-state rows after cleanup.
- None of the three named test triggers/functions remained.
- No other PostgreSQL session remained connected to `fover_aud02_test`.
- `fover_db` remained at revision `20261118_create_injury_tables`, with 0 Injury rows and 2 `SUCCESS_EMPTY` sync-state rows, matching the previously recorded pretest state.
- API and worker still targeted `postgres:5432/fover_db`; no configuration was changed.
- No migration was run and no live provider call was made.

## 8. Worktree integrity

Before creating this report, `git status --short` showed existing uncommitted work:

- Modified tracked files: `.gitignore`, `alembic/env.py`, `app/api/matches.py`, `app/models/__init__.py`, `app/models/player_team_membership.py`, `app/repositories/player_team_membership_repository.py`, `app/services/player_master_rebuild_service.py`, `app/services/player_sync_service.py`, and `app/services/player_team_membership_service.py`.
- Existing untracked files: Injury and Player-Team Membership migrations/modules, Injury design and prior audit reports, `tests/test_injury_postgresql_aud02.py`, and `tests/test_match_transaction_improvement.py`.

The tracked diff stat at inspection was 242 insertions and 24 deletions across 9 files. `git diff --check` passed. This audit did not edit application source, tests, migrations, or configuration. The requested report is the only file created in the workspace by this audit; temporary container copies were removed.

## 9. Scenario verdicts and overall decision

| Category | Verdict |
|---|---|
| Test Database Isolation | PASS |
| Successful Transaction | PASS |
| Insert Rollback | PASS |
| Sync-State Rollback | PASS |
| Commit Failure | PASS |
| Concurrent Initial Sync | PASS |
| Resource-Lock Recovery | PASS |
| Provider HTTP Boundary | PASS |
| Failure/Empty Response Handling | PASS |
| False-Success Defect | **FAIL** |
| Production Database Integrity | PASS |

**Overall verdict: FAIL — TRANSACTION OR INTEGRATION DEFECT FOUND**

**Next action:** Remediate AUD02-01 under separate authorization, then rerun the controlled malformed/fixture-identity PostgreSQL cases and the existing nine-test integration suite. Do not enable manual or automatic Injury synchronization until that finding is resolved and independently verified.
