# Fover Backend — League Master System Full Audit

**Audit date:** 2026-12-04
**Scope:** Read-only review of the current `D:\fover_backend` worktree, backend source, ORM models, and Alembic history. No source or database records were changed, no migration or synchronization was run.

## Evidence conventions and limits

- **VERIFIED FACT** means directly established by the current source or migration files.
- **OBSERVATION** means a behavior or design characteristic visible in the implementation.
- **RISK** means a plausible consequence of verified behavior; it is not a claim that the consequence has occurred in live data.
- **UNKNOWN** means unavailable from the checked evidence.
- Source line references below refer to the current worktree. Two relevant files, `app/services/league_season_sync_service.py` and `app/repositories/league_season_repository.py`, have pre-existing local modifications. The findings describe the current worktree, not necessarily a deployed release.
- **Live PostgreSQL evidence is unavailable.** The database tools returned `Connection not found` for database discovery and for `SELECT current_database()`. No schema introspection or data SQL could be executed. Accordingly, the model/migration schema below is source-declared schema, not a verified live schema; no claim is made that any duplicate or orphan currently exists.
- The workspace contains the backend, not its frontend client. Runtime HTTP requests were not made. Response examples are the structures produced by route logic and FastAPI response models, not captured live responses.

## 1. Executive summary

**VERIFIED FACT:** API-Football is the only League provider wired into the backend. `LeagueProvider` issues `/leagues`, `/leagues?id=…`, `/leagues?name=…`, and `/players/topscorers` requests. A League is keyed locally by `leagues.league_id`, with provider identity `(provider, provider_id)` as a separate, uniquely constrained identity when `provider_id` is non-null.

**OBSERVATION:** The League master table, `LeagueSeason`, and embedded Match league snapshots are distinct representations with different write owners. League master import is admin-triggered; there is no scheduled full League import. The worker does schedule identity recovery, daily fixture sync, and periodic standings refresh. Fixture sync resolves provider League identities and creates/updates Match snapshots; it does not create or update League master rows.

**RISK:** Current-season exclusivity is not enforced across stored seasons. A sync rejects more than one `current=true` in the incoming payload, but does not clear an older stored `current=true`. Fixture maintenance can also overwrite a LeagueSeason's provider season ID and date metadata with null values. Existing League master metadata is not refreshed except for the country relationship, so provider changes to name, logo, type, or other fields can remain stale.

**OBSERVATION:** The frontend-facing League list/detail models expose legacy `League.season`, not the complete `league_seasons` collection or provider identity. Match responses carry a second, fixture-snapshot representation of league name/logo and country values.

**UNKNOWN:** Current PostgreSQL table definitions, migration head, row counts, duplicates, missing country links, multiple current seasons, orphan records, and provider/local-ID data quality could not be verified because no DB connection was available.

### Overall assessment

The codebase has a recognizable League master and LeagueSeason design, but it does not establish one fully consistent current-season state or keep all League metadata synchronized. Integrity constraints protect some identities and relationships, while the allowed-league table and some denormalized references remain weakly constrained. The live operational correctness of the database cannot be concluded from this audit.

## 2. Existing architecture

### Components and ownership

| Concern | Current implementation / ownership |
|---|---|
| Provider transport | `LeagueProvider` calls the shared API-Football client. |
| League registration and sync orchestration | `LeagueService` and `LeagueSyncService`. |
| Country normalization/persistence | `CountrySyncService` and `CountryRepository`. |
| League seasons | `LeagueSeasonSyncService` and `LeagueSeasonRepository`. |
| League visibility/sync eligibility | `AllowedLeagueService` and `AllowedLeagueRepository`; these are separate from League identity. |
| Fixture-to-League mapping | `FixtureSyncService` looks up the provider identity and uses the local League PK; it explicitly documents that it has no League Master creation authority. |
| Standings | `StandingSyncService` resolves the local League and LeagueSeason, then writes `standings` and its analytics projection. |
| Scheduler | Separate worker entry point (`worker.py` → `scheduler_service.py` → `LiveUpdateScheduler`). |
| Public/admin HTTP routes | `app/api/leagues.py`, `app/api/admin_leagues.py`, plus Match and Team endpoints; mounted in `app/main.py`. |
| SQLAdmin UI | `app/admin.py` registers Match and Standings (among other non-League views), but no League or Country model view. |

### Provider-to-API high-level flow

The principal manual import path is:

`POST /api/leagues/sync` → `FootballAPIService.sync_all_leagues` → `LeagueService.sync_all_leagues` → `LeagueSyncService.sync_all_leagues` → provider `/leagues` → country/League/LeagueSeason writes and, for allowed Leagues, team discovery → route commit/rollback.

The fixture path is separate:

scheduled or manual fixture sync → provider fixtures → provider League identity lookup → allowed-League filter → `Match` upsert and `LeagueSeason` maintenance. It does not update the League master row.

## 3. Provider data source

### Provider and requests

**VERIFIED FACT:** `app/providers/league_provider.py` defines:

- `get_all_leagues()` → `GET /leagues` with no params.
- `get_league_details(league_id)` → `GET /leagues?id=<id>`.
- `get_leagues_by_name(name)` → `GET /leagues?name=<name>`.
- `get_league_top_scorers(league_id, season)` → `GET /players/topscorers?league=<id>&season=<year>`.

League and season discovery in full import share the one `/leagues` response; the provider response's `league`, `country`, and `seasons` values are read in `LeagueSyncService.sync_all_leagues`. No separate season endpoint or country endpoint is used by this flow. The provider ID is retained as a string in local models; the local League PK is distinct.

### Filters and completeness

- `get_all_leagues()` sends no country, type, active, coverage, or season filter and contains no pagination loop.
- Each valid provider result is passed through `onboard_provider_league` **before** the allow-list check. Consequently, this path can create a League master row and Country row for a provider League that is not allowed. The allow-list gates later League upsert/team work and LeagueSeason sync, not initial registration.
- Invalid/missing provider League IDs are skipped. Missing/invalid name or missing/unresolvable country prevents onboarding (via `ValueError` or `None` result); incomplete country data can therefore leave that League unregistered.
- Seasons are accepted from the League result's `seasons` list. Empty/missing seasons become an empty list in `sync_league_seasons`, which inserts nothing and does not remove existing rows.
- There is no `active` League property or provider-driven deactivation path.

### HTTP errors, retries, and rate limits

