# PLAYER SQUAD AUTO SYNC - PHASE 2.1 EXISTING SQUAD SYNC AUDIT

## 1. Executive Summary

The existing backend contains a functional manual Squad synchronization path, complete-snapshot validation, durable generation state, membership reconciliation, transfer evidence integration, Redis read caching, and PostgreSQL-backed read APIs.

The implementation does not contain an automatic Squad Sync scheduler job or a batch Team eligibility job. The only confirmed external Squad synchronization entry point is the admin endpoint `POST /api/admin/players/squad-photos/sync/{team_id}`. `PlayerMasterRebuildService.rebuild()` contains batch/request collection logic, but no source caller or scheduler registration was found.

Production database evidence in `fover_db` showed 133 Teams, all 133 with valid `api-football` provider identities, all 133 linked to an allowed league through `current_league_id`, 132 Teams without Squad Sync State, and one successful Squad State at team 196. The isolated `fover_aud02_test` database had no fixture data and is not representative of production.

**Verdict:** `READY WITH BLOCKERS FOR PHASE 2.2 DESIGN`

The blockers are design decisions, not implementation changes: eligibility policy, stale scheduling policy, retry/throttling policy, batch orchestration, and interrupted/scheduled sync recovery. The existing state and locking primitives provide useful foundations but do not cover all of them.

## 2. Audit Scope and Safety

This audit was read-only for source code and databases.

Inspected:

- Squad provider and snapshot validation
- Player Squad synchronization service
- Team membership reconciliation and transfer integration
- Squad Sync State model/repository/migration
- Admin and public Squad APIs
- Redis/Database read path
- Scheduler and Worker registration
- Team and league eligibility helpers
- Existing tests
- PostgreSQL counts in `fover_db` and `fover_aud02_test`

Not performed:

- Provider API requests
- Squad synchronization endpoint calls
- Scheduled-job execution
- Worker restart
- Source, migration, or database mutation
- Concurrency or rollback probes
- Redis mutation

The existing Git working tree was dirty and was preserved. The initial and final status showed unrelated existing modifications and untracked audit/implementation files.

## 3. Existing Squad Sync Architecture

### Verified manual architecture

```mermaid
flowchart LR
  A[Admin API<br/>POST /api/admin/players/squad-photos/sync/:team_id] --> B[run_with_resource_lock]
  B --> C[PlayerSyncService.sync_team_squad]
  C --> D[TeamRepository]
  C --> E[PlayerProvider.collect_team_squad]
  E --> F[API-Football /players/squads]
  F --> E
  E --> G[Snapshot Outcome]
  G -->|Complete or Empty| H[Player upsert]
  H --> I[PlayerTeamMembershipService.record_complete_squad]
  I --> J[Player Team Membership Repository]
  I --> K[Player Team Transfer Evidence]
  J --> L[PostgreSQL]
  K --> L
  C --> M[TeamSquadSyncStateRepository.record_success]
  M --> L
  C --> N[Post-commit Redis invalidation]
```

### Existing read architecture

```mermaid
flowchart LR
  R1[GET /api/teams/:team_id/squad] --> R2[FootballService]
  R3[GET /api/v2/teams/:team_id/squad] --> R2
  R2 --> R4[TeamService.get_cached_team_squad]
  R4 --> R5[Redis Cache]
  R5 -->|Miss| R6[TeamSquadSyncState]
  R6 --> R7[Membership Repository]
  R7 --> R8[PostgreSQL current Squad projection]
  R8 --> R4
  R4 --> R5
```

### Missing components

```mermaid
flowchart LR
  M1[Squad Auto-Sync Scheduler Job] -. MISSING .-> M2[Eligible Team Selection]
  M2 -. MISSING .-> M3[Batch Queue]
  M3 -. MISSING .-> M4[Retry Schedule]
  M4 -. MISSING .-> C[Existing Manual PlayerSyncService]
  M5[Next Eligible Sync State] -. MISSING .-> M1
  M6[In-progress Ownership / Recovery] -. MISSING .-> M1
```

## 4. Entry Points and Execution Flow

### E1 - Admin manual Squad sync

