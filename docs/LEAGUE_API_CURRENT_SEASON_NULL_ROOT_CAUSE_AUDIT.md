# Fover — League API Current Season Null Root Cause Audit

**Audit date:** 2026-12-04<br>
**Runtime request window:** 2026-12-04 23:48:52–23:50:43 Myanmar time (UTC+06:30)<br>
**Verdict:** **ROOT CAUSE CONFIRMED**

## 1. Executive summary

The public League API returns `"season": null` because its League list and detail paths read and serialize the legacy `leagues.season` column. That column is null for all 1,254 League records. The API repository queries only `leagues`; it neither joins nor selects `league_seasons`. The response schema's `season` field is mapped directly from the ORM `League.season` attribute.

The actual PostgreSQL database has a separate, valid current-season record for every allowed League: `league_seasons.current = TRUE`, `season = '2026'`. A read-only join returned the expected current record for each of the five allowed League IDs. The public responses for all five IDs nevertheless returned null.

The result is not caused by a broken season FK, missing current rows, a Pydantic conversion failure, or a required ORM relationship failing to lazy-load. The response code never reads the relationship. Cache behavior can replay the same null value, but it does not explain the underlying result: four detail GETs were cache misses, logged as fetched from DB, and still returned null. The running API container's on-disk SHA-256 hashes for the nine relevant files matched the inspected worktree.

**Confirmed root cause:** the API maps the response key `season` to `League.season` (the legacy nullable column) rather than to `LeagueSeason.season` where `current IS TRUE`.

The audit confirms why the API returns null. Whether the public API is contractually required to expose the current LeagueSeason under the existing `season` key is a product/API compatibility decision; no such formal response requirement was found in the repository. No fix was implemented.

## 2. Scope and safety confirmation

This investigation was read-only with respect to source and PostgreSQL:

- No Python source, database record, migration, container, or Compose configuration was modified.
- All database verification used `SELECT` statements only.
- No League Sync, Season Sync, admin mutation, migration, restart, rebuild, or cache clear was performed.
- Public GET routes were called as explicitly permitted. Those routes write response entries to Redis on a cache miss. Four detail GETs missed their cache and populated their normal League detail cache keys; this runtime side effect was not cleared. No PostgreSQL data was changed.
- The attachment `Pasted text #1.txt` was read as an instruction snapshot and was not edited.
- The worktree was already dirty before this audit. Its pre-audit status included modified `app/services/league_season_sync_service.py` and `app/repositories/league_season_repository.py`, along with unrelated changes and untracked files. These pre-existing changes were not made by this audit.

## 3. Docker environment and active database

### Runtime verification

The active Compose project is `fover_backend`; Docker container labels identify `D:\fover_backend\docker-compose.yml` as the Compose file. `fover_api`, `fover_worker`, and `fover_postgres` were running; API and worker were healthy and PostgreSQL was healthy. The API is published on host port 8000, while PostgreSQL is container-network-only. Compose config defines four Uvicorn workers (`docker-compose.yml:8-38`) and the worker process (`:40-53`).

The API container's effective `DATABASE_URL` components were parsed without printing or recording its password:

| Component | API container value |
|---|---|
| Scheme | `postgresql` |
| Host | `postgres` |
| Port | `5432` |
| Database | `fover_db` |
| User | `user` |

A direct connection inside `fover_postgres` returned `current_database() = fover_db`, `current_user = user`, and PostgreSQL 15.19. The live Alembic marker is `20261202_squad_auto_sync`. This establishes that the SELECT evidence below comes from the same host/database/user target configured for the running API.

### Runtime code identity

The SHA-256 hashes of the files below, read from the running `fover_api` container at `/usr/src/app` and from the current worktree, matched exactly:

- `app/api/leagues.py`
- `app/schemas/league.py`
- `app/repositories/league_repository.py`
- `app/models/league.py`
- `app/models/league_season.py`
- `app/services/league_grouping_service.py`
- `app/services/league_season_sync_service.py`
- `app/repositories/league_season_repository.py`
- `app/cache.py`

This rules out an on-disk source-image mismatch for the files in the response/season path. It cannot independently inspect Python objects already loaded into process memory, but the inspected API container has no source bind mount and was running the matching image files.

## 4. Actual PostgreSQL evidence

### All five allowed League masters and current rows

