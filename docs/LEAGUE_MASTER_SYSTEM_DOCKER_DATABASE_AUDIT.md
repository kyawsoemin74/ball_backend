# Fover Backend — League Master System Docker Database Audit

**Audit date:** 2026-12-04
**Scope:** Read-only audit of the running Docker Compose deployment, its PostgreSQL database, current backend source, worker logs, and selected public GET responses.
**Database:** `fover_db` on PostgreSQL 15.19.
**Restrictions observed:** No source code, database records, migrations, containers, or configuration were changed. No sync or admin mutation endpoint was called. SQL verification used `SELECT` only. Public GET checks may populate Redis response caches; they did not write PostgreSQL rows.

## Evidence and status labels

- **CODE VERIFIED** — directly established by the current worktree source.
- **DATABASE VERIFIED** — directly established by read-only queries against the running Docker PostgreSQL instance.
- **BOTH VERIFIED** — independently established in source and the actual database/runtime.
- **MISMATCH** — source declaration and actual database differ.
- **UNKNOWN** — the available evidence cannot establish the fact.
- **OBSERVATION** — verified behavior or state without enough evidence to call it a defect.
- **RISK** — plausible consequence of verified behavior, not proof it has occurred.

Source line references describe the current worktree, not necessarily the exact revision in every environment. The earlier source-only audit identified pre-existing local changes in the LeagueSeason sync/repository files; this operational report therefore does not assume the current worktree is identical to every deployed build.

## 1. Executive summary

The running Compose project is `fover_backend`. Its active Compose configuration is `D:\fover_backend\docker-compose.yml`. The API, worker, and PostgreSQL containers were running; the PostgreSQL service was healthy and used persistent Docker volume `fover_backend_postgres_data`. The database target was verified by matching the API's configured host/database/user to the PostgreSQL service, then querying the database itself. Secrets are deliberately omitted.

The database contains **1,254 leagues**, **171 countries**, **70 league seasons**, **5 allowed leagues**, **133 teams**, **1,916 matches**, **130 standings rows**, and **126 odds rows**. All 1,254 League records have a valid country relationship and a unique non-null `(provider, provider_id)` identity. No orphan was found among the audited foreign-key relationships or application-level League references.

All 70 LeagueSeason rows belong to the five allowed Leagues. Each of those five Leagues has exactly one `current=true` season, all marked `2026`; the other 1,249 Leagues have no LeagueSeason rows. This matches the code's allow-list-gated season synchronization and is not, by itself, evidence of missing data for an unselected League. All LeagueSeason provider IDs are null; all 70 rows have start and end dates.

The API's actual public League GET responses expose the legacy `leagues.season` field, not the current LeagueSeason. In the live response for Premier League, `season` was `null`, while PostgreSQL has its current `league_seasons` row marked `2026`. Thus the current season exists in the canonical season table but is not exposed by the League list/detail endpoints. Whether this is a product defect depends on an API requirement not present in the inspected source.

The running worker registered the expected League identity recovery job and was observed executing it. It selected zero candidates and made no identity-recovery provider calls in that run. The source registers a six-hour standings refresh, but no execution of that job was observed during the captured log window. No scheduled full League import exists in the inspected scheduler.

**Overall verdict:** The live database is structurally close to the source model, has no detected broken League identity or relationship, and its allow-listed season state is internally consistent. There are verified architectural risks: no database invariant guarantees only one current season per League; fixture season upserts can overwrite season metadata with null; League descriptive metadata is not refreshed for existing League rows; and the admin allow-list DELETE route does not explicitly commit. A model-declared standalone Match provider-fixture index is absent from the actual DB, although the composite unique index exists. These are implementation risks; this audit did not establish that the risks caused existing data corruption.

## 2. Docker environment and database connection

### Runtime topology

**DATABASE VERIFIED:** Container inspection reported Compose project `fover_backend`, using only `D:\fover_backend\docker-compose.yml` (as recorded in the Compose container labels). The inspected services included:

| Service | Container | Runtime evidence |
|---|---|---|
| PostgreSQL | `fover_postgres` | Running, healthy; image `postgres:15-alpine`. |
| API | `fover_api` | Running; health check targets `/health/ready`. |
| Background worker | `fover_worker` | Running, healthy; runs `python worker.py`. |
| Redis | `fover_redis` | Used by API and worker for cache and shared state. |
| Monitoring | `fover_prometheus`, `fover_grafana`, `fover_postgres_exporter`, `fover_redis_exporter`, `fover_cadvisor` | Running when inspected; cAdvisor reported healthy. |
| Nginx | `fover_backend-nginx-1` | Exited with code 128; Docker reported it had exited two weeks before this inspection. |

Docker context was `desktop-linux`; the Compose network is `fover_backend_default`. The database is reachable to application containers as host `postgres`, port `5432`; PostgreSQL has no published host port. Its persistent named volume is `fover_backend_postgres_data`, mounted at `/var/lib/postgresql/data` (`docker-compose.yml:55-70,154-155`). The base Compose service definitions are in `docker-compose.yml:8-38` (API), `:40-53` (worker), and `:55-70` (PostgreSQL).

The API publishes host port 8000; PostgreSQL, Redis, and worker metrics ports are container-network-only. The stopped Nginx container is recorded as runtime evidence only; this audit did not establish whether it is part of the current request path or an obsolete container.

The API and worker receive the database URL through Compose environment configuration. Password values in the Compose file/runtime environment were not copied into this report. Actual connection verification was made from inside the PostgreSQL container using the configured database user and database name.

### Target verification

**DATABASE VERIFIED:** A read-only session returned:

| Query result | Value |
|---|---|
| `current_database()` | `fover_db` |
| `current_user` | `user` |
| Server version | PostgreSQL 15.19, Alpine build |
| Alembic `version_num` | `20261202_squad_auto_sync` |

The intended application target and the connected database agreed on host name (`postgres` inside Compose), database (`fover_db`), and user (`user`). The DB container also held other database names, but this audit deliberately queried the API-configured `fover_db`.

**Connection limitation explained:** A host-side DB client cannot use a published PostgreSQL port because none is configured. The successful path was `docker exec` into `fover_postgres` and a local PostgreSQL socket connection. The earlier external database-tool connection failure was not substituted with source assumptions; the actual Docker database was reached and queried.

## 3. Actual PostgreSQL schema

The following inventory comes from `information_schema.columns`, `pg_constraint`, and `pg_index` in the live database, not from ORM declarations. Types are shortened as `int`, `bool`, `varchar(n)`, and `timestamptz`. `!` means `NOT NULL`; `?` means nullable. Defaults are shown after `=`. Columns not marked with a default have no catalog default. `identity BY DEFAULT` is called out separately.

### Actual columns, types, nullability, and defaults