- File: `app/api/admin_player_sync.py`
- Class: none
- Function: `sync_team_squad_photos`
- Lines: 54-164
- Caller: HTTP admin client
- Trigger: manual
- Route: `POST /api/admin/players/squad-photos/sync/{team_id}`
- Authentication: `current_active_admin`, lines 59-63
- Execution:
  `Admin API -> run_with_resource_lock(player_squad_photo, team_id) -> PlayerSyncService.sync_team_squad -> TeamRepository -> PlayerProvider.collect_team_squad -> Provider validation -> Player upsert -> Membership reconciliation -> Transfer evidence -> Squad State success/attempt -> commit -> Redis invalidation`
- Evidence: route and flow, `app/api/admin_player_sync.py:54-164`.

### E2 - Player rebuild photo synchronization

- File: `app/services/player_master_rebuild_service.py`
- Class: `PlayerMasterRebuildService`
- Methods: `sync_team_squad_photos`, `rebuild`
- Lines: 57-115, 242-300
- Caller: no HTTP route or scheduler caller found
- Trigger: internal/manual only if invoked by a future or external caller
- Execution:
  `Caller -> PlayerMasterRebuildService -> collect_team_squad -> sync_squad_player_photo`
- This path is separate from membership-aware `PlayerSyncService.sync_team_squad`.
- The implementation does not persist snapshot generations or call complete-Squad membership reconciliation.

### E3 - Player Master rebuild batch

- File: `app/services/player_master_rebuild_service.py`
- Class: `PlayerMasterRebuildService`
- Method: `rebuild`
- Lines: 242-300
- Behavior: resolves allowed League scope and iterates local Teams.
- Request behavior: calls `collect_team_squad` once per Team, plus pagination within each snapshot.
- No source caller or scheduler registration was found.
- It records provider/identity metrics but does not use the complete-Squad snapshot as a generation-aware membership reconciliation call.

### E4 - Public reads

- Legacy: `app/api/teams.py:27-35`
- V2: `app/api/v2/player_contracts.py:60-78`
- Trigger: manual HTTP read
- Flow: API route -> `football_service.get_team_squad` -> `TeamService.get_cached_team_squad`.

## 5. Provider Retrieval and Validation

### Provider and endpoint

- Provider: `api-football`, enforced by `PlayerSyncService` and Team model/repository.
- Endpoint: `/players/squads`.
- First request parameters: `{"team": team_id}`.
- Later pagination parameters: `{"team": team_provider_id, "page": page}`.
- Exact code: `app/providers/player_provider.py:20-45`.

### Provider Team ID resolution

`PlayerSyncService.sync_team_squad` reads local `Team.provider` and `Team.provider_id`, requiring `provider == "api-football"` and a positive numeric ID. Evidence: `app/services/player_sync_service.py:519-553`.

### Validation

Verified:

- Valid Team ID
- Matching Team ID in each response
- Provider `errors`
- Response object and `response` list
- Each Squad item contains a `players` list
- Pagination object with integer `current` and `total`
- Matching total across pages
- Player object identity and non-empty name
- Duplicate provider Player IDs, rejecting conflicting names

Evidence: `app/providers/player_provider.py:24-178`.

### Empty and partial responses

- Empty, correctly paginated response with no players: `SUCCESS_EMPTY`.
- Missing pagination: `PARTIAL`.
- Missing response list: `PARTIAL`.
- Malformed Squad entry: `PARTIAL`.
- Invalid Team or Player identity: `IDENTITY_ERROR`.
- Provider transport or `errors`: `FAILED`.
- `None` or non-object payload: `FAILED` or `PARTIAL`.

The pagination implementation rejects `total < 1`, so a valid empty API shape must still have `paging.total >= 1`. It does not treat an empty response with provider errors as complete.

### Pagination and caching

- Pagination is supported and page requests are sequential.
- Request count is `1 + (total_pages - 1)`, where `total_pages` comes from paging metadata.
- No Provider response cache exists in `PlayerProvider`.
- Repeated calls can request the same Squad again; caching is only for Squad read projection, not Provider retrieval.

### Partial/failed response as complete

No verified path: provider `FAILED`, `PARTIAL`, or `IDENTITY_ERROR` is excluded before membership reconciliation and generation advancement. Source: `app/services/player_sync_service.py:588-670`.

## 6. Complete Snapshot and Generation Handling