The following read-only query joined `allowed_leagues` to `leagues` and left-joined the current `league_seasons` row:

```sql
SELECT l.league_id, l.name, l.provider, l.provider_id,
       l.season AS legacy_season,
       ls.season AS db_current_season, ls.current,
       ls.provider AS season_provider, ls.provider_id AS season_provider_id,
       ls.start_date, ls.end_date
FROM allowed_leagues a
JOIN leagues l ON l.league_id = a.league_id
LEFT JOIN league_seasons ls
  ON ls.league_id = l.league_id AND ls.current IS TRUE
ORDER BY l.league_id;
```

| Local League ID | Name | League provider / ID | Legacy `leagues.season` | Current season row | Current | Season provider / ID | Start (UTC) | End (UTC) |
|---:|---|---|---|---|---|---|---|---|
| 1293 | Premier League | `api-football` / `39` | `NULL` | `2026` | true | `api-football` / `NULL` | 2026-08-21 | 2027-05-30 |
| 1295 | Serie A | `api-football` / `135` | `NULL` | `2026` | true | `api-football` / `NULL` | 2026-08-22 | 2027-05-30 |
| 1338 | Persha Liga | `api-football` / `334` | `NULL` | `2026` | true | `api-football` / `NULL` | 2026-07-24 | 2027-06-03 |
| 1421 | J2 League | `api-football` / `99` | `NULL` | `2026` | true | `api-football` / `NULL` | 2026-08-08 | 2027-05-23 |
| 1689 | UEFA Nations League | `api-football` / `5` | `NULL` | `2026` | true | `api-football` / `NULL` | 2026-09-24 | 2027-03-30 |

All five LeagueSeason rows use provider `api-football`; all five `league_seasons.provider_id` values are SQL `NULL`. Therefore provider names match, but season-level provider IDs cannot be compared to the non-null League provider IDs. No non-null conflicting season provider ID was found.

### All LeagueSeason records for the five allowed Leagues

This is the complete season inventory returned by the direct SELECT. Every row has `provider='api-football'` and `provider_id=NULL`; the table shows every season year, current flag, and date range. Dates are UTC.