`LeagueProvider` uses the ordinary client `get`, not `get_with_metadata`. The ordinary request path retries up to two times after the first attempt, then returns `None`; it does not wait/back off or honor `Retry-After`. HTTP 429 is categorized for metrics but retried like other errors. The metadata-aware client path does expose `Retry-After` and retries server errors, but the League provider calls do not use it.

When `/leagues` returns no usable result, the sync service returns `success: false` and does not proceed. Exceptions from internal writes propagate to the API route, which rolls back and re-raises. A malformed but truthy `response` member is not deeply validated before each entry is accessed, so unexpected shapes may abort the whole sync.

## 4. League master data organization

### Identity and fields

`app/models/league.py` declares:

- `league_id`: local integer primary key.
- `provider`: non-null, default `api-football`.
- `provider_id`: nullable provider identity.
- `name`: required; no longer intended to be globally unique per the `20260829_league_name_unique` migration.
- `country_id`: nullable FK to `countries.country_id`.
- Legacy/denormalized `country`, `country_code`, and `season`.
- `logo`, nullable `type`, nullable `national`.
- `is_featured` and `display_order` used for presentation, not active/inactive status.
- Timestamps.

The declared unique constraint is `(provider, provider_id)`. PostgreSQL permits multiple rows with null `provider_id` under a regular unique constraint; duplicate names are also not prohibited by the current model/migration. `League` has a relationship to Matches but no ORM-defined current-season pointer. `LeagueSeason` is related back to `League` as a collection.

### Which table owns what

| Information | Current authoritative/source-of-write representation |
|---|---|
| Local League identity | `leagues.league_id`. |
| Provider League identity | `leagues.provider` + `leagues.provider_id`; provider ID is also repeated in recovery records as outcome evidence. |
| Current provider metadata for a newly registered League | Initial provider payload copied into `leagues`; recurring update path does not refresh most of these columns. |
| Country master facts | `countries` rows; League also carries legacy country name/code and FK `country_id`. |
| Season identity/current flag/dates/provider-season ID | `league_seasons`; there is also legacy `leagues.season`. |
| Match-specific league name/logo/country display | `matches.league_name`, `league_logo`, `country_name`, `country_logo`, copied from fixture payload. |
| Eligibility to appear/sync | `allowed_leagues`; distinct from League existence and provider registration. |
| Featured/order display state | `leagues.is_featured`, `leagues.display_order`. |

**OBSERVATION:** There is no `active`/`inactive` master field, no alternate League name column, and no direct API response field for `provider`, `provider_id`, `country_id`, or `national` in the public League schema. `type` exists in the DB and registration response but not the ordinary public League schema.

## 5. Database schema and relationships (source-declared)

The following describes the current ORM model declarations and relevant migrations, **not an introspected live schema**.

| Table | PK / key constraints | Relationships and relevant columns |
|---|---|---|
| `leagues` | PK `league_id`; unique `(provider, provider_id)`; indexes on provider ID, country ID, featured, display order (plus provider ID index declared twice through model `index=True` and table args). | Nullable `country_id` FK to `countries`; no current-season FK; nullable provider ID and legacy season/country snapshots. See `app/models/league.py:9-36`, provider identity migration `alembic/versions/223a5b9d3e7f_add_provider_id_to_leagues.py:14-22`. |
| `countries` | PK `country_id`; unique/indexed `name`; indexed PK. | `code`, `flag`, timestamps nullable by migration/model; no reverse ORM relationships. See `app/models/country.py:8-15`, `alembic/versions/c8d7d9a4f2e1_create_countries_table.py:12-25`. |
| `league_seasons` | PK `id`; unique `(league_id, season)`; indexes on ID, league ID, season. | Required FK `league_id` → League; `season` required; nullable provider/provider ID/dates/current. No constraint enforcing exactly one current row. See `app/models/league_season.py:9-23`, `alembic/versions/f7a8b9c0d1e2_create_league_seasons_table.py:17-46`. |
| `allowed_leagues` | PK `league_id`, plus index on same column. | No declared FK to `leagues`; timestamp required. See `app/models/allowed_league.py:8-11` and `alembic/versions/2b6c0f1c20d7_add_allowed_leagues_table.py:17-25`. |
| `teams` | PK `team_id`; unique `(provider, provider_id)` and unique `coach_id`; provider ID nullable. | Nullable `country_id` FK; `current_league_id` and `current_season` are nullable scalars, without a declared League FK. See `app/models/team.py:8-27`. |
| `matches` | Local PK `local_match_id`; unique `(provider, provider_fixture_id)`; indexes on provider fixture ID, League ID, `(league_id, season)`, venue/referee. | Required `league_id` FK to League; nullable `season`, League/country snapshots; nullable team FKs. See `app/models/match.py:9-67`. |
| `standings` | PK `id`; unique `(league_season_id, team_id)`; index `(league_season_id, position)`. | Required FKs to LeagueSeason and Team; League ID and season exposed as properties through LeagueSeason. See `app/models/standing.py:8-41`; identity conversion is in `alembic/versions/20260926_standing_ls_identity.py:18-61`. |
| `odds` | PK `id`; unique `(fixture_id, bookmaker_name, market_name, selection)`; indexes on fixture, market, selection; check constraint on `giving_team`. | Required FK `fixture_id` → `matches.local_match_id`; no direct League FK. See `app/models/odds.py:16-39`. |

**Observation on migration history:** early migrations used a globally unique League name and stored standings by `(league_id, season)`. Later migrations removed name uniqueness and migrated standings to canonical `league_season_id`. The exact migration state of the live DB is unknown.

## 6. Actual database state

### Verification result

**UNKNOWN:** No database name, tables, columns, constraints, indexes, or records could be retrieved. Both database discovery and an innocuous `SELECT current_database()` failed with `Connection not found`. No SQL against a production or local PostgreSQL instance was executed.

Therefore the following requested checks remain **unverified**:

- Duplicate provider identities, duplicate League names, and number of Leagues without provider identity.
- Missing/incorrect country relationships and country duplicate/collision records.
- Missing LeagueSeason rows, multiple `current=true` rows, and current-season references (there is no declared League-to-current-season FK to inspect).
- Orphaned `allowed_leagues` and team `current_league_id` values.
- Match/League, standing/LeagueSeason/Team, and odds/Match orphans.
- Existing data's correspondence to migration head.

### Read-only SQL checks for a connected follow-up

These are proposed diagnostic queries only; **none were run**:

```sql
-- Duplicate non-null provider League identities
SELECT provider, provider_id, COUNT(*)
FROM leagues
WHERE provider_id IS NOT NULL
GROUP BY provider, provider_id
HAVING COUNT(*) > 1;

-- Null identity and duplicate-name prevalence
SELECT COUNT(*) AS null_provider_id_count FROM leagues WHERE provider_id IS NULL;
SELECT name, COUNT(*) FROM leagues GROUP BY name HAVING COUNT(*) > 1;

-- Missing country references / orphan allow-list entries
SELECT COUNT(*) FROM leagues l LEFT JOIN countries c ON c.country_id = l.country_id
WHERE l.country_id IS NOT NULL AND c.country_id IS NULL;
SELECT COUNT(*) FROM allowed_leagues a LEFT JOIN leagues l ON l.league_id = a.league_id
WHERE l.league_id IS NULL;

-- Multiple current seasons and allowed Leagues with no season
SELECT league_id, COUNT(*) FROM league_seasons WHERE current IS TRUE
GROUP BY league_id HAVING COUNT(*) > 1;
SELECT a.league_id FROM allowed_leagues a
LEFT JOIN league_seasons s ON s.league_id = a.league_id
WHERE s.id IS NULL;

-- Orphans in direct relationships
SELECT COUNT(*) FROM matches m LEFT JOIN leagues l ON l.league_id = m.league_id
WHERE l.league_id IS NULL;
SELECT COUNT(*) FROM standings s LEFT JOIN league_seasons ls ON ls.id = s.league_season_id
WHERE ls.id IS NULL;
SELECT COUNT(*) FROM odds o LEFT JOIN matches m ON m.local_match_id = o.fixture_id
WHERE m.local_match_id IS NULL;
```

## 7. League synchronization mechanisms

### A. Manual full League import

1. **Trigger / entry:** Admin-only `POST /api/leagues/sync`, `app/api/leagues.py:108-128`.
2. **Provider request:** `LeagueService.get_all_leagues` → `LeagueProvider.get_all_leagues` → `/leagues`; no parameters or pagination.
3. **Validation/transformation:** provider ID required; `onboard_provider_league` requires a name for new rows and attempts country resolution. Season sync validates each year, date string, boolean `current`, duplicates, and at most one incoming current season.
4. **Writes:** all onboardable provider entries can be registered; only allowed local League IDs proceed to League upsert, current-season team discovery, and LeagueSeason sync.
5. **Transaction:** the API route wraps the complete operation in a single DB session transaction and commits only on returned success; exceptions and unsuccessful result roll back. Per-League team discovery happens inside that still-open transaction.
6. **Cache:** League and grouped-League keys are queued for synchronous post-commit invalidation; rollback clears queued invalidations (`league_sync_service.py:23-34,60-78`).
7. **Recovery/failure:** route returns the service result with HTTP 200 even when the result contains `success: false`; exceptions are rolled back then re-raised. A resource lock for `"league","all"` rejects an overlapping manual full sync with 409.

**Important behavior:** onboarding occurs before allow-list filtering. New disallowed provider Leagues can be inserted but do not get the later allowed-League season/team synchronization in this pass.

**Counter issue:** onboarding creates new rows before `existing_lookup` is loaded. Later `inserted`/`updated` metrics test membership in that lookup, so newly onboarded IDs are already present and are counted as `updated`, not `inserted`. The actual create result returned by onboarding is discarded.

### B. Manual League registration

Admin-only `POST /api/admin/leagues` retrieves one provider League by provider ID, validates identity/name, synchronizes country, and creates a League master row without allowing synchronization. The response declares `registered=true`, `authorized=false`. The route commits only when `created` is true; if an existing record needs country backfill, the service can mutate it but the route follows the `created=False` path and does not explicitly commit.

### C. Allowed-League maintenance

Admin API:

- `GET /api/admin/allowed-leagues`
- `POST /api/admin/allowed-leagues`
- `DELETE /api/admin/allowed-leagues/{league_id}`

Adding requires a League row with non-empty provider identity and non-null `country_id`, then commits. Removing calls the repository delete/flush path but the route does not call `db.commit`; `get_db` only yields a session and does not commit. The route also does not invalidate the grouped-League cache. See finding LMS-04.

### D. LeagueSeason full import

`LeagueSyncService.sync_all_leagues` passes the provider's `seasons` list to `LeagueSeasonSyncService.sync_league_seasons`. Years normalize to strings; provider ID is stringified; ISO dates become timezone-aware UTC when naive; duplicate seasons and more than one incoming current season raise. Existing seasons are upserted; absent provider seasons are not deleted or marked inactive. Season current is not recomputed from dates.

### E. Fixture/Match sync and season maintenance

Daily, live, and full-season fixture sync obtains provider fixtures. `FixtureSyncService` maps fixture provider League ID to an existing `(api-football, provider_id)` League and drops fixtures for unmapped or disallowed Leagues. `_upsert_leagues_from_fixtures` is documented as “Resolution-only: Fixture Sync has no League Master creation authority.”

For each persisted fixture with a season, it calls `LeagueSeasonSyncService.upsert_season(league_id, season, provider="api-football")` without provider season ID, start/end dates, or `current`. The current local repository implementation updates provider ID/start/end on conflict even when these fields are `None`, which can erase values imported through the full League sync (LMS-02). It does not overwrite the League master row.

Fixture upsert writes provider fixture League name/logo/country into the Match snapshot columns. It also updates Team current-league/current-season context through scalar values; `teams.current_league_id` has no declared FK.

### F. Scheduled work

The scheduler is started by the separate `worker.py` process, not by the FastAPI main app. Scheduled League-adjacent work:

- Identity recovery every 15 minutes, max one instance.
- Daily fixture sync at 00:01 Myanmar time, max one instance.
- Standings refresh every 6 hours, max one instance; it selects allowed LeagueSeason pairs.

There is **no scheduled call to `sync_all_leagues`** and no scheduled all-League or all-season discovery. Identity recovery applies only to League rows that already have recovery candidates.

### G. Provider identity recovery

`LeagueIdentityRecoveryService` searches `/leagues?name=<local name>`, matches normalized League name plus country name/code, requires a unique positive provider ID, checks that the identity is not attached to another local League, updates identity and recovery state transactionally, and invalidates caches after commit. Retries are bounded to five attempts with configured 15/30/60/120/240-minute delay steps. The worker processes up to 100 due candidates every 15 minutes. This recovers identity; it does not refresh the League's master metadata or seasons.

## 8. League and season lifecycle