| Table | Actual columns |
|---|---|
| `leagues` (15) | `league_id int! = nextval(...)`; `name varchar(255)!`; `country varchar(255)?`; `logo varchar(500)?`; `season varchar(10)?`; `created_at timestamptz! = now()`; `updated_at timestamptz?`; `is_featured bool! = false`; `display_order int! = 999`; `country_code varchar(20)?`; `provider varchar(50)! = 'api-football'`; `type varchar(50)?`; `national bool?`; `country_id int?`; `provider_id varchar(100)?`. |
| `countries` (6) | `country_id int! = nextval(...)`; `name varchar(255)!`; `code varchar(10)?`; `flag varchar(500)?`; `created_at timestamptz? = CURRENT_TIMESTAMP`; `updated_at timestamptz? = CURRENT_TIMESTAMP`. |
| `league_seasons` (10) | `id int! = nextval(...)`; `league_id int!`; `season varchar(20)!`; `provider varchar(50)?`; `provider_id varchar(100)?`; `start_date timestamptz?`; `end_date timestamptz?`; `current bool?`; `created_at timestamptz! = now()`; `updated_at timestamptz! = now()`. |
| `allowed_leagues` (2) | `league_id int! = nextval(...)`; `created_at timestamptz! = CURRENT_TIMESTAMP`. |
| `teams` (14) | `team_id int! = nextval(...)`; `name varchar(255)!`; `country varchar(255)?`; `logo varchar(500)?`; `stadium varchar(255)?`; `founded int?`; `created_at timestamptz! = now()`; `updated_at timestamptz! = now()`; `current_league_id int?`; `current_season varchar(10)?`; `provider varchar(50)! = 'api-football'`; `provider_id varchar(100)?`; `country_id int?`; `coach_id int?`. |
| `matches` (26) | `provider_fixture_id int! = nextval(...)`; `league_id int!`; `league_name varchar(255)?`; `league_logo varchar(500)?`; `country_name varchar(255)?`; `country_logo varchar(500)?`; `match_time timestamptz!`; `status varchar(10)!`; `elapsed int?`; `home_team varchar(255)!`; `home_team_logo varchar(500)?`; `away_team varchar(255)!`; `away_team_logo varchar(500)?`; `home_score int!`; `away_score int!`; `venue_name varchar(255)?`; `venue_city varchar(255)?`; `created_at timestamptz! = now()`; `updated_at timestamptz?`; `home_team_id int?`; `away_team_id int?`; `season int?`; `venue_id int?`; `referee_id int?`; `local_match_id int! IDENTITY BY DEFAULT`; `provider varchar(50)! = 'api-football'`. |
| `standings` (19) | `id int! = nextval(...)`; `team_id int!`; `position int!`; `points int!`; `played int!`; `won int!`; `drawn int!`; `lost int!`; `goals_for int!`; `goals_against int!`; `goal_difference int!`; `created_at timestamptz! = now()`; `updated_at timestamptz! = now()`; `team_name varchar(255)?`; `team_logo varchar(1024)?`; `group_name varchar(50)?`; `form varchar(20)?`; `description varchar(255)?`; `league_season_id int!`. |
| `odds` (9) | `id int! = nextval(...)`; `fixture_id int!`; `bookmaker_name varchar(255)?`; `market_name varchar(255)!`; `selection varchar(255)!`; `odd_value varchar(50)!`; `last_updated timestamptz! = now()`; `myanmar_odd varchar(20)?`; `giving_team varchar(4)?`. |

The actual `standings` relation contains neither a stored `league_id` nor a stored `season` column; the ORM exposes these through its `LeagueSeason` relationship properties. The apparent gaps in PostgreSQL column ordinal numbers are dropped-column slots, not live columns.

### Actual keys, constraints, and indexes

| Table | Actual primary/foreign/unique/check constraints | Actual indexes |
|---|---|---|
| `leagues` | PK `league_id`; FK `country_id → countries.country_id`; unique `(provider, provider_id)`. | `ix_leagues_country_id`, `ix_leagues_display_order`, `ix_leagues_is_featured`, `ix_leagues_provider_id`; primary and unique indexes. |
| `countries` | PK `country_id`; unique `name`. | `ix_countries_country_id`, unique `ix_countries_name`; primary index. |
| `league_seasons` | PK `id`; FK `league_id → leagues.league_id`; unique `(league_id, season)`. | `ix_league_seasons_id`, `ix_league_seasons_league_id`, `ix_league_seasons_season`; primary and unique indexes. |
| `allowed_leagues` | PK `league_id`; **no FK to `leagues`**. | `ix_allowed_leagues_league_id` and its primary-key index. |
| `teams` | PK `team_id`; FK `country_id → countries.country_id`; FK `coach_id → coaches.coach_id ON DELETE RESTRICT`; unique `(provider, provider_id)`; unique `coach_id`. `current_league_id` has no League FK. | `ix_teams_country_id`, `ix_teams_provider_id`; primary and unique indexes. |
| `matches` | PK `local_match_id`; FK `league_id → leagues.league_id`; nullable home/away team FKs; venue/referee FKs with `ON DELETE RESTRICT`; unique `(provider, provider_fixture_id)`. | `ix_matches_league_id`, `ix_matches_league_id_season`, `ix_matches_referee_id`, `ix_matches_venue_id`; primary and composite unique indexes. **No standalone `ix_matches_provider_fixture_id` exists.** |
| `standings` | PK `id`; FK `team_id → teams.team_id`; FK `league_season_id → league_seasons.id`; unique `(league_season_id, team_id)`. | `ix_standings_league_season_position`; primary and unique indexes. |
| `odds` | PK `id`; FK `fixture_id → matches.local_match_id`; unique `(fixture_id, bookmaker_name, market_name, selection)`; check `giving_team IS NULL OR giving_team IN ('HOME','AWAY')`. | `ix_odds_fixture_id`, `ix_odds_market_name`, `ix_odds_selection`; primary and unique indexes. |

### Source-model comparison

**BOTH VERIFIED:** The actual DB has the key League and LeagueSeason relationships/uniqueness constraints declared in the models: League provider identity, League country FK, LeagueSeason-to-League FK and `(league_id, season)` uniqueness. It also has the expected Match, Team, Standing, and Odds keys/FKs enumerated above. `alembic_version` is `20261202_squad_auto_sync`.

**MISMATCH — model-declared Match index absent:** `app/models/match.py:18-20` declares `provider_fixture_id` with `index=True`; the live index inventory has no standalone `ix_matches_provider_fixture_id`. The unique `(provider, provider_fixture_id)` index is present, so queries constrained by both columns are indexed; a lookup on fixture ID alone may not benefit from that composite index.

**MISMATCH — additional actual defaults:** The live DB has sequence defaults on `matches.provider_fixture_id` and `allowed_leagues.league_id` that are not declared as column server defaults by `app/models/match.py:17-20` and `app/models/allowed_league.py:8-11`. The `matches.local_match_id` identity-by-default matches the ORM's `Identity()` declaration (`app/models/match.py:14`).

**BOTH VERIFIED:** Neither the model nor live database provides an exclusive-current-season constraint, an `allowed_leagues → leagues` FK, or a `teams.current_league_id → leagues` FK. This is an actual schema characteristic, not an observed orphan.

## 4. Actual League database statistics and records

### Table counts and type totals

| Table | Rows |
|---|---:|
| `leagues` | 1,254 |
| `countries` | 171 |
| `league_seasons` | 70 |
| `allowed_leagues` | 5 |
| `teams` | 133 |
| `matches` | 1,916 |
| `standings` | 130 |
| `odds` | 126 |

