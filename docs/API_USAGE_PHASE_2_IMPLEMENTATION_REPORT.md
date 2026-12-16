# API Usage Tracking — Phase 2 Implementation Report

**Implementation date:** 2026-12-15
**Mode:** Phase 2 implementation
**Final verdict:** **COMPLETE WITH TEST LIMITATIONS**

## 1. Implementation Summary

Phase 2 centralized attempt-level HTTP instrumentation was implemented inside
the existing `FootballAPIClient`.

The implementation adds:

- `ProviderRequestAttemptEvent`;
- a private `_execute_http_attempt()` transport boundary;
- one event per actual outbound HTTP attempt;
- attempt number and retry relationship;
- current attribution fields;
- endpoint identity and safe parameter fingerprint;
- HTTP status, outcome, failure category, retryability, and duration;
- fail-open synchronous or asynchronous attempt observer;
- existing public request contract preservation.

The implementation does not add:

- PostgreSQL persistence;
- Alembic migration;
- Prometheus metrics;
- Redis tracking;
- quota parsing;
- daily aggregation;
- admin API;
- alerting.

No live Provider request was made. No database, migration, Redis, container,
environment, credential, staging, commit, or Git history operation was
performed.

## 2. Files Created

No new source file was required.

The Phase 2 event representation and transport boundary are implemented in:

```text
app/services/base/football_client.py
```

The existing Phase 1 context module remains:

```text
app/services/provider_request_context.py
```

## 3. Files Modified

### Source

- `app/services/base/football_client.py`

### Tests

- `tests/test_football_api_client_diagnostics.py`

The test file is ignored/untracked by the current repository and was not
staged.

## 4. Actual HTTP Attempt Instrumentation Flow

The public client methods remain:

- `FootballAPIClient.request()`;
- `FootballAPIClient.request_with_metadata()`.

Both public methods now call:

```text
FootballAPIClient._execute_http_attempt()
```

The private executor:

1. reads current Phase 1 attribution;
2. creates an attempt ID;
3. records start time;
4. normalizes endpoint identity;
5. creates a parameter fingerprint;
6. performs one `httpx.AsyncClient.request()`;
7. records duration;
8. returns response or exception.

The public methods then:

1. classify the response or exception;
2. emit one `ProviderRequestAttemptEvent`;
3. preserve existing response/error behavior;
4. continue or stop the existing retry loop.

No higher-level Provider wrapper performs instrumentation.

## 5. Attempt Event Structure

`ProviderRequestAttemptEvent` contains:

- `attempt_id`;
- `logical_operation_id`;
- `retry_of_attempt_id`;
- `attempt_number`;
- `provider`;
- `method`;
- `endpoint`;
- `parameter_fingerprint`;
- `normalized_parameters`;
- `origin_module`;
- `origin_function`;
- `trigger_type`;
- `scheduler_job`;
- `correlation_id`;
- `request_id`;
- `started_at`;
- `duration_ms`;
- `http_status`;
- `outcome`;
- `failure_category`;
- `retryable`;
- `retry_attempted`;
- `transport_completed`;
- `retry_after`.

The event contains:

- normalized endpoint path only;
- allowlisted request parameters;
- SHA-256 parameter fingerprint;
- no API key;
- no authorization header;
- no full URL query string.

## 6. Retry Counting Behavior

Each actual `httpx` request attempt produces one event.

The event sequence for:

```text
attempt 1 -> failure
attempt 2 -> failure
attempt 3 -> success
```

is:

- attempt numbers `1`, `2`, `3`;
- retry relationships `None`, `A1`, `A2`;
- exactly three events.

The existing retry loops and retry policy are unchanged.

No event is emitted when:

- API key is missing;
- no outbound HTTP request is sent.

## 7. Attribution Integration

The attempt event reads the current Phase 1 context.

Missing context resolves to:

```text
origin_module = UNATTRIBUTED
origin_function = UNATTRIBUTED
trigger_type = OTHER
```

The current logical operation ID is retained across retries.

The event includes:

- scheduler job;
- API request ID;
- correlation ID;
- trigger type.

Concurrent tasks retain independent attribution.

## 8. Outcome Classification

The event outcome values are:

- `HTTP_SUCCESS`;
- `HTTP_ERROR`;
- `TIMEOUT`;
- `TRANSPORT_ERROR`;
- `INVALID_RESPONSE`.

Failure categories include:

- `http_error`;
- `rate_limit`;
- `timeout`;
- `transport_error`;
- `provider_error`;
- `malformed_json`.

The event distinguishes:

- transport completion;
- HTTP status;
- HTTP-level success/error;
- malformed response;
- timeout/connection failure.

## 9. Fail-Open Behavior

Attempt observation uses an optional observer:

```text
FootballAPIClient(attempt_observer=...)
```

The observer may be synchronous or asynchronous.

If:

- event construction fails;
- attribution extraction fails;
- attempt ID generation fails;
- observer raises;
- async observer fails;

the instrumentation catches the failure and logs only the exception category.

The original Provider response or exception is not replaced.

The request is not prevented from retrying.

## 10. Tests Executed

### 10.1 New mock-only attempt tests

Direct test-function execution:

```text
PHASE2_MOCK_TESTS_PASS=14
```

Covered:

- successful request event;
- failed HTTP request event;
- multiple retries;
- sequential attempt numbers;
- successful retry;
- timeout;
- non-retryable HTTP error;
- malformed JSON;
- missing attribution;
- API route attribution;
- scheduler attribution;
- concurrent attribution isolation;
- observer failure;
- attempt ID failure;
- attribution extraction failure;
- original exception preservation.

### 10.2 Existing client regression tests

Direct test-function execution:

```text
EXISTING_CLIENT_REGRESSIONS_PASS=4
```

Covered:

- exception diagnostics and sanitization;
- HTTP failure diagnostics;
- missing API key behavior.

### 10.3 Static verification

Passed:

- `python -m compileall -q` for the client and focused test file;
- `git diff --check` for the client;
- `git diff --no-index --check` for the test file.

### 10.4 Test guard limitation

The repository-wide pytest guard could not be satisfied because required test
environment values and audit-role credentials are unset.

The guard was not bypassed or weakened.

## 11. Backward Compatibility Review

Verified:

- public request method signatures remain unchanged;
- `FootballAPIClient.__init__` accepts optional keyword observer;
- existing callers without an observer remain compatible;
- authentication remains unchanged;
- timeout remains unchanged;
- retry count remains unchanged;
- retry delays remain unchanged;
- response payload contracts remain unchanged;
- metadata response contract remains unchanged;
- exception behavior remains unchanged;
- existing metrics behavior remains unchanged.

No cache, scheduler, API response, database, or migration behavior was changed.

## 12. Known Limitations

1. The observer is in-memory only; no persistence is implemented.
2. The repository-wide pytest guard remains unavailable.
3. No real Provider request was made.
4. Provider quota remains `UNKNOWN`.
5. Event callback execution is synchronous/async in-process only.
6. No Prometheus metric is added in this phase.

## 13. Final Verdict

**COMPLETE WITH TEST LIMITATIONS**

Centralized attempt-level instrumentation is implemented and verified with
14 focused mock-only tests and 4 existing client regression tests.

Every actual outbound attempt in both public client request paths is
instrumented once. Retry attempts receive sequential attempt numbers and
retry relationships. Phase 1 attribution is preserved. Instrumentation
failures are fail-open.

The repository-wide pytest guard could not be satisfied, but it was not
bypassed or weakened.
