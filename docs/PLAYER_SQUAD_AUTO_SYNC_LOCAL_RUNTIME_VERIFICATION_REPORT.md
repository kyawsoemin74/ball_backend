# Fover Squad Auto Sync — Local Runtime Verification

**Final verdict: `FAIL`**

The isolated runtime job was enabled and dispatched by APScheduler with a deterministic fake Provider. It failed before Player persistence because the resource-lock helper invokes its callback without arguments, while the callback requires a database session. The attempt left a live `COMMITTING` claim with generation 0 and did not invalidate the cache. No source or test changes were made.

## 1. Executive Summary

| Area | Result |
|---|---|
| Local Docker environment | Verified: `desktop-linux`; Compose project `fover_backend`, working directory `D:\fover_backend` |
| Production isolation | Verified for test actions: a new local database and Redis logical DB 1 were used; existing `fover_db`, Redis DB 0, and the active API/Worker configuration were not changed |
| Existing Worker | Healthy; scheduler up and `sync_squad_auto` registered. Its effective flag remained false |
| Isolated scheduler dispatch | Executed once with the feature enabled only in the short-lived test process |
| End-to-end sync | **Failed** at the resource-lock callback with `TypeError` |
| Dynamic eligibility | Verified in the isolated database: newly added eligible Team discovered; ineligible Team excluded |
| Concurrency, recovery, retries, Manual Sync, Phase 1 transfer compatibility | Not verified |
| External Provider traffic from this audit | None; the scheduler test used an in-process fake Provider |

This is a **FAIL**, not merely blocked: the core enabled job executed and the primary workflow raised a confirmed exception.

## 2. Verified Local Environment

Evidence collected before test writes:

- Docker context: `desktop-linux`.
- Container Compose labels identify project `fover_backend`, working directory `D:\fover_backend`, and local network `fover_backend_default`.
- PostgreSQL and Redis are Compose services on that local network, not external hosts. PostgreSQL uses persistent volume `fover_backend_postgres_data`; Redis uses `fover_backend_redis_data`.
- Existing database inventory included `fover_db` and `fover_aud02_test`. The latter was not used. Redis reported 16 logical databases; Redis DB 1 had zero keys before testing.
- The running API and Worker report `APP_ENV=production`; the existing Worker had `SQUAD_AUTO_SYNC_ENABLED=False`. This production-mode configuration was not changed.
- A new, uniquely named database, `fover_squad_local_runtime_20261204`, was created in the verified local PostgreSQL container and migrated to Alembic head `20261202_squad_auto_sync`. The runtime process used this database and Redis DB 1 with a dedicated cache prefix.

After the test, the audit-created cache key was deleted (the second candidate key did not exist), Redis DB 1 returned to zero keys, and the audit-created database was dropped after confirming there were no remaining database connections. The existing `fover_db`, `fover_aud02_test`, Redis DB 0, and persistent volumes were not cleaned or modified.

## 3. Production Isolation Evidence

The test connection was explicitly set to:

```text
postgresql://<redacted>@postgres:5432/fover_squad_local_runtime_20261204
redis://redis:6379/1
```

The hostnames resolve to services on the local Compose network. The active application database `fover_db` and Redis DB 0 were not used for test data. The test process inherited `APP_ENV=production` from its container image, but its database URL and Redis index were explicitly overridden for that process only. No configuration was written back to either running service.

## 4. Worker Runtime Verification

**PASS — RUNTIME VERIFIED (existing process):** `fover_worker` was healthy, reported PostgreSQL/Redis dependency health as true at startup, and had `fover_scheduler_up=1`. Its startup log listed the scheduler jobs, including `sync_squad_auto`. The API’s scheduler setting was false; the Worker’s was true.

**Important distinction:** the existing Worker’s effective Auto Sync flag was false, so it did not run Squad synchronization. The enabled test dispatch ran in a short-lived Python process using the same local application image and `LiveUpdateScheduler` implementation; it did not enable or change the long-running Worker.

## 5. Scheduler Execution Verification

- **Existing Worker:** startup log verified `sync_squad_auto` registration. No execution was seen because its effective setting was false.
- **Isolated test scheduler:** the test created a `LiveUpdateScheduler`, started APScheduler, advanced only the `sync_squad_auto` job’s next run time, and waited for the scheduled callback. The job executed and logged a failure traceback.
- The isolated scheduler test used one eligible Team and one scheduled firing. It does not establish duplicate suppression across multiple Worker processes or a recurring cadence.