League type: `League` **791**, `Cup` **463**. All League rows have a non-null/non-empty name, provider, and provider ID in the inspected data.

### Leagues grouped by associated country

The query groups using the referenced Country name (falling back to the legacy League country field); 171 groups account for all 1,254 Leagues. Displayed below are the complete query results, arranged as three country/count pairs per row for compactness.

```text
Albania 7; Algeria 6; Andorra 4; Angola 2; Antigua-And-Barbuda 1; Argentina 14
Armenia 4; Aruba 1; Australia 25; Austria 20; Azerbaijan 3; Bahrain 4
Bangladesh 2; Barbados 1; Belarus 6; Belgium 28; Belize 1; Benin 1
Bermuda 1; Bhutan 2; Bolivia 4; Bosnia 5; Botswana 1; Brazil 109
Bulgaria 9; Burkina-Faso 1; Burundi 1; Cambodia 2; Cameroon 3; Canada 6
Chile 6; China 5; Chinese-Taipei 1; Colombia 5; Congo 1; Congo-DR 1
Costa-Rica 5; Crimea 1; Croatia 10; Cuba 1; Curacao 1; Cyprus 5
Czech-Republic 17; Denmark 14; Dominican-Republic 2; Ecuador 4; Egypt 8; El-Salvador 2
England 46; Estonia 4; Eswatini 1; Ethiopia 2; Faroe-Islands 4; Fiji 1
Finland 12; France 24; Gabon 1; Gambia 1; Georgia 5; Germany 34
Ghana 4; Gibraltar 3; Greece 17; Grenada 1; Guadeloupe 1; Guatemala 2
Guinea 1; Haiti 1; Honduras 1; Hong-Kong 9; Hungary 8; Iceland 9
India 7; Indonesia 6; Iran 4; Iraq 1; Ireland 6; Israel 6
Italy 31; Ivory-Coast 1; Jamaica 1; Japan 9; Jordan 4; Kazakhstan 4
Kenya 4; Kosovo 4; Kuwait 5; Kyrgyzstan 1; Laos 1; Latvia 4
Lebanon 3; Lesotho 1; Liberia 1; Libya 1; Liechtenstein 1; Lithuania 4
Luxembourg 2; Macao 1; Macedonia 3; Malawi 1; Malaysia 5; Maldives 1
Mali 1; Malta 5; Mauritania 1; Mauritius 1; Mexico 12; Moldova 3
Mongolia 2; Montenegro 3; Morocco 3; Myanmar 1; Namibia 1; Nepal 1
Netherlands 14; New-Zealand 7; Nicaragua 3; Nigeria 2; Northern-Ireland 7; Norway 17
Oman 4; Pakistan 1; Palestine 1; Panama 1; Paraguay 5; Peru 7
Philippines 2; Poland 11; Portugal 19; Qatar 6; Romania 16; Russia 17
Rwanda 1; San-Marino 3; Saudi-Arabia 7; Scotland 12; Senegal 1; Serbia 8
Singapore 4; Slovakia 9; Slovenia 5; Somalia 1; South-Africa 8; South-Korea 6
Spain 39; Sudan 1; Suriname 1; Sweden 16; Switzerland 16; Syria 1
Tajikistan 1; Tanzania 1; Thailand 5; Togo 1; Trinidad-And-Tobago 1; Tunisia 4
Turkey 11; Turkmenistan 2; USA 16; Uganda 1; Ukraine 8; United-Arab-Emirates 6
Uruguay 6; Uzbekistan 4; Venezuela 4; Vietnam 4; Wales 4; World 181
Yemen 1; Zambia 1; Zimbabwe 1
```

Largest groups are World 181, Brazil 109, England 46, Spain 39, Germany 34, Italy 31, Belgium 28, Australia 25, France 24, Austria 20, and Portugal 19.

### Seasons and allow-list coverage

| Check | Actual result |
|---|---|
| Leagues with at least one LeagueSeason | 5 |
| Leagues with no LeagueSeason | 1,249 |
| Leagues with multiple LeagueSeason rows | 5 |
| Allowed League count | 5 |
| Allowed Leagues with seasons | 5 |
| `current=true` rows | 5, across 5 Leagues |
| `current IS NULL` among season rows | 0 |
| Leagues with multiple current rows | 0 |
| Season values marked current | All `2026` |
| LeagueSeason rows with null provider ID | 70 |
| LeagueSeason rows with null start/end date | 0 / 0 |

The five allowed Leagues and their seasons were:

| Local League ID | League | Provider ID | Country | Seasons | Current |
|---:|---|---:|---|---:|---|
| 1293 | Premier League | 39 | England | 16 | 2026 |
| 1295 | Serie A | 135 | Italy | 16 | 2026 |
| 1338 | Persha Liga | 334 | Ukraine | 16 | 2026 |
| 1421 | J2 League | 99 | Japan | 16 | 2026 |
| 1689 | UEFA Nations League | 5 | World | 5 | 2026 |

The actual LeagueSeason row distribution is exactly 16 + 16 + 16 + 16 + 5 = 70. All five allowed League IDs have season rows; the other 1,249 records are not allowed. Source code imports seasons only for allowed Leagues (`app/services/league_sync_service.py:285-340`), so the observed distribution is consistent with that code path.

### Identity, country, and reference integrity

Read-only checks returned:

- Duplicate non-null `(provider, provider_id)` League identity groups: **0**.
- Duplicate provider IDs across providers: **0**.
- Null/blank League provider identities: **0**.
- Repeated normalized League-name groups: **56**. These are name collisions, not duplicate identities; repeated competition labels occur across countries and are not constrained as unique.
- League rows missing a valid `country_id` relationship: **0**.
- Countries not referenced by any League: **0**.
- Country/legacy League name or code inconsistencies found in the compared relationships: **0**.
- Orphan references across allowed Leagues, Team country/current-League scalars, Match League/team references, Standing season/team references, and Odds Match references: **0**.
- League rows with missing `logo`: **0**; missing League `type`: **0**.
- League rows with null legacy `season`: **1,254**.
- League rows with null `national`: **1,254**.
- League rows with missing `country_code`: **181**, all associated with country `World`.
- Country rows with missing `code`: **50**; missing `flag`: **50**.

There is no `active`/`inactive` column in the actual `leagues` table. `is_featured` is a presentation flag, not an active-state field. Therefore inactive League status cannot be established from this schema.

### Representative records and interpretation

The allowed rows show provider IDs distinct from local IDs, e.g. local Premier League `league_id=1293` maps to API-Football `provider_id=39`. Sample unallowed rows with no seasons include Euro Championship (local 1287/provider 4/World), Confederations Cup (1288/21/World), Ligue 2 (1289/62/France), Ligue 1 (1290/61/France), and Jupiler Pro League (1291/144/Belgium). Their lack of seasons aligns with allow-list gating and is not classified as a database defect.

## 5. Read-only SQL evidence

The following examples show the form of the read-only verification performed. All executed statements were `SELECT`; no writes or migrations were run.

