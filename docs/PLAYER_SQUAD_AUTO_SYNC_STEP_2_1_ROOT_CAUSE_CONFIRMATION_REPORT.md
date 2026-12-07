# Squad Auto Sync Step 2.1 — Existing Docker Database Root Cause Confirmation

**Final verdict: `MULTIPLE ROOT CAUSES CONFIRMED`**

**Scope:** Read-only verification against the existing Docker PostgreSQL database `fover_db`, plus source and deployed Worker inspection. No application service method was executed, no Provider API was called, and no data or runtime configuration was changed.

## 1. Docker Environment Verification

Docker context is `desktop-linux`. Compose reports project `fover_backend` as running with nine services. At inspection:

| Service/container | Status |
|---|---|
| `fover_api` | Running, healthy |
| `fover_worker` | Running, healthy |
| `fover_postgres` | Running, healthy |
| `fover_redis` | Running, healthy |
| `fover_cadvisor` | Running; health starting |
| Grafana, Prometheus, PostgreSQL exporter, Redis exporter | Running |
| Compose nginx container | Exited (128) |

API, Worker, PostgreSQL, and Redis are attached to `fover_backend_default`. PostgreSQL is container `fover_postgres` (`postgres:15-alpine`), at `172.18.0.4` on that network, and mounts the existing `fover_backend_postgres_data` volume at `/var/lib/postgresql/data`. Redis mounts `fover_backend_redis_data`.

The effective `DATABASE_URL` values were parsed inside the API and Worker containers without printing credentials:

| Application | Host | Port | Database | `postgres` DNS result |
|---|---|---:|---|---|
| API | `postgres` | 5432 | `fover_db` | `172.18.0.4` |
| Worker | `postgres` | 5432 | `fover_db` | `172.18.0.4` |

Both therefore resolve to the inspected PostgreSQL container on the same Compose network.

## 2. Database Identity and Schema Verification

A connection to PostgreSQL from inside `fover_postgres` returned:

| Check | Result |
|---|---|
| `current_database()` | `fover_db` |
| PostgreSQL container | `fover_postgres` |
| Server address inside container | `127.0.0.1` |
| Server port | `5432` |
| Transaction read-only state | `on` |

The expected public tables and columns exist:

- `teams`: `team_id`, `provider`, `provider_id`, `current_league_id`, `current_season`
- `leagues`: `league_id`, `provider`, `provider_id`
- `allowed_leagues`: `league_id`
- `league_seasons`: `id`, `league_id`, `season`, `provider`, `provider_id`, `start_date`, `end_date`, `current`
- `team_squad_sync_state`: present

The deployed `league_seasons.current` column is nullable.

## 3. Read-Only Safety Confirmation

Every SQL query ran in an explicit transaction beginning with:

```sql
BEGIN;
SET TRANSACTION READ ONLY;
```

The transaction read-only state was checked as `on`; each transaction ended with `ROLLBACK`. Queries were limited to `SELECT` statements against application data or database metadata. No application service methods, synchronization jobs, migrations, Provider APIs, Redis writes, or database writes were invoked.

## 4. Actual Eligibility Funnel

The funnel below reproduces the deployed candidate selection: Team Provider identity and positive numeric ID, Allowed League join, League Provider identity, matching `(current_league_id, current_season)` LeagueSeason, and `current IS TRUE`. The deployed Worker’s `TeamRepository` matches the workspace file by SHA-256; the deployed Squad Auto Sync service calls `list_squad_auto_sync_candidates()`.

| Stage | Actual count | Excluded at this stage | Exact condition |
|---|---:|---:|---|
| Total Teams | 133 | — | All rows in `teams` |
| Valid Team Provider IDs | 133 | 0 | `provider='api-football'`; non-null, non-empty, positive numeric `provider_id` |
| After Allowed League | 133 | 0 | Inner join `allowed_leagues.league_id = teams.current_league_id` |
| After League Provider identity | 133 | 0 | Matching League with `provider='api-football'` and non-null `provider_id` |
| Matching LeagueSeason | 133 | 0 | Matching League and `Team.current_season = LeagueSeason.season` |
| Matching `current=TRUE` LeagueSeason | 0 | 133 | `LeagueSeason.current IS TRUE` |
| Final eligible Teams | **0** | 0 additional | Same joined conditions; sync-state is an outer join and does not exclude Teams |

All 133 Teams are excluded at the current-season condition. Example excluded Team IDs: `77`–`86`. No Team was excluded by Provider ID, Allowed League, League identity, or missing matching LeagueSeason.

The SQL count for eligible candidates is zero. No `SquadAutoSyncService` method was run.

## 5. Current LeagueSeason Database State

The actual table contains six rows:

| `league_seasons.id` | Local League ID | Season | `current` | League Provider ID | Team contexts | Stored matching matches |
|---:|---:|---:|---|---:|---:|---:|
| 12134 | 1293 | 2025 | `NULL` | 39 | 3 | 380 |
| 11115 | 1293 | 2026 | `NULL` | 39 | 20 | 380 |
| 12569 | 1295 | 2026 | `NULL` | 135 | 20 | 380 |
| 11495 | 1338 | 2026 | `NULL` | 334 | 16 | 240 |
| 13144 | 1421 | 2026 | `NULL` | 99 | 20 | 380 |
| 1908 | 1689 | 2026 | `NULL` | 5 | 54 | 156 |

Each row’s LeagueSeason `provider` is `api-football`; its season-level `provider_id` is null. The League rows have non-null API-Football Provider IDs. Across the table:

| Measure | Actual count |
|---|---:|
| LeagueSeason rows total | 6 |
| `current=TRUE` | 0 |
| `current=FALSE` | 0 |
| `current IS NULL` | 6 |
| Rows matching a Team’s current League and season | 6 |
| Matching rows marked current | 0 |
| Team-to-LeagueSeason matching contexts | 133 |
| Stored Match rows for those six League/season pairs | 1,916 |
| Duplicate `(league_id, season)` pairs | 0 |
| Leagues with multiple `current=TRUE` seasons | 0 |

Season values among matching Team contexts are `2025` for 3 Teams and `2026` for 130 Teams. All 1,246 League rows use `api-football`; none has a null or blank Provider ID. Provider identity mapping is therefore not the eligibility bottleneck.

For each of the six LeagueSeason rows, `created_at` and `updated_at` equal the earliest stored matching Match row’s `created_at` timestamp to the recorded precision. These rows have 1,916 matching stored Matches in total. This timing and the null season metadata are consistent with fixture ingestion inserting the LeagueSeason row alongside the first fixture batch. Database row timestamps are not an audit log, so they cannot by themselves prove the exact writer or distinguish a later update from an insert.

## 6. Fixture Ingestion Investigation

### Source path

The source path is:

1. `FixtureSyncService.parse_fixture_to_match()` extracts `fixture["league"]["season"]` into `MatchCreate.season`.
2. During fixture processing, if a season exists, `FixtureSyncService` calls `LeagueSeasonSyncService.upsert_season()` with the League ID, season, and Provider, but does not pass `current`.
3. `upsert_season()` defaults `current` to `None` and includes `"current": None` in the row.
4. `LeagueSeasonRepository.upsert_one()` inserts that value for a new row and sets `current = EXCLUDED.current` on conflict. Thus it can both create a null-current row and overwrite an existing `TRUE` with `NULL`.
5. The fixture transaction later persists the Match.

