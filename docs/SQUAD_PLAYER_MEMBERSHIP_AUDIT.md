# Squad and Player Membership Audit

**Scope:** Read-only source-code audit of the backend's API-Football Squad ingestion, Player Master, Player-Team Membership, read endpoints, cache paths, scheduler registration, migrations, and relevant tests.

**Runtime status:** Source paths were traced, but no API endpoint, provider request, scheduler job, Docker container, or PostgreSQL query was run for this audit. Database schema/data state and runtime execution are therefore **NOT VERIFIED**. Tests were inspected but not run. No application code, tests, migrations, scheduler configuration, or database records were changed.

## 1. Executive Summary

1. **The current public Squad endpoints are not PostgreSQL-first.** `GET /api/teams/{team_id}/squad` and `GET /api/v2/teams/{team_id}/squad` return an API-Football-derived payload from Redis when cached, and otherwise call `/players/squads`. On a cache miss, PostgreSQL is used to resolve the local Team's provider ID; the endpoints do not read `player_team_memberships`.
2. **The active write endpoint is photo-only.** The admin-only `POST /api/admin/players/squad-photos/sync/{team_id}` collects the paginated provider squad and inserts/updates Player Master photo fields. It commits or rolls back the transaction, but does not record Squad membership.
3. **Membership writes exist in services but are not wired into an API or scheduled job found in the application call graph.** `PlayerSyncService.sync_team_squad` and `PlayerMasterRebuildService.rebuild` call the membership service, but the former uses a one-request, non-paginated provider method and neither has an application route or scheduler caller identified. The active admin route calls only `sync_team_squad_photos`.
4. **Transfer closure is present in current source.** `PlayerTeamMembershipService.record_current_squad` calls `close_other_current_memberships` when an existing current membership is for a different Team. This corrects the earlier concern that this call was absent. It still does not close memberships for players absent from a later complete Squad.
5. **The schema supports canonical identities and membership history.** `players` has a unique `(provider, provider_id)` identity; memberships reference local Player and Team IDs and contain `valid_from`, `valid_to`, and `is_current`. A partial unique index enforces at most one current membership per `(provider, player_id)`. Neither the membership nor Player schema stores shirt number; Player has a general `position` field but membership-specific position is not represented.
6. **The provider collector can paginate, but its completeness signal is not sufficiently strict.** It treats absent or malformed paging metadata as a one-page success, accepts empty response lists as success, does not inspect the provider `errors` field, and does not verify each returned Team ID. Pagination page-shape failures are reported, and the active photo route rejects those results before writing.
7. **Squad API identifiers are inconsistent.** The legacy Team Squad response puts the provider Player ID in `player_id`; v2 separately exposes the local canonical ID (nullable) and provider ID. Neither endpoint reads membership data.

## 2. Endpoint Inventory and Source-Level Classification