## 6. Dynamic Eligibility Verification

**PASS — RUNTIME VERIFIED, LIMITED SCOPE.**

In the isolated migrated database, the harness created an eligible Team and a Team whose season did not match a current `LeagueSeason`. The service reported one eligible Team and excluded the ineligible Team. After adding a second eligible Team, the same database-backed candidate query returned:

```text
eligible_count=2
eligible_team_ids=[990001, 990002]
new_team_discovered=true
ineligible_team_excluded=true
steady_daily_target=1
```

This verifies dynamic discovery and exclusion for the seeded cases. It does not verify a broad population, population removal, or long-term scheduling behavior.

## 7. End-to-End Squad Sync Verification

**FAIL — RUNTIME VERIFIED.**

The controlled test seeded one eligible Team and invoked the registered APScheduler job with `SQUAD_AUTO_SYNC_ENABLED=true` only in the ephemeral test process. A fake Provider returned a complete one-player snapshot. The workflow advanced through candidate selection, claim, `RUNNING`, fake snapshot collection, and the transition to `COMMITTING`, then failed before `PlayerSyncService` persistence.

Observed isolated database state after failure:

| Team | Generation | Status | Lease owner/token | Lease live | Player rows | Membership rows |
|---:|---:|---|---|---|---:|---:|
| 990001 | 0 | `COMMITTING` | Present | Yes | PlayerSyncService was not reached | 0 |

The preloaded test Redis cache entry remained after failure. The sync did not report a successful generation and did not write Player or membership rows.

## 8. Provider and Pagination Verification

- No real API-Football request was sent by this audit.
- The scheduled test supplied a deterministic fake snapshot in process; it did not validate HTTP transport, Provider pagination, API response comparison, or real request accounting.
- The failure occurred after the service’s `collect_team_squad()` call and before snapshot persistence. The harness terminated on the exception before printing its in-memory fake-call counter; an exact fixture-call count is therefore not claimed.
- Source inspection only: `PlayerProvider.collect_team_squad()` validates pagination metadata and sequentially advances pages (`app/providers/player_provider.py:24-271`).

## 9. Multi-Worker Concurrency Verification

**NOT VERIFIED.** Only one isolated scheduler process was used. No second Worker, overlapping claim, or concurrent database transaction was run. Atomic claims and advisory locks were not stress-tested.

## 10. Retry and Recovery Verification

**NOT VERIFIED.** No timeout, HTTP 429, server error, partial page, database error, retry exhaustion, or worker interruption was induced. The observed failed attempt left a live `COMMITTING` lease; automatic expiry/recovery was not run. No claim is made that the team recovered.

## 11. Manual Sync Coordination

**NOT VERIFIED.** No Admin Manual Sync request was made and no overlap was created. Source inspection shows Manual Sync uses the `player_squad_photo` resource lock (`app/api/admin_player_sync.py:59-100`), but runtime conflict behavior was not exercised.

## 12. Transfer Handling Compatibility

**NOT VERIFIED.** No PENDING transfer evidence, omission generations, cancellation, membership closure/opening, or historical membership behavior was exercised. Phase 1 rules were not changed.

## 13. Database and Redis Consistency

**FAIL — ISOLATED TEST EVIDENCE.**

- Successful generation remained 0.
- No Player or membership record for the fixture was persisted.
- The attempt status remained `COMMITTING` with a live lease.
- The callback raised before entering `PlayerSyncService`; no Player persistence ran. The isolated test database began empty.
- The cache entry remained present, consistent with the code not reaching the commit-and-invalidate callback.
- Cleanup removed the test-created cache key and dropped only the test database.

No existing database or Redis data was inspected or modified. GET Squad was not invoked because a cache miss can write to Redis.

## 14. Monitoring and Metrics

**PARTIAL — RUNTIME VERIFIED.**

- Existing Worker `/metrics` was reachable; `fover_scheduler_up=1`.
- The existing Worker had nonzero run counters for other jobs but no Squad Auto Sync attempts, consistent with its flag being false.
- The isolated scheduler invocation emitted the job failure traceback. Metrics from that short-lived test process were not exported to Prometheus.
- The previous runtime observation found Worker metrics scrapeable and the API Prometheus target returning 404 because API metrics were disabled while Prometheus still scraped `/metrics`. That configuration was not changed in this audit.

## 15. Dynamic Population Verification

**PASS — RUNTIME VERIFIED, LIMITED SCOPE** for eligibility discovery: the newly added eligible Team appeared in the live candidate query and the ineligible Team did not.

