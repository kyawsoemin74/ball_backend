# Injury AUD02 PostgreSQL Test Failure Root-Cause Audit

## A. Executive Summary

The previous run collected and executed 11 tests:

- **Passed:** 4
- **Failed:** 2
- **Errors:** 5

Root-cause assessment:

- One failure is a stale test expectation for the newly approved authoritative
  `next_eligible_at` behavior.
- One failure is a direct consequence of a test fixture returning
  `SimpleNamespace` instead of a SQLAlchemy-mapped Match.
- Five errors have the same test-fixture root cause:
  `StubMatchRepository` returns `SimpleNamespace`, but
  `InjurySyncService._get_current_match()` invokes `AsyncSession.refresh()`.
- No confirmed real application implementation defect is established by these
  7 unsuccessful outcomes.
- PostgreSQL connection, isolated database identity, migration revision,
  and schema compatibility were not the common cause.

The PostgreSQL claim-race behavior remains not fully verified because 5
concurrency/resource-lock scenarios did not reach claim acquisition.

## B. Individual Failure Analysis

| Test | Result | Root cause | Category | Evidence |
|---|---|---|---|---|
| `test_invalid_snapshots_fail_and_retry` | FAILED | Assertion expects `already_completed`, but authoritative future eligibility returns `retry_scheduled` | Test expectation incompatible with approved design | Line 478 traceback; implementation line 137 and 656 |
| `test_injury_insert_failure_rolls_back` | FAILED | `SimpleNamespace` match fixture fails SQLAlchemy refresh before claim or trigger INSERT | Test fixture/mock defect | Lines 254; `_get_current_match()` line 194; stub line 149 |
| `test_concurrent_duplicate_initial_sync_is_serialized` | ERROR | Unmapped `SimpleNamespace` is passed to `AsyncSession.refresh()` | Test fixture/mock defect | Traceback at service line 610; stub line 149 |
| `test_different_matches_do_not_share_resource_lock` | ERROR | Same `SimpleNamespace`/`refresh()` mismatch | Test fixture/mock defect | Traceback at service line 610; stub line 149 |
| `test_provider_failure_never_persists_success_state` | ERROR | Same `SimpleNamespace`/`refresh()` mismatch | Test fixture/mock defect | Traceback at service line 610; stub line 149 |
| `test_resource_lock_recovers_after_cancellation` | ERROR | Same `SimpleNamespace`/`refresh()` mismatch prevents provider barrier entry | Test fixture/mock defect | Traceback at service line 610; stub line 149 |
| `test_resource_lock_recovers_after_persistence_exception` | ERROR | Same `SimpleNamespace`/`refresh()` mismatch prevents persistence scenario | Test fixture/mock defect | Traceback at service line 610; stub line 149 |

## C. Detailed Root Causes

### C1. `test_invalid_snapshots_fail_and_retry`

**Result:** FAILED

**Expected behavior:** After the first successful sync, the second call returns
`already_completed`.

**Actual behavior:** The second call returned `retry_scheduled`.

**Exact failing line:** [`test_injury_postgresql_aud02.py:478`](D:/fover_backend/tests/test_injury_postgresql_aud02.py:478)

```python
assert duplicate.state == "already_completed"
```

**Relevant implementation:** [`InjurySyncService._is_attempt_due()`](D:/fover_backend/app/services/injury_sync_service.py:137)
now blocks a future stored `next_eligible_at` and does not recalculate it from
`last_success_at + refresh_interval`.

The first success persists a future eligibility timestamp. The second call
encounters that timestamp and returns `retry_scheduled` in
[`sync_initial_ingestion()`](D:/fover_backend/app/services/injury_sync_service.py:656).

The same outdated expectation appears at [`test_injury_postgresql_aud02.py:512`](D:/fover_backend/tests/test_injury_postgresql_aud02.py:512)
after the retry success path.

**Root cause:** Test expectation incompatible with the approved design.

**Reproducibility:** Reproduced in the complete container-network run.

**Application defect:** No. The result follows the approved authoritative
timestamp rule.

### C2. `test_injury_insert_failure_rolls_back`

**Result:** FAILED

**Expected behavior:** The trigger is expected to fire after an Initial
Ingestion claim, leaving one PENDING sync-state record and zero Injury
observations.

**Actual behavior:** The assertion at line 254 found zero sync-state records
rather than one.

