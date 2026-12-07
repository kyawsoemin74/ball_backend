# Fover Squad Auto Sync — Existing Docker End-to-End Verification

**Final verdict: `FAIL`**

The current existing-database execution was **blocked**: the real Worker has Auto Sync disabled and `fover_db` has no eligible Teams. No job or Provider request was triggered against the existing database. Separately, the current source still contains the callback signature defect that a previous isolated local scheduler run reproduced as a `TypeError`. That is a confirmed critical failure, so the overall verdict is `FAIL`, not a successful end-to-end verification.

This report distinguishes the existing-`fover_db` observations from that prior isolated runtime failure. No successful sync is claimed.

## 1. Verified Docker Environment and Service Identities

**PASS — local Docker environment identified.**

Evidence collected on 2026-12-04:

- Docker context: `desktop-linux`.
- Compose project: `fover_backend`; Compose file: `D:\fover_backend\docker-compose.yml`; working directory: `D:\fover_backend`.
- Containers `fover_api`, `fover_worker`, `fover_postgres`, and `fover_redis` have Compose labels matching this project and are attached to `fover_backend_default`.
- PostgreSQL image: `postgres:15-alpine`; Redis image: `redis:7-alpine`. PostgreSQL and Redis use the existing Compose volumes `fover_backend_postgres_data` and `fover_backend_redis_data`.
- All four containers were healthy/running at inspection time. None was restarted.

`APP_ENV=production` is set inside the local application containers. It was not used alone to infer environment identity; the Docker context, Compose project, container labels/network, and live database identities were also checked.

## 2. Confirmed Database and Redis Targets

**PASS — API and Worker targets confirmed with read-only application sessions.**

Both `fover_api` and `fover_worker` ran `SET TRANSACTION READ ONLY` and queried `current_database()` and `current_user`:

| Service | Database | Database user | Redis target |
|---|---|---|---|
| API | `fover_db` | `user` | `redis://redis:6379/0` |
| Worker | `fover_db` | `user` | `redis://redis:6379/0` |

The PostgreSQL container is `fover_postgres`; its configured database is `fover_db`. The existing Alembic revision is `20261202_squad_auto_sync`. Redis DB 0 returned `DBSIZE=0` at inspection time. No Redis key was read by name or modified.

The code’s database connection is built from `DATABASE_URL` in [`app/db/__init__.py`](../app/db/__init__.py); the live application sessions above verify the actual target rather than relying solely on configuration text.

## 3. Existing Database and Table Baseline

Read-only inspection confirmed these existing tables: `teams`, `leagues`, `allowed_leagues`, `league_seasons`, `team_squad_sync_state`, `players`, `player_team_memberships`, and `player_team_transfer_evidence`.

| Record set | Existing count |
|---|---:|
| Teams | 133 |
| Players | 1,861 |
| Player-Team Membership rows | 70 |
| Current Membership rows | 70 |
| Team Squad Sync State rows | 2 |
| Transfer evidence rows | 0 |
| Sync State rows in `PENDING` | 2 |
| Live leases | 0 |
| Expired leases | 0 |

No business-row contents were returned, no record was changed, and no migration was run.

## 4. Actual Eligibility and Capacity

**PASS — actual eligibility calculation executed read-only; result is zero.**

The real `SquadAutoSyncService.get_capacity_and_backlog()` method returned `eligible_count=0`, `backlog_count=0`, and zero counts for never-synced, overdue, due, retry-due, retry-waiting, running, failed, and fresh candidates.

The database-backed eligibility breakdown was:

| Filter stage | Team count |
|---|---:|
| Teams total | 133 |
| API-Football Teams with positive numeric provider IDs | 133 |
| After Allowed League join | 133 |
| After API-Football League/provider-ID join | 133 |
| Matching Team season row, regardless of `current` | 133 |
| Matching Team season row with `current=true` | 0 |
| All `league_seasons` rows with `current=true` | 0 |