| League ID | Season | Current | Start date | End date |
|---:|---:|:---:|---|---|
| 1293 | 2010 | false | 2010-08-14 | 2011-05-22 |
| 1293 | 2011 | false | 2011-08-13 | 2012-05-13 |
| 1293 | 2012 | false | 2012-08-18 | 2013-05-19 |
| 1293 | 2013 | false | 2013-08-17 | 2014-05-11 |
| 1293 | 2014 | false | 2014-08-16 | 2015-05-24 |
| 1293 | 2015 | false | 2015-08-08 | 2016-05-17 |
| 1293 | 2016 | false | 2016-08-13 | 2017-05-21 |
| 1293 | 2017 | false | 2017-08-11 | 2018-05-13 |
| 1293 | 2018 | false | 2018-08-10 | 2019-05-12 |
| 1293 | 2019 | false | 2019-08-09 | 2020-07-26 |
| 1293 | 2020 | false | 2020-09-12 | 2021-05-23 |
| 1293 | 2021 | false | 2021-08-13 | 2022-05-22 |
| 1293 | 2022 | false | 2022-08-05 | 2023-05-28 |
| 1293 | 2023 | false | 2023-08-11 | 2024-05-19 |
| 1293 | 2024 | false | 2024-08-16 | 2025-05-25 |
| 1293 | 2025 | false | 2025-08-15 | 2026-05-24 |
| 1293 | 2026 | true | 2026-08-21 | 2027-05-30 |
| 1295 | 2010 | false | 2010-08-28 | 2011-05-22 |
| 1295 | 2011 | false | 2011-09-09 | 2012-05-13 |
| 1295 | 2012 | false | 2012-08-25 | 2013-05-19 |
| 1295 | 2013 | false | 2013-08-24 | 2014-05-18 |
| 1295 | 2014 | false | 2014-08-30 | 2015-05-31 |
| 1295 | 2015 | false | 2015-08-22 | 2016-05-15 |
| 1295 | 2016 | false | 2016-08-20 | 2017-05-28 |
| 1295 | 2017 | false | 2017-08-19 | 2018-05-20 |
| 1295 | 2018 | false | 2018-08-18 | 2019-05-26 |
| 1295 | 2019 | false | 2019-08-24 | 2020-08-02 |
| 1295 | 2020 | false | 2020-09-19 | 2021-05-23 |
| 1295 | 2021 | false | 2021-08-21 | 2022-05-22 |
| 1295 | 2022 | false | 2022-08-13 | 2023-06-11 |
| 1295 | 2023 | false | 2023-08-19 | 2024-05-26 |
| 1295 | 2024 | false | 2024-08-17 | 2025-05-25 |
| 1295 | 2025 | false | 2025-08-23 | 2026-05-24 |
| 1295 | 2026 | true | 2026-08-22 | 2027-05-30 |
| 1338 | 2011 | false | 2011-07-16 | 2012-05-30 |
| 1338 | 2012 | false | 2012-07-13 | 2013-06-08 |
| 1338 | 2013 | false | 2013-07-14 | 2014-05-31 |
| 1338 | 2014 | false | 2014-07-26 | 2015-06-03 |
| 1338 | 2015 | false | 2015-07-26 | 2016-06-01 |
| 1338 | 2016 | false | 2016-07-24 | 2017-06-02 |
| 1338 | 2017 | false | 2017-07-14 | 2018-05-19 |
| 1338 | 2018 | false | 2018-07-20 | 2019-05-26 |
| 1338 | 2019 | false | 2019-07-27 | 2020-08-20 |
| 1338 | 2020 | false | 2020-09-05 | 2021-06-12 |
| 1338 | 2021 | false | 2021-07-24 | 2022-05-21 |
| 1338 | 2022 | false | 2022-08-27 | 2023-06-09 |
| 1338 | 2023 | false | 2023-07-27 | 2024-06-08 |
| 1338 | 2024 | false | 2024-08-07 | 2025-06-12 |
| 1338 | 2025 | false | 2025-08-01 | 2026-06-10 |
| 1338 | 2026 | true | 2026-07-24 | 2027-06-03 |
| 1421 | 2012 | false | 2012-03-04 | 2012-11-23 |
| 1421 | 2013 | false | 2013-03-03 | 2013-12-08 |
| 1421 | 2014 | false | 2014-03-02 | 2014-12-07 |
| 1421 | 2015 | false | 2015-03-08 | 2015-12-06 |
| 1421 | 2016 | false | 2016-02-28 | 2016-12-04 |
| 1421 | 2017 | false | 2017-02-26 | 2017-12-03 |
| 1421 | 2018 | false | 2018-02-25 | 2018-12-02 |
| 1421 | 2019 | false | 2019-02-24 | 2019-12-08 |
| 1421 | 2020 | false | 2020-02-23 | 2020-12-19 |
| 1421 | 2021 | false | 2021-02-27 | 2021-12-05 |
| 1421 | 2022 | false | 2022-02-19 | 2022-11-06 |
| 1421 | 2023 | false | 2023-02-18 | 2023-12-02 |
| 1421 | 2024 | false | 2024-02-24 | 2024-12-07 |
| 1421 | 2025 | false | 2025-02-15 | 2025-12-14 |
| 1421 | 2026 | true | 2026-08-08 | 2027-05-23 |
| 1689 | 2018 | false | 2018-09-06 | 2019-06-09 |
| 1689 | 2020 | false | 2020-09-03 | 2022-03-28 |
| 1689 | 2022 | false | 2022-06-01 | 2024-03-24 |
| 1689 | 2024 | false | 2024-09-05 | 2026-03-31 |
| 1689 | 2026 | true | 2026-09-24 | 2027-03-30 |

### Integrity checks

| Check | Result |
|---|---:|
| Allowed League records | 5 |
| Allowed Leagues with at least one season | 5 |
| Leagues with exactly one `current=true` row | 5 |
| Allowed Leagues with a null `current` row | 0 |
| Duplicate `(league_id, season)` groups | 0 |
| Invalid LeagueSeason parent references | 0 |
| Non-null season provider IDs | 0 |
| Season provider names differing from parent League provider | 0 |

Season counts are **17** for Premier League, **17** for Serie A, **16** for Persha Liga, **15** for J2 League, and **5** for UEFA Nations League (70 total). This fresh per-League query corrects the season-count summary in the earlier Docker audit report.

The live SQL directly demonstrates that a query joining the current season returns `2026` for each parent League. The parent FK is valid, season strings are year values, no duplicates exist, and each allowed League has exactly one current row.

Integrity-check SQL used:

```sql
-- Exact one-current and NULL-current counts for each allowed League
SELECT a.league_id,
       COUNT(ls.id) AS season_count,
       COUNT(ls.id) FILTER (WHERE ls.current IS TRUE) AS current_count,
       COUNT(ls.id) FILTER (WHERE ls.current IS NULL) AS null_current_count,
       COUNT(DISTINCT ls.season) AS distinct_season_count,
       COUNT(ls.id) FILTER (WHERE ls.provider_id IS NOT NULL) AS provider_ids_present
FROM allowed_leagues a
LEFT JOIN league_seasons ls ON ls.league_id = a.league_id
GROUP BY a.league_id
ORDER BY a.league_id;

-- Duplicate season identities
SELECT league_id, season, COUNT(*)
FROM league_seasons
GROUP BY league_id, season
HAVING COUNT(*) > 1;

-- Invalid LeagueSeason parent links
SELECT s.id, s.league_id
FROM league_seasons s
LEFT JOIN leagues l ON l.league_id = s.league_id
WHERE l.league_id IS NULL;

-- Legacy field state
SELECT COUNT(*) AS all_league_legacy_season_null
FROM leagues
WHERE season IS NULL;
```

## 5. Public API endpoint and response evidence

### Endpoints and captured responses

Requests were sent to the running API at base URL `http://localhost:8000`. The public list is `GET http://localhost:8000/api/leagues/grouped`. It returned HTTP **200** at **2026-12-04T23:50:43.6679509+06:30**. The raw response was a one-element JSON array (`type: "featured"`), containing all five allowed Leagues; each item had `"season": null`.

```json
[
  {
    "type": "featured",
    "title": "Featured Leagues",
    "country": null,
    "leagues": [
      {
        "league_id": 1421,
        "name": "J2 League",
        "country": "Japan",
        "country_code": "JP",
        "logo": "https://media.api-sports.io/football/leagues/99.png",
        "season": null,
        "is_featured": true,
        "display_order": 2
      },
      {
        "league_id": 1689,
        "name": "UEFA Nations League",
        "country": "World",
        "country_code": null,
        "logo": "https://media.api-sports.io/football/leagues/5.png",
        "season": null,
        "is_featured": true,
        "display_order": 5
      },
      {
        "league_id": 1293,
        "name": "Premier League",
        "country": "England",
        "country_code": "GB-ENG",
        "logo": "https://media.api-sports.io/football/leagues/39.png",
        "season": null,
        "is_featured": true,
        "display_order": 6
      },
      {
        "league_id": 1295,
        "name": "Serie A",
        "country": "Italy",
        "country_code": "IT",
        "logo": "https://media.api-sports.io/football/leagues/135.png",
        "season": null,
        "is_featured": true,
        "display_order": 14
      },
      {
        "league_id": 1338,
        "name": "Persha Liga",
        "country": "Ukraine",
        "country_code": "UA",
        "logo": "https://media.api-sports.io/football/leagues/334.png",
        "season": null,
        "is_featured": true,
        "display_order": 999
      }
    ]
  }
]
```

Each detail route below returned HTTP **200**. `request_started_at` is the client capture timestamp in Myanmar time; response JSON does not contain a server timestamp.

| URL | Request started | ID/name | Country / code | Logo | API `season` | Featured/order | `created_at` | `updated_at` |
|---|---|---|---|---|---|---|---|---|
| `/api/leagues/1293` | 2026-12-04T23:48:52.3930200+06:30 | 1293 / Premier League | England / GB-ENG | `.../39.png` | `null` | true / 6 | 2026-09-24T06:56:02.220981Z | 2026-09-24T18:49:24.147091Z |
| `/api/leagues/1295` | 2026-12-04T23:48:52.4783096+06:30 | 1295 / Serie A | Italy / IT | `.../135.png` | `null` | true / 14 | 2026-09-24T06:56:02.220981Z | 2026-10-29T14:52:30.625785Z |
| `/api/leagues/1338` | 2026-12-04T23:48:52.4869942+06:30 | 1338 / Persha Liga | Ukraine / UA | `.../334.png` | `null` | true / 999 | 2026-09-24T06:56:02.220981Z | 2026-10-05T13:40:35.344688Z |
| `/api/leagues/1421` | 2026-12-04T23:48:52.4963041+06:30 | 1421 / J2 League | Japan / JP | `.../99.png` | `null` | true / 2 | 2026-09-24T06:56:02.220981Z | 2026-11-15T05:52:46.064905Z |
| `/api/leagues/1689` | 2026-12-04T23:48:52.5023449+06:30 | 1689 / UEFA Nations League | World / `null` | `.../5.png` | `null` | true / 5 | 2026-09-24T06:56:02.220981Z | 2026-09-24T18:51:20.453997Z |