**Exact failing line:** [`test_injury_postgresql_aud02.py:254`](D:/fover_backend/tests/test_injury_postgresql_aud02.py:254)

**Relevant fixture:** [`StubMatchRepository`](D:/fover_backend/tests/test_injury_postgresql_aud02.py:144)
returns:

```python
SimpleNamespace(...)
```

**Relevant application code:** [`InjurySyncService._get_current_match()`](D:/fover_backend/app/services/injury_sync_service.py:190)
calls `db.refresh(match, ...)` whenever `db.refresh` is callable.

**Traceback root:** `AsyncSession.refresh()` was passed
`types.SimpleNamespace`, producing:

```text
sqlalchemy.orm.exc.UnmappedInstanceError:
Class 'types.SimpleNamespace' is not mapped
```

Because this exception occurs before claim acquisition, the trigger is never
reached and no PENDING row is created.

**Database/transaction:** No PostgreSQL trigger or SQL transaction assertion
failed in this path. The failure occurred before the trigger-bearing INSERT.

**Root cause:** Test fixture/mocking defect.

**Reproducibility:** Reproduced in the original run.

**Application defect:** Not confirmed. The real repository contract returns a
SQLAlchemy `Match`; the test fixture violates that contract.

### C3. `test_concurrent_duplicate_initial_sync_is_serialized`

**Result:** ERROR

**Failing stage:** First worker never reached `provider_started`; it errored in
`_get_current_match()` before claim/provider work.

**Exact wait line:** [`test_injury_postgresql_aud02.py:684`](D:/fover_backend/tests/test_injury_postgresql_aud02.py:684)

**Relevant fixture:** `BlockingService` and `StubMatchRepository` at
[lines 662–669](D:/fover_backend/tests/test_injury_postgresql_aud02.py:662).

**Traceback:**

```text
SimpleNamespace -> db.refresh()
UnmappedInstanceError
```

**Root cause:** Test fixture/mock defect, not claim-concurrency or PostgreSQL
locking.

**Reproducibility:** Reproduced.

**Application defect:** Not established. Claim and advisory-lock assertions
were never reached.

### C4. `test_different_matches_do_not_share_resource_lock`

**Result:** ERROR

**Failing stage:** The first task reached `_get_current_match()` and failed
before resource-lock/reconciliation assertions.

**Exact source:** [`test_injury_postgresql_aud02.py:734`](D:/fover_backend/tests/test_injury_postgresql_aud02.py:734)

**Traceback root:** `SimpleNamespace` passed to `db.refresh()`.

**Root cause:** Test fixture/mock defect.

**Reproducibility:** Reproduced.

**Application defect:** Not established.

### C5. `test_provider_failure_never_persists_success_state`

**Result:** ERROR

**Failing stage:** Service setup reached `_get_current_match()` before the
controlled `FailedPreparationService` could execute.

**Exact source:** [`test_injury_postgresql_aud02.py:333`](D:/fover_backend/tests/test_injury_postgresql_aud02.py:333)

**Traceback root:** `SimpleNamespace` passed to `db.refresh()`.

**Root cause:** Test fixture/mock defect.

**Reproducibility:** Reproduced.

**Application defect:** Not established. The provider-failure persistence
branch was not exercised.

### C6. `test_resource_lock_recovers_after_cancellation`

**Result:** ERROR

**Failing stage:** Cancellation test waits for `entered_persistence` at
[`test_injury_postgresql_aud02.py:1064`](D:/fover_backend/tests/test_injury_postgresql_aud02.py:1064),
but `_get_current_match()` failed before persistence entry.

**Traceback root:** `SimpleNamespace` passed to `db.refresh()`.

**Root cause:** Test fixture/mock defect plus a timeout produced by the
fixture failure.

**Reproducibility:** Reproduced.

**Application defect:** Not established.

### C7. `test_resource_lock_recovers_after_persistence_exception`

**Result:** ERROR

**Failing stage:** The first sync call failed in `_get_current_match()` before
the `FailOnceRepository` persistence exception could execute.

**Exact source:** [`test_injury_postgresql_aud02.py:779`](D:/fover_backend/tests/test_injury_postgresql_aud02.py:779)

**Traceback root:** `SimpleNamespace` passed to `db.refresh()`.

**Root cause:** Test fixture/mock defect.

**Reproducibility:** Reproduced.

**Application defect:** Not established.

