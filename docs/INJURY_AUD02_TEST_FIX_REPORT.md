# Injury AUD02 Test Fix Report

## 1. Confirmed Root Causes

The previous AUD02 run was affected by two test-harness problems:

1. `StubMatchRepository` returned `types.SimpleNamespace`, while
   `_get_current_match()` calls `AsyncSession.refresh()` for mapped ORM
   instances.
2. `test_invalid_snapshots_fail_and_retry` expected `already_completed` after
   a successful state still had a future stored `next_eligible_at`.

The PostgreSQL test fixture did not reach the trigger or provider phases in
several scenarios until the fixture was corrected.

## 2. Exact Test Files Changed

- `tests/test_injury_postgresql_aud02.py`

No application source file or production configuration file was changed.

## 3. Fixture Correction Details

`StubMatchRepository.get_by_id()` now executes a SQLAlchemy `select(Match)`
query and returns the seeded mapped ORM object matching:

- `local_match_id`
- `provider = api-football`
- `provider_fixture_id`

The fixture remains database-backed and allows
`AsyncSession.refresh()` to operate normally.

No provider request is used in place of real fixture data.

## 4. Assertion Correction Details

The repeated-sync assertions in
`test_invalid_snapshots_fail_and_retry` now expect:

- `retry_scheduled`

This matches the approved authoritative stored `next_eligible_at` policy.

Provider call-count assertions remain unchanged.

## 5. PostgreSQL Database Identity and Isolation

- Docker context: `desktop-linux`
- PostgreSQL container: `fover_postgres`
- PostgreSQL image: `postgres:15-alpine`
- Compose project: `fover_backend`
- Test database: `fover_aud02_test`
- Development database: `fover_db`
- Alembic revision: `20261120_injury_refresh_claims`
- Test database isolation: separate database
- Test database is not used by API or Worker runtime configuration

## 6. Exact AUD02 Command

The test module was staged temporarily in `fover_api` and executed from the
Docker network with the test database URL set to `fover_aud02_test`:

```text
docker cp tests/test_injury_postgresql_aud02.py fover_api:/tmp/test_injury_postgresql_aud02.py
docker exec fover_api sh -lc '
  cd /usr/src/app
  PYTHONPATH=/usr/src/app
  INJURY_AUD02_TEST_DATABASE_URL=<isolated test URL>
  python /tmp/test_injury_postgresql_aud02.py -v
'
```

The runner used Python's built-in `unittest`, because pytest is not installed
in the API container.

## 7. AUD02 Results

```text
Ran 11 tests in 1.224s

OK
```

- Passed: 11
- Failed: 0
- Errors: 0
- Unexpected skipped: 0

## 8. Regression Test Results

Four focused modules:

```text
tests/test_injury_sync_service.py
tests/test_injury_repository.py
tests/test_injury_sync_api.py
tests/test_scheduler_runtime.py
```

Result:

```text
94 passed, 4 warnings
```

Complete relevant Injury and scheduler suite:

```text
208 passed, 11 skipped, 4 warnings
```

The 11 host pytest skips are the PostgreSQL AUD02 module, which is guarded by
`INJURY_AUD02_TEST_DATABASE_URL` and was separately run successfully inside the
Docker network.

## 9. Compilation

```text
compileall tests/test_injury_postgresql_aud02.py
```

Result: **PASS**

## 10. Git Diff Check

```text
git diff --check -- tests/test_injury_postgresql_aud02.py
```

Result: **PASS**

The test file is untracked in the existing worktree, as were the pre-existing
Injury implementation and test files.

## 11. Test Database Cleanup

Final read-only verification:

- `fover_aud02_test`
- Revision: `20261120_injury_refresh_claims`
- Injury observations: 0
- Sync-state records: 0
- Matches: 0
- Leagues: 0
- Test triggers: 0

The temporary test module copied to `/tmp` in `fover_api` remained inaccessible
to the container cleanup command because its permissions/ownership prevented
removal. It is outside the repository and contains no credentials.

## 12. Safety Confirmation

- No application source code changed.
- No migration was executed against `fover_db`.
- No migration was executed by the test run because the test database already
  had the required revision.
- No historical development records were changed.
- No provider API request was initiated by the test correction task.
- No manual sync or scheduler trigger was initiated.
- No container restart or rebuild occurred.
- No production database was accessed.

## 13. Requirement Status

| Requirement | Status |
|---|---|
| SQLAlchemy Match fixture corrected | PASS |
| Outdated assertion corrected | PASS |
| Rollback trigger fixture reaches real PostgreSQL operation | PASS |
| All 11 AUD02 tests pass | PASS |
| Database isolation verified | PASS |
| Test database clean after run | PASS |
| Focused regressions pass | PASS |
| Complete relevant regression suite passes | PASS |
| Changed test compiles | PASS |
| Git diff check passes | PASS |
| No application source changed | PASS |
