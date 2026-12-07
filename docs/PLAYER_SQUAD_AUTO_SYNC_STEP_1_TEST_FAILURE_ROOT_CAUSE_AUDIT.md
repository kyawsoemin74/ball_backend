# Player Squad Auto Sync Step 1 — Test Failure Root Cause Audit

**Audit status:** `ROOT CAUSE AUDIT INCOMPLETE`  
**Scope:** Read-only investigation. No tests were run because the available test configuration does not identify a safe isolated database.

## A. Executive Summary

The prior implementation-session response reports a full-suite result of **55 failed, 1,380 passed, and 15 skipped**, a focused result of **90 passed**, and a migration upgrade/downgrade/re-upgrade that passed on an isolated database. Those are historical reported results only; the raw command output, interpreter used, test database identity, failed-case list, and tracebacks were not preserved in the accessible session history.

The historical number of unique failed test cases is **unknown**. A local `.pytest_cache/v/cache/lastfailed` file contains **81 test node IDs** and was last written on 2026-12-02. It has no failure messages or tracebacks and does not establish that those IDs belong to the reported 55-failure run. Therefore it is not used as the historical inventory.

The current process has no `DATABASE_URL` set. `app/db/__init__.py:10-15` falls back to `postgresql://fover_user:…@localhost:5432/fover_db`; no test-root `conftest.py` or global test database override was found. The repository has test-specific database variables for a few PostgreSQL suites, but those variables are also unset. Because `fover_db` is not verified as an isolated test database, reproducing the suite would violate the audit's safety rule and was not attempted.

| Classification | Confirmed case-level count |
|---|---:|
| A. Squad Auto Sync Regression | 0 established |
| B. Existing Backend Regression | 0 established |
| C. Pre-existing Failure | 0 established |
| D. Test Environment / Mock / Fixture Problem | 0 established |
| E. Independent Existing Bug | 0 established |
| F. Inconclusive | 55 reported failure entries remain untriaged; unique-case count unknown |

These are evidence-status counts, not a finding that none of the first five categories exist. The available evidence does not establish an individual test identity or root cause for any of the reported failures. The cached 81 node IDs are not counted as failures in the historical result.

## B. Complete Failure Inventory

The required case-by-case inventory cannot be reconstructed from available evidence. The only preserved baseline is an aggregate in the prior assistant response. It contains no test file, function, assertion, exception, or traceback. Recording specific cases or causes would be speculation.

| No. | Test File | Test Function | Failure | Category | Root Cause | Confidence |
|---:|---|---|---|---|---|---|
| 1–55 (aggregate only) | Not preserved | Not preserved | Reported aggregate: 55 failures; individual messages unavailable | F — Inconclusive at aggregate level only | Cannot identify or trace cases without the original test output; 55 is not verified as 55 unique cases | Low |

The cache-only inventory is separate evidence: 81 node IDs in `.pytest_cache/v/cache/lastfailed`, last written 2026-12-02. Pytest documents this cache as supporting `--lf`/`--ff` and the `cache` fixture (`.pytest_cache/README.md:1-8`). It does not retain tracebacks and cannot establish the run, command, or relationship to the reported baseline. Its 81 IDs are therefore not presented as the complete failure inventory.

## C. Root Cause Details

No individual failure can be traced to its test assertion or application code because the case list and traceback are unavailable. The following evidence was established:

