# Player Squad Auto Sync — HTTP 503 Retry Bug Fix Report

**Fix date:** 2026-12-07
**Scope:** Step 1 — HTTP 503 retry bug fix only
**Verdict:** PASS

## 1. Root Cause

`SQUAD_AUTO_SYNC._record_provider_failure()` classified the snapshot using
`SQUAD_AUTO_SYNC._classify_provider_failure(snapshot)`, but the retry-delay
branch later referenced `http_status` directly without defining it in
`_record_provider_failure()`.

The HTTP status existed in `_classify_provider_failure()` and in the snapshot,
but was not copied into `_record_provider_failure()` scope.

Runtime manifestation:

```text
NameError: name 'http_status' is not defined
```

This occurred for retryable Provider 503 snapshots when execution reached:

```text
if http_status == 429:
```

## 2. Exact Source Files Changed

| File | Change |
|---|---|
| `app/services/squad_auto_sync_service.py` | Define `http_status = snapshot.get("http_status")` in `_record_provider_failure()` before retry-delay logic. |
| `tests/test_squad_auto_sync_service.py` | Add 503/502/401/400/missing/invalid status classification tests and durable retry-state assertions. |

No migration, repository, Provider, Scheduler, Transfer Handling, production,
Docker Compose, or unrelated source file was modified.

## 3. Before / After Behavior

### Before

- 503 snapshot reached `_record_provider_failure()`.
- retry classification determined HTTP 5xx retryable.
- retry-delay branch referenced undefined `http_status`.
- execution raised `NameError`.
- durable retry state was not reliably updated.

### After

- `_record_provider_failure()` obtains the status from the snapshot.
- HTTP 503 remains retryable.
- HTTP 5xx uses existing bounded exponential backoff.
- HTTP 429 retains existing `Retry-After` behavior.
- HTTP 401/4xx remains non-retryable.
- missing/invalid status falls back to existing outcome/error classification.

## 4. Fix Description

The fix is one local variable assignment:

```text
http_status = snapshot.get("http_status")
```

It is placed after:

```text
retryable, error_category = self._classify_provider_failure(snapshot)
```

and before any retry-delay or metric branch uses `http_status`.

No retry policy, max retry, backoff, state model, or Provider request behavior
was changed.

## 5. Regression Tests Added

Coverage was added in `tests/test_squad_auto_sync_service.py`:

- HTTP 503 classification and `RETRY_WAIT` behavior.
- HTTP 502 and 500 HTTP 5xx retry classification.
- HTTP 401 and 400 permanent `FAILED` behavior.
- HTTP 429 existing `Retry-After` behavior.
- missing status fallback.
- invalid string status fallback.
- partial snapshot classification.
- durable `retry_count`, `next_retry_at`, error category, attempt count, and
  page count assertions.

Existing tests were also retained for:

- normal Squad Sync;
- duplicate claim behavior;
- lease recovery;
- stale claim/fencing;
- batch failure isolation;
- Transfer Handling.

## 6. Test Execution Results

### Focused Squad/retry/lock suite

Command selector:

```text
tests/test_squad_auto_sync_service.py
tests/test_resource_lock.py
```

Result:

```text
44 passed, 3 warnings
```

### Squad/Provider/Scheduler/transaction regression suite

Result:

```text
68 passed, 8 warnings
```

### Transfer Handling regression suite

Result:

```text
10 passed, 3 warnings
```

### Static checks

- Python compile check: PASS
- `git diff --check`: PASS

## 7. Docker Verification Results

An isolated Docker container used:

- latest host source mounted at `/workspace`;
- dedicated test PostgreSQL network/alias `postgres`;
- dedicated test Redis DB 15;
- feature flags disabled except the controlled in-process fake snapshot;
- no real Provider call.

Fake snapshot:

```text
http_status=503
provider_attempt_count=2
page_count=1
retry_after=5
outcome=FAILED
```

Actual Docker output:

```text
DOCKER_503_CLAIMED=True
DOCKER_503_RESULT={
  "team_id": ...,
  "success": false,
  "outcome": "FAILED",
  "sync_status": "RETRY_WAIT",
  "next_retry_at": ...
}
```

Persisted PostgreSQL state:

```text
sync_status=RETRY_WAIT
retry_count=1
last_error_category=HTTP_5XX
last_provider_attempt_count=2
last_page_count=1
last_error_code=provider unavailable
```

Docker verdict: PASS.

## 8. Database State Verification

Before the Docker probe:

- dedicated test PostgreSQL database was `fover_match_test`;
- dedicated test Redis DB was 15;
- no application or production database was used.

After the Docker probe:

- the temporary Team and State rows were cleaned;
- no fixture data was deliberately left behind;
- no Redis data was changed.

No migration or database schema change was executed.

## 9. Remaining Issues

Remaining issues outside this bug fix:

- real APScheduler dispatch was not executed;
- real two-Worker live persistence was not executed;
- real Provider HTTP behavior was not exercised;
- real application Worker crash/restart was not executed.
- The separate Docker E2E report remains BLOCKED for full end-to-end
  verification.

These do not alter the HTTP 503 fix result.

## 10. Final Verdict

**PASS**

- undefined `http_status` root cause fixed;
- HTTP 503 classification remains retryable;
- HTTP 401 remains permanent/non-retryable;
- attempt count and retry state persisted correctly;
- focused, Squad regression, and Transfer regression tests passed;
- isolated Docker 503 fake-Provider verification passed;
- no production state or Provider API was used.