### Completeness definition

A complete snapshot requires:

- Valid local and provider Team identity
- `SUCCESS_COMPLETE` or `SUCCESS_EMPTY`
- Matching `team_provider_id`
- `players` as a list
- For complete: non-empty players
- For empty: empty players
- Valid, unique, positive numeric provider Player IDs
- Non-empty Player names

Evidence: `app/providers/player_provider.py:24-178`, `app/services/player_sync_service.py:590-670`.

### Empty Squad

An empty Squad is accepted as `SUCCESS_EMPTY`, advances the successful generation, and reconciles the existing Team membership set. Incomplete or failed snapshots do not. Evidence: `app/providers/player_provider.py:139-151`, `app/services/player_sync_service.py:608-732`.

### Failed Provider response

A failed response is marked `FAILED`, does not touch memberships, and does not advance generation. Provider `errors` are also marked `FAILED` instead of `SUCCESS_EMPTY`.

### Generation ordering

The generation is `current successful_generation + 1`, calculated from state. It is persisted by incrementing `successful_generation` with `record_success`. Source: `app/services/player_sync_service.py:672-732`, `app/repositories/team_squad_sync_state_repository.py:63-75`.

No explicit duplicate-generation prevention exists in the service beyond the team lock and state increment. For this endpoint, the team lock (`player_squad_photo`) prevents two manual operations for the same Team within the same transaction. There is no durable processing-generation/attempt table and no CAS on a caller-supplied generation.

An older generation cannot overwrite a newer generation in the normal locked manual path because:

- the transaction acquires the team lock
- reads/advances state in one transaction
- reads membership and writes the passed generation

No generation-AFTER checks exist in membership repository writes. Therefore, simultaneous operations protected only by different lock scopes could be ordering-risky; the current known manual path uses the Team lock for provider and membership processing.

### Incomplete snapshot effect

Incomplete snapshots leave memberships unchanged and existing Squad cache unchanged because cache invalidation occurs only for complete/empty outcomes. Evidence: `app/services/player_sync_service.py:588-670`, `app/api/admin_player_sync.py:67-79`.

### Durability

Successful state and memberships are durable only after PostgreSQL commit. The admin endpoint calls `db.commit()` before cache deletion. Evidence: `app/api/admin_player_sync.py:67-79`.

## 7. Squad Sync State

### Model

File: `app/models/team_squad_sync_state.py:7-37`

Field meanings verified:

- `team_id`: primary key/FK to `teams.team_id`
- `successful_generation`: count of complete snapshots successfully committed
- `last_attempted_at`: timestamp of latest attempt
- `last_attempt_outcome`: latest outcome, constrained to complete/empty/partial/failed/identity
- `last_complete_at`: completion timestamp of latest complete or empty snapshot
- `last_complete_player_count`: count of current snapshot players
- `last_error_code`: latest failed/partial/identity error code
- `updated_at`: persisted update timestamp

Migration: `alembic/versions/20261127_team_squad_membership.py:34-59`.

Repository:

- `get_by_team_id`
- `get_or_create_for_update`
- `record_attempt`
- `record_success`

Evidence: `app/repositories/team_squad_sync_state_repository.py:10-75`.

### Supported and missing behavior

Verified/persisted:

- Never-synced state can be absent or present with generation 0
- Last attempted sync
- Last successful complete sync
- Last attempt outcome
- Last complete player count
- Successful generation
- Error code

Missing:

- Next eligible sync / retry scheduling
- Retry count
- In-progress ownership
- Lease timeout
- Interrupted sync recovery
- Last successful vs. last attempted duration semantics
- Batch claim state
- Per-generation attempt history

The state supports stale detection only indirectly by querying `last_attempted_at` or `last_complete_at`; no repository method or scheduler uses such a query.

## 8. Team Eligibility

### Existing selection helper

`TeamRepository.list_supported_provider_teams` selects:

- `provider == "api-football"`
- non-null `provider_id`
- `current_league_id` in supplied allowed League IDs
- `current_season ==` supplied season for that league

Evidence: `app/repositories/team_repository.py:55-75`.

`PlayerMasterRebuildService.resolve_scope` additionally:

- reads `AllowedLeague` IDs
- validates a local League
- resolves League provider identity
- resolves exactly one current season
- obtains League Teams
- updates Team context

Evidence: `app/services/player_master_rebuild_service.py:111-220`.

### What is missing

- No existing query selects eligibility combining stale state and allowed/current League/season.
- `list_supported_provider_teams` can identify Teams with valid Provider IDs and state-independent scope.
- Never-synced Teams can be identified with a left join to `team_squad_sync_state`; no production service currently uses it.
- Stale Teams require a design policy based on `last_attempted_at` or `last_complete_at`.
- Teams without Provider IDs are excluded by `list_supported_provider_teams`.
- No explicit Team active/status field was found in `Team`.
- No confirmed League Season `current` policy is used in the Team selection helper; it requires a passed season map.
- Duplicate eligibility paths are possible:
  - allowed League/current League/season helper
  - batch rebuild scope resolution
  - manual Team selection

### Production evidence

Read-only `fover_db` counts:

- 133 Teams
- 133 valid API-Football provider identities
- 0 invalid/missing provider identities
- 133 linked to `AllowedLeague` by `current_league_id`
- 132 with no Squad Sync State
- 1 with successful complete sync

The current data does not establish that all 133 Teams should be automatically synchronized. Eligibility policy remains a design decision.

## 9. Provider API Credit and Request Efficiency

### Per-Team request count

- Minimum: 1 Provider page request.
- Paginated: 1 request per page.
- Exact formula: `requests = paging.total` for correctly paginated responses.
- Invalid or failure response: collection stops on first invalid/failed page.
- No retry is implemented inside `collect_team_squad`.

### Other callers

- Manual `sync_team_squad`: one complete snapshot collection.
- `PlayerMasterRebuildService.sync_team_squad_photos`: one complete snapshot collection.
- `PlayerMasterRebuildService.rebuild`: one collection per resolved Team.
- Team read API does not call Provider; it reads PostgreSQL/Redis only.
- `TeamProvider.get_team_squad` exists but no verified read path uses it for this read API.

### Missing efficiency controls

- No Provider cache for repeated Squad calls
- No automatic retry layer
- No batch queue
- No scheduler throttling
- No API-Football rate-limit handling
- No credit usage or credit remaining metrics
- Existing logs expose request outcomes and counts but not Provider account credit balance
- Concurrent manual callers are Team-lock protected
- Batch rebuild and manual sync may overlap; batch rebuild itself does not use `sync_team_squad` or Team Squad lock

Provider credit cost cannot be calculated from source because API-Football consumption rules are not represented locally and no credit metadata is implemented.

## 10. Scheduler and Worker

### Existing Scheduler

- Worker entry: `worker.py:16-43`
- Scheduler wrapper: `scheduler_service.py:8-18`
- Scheduler implementation: `app/services/scheduler.py:461-628`

The Worker starts `LiveUpdateScheduler` on startup and stops it on shutdown.

Existing registered job IDs include live sync, fixtures, leagues, standings, odds, lineups, events, statistics, H2H, and injuries. No Squad job ID exists. `EXPECTED_JOB_IDS` and `start()` contain no Squad job: `app/services/scheduler.py:450-628`.

Therefore:

- Automatic Squad Sync job: MISSING
- APScheduler registration: MISSING
- Team selection: MISSING
- Batch processing: MISSING
- Interval/retry schedule: MISSING
- `max_instances`: not applicable to missing job
- Coalescing: not applicable
- Team overlap: not implemented at scheduler level
- Advisory lock: manual Team lock exists, scheduler does not use it for Squad sync
- Worker restart recovery: no persisted scheduled Squad claim

APScheduler listener logging is present for other jobs. Squad-specific failure and missed behavior does not exist.

## 11. Locking and Concurrency

### Lock implementation

- Lock identity: `fover:sync:{resource_type}:{normalized_resource_identity}`
- `pg_try_advisory_xact_lock(hashtextextended(..., 0))` for non-blocking lock
- `pg_advisory_xact_lock(...)` for blocking Player membership lock
- Lock scope: PostgreSQL transaction scoped
- Release: transaction commit/rollback

Evidence: `app/services/resource_lock.py:9-86`.

### Manual Squad lock

The admin endpoint calls:

`run_with_resource_lock(db, "player_squad_photo", team_id, sync)`.

Source: `app/api/admin_player_sync.py:85-146`.

Two manual requests for the same Team receive the same lock identity and one receives 409; no overlap occurs through this endpoint.

### Membership locks

`record_complete_squad` acquires blocking Player locks for every resolved local Player ID:

`fover:sync:player:api-football:{player_id}`.

Evidence: `app/services/player_team_membership_service.py:491-520`.

For concurrent operations against the same Team, the Team lock prevents both manual requests. For operations from another entry point that bypass Team lock, blocking Player locks serialize membership transitions.

### Gaps

- No scheduled-team claim lock
- No Team-level lock in `PlayerSyncService` itself
- No lock preventing a batch rebuild from overlapping manual Squad sync
- Lock releases by transaction/connection termination
- Unexpected process termination releases transaction-scoped lock automatically
- Manual lock prevents duplicate Provider request and duplicate writes

## 12. Membership and Transfer Integration

### Classification

**INTEGRATED**

The complete snapshot is passed by `PlayerSyncService.sync_team_squad` into `PlayerTeamMembershipService.record_complete_squad` with:

- local Team ID
- provider Team ID
- resolved local Player IDs
- generation
- observed timestamp
- provider

Evidence: `app/services/player_sync_service.py:670-732`, `app/services/player_team_membership_service.py:491-520`.

### Verified reconciliation

- Duplicate local Player resolution is rejected
- Memberships are created/updated for observed Players
- One current membership per Provider/Player is protected by unique index
- Team omissions are reconciled over complete snapshots
- Incomplete snapshots do not affect memberships
- Transfer evidence handles Team A omission and Team B appearance
- PENDING transfer and confirmation states are integrated
- Player-level locks serialize reconciliation

Relevant models/migration:

- `app/models/player_team_membership.py:7-38`
- `app/models/player_team_transfer_evidence.py:7-102`
- `alembic/versions/20261127_team_squad_membership.py`

No Phase 1 transfer behavior was reopened or mutated.

## 13. Read API and Cache

### Squad read APIs

- Legacy: `GET /api/teams/{team_id}/squad`
- V2: `GET /api/v2/teams/{team_id}/squad`

Both call `TeamService.get_cached_team_squad`; neither calls Provider.

### Database and Redis

- Redis key: `make_cache_key("team", team_id, "squad")`
- TTL: `REDIS_TTL_TEAM_SQUAD`, configured as 86400 seconds
- Cache hit is accepted only with `_cache_source == "postgres_squad_v1"`
- On miss/failure, data is rebuilt from `TeamSquadSyncState` and the current membership projection
- Cache write failure is logged and does not change database state

Evidence:

- `app/services/team_service.py:189-251`
- `app/core/config.py:33`
- `app/cache.py:13-16, 82-112`

### Visibility and invalidation

- Never-synced Team: `{"error": "squad_not_synced", "team_id": ...}` and no Redis cache write
- Failed/partial sync preserves prior successful PostgreSQL state and cache
- Cache invalidation occurs after `db.commit()` for `SUCCESS_COMPLETE` or `SUCCESS_EMPTY`
- Incomplete data is not made visible through the read service
- If cache invalidation fails, the old Redis payload may remain; cache is tagged and database remains authoritative
- A successful empty snapshot produces a valid empty projection and invalidates cache

## 14. Database Coverage

All database queries below used `BEGIN READ ONLY` and `COMMIT`.

### Production: `fover_db`

Verified container: `fover_postgres`, PostgreSQL 15.

Counts:

| Metric | Count |
|---|---:|
| Total Teams | 133 |
| Teams with valid `api-football` provider identity | 133 |
| Teams without provider identity | 0 |
| Teams linked to allowed League by `current_league_id` | 133 |
| Teams with Squad Sync State | 1 |
| Teams without Squad Sync State | 132 |
| Teams with successful complete sync | 1 |
| Teams with no successful complete sync | 0 |
| Current memberships | 37 |
| Historical memberships | 0 |

Read-only verification SQL:

