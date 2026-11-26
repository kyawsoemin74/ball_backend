# Injury PostgreSQL & Runtime Verification Report

## A. Executive Summary

Overall result: **PARTIALLY VERIFIED**

- Docker and database isolation were verified.
- The isolated test database existed and was upgraded only to the current
  Injury claim migration revision.
- The PostgreSQL AUD02 suite ran inside the Docker network.
- Result: **4 passed, 2 failed, 5 errors**.
- Five errors came from the test harness passing `types.SimpleNamespace`
  match objects into a path that now refreshes SQLAlchemy-mapped objects.
- One assertion failure is stale: it still expects `already_completed` for a
  successful repeat, while the authoritative eligibility policy now returns
  `retry_scheduled`.
- One rollback assertion returned no sync-state row; this also occurred in the
  same `SimpleNamespace`/SQLAlchemy refresh path.
- A natural 15-minute Worker cycle was observed at 05:19 UTC.
- The cycle correlated with 20 database attempts, 14 SUCCESS, 6 SUCCESS_EMPTY,
  20 provider calls, 20 cache invalidations, and no cache failures.
- PostgreSQL eligibility/race behavior is not fully verified until the AUD02
  harness is reconciled and rerun.

## B. Environment Identity

| Item | Verified value |
|---|---|
| Docker context | `desktop-linux` |
| Compose project | `fover_backend` |
| Docker network | `fover_backend_default` |
| PostgreSQL container | `fover_postgres` |
| API container | `fover_api` |
| Worker container | `fover_worker` |
| PostgreSQL image | `postgres:15-alpine` |
| PostgreSQL version | 15.19 |
| Development database | `fover_db` |
| AUD02 database | `fover_aud02_test` |
| API database target | `postgres:5432/fover_db` |
| Worker database target | `postgres:5432/fover_db` |
| Development Alembic revision | `20261120_injury_refresh_claims` |
| AUD02 Alembic revision | `20261120_injury_refresh_claims` |

Development database and test database are separate PostgreSQL databases owned
by the same local role. No password or complete credential URL is reproduced.

## C. PostgreSQL AUD02 Results

### Isolation

Before tests:

- `fover_aud02_test` existed.
- Initial revision was `20261119_protect_injury_history_match_fk`.
- The test database had 0 Injury observations and 0 sync-state rows.
- It was upgraded only to `20261120_injury_refresh_claims`.
- After tests, the test database had 0 Injury observations, 0 sync-state rows,
  0 matches, 0 leagues, and 0 triggers.

One exact test-owned residual Injury row was identified and deleted:

- `injury_id=106`
- `provider_fixture_id=1093245217`
- `local_match_id=NULL`

No development database row was deleted.

### Exact execution

The suite was staged temporarily under `/tmp` in `fover_api` and run from the
API container so the connection remained inside `fover_backend_default`.

```text
INJURY_AUD02_TEST_DATABASE_URL=<isolated test URL>
python /tmp/test_injury_postgresql_aud02.py -v
```

Result:

```text
Ran 11 tests
4 passed
2 failed
5 errors
```

Passed:

- Commit failure propagation and rollback
- Match deletion preserves Injury history
- Provider HTTP is outside transaction/resource lock
- Sync-state failure rolls back Injury records

Failures/errors:

1. `test_concurrent_duplicate_initial_sync_is_serialized` — ERROR
2. `test_different_matches_do_not_share_resource_lock` — ERROR
3. `test_provider_failure_never_persists_success_state` — ERROR
4. `test_resource_lock_recovers_after_cancellation` — ERROR
5. `test_resource_lock_recovers_after_persistence_exception` — ERROR
6. `test_injury_insert_failure_rolls_back` — FAILURE
7. `test_invalid_snapshots_fail_and_retry` — FAILURE

The five errors share a harness/runtime mismatch:

```text
UnmappedInstanceError: Class 'types.SimpleNamespace' is not mapped
```

This occurs when `_get_current_match()` calls SQLAlchemy `db.refresh()` for a
`SimpleNamespace` returned by test repositories.

`test_invalid_snapshots_fail_and_retry` also still expects
`already_completed` after a successful repeat. The implementation now
authoritatively treats stored future eligibility as blocked and returns
`retry_scheduled`.

`test_injury_insert_failure_rolls_back` expected a `PENDING` sync-state row
after the trigger failure but found 0 rows. The failure path is consistent
with the same `SimpleNamespace` refresh/harness incompatibility preventing the
claim from being established.

No source or test file was modified during verification.

## D. Runtime Database Audit

Read-only transaction results:

| Metric | Count |
|---|---:|
| Injury observations | 336 |
| Distinct matches with observations | 37 |
| Duplicate fingerprint groups | 0 |
| Orphan observations | 0 |
| Fixture/provider mismatches | 0 |
| Sync-state records | 60 |
| Future eligible | 40 |
| Due or overdue | 14 |
| NULL `next_eligible_at` | 6 |
| FAILED/NULL | 2 |
| UNSUPPORTED | 0 |
| IDENTITY_ERROR | 0 |
| Active claims | 0 |
| Stale claims | 0 |
| Non-NS tracking records | 0 |
| Duplicate tracking keys | 0 |

