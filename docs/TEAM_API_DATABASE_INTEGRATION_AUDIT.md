# Fover Team API Database Integration Audit

**Audit date:** 2026-11-26
**Scope:** Team master APIs and API routes that directly resolve, synchronize, or persist Team identities.
**Execution mode:** Read-only source review and read-only local PostgreSQL queries. No API endpoint or API-Football request was invoked.

## 1. Executive summary

- The registered `/api/teams` router exposes **seven GET endpoints** and no Team-specific POST, PUT, PATCH, or DELETE endpoint. The routes are registered in [`main.py`](../app/main.py#L109).
- Team profile, match, and standings responses use PostgreSQL on their database path. Redis hits can bypass the database for some or all of a request.
- Team squad and team statistics call API-Football through `TeamService` on a cache miss, after reading the local Team row for its provider identity. Their provider-derived payloads are cached in Redis, **not persisted to PostgreSQL**.
- Team master inserts and updates are performed through `TeamSyncService` → `TeamRepository` for the exposed league and fixture synchronization flows. Those operations commit or roll back with their enclosing API transaction. No Team deletion path was found.
- Additional Team-aware routes include a v2 squad read, an admin squad-photo sync, league/fixture sync routes that can create or update Team masters, and Team-linked standings, H2H, and injury routes. These are itemized below.
- The local Docker database snapshot contains **133 Team rows**. All have a non-NULL `api-football` provider identity; duplicate provider identities and duplicate normalized name/country pairs were not observed. Team references from the inspected match and standings tables had no orphan IDs.
- The main confirmed implementation risks are stale per-Team match/fixture caches after fixture sync, direct ORM reads in the Team router, and one non-routed service path that updates Team context through the repository without going through `TeamSyncService`.

### Direct answer

| Question | Finding |
|---|---|
| Which Team APIs actually use PostgreSQL? | Team details, matches, finished matches, and standings use local Team/Match/LeagueSeason/Standings rows. Fixtures use local Match rows on a cache miss. Squad/statistics read the Team row for provider identity on a cache miss. |
| Which Team APIs bypass PostgreSQL? | Redis cache hits bypass PostgreSQL. There is no Team endpoint whose only source is PostgreSQL-free API-Football; squad/statistics need a local Team identity on a cache miss. |
| Which APIs call API-Football directly? | Team squad and team statistics reads call it on cache misses. League and fixture sync can call TeamProvider for Team data; separate H2H and injury sync routes use providers but do not write Team master rows. |
| Which APIs write Team rows? | No route under `/api/teams` writes. Admin league sync and admin match fixture sync can create/update Team master rows via `TeamSyncService`. |
| Which endpoints return provider-derived Team data without PostgreSQL persistence? | Team squad and statistics (including the v2 squad wrapper). They normalize the provider response and cache it in Redis; they do not persist it to PostgreSQL. |

## 2. Scope, evidence rules, and verification status

The Team API inventory includes:

1. All routes under `/api/teams`.
2. The v2 team squad route and admin route keyed by `team_id`.
3. API routes that invoke Team synchronization or resolve Team identities while synchronizing standings, H2H, or injuries.
4. The match/league read routes that expose Team-linked rows, identified separately so Match data is not mistaken for a read of the `teams` table.

Source references below link to the current worktree. The worktree contained unrelated pre-existing modifications; none were changed. The audit did not execute API routes, provider calls, sync jobs, or mutations. Therefore:

- **Source verified** means the route and its call chain were inspected.
- **Database behavior verified** means the SQLAlchemy operation and corresponding local schema/table state were inspected. It does **not** mean the API route was executed.
- **Runtime verified** is **NOT VERIFIED** for every endpoint in this report. Provider-backed or mutating endpoints were intentionally not called.
- PostgreSQL observations are a point-in-time local snapshot, not evidence that any particular endpoint produced those rows.

## 3. Complete Team API inventory

The seven direct Team router endpoints are public GET routes: none declares an authentication dependency. Their response models and entry functions are shown here.

| Method and URL | Endpoint function | Authentication | Response schema | Main service |
|---|---|---|---|---|
| `GET /api/teams/{team_id}/fixtures` | [`get_team_fixtures`](../app/api/teams.py#L19) | None declared | `TeamFixturesResponse` | `football_service.get_team_fixtures` → `TeamService.get_cached_team_fixtures` |
| `GET /api/teams/{team_id}/squad` | [`get_team_squad`](../app/api/teams.py#L28) | None declared | `TeamSquadResponse` | `football_service.get_team_squad` → `TeamService.get_cached_team_squad` |
| `GET /api/teams/{team_id}/matches` | [`get_team_matches`](../app/api/teams.py#L37) | None declared | `list[MatchResponse]` | `football_service.get_team_matches` → `MatchService.get_team_matches` |
| `GET /api/teams/{team_id}/finished-matches` | [`get_team_finished_matches`](../app/api/teams.py#L51) | None declared | `list[FinishedMatchResponse]` | `football_service.get_team_finished_matches` → `MatchService.get_team_finished_matches` |
| `GET /api/teams/{team_id}/statistics/{league_id}/{season}` | [`get_team_statistics`](../app/api/teams.py#L65) | None declared | `TeamStatisticsResponse` | `football_service.get_team_statistics` → `TeamService.get_cached_team_statistics` |
| `GET /api/teams/{team_id}/standings` | [`get_team_standings`](../app/api/teams.py#L79) | None declared | `list[StandingResponse]` | `football_service.get_team_profile_standings` → `StandingService.get_team_profile_standings` |
| `GET /api/teams/{team_id}` | [`get_team_details`](../app/api/teams.py#L88) | None declared | `TeamSchema` | Direct SQLAlchemy `select(Team)` in the API function; no Team service call |

No Team-specific POST, PUT, PATCH, or DELETE route was found under `/api/teams`. Team master writes are reachable through the separate sync routes below.

### Other Team-aware API routes

These are not all Team master CRUD endpoints. They are included because their `team_id` path, Team identity lookup, or sync call has a material Team data-flow effect.

| Method and URL | Endpoint function | Authentication | Response | Team-related data flow |
|---|---|---|---|---|
| `GET /api/v2/teams/{team_id}/squad` | [`get_team_squad_v2`](../app/api/v2/player_contracts.py#L61) | None declared | `SquadResponseV2` | Reuses the provider-backed Team squad service, then reads local Player identities. |
| `POST /api/admin/players/squad-photos/sync/{team_id}` | [`sync_team_squad_photos`](../app/api/admin_player_sync.py#L55) | Admin required | `SquadPhotoSyncResponse` | Reads local Team identity, calls the player squad provider, writes Player photo data; does not write Team master fields. |
| `POST /api/leagues/sync` | [`sync_all_leagues`](../app/api/leagues.py#L108) | Admin required | `Dict[str, Any]` | Fetches leagues and league Teams; calls `TeamSyncService.ensure_teams_exist`; can create/update Team rows. |
| `POST /api/matches/sync/season?league_id=…&season=…` | [`sync_full_season`](../app/api/matches.py#L1122) | Admin required | `Dict[str, Any]` | Fetches fixtures; resolves provider Team IDs; can create missing Team rows and synchronizes Team coaches. |
| `POST /api/matches/sync/{date_val}` | [`sync_daily_matches`](../app/api/matches.py#L1163) | Admin required | `Dict[str, Any]` | Same Team identity path as season sync, for a date's fixtures. |
| `POST /api/leagues/sync/standings/{league_id}?season=…` | [`sync_league_standings`](../app/api/leagues.py#L131) | Admin required | `Dict[str, Any]` | Calls provider for standings, resolves provider Team IDs to existing local Team IDs, and writes standings/analytics—not Team master rows. |
| `GET /api/leagues/{league_id}/standing/{season}` | [`get_league_standings`](../app/api/leagues.py#L92) | None declared | `list[StandingResponse]` | Reads cached/local standings containing Team references; does not fetch or write Team masters. |
| `GET /api/matches/h2h/{match_id}/{team1_id}/{team2_id}` | [`get_match_h2h_symmetric`](../app/api/matches.py#L361) | None declared | Inferred response (no explicit response model) | Validates local Team IDs; reads local Team and stored H2H data/cache; read path does not call provider. |
| `GET /api/v2/matches/h2h/{match_id}/{team1_id}/{team2_id}` | [`get_normalized_match_h2h`](../app/api/v2/matches.py#L15) | None declared | `H2HResponseV2` | Validates IDs against local Match, then reads Team identity and stored H2H data/cache. |
| `POST /api/matches/sync/{match_id}/h2h` | [`refresh_h2h_route`](../app/api/matches.py#L541) | Admin required | `Dict[str, Any]` | Reads local Match/Team identities, calls H2H provider, persists H2H/analytics state—not Team master rows. |
| `GET /api/matches/{match_id}/statistics` | [`get_match_statistics`](../app/api/matches.py#L383) | None declared | `MatchStatisticsResponse` | Reads stored statistics/Match data and resolves provider Team IDs to local Team IDs; no provider call in this read path. |
| `POST /api/matches/sync/{match_id}/statistics` | [`sync_match_statistics_route`](../app/api/matches.py#L1092) | Admin required | `Dict[str, Any]` | Calls statistics provider and projects/persists match statistics/analytics; Team identities are validated by projection, no Team master write. |
| `GET /api/matches/{match_id}/lineup` | [`get_match_lineup`](../app/api/matches.py#L346) | None declared | Inferred response (no explicit response model) | Reads cached/persisted lineup data whose canonical payload contains local Team IDs; no provider call or Team master read. |
| `POST /api/matches/sync/{match_id}/lineup` | [`sync_match_lineup_route`](../app/api/matches.py#L994) | Admin required | `Dict[str, Any]` | Calls lineup provider, resolves provider Team IDs through TeamRepository, persists lineup/analytics and missing-identity records; no Team master write. |
| `GET /api/matches/{match_id}/events` | [`get_match_events`](../app/api/matches.py#L331) | None declared | Inferred response (no explicit response model) | Reads cached/persisted events; event payloads contain canonical Team IDs; no provider call or Team master read. |
| `POST /api/matches/sync/{match_id}/events` | [`sync_match_events`](../app/api/matches.py#L1025) | Admin required | `Dict[str, Any]` | Calls event provider, resolves provider Team IDs through TeamRepository, and writes event/player data; no Team master write. |
| `GET /api/matches/{match_id}/injuries` | [`get_match_injuries`](../app/api/matches.py#L255) | None declared | `InjuryResponse` | Reads Match and injury records; the injury records carry optional local Team references. Does not read/write Team masters. |
| `POST /api/matches/{match_id}/sync/injuries` | [`sync_match_injuries`](../app/api/matches.py#L427) | Admin required | `InjurySyncResponse` | Calls injury provider, resolves provider Team identities through `TeamRepository`, persists injury/sync-state data—not Team master rows. |

The general match list/detail/date/live endpoints also return Match rows containing home/away Team IDs and denormalized names. They query the `matches` table, not the `teams` table, so their presence in a response is not evidence that those endpoints read Team master records. The Team-linked columns are defined in [`Match`](../app/models/match.py#L38).

## 4. Primary Team endpoint data-flow matrix

`DB write` below refers to **Team master writes**. None of the seven direct `/api/teams` GET routes writes PostgreSQL. On a Redis hit, some routes skip both PostgreSQL and API-Football; the cache-miss behavior is stated per row.

| API endpoint | Method | Service / provider call | PostgreSQL read | Team DB write | Cache / invalidation | Classification |
|---|---|---|---|---|---|---|
| `/api/teams/{team_id}/fixtures` | GET | `TeamService.get_cached_team_fixtures`; no provider | Cache miss: reads recent/upcoming rows from `matches`; does not read `teams`. Cache hit: no DB read. | No | Redis result cache; no invalidation by this GET. | **CONDITIONAL** — Redis hit vs local Match query |
| `/api/teams/{team_id}/squad` | GET | `TeamService.get_cached_team_squad` → `TeamRepository.get_by_id` → `TeamProvider.get_team_squad` (`/players/squads`) on cache miss | Cache miss: reads `teams` to map local `team_id` to `provider_id`. Cache hit: no DB/provider access. | No | Redis squad cache, 24-hour TTL; no PostgreSQL persistence or endpoint invalidation. | **CONDITIONAL** — cache miss is DB READ + PROVIDER |
| `/api/teams/{team_id}/matches` | GET | API directly reads `Team`; then `MatchService.get_team_matches` → MatchRepository on cache miss | Always reads `teams` in the API guard. Cache miss also reads `matches`; cache hit skips Match query. | No | Redis matches cache, 6-hour TTL; no invalidation by this GET. | **DB READ** |
| `/api/teams/{team_id}/finished-matches` | GET | API directly reads `Team`; then `MatchService.get_team_finished_matches` | Always reads `teams`. Cache miss reads recent `matches`; a non-empty result also reads odds. | No | Redis finished-matches cache, 6-hour TTL; odds lookup still occurs for non-empty cached data. | **DB READ** |
| `/api/teams/{team_id}/statistics/{league_id}/{season}` | GET | `TeamService.get_cached_team_statistics` → `TeamRepository.get_by_id` → `TeamProvider.get_team_statistics` (`/teams/statistics`) on cache miss | Cache miss: reads `teams` for provider identity. Cache hit: no DB/provider access. | No | Redis statistics cache, 24-hour TTL; provider-derived values are not persisted to PostgreSQL. | **CONDITIONAL** — cache miss is DB READ + PROVIDER |
| `/api/teams/{team_id}/standings` | GET | `StandingService.get_team_profile_standings`; TeamRepository, LeagueSeasonRepository, StandingRepository | Always reads `teams`; reads `league_seasons`; reads `standings` on cache miss. | No | Redis standings cache can avoid the standings query; no provider call. | **DB READ** |
| `/api/teams/{team_id}` | GET | Direct SQLAlchemy `select(Team)` in the API route; does not call `TeamService.get_team_details` | Cache miss reads `teams`; cache hit is Redis-only. | No | Redis profile cache, 1-hour TTL; no provider call. | **CONDITIONAL** — cache miss is DB READ |

### Execution details

1. **Fixtures:** [`get_cached_team_fixtures`](../app/services/team_service.py#L153) checks Redis, then queries `Match` for the local Team ID, builds recent/upcoming output, and caches it. It does not call `TeamProvider` or persist the computed response.
2. **Squad/statistics:** [`get_cached_team_squad`](../app/services/team_service.py#L184) and [`get_cached_team_statistics`](../app/services/team_service.py#L222) read the local Team row and use its `provider_id` to call [`TeamProvider`](../app/providers/team_provider.py#L120). They normalize provider output and cache the response in Redis. Neither calls a Team sync method or repository write method.
3. **Matches/finished matches:** [`MatchService.get_team_matches`](../app/services/match_service.py#L161) and [`get_team_finished_matches`](../app/services/match_service.py#L189) read local Match/odds data. The API route also makes an ORM Team existence query before calling the service.
4. **Standings:** [`get_team_profile_standings`](../app/services/standing_service.py#L139) gets local Team context, resolves its LeagueSeason, then reads cached or persisted Standings. No API-Football call occurs in this read path.
5. **Team details:** [`get_team_details`](../app/api/teams.py#L88) checks Redis then runs `select(Team)` directly. There is a provider-backed `TeamService.get_team_details` method ([`team_service.py`](../app/services/team_service.py#L102)), but the registered API route does not call it.

The API router does not call `db.commit()` or `db.rollback()` for these GET endpoints. Their read paths may populate Redis. No Team mutation occurs.

## 5. Related API flows and classifications

| API endpoint | Provider call | PostgreSQL reads | PostgreSQL writes | Team master write? | Cache | Classification |
|---|---|---|---|---|---|---|
| `/api/v2/teams/{team_id}/squad` | API-Football squad on cache miss through the shared Team service | Team identity on cache miss; local Player lookup per returned provider player | No Team write; reads Player records only | No | Uses shared squad cache; no provider data persistence to PostgreSQL | **CONDITIONAL** |
| `/api/admin/players/squad-photos/sync/{team_id}` | PlayerProvider squad request | Team identity and Player identity | Writes Player photo data; commits on success, rolls back on failure | No | Resource lock; no Team cache invalidation | **DB READ + PROVIDER** |
| `/api/leagues/sync` | League/provider Team list; Team details only if TeamSyncService cannot use supplied Team payload | League/Team identity and related sync rows | League/season data and Team masters as needed; route commits on success, rolls back on failure | **Yes, conditionally via TeamSyncService** | TeamSyncService queues profile-key invalidation after commit; league caches also handled by sync logic | **CONDITIONAL** |
| `/api/matches/sync/season` | Fixture provider; Team details for unresolved identities; Coach provider when coach identity is absent/stale | Existing Team provider identity, Match/League and related rows | Creates/updates Team and Match rows as needed; route commits on success, rolls back on error | **Yes, conditionally via TeamSyncService** | Deletes `live_matches`; TeamSyncService invalidates base Team profile key after commit | **CONDITIONAL** |
| `/api/matches/sync/{date_val}` | Same provider and Team resolution behavior as season sync | Existing Team identity and Match/League rows | Creates/updates Team and Match rows as needed; route commits on success, rolls back on error | **Yes, conditionally via TeamSyncService** | Deletes `live_matches`; no per-Team match/fixture key deletion found | **CONDITIONAL** |
| `/api/leagues/sync/standings/{league_id}` | Standings provider | Local League and provider-to-local Team identity resolution | Writes Standings and analytics projections; endpoint commits/rolls back | No | Standings cache invalidation is queued by its sync service | **DB READ + PROVIDER** (non-Team tables are written) |
| `/api/leagues/{league_id}/standing/{season}` | None | LeagueSeason; Standings on cache miss. Standings rows refer to Team IDs. | No | No | Redis standings cache | **DB READ** |
| `/api/matches/h2h/{match_id}/{team1_id}/{team2_id}` | None in read path | Match, local Team identities, H2H cache/record | No | No | Redis first; database fallback | **DB READ** |
| `/api/v2/matches/h2h/{match_id}/{team1_id}/{team2_id}` | None in read path | Match, local Team identities, H2H cache/record and related historical Match data | No | No | Redis/database read path | **DB READ** |
| `/api/matches/sync/{match_id}/h2h` | H2H provider | Match and local Team provider identities | Writes H2H/analytics/sync records; commits on success, rolls back on errors | No | Invalidates H2H cache keys after commit | **DB READ + PROVIDER** |
| `/api/matches/{match_id}/statistics` | None | Match, stored statistics, and Team provider identity mapping | No | No | Redis statistics cache; local normalization | **DB READ** |
| `/api/matches/sync/{match_id}/statistics` | Statistics provider | Match and Team identity validation for analytics projection | Writes match statistics/analytics; route commits/rolls back | No | Invalidates match statistics cache | **DB READ + PROVIDER** |
| `/api/matches/{match_id}/lineup` | None | Cached/persisted canonical lineup and local Player photo records | No | No | Redis lineup cache with DB fallback/staleness check | **DB READ** |
| `/api/matches/sync/{match_id}/lineup` | Lineup provider | Match and provider-to-local Team identity resolution | Writes lineups/analytics/missing-identity rows; route commits/rolls back | No | Invalidates lineup cache | **DB READ + PROVIDER** |
| `/api/matches/{match_id}/events` | None | Match and persisted event records on cache miss | No | No | Redis event cache with DB fallback | **DB READ** |
| `/api/matches/sync/{match_id}/events` | Event provider | Match and provider-to-local Team identity resolution | Writes event/player records; route commits/rolls back | No | Invalidates match event cache | **DB READ + PROVIDER** |
| `/api/matches/{match_id}/injuries` | None | Match and injury/sync-state records; Team references are part of those rows | No | No | No Team cache operation | **DB READ** |
| `/api/matches/{match_id}/sync/injuries` | Injury provider | Match and Team provider identity lookup | Writes injury and sync-state records; endpoint commits eligible outcomes and rolls back other outcomes/errors | No | Invalidates match-injury cache; not Team cache | **DB READ + PROVIDER** |

### Team synchronization call chains

- **League sync:** API [`sync_all_leagues`](../app/api/leagues.py#L108) → `FootballAPIService.sync_all_leagues` → LeagueSyncService → [`_sync_league_teams`](../app/services/league_sync_service.py#L214) → provider Team list → [`TeamSyncService.ensure_teams_exist`](../app/services/team_sync_service.py#L331) → TeamRepository. The route commits after successful completion and rolls back on failure.
- **Fixture sync:** API season/date route → FootballAPIService/FixtureSyncService → provider fixtures → [`resolve_provider_teams`](../app/services/team_sync_service.py#L301). Missing mappings go through [`ensure_teams_exist`](../app/services/team_sync_service.py#L331); Team master rows are then translated to local IDs before Match persistence ([`fixture_sync_service.py`](../app/services/fixture_sync_service.py#L557)). The fixture flow maps home/away provider IDs to local Team IDs before storing the Match ([`fixture_sync_service.py`](../app/services/fixture_sync_service.py#L626)).
- **Standings sync:** API route → StandingService/StandingSyncService → provider standings → resolve provider IDs to existing Team masters → persist Standings. It rejects unresolved identities rather than creating Team masters ([`standing_sync_service.py`](../app/services/standing_sync_service.py#L148)).
- **H2H read vs refresh:** H2H reads validate local Team IDs and read cached/stored data; the explicit admin refresh calls the H2H provider and persists H2H/analytics data. Neither path writes Team master rows ([`h2h_service.py`](../app/services/h2h_service.py#L124), [`h2h_sync_service.py`](../app/services/h2h_sync_service.py#L111)).
- **Match statistics/lineup/event sync:** their admin routes call the corresponding provider and validate/map provider Team IDs to local IDs before writing match-specific tables. They do not create or update Team masters ([`statistics_service.py`](../app/services/statistics_service.py#L93), [`lineup_sync_service.py`](../app/services/lineup_sync_service.py#L252), [`event_sync_service.py`](../app/services/event_sync_service.py#L198)).
- **Injury sync:** Injury normalization resolves provider Team IDs through `TeamRepository.find_by_provider_identity`, stores provider and local identities in injury data, and does not create or update Team master rows ([`injury_service.py`](../app/services/injury_service.py#L738)).

### Provider-derived responses without PostgreSQL persistence

- `/api/teams/{team_id}/squad` and `/api/v2/teams/{team_id}/squad`: provider squad data is normalized and put in Redis only. The v2 route additionally maps provider Player IDs to local Player IDs; it still does not persist the squad snapshot.
- `/api/teams/{team_id}/statistics/{league_id}/{season}`: provider statistics are normalized and cached in Redis only.
- The Team profile route does **not** return provider data; its current implementation is Redis → PostgreSQL.
- Admin squad-photo sync is different: provider data is consumed to update Player rows and the route returns sync metrics, not the provider squad payload.

## 6. Team database model, repositories, and persistence

### Team master and related tables

The Team ORM model is [`Team`](../app/models/team.py#L7), table `teams`. It has:

- Local primary key `team_id`.
- Provider identity `(provider, provider_id)`, with `provider_id` stored as a nullable string.
- Provider metadata (`name`, `country`, `logo`, `stadium`, `founded`), optional `coach_id` and `country_id`.
- Optional `current_league_id` and `current_season`.
- Unique constraints on `(provider, provider_id)` and `coach_id`.

`current_league_id` is an integer field without a declared foreign key in the ORM or the inspected live database. `coach_id` and `country_id` have foreign keys. Although no FK enforces the League context, the local snapshot had 133 non-NULL `current_league_id` values and no value lacking a matching League row.

Tables with foreign-key references to `teams.team_id` found in the live database:

| Table | Team-reference column(s) |
|---|---|
| `matches` | `home_team_id`, `away_team_id` |
| `standings` | `team_id` |
| `analytics_match_team_statistics` | `team_id` |
| `analytics_team_season_standings` | `team_id` |
| `analytics_h2h_snapshots` | `team_low_id`, `team_high_id`, `home_local_team_id`, `away_local_team_id` |
| `analytics_match_lineups` | `team_id` |
| `match_injuries` | `local_team_id` |
| `missing_lineup_identities` | `local_team_id` |
| `player_team_memberships` | `team_id` |

`standings.team_id` references `teams.team_id`, and each Standing also refers to a `league_seasons` row ([`Standings`](../app/models/standing.py#L7)). `matches.home_team_id` and `matches.away_team_id` are nullable Team foreign keys in the ORM ([`Match`](../app/models/match.py#L38)).

### Repository and transaction behavior

- [`TeamRepository`](../app/repositories/team_repository.py#L12) owns SQLAlchemy persistence/query operations; it contains no provider HTTP client.
- `find_by_provider_identity` reads using both provider and provider ID and raises an ambiguity error if multiple records are found ([`team_repository.py`](../app/repositories/team_repository.py#L13)).
- `upsert_by_provider_identity` uses PostgreSQL `ON CONFLICT` on `uq_teams_provider_provider_id` and then re-reads the mapped row ([`team_repository.py`](../app/repositories/team_repository.py#L224)).
- `TeamSyncService` owns provider identity resolution, Team upsert/metadata updates, Team context updates, and coach sync ([`TeamSyncService`](../app/services/team_sync_service.py#L57)). Its repository writes participate in the caller's transaction; the service does not commit the API transaction itself.
- Successful league/fixture/admin squad-photo API operations explicitly commit. Their error paths roll back. Direct Team GET routes do not commit.
- No Team delete repository operation or Team delete endpoint was found.
- Team metadata/context updates call `flush` or execute repository statements as appropriate; durable commit is performed by the outer route transaction, not by TeamRepository.

### Provider/local identity mapping

The source consistently distinguishes local Team primary keys from API-Football IDs:

1. Team master writes store provider IDs as strings under a unique `(provider, provider_id)` key.
2. `resolve_provider_teams` maps provider IDs to local `team_id` values ([`team_sync_service.py`](../app/services/team_sync_service.py#L301)).
3. Fixture sync replaces provider Team IDs in Match home/away fields with local Team IDs before persistence ([`fixture_sync_service.py`](../app/services/fixture_sync_service.py#L626)).
4. Standings sync resolves each provider Team to a local Team ID before writing a Standing ([`standing_sync_service.py`](../app/services/standing_sync_service.py#L174)).
5. Team squad/statistics reads use the local Team row to obtain the provider ID before making the provider request ([`team_service.py`](../app/services/team_service.py#L192)).
6. Injury ingestion also stores the provider Team ID and resolves a local Team ID when one exists ([`injury_service.py`](../app/services/injury_service.py#L738)).

The source path and local constraints support consistent identity reuse. Database evidence below found no duplicate non-NULL provider identities or orphan Team references. This verifies current stored consistency, not every historical write or endpoint execution.

## 7. Local Docker PostgreSQL verification

### Target and safety

- Docker context: `desktop-linux`.
- Running local database container: `fover_postgres` (`postgres:15-alpine`).
- API and Worker both target the Compose `postgres` host and `fover_db` database; their inspected `DATABASE_URL` values matched. The Compose service definitions also point both to the same database ([`docker-compose.yml`](../docker-compose.yml)).
- PostgreSQL reported `current_database = fover_db`; the API/Worker target is the local container, not an external production host.
- Current Alembic revision in the database: `20261120_injury_refresh_claims`.
- Every SQL inspection was wrapped in `BEGIN TRANSACTION READ ONLY` and ended with `ROLLBACK`. No INSERT, UPDATE, DELETE, migration, sync, or cache invalidation was issued.

### Read-only snapshot

| Check | Observed value |
|---|---:|
| Total `teams` rows | 133 |
| Provider `api-football` rows | 133 |
| Non-NULL provider IDs | 133 |
| NULL provider IDs | 0 |
| Duplicate `(provider, provider_id)` groups | 0 |
| Duplicate normalized `(name, country)` groups | 0 |
| `matches` rows with a home Team reference | 1,916; 0 NULL and 0 orphan |
| `matches` rows with an away Team reference | 1,916; 0 NULL and 0 orphan |
| `standings` Team references | 130; 0 orphan |
| Team rows with no Match reference | 0 |
| Team rows with no Standing reference | 3 |
| Team rows with a non-NULL current League | 133 |
| Current League IDs missing from `leagues` | 0 |
| Teams created in the 7 days before query | 0 |
| Teams updated in the 7 days before query | 1 |
| Latest `teams.created_at` | 2026-11-15 06:51:51.564809 UTC |
| Latest `teams.updated_at` | 2026-11-20 17:31:00.018505 UTC |

Three Teams with no Standing reference are not orphaned records: standings may not exist for every Team. Live foreign-key constraints included the Team links listed in the previous section. The database query confirmed a unique constraint on provider/provider ID and no Team name uniqueness constraint. The latter was removed by [`d8a7f6e5d4c3_remove_unique_constraint_from_teams_name.py`](../alembic/versions/d8a7f6e5d4c3_remove_unique_constraint_from_teams_name.py); the snapshot nevertheless had no duplicate normalized name/country pairs.

### Limits of database observations

This is a live local snapshot only. It cannot establish that the specific API routes ran, which route caused the one recent update, or whether cached API responses correspond to current rows. No route was invoked to test the observed schema or rows.

## 8. TeamSyncService ownership and architecture compliance

| Architecture question | Evidence-based result |
|---|---|
| Is TeamSyncService the owner of Team writes? | **Mostly yes for active API sync flows.** League sync and fixture sync call `TeamSyncService.ensure_teams_exist`; Team metadata/identity and coach updates route through TeamRepository from TeamSyncService. |
| Do other modules create/update Team rows directly? | No other direct ORM `Team` insert/update path was found. One service path, `PlayerMasterRebuildService.resolve_scope(persist=True)`, directly calls `TeamRepository.update_team_context` instead of `TeamSyncService.update_team_context` ([`player_master_rebuild_service.py`](../app/services/player_master_rebuild_service.py#L199)). The public admin photo-sync endpoint calls only `sync_team_squad_photos`, not `resolve_scope` or `rebuild`; no current API call path to `rebuild()` was found. |
| Do Match or League synchronization flows bypass TeamSyncService? | **No Team master write bypass found.** League Team onboarding calls `ensure_teams_exist`; fixture sync calls TeamSyncService for missing identities and coach updates. Standings sync only resolves existing Team identities and writes standings. |
| Are provider Team IDs mapped to local Team IDs? | **Yes in inspected fixture and standings write paths.** Provider IDs are resolved against `(provider, provider_id)`, and Match/Standing persistence uses local IDs. |
| Are duplicate Team identities possible? | A non-NULL provider identity is protected by a database unique constraint. `provider_id` is nullable, so multiple unresolved NULL IDs are structurally possible; none were observed. Names are not unique, but no normalized name/country duplicates were observed. |
| Are repositories persistence-only? | `TeamRepository` is SQLAlchemy-only; provider calls belong to Team/Coach providers and services. Its methods do not commit transactions. |
| Are reads separated from write orchestration? | Team squad/statistics reads are in TeamService and call TeamProvider without Team persistence. Team writes are in TeamSyncService except the separate Team context call noted above. |
| Do API endpoints bypass the Service layer? | `GET /api/teams/{team_id}` performs cache access and `select(Team)` in the route itself. `/matches` and `/finished-matches` also query Team directly for existence before calling their Match service. |
| Are there direct SQL/ORM Team writes outside the ownership boundary? | No direct Team ORM writes outside the repository were found. The `PlayerMasterRebuildService` path bypasses the TeamSyncService orchestration boundary but still persists through TeamRepository. |
| Does admin SQLAdmin expose Team CRUD? | No. `setup_admin` registers Match, Standings, News, and Ads views; it does not register a Team model view ([`admin.py`](../app/admin.py#L11)). |

### Cache invalidation behavior

`TeamSyncService` queues invalidation for the base profile key `team:{team_id}` after commit and clears the pending invalidation on rollback ([`team_sync_service.py`](../app/services/team_sync_service.py#L76)). The Team subresources use distinct keys:

- `team:{id}:fixtures`, `team:{id}:matches`, `team:{id}:finished-matches` — 6-hour TTL.
- `team:{id}:squad`, `team:{id}:statistics:{league}:{season}` — 24-hour TTL.

Fixture sync explicitly deletes the global `live_matches` key, but a repository-wide search found no corresponding invalidation for the per-Team fixture/matches/finished-matches keys. Consequently, a prior cached Team match/fixture response can remain visible until expiry after a fixture sync. Provider-derived squad/statistics data likewise has TTL-based freshness rather than a Team-specific sync invalidation path.

## 9. Findings and severity

Severity indicates code/data-flow risk, not an observed production incident.

### P2 — Per-Team fixture and match caches are not invalidated by fixture sync

The Team fixture, matches, and finished-matches responses have distinct 6-hour Redis keys ([`team_service.py`](../app/services/team_service.py#L154), [`match_service.py`](../app/services/match_service.py#L162), [`match_service.py`](../app/services/match_service.py#L190)). Fixture sync invalidates `live_matches`; TeamSyncService invalidates only `team:{team_id}`. No code path was found that deletes those per-Team subresource keys after Match persistence. If a cache entry exists before a successful fixture sync, those Team responses can remain stale until TTL expiry. **Not runtime-tested; no stale response was observed.**

### P3 — Team read routes bypass the intended Service/Repository read boundary

`GET /api/teams/{team_id}` performs its own Redis handling and direct `select(Team)` in the route. `GET /matches` and `/finished-matches` each issue a direct `select(Team)` before calling MatchService. These are read-only today, but they make persistence/query logic and cache behavior route-specific. **Source verified; no runtime behavior asserted.**

### P3 — A non-route Team context update bypasses TeamSyncService

`PlayerMasterRebuildService.resolve_scope(persist=True)` persists Team league/season context through `team_repository.update_team_context` rather than the available `TeamSyncService.update_team_context`. Its `rebuild()` path calls `resolve_scope(persist=True)`, but the current Team squad-photo API route does not call this path, and no other API call site to `rebuild()` was found. This is a latent internal ownership risk, not an observed API write. The inspected `TeamSyncService.update_team_context` implementation also does not queue cache invalidation, so no cache benefit is attributed to that method.

### P3 — Team current-League context has no foreign-key constraint

`Team.current_league_id` is not declared as a foreign key in the model or live schema. All 133 current rows did point to existing League rows, so no orphan was observed. The relationship is nevertheless not protected against future invalid values by PostgreSQL.

### P3 — Fixtures endpoint does not validate Team existence

`GET /api/teams/{team_id}/fixtures` does not read the Team master row. On a cache miss it filters `matches` by the supplied local ID and returns a payload with empty lists if no rows match; the route treats that payload as success. Thus an unknown positive Team ID can return an empty `200` response rather than `404`. This behavior is source-derived and was not endpoint-tested.

### No evidence-backed P0/P1 or duplicate/orphan incident found

The local database showed no duplicate provider identities, no NULL provider IDs, no duplicate normalized name/country groups, and no orphan Match/Standing Team references. No evidence showed an API-Football request being made unnecessarily by a Team read path: squad/statistics are provider-backed reads, and sync paths request provider data needed to populate or refresh their records.

## 10. Unverified items and limitations

- **All endpoint runtime behavior: NOT VERIFIED.** No route was invoked, including cache hits/misses, auth checks, commit/rollback behavior, response serialization, or HTTP status codes.
- **Provider runtime behavior: NOT VERIFIED.** No API-Football/Coach/Player/H2H/Injury request was initiated.
- **Endpoint execution history: NOT VERIFIED.** Database timestamps do not identify which API or worker changed a row.
- **Cache contents/freshness: NOT VERIFIED.** Cache keys and TTLs were traced in source; Redis values were not inspected.
- **Background worker behavior: source only.** Scheduler-driven sync may share the same service paths; this audit's API matrix does not claim that a scheduled job ran.
- **Unavailable or ambiguous request semantics:** provider-backed methods not called; their runtime output is classified from source only.

## 11. Recommended next steps

1. In a separately approved implementation task, invalidate the per-Team fixture/match/finished-matches keys after successful fixture sync, or document the accepted staleness window.
2. Move Team existence reads out of API functions into a Team read service/repository boundary and decide whether the fixtures route should return `404` for unknown Team IDs.
3. Route `PlayerMasterRebuildService.resolve_scope` Team context updates through `TeamSyncService`, or formally document that method as an exception and handle its cache invalidation.
4. Decide whether `current_league_id` should have a League foreign key; current data is valid but schema does not enforce it.
5. If provider-backed squad/statistics are intentionally ephemeral, document that Redis is their only snapshot cache. If durable snapshots are required, add an explicit persistence/sync owner rather than writing from the read endpoint.
6. For runtime confirmation, use a separately authorized test environment and controlled cache/provider fixtures; do not invoke mutating or provider-backed production routes as part of this audit.
