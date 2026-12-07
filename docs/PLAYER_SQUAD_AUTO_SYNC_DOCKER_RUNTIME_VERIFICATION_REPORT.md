# Fover Squad Auto Sync — Existing Docker Runtime Verification

**Final verdict: `BLOCKED`**

The requested end-to-end execution was not run against the existing `fover_db`. The local Docker identity was verified and read-only baselines were collected. The live Worker has `SQUAD_AUTO_SYNC_ENABLED=False`, and the actual service eligibility query returns zero eligible Teams because there are no current `LeagueSeason` rows. Enabling or restarting the Worker requires explicit approval under the task instructions; directly invoking the sync against this shared database could change sync state, Player/Membership data, Redis, or consume Provider requests.

The previously discovered resource-lock defect remains in the current source: `sync_and_commit(db)` is passed to a helper that calls `operation()` with no arguments. The current existing-database run did not reach that callback. A previous isolated local runtime run did reach it and raised the corresponding `TypeError`; see [the prior local runtime report](./PLAYER_SQUAD_AUTO_SYNC_LOCAL_RUNTIME_VERIFICATION_REPORT.md).

## 1. Docker Environment Identity

**PASS — local environment identified.**

Evidence collected on 2026-12-04:

- Docker context: `desktop-linux`.
- Compose project: `fover_backend`.
- Compose file and working directory: `D:\fover_backend\docker-compose.yml` and `D:\fover_backend`.
- `fover_postgres` is `postgres:15-alpine`; `fover_redis` is `redis:7-alpine`; `fover_worker` and `fover_api` use the local `fover_backend` images.
- PostgreSQL, Redis, and Worker are attached to the local Compose network `fover_backend_default`.
- PostgreSQL and Redis use the Compose volumes `fover_backend_postgres_data` and `fover_backend_redis_data`. They were not altered.
- API, Worker, PostgreSQL, and Redis containers were healthy/running at inspection time. No container was restarted.

`APP_ENV=production` is the setting reported inside the local application containers; it was not treated as proof of a remote production connection. Docker context, Compose labels, service network, container identities, and the database identity below establish the tested environment as this local Docker stack.

## 2. PostgreSQL Database Identity

**PASS — existing database confirmed; all queries were read-only.**

- PostgreSQL container: `fover_postgres`.
- Configured database: `fover_db`.
- An application `async_session` query from the existing Worker container returned `current_database() = fover_db` and `current_user = user`.
- The existing Alembic revision is `20261202_squad_auto_sync`.
- The current database schema was not migrated, reset, or otherwise changed.

The capacity query ran after `SET TRANSACTION READ ONLY`; baseline SQL inspection used read-only transactions and rolled them back. No rows were inserted, updated, or deleted.

## 3. Redis Identity

**PASS — existing local Redis target confirmed; no keys were changed.**

- Container: `fover_redis`, image `redis:7-alpine`, service `redis` in Compose project `fover_backend`.
- The Worker’s effective Redis target is `redis://redis:6379/0`, on the local Compose network.
- Redis DB 0 reported zero keys at inspection time.
- No Redis key was read by name, deleted, flushed, or modified.

## 4. Existing Data Baseline

Counts were collected without returning Player, Team, or Membership row contents:

| Record set | Baseline |
|---|---:|
| Teams | 133 |
| Players | 1,861 |
| Player-Team Membership rows | 70 |
| Current Membership rows | 70 |
| Team Squad Sync State rows | 2 |
| Sync State status `PENDING` | 2 |
| Live leases | 0 |
| Expired leases | 0 |

The two state rows are `PENDING`; neither has a live or expired lease. No state was reset or changed.

## 5. Worker Runtime

**PASS — existing Worker is running; Auto Sync is disabled.**

The effective settings imported inside `fover_worker` were:

```text
APP_ENV=production
SCHEDULER_ENABLED=True
SQUAD_AUTO_SYNC_ENABLED=False
```