```sql
-- Table counts
SELECT 'leagues', COUNT(*) FROM leagues
UNION ALL SELECT 'countries', COUNT(*) FROM countries
UNION ALL SELECT 'league_seasons', COUNT(*) FROM league_seasons
UNION ALL SELECT 'allowed_leagues', COUNT(*) FROM allowed_leagues
UNION ALL SELECT 'teams', COUNT(*) FROM teams
UNION ALL SELECT 'matches', COUNT(*) FROM matches
UNION ALL SELECT 'standings', COUNT(*) FROM standings
UNION ALL SELECT 'odds', COUNT(*) FROM odds;

-- Provider identity duplicates
SELECT provider, provider_id, COUNT(*)
FROM leagues
WHERE provider_id IS NOT NULL
GROUP BY provider, provider_id
HAVING COUNT(*) > 1;

-- Seasons per League and current-season counts
SELECT league_id, COUNT(*) AS seasons,
       COUNT(*) FILTER (WHERE current IS TRUE) AS current_count
FROM league_seasons
GROUP BY league_id
ORDER BY league_id;

-- Country distribution
SELECT COALESCE(c.name, l.country, '<missing>') AS country, COUNT(*)
FROM leagues l
LEFT JOIN countries c ON c.country_id = l.country_id
GROUP BY 1
ORDER BY 1;

-- Orphan / relationship examples
SELECT COUNT(*)
FROM leagues l
LEFT JOIN countries c ON c.country_id = l.country_id
WHERE l.country_id IS NOT NULL AND c.country_id IS NULL;

SELECT COUNT(*)
FROM allowed_leagues a
LEFT JOIN leagues l ON l.league_id = a.league_id
WHERE l.league_id IS NULL;
```

Schema queries used PostgreSQL catalogs and `information_schema` for the eight named tables, including defaults, identity generation, nullability, constraints, and index definitions.

## 6. Source architecture and provider data flow

### Provider and League identity

**CODE VERIFIED:** API-Football is the League provider. `LeagueProvider` calls:

- `GET /leagues` (`app/providers/league_provider.py:21-22`) for unfiltered League discovery.
- `GET /leagues?id=<provider-id>` (`:15-16`) for one League.
- `GET /leagues?name=<name>` (`:18-19`) for identity recovery.
- `GET /players/topscorers?league=<provider-id>&season=<year>` (`:12-13`) for scorer data.

No separate provider country or season endpoint is used in the full League import: country and season values are embedded in each `/leagues` response. The full request has no country/type/active/coverage/season parameters and no source pagination loop.

The local identity is `leagues.league_id`; external identity is `(provider, provider_id)`. This is independently confirmed by the live `1293 → 39` Premier League mapping and the actual unique constraint on `(provider, provider_id)`. The schema permits null provider IDs in general, but none were present in the current League data. The League table has no alternate-name column.

### Provider errors, retry, and recovery behavior

The League provider calls the ordinary `FootballAPIClient.get`, not `get_with_metadata` (`app/providers/league_provider.py:12-22`). The ordinary request implementation makes an initial attempt plus two retries, returns `None` after the final exception, and records the failure category; it does not sleep between attempts or honor `Retry-After` (`app/services/base/football_client.py:145-186`). HTTP 429 is categorized as a rate-limit error but follows the same immediate retry loop. The separate metadata-aware method captures `Retry-After` and retries server errors, but the League provider does not use it (`:195-295`).

The full import returns `success: false` when no response is available or no `"response"` key exists; exceptions during DB/service work propagate to the route, which rolls back and re-raises (`app/services/league_sync_service.py:258-278`, `app/api/leagues.py:113-128`). The route returns the service result with HTTP 200 for a normal unsuccessful-result object. Invalid League identity/name/country can skip or reject onboarding; it does not silently create a partially identified League.

### Initial/manual import

**CODE VERIFIED:** Admin-only `POST /api/leagues/sync` (`app/api/leagues.py:108-128`) invokes the full import:

`LeagueProvider /leagues` → `LeagueSyncService.sync_all_leagues` → country onboarding and League identity resolution → allow-list filter → League upsert → team discovery and LeagueSeason sync for allowed rows → route commit/rollback.

Relevant source: `app/services/league_sync_service.py:118-172` (onboarding), `:174-212` (existing League upsert), and `:258-341` (full import). A provider League with a usable ID, name, and country can be registered before the allow-list test. The allow-list determines later LeagueSeason and Team synchronization, not whether the League master row is onboarded.

Country synchronization is in `app/services/country_sync_service.py:24-82,112-140` and `app/repositories/country_repository.py:51-69`. Country identity is by normalized name; `leagues.country_id` is the FK relationship, while country name/code also remain denormalized on League. Missing code/flag values are normalized to null, and the repository's name-conflict update writes those values, including null (`country_sync_service.py:24-45,58-82`; `country_repository.py:51-69`). This is a code-level risk for existing metadata; live counts show 50 Country codes and 50 flags missing, but do not prove a previous value was erased.

### League update behavior

**CODE VERIFIED:** New League creation copies provider name, country, country code, logo, type, and national flag into the local master (`league_sync_service.py:145-171`). For an existing League, `_upsert_league` resolves its provider identity and synchronizes the country relationship, then queues cache invalidation; it does not refresh existing name/logo/type/national/legacy country text or `leagues.season` (`:174-212`).

The regular manual full-sync route commits only after the whole service succeeds and rolls back on an unsuccessful result or exception (`app/api/leagues.py:113-128`). The transaction can include multiple provider requests and League writes. A no-data response returns `success: false` and the route rolls back.

### LeagueSeason management

`LeagueSeasonSyncService.sync_league_seasons` normalizes years to strings, parses dates, validates boolean `current`, rejects duplicate years and more than one `current=true` in the incoming payload, and upserts each season (`app/services/league_season_sync_service.py:42-142`). The database unique key is `(league_id, season)`.

Incoming seasons absent from later provider payloads are not removed. More importantly, validation checks the current flags in that one payload only; it does not demote a previously stored season that is absent from the next payload. No database uniqueness constraint guarantees a single current row.

The public League schema still contains legacy `League.season`; it does not serialize the `league_seasons` collection (`app/schemas/league.py:6-14,47-53`). This is confirmed by the live GET results in Section 10.

### Country and identity recovery

`LeagueService.recover_provider_identity` invokes the identity recovery workflow (`app/services/league_service.py:358`); the worker selects due candidates from `LeagueIdentityRecoveryRepository` and processes up to 100 per run (`app/services/scheduler.py:1158-1187`). Recovery is name/country-based, requires an unambiguous provider ID, checks that the identity is not already attached to another local League, and commits the identity plus recovery state. Cache invalidation follows a successful commit (`app/services/league_identity_recovery_service.py:70-208`). Retries stop after five attempts, with delay steps of 15/30/60/120/240 minutes; recovery is not a full metadata or season refresh.

The live database currently has no null League provider IDs and no duplicate provider identities. The observed recovery job selected zero rows. Therefore recovery machinery exists, but this run did not need to recover identities.

## 7. Synchronization and lifecycle audit