1. **New League:** Admin registration or full `/leagues` import obtains provider metadata and creates a local League if `(provider, provider_id)` is absent. New League must have a name and a resolvable country. Full import registers before checking eligibility.
2. **Eligibility:** An administrator separately adds the local League ID to `allowed_leagues`. Registration alone does not grant sync eligibility.
3. **Seasons:** Full League sync imports provider seasons only for allowed Leagues. Fixture sync can independently create a LeagueSeason based on a fixture year, with provider set but provider season ID/date/current omitted.
4. **Current season:** provider `current` boolean is used; no date-based current-season derivation exists in the sync path. More than one current flag in one payload is rejected, but no cross-row “unset previous current” logic or DB constraint exists.
5. **Historical season:** stored rows absent from later provider responses are retained. There is no season deletion or inactive marker.
6. **League provider changes:** recurring upsert does not refresh the existing League name/logo/type/national/legacy country text/legacy season. Country FK may be updated.
7. **Provider identity loss:** recovery can query by name/country and attach a provider ID; ambiguous candidates fail rather than select arbitrarily.
8. **Fixture interaction:** fixture sync cannot create a missing League master. It requires mapping, then may create/modify LeagueSeason and Match/Team context. It can clear LeagueSeason metadata as described above; it does not update League master columns.

`LeagueSeasonService.resolve_current_season` returns a row marked current, or if none exists falls back to the first result of `list_by_league`, ordered by season descending as a string. This is not a date-derived determination and the fallback is only a helper; callers should not infer that it repairs stored `current` flags.

## 9. API endpoint inventory

Router prefixes come from `app/main.py:103-114`.

| HTTP method / URL | Router/service and data path | Filtering/cache/error behavior |
|---|---|---|
| `GET /api/leagues/grouped` | `api/leagues.py:get_grouped_leagues` → allowed IDs + League repository → `LeagueGroupingService`. | No pagination. Cached groups are filtered against current allowed IDs. On cache miss, selects allowed League rows and caches result for configured League/team TTL. |
| `GET /api/leagues/{league_id}` | `get_league_details` → cache → League repository. | Only allowed IDs returned; 404 otherwise. If local row is absent but allow-list row exists, falls back to provider request by the path ID, then calls upsert and commits. This fallback uses the local ID as provider ID and may fail if they differ. |
| `GET /api/leagues/{league_id}/topscorers/{season}` | `LeagueService.get_cached_league_top_scorers`; local League lookup resolves provider ID; provider top scorers. | Cache key includes local League ID and season; 404 for empty/error result. |
| `GET /api/leagues/{league_id}/standing/{season}` | allowed-list check → `StandingService.get_cached_standings` → LeagueSeason lookup → cached or DB standings. | 404 for not allowed or no standing rows; response is a list. |
| `POST /api/leagues/sync` | `LeagueSyncService.sync_all_leagues`. | Admin-only, global League resource lock; commits successful result or rolls back. |
| `POST /api/leagues/sync/standings/{league_id}?season=2023` | standing sync service. | Admin-only; season defaults to 2023; per-League-season lock; commits success, rolls back false result. |
| `POST /api/admin/leagues` | registration via `LeagueService.register_league`. | Admin-only; validates provider and ID; 201 when created, 200 existing; response has registered/authorized flags. |
| `GET /api/admin/allowed-leagues` | allowed repository joined to League. | Admin-only; outer join means name/country can be null for orphan ID if one exists. |
| `POST /api/admin/allowed-leagues` | AllowedLeagueService add. | Admin-only; commits; rejects missing/incomplete provider identity or country relationship. |
| `DELETE /api/admin/allowed-leagues/{league_id}` | AllowedLeagueService remove. | Admin-only; flushes but has no explicit commit in route; see LMS-04. |
| `PATCH /api/admin/leagues/{league_id}` | direct League row update for `display_order` and `is_featured`. | Admin-only; commits and invalidates League/group cache. |
| `GET /api/matches/`, `/live_all`, `/{match_id}`, `/date/{date_val}` | Match repository and Match response models. | Allowed-League filtered. `/` supports status/league_id, `skip`, `limit` default 100/max 500. `/date` adds Asian handicap odds. League data is a stored Match snapshot. |
| `GET /api/teams/{team_id}/matches`, `/finished-matches`, `/fixtures`, `/statistics/{league_id}/{season}`, `/standings` | Team/Match/Standing services. | League values are included through Match or Standing representations; team routes have no League-master endpoint. |
| `GET /api/v2/leagues/{league_id}/topscorers/{season}` | v2 top scorers route and player repository. | Similar scorer list, but resolves provider player ID to local player ID where available and adds `provider_player_id`; unmatched players get `player_id: null`. |

There is no public Country list/detail route and no API that lists a League's seasons. A season is supplied as a path/query parameter for scorer/standing/statistics operations.

## 10. Actual API response structures

The following are exact **field shapes** derived from route return code and response models. They are not live HTTP samples.

### Public League list

`GET /api/leagues/grouped`:

```json
[
  {
    "type": "featured",
    "title": "Featured Leagues",
    "leagues": [
      {
        "league_id": 39,
        "name": "Example League",
        "country": "Example Country",
        "country_code": "XX",
        "logo": "https://...",
        "season": null,
        "is_featured": true,
        "display_order": 999
      }
    ]
  },
  {
    "type": "country",
    "country": "Example Country",
    "leagues": []
  }
]
```

Actual optional fields may be null; groups are emitted only when they have Leagues. A country value may be `"Unknown"`. The endpoint does not include `League.type`, `national`, provider identity, `country_id`, current LeagueSeason, or the seasons list.

### Public League detail

`GET /api/leagues/{league_id}` returns `LeagueSchema` fields:

```json
{
  "league_id": 39,
  "name": "Example League",
  "country": "Example Country",
  "country_code": "XX",
  "logo": "https://...",
  "season": null,
  "is_featured": false,
  "display_order": 999,
  "created_at": "…",
  "updated_at": null
}
```

The schema's exact declared fields are `LeagueBase` plus `created_at` and nullable `updated_at` (`app/schemas/league.py:6-14,47-53`). The runtime route first returns cached JSON, otherwise serializes the local row. It does not return the `LeagueSeason` table.

### Top scorers

`GET /api/leagues/{league_id}/topscorers/{season}` returns:

```json
{
  "league_id": 39,
  "season": 2025,
  "players": [
    {
      "player_id": 1,
      "player_name": "Example Player",
      "team_id": 10,
      "team_name": "Example Team",
      "goals": 10,
      "assists": 2,
      "appearances": 15,
      "photo": "https://..."
    }
  ]
}
```