**NOT VERIFIED** for successful processing of the newly discovered Team: the core resource-lock callback failed before persistence, so the second Team was not run through an Auto Sync commit.

## 16. Failed and Unverified Scenarios

| Test ID | Objective | Expected | Actual | Result |
|---|---|---|---|---|
| ENV-01 | Verify local service targets | Local isolated targets known before writes | Docker context and Compose labels pointed to local containers; dedicated test DB and Redis DB 1 used | PASS |
| SCHED-01 | Execute registered job with feature enabled | Scheduled job runs | APScheduler dispatched `sync_squad_auto`; callback raised `TypeError` | FAIL |
| ELIG-01 | Discover eligible Team and exclude ineligible Team | Dynamic candidate query reflects current rows | Seeded eligible Team included; mismatched-season Team excluded | PASS |
| ELIG-02 | Discover a newly eligible Team | New Team enters candidate set without code change | Candidate set grew from one eligible to two | PASS |
| E2E-01 | Persist complete fixture snapshot and invalidate cache | Generation advances; Player/Membership persist; cache deleted | Callback failed before PlayerSyncService; generation 0; no rows; cache remained | FAIL |
| CONC-01 | Prevent duplicate processing across two Workers | One valid owner | Not run | NOT VERIFIED |
| REC-01 | Expire/recover failed claim | Team becomes processable without manual edits | Not run | NOT VERIFIED |
| MANUAL-01 | Coordinate Manual and Auto Sync | Shared lock prevents conflict | Not run | NOT VERIFIED |
| TRANSFER-01 | Preserve Phase 1 rules | Existing evidence/membership invariants hold | Not run | NOT VERIFIED |
| REDIS-01 | Ensure failure does not invalidate cache | Failed sync preserves cached payload | Test cache entry remained after callback error | PASS for this failure path only |

## 17. Runtime Evidence

The critical failure traceback:

```text
File "app/services/scheduler.py", line 547, in _sync_squad_auto_job
  return await SquadAutoSyncService().run_batch()
File "app/services/squad_auto_sync_service.py", line 558, in run_batch
  locked, result = await run_with_resource_lock(...)
File "app/services/resource_lock.py", line 98, in run_with_resource_lock
  return True, await operation()
TypeError: SquadAutoSyncService.run_batch.<locals>.sync_and_commit()
missing 1 required positional argument: 'db'
```

Source evidence confirms the mismatch:

- `sync_and_commit` is defined with a required `db` parameter: `app/services/squad_auto_sync_service.py:508`.
- It is passed as `operation` without arguments: `app/services/squad_auto_sync_service.py:557-563`.
- `run_with_resource_lock` declares a no-argument callback and calls `await operation()`: `app/services/resource_lock.py:87-101`.

The test database query independently confirmed `successful_generation=0`, `sync_status=COMMITTING`, non-null owner/token, live lease, and no Player/Membership rows for Team 990001. The test cache key contained the sentinel value before cleanup.

## 18. Remaining Defects and Risks

### Critical: Auto Sync cannot complete the resource-locked persistence callback

- **Root cause:** Callback signature mismatch between `sync_and_commit(db)` and `run_with_resource_lock()` calling `operation()` with no argument.
- **Runtime impact:** Enabled Auto Sync raises `TypeError` after snapshot collection and the status had already been committed as `COMMITTING`. This test left the lease/claim live, successful generation unchanged, no Player/Membership writes, and stale cache present.
- **Required fix:** Reconcile the callback contract so the locked callback receives/uses the correct session, then add a focused runtime regression test. **No fix was made.**

### Operational limitation: active long-running Worker has Auto Sync disabled

- Effective setting in the existing Worker is false. It is registered but dormant. The temporary test override did not change that Worker.
- No production-mode configuration was changed.

### Unverified high-impact paths

Multi-Worker claims, lease recovery, retry/429 behavior, database rollback, Manual Sync overlap, and Transfer Handling Phase 1 compatibility remain unverified. They must be retested after the callback defect is fixed and only in a dedicated local test environment.

## 19. Final Verdict

**`FAIL`**

The local, isolated scheduler dispatch reached the core Auto Sync path and failed deterministically at the resource-lock callback. The environment isolation and limited dynamic eligibility behavior were verified, but successful end-to-end persistence did not occur. No source code, tests, tracked configuration, active service, existing database, or existing Redis data was changed. The audit-created database and cache key were cleaned up. No external Provider request was initiated by this audit.