The logo URLs in the table are abbreviated only for readability; the full base is `https://media.api-sports.io/football/leagues/`. Full response shape is defined by `LeagueBase` plus timestamps for detail responses.

The detail responses had the same JSON shape for every League. The preceding table records the exact values for each field and request; for example, the returned nullable `season` key was present and explicitly `null`, not omitted.

### Database/API comparison

| League ID | League | DB current season (`current=true`) | DB legacy season | Detail API season | Result |
|---:|---|---:|---|---|---|
| 1293 | Premier League | 2026 | NULL | NULL | Canonical value omitted; legacy field returned |
| 1295 | Serie A | 2026 | NULL | NULL | Canonical value omitted; legacy field returned |
| 1338 | Persha Liga | 2026 | NULL | NULL | Canonical value omitted; legacy field returned |
| 1421 | J2 League | 2026 | NULL | NULL | Canonical value omitted; legacy field returned |
| 1689 | UEFA Nations League | 2026 | NULL | NULL | Canonical value omitted; legacy field returned |

## 6. Complete API data flow

### `GET /api/leagues/grouped`

1. **Router:** `app/api/leagues.py:37-56`, `get_grouped_leagues`.
2. **Allowed filter:** calls `AllowedLeagueRepository.get_allowed_ids`; actual SQL is a select from `allowed_leagues` (`app/repositories/allowed_league_repository.py:9-12`).
3. **Cache:** gets key `fover:leagues_grouped`. On hit, filters cached groups by current allowed IDs and returns them (`api/leagues.py:40-50`). On miss, continues to DB.
4. **Repository:** `LeagueRepository.get_all_leagues(db, allowed_ids)` (`app/repositories/league_repository.py:94-111`) creates `select(League)`, filters `League.league_id IN allowed_ids`, orders by display order/name/ID, and returns ORM League rows.
5. **Important query property:** this method has no `JOIN`, `selectinload`, `joinedload`, or season subquery.
6. **Grouping/serialization:** `LeagueGroupingService.build_groups` and `_serialize` (`app/services/league_grouping_service.py:10-75`) construct the grouped dictionaries. `_serialize` assigns `"season": league.season` (`:64-74`).
7. **Response model:** FastAPI applies `List[LeagueGroupResponse]`; nested League items use `LeagueBase` (`app/schemas/league.py:6-18,56-60`).
8. **Cache on miss:** route stores the resulting list under the grouped key with `REDIS_TTL_LEAGUE_TEAM` (`api/leagues.py:53-55`).

Equivalent SQL for the repository read, omitting selected columns for clarity:

```sql
SELECT leagues.*
FROM leagues
WHERE leagues.league_id IN (:allowed_ids)
ORDER BY leagues.display_order, leagues.name, leagues.league_id;
```

There is no SQL path from this query to `league_seasons`.

The separate admin-only `GET /api/admin/allowed-leagues` (`app/api/admin_leagues.py:96-100`) returns allow-list entries with League name/country through an outer join in `AllowedLeagueRepository.get_all` (`app/repositories/allowed_league_repository.py:14-28`). It is not the public grouped endpoint and it does not select seasons either.

### `GET /api/leagues/{league_id}`

1. **Router:** `app/api/leagues.py:58-90`, `get_league_details`.
2. **Cache:** reads `fover:league:<league_id>` first. If found, checks the ID remains allowed and returns the cached JSON (`:60-67`).
3. **Repository on miss:** calls `LeagueRepository.get_by_id` (`:69`; repository implementation `app/repositories/league_repository.py:49-64`). It selects `League` filtered by local `league_id` and, when passed, the allowed-ID set.
4. **Serialization:** when the row exists, `LeagueSchema.from_orm(league).dict()` (`api/leagues.py:70-74`) reads the fields declared in the schema. It does not call a season service or access `league.seasons`.
5. **Cache on miss:** the serialized detail is stored under `fover:league:<id>` for `REDIS_TTL_LEAGUE_TEAM` (`:72-74`).
6. **Provider fallback:** only when the local row is absent but the ID is allowed does the route call provider detail and then commit (`:76-90`). None of these five requests used this path; the four uncached IDs were logged as fetched from DB.