```sql
BEGIN READ ONLY;
SELECT count(*) FROM teams;
SELECT count(*) FROM teams
WHERE provider='api-football'
  AND provider_id IS NOT NULL
  AND btrim(provider_id) <> '';
SELECT count(*) FROM teams
WHERE provider='api-football'
  AND (provider_id IS NULL OR btrim(provider_id)='');
SELECT count(*) FROM teams t
WHERE t.current_league_id IN (SELECT league_id FROM allowed_leagues);
SELECT count(*) FROM teams t
JOIN team_squad_sync_state s USING(team_id);
SELECT count(*) FROM teams t
LEFT JOIN team_squad_sync_state s USING(team_id)
WHERE s.team_id IS NULL;
SELECT count(*) FROM team_squad_sync_state s
WHERE s.successful_generation > 0;
SELECT count(*) FROM player_team_memberships WHERE is_current;
SELECT count(*) FROM player_team_memberships WHERE NOT is_current;
COMMIT;
```

The one production State row:

- Team ID: 196
- `successful_generation`: 1
- `last_attempt_outcome`: `SUCCESS_COMPLETE`
- `last_complete_player_count`: 37

This row appears consistent with the 37 current memberships, but no Team-name join was included in the count query.

### Isolated: `fover_aud02_test`

The isolated database contained no Teams, Squad State, or memberships. It is not production-equivalent.

Read-only count query results:

- 0 Teams
- 0 valid identities
- 0 Squad State rows
- 0 current/historical memberships

## 15. Existing Test Coverage

### Snapshot/provider tests

- File: `tests/test_player_provider_squad_snapshot.py`
- Covers complete empty, missing paging, provider errors, mismatched Team, inconsistent pagination, transport failure, duplicate/deduplicated player and conflicting duplicate names.
- Missing: actual HTTP provider and live pagination integration.

### Squad membership tests

- File: `tests/test_squad_membership_sync.py`
- Covers partial/failed identity snapshots, empty reconciliation, identity rollback, partial between complete snapshots.
- Missing: real PostgreSQL generation/concurrency in this unit file.

### Squad photo/manual API tests

- File: `tests/test_squad_photo_sync.py`
- Covers manual service, duplicate player rejection, admin route, commit/rollback, lock conflict, cache failure.
- Missing: real Redis/HTTP/worker integration.

### Squad read/cache tests

- File: `tests/test_team_squad_postgres_reads.py`
- Covers PostgreSQL projection, Redis hit/miss, Redis failure fallback, legacy cache rejection, never-synced/failed-first behavior, public routes.

### Squad migration tests

- File: `tests/test_team_squad_membership_migration.py`
- Covers migration columns/table and downgrade structure.

### Transfer integration tests

- Files: `tests/test_player_team_transfer_concurrency_postgresql.py`, `tests/test_player_team_transfer_full_service_postgresql.py`, `tests/test_player_team_transfer_postgresql_runtime.py`
- These are Phase 1 verification/test areas and should not be reopened.
- Squad integration tests exist in squad membership and transfer full-service suites.

### Missing coverage

- No scheduler Squad job registration test
- No batch eligible-Team selection test
- No stale/retry scheduling test
- No repeated concurrent scheduled/manual Provider request test
- No in-progress ownership/restart recovery test
- No automatic batch throttling/rate-limit test
- No older-generation overwrite test
- No Worker shutdown/restart Squad reconciliation test

## 16. Gap Inventory