The v1 `player_id` and `team_id` are taken from the provider response. The v2 route can instead expose local `player_id` and separate `provider_player_id`, so these endpoints do not use identical player identity semantics.

### Standings

`GET /api/leagues/{league_id}/standing/{season}` and Team standings routes return arrays of records with `id`, `league_id`, string `season`, `position`, `team_id`, `team_name`, optional team logo/group/form/description, points, played/won/drawn/lost, goals for/against/difference, and timestamps. The service builds the response through `StandingResponse` from a stored `Standing` joined to `LeagueSeason`.

### Match list/detail/date

`GET /api/matches/`, `/live_all`, `/{match_id}`, and `/date/{date_val}` return lists/objects using `MatchResponse` or `MatchDateResponse`. In addition to match fields, their League display information is `league_id`, nullable integer `season`, nullable `league_name` and `league_logo`, nullable `country_name` and `country_logo`. Match response also includes availability/competition flags; date response adds `asian_handicap_odds`. These values are copied from fixture payload, not joined from the League master at serialization time.

### Admin responses

- Registration response declares `league_id`, provider/provider ID, League name/country/code/logo/type/national/country ID/legacy season/display controls, `registered`, and `authorized`.
- Allowed list items are `{league_id, league_name, country}`.
- Add returns `{league_id}`.
- Delete returns `{message, league_id}` even though no commit is issued by the route.

## 11. Frontend data flow

**VERIFIED FACT:** The backend's frontend-oriented League selector is `/api/leagues/grouped`; it orders featured League rows first and groups remaining rows by the legacy `League.country` string. `LeagueBase` serialization includes local `league_id`, name, country, country code, logo, legacy season, featured state, and display order.

**OBSERVATION:** Because new registered Leagues get `season=None` and recurring League upsert does not update `League.season`, the grouped and detail payload may show null/stale legacy season even when `league_seasons` has the provider's current season. No backend endpoint on this router exposes the LeagueSeason collection.

**VERIFIED FACT:** Match consumers receive Match-owned snapshots, including provider-provided League name/logo and country/flag. Match identity uses local `league_id`; fixture season is stored separately as an integer.

**UNKNOWN:** Whether the frontend relies on `season` in LeagueBase, handles provider/local IDs consistently, or makes assumptions about list ordering cannot be established because its source is outside this backend workspace.

## 12. Cross-module dependencies

| Module | League-related reads | League-related writes | Ownership / consistency effect |
|---|---|---|---|
| Fixture/Match | Resolves League by provider identity; checks `allowed_leagues`; reads current League/season context. | Writes Match league ID/season/name/logo/country snapshot; can upsert `league_seasons`; updates Team scalar current League/season context. | Does not create/update League master. Can overwrite LeagueSeason provider ID and date columns with null in current code. |
| Team | Team profile/current context and current League/season used for standings or fixtures. | Team master and `current_league_id`/`current_season`. | `current_league_id` has no League FK, so its integrity depends on application code. |
| Standings | Reads allowed IDs, League provider identity, LeagueSeason identity. | Writes `standings` scoped by LeagueSeason and analytics projection. | Does not own League master. Provider League ID is resolved before provider standings request. |
| Odds | Reads Match identity and uses odds fixture FK. | Writes odds snapshots keyed to Match. | No direct League table ownership; League membership is indirectly available through Match. |
| LeagueSeason | Reads League/season provider payloads and fixture season. | Full sync imports metadata; fixture sync upserts abbreviated metadata. | Multiple write paths can conflict; see LMS-02. |
| Allowed League | Reads League to validate add and to filter API/sync data. | Admin API adds/removes allow-list membership. | No DB FK to League; service validation does not replace database constraint. |
| Admin | Registration, allow-list, featured/order updates through explicit API. | Writes League registration/display fields and eligibility. | SQLAdmin itself has no League model view. Allow-list DELETE misses explicit commit. |
| Scheduler/Worker | Selects due League identity recoveries and allowed LeagueSeason pairs. | Recovers provider identity; fixture sync writes Match/season data; standings writes standings. | No scheduled League master full refresh. |

## 13. Data integrity findings

### Current-season invariants

- A LeagueSeason has a boolean `current`, but it is nullable and there is no unique/partial unique constraint per League.
- Full import validates only the number of `current=true` entries in one payload; an existing season omitted from that payload is untouched.
- A new provider current season is upserted as true without clearing a prior current season.
- `get_current_season` returns one row ordered by `updated_at DESC`, but this is a read selection, not an invariant repair.
- Fixture season upsert omits the current flag. In the current worktree's modified repository, null does not overwrite current; without that local modification, prior implementation set current to null on conflict. Deployment behavior must be checked against the deployed revision.

### Identity and links

- Non-null `(provider, provider_id)` is protected by a unique constraint. Null provider IDs may repeat; duplicate names may repeat.
- `league_seasons.league_id`, `matches.league_id`, `leagues.country_id`, `standings.league_season_id`, `standings.team_id`, and `odds.fixture_id` have declared FK relationships.
- `allowed_leagues.league_id` and `teams.current_league_id` have no declared League FK.
- No live rows were available to establish any actual orphan/duplicate.

### Duplicate representations

League name/country and legacy season exist both on `leagues` and embedded Match snapshot fields; season also exists in `league_seasons`. These are not database-normalized as a single display source. The write paths refresh Match snapshots from fixture payload but do not refresh League master display fields on recurring sync.

## 14. Performance and reliability findings

- **Repeated database work:** Full League import performs identity lookup/onboarding and allow-list reads inside the per-provider-League loop. Country sync performs its own name lookup and upsert; season sync lists existing seasons per League and upserts season rows one at a time. This scales with provider League count and season count.
- **Provider request fan-out:** For every allowed League with a current season, full sync may request League teams. Requests are sequential in one sync flow. The `/leagues` request is one unpaginated call.
- **Transaction duration:** The admin full-sync route commits only after all imports, and `_sync_league_teams` may await provider requests after database writes have begun. A slow provider or large League set can extend transaction/connection lifetime. A failure from one allowed League team sync propagates and the route rolls back the full operation.
- **Concurrency:** Manual full League sync has a resource lock; scheduled worker has `max_instances=1` for each job. Admin registration is not shown using the same full-sync lock. DB uniqueness is the final protection for provider identity.
- **Cache:** League/group caches are invalidated after successful sync commit. Public detail and grouped endpoints use Redis; standings are cached by LeagueSeason ID. The allowed-list delete route misses both commit and grouped-cache invalidation.
- **Pagination/order:** Grouped League endpoint has no pagination and returns all allowed Leagues. Match list accepts `skip`/`limit` but the repository query does not specify ordering, so page boundaries are not guaranteed deterministic. No total count is returned.
- **Rate limits:** ordinary provider `get` retries without backoff and does not honor `Retry-After`; rate-limited imports can repeat requests in quick succession and then return `None`.
- **Missing data recovery:** identity recovery is bounded and scheduled, but no comparable scheduled full metadata/season reconciliation exists.