1. **Historical result:** The implementation-session response records 55 failed, 1,380 passed, and 15 skipped, plus focused 90 passed. The raw execution output and command were not found in the repository or accessible session history.
2. **Runtime identity:** The current environment reports `D:\fover_backend\venv\Scripts\python.exe` and pytest 9.0.3. There is no evidence that these were the interpreter/version used for the historical run.
3. **Database safety:** `app/db/__init__.py:10-15` reads `DATABASE_URL` directly from the process environment and defaults to `fover_db`. `DATABASE_URL`, `TRANSFER_AUDIT_TEST_DATABASE_URL`, and `INJURY_AUD02_TEST_DATABASE_URL` are unset in the current process. The `.env` file contains a `DATABASE_URL` key, but its value was intentionally not read or disclosed; the default application database module does not itself load `.env`.
4. **No safe reproduction:** No isolated test database target is configured or verified. Full tests were not run, and no database, Provider, Redis, or service activity was initiated.
5. **Working tree/history:** The worktree was already dirty at audit start. The Squad Auto Sync checkpoint commit `fc0b578` records implementation changes, but no test output is embedded in that commit. Numerous other application, Player Transfer Handling, test, and documentation changes are present in the worktree, so an unrelated module name alone cannot prove a failure predates Auto Sync.
6. **Separate scheduler observation:** The prior implementation summary mentions a separate expanded invocation with three scheduler-test failures involving a fake scheduler rejecting `coalesce` on the existing injuries job. The exact test names, command, and tracebacks are unavailable; this observation cannot be matched to the 55 failures or classified as a confirmed root cause.

## D. Regression Assessment

- **Confirmed Squad Auto Sync regressions:** None established; no case-level evidence is available.
- **Confirmed existing backend regressions:** None established.
- **Confirmed pre-existing failures:** None established. An unrelated test module is not evidence that a failure predates the implementation.
- **Test environment/mock/fixture problems:** None established among the 55. The missing verified test-database configuration is a current audit/reproduction blocker, not proof that it caused the historical failures.
- **Independent existing bugs:** None established.
- **Inconclusive:** All 55 aggregate-reported failure entries remain untriaged; the count of unique tests is unknown. The cache's separate 81 node IDs are unresolved and not attributable to the reported baseline.

No conclusion is made about Player Transfer Handling Phase 1 compatibility or any particular Auto Sync subsystem, since no failing test or traceback could be tied to those changes.

## E. Dependency and Impact Analysis

The failures cannot be grouped by shared root cause because their identities and error messages are unavailable. It is unknown whether multiple entries share one defect, whether failures cascade from setup errors, or whether the reported total counts unique tests versus failure entries.

The Auto Sync checkpoint `fc0b578` changed Provider collection/accounting, PlayerSyncService integration, scheduler registration, state/repository behavior, and metrics. The dirty worktree also contains separate membership/transfer, API, and other changes. Without the historical test list and a trustworthy base revision, connecting any failure to one of these changes would be speculative.

## F. Recommended Fix Order

No fixes are recommended or implemented in this audit. Before Step 2:

1. Obtain the original pytest output or rerun the suite with a verified isolated database, preserving a JUnit/terminal log and exact interpreter/command.
2. Identify each failure and first resolve any confirmed data-integrity, transaction, or Transfer Handling compatibility regression.
3. Then address confirmed Worker scheduling, concurrency, lease/recovery, and Squad snapshot correctness regressions.
4. Address confirmed unrelated backend defects only after attribution.
5. Finally handle test harness/mock incompatibilities, without weakening tests or changing mocks merely to obtain a pass.

## G. Remaining Evidence Gaps

- Exact historical pytest command, working directory, interpreter, and pytest/plugin versions.
- Verified historical test database URL/database identity and isolation procedure.
- Raw output, complete traceback, and test file/function for each reported failure.
- Whether 55 is the number of unique failed tests or failure entries.
- Reproduced full-suite result; reproduction was blocked to avoid using the `fover_db` fallback.
- Reliable test-by-test comparison with the pre-Auto-Sync baseline. The implementation and other changes are in a dirty worktree, and no raw failure artifacts were retained.
- Exact evidence for the separate scheduler-test observation noted above.
- Case-level verification of data safety, Player Transfer Handling compatibility, Worker concurrency/recovery, Manual Sync, GET behavior, and cache invalidation for each failed test.

## H. Final Verdict

`ROOT CAUSE AUDIT INCOMPLETE`

The historical aggregate is documented, but the absence of a trustworthy case inventory and tracebacks prevents the required per-failure root-cause analysis. A full-suite reproduction was not safe with the available database configuration.
