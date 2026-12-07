# FOVER Player Squad Auto Sync - Production Readiness Audit

**Audit date:** 2026-12-07

**Mode:** Read-only source, container, PostgreSQL, and Redis inspection

**Verdict:** **NOT PRODUCTION READY - keep automatic Squad Sync disabled**

## 1. Executive summary

The current Production Worker is healthy and runs the actual `python worker.py`
entrypoint. Its Squad Auto Sync flag is unset and therefore resolves to the
source default `false`; the scheduled Squad job is registered but returns
without syncing. No automatic Squad sync was enabled by this audit.

The Production PostgreSQL database is at Alembic revision
`20261202_squad_auto_sync`. The required sync-state, membership, and transfer
evidence schema, constraints, and indexes are present. A read-only count found
130 eligible Teams: 128 without a successful Squad generation, one overdue,
and one fresh. With current defaults, the calculated next batch is 19 Teams.
There are no active or expired claims, no duplicate current Player identities,
and no transfer evidence rows.

The core claim fencing, transaction boundary, retry classification, and
transfer-handling paths are present in the deployed source. A prior isolated
Docker report demonstrated actual Worker kill/restart recovery with a fake
Provider. That test used a 60-second scheduler interval and 30-second lease,
not the current Production defaults of 3600 seconds and 900 seconds, so it
does not establish the Production recovery delay.

The principal activation blocker is that the configured *daily* capacity is
consumed by successful completions only. Failed Provider attempts, retries,
and lock-loss work do not consume the daily allowance. The implementation
report itself records that there is no persisted global Provider-attempt
budget. Consequently, the current calculation does not meet the revised plan's
daily accounting acceptance gate. Additional operational gaps include recovery
being triggered only by a scheduled batch, an ineffective general
`SCHEDULER_ENABLED` switch, no reviewed Squad-specific Prometheus alert rules,
and destructive Alembic downgrade paths.

## 2. Scope, evidence, and safety

This audit inspected the current worktree, the running Production Worker
configuration and image, and Production PostgreSQL/Redis using read-only
operations. It did not call API-Football, issue a Production API request, run a
migration, execute tests against Production, alter configuration, or start,
stop, restart, or change any Production service.

Database inspection used `BEGIN READ ONLY` and `ROLLBACK`; the session reported
`transaction_read_only=on`. Redis inspection was limited to `DBSIZE` for the
Worker's configured database. No credentials or API keys were printed.

### Source and runtime identity

| Item | Observed evidence |
|---|---|
| Git HEAD | `767774d0081eefd4432f8cecdcf97aff8d384765` |
| Existing worktree state | 105 modified/untracked entries before this report; preserved |
| Worker container | `c7a61c9265e7c85317c2c7432b1bc47887478aac85ec67cbddf3228e98bb8fc5` |
| Worker image | `fover_backend-worker`, image ID `sha256:32b3028f3212f30943664886f83e26926c7cb379cb5943575e33157615dcf2de` |
| Worker process | `python worker.py`, working directory `/usr/src/app` |
| Worker state | Running and Docker health `healthy`; observed start `2026-12-07T07:29:07Z` |
| Image revision label | No OCI revision/version/source label was present |
| Source/image parity | SHA-256 matched for all 36 audited application/migration files listed below; no bind mounts were present |
| PostgreSQL | Container `a61c7818f03cef8f2a349a2a80226b4d9986412fb6d2111aabbd82b1c03bbbf7`, database `fover_db`, PostgreSQL `15.19` |
| Redis | Worker URL resolves to host `redis`, port `6379`, DB `0`; `DBSIZE=0` at inspection |

The Worker image does not identify a Git commit through OCI labels. The
worktree is dirty, so HEAD alone does not describe the built content. The
matching hashes establish parity for the audited files, not for every file in
the image.