## 15. Evidence-based architecture diagram

```mermaid
flowchart TD
  P[API-Football]
  LP[LeagueProvider]
  C[FootballAPIClient]

  subgraph Initial_and_Manual_Import
    M[Admin POST /api/leagues/sync]
    LS[LeagueService / LeagueSyncService]
    V[Payload checks and allow-list filter]
    CS[CountrySyncService]
    LSR[LeagueSeasonSyncService]
    TS[Team sync for allowed Leagues]
    LR[LeagueRepository]
    CR[CountryRepository]
    LSRP[LeagueSeasonRepository]
    DB[(PostgreSQL)]
    M --> LS --> LP --> C --> P
    P --> V
    V --> CS --> CR --> DB
    V --> LR --> DB
    V --> LSR --> LSRP --> DB
    V --> TS
  end

  subgraph Scheduled_Worker
    W[worker.py / scheduler_service.py]
    IR[League identity recovery]
    FS[Daily/live fixture sync]
    ST[Periodic standings refresh]
    W --> IR --> LP
    W --> FS
    W --> ST
    FS --> DB
    ST --> DB
  end

  subgraph League_Reads
    API[FastAPI routers]
    READ[League / standings / Match read services]
    SC[Response schemas]
    FE[Frontend consumer]
    DB --> READ --> API --> SC --> FE
  end

  subgraph Manual_Registration
    REG[Admin POST /api/admin/leagues]
    REG --> LP
    REG --> CS
    REG --> LR
  end
```

The diagram intentionally shows the implemented components only. No scheduler-to-full-League-sync edge or Country/LeagueSeason public read API is present.

## 16. Verified issues and evidence

### LMS-01 — Stored current seasons can be non-exclusive

- **Severity:** HIGH
- **Affected component:** `LeagueSeasonSyncService`, `LeagueSeasonRepository`, fixture season maintenance.
- **Evidence:** `app/services/league_season_sync_service.py:54-92` counts only incoming `current=true` values; it never clears a current flag on an existing row omitted from that payload. `app/repositories/league_season_repository.py:39-50` updates a row's current flag only when a boolean is supplied and does not enforce per-League uniqueness. `app/models/league_season.py:9-23` has no exclusivity constraint.
- **Actual behavior:** A provider payload with one new current season can coexist with a previously stored season still marked current. The read helper selects only one of multiple rows by latest `updated_at`.
- **Expected behavior:** No separate written invariant was found. The field name and `get_current_season` API imply a single current season, but exclusivity is not established by code/schema.
- **Impact:** Ambiguous current-season reads and scheduling decisions; live occurrence count is unknown.
- **Root cause:** No cross-row demotion logic or database constraint.
- **Remaining evidence gaps:** Live multiple-current rows and deployed version of the repository change are unknown.

### LMS-02 — Fixture season upsert can erase imported season metadata

- **Severity:** MEDIUM
- **Affected component:** Fixture sync ↔ LeagueSeason sync.
- **Evidence:** `app/services/fixture_sync_service.py:587-592` calls `upsert_season` with only League ID, season, and provider. `app/services/league_season_sync_service.py:144-158` places missing provider ID, start/end dates, and current into the row as `None`. `app/repositories/league_season_repository.py:39-50` always applies provider ID/start/end conflict updates, including nulls.
- **Actual behavior:** If a season row was imported with provider ID or date bounds, fixture sync for the same League/season can replace those values with null.
- **Expected behavior:** Not explicitly specified. The repository has an upsert path that accepts full metadata, but the fixture caller only has a partial season payload.
- **Impact:** Provider season identity/date information can be lost; LeagueSeason master completeness becomes dependent on sync order.
- **Root cause:** Conflict update treats omitted fixture fields as replacement nulls rather than absent fields.
- **Remaining evidence gaps:** Whether live season rows contain provider IDs/date values and whether fixture sync has erased any are unknown.

### LMS-03 — Existing League metadata is not refreshed by recurring full sync

- **Severity:** MEDIUM
- **Affected component:** League master import.
- **Evidence:** `app/services/league_sync_service.py:174-212` resolves an existing master and synchronizes country, then queues cache invalidation; it does not assign provider name/logo/type/national/legacy season/country text. `onboard_provider_league` only copies those values on create (`:118-172`) and, for existing rows, attempts country recovery only when `country_id` is null.
- **Actual behavior:** Provider changes to an existing League's descriptive fields are not written by full sync. The Country master can be refreshed separately while legacy League country text/code remain unchanged.
- **Expected behavior:** The system's provider integration does not declare an explicit refresh policy. The mismatch is established; whether those fields should be provider-owned is not.
- **Impact:** Public League list/detail can become stale; League master and country master can disagree.
- **Root cause:** Existing-League upsert only persists the country relationship.
- **Remaining evidence gaps:** The size and age of any stale records are unknown without live data.

### LMS-04 — Allowed-League DELETE reports success without explicit commit

- **Severity:** MEDIUM
- **Affected component:** Admin allow-list endpoint.
- **Evidence:** `app/api/admin_leagues.py:154-163` calls remove and returns a success-shaped response without `db.commit`; `AllowedLeagueService.remove_allowed_league` only calls repository delete (`app/services/allowed_league_service.py:49-58`); repository performs `db.delete` and `flush` (`app/repositories/allowed_league_repository.py:43-46`). `get_db` only yields the session and closes it (`app/db/__init__.py:84-90`), with no commit behavior.
- **Actual behavior:** The deletion is flushed in the request transaction, but the route does not commit before session cleanup. SQLAlchemy closes an uncommitted session transaction with rollback semantics; the route still returns `{message, league_id}`. Grouped cache is not invalidated here either.
- **Expected behavior:** The route is named DELETE and returns `"Allowed league removed"`, which supports an expectation of persistent removal.
- **Impact:** Admin may receive success while the allow-list row remains; frontend grouping may also be stale.
- **Root cause:** Missing route-level commit and cache invalidation on this path.
- **Remaining evidence gaps:** No live API call or DB read was possible to confirm deployed runtime persistence.

