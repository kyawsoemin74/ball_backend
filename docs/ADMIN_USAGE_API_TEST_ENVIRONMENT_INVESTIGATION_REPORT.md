# Admin Usage API — Test Environment and Exit Code 4 Investigation

**Investigation date:** 2026-12-16
**Scope:** pytest configuration, `.env.test`, isolated PostgreSQL/Redis,
guard behavior, collection and execution

## A. Executive Summary

The previous Exit Code 4 is **reproduced and confirmed**.

Actual root cause:

- `.env.test` is not loaded automatically.
- `pytest.ini` only loads `isolated_test_guard.py`.
- `isolated_test_guard.py` requires `APP_ENV=test` and all isolated database,
  Redis, and scheduler variables.
- Running pytest directly without loading `.env.test` causes the guard to
  fail at startup with:

```text
ERROR: Isolated test environment guard:
APP_ENV must be explicitly set to test.
```

This is a guard-enforced configuration failure, not an application import
failure or pytest collection failure.

Test environment status:

- `.env.test` exists.
- `.env.test` does not load automatically.
- Project virtual environment is correct.
- Isolated PostgreSQL containers are healthy.
- Redis DB 15 is healthy and empty.
- Primary and transfer databases are isolated and correctly identified.
- `isolated_test_guard.py` passes when `.env.test` is loaded explicitly.
- The relevant test pair collected 8 tests.
- The relevant test pair executed 8 passed, with exit code 0.

## B. Pytest Configuration Findings

### Python interpreter

Project pytest was executed with:

```text
D:\fover_backend\.venv\Scripts\python.exe
```

`python -m pytest --version` reported:

```text
pytest 9.1.0
```

The project virtual environment is present and usable.

### Pytest configuration

`pytest.ini` contains:

```text
[pytest]
asyncio_mode = auto
addopts = -p isolated_test_guard
```

This loads `isolated_test_guard.py` for every normal pytest invocation.

No `pyproject.toml` or `conftest.py` providing `.env.test` loading was found.

### Environment loading mechanism

There is no automatic `.env.test` loader in the project configuration:

- `app/core/config.py` uses `env_file=".env"`;
- `.env.test` is not a Pydantic settings source;
- pytest.ini loads no dotenv plugin;
- no `pytest-dotenv` configuration was found;
- no repository conftest loaded `.env.test`.

Therefore, `.env.test` requires explicit process-environment loading before
starting pytest.

### Test bootstrap behavior

The guard executes during pytest startup through `pytest_configure`.

It validates raw environment variables before collection.

The guard also imports application settings, database engine state, Redis
clients, PostgreSQL identities, Redis connectivity, and audit database
identities.

## C. Exit Code 4 Root Cause

Previous command:

```text
python -m pytest tests/test_admin_usage_api.py tests/test_provider_usage_report_service.py -q
```

Direct reproduction without loading `.env.test`:

```text
& 'D:\fover_backend\.venv\Scripts\python.exe' -m pytest --collect-only -q tests/test_admin_usage_api.py tests/test_provider_usage_report_service.py
```

Actual result:

```text
Exit code: 4
ERROR: Isolated test environment guard:
APP_ENV must be explicitly set to test.
```

Failure stage:

- pytest startup/bootstrap;
- isolated guard configuration;
- before test collection.

Not the root cause:

- pytest command syntax;
- virtual environment;
- pytest version;
- test imports;
- test collection;
- missing pytest plugin;
- Docker test containers.

The original failure is reproducible and the root cause is confirmed.

## D. Isolated Environment Verification

| Item | Expected | Verified Result | Status |
|---|---|---|---|
| `.env.test` | Exists and is explicitly loaded | Exists; not automatic | PASS WITH LIMITATION |
| Python interpreter | Project `.venv` | `D:\fover_backend\.venv\Scripts\python.exe` | PASS |
| PostgreSQL primary | `fover_match_test` on loopback | Database/role/owner `fover_match_test` | PASS |
| PostgreSQL transfer audit | `fover_transfer_audit_test` | Database/role/owner `fover_transfer_audit_test` | PASS |
| Redis | Loopback port 56379, DB 15 | PING PONG; DBSIZE 0 | PASS |
| Test guard | Enabled | `pytest.ini` loads guard; normal execution passed | PASS |
| Production DB access | No writes | No `fover_db` access or writes | PASS |

No password or connection URL is recorded in this report.

## E. Test Collection Results

### Without environment loading

Command:

```text
& 'D:\fover_backend\.venv\Scripts\python.exe' -m pytest --collect-only -q tests/test_admin_usage_api.py tests/test_provider_usage_report_service.py
```

Actual:

- exit code: `4`;
- collection count: `0`;
- startup guard error: `APP_ENV must be explicitly set to test`.

### With `.env.test` loaded explicitly

Method:

- read `.env.test` in the test process;
- set process environment values;
- remove `TEST_DATABASE_URL`;
- start pytest through the project virtual environment.

Actual:

- exit code: `0`;
- collection count: `8`;
- collection errors: `0`.

Collected tests:

- 5 `test_admin_usage_api.py` tests;
- 3 `test_provider_usage_report_service.py` tests.

## F. Test Execution Results

Original relevant test pair, with `.env.test` loaded explicitly:

```text
tests/test_admin_usage_api.py
tests/test_provider_usage_report_service.py
```

Actual:

- passed: `8`;
- failed: `0`;
- skipped: `0`;
- errors: `0`;
- exit code: `0`;
- 12 Pydantic/FastAPI warning groups.

Additional guarded execution also passed:

- 11 tests across Admin Usage/API/service/repository/PostgreSQL suite;
- 20 Phase 4/scheduler tests;
- 32 API Usage regression tests.

## G. Required Corrections

The correction should be limited to test invocation environment loading.

Required:

1. Load `.env.test` into the pytest process before starting pytest.
2. Keep `TEST_DATABASE_URL` unset.
3. Keep `APP_ENV=test`.
4. Keep scheduler variables explicitly disabled.
5. Preserve `pytest.ini` and `isolated_test_guard.py`.

No source-code or test modification is required for this environment issue.

Recommended command pattern:

```powershell
# Load D:\fover_backend\.env.test in the test process before pytest
& 'D:\fover_backend\.venv\Scripts\python.exe' -m pytest tests/test_admin_usage_api.py tests/test_provider_usage_report_service.py -q
```

The exact loader must occur in the same PowerShell process or as an explicit
Python wrapper before `pytest.main(...)`.

## H. Safety Confirmation

No application source, test, pytest configuration, `.env.test`,
PostgreSQL role, database record, Redis key, Docker container, or
production state was modified during this investigation.

The test execution used isolated databases. Redis DB 15 was PING-only and
was already empty.

No migration or production database write was performed.

## I. Final Verdict

**PASS WITH LIMITATIONS**

The Exit Code 4 root cause is verified: `.env.test` is not loaded
automatically, and direct pytest startup leaves `APP_ENV` and the isolated
guard values unset.

With `.env.test` explicitly loaded, collection succeeds and the relevant
tests execute successfully. The remaining limitation is the absence of an
automatic project test-environment loader.
