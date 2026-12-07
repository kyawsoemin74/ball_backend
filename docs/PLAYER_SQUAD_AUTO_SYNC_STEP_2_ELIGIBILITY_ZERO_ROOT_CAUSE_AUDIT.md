# Squad Auto Sync Step 2 — Eligibility Zero Root Cause Audit

**Final classification: `ROOT CAUSE NOT PROVEN`**

**Scope:** Read-only source, Compose configuration, and historical-report review. No database rows were queried or changed, no migration or synchronization was run, and no service was started.

## 1. Executive Summary

The eligibility query requires each Team to have a matching `LeagueSeason` row for its current league and season with `current = TRUE`. A historical read-only `fover_db` audit recorded 133 Teams reaching that stage and zero passing the current-season condition. That is evidence of the prior observed state, not a fresh verification of the database requested for this audit.

The current Docker context is `desktop-linux`. Compose lists no active project; the only container visible in `docker ps -a` is an exited `nginx` container. There is no running API, Worker, or PostgreSQL container to inspect or query. The Compose file declares the API and Worker database URL as `postgresql://user:password@postgres:5432/fover_db`, but configuration is not proof of the current runtime target or data state. The audit therefore did not connect to another database or start containers.

The source trace confirms a material season-lifecycle defect: routine fixture ingestion upserts a LeagueSeason without supplying `current`; the service defaults it to `None`, and the repository writes that `NULL` over the existing row on conflict. The daily fixture job invokes this ingestion path. The source also shows that the authoritative season metadata sync is called by the admin-only all-leagues sync route, not by a registered recurring Worker job. These findings make the fixture upsert a strong explanation for the historical zero-current observation, but the missing live database means it cannot be proven that this is what produced the presently reported zero.

The eligibility logic itself is population-based and contains no hard-coded Team count or target. The current-season metadata requirement is only reliable if upstream writers preserve and refresh that metadata correctly.

## 2. Environment and Database Verification

### Confirmed for this audit

| Item | Finding |
|---|---|
| Docker context | `desktop-linux` |
| Compose project list | Empty |
| Containers | `fover_backend-nginx-1` is exited; no API, Worker, or PostgreSQL container is present |
| Compose-declared API and Worker target | `postgresql://user:password@postgres:5432/fover_db` in `docker-compose.yml` |
| Compose-declared database name | `fover_db` |
| Current live database identity and contents | Not verifiable; the PostgreSQL service is absent |

`docker compose config --services` was used only to inspect the configured service list. No container was started. The previous end-to-end report records that the database was inspected earlier, but that historical result cannot substitute for a current runtime check.

### Schema evidence from source

The model declares `LeagueSeason.current` nullable. The table-creation migration also declares it nullable and adds a unique constraint on `(league_id, season)`. The schema permits a season row whose current status is unknown; it does not automatically derive the flag from dates or Provider identity.