| Mechanism | Trigger and writes | Transaction/recovery | Actual evidence |
|---|---|---|---|
| Full League import | Admin `POST /api/leagues/sync`; gets `/leagues`; registers onboardable Leagues, and syncs allowed League seasons/teams. | One route transaction; commit on success, rollback on failure. No scheduled equivalent found. | Not triggered during this audit. Actual DB has all provider identities populated. |
| Manual League registration | Admin `POST /api/admin/leagues`; fetches a provider League by provider ID, syncs Country and creates local master. | Route commits when `created`; an existing-row country backfill does not explicitly commit. | Not called. |
| Allow-list add | Admin `POST /api/admin/allowed-leagues`; validates local League and adds allow-list row. | Explicit commit and grouped-cache invalidation when newly added. | Not called. Five rows currently exist. |
| Allow-list delete | Admin `DELETE /api/admin/allowed-leagues/{league_id}`. | Route calls service/repository delete+flush but has no explicit `db.commit`; no grouped-cache invalidation. | Not called; the current five allow-list rows were read only. |
| Identity recovery | Worker every 15 minutes (`app/services/scheduler.py:576-583`); reads due recovery candidates; may request `/leagues?name=...` and update provider identity. | Per-candidate recovery and retry state; bounded retry logic in `app/services/league_identity_recovery_service.py:84-208`. | Job executed at `2026-12-04 16:57:16` UTC; `selected=0`, `resolved=0`, `retryable=0`, `failed=0`. |
| Daily/live/repair fixture sync | Worker schedules live sync every 60 seconds, daily fixture sync at 00:01 Myanmar time, and daily repair at 02:00 Myanmar time (`app/services/scheduler.py:560-601,1190-1260`). These use fixture provider requests and Match upserts. | Existing locks/commit paths; fixture processing has per-fixture savepoints. | Live sync and finalization jobs were observed executing. Daily fixture and repair jobs were not seen in the captured interval. |
| Standings refresh | Worker every 6 hours (`app/services/scheduler.py:604-610`); selects allowed `(League, season)` pairs (`:1682-1702`) and syncs standings. | Per-pair resource lock and transaction/commit (`:1702-1745`). | Registered in source; no execution observed in captured worker logs. |
| Fixture season maintenance | Runs within fixture processing; calls `LeagueSeasonSyncService.upsert_season`. | Uses the caller's fixture transaction. | Code verified; not triggered by this audit. |

The worker starts its scheduler through `worker.py:6-30` and root `scheduler_service.py`; registrations and intervals are in `app/services/scheduler.py:554-673`. The worker's `SCHEDULER_STARTED` log at `2026-12-04 16:42:16` listed `recover_league_identities`, `sync_daily_fixtures`, `refresh_standings`, and other jobs. The identity recovery job demonstrably ran 15 minutes later. Other observed job activity is not evidence that every registered job ran.

### Fixture-to-League interaction

**CODE VERIFIED:** `FixtureSyncService._upsert_leagues_from_fixtures` explicitly says it is resolution-only and has no League Master creation authority (`app/services/fixture_sync_service.py:1133-1148`). It resolves provider League IDs to existing local records and skips unresolved ones. Parsed fixtures copy League name/logo/country/season into Match fields (`:164-203`); Match writes therefore create/update a fixture-owned League snapshot and do not update the `leagues` master row.

For a fixture with a season, fixture sync calls `LeagueSeasonSyncService.upsert_season` with League ID, season, and provider but omits season provider ID, date bounds, and `current` (`fixture_sync_service.py:587-592`). The current repository's conflict update unconditionally replaces `provider_id`, `start_date`, and `end_date` with the incoming values, even when null (`app/repositories/league_season_repository.py:34-54`). Thus fixture sync **can overwrite LeagueSeason provider/date metadata with null**; it does not overwrite the League master row.

The live DB contains null provider season IDs for all 70 rows, but dates are present for all 70. This proves the current null state, not that fixture sync caused it. No data provenance or historic before/after snapshot was available.

## 8. API and frontend data flow

Router registration is in `app/main.py:103-114`. The backend workspace does not contain the Flutter frontend, so downstream interpretation is unknown.

| Method and URL | Router/service path | Response and behavior |
|---|---|---|
| `GET /api/leagues/grouped` | `app/api/leagues.py:37-56` → allow-list IDs + League repository + `LeagueGroupingService`. | No pagination. Returns allowed Leagues grouped for selector UI; cached in Redis on miss. A live GET returned one `featured` group containing all five allowed Leagues. |
| `GET /api/leagues/{league_id}` | `app/api/leagues.py:58-104` → cache/allowed check → League repository. | Returns `LeagueSchema` from the local master. On an allowed-ID/missing-row fallback, it can request provider data and commit; this audit requested an existing row only. |
| `GET /api/leagues/{league_id}/standing/{season}` | `app/api/leagues.py:80-105` → allow-list check → `get_cached_standings`. | Returns standings list or 404. Not invoked because cache-miss behavior was not treated as guaranteed read-only. |
| `GET /api/leagues/{league_id}/topscorers/{season}` | `app/api/leagues.py:22-35` → League service/provider. | `TopScorersResponse`; may call provider on a cache miss. Not invoked. |
| `POST /api/leagues/sync` | `app/api/leagues.py:108-128`. | Admin sync; mutation. Not invoked. |
| `POST /api/leagues/sync/standings/{league_id}?season=...` | `app/api/leagues.py:131-158`. | Admin sync; mutation. Not invoked. |
| `POST /api/admin/leagues` | `app/api/admin_leagues.py:30-93`. | Admin registration; mutation. Not invoked. |
| `GET /api/admin/allowed-leagues` | `app/api/admin_leagues.py:96-100`. | Admin list; auth required. Not invoked. |
| `POST/DELETE /api/admin/allowed-leagues[/{league_id}]` | `app/api/admin_leagues.py:103-163`. | Admin allow-list mutation. Not invoked. |
| `PATCH /api/admin/leagues/{league_id}` | `app/api/admin_leagues.py:166-208`. | Admin featured/order update. Not invoked. |
| `GET /api/matches/?league_id=...&limit=...` | Match router/repository; response model includes Match and League snapshot fields. | Read-only GET sample captured below. |

There is no public Country list/detail endpoint or endpoint on the League router that returns all LeagueSeason records. Standings/scorer operations accept a season separately.

Schema-derived, not live-captured: `TopScorersResponse` is `{league_id, season, players[]}`; scorer items include nullable player/team IDs and names, goals, assists, appearances, and photo (`app/schemas/league.py:61-78`). `StandingResponse` is a list of `{id, league_id, season, position, team_id, team_name, team_logo, group_name, form, description, points, played, won, drawn, lost, goals_for, goals_against, goal_difference, created_at, updated_at}` (`app/schemas/standing.py:6-41`). Cache-miss behavior for those routes was not exercised. Match list accepts `skip` and `limit` (default 100, maximum 500) and optional status/League filters (`app/api/matches.py:216-238`; `app/repositories/match_repository.py:186-197`); the repository query does not specify a stable ordering.

### Actual public GET response evidence

The following safe GETs were performed against the running API. The grouped and detail routes may populate Redis cache; no sync or admin endpoint was used.