## D. Approved Design Compliance

### Eligibility

The implementation is consistent with the approved rules:

- SUCCESS/FAILURE/SUCCESS_EMPTY use non-NULL stored `next_eligible_at`.
- Future timestamps block provider work.
- Failed/NULL and success/NULL states are blocked.
- UNSUPPORTED and IDENTITY_ERROR are blocked.
- Active claims block duplicate processing.
- Denied eligibility is read-only and does not calculate or mutate scheduling
  fields.

The one invalid-snapshot assertion conflict is confirmed as a stale test
expectation:

- Actual: `retry_scheduled`
- Outdated expected: `already_completed`

This is not an application defect.

### Claim Protection

The source implementation preserves:

- 2-minute claim lease
- UUID claim token
- Fixture identity fencing
- Claim-token-fenced persistence
- PostgreSQL `ON CONFLICT` claim update

The original AUD02 run did not verify concurrent claim behavior because all
concurrency/resource-lock scenarios hit the `SimpleNamespace` fixture error
before claim acquisition.

## E. PostgreSQL Environment

### Docker

- Docker context: `desktop-linux`
- PostgreSQL container: `fover_postgres`
- Compose project: `fover_backend`
- PostgreSQL image: `postgres:15-alpine`
- PostgreSQL version: 15.19

### Test Database

- Database: `fover_aud02_test`
- Alembic revision: `20261120_injury_refresh_claims`
- Schema includes:
  - `match_injuries`
  - `match_injury_sync_states`
  - `matches`
  - `leagues`
- Development database: `fover_db`
- Test database is isolated at database level.

### Read-Only Final State

Verified with read-only SQL:

- 0 Injury observations
- 0 sync-state records
- 0 matches
- 0 leagues
- 0 active claims
- 0 future timestamps
- 0 NULL timestamps
- 0 test trigger count

No residual transaction state was found.

## F. Reproducibility

Reproduced from the preserved complete container-network output:

- All 5 `SimpleNamespace` errors
- The stale `already_completed` assertion
- The 0-row PENDING assertion

Individual reruns were not executed because the strict audit forbids state-
changing test execution. The original isolated run remains the exact
reproduction evidence.

## G. Recommended Fix Plan

### 1. Test fixture/mock fix — highest priority

Update `StubMatchRepository` behavior in
`tests/test_injury_postgresql_aud02.py` to return the actual SQLAlchemy `Match`
row from the isolated database rather than `SimpleNamespace`.

Alternatively, a fixture-level adapter can patch `_get_current_match()` safely,
but a real `Match` object better verifies the PostgreSQL path.

Affected tests:

- `test_concurrent_duplicate_initial_sync_is_serialized`
- `test_different_matches_do_not_share_resource_lock`
- `test_provider_failure_never_persists_success_state`
- `test_resource_lock_recovers_after_cancellation`
- `test_resource_lock_recovers_after_persistence_exception`
- `test_injury_insert_failure_rolls_back`

### 2. Test expectation update

Update both duplicate-call assertions in
`test_invalid_snapshots_fail_and_retry`:

- First duplicate after success: `retry_scheduled`
- Final duplicate after retry success: `retry_scheduled`

Provider call counts must remain unchanged.

### 3. Application code

No confirmed application fix is required for these 7 outcomes.

One optional defensive improvement would be to refresh only instances that are
mapped SQLAlchemy objects or to remove the blanket `db.refresh()` call. This
is not required for real repository behavior and should not be implemented
without a separate approved requirement.

### 4. Database/test environment

No database or migration fix is required:

- `fover_aud02_test` exists.
- Its revision matches the application claim-state migration.
- Required Injury tables exist.
- The database is isolated and currently clean.

### 5. No change required

- Retry schedule
- 2-minute lease
- UUID fencing
- `SUCCESS_EMPTY` observation preservation
- Commit/cache ordering
- Candidate invalid-state filtering

## H. Remaining Uncertainty

1. PostgreSQL concurrent claim behavior was not executed successfully.
2. PostgreSQL stale claim-token fencing was not independently proven by a
   green AUD02 run.
3. PostgreSQL fixture identity fencing was not reached in the 5 fixture-
   dependent error scenarios.
4. Individual test reruns were not executed to avoid prohibited state-changing
   operations during this audit.
5. No source or test change was made, so the stale assertion and mock defect
   remain.
