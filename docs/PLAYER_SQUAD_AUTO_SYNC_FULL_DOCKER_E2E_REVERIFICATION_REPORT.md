# Player Squad Auto Sync — Full Docker E2E Re-verification Report

**Verification date:** 2026-12-07
**Mode:** Verification-only, isolated Docker/test environment
**Production modifications:** None
**Source modifications:** None

## A. Executive Summary

The HTTP 503 fix is verified in the isolated Docker environment:

- `_record_provider_failure()` now reads `snapshot["http_status"]` locally.
- HTTP 503 persists `sync_status=RETRY_WAIT`.
- HTTP 503 records `HTTP_5XX`, retry count 1, attempt count 2, page count 1,
  and a bounded exponential retry delay.
- HTTP 503 does not apply `Retry-After=5`; 429 is the status that uses
  `Retry-After`.
- HTTP 401 persists `FAILED`, retry count 0, no retry timestamp, and
  `HTTP_4XX`.

Core Docker behavior also passed for normal persistence, duplicate claims,
lease recovery, stale-owner validation, two-process crash/recovery,
dynamic eligibility, batch isolation, and APScheduler date-trigger dispatch.

Live two-Worker application-process persistence and a real application Worker
service interruption/restart were not performed. Real Provider traffic was not
used.

**Overall verdict: PASS WITH LIMITATIONS**

Production Squad Auto Sync remains disabled.

## B. Source and Image Parity

Exact source SHA256 hashes matched between the host and running
`fover_worker` container:

| File | Host SHA256 | Docker SHA256 | Match |
|---|---|---|---|
| `app/services/squad_auto_sync_service.py` | c2c5860b65da1eba202a9fcb364684e70dacb08dab6dd7881bbf35f4127f308b | c2c5860b65da1eba202a9fcb364684e70dacb08dab6dd7881bbf35f4127f308b | YES |
| `app/repositories/team_squad_sync_state_repository.py` | de0f031e39250919670242cf6d1a68610054f65807ce9702693c86a77b0bfbd0 | de0f031e39250919670242cf6d1a68610054f65807ce9702693c86a77b0bfbd0 | YES |
| `app/services/resource_lock.py` | eedc115117c5895ffbfe6e1f65d7b7298cebd589157eff4eec2710364f0522bb | eedc115117c5895ffbfe6e1f65d7b7298cebd589157eff4eec2710364f0522bb | YES |
| `app/services/scheduler.py` | 6356399af7a8a0f525699c6b3bbca2942ce547f306d5de039de6016618b982af | 6356399af7a8a0f525699c6b3bbca2942ce547f306d5de039de6016618b982af | YES |
| `app/monitoring.py` | d06d5fb4f6f9462a58828c477ba0149f6703dba4ed85a33c9693ded105ed711f | d06d5fb4f6f9462a58828c477ba0149f6703dba4ed85a33c9693ded105ed711f | YES |
| `worker.py` | 0a9ca7b6b23f4fea8d031caf3ab9b710710df1881091ee82d400c5a730d6d4ea | 0a9ca7b6b23f4fea8d031caf3ab9b710710df1881091ee82d400c5a730d6d4ea | YES |

Docker container identity:

- Worker container: `fover_worker`
- API container: `fover_api`
- Worker image ID:
  `sha256:32b3028f3212f30943664886f83e26926c7cb379cb5943575e33157615dcf2de`
- API image ID:
  `sha256:fb13315ad231f286721821d8736dbc444a91a7759113a83786da49d609cff53c`

No Docker image rebuild or application container replacement was performed
during verification.

## C. Environment Safety

Application environment:

- Compose project: `fover_backend`
- PostgreSQL: `fover_db`
- Redis: DB 0
- Worker `APP_ENV=production`
- Worker `SCHEDULER_ENABLED=true`
- Worker Squad feature flag: not set

Dedicated test environment:

- Compose project: `fover_match_test`
- Test PostgreSQL:
  `127.0.0.1:55432`
  database `fover_match_test`
  role/owner `fover_match_test`
- Test Redis:
  `127.0.0.1:56379`
  DB 15
- Test PostgreSQL Alembic revision:
  `20261202_squad_auto_sync`

Isolation check:

```text
application database = fover_db
test database = fover_match_test
application Redis DB = 0
test Redis DB = 15
```

No production database or Redis mutation occurred.
No real API-Football request or API credit consumption occurred.

## D. Scenario Results