### LMS-05 — Referential integrity is incomplete for eligibility and team League context

- **Severity:** MEDIUM
- **Affected component:** Schema and allow-list/team relationships.
- **Evidence:** `app/models/allowed_league.py:8-11` declares no FK; `alembic/versions/2b6c0f1c20d7_add_allowed_leagues_table.py:17-25` creates only PK/index. `app/models/team.py:24-25` declares `current_league_id` as a nullable integer without FK. By contrast, `LeagueSeason.league_id` and `Match.league_id` declare League FKs.
- **Actual behavior:** The DB schema does not prevent an orphan allowed ID or dangling Team current-League scalar. Admin add performs application validation, but that does not protect other write paths/manual SQL.
- **Expected behavior:** No explicit contract requires all allowed/team current IDs to reference a League, though the application treats these values as League IDs.
- **Impact:** Orphan records could affect filtering, admin displays, and team-current-context reads.
- **Root cause:** These columns have no declared FK.
- **Remaining evidence gaps:** Whether any orphans currently exist is unknown.

### LMS-06 — Country upsert can replace optional metadata with null

- **Severity:** MEDIUM
- **Affected component:** Country synchronization.
- **Evidence:** `app/services/country_sync_service.py:24-56` accepts absent code/flag as null and builds the upsert row (`:58-82`). `app/repositories/country_repository.py:51-69` updates code and flag unconditionally on name conflict.
- **Actual behavior:** A later provider payload with the same country name but missing code or flag can overwrite stored code/flag with null.
- **Expected behavior:** No explicit null-preservation contract was found.
- **Impact:** Previously known country code/flag can be lost due to incomplete provider payload.
- **Root cause:** Country conflict update does not distinguish absent values from explicit clearing.
- **Remaining evidence gaps:** Provider omission frequency and current data effects are unknown.

### LMS-07 — Full-sync inserted/updated counters misclassify new Leagues

- **Severity:** LOW
- **Affected component:** Manual full-sync reporting.
- **Evidence:** `app/services/league_sync_service.py:274-282` onboards before collecting allowed rows; `:308-314` loads `existing_lookup` only afterward; `:319-340` uses lookup membership to increment inserted/updated, while onboarding's created flag is discarded.
- **Actual behavior:** Newly created master rows from onboarding are present in `existing_lookup`, so they are reported as updated.
- **Expected behavior:** The result keys `inserted` and `updated` imply separate create/update counts.
- **Impact:** Misleading sync telemetry/admin response; the DB write may still be correct.
- **Root cause:** Existence snapshot is collected after the insert.
- **Remaining evidence gaps:** None for code behavior; operational impact depends on consumers of these counters.

### LMS-08 — Full import is a long, broad transaction with per-League provider calls

- **Severity:** MEDIUM
- **Affected component:** Manual full League sync.
- **Evidence:** `app/api/leagues.py:113-123` commits after the entire service call. `app/services/league_sync_service.py:258-341` iterates all provider records and for each allowed League calls upsert and season sync; `_sync_league_teams` performs provider team discovery (`:214-256`). Exceptions propagate to route rollback.
- **Actual behavior:** One transaction spans the multi-League import and sequential team provider requests. A failure in a later allowed League can roll back earlier in-transaction writes.
- **Expected behavior:** No batch/partial-commit contract was found.
- **Impact:** Longer transaction/connection occupation, broader rollback scope, and sync duration growing with the allowed League set.
- **Root cause:** Single route transaction and synchronous per-League request orchestration.
- **Remaining evidence gaps:** Actual data volume, provider latency, DB lock duration, and sync failure rate are unknown.

### LMS-09 — Provider retries do not back off or honor rate-limit retry timing

- **Severity:** MEDIUM
- **Affected component:** League provider HTTP transport.
- **Evidence:** League provider calls `client.get` (`app/providers/league_provider.py:12-22`). Ordinary client `request` retries 2 times and returns `None` on final exception (`app/services/base/football_client.py:145-182`); HTTP 429 is classified but there is no delay or `Retry-After` handling in this path.
- **Actual behavior:** League import can make immediate retry attempts after rate-limit/transient failures, then receive `None` and return a failed sync result.
- **Expected behavior:** No retry policy requirement was found.
- **Impact:** Rate-limit window may be prolonged; provider failures are exposed only as a failed/no-data result through the regular path.
- **Root cause:** League uses the simple client method rather than metadata-aware retry behavior.
- **Remaining evidence gaps:** Provider rate-limit frequency and current retry metrics are unavailable.

### LMS-10 — One unpaginated provider League request and unbounded grouped list

- **Severity:** LOW
- **Affected component:** Provider discovery and League selector.
- **Evidence:** `LeagueProvider.get_all_leagues` calls `/leagues` with no params (`app/providers/league_provider.py:21-22`). `get_grouped_leagues` selects all allowed League records and returns groups without pagination (`app/api/leagues.py:37-56`).
- **Actual behavior:** There is no application pagination/partitioning for provider discovery or grouped League reads. Match list is paginated but has no repository `ORDER BY` (`app/api/matches.py:216-229`, `app/repositories/match_repository.py:186-197`).
- **Expected behavior:** No provider coverage or frontend pagination requirement was found.
- **Impact:** Response/request cost grows with dataset; Match `skip`/`limit` pages can have unstable membership where the DB plan/order changes.
- **Root cause:** No pagination loop for provider response/list and no deterministic ordering in match list query.
- **Remaining evidence gaps:** Provider response volume, client payload limits, and frontend usage are unknown.

### LMS-11 — League detail fallback passes local ID to provider lookup

- **Severity:** LOW
- **Affected component:** `GET /api/leagues/{league_id}` fallback branch.
- **Evidence:** `app/api/leagues.py:69-90` checks the local League row, then falls back to `football_service.get_league_details(league_id)` where the provider expects a provider ID (`LeagueProvider.get_league_details`, `app/providers/league_provider.py:15-16`). The normal cache/DB path uses local ID; `LeagueService` otherwise maps local to provider identity for scorers.
- **Actual behavior:** If an allowed ID exists but the League row is absent, the fallback treats local ID as provider ID; upsert then resolves provider identity separately and may return no League.
- **Expected behavior:** No explicit behavior for an orphan allow-list ID was found.
- **Impact:** Fallback can fail or resolve the wrong provider League when local and provider IDs differ.
- **Root cause:** The fallback passes path-local identity directly to a provider-ID method.
- **Remaining evidence gaps:** Reachability depends on orphan/stale allow-list data, which is not available.