Equivalent SQL for the local-row branch:

```sql
SELECT leagues.*
FROM leagues
WHERE leagues.league_id = :league_id
  AND leagues.league_id IN (:allowed_ids);
```

Again, this does not select or join `league_seasons`.

### Service layer and current-season service

The public grouped and detail routes do not call a League read service; they call the repository directly. They also do not call `LeagueSeasonService.get_current_season` or `resolve_current_season`.

The canonical season helper does exist elsewhere: `app/services/league_season_service.py:18-25` delegates current lookup to `LeagueSeasonRepository.get_current_season`, and falls back to the first `list_by_league` result only if no current row is found. The repository query filters `LeagueSeason.current IS TRUE`, orders by `updated_at DESC`, and limits to one (`app/repositories/league_season_repository.py:24-31`). It is simply not in the public League endpoint call graph.

## 7. ORM relationship analysis

- `League` declares a relationship to Matches only (`app/models/league.py:35-38`); it does not explicitly declare a `seasons` attribute in the class body.
- `LeagueSeason` declares `league = relationship("League", backref="seasons")` (`app/models/league_season.py:25`). This creates the reverse ORM relationship. No explicit `lazy` or eager-loading strategy is provided on that relationship.
- The live DB has `league_seasons.league_id → leagues.league_id`; all 70 season rows have valid parents and the five current rows have valid allowed parents.
- Neither public repository query loads the relationship. The response schema and grouping serializer do not access `League.seasons`.

Therefore the `season: null` result is not an async lazy-load/detached-instance failure. The code reads a real mapped `League.season` column and its database value is NULL. No attempt is made to load the separate relationship.

## 8. Response schema and serialization

`LeagueBase` declares `season: Optional[str] = None` (`app/schemas/league.py:6-18`). `League` extends it with `created_at` and nullable `updated_at` (`:47-53`). There is no nested LeagueSeason field and no alias/property mapping to `LeagueSeason.season`.

For detail responses, Pydantic's `from_orm` reads the ORM attribute named `season`. That attribute is `League.season`, defined as a nullable `String(10)` column (`app/models/league.py:24-32`). As the DB value is SQL NULL, the model value is Python `None`, which serializes normally as JSON `null`. This is ordinary optional-field serialization, not silent loss of a non-null canonical season.

For grouped responses, Pydantic validates a dictionary already constructed by `LeagueGroupingService._serialize`; that dictionary explicitly contains `"season": league.season` (`app/services/league_grouping_service.py:64-74`).

## 9. Cache and runtime analysis

### Cache configuration and observed entries

- `make_cache_key` prepends `REDIS_CACHE_PREFIX` (`app/cache.py:21-24`); the running setting is `fover`.
- The grouped key is therefore `fover:leagues_grouped`; details use `fover:league:<id>`.
- Running `REDIS_TTL_LEAGUE_TEAM` is 3,600 seconds (`app/core/config.py:28-31`).
- Before the five individual detail requests, read-only Redis GETs showed a populated grouped key and a populated detail key for 1293. The four other detail keys had no value returned at that point.
- `GET /api/leagues/{id}` logged `League <id> fetched from DB` for 1295, 1338, 1421, and 1689. Those four DB-backed responses still returned `season: null`.
- The 1293 detail cache value itself had `season:null`; the direct DB query for 1293 also had `leagues.season IS NULL`.
- After the four cache-miss GETs, all five detail keys existed. Observed TTLs were approximately 3,553–3,554 seconds for the newly filled keys and 2,893 seconds for pre-existing grouped/1293 keys. No cache was cleared.

### Cache conclusion

The grouped endpoint did use an existing Redis cache entry, and the 1293 detail request could use its existing entry. Those responses alone would not rule out stale cache. However, the other four detail responses were logged as fetched from PostgreSQL and still returned null. The DB's `leagues.season` is null for all five and all 1,254 total League rows. Thus:

- A stale cache is **not required** to produce the result.
- Cache is a possible delivery layer for previously cached nulls; the normal TTL is one hour.
- The cache values inspected agree with the corresponding current database fields.
- The cache-miss detail GETs populated Redis as a normal route side effect; no cache invalidation/clear was performed.