| Audited runtime file | SHA-256 (host and image match) |
|---|---|
| `app/core/config.py` | `050DAB399F5E9E05F172F496683B17674F4B559E7C61998C97DAA65A0969F0C1` |
| `app/services/squad_auto_sync_service.py` | `C2C5860B65DA1EBA202A9FCB364684E70DACB08DAB6DD7881BBF35F4127F308B` |
| `app/repositories/team_squad_sync_state_repository.py` | `DE0F031E39250919670242CF6D1A68610054F65807CE9702693C86A77B0BFBD0` |
| `app/services/scheduler.py` | `6356399AF7A8A0F525699C6B3BBCA2942CE547F306D5DE039DE6016618B982AF` |
| `app/services/resource_lock.py` | `EEDC115117C5895FFBFE6E1F65D7B7298CEBD589157EFF4EEC2710364F0522BB` |
| `app/providers/player_provider.py` | `D9517BF15C7436CFB92245EC81EAD5904EF5733A7631BCFCD5CB94DDCDF83A78` |
| `app/services/base/football_client.py` | `A005AC7DEBAE97B48B6E6F37CC13CE438CB958C3FD917D996BFE2B9D40353BC0` |
| `app/services/player_sync_service.py` | `1FA350BDDA06D392554E009095BEB0AEC1E401D52DA10890F4B5E6B04BF1FBF8` |
| `app/services/player_team_membership_service.py` | `0FC0CBBB17089049A97D2B57BC2B298C6F0A63390902A6AD3AC4B31260A2C061` |
| `app/monitoring.py` | `D06D5FB4F6F9462A58828C477BA0149F6703DBA4ED85A33C9693DED105ED711F` |
| `worker.py` | `0A9CA7B6B23F4FEA8D031CAF3AB9B710710DF1881091EE82D400C5A730D6D4EA` |
| `scheduler_service.py` | `8E1DCE98F27894D7BA3AB30F97C6432A3E7E3DE87D460A1844E4079F640F61D9` |
| `app/main.py` | `15B449C51A2A3219F906906B8DF68CB6CB98D31DACC74E84F46EBE7165F11278` |
| `app/api/admin_player_sync.py` | `92B0B75520AE070B1ECAB5A48A4E8C7A92C65748368CB6E34458CAB684F00561` |
| `app/api/teams.py` | `F96A64F4578B35AA293E53F5F098B9CDDC5E9F34B6EB34A9A78A49C0C3788272` |
| `app/api/v2/player_contracts.py` | `A2237D31E29E4CC38CF27B2E4E19A79A3261144C0532DDCFE98494914608A4D0` |
| `app/services/team_service.py` | `0170CDAB1AF3918B18FD080B5E129233B5B5CCBBACDB70837955C6859D3EDAB4` |
| `app/services/football.py` | `2462E754C485A1EF2528AEE26D89A4A68B9E5504E1704AB3F658EBE1FA16B81A` |
| `app/schemas/team.py` | `25F1688BDEE48149467B7BA396668929A27AE1FA01DB79DB64A012BDF0BB2A31` |
| `app/models/team_squad_sync_state.py` | `49FE14047A49A4BE9247CA1033B1884C705E107571908423502401308CDB17F7` |
| `app/models/player_team_transfer_evidence.py` | `53AA163160ACF301E3A6B4E9CD91B18D3DE24C92D8B8775FEC24470A0EFC1533` |
| `app/repositories/team_repository.py` | `35B659C54BB9E5B2CFC6236B8CFFCBD629DC017DBB08C6DD9C81DB45B7477C98` |
| `app/repositories/player_team_membership_repository.py` | `1A01CD267534DDA40CC7A3C1500AB7303F1D520A209EB4170BB76C9A4EBBDEC4` |
| `app/repositories/player_team_transfer_evidence_repository.py` | `75169EDFF9064D583C8C653EB41B3DD7E694DF079C029DECC7C58A02546587C0` |
| `app/repositories/player_repository.py` | `7FF741CE07102306EC5E33476C7F17D81209C5DE5CEF8506130E60A45E912578` |
| `app/cache.py` | `D380841709708D13679CDDE76FD55B692984B22C1142FA196CC3C3B17F11B2DA` |
| `app/models/team.py` | `51389CD34B968A193CB4599200FCBC6840629CCB0DB9A496797FC61181B51B44` |
| `app/models/allowed_league.py` | `FDF13FDD27273D6BE2E8465D12DB5B1910716609DE0A92B325A4A54C836AE342` |
| `app/models/league.py` | `6AB6E185F2E44144F82E2E2D4380436AF26B18EA4E03907EF8D7BA36FAEEA241` |
| `app/models/league_season.py` | `A6721C4E09798790F2ACB173613E39038BCDB93A31CD5D55B411F4FA36C01AB8` |
| `app/models/player_team_membership.py` | `3E2E73AB1419BB27D8FA0554CC2DB40BC40557D5FA1007F950DFB54E0F21747C` |
| `app/models/player.py` | `7C6819C7B82729CEE4C7036BD86FF797D79125765BADC389D3D1194DB49FBD38` |
| `alembic/versions/20261127_team_squad_membership.py` | `2237A446CB1F35EF434D81BAADF4BBF5884D7E72ED10C4FF35222093A3B5BE86` |
| `alembic/versions/20261127_add_player_team_transfer_evidence.py` | `9476197BD3C8E5E5433B8600453DC1AEF0735CF962BA27D76F55EF4491E4DFAE` |
| `alembic/versions/20261202_squad_auto_sync_state.py` | `16975141AEE81DB8B7629D86B3EA00B2664D1354C84979DB29C2AECE5FD5BFD3` |
| `app/schemas/player_v2.py` | `CE7BFA0CFD507B0E4C6725C73A9D77EBEE1427984D58B022974796C1750B7221` |