### LMS-12 — Registration country backfill for an existing League is not committed

- **Severity:** LOW
- **Affected component:** Admin League registration and country backfill.
- **Evidence:** `app/services/league_service.py:222-279` routes an already-registered provider identity through `onboard_provider_league`; its existing-row path invokes `_sync_required_country` when `country_id` is null (`:282-327`). `app/api/admin_leagues.py:50-75` commits only when `created` is true; for an existing row it returns HTTP 200 without an explicit commit. `get_db` only yields and closes the session (`app/db/__init__.py:84-90`).
- **Actual behavior:** If an existing League lacks a country relationship, this registration request can update it in memory/transaction and return success, but does not commit that backfill.
- **Expected behavior:** Registration is documented as registration, not a country-repair operation; persistence of the incidental backfill is not stated. The behavior is nevertheless inconsistent with the service's attempted DB write.
- **Impact:** This route cannot reliably repair the missing country relationship for an existing League.
- **Root cause:** Commit is conditional on the create result rather than whether the service made any writes.
- **Remaining evidence gaps:** Live affected records and deployed route behavior are unknown.

## 17. Unknowns and evidence gaps

1. Live PostgreSQL schema, migration head, record counts, row samples, and every data-integrity query in Section 6.
2. Whether the current local modifications to LeagueSeason sync/repository are deployed.
3. Whether a separate production process or external orchestration invokes undocumented League sync operations; source-visible `worker.py` does not schedule full League import.
4. Frontend usage and interpretation of local IDs, provider IDs, legacy `League.season`, Match snapshots, and v1/v2 scorer IDs.
5. Actual provider API response completeness, paging behavior, and whether country/season metadata is omitted or changed in practice.
6. Runtime cache backend availability/TTL values and observed invalidation outcomes.
7. Real provider request counts, transaction durations, scheduler overlaps across multiple worker replicas, and failure rates.
8. Whether all current DB migrations have been applied and whether historical duplicate cleanup/data transformations ran successfully.

## 18. Risk classification summary

| ID | Severity | Finding |
|---|---|---|
| LMS-01 | HIGH | Current LeagueSeason rows are not guaranteed to be exclusive. |
| LMS-02 | MEDIUM | Fixture sync can clear LeagueSeason provider ID/date metadata. |
| LMS-03 | MEDIUM | Existing League master descriptive metadata is not refreshed. |
| LMS-04 | MEDIUM | Allowed-League delete route does not explicitly commit or invalidate grouped cache. |
| LMS-05 | MEDIUM | Allow-list and Team current-League references lack DB FKs. |
| LMS-06 | MEDIUM | Incomplete country payload can clear existing country code/flag. |
| LMS-07 | LOW | Full-sync counters classify newly onboarded Leagues as updated. |
| LMS-08 | MEDIUM | Full League import has broad transaction and sequential provider request scope. |
| LMS-09 | MEDIUM | Ordinary provider retry path does not back off/honor Retry-After. |
| LMS-10 | LOW | No provider/list pagination and Match list pagination has no stable order. |
| LMS-11 | LOW | League detail fallback confuses local and provider ID in the orphan-row case. |
| LMS-12 | LOW | Existing-League country backfill during registration is not explicitly committed. |

Severity is assigned to verified implementation behaviors and their plausible impacts; it is not an assertion that live data is already corrupt.

## 19. Recommended areas for further investigation

1. Obtain a read-only connection to the target PostgreSQL environment and execute the diagnostic queries in Section 6; capture migration head and server-side constraints/indexes.
2. Compare the deployed revision with the two modified LeagueSeason files in this worktree before using this report to assess production behavior.
3. Confirm intended ownership/update policy for League descriptive fields, current-season exclusivity, optional country metadata, and the fixture-to-LeagueSeason merge policy.
4. Inspect the frontend consumer to establish whether public `league_id` is always interpreted as local ID and which League/season response shapes it relies on.
5. Observe one normal full League sync and worker cycle in a non-production environment for request counts, duration, retry behavior, transaction lifetime, and cache invalidation; this audit did not trigger any sync.
6. Confirm whether production runs one scheduler worker or multiple replicas and how global synchronization locks are coordinated.

## 20. Final audit conclusion

1. **Is the League Master System functioning correctly?** The code has working provider registration, identity mapping, allow-listing, LeagueSeason storage, and read APIs, but verified consistency gaps exist (especially current-season exclusivity, metadata refresh, fixture-driven season metadata loss, and allowed-League deletion). Live operational correctness cannot be concluded without DB/runtime evidence.
2. **Is there one clear authoritative source for League data?** No. `leagues` is the identity/master table, `league_seasons` is the season table, Match stores copied display metadata, and legacy season/country fields remain on `leagues`. Their update ownership is not fully aligned.
3. **Are League and LeagueSeason relationships reliable?** Structural FK and unique `(league_id, season)` constraints exist for LeagueSeason. Current-season uniqueness is not guaranteed. Live relationship quality is unknown.
4. **Can synchronization processes overwrite each other's data?** Yes. Fixture season maintenance can null provider season ID and date fields written by full League sync. Fixture sync does not overwrite the League master row, but it updates denormalized Match League display snapshots. Full import is the only source path that currently refreshes season metadata comprehensively.
5. **Is the database structure suitable for long-term growth?** It has useful keys/indexes and canonical LeagueSeason identity, but null provider identities, no current-season uniqueness, no allow-list FK, and scalar Team League context weaken integrity. Scale suitability cannot be validated without row volumes and query/runtime metrics.
6. **Are API responses consistent and suitable for frontend consumption?** The main public response shapes are explicit and frontend-oriented, but they expose legacy League season rather than LeagueSeason records, and Match snapshots differ from League master values. v1/v2 top-scorer ID semantics also differ. Actual frontend suitability is unknown without its consumer code.
7. **What problems are verified versus merely suspected?** Verified code behaviors are listed as LMS-01 through LMS-11. Actual duplicate/orphan/corrupt rows, actual stale metadata, provider failure frequency, and production impact are suspected/unknown, not verified.
8. **What should be investigated next?** Start with read-only live schema/data integrity queries and deployed-version verification; then validate frontend ID/season expectations and collect non-production synchronization/runtime metrics.