### Runtime/source agreement

The checked runtime source file hashes matched the current worktree for all nine files listed in Section 3. The API container runs multiple Uvicorn workers from the same image and uses shared Redis. No runtime/worktree code discrepancy was found for this response path.

## 10. Exact root cause

### Confirmed behavior

1. PostgreSQL stores current season in `league_seasons.season`, with a `current=true` marker. All five allowed Leagues have a valid current row for 2026.
2. PostgreSQL also has a separate legacy column `leagues.season`. It is NULL for all 1,254 League rows, including all five allowed Leagues.
3. The public League repository selects only `League` (`app/repositories/league_repository.py:49-64,94-111`); it does not join `LeagueSeason`.
4. The grouped serializer reads `league.season` (`app/services/league_grouping_service.py:64-74`).
5. The detail schema reads the same `League.season` attribute through `LeagueSchema.from_orm` (`app/api/leagues.py:70-74`; `app/schemas/league.py:6-18,47-53`).
6. All five live detail APIs returned HTTP 200 with `"season": null`. Four of those requests came from the database path, not a prior detail cache.

### Where the season becomes null

It does **not** become null while loading `LeagueSeason`: that table is never read by either public League endpoint. The value is already SQL NULL in `leagues.season`. The response data path selects that legacy column and passes it through unchanged.

### Root-cause classification

**ROOT CAUSE CONFIRMED — Legacy `leagues.season` field is used instead of the canonical current `league_seasons` row.**

Not supported as causes by the evidence:

- **Missing DB data / broken parent relationship:** disproved by the current-season join and valid FK checks.
- **Incorrect join:** no join exists in the public League query.
- **ORM relationship load failure:** relationship is not accessed.
- **Pydantic bug:** schema reads a real nullable ORM attribute whose value is already `None`.
- **Cache-only stale response:** disproved as the sole cause by four database-backed detail responses.
- **Runtime code drift:** not found for the checked response path; container/worktree file hashes matched.

The source comment on `League.season` describes it as a legacy field “to be deprecated” and says it “will move to league_seasons” (`app/models/league.py:26-29`). That supports that `league_seasons` is the intended season store. Whether an API contract specifically requires current season to appear under the existing response key remains an external/product decision.

## 11. Evidence and source reference index

| Evidence point | Source |
|---|---|
| Public grouped route, cache path, repository call | `app/api/leagues.py:37-56` |
| Public detail route, cache path, ORM serialization, fallback | `app/api/leagues.py:58-90` |
| Allowed-ID query | `app/repositories/allowed_league_repository.py:9-12` |
| League detail repository SQL | `app/repositories/league_repository.py:49-64` |
| League list repository SQL/order | `app/repositories/league_repository.py:94-111` |
| Group construction and `.season` mapping | `app/services/league_grouping_service.py:10-75` |
| Legacy mapped League columns / Match relationship | `app/models/league.py:8-38` |
| LeagueSeason FK and reverse `seasons` relationship | `app/models/league_season.py:8-25` |
| Response `season` field and ORM schema | `app/schemas/league.py:6-18,47-53` |
| Canonical current-season service method | `app/services/league_season_service.py:18-25` |
| Canonical current-season repository query | `app/repositories/league_season_repository.py:24-31` |
| Redis key construction and cache reads/writes | `app/cache.py:21-24,100-128` |
| Cache prefix and TTL setting | `app/core/config.py:28-31` |
| Active Compose database target / API worker configuration | `docker-compose.yml:8-53,55-70` |

## 12. Fix options — design only

No option below was implemented or tested. Each requires a decision on response semantics and backward compatibility.

### Option A — Populate the existing `season` response field from the current LeagueSeason

- **Likely files:** `app/repositories/league_repository.py`, a League read/service or response builder, `app/services/league_grouping_service.py`, and possibly the route serialization in `app/api/leagues.py`.
- **Expected behavior:** Public grouped/detail responses keep the existing JSON key `season`, but its value comes from the League's `league_seasons` row where `current=true`.
- **Advantages:** Preserves the response shape and can expose the already stored current year without duplicating it in `leagues`.
- **Risks:** Must decide behavior for no current row and for multiple current rows. The DB does not enforce one current row. A join can duplicate League results if multiple current rows exist; a deterministic scalar subquery/aggregate or invariant would be needed.
- **Compatibility:** Additive behavior under the existing key; clients that currently interpret `null` may begin receiving a year.
- **Database migration:** Not inherently required if read logic handles zero/multiple current rows. A constraint would be a separate design decision.
- **Sync/cache dependencies:** Fixture sync can add a season with `current=NULL`; it does not itself assign current. Season maintenance must keep current markers reliable. League detail/group cache invalidation must account for season-only writes; existing detail TTL can otherwise serve an old value for up to one hour.