`TeamRepository.list_squad_auto_sync_candidates()` requires a matching current season row ([`team_repository.py`](../app/repositories/team_repository.py#L53)); the final current-season filter removes every Team. No Team, League, or season data was modified to manufacture eligibility.

Effective Worker capacity settings were refresh window 7 days, catch-up window 7 days, operational daily capacity 50, batch size 50, retry share 0.20, and lease duration 900 seconds. The returned steady/effective daily target, backlog, and capacity shortfall were all zero. `projected_cycle_days=0` is the empty-population calculation, not evidence of a completed cycle.

### Capacity enforcement concern (source-level)

`run_batch()` sets `batch_limit` to the minimum of batch size, current backlog, and `operational_daily_capacity` on **each invocation** ([`squad_auto_sync_service.py`](../app/services/squad_auto_sync_service.py#L367)). The scheduler runs hourly by default ([`config.py`](../app/core/config.py#L44), [`scheduler.py`](../app/services/scheduler.py#L662)). No persisted daily-consumption counter or equivalent daily gate was found in the inspected path. Therefore, the setting named “operational daily capacity” is a per-run bound in the current code, not a demonstrated per-day Provider request limit. No workload was processed, so operational impact was not measured.

At the observed settings, persistent backlog could allow up to 24 hourly batches of 50 Team operations in a 24-hour period (1,200 Team operations, before pagination or service-level retries). This is a source-derived upper scenario, not an observed request count or a Provider quota estimate.

## 5. Source Integration Findings

The intended path in current source is:

1. [`worker.py`](../worker.py#L16) starts `scheduler_service.start_scheduler()`; [`scheduler_service.py`](../scheduler_service.py#L13) starts the shared `LiveUpdateScheduler`.
2. [`scheduler.py`](../app/services/scheduler.py#L525) defines `_sync_squad_auto_job`; it exits early if `SQUAD_AUTO_SYNC_ENABLED` is false, otherwise acquires a PostgreSQL session advisory lock and calls `SquadAutoSyncService.run_batch()`.
3. [`SquadAutoSyncService.run_batch`](../app/services/squad_auto_sync_service.py#L367) performs stale-lease recovery, reads candidates/capacity, claims a Team, marks it running, and calls `PlayerProvider.collect_team_squad`.
4. [`PlayerProvider.collect_team_squad`](../app/providers/player_provider.py#L24) requests `GET /players/squads`, validates Team identity and pagination metadata, and collects pages through the reported total. The metadata client is called with `retries=0`; the collector has no separate retry loop for the same page. No page count was observed at runtime.
5. On a complete or empty snapshot, the service marks the state `COMMITTING`, then defines `sync_and_commit(db)` to validate the claim, call `PlayerSyncService.sync_team_squad`, commit, and invalidate the Team Squad cache after success.
6. [`PlayerSyncService.sync_team_squad`](../app/services/player_sync_service.py#L519) validates the snapshot and, inside a nested transaction, upserts Player records, calls `PlayerTeamMembershipService.record_complete_squad`, and records a successful generation. The outer Auto Sync callback owns the final commit.

This is a source trace only. The existing Worker never reached this path during the current verification because Auto Sync was disabled and the eligibility calculation returned zero.

## 6. Confirmed Critical Defect: Resource Lock Callback

**FAIL — defect reproduced previously; current source remains inconsistent.**

- [`run_with_resource_lock`](../app/services/resource_lock.py#L87) declares `operation` as a zero-argument callable and invokes `await operation()` at line 98.
- Auto Sync defines `sync_and_commit(db: AsyncSession)` and passes it directly to the helper ([`squad_auto_sync_service.py`](../app/services/squad_auto_sync_service.py#L508), lines 557–563).
- The helper does not pass the database session. The callback therefore raises `TypeError` if reached.
- A prior isolated local scheduler run executed this path and recorded the `TypeError` before Player persistence; the state remained at generation 0 / `COMMITTING` with a live lease. Details are in [the prior runtime report](./PLAYER_SQUAD_AUTO_SYNC_LOCAL_RUNTIME_VERIFICATION_REPORT.md). It used an isolated database and fake Provider, not the existing `fover_db` or the real Worker process.

In the current `fover_db`, the callback was not invoked. The source sequence performs Provider collection and commits `COMMITTING` before invoking the callback, so if an eligible Team reaches this path, Provider usage may occur before the failure and the claim may remain until lease recovery. This risk was not induced in the existing database.

## 7. Worker and Scheduler Runtime

| Check | Evidence | Result |
|---|---|---|
| Worker running | `fover_worker` healthy; `worker.py` starts scheduler and worker metrics | PASS |
| Scheduler started | Worker log records `SCHEDULER_STARTED` and job list at `2026-12-04 06:11:09 UTC` | PASS |
| Squad job registered | Startup log includes `sync_squad_auto`; scheduler registers hourly interval with `max_instances=1` | PASS |
| Worker Auto Sync enabled | Runtime setting `SQUAD_AUTO_SYNC_ENABLED=False` | BLOCKED |
| Auto Sync execution observed | No `SCHEDULER_JOB_STARTED job=sync_squad_auto` or `SQUAD_AUTO_SYNC_...` log found | BLOCKED |
| API scheduler enabled | Runtime setting `SCHEDULER_ENABLED=False` | PASS — Worker owns scheduler |

The Worker’s effective job interval is 3,600 seconds. Its Compose configuration sets `SCHEDULER_ENABLED=true` but does not override the Auto Sync default (`False`) in [`config.py`](../app/core/config.py#L44). No configuration was changed and no service was restarted.

The scheduler has a global PostgreSQL advisory lock for the Squad job. Team-level state claims use `SELECT ... FOR UPDATE`, and the resource lock uses transaction-scoped PostgreSQL advisory locking. These safeguards were inspected in source; multi-Worker exclusion was not runtime-tested.

## 8. Provider Requests and Snapshot Pagination

**BLOCKED — no real Provider request was made.**

- Provider key presence was checked as a boolean; its value was not displayed.
- No request was initiated by this verification. The Provider plan quota and remaining request budget are unknown.
- Source uses `GET /players/squads`; `collect_team_squad` requests page 1 without a `page` parameter and subsequent pages with `page=N`. It validates `paging.current`, `paging.total`, and a stable total across pages, and returns a partial/failure result for missing or inconsistent pagination metadata.
- Because `get_with_metadata(..., retries=0)` is used, each page has no client-level retry from this call. Failed snapshots are handled by the service’s later retry scheduling; the Worker’s configured maximum is 5, with a 900-second base delay and 86,400-second maximum. HTTP 429 may use `Retry-After`.
- No actual page count, request attempt count, response, 429, retry, or Provider persistence comparison was produced.

The previous isolated test used a fake Provider; it is not counted as real Provider integration evidence.

## 9. PostgreSQL Persistence and Redis Behavior

**BLOCKED — no Auto Sync persistence operation ran.**

The existing baseline remained 2 `PENDING` sync states with no live/expired leases. No claim, generation change, Player upsert, Membership reconciliation, transaction commit/rollback for a Squad, or cache invalidation was initiated against `fover_db`.

Source places cache deletion after the successful callback commit. That ordering was not exercised in this database. Redis DB 0 remained at zero keys; no cache entry was read or changed. Squad GET was not invoked.

## 10. Retry, Lease, and Recovery

**NOT VERIFIED at runtime.**

The current database has no active or expired leases, and both existing state rows are `PENDING`. No retryable/non-retryable response, HTTP 429, timeout, failed page, stale claim, lease expiry, Worker interruption, or `COMMITTING` recovery was induced.

Source implements row-locked claim creation and expired-lease recovery in [`team_squad_sync_state_repository.py`](../app/repositories/team_squad_sync_state_repository.py#L111). The service classifies partial/failed snapshots and 429 responses in [`squad_auto_sync_service.py`](../app/services/squad_auto_sync_service.py#L267). Those paths have not been verified against the existing database.

## 11. Manual Sync and Phase 1 Transfer Handling

**NOT VERIFIED at runtime.**

- Admin Manual Sync was not called. Source uses the same `"player_squad_photo"` resource-lock identity and a zero-argument callback compatible with the lock helper ([`admin_player_sync.py`](../app/api/admin_player_sync.py#L59)).
- Transfer evidence table exists and currently has zero rows. No PENDING evidence, transfer confirmation/cancellation, omission generation, or membership history case was exercised.
- `PlayerTeamMembershipService.record_complete_squad()` contains the Phase 1 transfer-evidence and membership reconciliation path ([`player_team_membership_service.py`](../app/services/player_team_membership_service.py#L491)); source inspection does not prove runtime compatibility.
- No Phase 1 rule or data was changed.

## 12. Monitoring and Observability

**PARTIALLY VERIFIED.**

- Worker metrics are exposed on port 8001 and the live metrics endpoint returned `fover_scheduler_up 1.0`.
- The current endpoint returned `fover_squad_auto_sync_eligible_teams 0.0`, `fover_squad_auto_sync_backlog_teams 0.0`, and zero values for complete snapshots, Provider attempts, HTTP 429s, and stale claims. This is consistent with the disabled job and empty eligible population; it is not proof of a successful run.
- No failed-counter sample was present because no Squad failure event was recorded by this Worker process.
- API metrics are disabled at runtime (`ENABLE_API_METRICS=False`); `app.main` only mounts the API metrics router when that setting is true.
- No actual Squad duration, success/failure, retry, lease recovery, or cache invalidation metric was generated.

Metric definitions are in [`monitoring.py`](../app/monitoring.py#L133); the Worker endpoint’s actual values were checked independently.

## 13. Tests and Failure Root Causes

**NOT VERIFIED — no test suite was run in this audit.**

- The historical report of 55 failed, 1,380 passed, and 15 skipped is not accompanied by its raw output, command, full tracebacks, or case list.
- The prior [test failure root-cause audit](./PLAYER_SQUAD_AUTO_SYNC_STEP_1_TEST_FAILURE_ROOT_CAUSE_AUDIT.md) is marked `ROOT CAUSE AUDIT INCOMPLETE`; it could not safely reproduce the suite or classify the 55 failures individually.
- No new test failure was generated here. The exact known runtime failure is the resource-lock callback `TypeError` described in Section 6, reproduced in the prior isolated scheduler run and still supported by current source.

No tests were run because this task required the existing shared database and did not provide an isolated test target; test execution could write to the configured database.

## 14. Remaining Blockers and Unverified Components

The existing-`fover_db` end-to-end execution is blocked by:

1. Auto Sync is disabled in the live Worker; changing persistent configuration or restarting it requires approval and was not authorized.
2. The real database has zero eligible Teams because no `league_seasons` row is marked current. Changing season or Team/League business data to force eligibility is prohibited.
3. The current callback mismatch is a known critical defect. Triggering it against the shared database could consume Provider requests and leave a `COMMITTING` claim/lease.
4. No bounded real Provider operation could be performed without an eligible Team and an approved enabled Worker path.

Accordingly, actual scheduler dispatch of Auto Sync, Provider responses, successful persistence, Redis invalidation, retry/recovery, multi-Worker behavior, Manual Sync conflicts, and Phase 1 runtime compatibility remain unverified in `fover_db`.

## 15. Data Protection

- Both application database identities were checked using read-only transactions; database inventory and eligibility checks also ran read-only.
- No database records or schema were changed; no migrations or fixtures were used.
- No Redis keys or databases were modified or flushed.
- No source, tests, configuration, or services were changed/restarted.
- No external Provider request was initiated.
- Existing dirty and untracked Git changes were preserved.

## 16. Final Verdict

**`FAIL`**

The current existing-`fover_db` execution itself is **BLOCKED** by the disabled feature flag and zero eligible Teams. However, the overall implementation has a confirmed critical defect: the current callback signature mismatch was reproduced in the prior isolated scheduler runtime and remains present in source. No end-to-end success against the existing database is claimed; the other runtime components listed as unverified require separate safe conditions and approval.