References: [fixture_sync_service.py](../app/services/fixture_sync_service.py#L266), [fixture_sync_service.py](../app/services/fixture_sync_service.py#L586), [league_season_sync_service.py](../app/services/league_season_sync_service.py#L141), [league_season_repository.py](../app/repositories/league_season_repository.py#L46).

### Is this path used by the current application?

Yes. The active Worker’s startup log lists `sync_daily_fixtures` among registered jobs. The job calls the daily fixture sync path. The Worker’s deployed `fixture_sync_service.py`, `league_season_sync_service.py`, `league_season_repository.py`, and `scheduler.py` have the same SHA-256 hashes as the workspace versions inspected. No fixture job was triggered by this audit.

### Database corroboration and limit

The actual six LeagueSeason rows are all `current=NULL`, have null season-level Provider IDs, and have timestamps aligned with the earliest stored Match rows for each same League/season. This is strong database evidence consistent with fixture ingestion creating these season rows with `current=NULL`; it is not merely a code-only possibility.

The database has no row-history/audit record establishing whether any of the six rows previously had `current=TRUE`. Therefore:

- **Confirmed:** the active fixture ingestion code writes `NULL` for `current` on insert and can overwrite an existing `TRUE` on conflict.
- **Strongly corroborated:** the six current rows’ contents and timestamps are consistent with creation by the fixture path.
- **Not proven:** that fixture ingestion specifically overwrote a previously true value in any of these rows.

## 7. Season Lifecycle Investigation

`LeagueSeasonSyncService.sync_league_seasons()` copies the Provider season payload’s `current` field. It does not derive current status from dates. `LeagueSyncService.sync_all_leagues()` invokes it for allowed leagues using the Provider’s season list.

The active Worker’s scheduler startup log lists `sync_daily_fixtures`, identity recovery, and other jobs, but no all-leagues or LeagueSeason maintenance job. The inspected scheduler source also has no recurring `sync_all_leagues` registration. The all-leagues sync is exposed as an admin-only `POST /api/leagues/sync` route. A search found a season-sync call in `PlayerMasterRebuildService`, but no application/API caller for that service; it is not a registered recurring Worker process.

References: [league_season_sync_service.py](../app/services/league_season_sync_service.py#L42), [league_sync_service.py](../app/services/league_sync_service.py#L258), [league_sync_service.py](../app/services/league_sync_service.py#L332), [leagues.py](../app/api/leagues.py#L108), [scheduler.py](../app/services/scheduler.py#L584), [scheduler.py](../app/services/scheduler.py#L1190).

The database state matches this lifecycle gap: all six matching season rows are null-current, and no row is marked false or true. There is no recurring Worker maintenance job to refresh authoritative season flags after fixture ingestion creates or nulls them.

## 8. Root Cause Confirmation Matrix

| Suspected cause | Source evidence | Database evidence | Verdict |
|---|---|---|---|
| Fixture ingestion writes `NULL` | Deployed fixture and season-upsert files match workspace; omitted `current` defaults to `None`; repository writes excluded `current` on conflict; daily fixture job is registered | All six rows have `current=NULL`, null season Provider IDs, and timestamps equal to the earliest matching Match rows; 1,916 matching Match rows exist. No history proves an overwrite from `TRUE` | **Confirmed as an active data-writing defect; actual insert is strongly corroborated, prior-TRUE overwrite not proven** |
| Missing season maintenance | Live scheduler registration contains no recurring LeagueSeason/all-leagues sync; only admin route invokes full season sync in regular application path | All six matching rows remain `NULL`; no current rows exist | **Confirmed contributing lifecycle gap** |
| Eligibility query bug | Deployed `TeamRepository` matches workspace and applies the documented joins/filters | Read-only SQL reproduces the query: 133 pass each stage until `current IS TRUE`, where count becomes zero | **Rejected as the direct query defect; the query correctly reflects its current-season requirement** |
| Provider identity mismatch | Query requires API-Football Team and League identity | 133/133 Teams have valid IDs and pass League identity; no API-Football League has null/blank Provider ID | **Rejected as the cause of zero eligibility** |

## 9. Confirmed Root Cause

The immediate, database-confirmed reason for `Eligible Team Count = 0` is that **all six LeagueSeason rows matching the 133 Teams’ current League/season contexts have `current IS NULL`; none has `current=TRUE`**. The eligibility query excludes all 133 Teams at that exact predicate.

Two related causes explain why that state exists and persists:

1. **Fixture ingestion is a confirmed active writer defect:** it supplies no authoritative `current` value, defaults to `NULL`, and the deployed repository writes that null on both insertion and conflict. The database rows’ null metadata and exact timestamp correlation with first stored Matches strongly corroborate fixture-path insertion.
2. **The Worker has no recurring authoritative season-maintenance job:** the live startup job list contains daily fixture sync but no all-leagues season sync. Thus no registered recurring Worker process re-populates current status after fixture ingestion creates or nulls season rows.

No evidence indicates the eligibility query’s joins, Allowed League rules, or Provider identity mapping caused this zero.

## 10. Recommended Minimal Fix

Recommendation only; no implementation or data repair was performed:

1. Make fixture-only season upserts non-authoritative for `current`: do not write `NULL` over an existing current flag. A new fixture-only season can remain unknown until authoritative season metadata arrives.
2. Give the existing authoritative season sync a deliberate, monitored lifecycle for allowed leagues; do not infer `current=TRUE` from dates, Team context, or fixture presence.
3. After approval, validate source behavior with focused isolated tests, then re-check this database read-only. Any repair of existing null rows should use authoritative Provider season metadata, not a blanket update.

## 11. Remaining Evidence Gaps

- PostgreSQL row history/WAL or audit logging was not queried; it is unavailable in the inspected table schema. Therefore, a previous `TRUE` value being overwritten cannot be proven.
- Worker logs show the current scheduler registration but do not establish which historical fixture job invocation created each row. Timestamp correlation is strong, not an event log.
- The deployed `app/services/squad_auto_sync_service.py` hash differs from the workspace version. Its inspected deployed method calls the same `TeamRepository.list_squad_auto_sync_candidates()` implementation, and the deployed repository hash matches the workspace. Other relevant fixture, season-sync, repository, and scheduler files match.
- No Provider payload was fetched or compared. Current-season truth was not independently revalidated against the Provider.
- No application service method was run, and no tests or synchronization jobs were triggered.

## 12. Final Verdict

**`MULTIPLE ROOT CAUSES CONFIRMED`**

The existing `fover_db` definitively has zero current-season rows for its six Team-matching LeagueSeasons, and the actual eligibility query consequently excludes all 133 Teams. The deployed fixture path writes `current=NULL`, the stored rows strongly corroborate fixture-path creation, and the Worker has no recurring authoritative season-maintenance job. A historical overwrite of a previously true row is not proven, but it is not required to explain the confirmed zero-eligibility state.