The router prefixes are registered in [`main.py`](../app/main.py#L103). Public GET handlers have a database dependency but no authentication dependency. The admin POST requires `current_active_admin`.

| Endpoint | Method | Handler / response | Authentication | Main service | Provider | PostgreSQL read | PostgreSQL write | Cache | Classification |
|---|---|---|---|---|---|---|---|---|---|
| `/api/teams/{team_id}/squad` | GET | `get_team_squad`; [`TeamSquadResponse`](../app/schemas/team.py#L59) | Public | `football_service.get_team_squad` → `TeamService.get_cached_team_squad` | Yes, on cache miss | Team identity only, on cache miss; no Player or Membership query | No | Redis key `fover:team:{id}:squad`, TTL 24h | **CONDITIONAL** — cache hit returns cached provider-derived payload; miss reads Team identity and calls provider |
| `/api/v2/teams/{team_id}/squad` | GET | `get_team_squad_v2`; [`SquadResponseV2`](../app/schemas/player_v2.py#L33) | Public | Same Team service, then `PlayerRepository` lookups | Yes, on cache miss | Team identity on miss and one Player lookup per returned provider player; no Membership query | No | Same underlying Team Squad cache | **CONDITIONAL** — provider-backed cache/service path plus local identity lookups |
| `/api/admin/players/squad-photos/sync/{team_id}` | POST | `sync_team_squad_photos`; `SquadPhotoSyncResponse` | Admin | `PlayerMasterRebuildService.sync_team_squad_photos` → `PlayerSyncService.sync_squad_player_photo` | Yes; paginated collector | Team lookup and Player identity/photo reads | Player Master insert/photo update; transaction committed by route | No Squad cache invalidation found | **DB READ + WRITE** — provider is also called on the successful sync path |
| `/api/v2/players/{player_id}` | GET | `get_player_by_local_id`; [`PlayerV2Response`](../app/schemas/player_v2.py#L6) | Public | `PlayerRepository.get_by_id` directly | No | Player row | No | No | **DB READ** |
| `/api/v2/players/provider/{provider}/{provider_player_id}` | GET | `get_player_by_provider_identity`; [`PlayerV2Response`](../app/schemas/player_v2.py#L6) | Public | `PlayerRepository.get_by_provider_id` directly | No | Player row | No | No | **DB READ** |

The two Player GET routes are included as supporting Player Master APIs; they are not Squad membership reads. No membership GET endpoint or full Squad-sync API route was found. The `rebuild()` method is a service method, not a registered route.

### Source verification versus runtime verification

| Endpoint / path | Source verified | Database behavior verified at source | Runtime execution verified |
|---|---|---|---|
| Public Team Squad GETs | Yes | Yes: Team identity read on miss; v2 also reads Player rows; no membership read/write | **NOT VERIFIED** |
| Admin Squad photo sync | Yes | Yes: source performs Player reads/writes and route commits/rolls back | **NOT VERIFIED** |
| Player Master GETs | Yes | Yes: repository reads Player rows | **NOT VERIFIED** |
| `PlayerSyncService.sync_team_squad` | Yes, method only | Yes: capable of Player and Membership writes; no commit in method | **NOT VERIFIED; no application caller found** |
| `PlayerMasterRebuildService.rebuild` | Yes, method only | Yes: capable of Team-context, Player, and Membership writes; no commit in method | **NOT VERIFIED; no application caller found** |

## 3. API-by-API Data Flow

### 3.1 `GET /api/teams/{team_id}/squad`

Source path: [`teams.py`](../app/api/teams.py#L28) → [`football.py`](../app/services/football.py#L296) → [`TeamService.get_cached_team_squad`](../app/services/team_service.py#L184).

1. The handler calls the service and returns the declared Team Squad schema. It does not authenticate the request.
2. The service checks Redis key `fover:team:{team_id}:squad` first.
3. On a cache hit, it returns the cached payload without reading PostgreSQL or calling API-Football.
4. On a cache miss, it reads the local Team by local `team_id` to obtain `Team.provider_id`.
5. It calls [`TeamProvider.get_team_squad`](../app/providers/team_provider.py#L120), which makes one `/players/squads?team=...` request. This path does not collect additional pages.
6. It maps the provider player's `id` into response field `player_id`, and maps provider name, age, nationality, position, and photo. It does not consult Player Master or Membership.
7. A non-empty provider response is cached for [`REDIS_TTL_TEAM_SQUAD = 86400`](../app/core/config.py#L33). A missing or empty `response` returns `{team_id, team_name: None, players: []}` without caching.
8. The route treats that empty object as a successful response because it contains no `"error"` key. Thus the source can turn an exhausted provider request returning `None` into a success-shaped empty Squad.

**Classification:** Conditional. PostgreSQL is an identity lookup only on a Redis miss; provider data is the Squad source. No local Squad/Membership read, write, transaction commit, or membership cache invalidation occurs in this endpoint.

### 3.2 `GET /api/v2/teams/{team_id}/squad`

Source path: [`player_contracts.py`](../app/api/v2/player_contracts.py#L61) → same Team service → `PlayerRepository.get_by_provider_id`.

The base Squad is the same Redis/provider payload described above. The v2 handler then loops through every returned player and performs a separate Player Master lookup. When found, it substitutes the local Player Master ID into `player_id`; it always places the provider ID in `provider_player_id`. When no Player Master row exists, `player_id` is `null`. This is a per-player query pattern; `PlayerRepository.get_many_by_provider_ids` exists but is not used here.

The handler does not read Membership, does not provide DB data when the provider path is unavailable, and does not populate provider-only players as Player Master rows.

**Classification:** Conditional. The route performs Player Master reads for returned records; the actual Squad list still comes from Redis/provider, not PostgreSQL.

### 3.3 `POST /api/admin/players/squad-photos/sync/{team_id}`

Source path: [`admin_player_sync.py`](../app/api/admin_player_sync.py#L55) → [`sync_team_squad_photos`](../app/services/player_master_rebuild_service.py#L59) → [`sync_squad_player_photo`](../app/services/player_sync_service.py#L289) → [`PlayerRepository.upsert_squad_photo`](../app/repositories/player_repository.py#L105).

1. The route requires an active admin and interprets `team_id` as a local Team ID.
2. The service reads that Team, validates its API-Football identity, and calls the paginated `PlayerProvider.collect_team_squad`.
3. It rejects duplicate provider Player IDs before starting per-player photo writes.
4. Each photo operation looks up the exact `(provider, provider_id)` Player identity and uses the identity resolver. It inserts a Player with name/photo when eligible, or updates only photo for an existing Player. It does not write nationality, age, position, or Membership through this route.
5. The route commits after the service returns successfully; exceptions cause rollback. It uses a team-scoped resource lock and reports conflict if another photo sync is running.
6. No invalidation of `fover:team:{id}:squad` was found after commit.

**Classification:** DB READ + WRITE, with a direct provider call. This is a photo synchronization operation, not a Squad/Membership synchronization operation.

### 3.4 Supporting Player Master GETs

The v2 Player GET handlers read `players` through `PlayerRepository` directly. They make no provider request and do not read Membership. This is direct repository access from the API route rather than a Player read-service abstraction.

## 4. API-Football `/players/squads` Audit

### Provider paths and pagination

- [`PlayerProvider.get_team_squad`](../app/providers/player_provider.py#L16) and [`TeamProvider.get_team_squad`](../app/providers/team_provider.py#L120) each issue a single `/players/squads` request.
- [`PlayerProvider.collect_team_squad`](../app/providers/player_provider.py#L20) is the paginated path. It reads first-page `paging.current` and `paging.total`, requests subsequent pages, and returns `PAGINATION_FAILURE` if a later page does not contain a response list.
- If `paging` is absent, fields are not integers, or `total < current`, the collector resets to a one-page success. It does not establish that the response was complete in those cases.
- The collector accepts a valid `response: []` as `SUCCESS`, does not inspect top-level provider `errors`, and does not verify that returned `team.id` equals the requested team ID. It collects `players` from all response objects and does not deduplicate provider Player IDs.
- The shared HTTP client retries request exceptions/status failures up to two retries, then returns `None`; its ordinary `get` path does not surface a typed request result. The collector does not distinguish an HTTP 200 provider error body from an authoritative empty Squad.

### Provider fields and normalization

The documented Squad payload includes `id`, `name`, `age`, `nationality`, `position`, `number`, and `photo`. [`normalize_squad_player`](../app/services/player_sync_service.py#L60) retains provider ID, name, nationality, position, and photo; age and shirt number are discarded. It sets birth-date/profile details to null. The generic Player upsert uses `COALESCE`-style updates, so null incoming attributes do not overwrite existing non-null profile values.

The active photo route uses only photo (and name when creating a Player). The dormant full-rebuild and legacy sync methods use the normalizer and can populate Player position, nationality, name, and photo. Neither persists age or shirt number.

### Completeness conclusion

**PARTIAL:** the page collector does collect all pages when the provider advertises valid, stable pagination metadata and every requested page is well-formed. Source code does not establish completeness when metadata is missing/malformed, a top-level provider error is paired with an empty response, the returned Team identity is wrong, or provider paging changes mid-collection.

## 5. PostgreSQL Models, Relationships, and Migrations

### Tables found in source

| Table | Role | Source evidence |
|---|---|---|
| `players` | Canonical Player Master. Provider identity is unique; stores name, nationality, birth details, position, and photo. No `age` or shirt-number column. | [`player.py`](../app/models/player.py#L19), [`5d5d1902d0d5_add_player_master_table.py`](../alembic/versions/5d5d1902d0d5_add_player_master_table.py#L17) |
| `player_team_memberships` | Player-Team relationship/history. Foreign keys to local Player and Team IDs; stores provider Team identity, `valid_from`, `valid_to`, `is_current`, source, and timestamps. No shirt number or membership-specific position. | [`player_team_membership.py`](../app/models/player_team_membership.py#L7), [`9a1b2c3d4e5f_add_player_event_identity_and_membership.py`](../alembic/versions/9a1b2c3d4e5f_add_player_event_identity_and_membership.py#L22) |
| `teams` | Team Master. `(provider, provider_id)` unique constraint; local Team ID is the membership foreign key. | [`team.py`](../app/models/team.py#L7) |

The Player and Team repositories resolve exact provider identity to local canonical IDs. Membership rows reference those local IDs, not provider Player IDs. The unique constraint on Player `(provider, provider_id)` prevents duplicate Player Master rows for one provider identity. The partial unique index from [`20261117_player_team_membership_current_index.py`](../alembic/versions/20261117_player_team_membership_current_index.py#L15) allows at most one current membership for the same `(provider, player_id)`. A separate partial index handles legacy rows whose `valid_from` is null in [`9c3d4e5f6a7b_add_current_membership_identity_index.py`](../alembic/versions/9c3d4e5f6a7b_add_current_membership_identity_index.py#L15).

**Interpretation:** same-provider multiple current Team memberships are prevented by the current-membership index. Because the index is scoped by `provider`, it does not impose a cross-provider global one-team rule on a Player row reused across providers.

### Membership lifecycle behavior in source

`record_current_squad` resolves the Team by `(provider, provider_team_id)`, resolves each Player by `(provider, provider_player_id)`, acquires a per-Player transaction-scoped advisory lock, and wraps each transition in a nested transaction/savepoint. If the target current membership already exists, it skips the insert. If a different current Team exists, it calls `close_other_current_memberships`; the repository sets the other row(s) to `is_current = false`, `valid_to = now()`, and updates `updated_at`, then the service upserts the new current membership.

The repository flushes but does not commit. The membership service does not delete historical rows. Commit/rollback is controlled by an outer caller.

**Limit:** no inspected method reconciles a Team's current memberships against a complete new Squad snapshot. A player omitted from a Squad is not closed; an empty Squad therefore closes nobody. This is distinct from transfer handling, which is implemented for a player observed at another Team.

### Runtime schema status

The models and migrations were inspected only. Alembic revision state, current local PostgreSQL table definitions, actual row counts, foreign-key integrity, and whether these migrations are applied are **NOT VERIFIED** in this audit.

## 6. Sync Paths, Transaction Boundaries, and Scheduler

### Paths that exist in source

1. **Active route: photo-only path.** Admin route calls `sync_team_squad_photos`, not `rebuild` and not membership recording. It gathers all advertised pages, rejects duplicate identities, then writes photos. The route commits/rolls back around the operation.
2. **Legacy `PlayerSyncService.sync_team_squad`.** This method calls the one-page `PlayerProvider.get_team_squad`, normalizes/upserts Players, then calls `record_current_squad`. It has no internal commit and catches broad exceptions to return a failure-shaped result. No API or scheduler caller was found.
3. **`PlayerMasterRebuildService.rebuild`.** This method calls `collect_team_squad`, upserts Player Masters and memberships, and returns aggregate metrics. It has no internal commit/rollback and no registered API or scheduler caller was found. It continues after per-Team exceptions, so earlier writes can remain staged in the caller's session even when the final result is false; a caller must explicitly roll back rather than commit a failed rebuild.
4. **Scope discovery for `rebuild`.** `resolve_scope` loops allowed Leagues, fetches provider Team lists, and appends teams per League without a global provider-Team-ID de-duplication pass. A Team appearing in multiple allowed Leagues can therefore be included more than once if this dormant rebuild is invoked. It delegates Team creation to TeamSyncService, but then calls `TeamRepository.update_team_context` directly.

### Scheduler registration

The worker starts `LiveUpdateScheduler` through [`scheduler_service.py`](../scheduler_service.py#L13) and [`worker.py`](../worker.py#L29). The scheduler's expected job IDs and registered jobs include fixtures, standings, odds, lineups, events, H2H, and injuries, but no Squad, Player Master rebuild, or Membership sync job: [`scheduler.py`](../app/services/scheduler.py#L446), [`scheduler.py`](../app/services/scheduler.py#L528). This verifies source registration only; no scheduler runtime was started.

### Provider failures, empty results, and retries

- The shared HTTP client retries ordinary request failures up to two times, then returns `None` ([`football_client.py`](../app/services/base/football_client.py#L150)).
- The public Team Squad service converts missing/empty provider results into an empty Squad object; the public route can return that object with HTTP success rather than surfacing a provider failure.
- The admin photo route treats an invalid collector status as a provider failure and rolls back, but a syntactically valid empty response is accepted as successful collection. Because the collector ignores top-level `errors`, an error payload with an empty response can be mistaken for a successful empty roster.
- The dormant full rebuild reports failed teams but does not itself roll back earlier writes. It also increments invalid-record metrics without including those metrics in its final `success` predicate.

No evidence was found that a failed/empty response currently closes memberships, because the membership path is not active and no removal reconciliation exists. The target implementation must preserve that safety property.

## 7. Redis Cache Audit

- The public Team Squad service reads Redis before PostgreSQL/provider and caches only non-empty results for 86,400 seconds.
- Cache get failures degrade to cache misses, and cache set failures are logged and swallowed by the cache facade. A Redis outage therefore makes the public endpoint take the provider path; it does not make the endpoint fall back to Membership data.
- Empty/provider-failure results are not cached, so repeated requests can repeat provider calls while the provider remains unavailable or empty.
- No deletion of the Squad key was found in the admin photo-sync path or the Player/Membership sync code. TeamSyncService invalidates the base Team cache key, not the Squad subkey.
- v2 performs Player identity lookups after retrieving the cached/provider roster, so the Redis key does not cache canonicalized v2 Player IDs.

**Conclusion:** the current Squad cache caches provider payloads, not a PostgreSQL Squad projection. It can return stale provider data for up to 24 hours and creates repeated provider calls on cache misses/failures. It is not an authoritative persistence or freshness mechanism.

## 8. Findings

Each label describes source evidence, not proof that the path has been executed in production.

| ID | Status | Finding |
|---|---|---|
| F1 | **DEFECT** | Both public Squad endpoints use Redis/provider data as the roster source; neither reads `player_team_memberships`. PostgreSQL-first Squad reads are not implemented. Evidence: [`TeamService.get_cached_team_squad`](../app/services/team_service.py#L184), [`get_team_squad_v2`](../app/api/v2/player_contracts.py#L62), Membership repository reads in [`player_team_membership_repository.py`](../app/repositories/player_team_membership_repository.py#L33). |
| F2 | **MISSING** | No application route or scheduler registration invokes the full Player/Membership sync. The active admin route is photo-only. The two full membership methods are presently source capabilities, not verified operational paths. Evidence: [`admin_player_sync.py`](../app/api/admin_player_sync.py#L55), [`PlayerSyncService.sync_team_squad`](../app/services/player_sync_service.py#L492), [`PlayerMasterRebuildService.rebuild`](../app/services/player_master_rebuild_service.py#L242), [`LiveUpdateScheduler.EXPECTED_JOB_IDS`](../app/services/scheduler.py#L446). |
| F3 | **DEFECT** | Membership snapshots are additive only. `record_current_squad` handles an observed transfer but does not close a current membership omitted from a later complete Team snapshot. Removed Players can remain current indefinitely if this path is eventually wired unchanged. Evidence: [`record_current_squad`](../app/services/player_team_membership_service.py#L37), available close operation [`close_other_current_memberships`](../app/repositories/player_team_membership_repository.py#L116). |
| F4 | **PARTIAL** | Transfer closure is implemented and protected by a per-Player advisory lock/savepoint; current source calls `close_other_current_memberships`. It is not reached by the active photo endpoint or public read paths. Evidence: [`record_current_squad`](../app/services/player_team_membership_service.py#L70), closure call at [`player_team_membership_service.py`](../app/services/player_team_membership_service.py#L96), mocked transfer test [`test_player_master_rebuild_service.py`](../tests/test_player_master_rebuild_service.py#L209). |
| F5 | **PARTIAL** | Pagination is collected when valid metadata advertises more pages, but missing/invalid metadata defaults to one-page success. Provider `errors`, Team-ID consistency, and paging-total consistency are not validated. A partial response can be accepted as complete. Evidence: [`collect_team_squad`](../app/providers/player_provider.py#L20), paging fallback at [`player_provider.py`](../app/providers/player_provider.py#L39), page handling at [`player_provider.py`](../app/providers/player_provider.py#L52). |
| F6 | **DEFECT** | Provider outage/empty data can be presented as an empty successful public Squad. `FootballAPIClient.get` returns `None` after retries; `TeamService` returns a no-error empty payload and the API handler accepts it. Evidence: [`FootballAPIClient.request`](../app/services/base/football_client.py#L145), [`TeamService.get_cached_team_squad`](../app/services/team_service.py#L198), public route [`teams.py`](../app/api/teams.py#L28). |
| F7 | **PARTIAL** | Persistence is incomplete for Squad fields. Player Master stores general position and photo but not age; membership stores neither shirt number nor membership-specific position. The active route updates only photo. Evidence: [`Player`](../app/models/player.py#L33), [`Player.position`](../app/models/player.py#L42), [`PlayerTeamMembership`](../app/models/player_team_membership.py#L30), [`normalize_squad_player`](../app/services/player_sync_service.py#L60), photo-only sync [`sync_squad_player_photo`](../app/services/player_sync_service.py#L289). |
| F8 | **DEFECT** | The legacy Team Squad `player_id` field contains the provider ID, while v2 `player_id` is a local canonical ID and `provider_player_id` contains the provider ID. The same concept has inconsistent semantics across APIs. Evidence: [`TeamService` provider mapping](../app/services/team_service.py#L202), [`TeamSquadPlayer`](../app/schemas/team.py#L50), [`get_team_squad_v2`](../app/api/v2/player_contracts.py#L72), [`SquadPlayerV2`](../app/schemas/player_v2.py#L23). |
| F9 | **PARTIAL** | v2 performs one Player repository lookup per Squad entry even though a batch lookup exists. Player GET endpoints also call repositories directly rather than a read Service. Evidence: [`get_team_squad_v2`](../app/api/v2/player_contracts.py#L72), batch method [`PlayerRepository.get_many_by_provider_ids`](../app/repositories/player_repository.py#L29), direct Player GETs [`player_contracts.py`](../app/api/v2/player_contracts.py#L38). |
| F10 | **PARTIAL** | Successful photo writes do not invalidate the cached Team Squad key. The current GET path can serve the provider-derived snapshot until the 24-hour TTL expires. Evidence: photo-route commit [`admin_player_sync.py`](../app/api/admin_player_sync.py#L70), Squad key and write [`TeamService`](../app/services/team_service.py#L187), TTL [`config.py`](../app/core/config.py#L33), TeamSyncService invalidates only the base key [`team_sync_service.py`](../app/services/team_sync_service.py#L76). |
| F11 | **PARTIAL** | The dormant broad rebuild can request the same provider Team more than once when it appears under multiple allowed Leagues; scope construction has no global provider-Team-ID de-duplication. Evidence: per-League Team accumulation [`resolve_scope`](../app/services/player_master_rebuild_service.py#L133), request count [`player_master_rebuild_service.py`](../app/services/player_master_rebuild_service.py#L231), nested rebuild loop/provider call [`player_master_rebuild_service.py`](../app/services/player_master_rebuild_service.py#L268). |
| F12 | **DEFECT (dormant path)** | The identity resolver can return `RESOLVED_EXISTING` for a uniquely matched legacy Player row with a null/empty provider ID, but `PlayerSyncService.upsert_player` then requires an exact `(provider, provider_id)` row and raises when it is absent. Null violates the declared model constraint, but an empty string is queryable; the dormant rebuild cannot complete that legacy-reuse case as written. Evidence: [`PlayerIdentityResolutionService`](../app/services/player_identity_resolution_service.py#L168), candidate resolution [`player_identity_resolution_service.py`](../app/services/player_identity_resolution_service.py#L184), exact lookup [`PlayerSyncService.upsert_player`](../app/services/player_sync_service.py#L455). |
| F13 | **PARTIAL** | The dormant rebuild continues after Team failures and has no transaction boundary of its own. Its caller must roll back staged writes on aggregate failure. Its final success predicate also does not include the invalid-record count. Evidence: per-Team loop/catch [`rebuild`](../app/services/player_master_rebuild_service.py#L268), invalid count [`player_master_rebuild_service.py`](../app/services/player_master_rebuild_service.py#L282), final predicate [`player_master_rebuild_service.py`](../app/services/player_master_rebuild_service.py#L318). |
| F14 | **PARTIAL** | In `resolve_scope`, `PlayerMasterRebuildService` delegates Team creation to TeamSyncService but then updates Team context through TeamRepository directly. This would cross the Team write-orchestration boundary if the dormant rebuild is activated. Evidence: TeamSyncService call [`player_master_rebuild_service.py`](../app/services/player_master_rebuild_service.py#L189), direct repository update [`player_master_rebuild_service.py`](../app/services/player_master_rebuild_service.py#L199). |
| F15 | **UNVERIFIED** | No Flutter source exists in this backend workspace; client assumptions about Player IDs, optional fields, empty responses, and Squad refresh behavior could not be verified. |
| F16 | **UNVERIFIED** | Current PostgreSQL contents, applied Alembic revision, live Redis state, provider response behavior, and whether any external/manual process invokes the dormant methods were not inspected or executed. |

## 9. Existing Tests and Coverage Gaps

Relevant tests inspected (not run):

- [`test_player_master_rebuild_service.py`](../tests/test_player_master_rebuild_service.py#L23) covers a two-page collector example, membership first-write/transfer/idempotency behavior, and mocked rebuild outcomes.
- [`test_player_team_membership_service.py`](../tests/test_player_team_membership_service.py#L60) covers lock/savepoint sequencing and rollback propagation with fakes.
- [`test_squad_photo_sync.py`](../tests/test_squad_photo_sync.py#L243) covers local-Team scoping, duplicate provider IDs, photo validity/identity handling, and admin commit/rollback behavior.
- [`test_player_team_membership_migration.py`](../tests/test_player_team_membership_migration.py#L27) tests the migration's duplicate-current preflight with mocked Alembic operations.

Not covered by the inspected tests: actual PostgreSQL membership SQL and foreign keys; explicit removal reconciliation; empty authoritative Squad versus provider error; absent/invalid paging metadata; top-level `errors`; wrong returned Team ID; stale/concurrent snapshots; API GET database/provider behavior; Redis cache invalidation; canonical ID parity; or scheduled-job registration/runtime.

## 10. Recommended Next Steps

1. Approve a single complete Squad synchronization flow before implementation.
2. Make provider collection completeness explicit and reject incomplete/ambiguous responses before persistence.
3. Extend Membership orchestration to reconcile absent players only after a validated complete snapshot; never delete historical rows.
4. Add scheduled and manual triggers that call the same sync implementation; do not activate the broad rebuild as-is.
5. Change public Squad reads to query PostgreSQL through a read Service and repository; make Redis an optional cache of that DB-derived projection, never a provider fallback.
6. Decide the response compatibility policy for provider versus local `player_id`, age, and shirt number.
7. Add the narrowly required schema support and tests before enabling the scheduler.

## 11. Limitations

This is a source audit, not a runtime health check. No local Docker/PostgreSQL evidence is included; no provider request was initiated; no cache entry was read or invalidated; no scheduler or endpoint was run; and no application or test behavior is claimed as runtime-verified.