| ID | Classification | Description | Source evidence | Impact on Auto Sync | Blocks 2.2 design? | Required decision/investigation |
|---|---|---|---|---|---|---|
| GAP-01 | EXISTING | Manual Squad sync endpoint exists | `app/api/admin_player_sync.py:54-164` | Reusable single-Team execution exists | No | Reuse or isolate orchestration |
| GAP-02 | EXISTING | Complete snapshot validation exists | `app/providers/player_provider.py:24-178` | Prevents partial/failed snapshots from reconciliation | No | Preserve or refine validation |
| GAP-03 | EXISTING | Empty snapshot is accepted and advances generation | `app/services/player_sync_service.py:608-732` | Supports legitimate Team emptiness | No | Confirm empty is in business policy |
| GAP-04 | PARTIAL | Generation is persisted but has no durable attempt/claim lifecycle | `TeamSquadSyncState` model and repository | Older-generation protection and recovery are incomplete | Yes | Define attempt identity, ordering, and recovery |
| GAP-05 | MISSING | Scheduled Squad Sync job | `worker.py:16-43`, `app/services/scheduler.py:450-628` | No automatic execution | Yes | Define job registration and interval |
| GAP-06 | MISSING | Eligible Team batch selector | `TeamRepository.list_supported_provider_teams:55-75` | Existing helper is scope-only, not stale/status-aware | Yes | Define eligibility and stale policy |
| GAP-07 | MISSING | State next eligible/retry fields | `team_squad_sync_state.py:15-37` | Scheduler cannot schedule retries reliably | Yes | Decide backoff and retry fields |
| GAP-08 | MISSING | Retry count and error history | State/repository only have one latest error | No bounded retry policy | Yes | Decide counts/windows/history |
| GAP-09 | MISSING | In-progress ownership/lease | No Team/Job lease model found | Worker restart may re-run or duplicate work | Yes | Define claim lease and recovery |
| GAP-10 | RISK | Batch rebuild bypasses generation-aware membership service | `player_master_rebuild_service.py:242-300` | Batch path could use a separate identity/membership behavior | Yes | Clarify one canonical Squad sync path |
| GAP-11 | RISK | Batch rebuild can call Provider outside manual Team lock | `player_master_rebuild_service.py:242-300` | Manual and batch sync can overlap | Yes | Define lock ownership |
| GAP-12 | EXISTING | PostgreSQL transaction-scoped Team lock exists | `resource_lock.py:9-86`, admin API:85-146 | Prevents known manual overlap | No | Reuse with scheduler/batch |
| GAP-13 | MISSING | Scheduler batch throttling/rate limiting | No Squad job or throttle code found | Automatic sync can create excessive calls | Yes | Define batch size/interval/request limits |
| GAP-14 | PARTIAL | Provider API pagination is supported | `player_provider.py:24-178` | Request count calculable | No | Preserve, add observability |
| GAP-15 | RISK | No Provider credit/rate-limit observability | Provider code and logs | Credit usage cannot be controlled or predicted | Yes | Add credit/request metrics design |
| GAP-16 | EXISTING | Failed snapshot preserves existing memberships/cache | `player_sync_service.py:588-670`, `team_service.py:189-251` | Safe failure behavior | No | Preserve |
| GAP-17 | EXISTING | Read APIs do not call Provider | `team_service.py:189-251`, `api/teams.py:27-35` | Separates read from sync | No | Preserve |
| GAP-18 | RISK | Cache invalidation failure leaves stale Redis until TTL | `admin_player_sync.py:67-79` | Database may be newer than cached read | Partial | Decide stale-cache/recovery behavior |
| GAP-19 | EXISTING | Membership and transfer integration exists | `player_team_membership_service.py:491-620` | Required Squad data reaches Phase 1 transfer logic | No | Preserve; do not redesign |
| GAP-20 | NOT VERIFIED | Actual worker restart and scheduled Squad continuation | No Squad scheduler path exists | Automatic lifecycle cannot be verified | Yes | Scheduler design and restart test |
| GAP-21 | EXISTING | Production and isolated DB evidence differs | Database inspection | Isolated DB cannot validate production counts | No | Use separate production/isolated test policy |

## 17. Risks and Blockers

### Risk R1 - No automatic entry point

There is no registered Squad APScheduler job. `READY WITH BLOCKERS` design work must include a scheduler entry point and batch selector.

### Risk R2 - State is not scheduler-ready

The State table lacks retry, next eligible, lease, and in-progress fields. `last_attempted_at` and `last_complete_at` can support stale queries but are not sufficient for robust scheduling.

### Risk R3 - Two sync implementations

`PlayerSyncService.sync_team_squad` is generation-aware and reconciles memberships. `PlayerMasterRebuildService.rebuild` is scope/batch-oriented and updates identities/memberships by a different path. Phase 2.2 must define whether to converge these paths.

### Risk R4 - Provider and batch overlap

The batch rebuild path does not use the manual `player_squad_photo` lock. Overlap with manual sync is therefore possible if rebuild is externally invoked.

### Risk R5 - No explicit active Team status

Team model fields do not include a status/active flag. Eligibility cannot exclude inactive Teams without an external or newly designed rule.

### Risk R6 - Redis stale window