The Worker was healthy and remained running. Its scheduled jobs include other existing workloads; no second Worker was started.

## 6. Scheduler Execution

- The existing Worker log records `SCHEDULER_STARTED` with `sync_squad_auto` in its registered job list at `2026-12-04 06:11:09 UTC`.
- The effective Auto Sync flag is false.
- Inspection of the current Worker logs found no `SCHEDULER_JOB_STARTED job=sync_squad_auto` or `SQUAD_AUTO_SYNC_...` execution record.
- Therefore, registration is verified, but no Auto Sync execution or completion was observed in this run.

Changing the persistent flag or restarting the existing Worker requires explicit user approval under the supplied instructions. No such change or restart was made.

## 7. Dynamic Eligibility and Capacity

**PASS — read-only calculation against the existing database; no eligible workload exists.**

The real `SquadAutoSyncService.get_capacity_and_backlog()` method was run in a read-only transaction. It returned:

| Calculation | Result |
|---|---:|
| Eligible Teams | 0 |
| Backlog | 0 |
| Never synced / overdue / due / retry due / retry waiting / running / failed / fresh | 0 each |
| Steady daily target | 0 |
| Effective daily target | 0 |
| Operational daily capacity | 50 |
| Capacity shortfall | 0 |
| Projected cycle days | 0 |

The zero projected cycle is a consequence of zero eligible Teams; it is not evidence that a refresh cycle was exercised or completed.

The repository eligibility query requires an allowed league, an API-Football league with a provider ID, and a matching current `LeagueSeason`. Read-only counts showed:

- 133 Teams total; all 133 use provider `api-football` and have positive numeric provider IDs.
- All 133 pass the allowed-league join and provider-league conditions.
- All 133 have a matching season row without requiring it to be current.
- **Zero** `LeagueSeason` rows are marked `current`; consequently no Team passes the final eligibility join.

No Team or League data was changed to manufacture an eligible candidate. Existing freshness, backlog, and retry scheduling behavior cannot be validated when the actual eligible population is empty.

Effective capacity settings observed in the Worker were refresh window 7 days, catch-up window 7 days, operational daily capacity 50, batch size 50, retry share 0.20, and lease duration 900 seconds.

## 8. End-to-End Synchronization

**NOT VERIFIED — no sync was triggered.**

The existing Worker did not execute the job because Auto Sync is disabled. Independently, the actual eligibility calculation returned zero candidates. No Team claim, Provider collection, PlayerSyncService call, Player/Membership persistence, generation advancement, or cache invalidation was initiated against `fover_db`.

No fake Provider response was substituted, and no claim is made that Provider integration passed. No comparison between Provider responses and persisted records was possible.

## 9. Resource Lock and Database Session Verification

**FAIL — current source still contains the previously identified callback contract mismatch; not re-executed against `fover_db`.**

Current source evidence:

- [`run_with_resource_lock`](../app/services/resource_lock.py#L87) declares the callback as zero-argument and invokes `await operation()` at line 98.
- [`SquadAutoSyncService.run_batch`](../app/services/squad_auto_sync_service.py#L508) defines `sync_and_commit(db: AsyncSession)`, requiring a database argument.
- The same method passes `sync_and_commit` directly to `run_with_resource_lock` at lines 557–563.

Thus, if this path reaches the callback in the current code, the helper does not supply the required `db` argument. The existing Worker did not reach this code in this verification. The prior isolated runtime report records the resulting `TypeError`; this report does not represent that prior isolated test as an execution against `fover_db`.

No transaction commit/rollback behavior, claim transition, lease release, or session lifecycle was exercised on the existing database.

## 10. Retry and Recovery

**NOT VERIFIED at runtime.**

The Worker’s effective configuration was:

| Setting | Value |
|---|---:|
| Maximum retries | 5 |
| Base retry delay | 900 seconds |
| Maximum retry delay | 86,400 seconds |
| Lease duration | 900 seconds |

The existing sync-state baseline contained only two `PENDING` rows and no live or expired leases. No retry, HTTP 429, timeout, failed pagination, stale claim, lease expiry, or Worker interruption was induced. No recovery operation was run.

## 11. Multi-Worker Concurrency

**NOT VERIFIED.**

No second Worker or overlapping scheduler was started. The existing Worker owns multiple unrelated scheduled jobs; starting another process could duplicate those workloads. Duplicate Squad claims, token ownership, lease recovery, and concurrent Membership persistence were not tested.

## 12. Manual Sync Compatibility

**NOT VERIFIED at runtime.**

No Admin Manual Sync request or overlap was initiated. Idle and conflicting Manual/Auto Sync coordination were not tested.

## 13. Phase 1 Transfer Handling Compatibility

**NOT VERIFIED at runtime.**

No transfer evidence, cancellation, omission generation, membership transition, or historical Membership scenario was exercised. Phase 1 rules and related data were not changed.

## 14. Database and Redis Consistency

**PASS — baseline preserved; synchronization consistency scenarios not exercised.**

The read-only baseline shows two pending states and no leases. Redis DB 0 had zero keys. The database and Redis were not modified by this verification.

Because no synchronization ran, successful commit/cache invalidation, failure cache preservation, transaction rollback, Player/Membership reconciliation, and GET Squad behavior were not tested. No Redis cache key was touched.

## 15. Monitoring

**PARTIALLY VERIFIED.**

- Worker startup logs confirm scheduler startup and Squad job registration.
- No Squad Auto Sync execution log or runtime metric update was observed; the job was disabled.
- No successful/failed sync count, retry count, Provider-attempt count, HTTP 429 count, active-claim count, stale-lease recovery, or sync duration was produced by this verification.
- No metric definition is presented as proof of an executed sync.

## 16. Provider Request Usage

- The configured Provider API key’s presence was checked as a boolean only; its value was not displayed.
- No Provider request was initiated by this verification.
- No endpoint budget, account quota, or Provider response was consumed or validated. The account’s actual request allowance remains unknown.
- Other existing Worker jobs were left untouched; no claim is made about their independent Provider traffic.

## 17. Data Protection and Cleanup

- No application source, tests, configuration, migration, database record, or Redis data was changed.
- No fixture was inserted, so no data cleanup was needed.
- No service was restarted or stopped.
- No Provider endpoint was called by this verification.
- Existing dirty Git changes were preserved.

## 18. Failed and Unverified Scenarios

The requested end-to-end verification is blocked by these independently verified conditions:

1. Auto Sync is disabled in the existing Worker, and persistent configuration changes or a Worker restart require explicit approval.
2. The real database-backed eligibility calculation yields zero eligible Teams because there are no `LeagueSeason.current = true` rows. Making existing Teams eligible would require changing business data, which this task forbids.
3. Current source retains the callback argument mismatch. The previous isolated runtime test confirmed the resulting `TypeError`; directly triggering it against this shared database risks leaving claim state behind.
4. No fixture or Provider request was attempted. With Auto Sync disabled and no eligible Teams, the stated requirements provide no authorized end-to-end path that preserves the existing database and exercises real Provider integration without approval to change Worker settings/restart it or to alter eligibility data.

Consequently, pagination, Player/Membership persistence, generations, cache invalidation, retries, recovery, concurrency, Manual Sync, Phase 1 compatibility, and live Squad metrics remain unverified against the existing database.

## 19. Final Verdict

**`BLOCKED`**

The local Docker stack and existing `fover_db`/Redis targets were identified, and read-only baselines were collected successfully. The actual existing Worker has Auto Sync disabled and the actual database contains zero eligible Teams. No end-to-end execution was performed because enabling/restarting the Worker was not approved and modifying existing eligibility data was prohibited. The current source still contains the known callback contract defect, so the existing implementation cannot be considered verified as working.

No source or test changes, database writes, Redis modifications, migrations, service restarts, or Provider requests were made by this verification.