## 3. Effective Production configuration

The running Worker reports `APP_ENV=production` and
`SCHEDULER_ENABLED=true`. All `SQUAD_AUTO_SYNC_*` variables were absent from
the container environment, and there was no `.env` file inside the container.
The current image's [Settings](../app/core/config.py#L43) definitions therefore
provide the following effective values:

| Setting | Effective value | Source/validation observations |
|---|---:|---|
| `SQUAD_AUTO_SYNC_ENABLED` | `false` | Default; explicit Production env value absent |
| `SQUAD_AUTO_SYNC_REFRESH_DAYS` | `7` days | Default; runtime clamps to at least 1 |
| `SQUAD_AUTO_SYNC_JOB_INTERVAL_SECONDS` | `3600` seconds | Default; Scheduler clamps to at least 60 seconds |
| `SQUAD_AUTO_SYNC_BATCH_SIZE` | `50` | Default; batch code clamps to at least 0 |
| `SQUAD_AUTO_SYNC_OPERATIONAL_DAILY_CAPACITY` | `50` | Default; code clamps to at least 0 |
| `SQUAD_AUTO_SYNC_CATCH_UP_DAYS` | `7` days | Default; runtime clamps to at least 1 |
| `SQUAD_AUTO_SYNC_RETRY_SHARE` | `0.20` | Default; batch selection bounds effective slots by batch size |
| `SQUAD_AUTO_SYNC_MAX_RETRIES` | `5` | Default; no positive-value config validation |
| `SQUAD_AUTO_SYNC_BASE_RETRY_SECONDS` | `900` seconds | Default; retry calculation clamps to at least 1 |
| `SQUAD_AUTO_SYNC_MAX_RETRY_SECONDS` | `86400` seconds | Default; retry calculation makes max at least base |
| `SQUAD_AUTO_SYNC_LEASE_SECONDS` | `900` seconds | Default; converted to integer but not range-validated |

