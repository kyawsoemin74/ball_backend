# Squad Auto Sync Step 1 — Runtime Blocker Fix

**Verdict: `FIXED WITH VERIFICATION GAPS`**

The callback mismatch is fixed at the Auto Sync call site while preserving the shared zero-argument Resource Lock contract. Auto Sync now acquires the per-Team Resource Lock before requesting Provider data, executes the callback with the active session captured in its closure, rolls the session back once on callback exceptions, and invalidates cache only after a successful commit. Focused lock, Auto Sync, and Manual Sync tests pass. PostgreSQL-backed concurrency/transaction behavior and a real Worker execution were not run.

## 1. Original Root Cause

The shared [`run_with_resource_lock`](../app/services/resource_lock.py#L87) API accepts a zero-argument async callback and invokes it as `await operation()` (line 98). Auto Sync previously defined `sync_and_commit(db: AsyncSession)` and passed it directly, so the callback required an argument the helper did not provide.

Manual Squad Sync already supplies a zero-argument closure and remains compatible with the existing lock contract. The correct fix was therefore at the Auto Sync call site, not a change to the shared lock abstraction.

## 2. Actual Execution Path

1. [`worker.py`](../worker.py#L16) starts the Worker-owned scheduler.
2. [`LiveUpdateScheduler._sync_squad_auto_job`](../app/services/scheduler.py#L525) checks the Auto Sync feature flag, obtains its scheduler-level advisory lock, and calls `SquadAutoSyncService.run_batch()`.
3. `run_batch()` recovers expired claims, selects eligible work, claims the Team, marks it running, and loads the Team identity.
4. It opens the callback's `AsyncSession` and calls `run_with_resource_lock()` for the per-Team `"player_squad_photo"` scope.
5. Only after the lock helper invokes the zero-argument callback does Auto Sync collect the Provider snapshot.
6. On a complete snapshot, the callback revalidates the claim, calls `PlayerSyncService.sync_team_squad()` with the same session, commits, then invalidates the Team Squad cache.
7. An unexpected exception exits the lock helper through its `finally` path, then Auto Sync rolls back the callback session once and propagates the exception. The transaction-scoped PostgreSQL advisory lock is released when that transaction rolls back.

Provider-declared failed/partial snapshots continue through the existing retry/failure recorder and do not invalidate cache. A lock conflict rolls back the lock session, releases the claim using the existing path, and does not request Provider data.

## 3. Files Changed

| File | Change |
|---|---|
| [`app/services/squad_auto_sync_service.py`](../app/services/squad_auto_sync_service.py) | Corrected callback shape and moved Provider collection inside the acquired per-Team lock; explicit single rollback on callback exception. This file was already untracked in the pre-task worktree and has been preserved as such. |
| [`tests/test_resource_lock.py`](../tests/test_resource_lock.py) | Added Auto Sync integration-path tests for lock-before-Provider ordering, captured session use, commit-before-cache, exception rollback/release, lock contention, and failure cache preservation; added concurrent contention coverage for the helper contract. |
| `docs/PLAYER_SQUAD_AUTO_SYNC_STEP_1_RUNTIME_BLOCKER_FIX_REPORT.md` | This report. |

No other files were changed for this task. Pre-existing modified and untracked files were preserved.

## 4. Exact Implementation Changes

- Kept `run_with_resource_lock()`'s established zero-argument callback API unchanged.
- Changed Auto Sync's callback to `sync_and_commit()` with no parameters; it closes over the still-open `AsyncSession`.
- Moved the Provider collection call into that callback, after lock acquisition. The Team eligibility check is repeated while locked and before Provider collection.
- Revalidates claim ownership/generation after collection and before persistence.
- Removed the separate pre-lock `COMMITTING` commit. The state transition and Player/Membership changes now participate in the persistence transaction and are committed together.
- Added one rollback boundary around the lock operation for exceptions, including cancellation. The lock helper itself remains transaction-neutral and does not commit or roll back.
- Retained success-only cache invalidation after commit. Provider or PlayerSync failures do not invalidate the cache.
- Preserved claim, lease, token, retry, stale-claim, ineligible-Team, and lock-conflict workflows.

## 5. Tests Executed

Final focused command:

```text
D:\fover_backend\venv\Scripts\python.exe -m pytest -q tests\test_resource_lock.py tests\test_squad_photo_sync.py tests\test_squad_auto_sync_service.py tests\test_transaction_ownership.py
```

Result: **54 passed, 8 warnings**.

Warnings were existing pytest configuration/Pydantic deprecation warnings. The suite uses fake sessions and does not connect to or write to `fover_db`; no isolated PostgreSQL test database was configured or used.

Additional checks:

- `python -m compileall -q app\services\squad_auto_sync_service.py tests\test_resource_lock.py tests\test_squad_photo_sync.py` — passed.
- `git diff --check` — passed.
- Ruff — not run; Ruff is not installed in the existing virtual environment, and no dependency was installed.

An exploratory broader run including `tests\test_phase5_transaction_cache_verification.py` produced 6 failures in that ignored test file because its `FakeDB` does not implement `execute()`, which the real Resource Lock helper requires. The other 70 tests in that invocation passed. The file is excluded by the repository's existing `tests/*` ignore rule and was not changed; transaction/cache ordering is covered by the passing Squad Manual Sync tests and the added Auto Sync tests.

## 6. Regression Results

- **Resource Lock callback contract:** PASS — existing no-argument callbacks remain supported; Auto Sync uses a no-argument closure that calls persistence with the captured lock-session.
- **Successful Auto Sync flow:** PASS in focused fake-session test — lock acquisition precedes Provider call; PlayerSync uses the lock session; commit precedes cache invalidation.
- **Callback exception:** PASS in focused fake-session test — the callback scope exits, one explicit rollback is performed, the exception propagates, and cache is not invalidated.
- **Lock contention:** PASS in focused fake-session test — Provider is not called, the callback does not run, and the session is rolled back.
- **Provider and persistence failure cache behavior:** PASS in focused tests — neither path invalidates cache.
- **Manual Squad Sync:** PASS — existing route-level success, error rollback, conflict, failed sync, and cache-ordering tests pass; the route retains its zero-argument callback.
- **Generic concurrent acquisition:** PASS in a deterministic contention simulation. Real PostgreSQL advisory-lock concurrency was not exercised.

## 7. Remaining Risks and Verification Gaps

- No real PostgreSQL transaction, rollback, session-close, or advisory-lock contention test was run. The automated tests are no-database fake-session tests; a PostgreSQL test requires a separately verified isolated test database.
- No real Worker dispatch or Docker runtime synchronization was performed, by instruction. Auto Sync remains disabled and no service was restarted.
- The existing local database previously reported zero eligible Teams; this fix does not alter eligibility or configuration.
- Ruff was unavailable.
- The ignored Phase 5 transaction/cache test module has an incomplete lock-capable fake and was not modified.

No existing `fover_db` writes, migrations, Redis changes, Provider requests, Docker restarts, feature-flag changes, or Phase 1 Transfer Handling changes were made.

## 8. Manual Sync Compatibility

**PASS — source contract and focused route tests.** Manual Sync continues to use the unchanged zero-argument callback contract. Its lock scope, transaction commit/rollback behavior, and post-commit cache invalidation regression tests pass. No Manual Sync operation was issued against the running application.

## 9. Readiness for Next Runtime Verification

**Ready for a later bounded runtime verification of this callback fix, subject to operational prerequisites.** Do not treat this as proof of end-to-end operation: the existing Worker configuration, eligibility population, real Provider path, and PostgreSQL lock behavior must be independently verified before runtime execution. Auto Sync was not enabled, and this work stops at Step 1 as requested.