`GET /api/leagues/grouped` returned **one group**, of type `featured`, titled `Featured Leagues`, containing these five records. Each record contained `league_id`, `name`, `country`, `country_code`, `logo`, legacy `season`, `is_featured`, and `display_order`.

| Local ID | Name | Country | Country code | API `season` | Featured | Order |
|---:|---|---|---|---|---|---:|
| 1421 | J2 League | Japan | JP | `null` | true | 2 |
| 1689 | UEFA Nations League | World | `null` | `null` | true | 5 |
| 1293 | Premier League | England | GB-ENG | `null` | true | 6 |
| 1295 | Serie A | Italy | IT | `null` | true | 14 |
| 1338 | Persha Liga | Ukraine | UA | `null` | true | 999 |

`GET /api/leagues/1293` returned:

```json
{
  "league_id": 1293,
  "name": "Premier League",
  "country": "England",
  "country_code": "GB-ENG",
  "logo": "https://media.api-sports.io/football/leagues/39.png",
  "season": null,
  "is_featured": true,
  "display_order": 6,
  "created_at": "2026-09-24T06:56:02.220981Z",
  "updated_at": "2026-09-24T18:49:24.147091Z"
}
```

This live response directly demonstrates that the API serializes the legacy `leagues.season` field, which is null in all 1,254 current rows. PostgreSQL separately holds Premier League's `league_seasons` row `season='2026', current=true`.

`GET /api/matches/?league_id=1293&limit=1` returned this Match object:

```json
{
  "match_id": 2071,
  "has_events": false,
  "has_stats": false,
  "has_lineups": false,
  "has_odds": false,
  "has_h2h": false,
  "has_standings": false,
  "has_predictions": false,
  "has_rankings": false,
  "has_news": false,
  "has_highlights": false,
  "has_comments": false,
  "is_knockout": false,
  "has_bracket": false,
  "league_id": 1293,
  "season": 2025,
  "league_name": "Premier League",
  "league_logo": "https://media.api-sports.io/football/leagues/39.png",
  "country_name": "England",
  "country_logo": "https://media.api-sports.io/flags/gb-eng.svg",
  "match_time": "2025-08-15T19:00:00Z",
  "status": "FT",
  "elapsed": 90,
  "home_team": "Liverpool",
  "home_team_id": 148,
  "home_team_logo": "https://media.api-sports.io/football/teams/40.png",
  "away_team": "Bournemouth",
  "away_team_id": 144,
  "away_team_logo": "https://media.api-sports.io/football/teams/35.png",
  "home_score": 4,
  "away_score": 2,
  "venue_name": "Anfield",
  "venue_city": "Liverpool",
  "created_at": "2026-10-06T05:59:20.512538Z",
  "updated_at": null
}
```

This confirms that Match responses expose fixture-season and copied League metadata separately from the League selector response.

No GET request was made for standings or top scorers because those code paths can involve provider/cache-miss work and were not necessary to verify the public League response contract. Their exact schema-derived shapes are source evidence, not captured runtime samples.

## 9. Cross-module dependencies

| Module | League-related reads | Writes and ownership |
|---|---|---|
| League import/service | Provider identity, allow-list, Country, League, existing seasons (`services/league_sync_service.py:118-341`). | Owns League registration and most League synchronization. Existing-row upsert updates country relationship, not descriptive master fields. |
| Country sync | Country name/code/flag and League country payload (`services/country_sync_service.py:24-140`). | Owns Country rows; League stores both FK and legacy name/code copies. |
| LeagueSeason sync | League ID/season/provider payload (`services/league_season_sync_service.py:42-165`). | Owns season rows during full import; fixture sync shares its upsert path. |
| Fixture/Match | Resolves provider League identity and allow-list; parses provider fixture League fields (`fixture_sync_service.py:1133-1148,164-203`). | Writes Match League/season/name/logo/country snapshot; can create/update LeagueSeason rows (`:587-592`). Does not create/update League master. Also updates Team current League/season scalar context (`:784-800`). |
| Team | Country and current League/season values (`models/team.py:18-25`). | Owns Team records; `current_league_id` is an unconstrained integer, not a League FK. |
| Standings | Allowed LeagueSeason pairs (`scheduler.py:1682-1702`); Team and LeagueSeason identities. | Writes standings scoped to `league_season_id` (`models/standing.py:8-41`); no direct League-master writes. |
| Odds | Match identity. | Writes Odds linked to Match (`models/odds.py:18-39`); no direct League FK. |
| Allowed League | League existence/provider/country validation and allowed IDs (`services/allowed_league_service.py:18-58`). | Admin service adds/removes allow-list membership. Database lacks FK from allow-list to League. |
| Admin panel/API | League visibility, registration, allowed list. | Explicit API updates registration, allow-list and featured/order. SQLAdmin has no League/Country model view (`app/admin.py`). |
| Scheduler/worker | Recovery candidates and allowed LeagueSeason pairs. | Recovers provider identity, runs fixture and standings work; no scheduled full League-master refresh. |

## 10. Code-versus-database findings

| Finding | Status | Evidence and interpretation |
|---|---|---|
| Provider IDs are unique per provider | **BOTH VERIFIED** | Model unique constraint and actual unique index exist; live duplicate `(provider, provider_id)` groups = 0. |
| League-country links are valid | **BOTH VERIFIED** | Model and DB FK exist; all 1,254 Leagues have a valid `country_id`; zero broken references. |
| Season relation and natural key | **BOTH VERIFIED** | Model and live DB have League FK and unique `(league_id, season)`; 70 rows are linked to five Leagues. |
| Single-current-season invariant | **CODE/DB VERIFIED; invariant absent** | Neither model nor DB has a partial unique constraint or demotion logic. Current DB happens to have exactly one true row for each of five season-bearing Leagues and zero multiples. |
| Allowed League referential integrity | **BOTH VERIFIED; no FK** | Source model and actual DB have no FK; current five allow-list IDs all resolve to Leagues. |
| Team current-League integrity | **BOTH VERIFIED; no FK** | Source model and actual DB use scalar `current_league_id`; all current values that were checked resolve. |
| Match provider-fixture index | **MISMATCH** | ORM declares standalone provider fixture index; DB does not have it. Composite unique provider/fixture index exists. |
| Extra sequence defaults | **MISMATCH** | Actual DB has defaults on `matches.provider_fixture_id` and `allowed_leagues.league_id` absent from model declarations. |
| Season synchronization scope | **BOTH VERIFIED** | Code gates season sync on allow-list; DB seasons belong exactly to the five allow-listed Leagues. |
| Public League season field | **BOTH VERIFIED** | All legacy `leagues.season` values are null; actual grouped/detail GET responses return null; current canonical season is 2026 in `league_seasons`. |
| Season provider IDs | **DATABASE VERIFIED; cause UNKNOWN** | All 70 are null despite service supporting optional provider season IDs. Existing data alone cannot prove whether provider payload omitted IDs or a write path cleared them. |
| Table migration level | **DATABASE VERIFIED** | Live `alembic_version` is `20261202_squad_auto_sync`; this establishes DB version, not equality to every local source migration file. |

## 11. Verified issues and operational risks