References: [league_season.py](../app/models/league_season.py#L8), [league-seasons migration](../alembic/versions/f7a8b9c0d1e2_create_league_seasons_table.py#L17).

## 3. Eligibility Source-Code Execution Path

The Worker registers the `sync_squad_auto` job, which calls `SquadAutoSyncService.run_batch()`. Capacity and backlog are calculated from the candidates returned by `TeamRepository.list_squad_auto_sync_candidates()`. The scheduler code was inspected, but the Worker was not running and no job was executed.

The candidate query applies these conditions:

1. **Allowed League:** inner-joins `AllowedLeague` where `AllowedLeague.league_id == Team.current_league_id`. Teams without a current league or an allowed-league row are excluded.
2. **League relationship and identity:** inner-joins `League` on `League.league_id == Team.current_league_id`; requires `League.provider == "api-football"` and a non-null `League.provider_id`. A blank string is non-null and is not explicitly rejected by this candidate query.
3. **Team Provider identity:** requires `Team.provider == "api-football"`, and `Team.provider_id` is non-null and non-empty. A Python-side check then requires a positive numeric provider ID.
4. **Season relationship:** inner-joins `LeagueSeason` on both the Team’s current league and `Team.current_season`; requires `LeagueSeason.current IS TRUE`. Missing season context, a missing matching row, `FALSE`, or `NULL` excludes the Team.
5. **Sync state:** the state is an outer join, so absence of a sync-state record does not make an otherwise eligible Team ineligible.

The single-Team check, `is_squad_auto_sync_eligible()`, applies the allowed-league, League/provider, current-season, and Team-provider checks too. Unlike the candidate-list query, it does not explicitly reject an empty-string League provider ID; the batch path uses the candidate list and therefore has the stricter filters described above.

References: [team_repository.py](../app/repositories/team_repository.py#L17), [team_repository.py](../app/repositories/team_repository.py#L53), [squad_auto_sync_service.py](../app/services/squad_auto_sync_service.py#L84), [scheduler.py](../app/services/scheduler.py#L510).

## 4. Database Evidence and Eligibility Funnel

### Current database

No current counts can be reported: the existing PostgreSQL container was not available. No database query was attempted against a different host, database, or container.

### Historical read-only snapshot

The earlier `PLAYER_SQUAD_AUTO_SYNC_EXISTING_DOCKER_END_TO_END_VERIFICATION_REPORT.md` records this funnel from its own existing-database inspection:

| Stage | Historical count | Removed at stage |
|---|---:|---:|
| Total Teams | 133 | — |
| API-Football Teams with positive numeric provider IDs | 133 | 0 |
| After Allowed League join | 133 | 0 |
| After API-Football League/provider-ID join | 133 | 0 |
| Matching Team league/season row, regardless of `current` | 133 | 0 |
| Matching row with `current = TRUE` | 0 | 133 |
| Final eligible Teams | 0 | 0 additional |

The previous report also recorded zero LeagueSeason rows with `current = TRUE`. It did **not** provide total LeagueSeason rows or counts for `current = FALSE` versus `current IS NULL`; those values are unknown. These are historical figures and have not been independently reproduced in this audit.

The earlier evidence indicates that Allowed League filtering, Team Provider IDs, League/provider identity joins, and existence of a matching season row did not reduce the 133-Team set in that snapshot. The current database cannot be said to have the same funnel.

The source schema’s unique `(league_id, season)` constraint prevents duplicate pairs if present in the deployed schema. It does not prevent multiple seasons for one League from being marked current, and the live constraint or records were not inspected here.

## 5. LeagueSeason Current-State Investigation

### Authoritative Provider season sync

`LeagueSeasonSyncService.sync_league_seasons()` reads the Provider payload’s `current` value and stores it. A missing or null value remains `NULL`; the code does not derive current status from dates. It rejects a payload containing more than one `current = TRUE` season, but does not deactivate database rows omitted from the payload.

`LeagueSyncService.sync_all_leagues()` invokes this season sync for allowed leagues using the Provider’s `seasons` payload. Its route is `POST /api/leagues/sync`, protected as an admin operation. The Worker scheduler registers identity recovery, daily fixture sync, and other recurring jobs, but does not register a recurring full all-leagues season sync.

References: [league_season_sync_service.py](../app/services/league_season_sync_service.py#L42), [league_sync_service.py](../app/services/league_sync_service.py#L258), [league_sync_service.py](../app/services/league_sync_service.py#L332), [leagues.py](../app/api/leagues.py#L108), [scheduler.py](../app/services/scheduler.py#L570).

### Fixture ingestion overwrite

The fixture path parses the fixture’s league season and calls `upsert_season()` with `league_id`, `season`, and `provider`, but does not supply `current`. `upsert_season()` defaults `current` to `None` and includes that value in its row. On a conflict for the same `(league_id, season)`, `LeagueSeasonRepository.upsert_one()` updates `current` to the excluded row’s value. Therefore, processing a fixture for an already-known LeagueSeason can replace its current flag— including `TRUE`—with `NULL`.

The Worker registers daily fixture synchronization, and `_sync_daily_fixtures_job()` calls the daily fixture sync flow. Whenever that flow processes a fixture with a season and executes the upsert, this overwrite path is reachable. The code review confirms the mechanism; absent runtime logs and the database, it does not prove which records were processed or whether they were overwritten in the current database.

References: [fixture_sync_service.py](../app/services/fixture_sync_service.py#L586), [league_season_sync_service.py](../app/services/league_season_sync_service.py#L141), [league_season_repository.py](../app/repositories/league_season_repository.py#L41), [scheduler.py](../app/services/scheduler.py#L588), [scheduler.py](../app/services/scheduler.py#L1190).

### Other season-sync caller

`PlayerMasterRebuildService` also calls the authoritative season sync when its persistence path runs. A repository search found the service definition and this internal call, but no application/API caller for the service in the current source tree. It is not evidence of an active recurring maintenance process.

## 6. Upstream Lifecycle and Dynamic Scaling

**Confirmed source behavior:** fixture ingestion can erase an authoritative `current = TRUE` value by writing `NULL`; authoritative metadata ingestion can restore a Boolean when it receives one. No recurring all-leagues season sync is registered in the inspected Worker scheduler.

**Not verified:** whether the deployed Worker was running these jobs, whether fixture rows for every relevant league were processed, whether Provider payloads contained a current season, and whether the current database has the historical state recorded in the earlier report.

The candidate query and capacity calculation use the number of returned Teams (`eligible_count`) rather than a configured fixed population. The steady target is derived from that count and refresh window; operational capacity and batch size are limits, not population assumptions. Thus the logic can scale with new Teams and Leagues, provided their Team context, Allowed League membership, Provider identities, and authoritative current-season rows are maintained.

References: [squad_auto_sync_service.py](../app/services/squad_auto_sync_service.py#L132), [squad_auto_sync_service.py](../app/services/squad_auto_sync_service.py#L133).

## 7. Exact Root Cause Conclusion

### Confirmed facts

- Eligibility requires a matching `LeagueSeason` row with `current = TRUE`.
- The prior database report recorded 133 matching season rows and zero rows with `current = TRUE`, producing zero eligible Teams at that time.
- Fixture ingestion omits `current`; the service defaults it to `None`, and the repository writes it during conflict updates.
- The scheduled daily fixture job reaches that ingestion path.
- The authoritative all-leagues season sync is exposed through an admin-only route and is not registered as a recurring Worker job in the inspected scheduler.

### Likely explanation

The fixture upsert can null out current-season flags, while the code does not schedule an authoritative all-leagues season refresh to reliably restore them. This is a strong, directly evidenced season-lifecycle/upstream-sync mechanism that plausibly explains the historical zero-current result. It is not safe to attribute the currently reported zero to that mechanism without current database evidence.

### Classification

**`ROOT CAUSE NOT PROVEN`**

This classification is required because the current `fover_db` could not be queried, and the current Team funnel, LeagueSeason boolean distribution, and actual deployed service/job state remain unknown. The upstream overwrite defect is confirmed in source, but its effect on the current database has not been freshly established.

## 8. Recommended Minimal Fix (Recommendation Only)

Do not set `LeagueSeason.current = TRUE` by assumption or repair records without authoritative Provider evidence.

1. Make fixture metadata upserts non-destructive to `current`: only an authoritative season payload should change this flag. A fixture-only upsert may create an unknown season as `NULL`, but should not clear a known Boolean on conflict.
2. Ensure the existing authoritative season metadata sync has an intentional, reliable lifecycle for allowed leagues. If it is scheduled, define its cadence and operational limits; otherwise document and monitor the required admin sync process.
3. After an approved implementation, validate the change using isolated tests and a read-only query against the existing database before considering any data repair. No fix or query was executed in this audit.

This preserves the existing eligibility rule and does not change Auto Sync eligibility, scheduling capacity, or Transfer Handling business rules.

## 9. Risks and Regression Impact

- Leaving the overwrite path unchanged can make an otherwise valid current LeagueSeason fail eligibility after fixture processing.
- Merely preventing overwrites does not initialize new or already-unknown season rows; those still require authoritative metadata.
- Automatically marking a season current based on Team context, dates, or fixture presence risks asserting incorrect Provider state and is not recommended.
- Changing fixture upsert behavior should preserve updates to other season metadata while preventing non-authoritative writes from altering `current`.
- No changes were made to source, tests, configuration, migrations, database records, Redis, or runtime services.

## 10. Evidence Gaps

- Current live `fover_db` connection and database/table verification; PostgreSQL/API/Worker containers were absent.
- Current counts for Teams, Allowed Leagues, provider identities, LeagueSeason rows, `current` true/false/null distribution, and the full eligibility funnel.
- Current deployed API and Worker effective `DATABASE_URL` values; only Compose declarations were inspected.
- Runtime logs proving whether daily fixture sync overwrote specific rows or whether authoritative season sync ran.
- Current Provider season payload values and consistency for the affected leagues; no Provider API was called.
- Current deployed schema migration state and duplicate/conflicting current-season records.

## 11. Final Verdict

**`ROOT CAUSE NOT PROVEN`**

The audit confirms a source-level fixture-sync path that can erase current-season state and finds no recurring authoritative all-leagues season sync in the Worker scheduler. The prior 133-Team/zero-current funnel remains historical evidence only. Fresh database verification is blocked by the absence of the PostgreSQL, API, and Worker containers. No implementation or runtime action was performed.