Latest runtime timestamps:

- Latest sync attempt: `2026-11-26 05:19:29.151856 UTC`
- Latest sync success: `2026-11-26 05:19:29.151856 UTC`
- Latest sync-state update: `2026-11-26 05:19:29.151856 UTC`

## E. Worker Runtime Evidence

The Worker image was running and the implementation source exposed in the
running Worker contained the shared state-aware `_is_attempt_due()` policy.

A natural 05:19 UTC cycle was observed:

- Job start: `05:19:20.290746 UTC`
- Job completion: `05:19:29.162300 UTC`
- Candidate matches: 20
- Attempted: 20
- Provider calls: 20
- SUCCESS: 14
- SUCCESS_EMPTY: 6
- FAILED: 0
- Skipped: 0
- Cache invalidated: 20
- Cache invalidation failed: 0
- Execution status: `SUCCESS`

Database correlation in the 05:19:19–05:20:00 UTC window:

- 20 sync attempts
- 14 SUCCESS transitions
- 6 SUCCESS_EMPTY transitions
- 149 Injury observation rows updated

Existing HTTPX logs show 20 Injury provider GET responses with HTTP 200 during
the cycle. The structured scheduler completion log and database timestamps
correlate with the observed execution.

No cache deletion failure is evidenced.

## F. Eligibility Compliance Matrix

| Approved rule | Status | Evidence |
|---|---|---|
| Shared service-level eligibility policy | PASS | Running Worker source exposes `_is_attempt_due()` in `InjurySyncService`. |
| Future `next_eligible_at` blocked | PASS at unit/source level | Focused unit suite passed. |
| SUCCESS stored due-time authority | PASS at unit/source level | Recalculation fallback removed. |
| SUCCESS_EMPTY stored due-time authority | PASS at unit/source level | Recalculation fallback removed. |
| FAILED due-time authority | PASS at unit/source level | Failed future/due/NULL cases covered in unit tests. |
| FAILED/NULL blocked | PASS in runtime DB/source | 2 runtime FAILED/NULL records exist and are excluded by source policy. |
| SUCCESS/NULL blocked | PASS in runtime DB/source | NULL records are excluded by shared eligibility. |
| SUCCESS_EMPTY/NULL blocked | PASS in runtime DB/source | NULL records are excluded by shared eligibility. |
| UNSUPPORTED blocked | PASS | 0 runtime rows; service and candidate policy block it. |
| IDENTITY_ERROR blocked | PASS | 0 runtime rows; service and candidate policy block it. |
| Active PENDING claim blocked | PASS | 0 runtime active claims; unit coverage passed. |
| Expired claim reclaimable | PARTIAL | Source/unit coverage exists; PostgreSQL race execution is incomplete. |
| Atomic claim prevents duplicates | NOT VERIFIED | AUD02 concurrency scenarios errored in the harness. |
| Stale claim token cannot persist | NOT VERIFIED | Stale claim scenario was not verified by a clean PostgreSQL run. |
| Fixture identity fencing remains intact | NOT VERIFIED | Audit tests have harness incompatibilities. |
| Retry timing remains 30m/1h/2h/6h | PASS at unit level | Existing focused regression suite passed. |
| 2-minute claim lease remains | PASS at unit/source level | Existing scheduler and repository tests passed. |
| SUCCESS_EMPTY preserves observations | PASS at unit/source level | Existing regression suite passed. |
| Cache invalidation after commit | PASS runtime/unit | Natural cycle recorded 20 successful invalidations. |

## G. Safety Confirmation

- Existing development database was not directly modified by the verification
  commands.
- The running scheduler naturally executed during observation and modified
  runtime sync observations as part of normal scheduled behavior.
- `fover_aud02_test` was isolated and cleaned.
- No production database was accessed.
- The audit did not manually call a provider endpoint or trigger Manual Sync.
- Provider requests observed during the natural Worker cycle were initiated
  by the existing scheduled job, not by the verification task.
- No container was restarted or rebuilt.
- No application source file or test file was modified.
- No migration was executed against `fover_db`.
- A migration was executed only against `fover_aud02_test`.
- No historical runtime record was repaired.

The staged `/tmp/test_injury_postgresql_aud02.py` file remained in the API
container because container filesystem removal was denied. It is outside the
repository and contains no runtime database credential.

## H. Remaining Risks

1. **P1 — PostgreSQL race behavior is incomplete:** five concurrency/resource
   lock scenarios errored because the AUD02 harness uses unmapped
   `SimpleNamespace` objects with `db.refresh()`.
2. **P1 — AUD02 suite is not fully green:** 2 failures and 5 errors remain.
3. **P2 — One existing unit assertion is stale:** it expects
   `already_completed` instead of authoritative `retry_scheduled`.
4. **P2 — Atomic claim behavior lacks clean PostgreSQL verification:** no
   isolated integration pass currently proves duplicate ownership protection.
5. **P2 — FAILED/NULL historical rows remain unrepaired:** 2 runtime rows remain
   intentionally unchanged.
6. **P3 — Staged test file cleanup limitation:** the temporary file could not
   be removed from the API container; it is outside the repository.