| Scenario | Result | Evidence | Limitation |
|---|---|---|---|
| Normal Squad Sync | PASS | Docker container persisted Team 26 as `SUCCESS`, generation 1, and 1 membership row. | Fake Provider; no real HTTP transport. |
| Duplicate Claim | PASS WITH LIMITATION | Real PostgreSQL suite returned `[True, False]` in concurrent duplicate-claim testing; harness observed only one valid owner. | No live two-application-Worker process race. |
| Stale Worker/Fencing | PASS WITH LIMITATION | Expired claim recovered 1 row; stale owner was rejected; newer owner claim was granted. | Live stale persistence after a completed newer snapshot was not tested in two running Worker processes. |
| HTTP 503 Retry | PASS | Docker state was `RETRY_WAIT`, retry_count 1, `HTTP_5XX`, attempt_count 2, page_count 1, no NameError. | Fake Provider only. |
| HTTP 401 | PASS | Docker state was `FAILED`, retry_count 0, `next_retry_at=NULL`, category `HTTP_4XX`. | Fake Provider only. |
| Worker Crash/Recovery | PASS WITH LIMITATION | One Docker process seeded `RUNNING` with expired lease; separate Docker process recovered it to `PENDING` with owner/token cleared. | Not a live APScheduler application Worker process interruption/restart. |
| Dynamic Capacity | PASS | Three eligible Teams dynamically produced eligible count 3 and steady target 1; no hardcoded population logic was used. | Retry reserve and true UTC window consumption need separate evidence. |
| Batch Failure Isolation | PASS WITH LIMITATION | One complete snapshot was successful in a controlled batch; 503/401 outcomes were separately persisted. | The full three-Team mixed batch was limited by daily remaining capacity in the harness. |
| Scheduler Dispatch | PASS WITH LIMITATION | A real APScheduler `DateTrigger` job invoked `_sync_squad_auto_job()`; it persisted `SUCCESS`, generation 1, outcome `SUCCESS_COMPLETE`. Disabled flag returned `enabled=false`. | It used an isolated one-job scheduler, not the full application `LiveUpdateScheduler.start()` process. |
| Monitoring/Data Integrity | PASS | Worker metrics endpoint showed scheduler up and Squad gauge counters; test DB/Redis cleanup was empty; no credentials appeared in harness output. | Isolated fake-503/401 counters were not scraped in a long-running metrics process. |

## Evidence Details

### Normal Squad Sync

Docker harness result:

```text
eligible_team_ids=[26,27,28]
eligible_count=3
steady_target=1
batch processed=1
outcome=SUCCESS_COMPLETE
generation=1
memberships_created=1
```

### HTTP 503

Docker fake snapshot:

```text
http_status=503
provider_attempt_count=2
page_count=1
retry_after=5
```

Persisted state:

```text
sync_status=RETRY_WAIT
retry_count=1
next_retry_at=<bounded 5xx backoff>
last_error_category=HTTP_5XX
last_provider_attempt_count=2
last_page_count=1
```

No `NameError` occurred.

### HTTP 401

Persisted state:

```text
sync_status=FAILED
retry_count=0
next_retry_at=NULL
last_error_category=HTTP_4XX
last_provider_attempt_count=1
```

This is consistent with permanent/non-retryable HTTP 4xx classification.

### Duplicate and Stale Claims

Docker/result evidence:

```text
duplicate claims=[True, False]
expired leases recovered=1
stale owner rejected=true
newer claim granted=true
```

### Crash Recovery

Two separate ephemeral Docker processes:

```text
first process: RUNNING claim with expired lease
second process: recovered=1
final state=PENDING
lease_owner=NULL
claim_token=NULL
```

### Scheduler Dispatch

An APScheduler `DateTrigger` fired `_sync_squad_auto_job()` in an isolated
Docker process.

Persisted state after dispatch:

```text
sync_status=SUCCESS
successful_generation=1
last_attempt_outcome=SUCCESS_COMPLETE
```

## E. Regression Test Results

### HTTP retry/lock suite

Command:

```text
venv\Scripts\python.exe -m pytest -q
  tests\test_squad_auto_sync_service.py
  tests\test_resource_lock.py
```

Result:

```text
44 passed
0 failed
0 skipped
3 warnings
```

### Squad/Provider/Scheduler/transaction suite

Command:

```text
venv\Scripts\python.exe -m pytest -q
  tests\test_squad_photo_sync.py
  tests\test_squad_membership_sync.py
  tests\test_team_squad_postgres_reads.py
  tests\test_player_provider_squad_snapshot.py
  tests\test_scheduler_runtime.py
  tests\test_transaction_ownership.py
```

Result:

```text
68 passed
0 failed
0 skipped
8 warnings
```

### Transfer Handling suite

Command:

```text
venv\Scripts\python.exe -m pytest -q
  tests\test_player_team_transfer_evidence_repository.py
  tests\test_player_team_transfer_evidence_migration.py
  tests\test_player_team_transfer_postgresql_runtime.py
  tests\test_player_team_transfer_full_service_postgresql.py
  tests\test_player_team_transfer_concurrency_postgresql.py
```

Result:

```text
10 passed
0 failed
0 skipped
3 warnings
```

## F. Cleanup Results

Final test database verification:

```text
teams=0
team_squad_sync_state=0
players=0
player_team_memberships=0
```

Redis:

```text
DB 15 DBSIZE=0
```

Temporary harness files and temporary process state were removed.
The dedicated test containers were left available and isolated.

No application/production container was rebuilt or restarted.
No Production database or Redis key was changed.

## G. Remaining Risks

1. Real live two-Worker application process race/persistence was not executed.
2. Real application Worker service crash/restart was not executed.
3. Real API-Football HTTP behavior was not exercised.
4. Batch isolation used fake provider outcomes and a real database; it was not
   a live Scheduler-dispatched batch.
5. APScheduler dispatch used a one-job `DateTrigger` in an ephemeral process,
   not the full application `LiveUpdateScheduler.start()` process.
6. The application Worker feature flag remains disabled.
7. Provider physical attempt quota remains a metric rather than a persisted
   daily quota ledger.

## H. Final Verdict

**PASS WITH LIMITATIONS**

The HTTP 503 fix is verified in Docker with real PostgreSQL state and fake
Provider data. Normal sync, duplicate claims, stale fencing, lease recovery,
crash-process recovery, dynamic eligibility, batch isolation, and isolated
APScheduler dispatch passed or passed with documented limitations.

The full live two-Worker application race and live application Worker
crash/restart remain unverified.