### Option B — Add an explicit `current_season` response field and retain legacy `season`

- **Likely files:** `app/schemas/league.py`, League response assembly/service, grouping serializer, and client contract documentation/tests.
- **Expected behavior:** Existing `season` retains its legacy meaning; a new field explicitly exposes the canonical current season.
- **Advantages:** Avoids silently changing legacy field semantics and makes the data source clear.
- **Risks:** Requires frontend adoption; two season-like values can confuse clients if the old field remains null.
- **Compatibility:** Additive JSON field; normally backward-compatible for clients that ignore unknown fields, but Flutter decoding policy must be checked.
- **Database migration:** Not required.
- **Sync/cache dependencies:** Same current-row ambiguity and cache invalidation requirements as Option A. New cache payloads must be refreshed or allowed to expire.

### Option C — Maintain `leagues.season` as a synchronized compatibility projection

- **Likely files:** `app/services/league_sync_service.py`, `app/services/league_season_sync_service.py`, fixture season handling, and potentially a one-time data backfill plan.
- **Expected behavior:** Keep the existing API query/schema unchanged while writing the current year into the legacy League column.
- **Advantages:** Smallest change to read paths and existing response contract.
- **Risks:** Duplicates current-season state in two tables, allowing drift. A season-only update path must update the projection as well; current-season exclusivity and null/current behavior still need defined rules.
- **Compatibility:** Existing response field remains populated as before, but consumers receive non-null values.
- **Database migration:** No schema migration is necessary; existing rows would need a controlled data backfill if this option were selected.
- **Sync/cache dependencies:** Full import, fixture season upsert, and identity/season recovery paths would all need consistent ownership rules. Cache invalidation must follow commits that change either representation.

## 13. Risks and dependencies

1. **Current-row ambiguity:** The database permits multiple current seasons; the present data has exactly one per allowed League. A future query must define behavior if that invariant is violated.
2. **Fixture-created season rows:** Fixture sync may create a row with `current=NULL`. A current-season API must not treat a fixture's latest year as current without an explicit business rule.
3. **Legacy field drift:** Synchronizing the legacy column would create two authoritative-looking locations unless ownership is explicitly defined.
4. **Cache TTL/invalidation:** Current League response TTL is one hour. Full League writes queue cache invalidation, but any season-only writer used by a new response mapping must also be considered.
5. **Client compatibility:** The backend workspace does not include the Flutter client. Whether clients expect `season` to be null, string, or derived from Match data is unknown.
6. **Pre-existing source edits:** LeagueSeason service/repository files were already modified before this audit. The running container hashes match the current worktree, but the ownership/history of those local edits was not investigated here.

## 14. Remaining evidence gaps

- No formal API contract or Flutter client source was available to establish which JSON key should represent the current season.
- A hash comparison verifies on-disk code in the running container, not the in-memory bytecode of each already-running worker process. No evidence of divergence was found.
- No historical cache-generation time or database change audit trail exists in the inspected evidence; cache values observed agree with current DB values.
- `league_seasons.provider_id` is null on every row, so season-level provider ID parity cannot be tested. The provider name matches the parent League for all rows.
- No database writes or sync executions were used to test how future current-season updates interact with caches.

## 15. Final verdict

### **ROOT CAUSE CONFIRMED**

The public API returns null because it does not query the canonical `league_seasons` table. It serializes `leagues.season`, which is null in PostgreSQL. The current 2026 season is present and correctly related in `league_seasons`, but no join, service lookup, response mapping, or nested schema exposes it in the public League list/detail endpoints.

Cache can preserve the null response for up to the configured TTL, but is not the root cause: four uncached detail requests fetched from the DB and returned null, and the corresponding DB legacy field is null. No source or database records were modified. The only observed runtime side effect was normal Redis response-cache population by the permitted GET requests on cache misses.