Severity reflects potential impact and evidence confidence. Where expected behavior is not established by source/API contract, that is stated rather than assumed.

### FOVER-LEAGUE-01 — Current-season exclusivity is not enforced

- **Severity:** MEDIUM; **Status:** CODE VERIFIED, database state currently clean.
- **Affected component:** `LeagueSeasonSyncService` and LeagueSeason schema.
- **Evidence:** `app/services/league_season_sync_service.py:42-92` validates current flags only in one provider payload; `app/models/league_season.py:9-23` and live DB constraints have no one-current-per-League constraint. Live query found five true rows across five Leagues and no multiple-current League.
- **Actual behavior:** A previously current row omitted from a later payload can remain true while a new season is marked true.
- **Impact:** Future current-season reads may be ambiguous.
- **Root cause:** No cross-row demotion logic or database invariant.
- **Evidence gap:** No current duplicate exists now; no sync was triggered to test this path.

### FOVER-LEAGUE-02 — Fixture upsert can replace season metadata with null

- **Severity:** MEDIUM; **Status:** CODE VERIFIED risk; live effect UNKNOWN.
- **Affected component:** Fixture sync ↔ LeagueSeason repository.
- **Evidence:** Fixture sync passes only League ID, season and provider (`app/services/fixture_sync_service.py:587-592`). Repository conflict update writes provider ID/start/end from incoming data (`app/repositories/league_season_repository.py:34-54`), where omitted values are null.
- **Actual behavior:** A fixture upsert for an existing season can clear provider season ID and date bounds previously imported by the League sync.
- **Impact:** Season metadata can depend on which sync runs last.
- **Live evidence:** All 70 provider IDs are null, but dates are present for all; this does not prove fixture sync caused the null IDs.
- **Evidence gap:** No historic row snapshots or mutation audit trail.

### FOVER-LEAGUE-03 — Existing League descriptive metadata is not refreshed

- **Severity:** MEDIUM; **Status:** CODE VERIFIED; actual provider drift UNKNOWN.
- **Affected component:** Full League sync.
- **Evidence:** Existing `_upsert_league` updates Country relationship and queues cache invalidation but does not assign name/logo/type/national/legacy season/country strings (`app/services/league_sync_service.py:174-212`). Those fields are copied on create (`:145-171`).
- **Actual behavior:** Provider changes to an existing League's descriptive fields are not written by the recurring manual full import.
- **Impact:** The League master and public response can become stale.
- **Evidence gap:** No comparison with current provider payload was made; this audit did not call provider sync.

### FOVER-LEAGUE-04 — Public League responses omit canonical current season

- **Severity:** MEDIUM as a consumer-compatibility risk; **Status:** BOTH VERIFIED; expected response requirement UNKNOWN.
- **Affected component:** League list/detail API and frontend data contract.
- **Evidence:** `LeagueSchema` serializes legacy `League.season` (`app/schemas/league.py:6-14,47-53`); all 1,254 legacy values are null. Live `GET /api/leagues/grouped` and `/api/leagues/1293` both returned `season: null`, while the database has current LeagueSeason 2026 for all five allowed Leagues.
- **Actual behavior:** The League selector/detail does not expose the database's current LeagueSeason.
- **Impact:** A client relying on that field does not receive current season through these routes.
- **Evidence gap:** Flutter source and its expectations are outside this repository.

### FOVER-LEAGUE-05 — Allowed-League DELETE lacks explicit transaction commit

- **Severity:** MEDIUM; **Status:** CODE VERIFIED; live request behavior not invoked.
- **Affected component:** Admin allow-list API.
- **Evidence:** `app/api/admin_leagues.py:154-163` invokes removal and returns success without `db.commit`; service/repository delete and flush are in `app/services/allowed_league_service.py:49-58` and `app/repositories/allowed_league_repository.py:43-46`. `get_db` yields/closes the session without a commit (`app/db/__init__.py:84-90`).
- **Actual behavior:** The route may report successful deletion while the transaction is later rolled back on session close; it also does not invalidate grouped-League cache.
- **Impact:** Admin-visible allow-list state may not persist and clients may see stale grouping.
- **Evidence gap:** Mutation route was intentionally not called, and no DB record was changed to test it.

### FOVER-LEAGUE-06 — Standalone Match provider-fixture index missing in live schema

- **Severity:** LOW; **Status:** MISMATCH verified.
- **Affected component:** Match lookups and DB schema.
- **Evidence:** `app/models/match.py:17-20` declares `provider_fixture_id` with `index=True`; actual DB index catalog has no standalone index, although unique `(provider, provider_fixture_id)` exists.
- **Actual behavior:** Queries by fixture ID alone may not use the composite unique index efficiently; two-column identity lookups remain indexed.
- **Evidence gap:** No production query plan or workload metrics were available, so performance impact is not established.

### FOVER-LEAGUE-07 — Country metadata has null values

- **Severity:** LOW; **Status:** DATABASE VERIFIED; defect status UNKNOWN.
- **Affected component:** Country master and League display data.
- **Evidence:** Fifty of 171 Country rows have null code and 50 have null flag. The 181 League rows with missing `country_code` all belong to World.
- **Actual behavior:** Some Country/League API payloads omit country code/flag.
- **Impact:** Consumers cannot rely on these optional attributes always being present.
- **Expected behavior:** No completeness requirement for code/flag was found.
- **Code risk:** Country upsert accepts absent code/flag as null and updates existing values unconditionally (`app/services/country_sync_service.py:24-82`; `app/repositories/country_repository.py:51-69`). This could clear metadata on a later incomplete provider payload, but the live data does not establish that it has happened.

### FOVER-LEAGUE-08 — Large unselected League set has no seasons

- **Severity:** INFO; **Status:** BOTH VERIFIED; not classified as defect.
- **Affected component:** Full import and LeagueSeason data.
- **Evidence:** 1,249 of 1,254 Leagues have no seasons; all five allowed Leagues have seasons. Source gates season import by allow-list (`app/services/league_sync_service.py:285-340`).
- **Actual behavior:** The database retains many registered League masters without season history.
- **Impact:** Consumers must not infer that every registered League has season rows.
- **Expected behavior:** The source explicitly narrows season sync to allowed Leagues, so the current state aligns with implementation.

### FOVER-LEAGUE-09 — Repeated display names are not duplicate identities

- **Severity:** INFO; **Status:** DATABASE VERIFIED.
- **Affected component:** League naming and UI grouping.
- **Evidence:** There are 56 repeated normalized-name groups, while duplicate provider identity groups are zero and `(provider, provider_id)` is unique.
- **Actual behavior:** Similar competition names occur as distinct League identities, often across countries.
- **Impact:** Name-only matching is ambiguous without country/provider identity.
- **Evidence gap:** No duplicate local identity was detected.

## 12. Performance and reliability observations