Pydantic performs type parsing, but these Squad fields have no `Field`
lower/upper bounds or model validators. Negative/zero lease or retry-limit
values are not rejected at settings load; the lease is used directly, and a
negative max-retry count can exhaust a team immediately. This did not describe
the currently observed values, which are the positive defaults above.

### Startup and scheduling facts

- [worker.py](../worker.py#L16) starts the Worker metrics server, checks
  dependency health, and unconditionally calls `start_scheduler()`.
- [scheduler_service.py](../scheduler_service.py#L13) starts the shared
  `LiveUpdateScheduler`; it does not check `SCHEDULER_ENABLED`.
- [LiveUpdateScheduler.start](../app/services/scheduler.py#L554) registers
  `sync_squad_auto` at the configured interval with `max_instances=1`.
- [LiveUpdateScheduler._sync_squad_auto_job](../app/services/scheduler.py#L525)
  returns disabled when `SQUAD_AUTO_SYNC_ENABLED` is false. The service also
  checks the same flag before doing batch work.
- The general `SCHEDULER_ENABLED` setting is therefore not a Worker shutdown
  switch. The Squad-specific flag is the effective automatic-sync gate.
- The API process has a separate startup lifecycle in
  [app/main.py](../app/main.py#L38); the dedicated Worker is the process that
  starts the Scheduler.

## 4. Production database and data evidence

The read-only query returned:

- Database identity: `fover_db`; PostgreSQL `15.19`.
- Alembic version row: `20261202_squad_auto_sync`.
- The current source migration
  [20261202_squad_auto_sync_state.py](../alembic/versions/20261202_squad_auto_sync_state.py#L9)
  declares that revision and follows the transfer-evidence revision.
- `team_squad_sync_state`, `player_team_memberships`, and
  `player_team_transfer_evidence` exist with the columns used by the current
  ORM models.
- Sync-state checks, retry/page/attempt checks, Team foreign key, membership
  constraints, transfer-evidence checks, foreign keys, and relevant indexes
  were present. The inspected foreign keys were validated.

Production aggregate state:

| Check | Result |
|---|---:|
| Eligible API-Football Teams in allowed current LeagueSeasons | 130 |
| Never successfully synchronized | 128 |
| Overdue beyond the 7-day refresh window | 1 |
| Fresh | 1 |
| Retry due / waiting | 0 / 0 |
| Active `CLAIMED`/`RUNNING`/`COMMITTING` | 0 |
| Expired active claims | 0 |
| Active claims missing owner/token/expiry | 0 |
| `team_squad_sync_state` rows by status | 2 `PENDING`; no other statuses |
| Membership rows / current memberships | 70 / 70 |
| Duplicate current `(provider, player_id)` groups | 0 |
| Transfer evidence rows | 0 |
| Redis DB 0 keys | 0 |

The candidate count follows the current
[TeamRepository.list_squad_auto_sync_candidates](../app/repositories/team_repository.py#L53)
join: allowed league, provider-backed league, and its current season, plus a
valid positive Team provider ID. The inspected Sync State Team foreign key and
membership/transfer foreign keys were validated; the database enforces those
relationships. The current database contains no active claims or pending
transfer evidence requiring cleanup.

The calculated steady target is `ceil(130 / 7) = 19` Teams/day. The catch-up
debt is 129 Teams, giving `ceil(129 / 7) = 19` Teams/day. With current
defaults, effective daily target and remaining capacity are both 19, and the
calculated next batch is 19. The configured operational ceiling is 50. These
are source-equivalent read-only calculations, not a live Scheduler run.

The Production schema revision and installed columns/indexes are compatible
with the audited Squad code. The local `alembic` executable was not available,
so no local CLI `alembic heads` command was run; the database's actual version
row and installed schema were verified directly. No migration was executed.

## 5. Data flow and API behavior

### Automatic and manual entrypoints

The automatic path is:

`python worker.py` -> `start_scheduler()` -> `sync_squad_auto` -> global
PostgreSQL advisory lock -> `SquadAutoSyncService.run_batch()`.

The service recovers expired leases, computes eligibility/backlog, claims a
Team, marks it `RUNNING`, collects the Provider snapshot, then revalidates the
claim before the final persistence transaction. The per-Team resource lock is
transaction-scoped and uses the same `"player_squad_photo"` identity as the
admin endpoint.

The admin endpoint
[POST /api/admin/players/squad-photos/sync/{team_id}](../app/api/admin_player_sync.py#L47)
is gated by `current_active_admin` and calls the complete
`PlayerSyncService.sync_team_squad()` path. It is not controlled by the
automatic-sync flag. It uses `run_with_resource_lock()` with the same
resource identity as the automatic persistence phase. This gives source-level
serialization/fencing, but no live Manual-vs-Auto overlap test was performed
as part of this audit. The manual path performs its Provider collection while
its transaction-scoped lock/session is held; the automatic path collects
outside the persistence lock.

### Frontend Squad reads

- `GET /api/teams/{team_id}/squad` routes through
  [app/api/teams.py](../app/api/teams.py#L28),
  `football_service.get_team_squad()`, and
  [TeamService.get_cached_team_squad](../app/services/team_service.py#L189).
- `GET /api/v2/teams/{team_id}/squad` uses the same PostgreSQL projection via
  [app/api/v2/player_contracts.py](../app/api/v2/player_contracts.py#L62).
- A successful read is built from current membership rows for the latest
  successful generation; it does not make a Provider request. A missing
  successful generation returns `squad_not_synced`, mapped by both routes to
  HTTP 503. With 128 eligible Teams lacking a successful generation, the
  source-derived expected behavior for those Teams is 503. No live Production
  HTTP request was made; this is not claimed as a captured runtime response.
- V1's
  [TeamSquadResponse](../app/schemas/team.py#L59) exposes `team_id`,
  `team_name`, and players with `player_id`, `player_name`, `age`,
  `nationality`, `position`, and `photo`. The service also builds provider and
  local IDs, but V1's response model filters those extra keys. Its `player_id`
  is populated from the numeric Provider player ID.
- V2 maps `player_id` to the local Player ID and separately returns
  `provider_player_id`. The two versions therefore expose different
  `player_id` semantics; consumers must not treat them as interchangeable.
- Both routes use the `team:{id}:squad` Redis cache. The TTL is 86400 seconds.
  At audit time Production Redis DB 0 contained zero keys.

## 6. Provider, retry, and capacity behavior

### Verified source behavior

- [PlayerProvider.collect_team_squad](../app/providers/player_provider.py#L24)
  reads `/players/squads` pages sequentially, validates requested Team identity,
  page metadata, and Player identities, and does not persist data.
- Several validation-failure branches call `_snapshot_result()` without the
  accumulated Provider attempt count. Since its default is zero, a real HTTP
  request that returns malformed/partial data can be undercounted in both the
  failure state and `fover_squad_auto_sync_provider_attempts_total`.
- It calls `get_with_metadata(..., retries=0)`. The underlying
  [FootballAPIClient](../app/services/base/football_client.py#L189) defaults
  to 30 seconds per request, but the Provider loop has no hard maximum page
  count.
- [SquadAutoSyncService._classify_provider_failure](../app/services/squad_auto_sync_service.py#L320)
  classifies HTTP 429 and 5xx as retryable; other 4xx are permanent.
  Identity/configuration cases follow the existing permanent classification.
- [record_provider_failure](../app/services/squad_auto_sync_service.py#L346)
  persists retry/terminal state and the available HTTP/error metadata.
  Fallback delay is exponential from 900 seconds up to 86400 seconds by
  current defaults; HTTP 429 uses parseable Retry-After when supplied. The
  configured retry limit permits five retries after the initial failed
  attempt; the next failure becomes `EXHAUSTED`.
- The state repository records the latest failure attempt's Provider attempt
  and page counts. Success returns these values to the caller but
  `record_success()` does not persist them. Prometheus counters measure
  physical attempts in the Worker process; they are not a durable per-day
  accounting ledger.

### High readiness finding: daily capacity does not account for failures

[`get_remaining_daily_capacity`](../app/services/squad_auto_sync_service.py#L86)
counts Teams with a successful generation completed during the current UTC
day. It subtracts that count from the effective target and operational
capacity. A Provider failure, retry, stale-claim loss, or aborted persistence
does not consume this capacity unless a successful snapshot was already
recorded that day.

The revised plan requires daily accounting or an explicitly documented
per-batch interpretation, and its capacity model includes retry/lock-loss
consumption. The implementation report also acknowledges the absence of a
persisted global Provider-attempt budget. Therefore:

- The current cap is a successful-Team completion cap, not a reliable daily
  Provider-request/attempt budget.
- Repeated failures can consume Provider calls without reducing the computed
  remaining daily capacity.
- Some malformed/partial Provider responses also undercount the physical
  requests already made, so the existing attempt metric is not a complete
  substitute for durable accounting.
- Pagination multiplies physical requests; retries restart collection and
  can repeat earlier pages.
- The real Provider's quota and current page distribution were not tested or
  queried. No claim is made that an API quota was exceeded.

This is a **HIGH, activation-blocking gap** against the approved daily
accounting gate. It is not a confirmed Provider quota breach.

## 7. Claims, transactions, recovery, and Worker runtime

### Source-level controls

- `claim_team()` locks the Sync State row and only claims `PENDING` or due
  `RETRY_WAIT` rows; it stores owner, UUID token, and expiry.
- `validate_claim()` checks owner, token, lease expiry, and expected
  successful generation before persistence.
- `recover_expired_leases()` resets expired `CLAIMED`, `RUNNING`, or
  `COMMITTING` rows to `PENDING` and clears ownership.
- Automatic Provider I/O is outside the final Team resource-lock transaction.
  The service revalidates eligibility and claim before persistence, commits
  Player/Membership/Sync State changes together, then attempts cache
  invalidation.
- The current membership service uses Player-level transaction advisory locks
  while reconciling membership and transfer evidence.

These are supported by
[TeamSquadSyncStateRepository](../app/repositories/team_squad_sync_state_repository.py#L111),
[run_with_resource_lock](../app/services/resource_lock.py#L87), and
[PlayerSyncService.sync_team_squad](../app/services/player_sync_service.py#L519).

### Prior isolated runtime evidence (not rerun)

The existing
[Crash/Restart Recovery report](./PLAYER_SQUAD_AUTO_SYNC_CRASH_RESTART_RECOVERY_REPORT.md)
records a real isolated `python worker.py` container killed while a fake
Provider was blocked and a committed `RUNNING` claim existed. It records
durable claim survival, same-container restart, normal recovery, a new owner
and token, rejection of the old token, and one successful persisted generation.
That report used `APP_ENV=test`, a 60-second job interval, and a 30-second
lease. It is historical isolated evidence, not a Production runtime test, and
was not repeated here.

### Medium readiness finding: recovery timing is not the lease duration

In Production, the effective job interval is 3600 seconds and the lease is
900 seconds. Lease recovery is called only at the beginning of `run_batch()`.
The scheduler does not run recovery at the instant a lease expires. Recovery
can therefore lag lease expiry by nearly an hourly interval; when the feature
flag is false, the early return occurs before recovery and stale claims are
not recovered while the feature remains disabled. There is no lease renewal.
Because Provider page count is not capped, a long collection can exceed the
lease; fencing prevents stale persistence, but the Provider work can be
repeated.

The prior isolated recovery pass used materially shorter intervals and does
not establish the Production recovery-time objective. No running or expired
claim was present in the Production database at audit time.

## 8. Transfer Handling and cross-module behavior

`PlayerSyncService.sync_team_squad()` validates the Provider Team and Player
identities, updates Player records, records the complete Squad membership
generation, and records success in the same persistence transaction.
Incomplete/partial snapshots do not advance the successful generation or close
memberships.

`PlayerTeamMembershipService.record_complete_squad()`:

- records Team B appearance and Team A omission evidence;
- uses consecutive complete Team A generations before confirming a departure;
- cancels pending evidence if a Player reappears at Team A;
- holds pending transfer evidence out of ordinary omission closure;
- confirms only when the old/current membership and destination identity
  checks pass;
- expires pending evidence after a seven-day evidence window; and
- closes missing memberships after two complete generations.

The transfer model/repository and Production schema include unique pending
evidence per Provider/Player, confirmed identity uniqueness, status checks, and
foreign keys. Production currently has no transfer evidence rows. Historical
unit/integration results were not rerun during this audit.

Fixture Player imports and event/lineup paths can contribute Player identity
data, while the complete current membership reconciliation is performed by
the Squad sync path. The audited call sites for complete Squad persistence are
the automatic Worker and authenticated admin route. No evidence was found in
this audit that Fixture Sync writes a complete Squad snapshot.

## 9. Monitoring and operational controls

### Verified

- `app/monitoring.py` defines Squad gauges/counters for eligibility, backlog,
  overdue, never-synced, retry-waiting, running, capacity shortfall, daily
  remaining, complete, failure category, Provider attempts, HTTP 429, and
  stale claims.
- [prometheus.yml](../prometheus.yml#L1) scrapes `worker:8001`.
- The Compose Worker health check reads the Worker metrics endpoint and
  requires `fover_scheduler_up 1.0`; the actual Worker was Docker-health
  `healthy`.
- The Worker checks and logs PostgreSQL/Redis dependency health at startup.

### Gaps

- The Prometheus configuration inspected contains scrape jobs but no
  `rule_files` or Alertmanager target. No Squad-specific alert rule was found
  in that configuration.
- While the feature flag is false, the service returns before computing and
  setting backlog/capacity gauges. The scrape endpoint can show a healthy
  Scheduler while not exposing the 129-Team backlog through those gauges.
- The Worker health check verifies Scheduler-up, not successful Squad runs,
  database/Redis dependency status, stuck claims, or retry exhaustion.
- Counters are process metrics; the durable state table does not provide a
  cumulative daily Provider-attempt ledger.

### Cache invalidation observation

After a successful commit, automatic sync calls `cache_delete()`. That helper
returns `false` and logs/increments a generic counter on Redis failure; the
automatic service ignores the returned boolean and only logs its specialized
failure on an exception. With the 86400-second Squad cache TTL, a failed delete
can leave a prior Squad response visible until expiry. The database commit is
still successful, matching the design's best-effort cache policy, but this
behavior should be visible in operational monitoring.

## 10. Deployment and rollback

- The running Worker uses `python worker.py`, has restart policy
  `unless-stopped`, and a metrics-based health check. The Worker is currently
  healthy; the repository Compose definition declares the same behavior.
- The feature flag is currently off by default. It is the relevant automatic
  Squad rollback gate; `SCHEDULER_ENABLED=false` would not stop the Worker
  Scheduler because that setting is not checked in its startup path.
- Settings are loaded when the Worker process imports the configuration;
  changing the environment flag is not a hot switch and takes effect only
  after a controlled Worker restart.
- The design/plan directs operators to disable Auto Sync and preserve
  successful state/membership data rather than downgrade the database.
- The current migration downgrade paths drop retry-state columns; downgrading
  farther drops `player_team_transfer_evidence` and `team_squad_sync_state`.
  Those paths can discard operational/transfer history. A schema downgrade is
  not a safe emergency toggle and requires an approved maintenance plan and
  code/schema compatibility check.
- No Production deployment, migration, or rollback was performed or tested in
  this audit.

## 11. Risk register

| ID | Severity | Finding | Evidence/status |
|---|---|---|---|
| R1 | **HIGH - blocks activation** | Daily capacity counts successful completions, not failed attempts, retries, or lock-loss consumption; there is no persisted Provider-attempt ledger. | Verified in `get_remaining_daily_capacity()` and acknowledged in the implementation report; revised plan's daily accounting gate is unmet. |
| R2 | MEDIUM | Expired-lease recovery runs only at a batch start; Production cadence is hourly against a 15-minute lease, and disabled mode skips recovery. No lease renewal; Provider page count has no hard cap. | Verified in source/config. Isolated crash test passed only with 60-second cadence/30-second lease. |
| R3 | MEDIUM | `SCHEDULER_ENABLED` is not an effective Worker stop switch. | Verified in `worker.py` and `scheduler_service.py`; Squad-specific flag currently protects the Auto Sync path. |
| R4 | MEDIUM | Alert coverage and disabled-mode backlog visibility are not established. | Worker scrape/health exists; inspected Prometheus config has no alert rules, and disabled service returns before setting Squad backlog gauges. |
| R5 | MEDIUM | No explicit operational reset/requeue endpoint or runbook was found for `FAILED`/`EXHAUSTED`; these statuses are excluded from normal backlog. An authenticated manual full-Squad sync can reprocess a Team, but is not a documented state-reset procedure. | Source and prior implementation report identify terminal reset policy as unresolved. Production currently has no such rows. |
| R6 | LOW/MEDIUM | Best-effort cache invalidation failure can leave stale Squad output until the 24-hour TTL; automatic service ignores the helper's false return. | Verified source behavior; no failure observed in this read-only audit. |
| R7 | HIGH for schema rollback | Alembic downgrade beyond the latest revision drops Squad state and transfer evidence tables. | Verified migration code; plan correctly says use approved maintenance rollback, not routine feature rollback. |
| R8 | OBSERVATION | V1 and V2 Squad endpoints assign different meanings to `player_id`. | V1 exposes Provider ID; V2 exposes local ID plus `provider_player_id`. Runtime HTTP payload was not captured. |

## 12. Verification results and limitations

| Area | Result |
|---|---|
| Production isolation and read-only DB session | **PASS** |
| Production Worker identity, health, and audited source parity | **PASS** for the 36 listed files; image commit label absent |
| Effective Auto Sync configuration | **PASS** - currently disabled by default |
| Production migration/schema compatibility | **PASS** for observed revision and required tables/columns/constraints/indexes |
| Production data/claim integrity | **PASS** for reported aggregate checks |
| Core locking/fencing/transaction design | **PASS at source level**; prior isolated runtime reports supply historical evidence |
| Actual isolated Worker crash/restart | **PASS in prior report**, not rerun; test timing differed from Production |
| Live Production Provider behavior/quota/pages | **NOT TESTED** by design |
| Production HTTP response JSON | **NOT TESTED**; API behavior above is source- and DB-derived |
| Current audit test execution | **None**; this was a read-only readiness audit, not a test run |
| Production migration/deployment/rollback | **NOT EXECUTED** |

## 13. Final verdict

**NOT PRODUCTION READY - NO-GO for enabling `SQUAD_AUTO_SYNC_ENABLED`.**

The feature is safely disabled in the observed Production Worker, and the
deployed schema and core fenced persistence path are present. Activation is
blocked by the unfulfilled daily capacity accounting gate. Before a separate
activation approval, the operational owners must also accept or resolve the
Production lease/recovery timing, provide a failure/requeue and alerting
runbook, and document a code/schema rollback sequence that preserves Squad and
transfer state.

No source, test, database, Redis, container, scheduler, or Production
configuration was changed by this audit. The only new file is this report.