After commit, Redis invalidation failure leaves the old payload until TTL or later invalidation. Database remains updated, but the cache may temporarily differ.

### Risk R7 - Provider traffic

Repeated manual calls, batch rebuild calls, pagination, and failed/successful overlapping calls can cause repeated requests. No credit-aware throttling or budget exists.

### Blocker list

The following are blockers to final Phase 2.2 design approval:

1. Eligibility policy
2. Sync freshness interval
3. Retry/backoff policy
4. Batch size and request throttle
5. State lease/recovery model
6. Canonical sync orchestration between manual and batch paths

## 18. Recommended Phase 2.2 Design Requirements

1. Add a scheduler job that invokes one canonical Team sync service.
2. Define eligible Teams by valid Provider identity, allowed League/current League, season rule, active rule if available, and current Squad Sync State.
3. Add explicit state fields or a separate job table for next eligible time, retry count, in-progress owner, lease, and last outcome.
4. Add Team-level claim/advisory locking shared by manual and scheduled sync.
5. Preserve complete snapshot validation and reject partial/failed/identity responses before reconciliation.
6. Define a durable generation/attempt ordering mechanism and prevent stale generations from overwriting newer state.
7. Use batches with bounded size and spacing.
8. Implement request/credit metrics and Provider rate-limit handling.
9. Preserve PostgreSQL commit before cache invalidation and retain prior data on failed sync.
10. Add Scheduler restart recovery using PostgreSQL state/leases, not in-memory state.
11. Converge or explicitly separate manual, rebuild, and auto-sync paths.
12. Do not change accepted Phase 1 transfer behavior.

## 19. Files Inspected

- `app/api/admin_player_sync.py`
- `app/api/teams.py`
- `app/api/v2/player_contracts.py`
- `app/providers/player_provider.py`
- `app/providers/team_provider.py`
- `app/services/player_sync_service.py`
- `app/services/player_team_membership_service.py`
- `app/services/player_master_rebuild_service.py`
- `app/services/team_service.py`
- `app/services/resource_lock.py`
- `app/services/scheduler.py`
- `app/repositories/team_repository.py`
- `app/repositories/team_squad_sync_state_repository.py`
- `app/repositories/player_team_membership_repository.py`
- `app/repositories/allowed_league_repository.py`
- `app/models/team.py`
- `app/models/team_squad_sync_state.py`
- `app/models/player_team_membership.py`
- `app/models/player_team_transfer_evidence.py`
- `app/models/allowed_league.py`
- `app/models/league_season.py`
- `app/cache.py`
- `app/core/config.py`
- `worker.py`
- `scheduler_service.py`
- `app/main.py`
- `alembic/versions/20261127_team_squad_membership.py`
- `tests/test_player_provider_squad_snapshot.py`
- `tests/test_squad_membership_sync.py`
- `tests/test_squad_photo_sync.py`
- `tests/test_team_squad_postgres_reads.py`
- `tests/test_team_squad_membership_migration.py`
- `tests/test_resource_lock.py`
- `tests/test_player_master_rebuild_service.py`

The existing transfer implementation report was also consulted only as project context and was not used as Squad runtime evidence.

## 20. Git Status and Safety Confirmation

Before and after the audit, the Git working tree was dirty.

Existing dirty/untracked changes were preserved. This audit:

- created only `docs/PLAYER_SQUAD_AUTO_SYNC_PHASE_2_1_AUDIT_REPORT.md`
- did not modify application source
- did not modify tests
- did not create or apply migrations
- did not modify database records
- did not call API-Football
- did not call synchronization endpoints
- did not trigger scheduled jobs
- did not restart Worker/API/Redis/PostgreSQL
- did not mutate Redis

Database access was read-only and used `BEGIN READ ONLY` for inspection transactions.

## 21. Final Verdict

`READY WITH BLOCKERS FOR PHASE 2.2 DESIGN`

Verified evidence supports a design phase: the existing manual sync, provider validation, state, membership reconciliation, transfer integration, and read/cache architecture are usable foundations.

Phase 2.2 design is blocked by missing automatic scheduling, eligible stale Team selection, retry policy, in-progress ownership/recovery, Provider throttling, and convergence of manual/batch sync orchestration.