- The full League provider call is unfiltered and has no application pagination loop (`app/providers/league_provider.py:21-22`).
- Full import performs per-League identity/allow-list/country work and sequential team discovery for eligible Leagues (`app/services/league_sync_service.py:258-341`). In particular, it reloads allowed IDs inside the provider-League loop. The route holds one transaction through the service call (`app/api/leagues.py:113-128`).
- LeagueSeason sync loads existing seasons and performs per-row upserts (`app/services/league_season_sync_service.py:94-140`).
- The grouped-League API has no pagination and returns every allowed League. Actual size is five rows today.
- The League public read path uses Redis caching; service write paths perform cache invalidation after commit. The admin DELETE path does not invalidate the grouped cache.
- Worker jobs are registered with `max_instances=1` per job in the local scheduler; that setting alone does not establish cross-container mutual exclusion if multiple worker replicas exist. Current inspected Compose configuration has one worker container.
- Worker identity recovery was observed with zero work. Daily fixture and standings job execution were not demonstrated in the captured window; scheduler registration is not equivalent to execution.
- No query-plan, lock-wait, database-size, provider rate-limit, or multi-worker deployment metrics were collected. Long-term scaling cannot be established from a single snapshot.

## 13. Operational workflow diagram

```mermaid
flowchart TD
  Provider[API-Football]
  LP[LeagueProvider]
  Full[Admin POST /api/leagues/sync]
  LS[LeagueSyncService]
  Validate[Provider payload validation]
  Country[CountrySyncService and CountryRepository]
  LeagueRepo[LeagueRepository and leagues]
  Allow[allowed_leagues filter]
  Seasons[LeagueSeasonSyncService and repository]
  Teams[Team discovery/sync]
  DB[(Docker PostgreSQL: fover_db)]

  Full --> LS --> LP --> Provider --> Validate
  Validate --> Country --> DB
  Validate --> LeagueRepo --> DB
  Validate --> Allow
  Allow --> Seasons --> DB
  Allow --> Teams --> DB

  Worker[worker.py / scheduler]
  Recovery[15-min identity recovery]
  Fixture[Daily/live FixtureSync]
  Standings[6-hour allowed-season standings refresh]
  Worker --> Recovery --> LP
  Recovery --> DB
  Worker --> Fixture
  Fixture --> FixtureProvider[API-Football fixtures]
  Fixture --> DB
  Worker --> Standings
  Standings --> Provider
  Standings --> DB
  Fixture -. resolves existing provider identity only .-> LeagueRepo
  Fixture --> MatchSnapshot[Match league/season snapshots]
  Fixture --> Seasons

  DB --> Read[League, Match and Standing read services]
  Read --> Router[FastAPI routers]
  Router --> Schema[Response schemas]
  Schema --> Flutter[Flutter frontend outside this repository]

  Admin[Admin registration and allow-list APIs]
  Admin --> LP
  Admin --> Country
  Admin --> LeagueRepo
  Admin --> Allow
```

The `FixtureSync → LeagueRepo` edge is resolution-only: it does not create/update the League master. Fixture sync may write Match snapshots and LeagueSeason rows. No scheduled full League-master import is shown because none is registered in the inspected scheduler.

## 14. Unknowns and evidence gaps

1. Whether current local LeagueSeason sync/repository edits are deployed in all environments.
2. Whether fixture sync has historically cleared season provider IDs; no audit trail/snapshots were queried.
3. Whether a newer provider payload would change any League descriptive fields; no provider sync was called.
4. Whether users expect League selector/detail responses to expose canonical `LeagueSeason.current`.
5. Whether the Flutter client depends on legacy `season`, uses Match snapshots, or expects provider IDs.
6. Whether standings refresh or daily fixture sync ran outside the captured worker log window.
7. Query plans, index utilization, DB size/growth, concurrency under multiple workers, lock waits, and actual provider latency/rate-limit frequency.
8. Whether the current local source tree corresponds to the code running in every deployment; the live migration marker is known, but a running API image/source hash was not compared.
9. Whether Country code/flag nulls are acceptable provider data or unwanted incompleteness.

## 15. Final audit verdict and explicit answers

1. **How does a League enter Fover?** Through admin registration of one provider ID or the admin full import from API-Football `/leagues`. The full import registers onboardable provider rows before allow-list filtering.
2. **How is a League identified and stored?** Local PK `leagues.league_id`; external identity `(provider, provider_id)`. Live Premier League maps local 1293 to provider 39. The unique constraint exists and no duplicate identity was found.
3. **How are Countries connected to Leagues?** Country records are normalized/upserted by name; `leagues.country_id` references `countries.country_id`. The database FK exists and all current League country links are valid. Legacy country name/code are also stored on League.
4. **How are League Seasons created and maintained?** Full sync copies seasons from `/leagues` for allow-listed Leagues; fixture sync can upsert a season based on fixture year. `(league_id, season)` is unique. Old seasons are retained. Current flags come from provider values, not date calculation.
5. **How is the current season determined?** Provider `current` boolean populates `league_seasons.current`; no DB uniqueness or cross-row demotion guarantees one current season. Current DB has one 2026 row per season-bearing League.
6. **Which processes can update League records?** Full League import, manual registration/recovery, and admin visibility updates. Fixture sync resolves League identity but does not write the League master; it writes Match snapshots, LeagueSeason rows, and Team context.
7. **Can Fixture Sync overwrite League Master data?** It does not update the `leagues` master according to its resolution-only path. It can overwrite LeagueSeason provider ID/date metadata with null through its abbreviated upsert and refreshes Match-owned League snapshots.
8. **Which background jobs maintain League data?** Identity recovery is scheduled every 15 minutes and was observed running with zero candidates. Standings refresh every six hours consumes allowed LeagueSeason pairs. Fixture jobs can maintain Match/season/context data. There is no scheduled full League-master refresh.
9. **What exact information does the API return?** Live grouped/detail League APIs return local ID, name, country/code, logo, legacy season, featured/order, and detail timestamps. All five grouped rows had `season:null`; the canonical 2026 season is not included. Match GETs return separate fixture season and snapshot fields. No live standings/scorer GET was attempted.
10. **Does the actual Docker DB match source expectations?** Mostly. Core PK/FK/unique constraints match. Mismatches: missing standalone Match provider-fixture index and extra sequence defaults on Match provider fixture ID and allowed League ID. The DB is at migration marker `20261202_squad_auto_sync`.
11. **Are there existing data integrity problems?** No duplicate provider identities, invalid League countries, orphans among audited links, or multiple-current LeagueSeason rows were found. There are 1,249 Leagues without seasons, consistent with allow-list gating; 50 Countries lack codes and 50 lack flags; all League legacy seasons are null. The latter is an API-data limitation, not proven corruption.
12. **Is the current League architecture reliable and scalable?** It has working identity constraints, canonical LeagueSeason records, and a live worker, and the audited DB relationships are currently clean. Reliability risks remain around unenforced current-season exclusivity, fixture metadata overwrite, stale League master metadata, allow-list DELETE transaction behavior, and the index mismatch. Current row volumes are modest; available evidence is insufficient to certify long-term scale.

**Conclusion:** The League system is operational in the inspected Docker environment, and current database relationships/identity data passed the targeted read-only integrity checks. The strongest verified runtime inconsistency is that the public League API reports no season while the canonical season table has 2026 current rows. The most significant unproven integrity risks are the current-season invariant and FixtureSync's ability to clear season metadata. Those should remain classified as risks until demonstrated on actual affected rows or under a controlled non-production execution.
