# Fover — League API Current Season Fix Design

**Design date:** 2026-12-04<br>
**Mode:** Design only; no implementation authorized<br>
**Verdict:** **DESIGN COMPLETE WITH EVIDENCE GAPS**

## 1. Executive summary

The confirmed defect is a response-mapping defect, not missing season data. Public League serializers read the legacy nullable `leagues.season` field. The canonical data is in `league_seasons`, whose `current` flag is the selection signal used by the existing season repository and sync code.

**Recommended design:** add one batched `LeagueSeasonRepository` read for all current rows for a set of League IDs, and centralize the cardinality check and `league_id → season` mapping in a small `LeagueReadService`. Use that mapping in the grouped League API, detail API, home payload, and admin responses that currently expose a League `season` field. Keep the existing JSON key, optional-string type, and all other fields unchanged. Never fall back to `leagues.season` or a historical season.

The current data model does not enforce at most one `current=true` row per League. The read service must detect and report multiple current rows instead of selecting one with `LIMIT 1`; a partial unique database index is recommended as a separate integrity safeguard. The current season sync should also demote a previous current row when it receives exactly one explicit new current row, in the same transaction.

No source, database, or Redis state was changed. A read-only GET of `/api/home` returned HTTP 200 and confirmed that this additional frontend payload also serializes `season: null` for its League entries.

## 2. Confirmed root cause

The primary evidence is `docs/LEAGUE_API_CURRENT_SEASON_NULL_ROOT_CAUSE_AUDIT.md`:

- The five currently allowed Leagues each have one valid `league_seasons` row with `current=true` and `season='2026'`; all 70 seasons for those Leagues were inspected.
- `leagues.season` is `NULL` for all 1,254 League records.
- `GET /api/leagues/grouped` and all five captured `GET /api/leagues/{league_id}` responses returned `"season": null`.
- Four detail requests were cache misses, logged as fetched from PostgreSQL, and still returned null.
- The running API container's on-disk hashes matched the inspected response-path files.

The cause is confirmed by source:

- `LeagueRepository.get_all_leagues` and `get_by_id` select `League` rows only (`app/repositories/league_repository.py:49-64,94-111`).
- `LeagueGroupingService._serialize` copies `league.season` (`app/services/league_grouping_service.py:64-74`).
- Detail responses use `LeagueSchema.from_orm(league)`, whose `season` field reads the same ORM attribute (`app/api/leagues.py:69-74`; `app/schemas/league.py:6-18,47-53`).
- `League.season` is explicitly marked as a legacy field in the model (`app/models/league.py:26-29`).

The source does not establish a formal Flutter contract. This design preserves the current JSON shape and type while changing the value source as required by the objective.

## 3. Existing implementation analysis

| Component | Verified implementation | Why it matters |
|---|---|---|
| Public grouped route | `GET /api/leagues/grouped`, `get_grouped_leagues` (`app/api/leagues.py:37-56`), filters to allowed IDs and reads League rows | The grouped endpoint needs the same current-season mapping as detail; fixing detail alone is incomplete. |
| Public detail route | `GET /api/leagues/{league_id}`, `get_league_details` (`app/api/leagues.py:58-90`), reads cache, then one League row; when absent, it may fetch and upsert League metadata from the provider | A DB-backed detail response currently gets season only from the legacy ORM column. Provider fallback does not call `sync_league_seasons`, so a new League with no season row should still return null. |
| League schema | `LeagueBase.season: Optional[str] = None`; `League` adds timestamps; grouped League items reuse `LeagueBase` (`app/schemas/league.py:6-18,47-64`) | Field name, string/null type, and response structure can remain unchanged. |
| League master | `League.season` is nullable `String(10)`; `League` has no explicit current-season relationship (`app/models/league.py:8-38`) | Do not use the legacy value as either primary source or fallback. |
| Season model | `LeagueSeason` has a non-null parent FK and season string; `current` is nullable Boolean; unique identity is `(league_id, season)` (`app/models/league_season.py:8-25`) | Historical rows are naturally retained, but this uniqueness does not enforce one current row. |
| Existing current lookup | `LeagueSeasonRepository.get_current_season` filters `current IS TRUE`, orders by `updated_at DESC`, then limits to one (`app/repositories/league_season_repository.py:24-31`). `resolve_current_season` falls back to the first row ordered by season descending (`app/services/league_season_service.py:18-29`). | The existing helper can silently pick among multiple current rows, and its fallback can return a historical row. Neither behavior is suitable for the public API rule. |
| Season synchronization | `LeagueSeasonSyncService.sync_league_seasons` validates provider rows, allows null current flags, rejects more than one explicit `current=true` in the received payload, then upserts those rows (`app/services/league_season_sync_service.py:42-142`). | Payload validation is useful, but it does not check all persisted current rows or reconcile an omitted old current row. |
| Season upsert | `LeagueSeasonRepository.upsert_one` updates `current` only when an explicit Boolean was supplied (`app/repositories/league_season_repository.py:33-61`). Fixture-created seasons call it without `current`, preserving an existing flag or inserting NULL (`app/services/fixture_sync_service.py:587-594`; `tests/test_league_season_foundation.py:154-210`). | A fixture's season is not authoritative evidence that the season is current. |
| League sync | `LeagueSyncService.sync_all_leagues` invokes the season sync for allowed Leagues (`app/services/league_sync_service.py:258-344`). League writes queue detail and grouped cache invalidation for after commit (`:60-80,174-212`). | This path already invalidates the response entries after a successful transaction, but any other current-season writer must do so too. |
| Home payload | `GET /api/home` calls `HomeService.get_home_payload`; it gathers live-today, featured, and all allowed Leagues, then uses the same grouping serializer (`app/api/home.py:10-12`; `app/services/home_service.py:17-56`). | This is another frontend response path with the same legacy-field behavior and must be included. |
| Cache | Grouped and detail responses use `fover:leagues_grouped` and `fover:league:<id>` with a 3,600-second TTL (`app/api/leagues.py:40-55,60-74`; `app/cache.py:21-24`; `app/core/config.py:28-31`). | Old cached null payloads must not survive the deployment cutover. `/api/home` does not use these League response keys. |
| Admin responses | `POST /api/admin/leagues` returns `LeagueRegistrationResponse`, which has an optional `season` field (`app/api/admin_leagues.py:33-55`; `app/schemas/league.py:26-44`). `PATCH /api/admin/leagues/{league_id}` returns `LeagueSchema` (`admin_leagues.py:168-220`). | These response fields should use the same mapping for consistency. Registration of a new League with no season row returns null. |
| Allowed League admin list | `GET /api/admin/allowed-leagues` returns only `league_id`, `league_name`, and `country` from `AllowedLeagueRepository.get_all` (`app/api/admin_leagues.py:109-112`; `app/repositories/allowed_league_repository.py:14-28`). | It exposes no season field, so its response need not change. Allow-list create/delete responses also do not expose League season. |
| Season write outside main sync | `PlayerMasterRebuildService.resolve_scope(persist=True)` can call season sync (`app/services/player_master_rebuild_service.py:176-180`). Repository search found no application call site beyond its test (`tests/test_player_master_rebuild_service.py:95`). | If this service is wired into runtime later, it must participate in the same post-commit cache invalidation. |

Other endpoints that accept a League ID and season, such as standings or top-scorers, return those resources rather than a League master object. Match response `season` fields describe the Match season (`app/schemas/match.py:15,55,118`); they must not be changed to the League's current season.

### Runtime response observations

The root-cause audit captured the grouped response and detail responses. The grouped item contained the existing keys (`league_id`, `name`, country data, logo, `season`, `is_featured`, `display_order`), with `season: null`; detail responses also had `created_at` and `updated_at`.

A read-only `GET /api/home` during this design returned HTTP 200 with root keys `live_today`, `featured`, and `countries`. The response contained 3 live-today entries and 5 featured entries; all 8 serialized League entries had `season: null`. Entries may repeat between sections. The response was not cached by `HomeService`.

No Flutter/Dart files exist in this backend workspace (`**/*.dart` search returned no matches).

## 4. Authoritative current-season rule

### Rule to use

For a League, the authoritative current season is the unique `LeagueSeason` row for which:

```sql
league_seasons.league_id = :league_id
AND league_seasons.current IS TRUE
```

This matches the existing `LeagueSeasonRepository.get_current_season` predicate and the sync service's treatment of explicit provider `current=true` (`app/repositories/league_season_repository.py:24-31`; `app/services/league_season_sync_service.py:59-90`). Do not infer current from today's date, the maximum year, Match records, or `leagues.season`.

### Actual PostgreSQL evidence

The active database is `fover_db`. Read-only checks found:

| Check | Actual result |
|---|---:|
| League rows | 1,254 |
| Leagues with no LeagueSeason rows | 1,249 |
| LeagueSeason rows | 70 |
| Rows with `current=true` | 5 |
| Rows with `current=false` | 65 |
| Rows with `current IS NULL` | 0 |
| Leagues with seasons but no current row | 0 |
| Leagues with multiple current rows | 0 |

The five season-owning Leagues are the five allowed Leagues described in the root-cause audit; each has exactly one current 2026 row. The 1,249 Leagues without a season row have no current season and should return null rather than a fabricated fallback.

Read-only aggregate query used:

```sql
WITH per_league AS (
    SELECT l.league_id,
           COUNT(s.id) AS season_rows,
           COUNT(s.id) FILTER (WHERE s.current IS TRUE) AS current_true,
           COUNT(s.id) FILTER (WHERE s.current IS NULL) AS null_current_rows
    FROM leagues l
    LEFT JOIN league_seasons s ON s.league_id = l.league_id
    GROUP BY l.league_id
)
SELECT COUNT(*) AS league_count,
       COUNT(*) FILTER (WHERE season_rows = 0) AS no_season_rows,
       COUNT(*) FILTER (WHERE season_rows > 0 AND current_true = 0) AS seasons_but_no_current,
       COUNT(*) FILTER (WHERE current_true > 1) AS multiple_current,
       COUNT(*) FILTER (WHERE null_current_rows > 0) AS leagues_with_null_current_rows
FROM per_league;
```

### Cardinality and synchronization limitations

Actual PostgreSQL constraints/indexes on `league_seasons` are: primary key `id`, FK `league_id → leagues.league_id`, unique `(league_id, season)`, and ordinary indexes on `league_id` and `season`. No unique index/constraint limits `current=true` to one row per League. The actual column is nullable Boolean. Thus the model permits zero, one, multiple, or NULL current flags.

The sync service rejects multiple `true` flags only within the incoming provider list. It accepts a list with no `true` row and accepts `current=null`. It upserts only the received seasons; if an older current row is omitted while a new one is marked true, the omitted row is not demoted by this loop. This is a risk for future transitions and can produce an ambiguous persisted state. The repository's `LIMIT 1 ORDER BY updated_at DESC` hides rather than resolves that ambiguity.

**Design decision:** the response path must retrieve every persisted current row for the requested League IDs (without `LIMIT`), validate cardinality, and only then build the response mapping. Add a partial unique index to prevent concurrent writers from creating multiple current rows; retain application validation as defense in depth.

## 5. Fix options comparison

| Option | Architecture / performance | Main risks and tradeoffs | Assessment |
|---|---|---|---|
| **A — Repository JOIN** | One query can outer-join League to `LeagueSeason` on `league_id` and `current IS TRUE`. Avoids N+1 and minimizes round trips. | Join results contain duplicate parent rows if multiple current seasons exist; the repository/API still has to inspect all rows and reject duplicates, not apply `LIMIT 1`. The join projection then needs a consistent mapping for grouped, home, detail, and admin reads. | Efficient, but spreads joined-row handling across several repository paths. A viable implementation only if cardinality validation remains explicit. |
| **B — ORM relationship/eager loading** | `selectinload` could avoid N+1; a filtered relationship could constrain rows to `current=true`. | Existing relationship is a backref to all seasons, not a current-season relationship. Loading it can fetch history unnecessarily. A scalar relationship is not made unique by SQLAlchemy, and multiple rows can still be selected ambiguously. Async lazy loading is an additional hazard if a response serializer accesses it. | Not recommended. It complicates the model without solving the database invariant. |
| **C — Service-level mapping with batched repository read** | Parent Leagues are read through existing League repository methods; one `LeagueSeasonRepository` query returns all current rows for the selected IDs. A read service checks cardinality and maps values. Query count stays constant as League count grows; no per-League query. | Usually one additional DB round trip compared with a JOIN. The response builders need to accept the mapping rather than reading the ORM legacy field. | **Recommended.** It centralizes the rule, gives the service all rows needed to detect duplicates, reuses both repositories, and can serve grouped/detail/home/admin without leaking joined-row details. |

All options are compatible with `AsyncSession` when they use explicit `await db.execute(...)`. The recommended bulk query is one season query per response request, not one query per League. Existing `league_seasons.league_id` and the leading column of the unique `(league_id, season)` index support parent-key filtering. A partial current index is proposed for integrity and selectivity; no EXPLAIN benchmark was run.

## 6. Recommended architecture

Add a small read coordinator (`LeagueReadService`) rather than placing season policy in the router or the grouping serializer. This is justified because the same policy is needed by grouped, detail, home, and admin response paths. Keep writes in the existing `LeagueSyncService` / `LeagueSeasonSyncService`.

1. Existing API/Home read paths retrieve their League rows using their existing allowed filters and ordering.
2. The read service receives the selected League IDs and calls a new `LeagueSeasonRepository.list_current_by_league_ids(db, ids)` method. The method selects rows where `current IS TRUE`, for all IDs in one query, and has **no `LIMIT`**.
3. The service groups returned rows by `league_id`.
   - Zero rows: map to `None`.
   - One row: map to its `season` string.
   - More than one row: log an integrity error with League ID/count, increment an error metric, and raise a dedicated data-integrity exception. Never choose by date, update time, row ID, or arbitrary ordering.
4. The service passes `dict[int, str | None]` to response mapping.
5. Grouping and home serializers use the supplied mapped value, not `league.season`. Detail/admin schemas can still be created from the League ORM row and have only the existing `season` key overridden by the mapped value.

The repository query shape is:

```sql
SELECT id, league_id, season
FROM league_seasons
WHERE league_id IN (:selected_league_ids)
  AND current IS TRUE
ORDER BY league_id, id;
```

The ordering is for stable diagnostics only; it is not a selection rule. All rows are returned so the service can detect invalid cardinality.
If the selected ID set is empty, the repository/service returns an empty mapping without issuing a season query.

For `/api/home`, gather the union of League IDs in `live_today`, `featured`, and `all_leagues`; query current seasons once for that union, then pass the same mapping to all three sections. Avoid a season lookup inside any serializer loop.

The existing `LeagueSeasonService.resolve_current_season` is not suitable for this response contract because it falls back to the latest season when no current flag exists (`app/services/league_season_service.py:21-29`). The public read service should use an exact `current IS TRUE` lookup only.

## 7. API contract and serialization design

Keep the current JSON field named `season`, nullable, and string-valued:

```json
{
  "league_id": 1293,
  "name": "Premier League",
  "season": "2026"
}
```

The three fields above are illustrative; all existing response fields and nesting remain unchanged. The value comes from the unique current `LeagueSeason` row. When there is no such row, preserve the current response shape with `"season": null`. Do not change the Pydantic type, make the field required, return a nested season object, or return a historical year.

The expected compatibility change is limited to the value: clients that currently receive null can receive a year string. A consumer that assumes null specifically means “not configured” may observe a semantic change; the Dart client is unavailable for inspection. This is the necessary behavior change requested by the objective, but should be called out in release notes.

For Pydantic response mapping, do not add a dynamic ORM attribute or redefine `League.season`. Use an explicit response mapping helper/override for the existing key. This avoids mutating ORM state and preserves the existing serialization of all other fields.

## 8. Missing or ambiguous current season behavior

| Data state | Response behavior | Operational treatment |
|---|---|---|
| Exactly one `current=true` row | Return that row's `season` string. | Normal case. |
| Historical rows exist, none current | Return `season: null`. | Normal nullable response; do not fall back to latest year or legacy column. |
| No `LeagueSeason` rows (newly registered or not yet synchronized) | Return `season: null`. | Normal; later season sync can populate it. The current detail provider-fallback path does not itself persist season rows. |
| One or more `current=NULL` rows, no `current=true` | Treat NULL as unknown/not current; return null. | NULL is valid under the current schema and is produced for fixture-discovered seasons (`tests/test_league_season_foundation.py:179-210`). Do not infer current. |
| One `current=true` plus any false/NULL historical rows | Return the one true season. | NULL/false rows do not override the explicit true row. |
| More than one `current=true` row | Do not return an arbitrary season. Raise an integrity exception and return a generic HTTP 500 for that response; log/metric the League ID and count. | Invalid persisted state. The API response cannot distinguish this from a normal null without changing the contract; surface it operationally instead of returning null. |

No-current and no-season cases are normal nulls under the existing optional schema. Multiple-current is an integrity failure and must not be hidden as null or guessed. Add the partial unique index described below so the invalid state is prevented for new writes.

## 9. Endpoint impact analysis

`app/main.py` mounts the League router at `/api/leagues`, the home router at `/api`, and the admin League router at `/api/admin`.

| Endpoint | Current source | Proposed source | Response impact |
|---|---|---|---|
| `GET /api/leagues/grouped` | `LeagueRepository.get_all_leagues`; grouping serializer reads `League.season` (`app/api/leagues.py:37-56`; `app/services/league_grouping_service.py:64-74`) | Same allowed League rows plus one batch of current season rows through the read service | Same groups, item fields, order, and type; `season` becomes current string or null. |
| `GET /api/leagues/{league_id}` | Cache or `LeagueRepository.get_by_id`; Pydantic reads `League.season` (`app/api/leagues.py:58-90`) | Same ID/allow-list validation, then map exact current row; provider fallback remains null until a season row is persisted | Same detail JSON, including timestamps; only `season` value source changes. |
| `GET /api/home` | `HomeService` fetches live-today, featured, and all allowed League rows; shared grouping serializer reads `League.season` (`app/api/home.py:10-12`; `app/services/home_service.py:17-56`) | One current-season batch for the union of selected IDs, then one mapping reused in all three sections | Same root keys and section layout; all entries get current string or null. |
| `POST /api/admin/leagues` | Returns `LeagueRegistrationResponse` from `League` (`app/api/admin_leagues.py:33-55`) | Use same read mapping for returned League ID after create/lookup | Same response schema; new League without a season row returns null. |
| `PATCH /api/admin/leagues/{league_id}` | Returns `LeagueSchema` from the ORM after visibility update (`app/api/admin_leagues.py:168-220`) | Map the current season for that ID before response serialization | Same schema and fields; `season` is consistent with public detail. |
| `GET /api/admin/allowed-leagues` | Partial projection of allowed ID, name, and country (`app/api/admin_leagues.py:109-112`; repository `:14-28`) | No change; it has no season field | No response impact. |
| `POST/DELETE /api/admin/allowed-leagues` | Returns only ID or operation message (`app/api/admin_leagues.py:115-165`) | No change | No season field to map. |
| SQLAdmin `/admin` UI | Current setup registers views for standings, matches, news, and ads; no League ModelView (`app/admin.py:72-82`) | No change | No League season response is exposed by this panel. |
| Standings, top-scorers, matches | Return the requested resource/Match season, not a League master `season` field | No change | Preserve match/competition season semantics. |

The central mapping must also be used by the home endpoint; its existing reuse of `LeagueGroupingService._serialize` makes it easy to miss if only the two `/api/leagues` routes are changed.

## 10. Redis cache strategy

### Existing keys and behavior

- Grouped response: `fover:leagues_grouped`, used by `GET /api/leagues/grouped`.
- Detail response: `fover:league:<league_id>`, used by `GET /api/leagues/{league_id}`.
- Both use `REDIS_TTL_LEAGUE_TEAM = 3600` seconds (`app/core/config.py:28-31`).
- `/api/home` currently has no League response cache.
- League sync queues detail and grouped deletion for after commit (`app/services/league_sync_service.py:60-80,174-212`). Registration and admin League patch also delete those entries after commit (`app/api/admin_leagues.py:48-55,203-220`).
- `LeagueSeasonSyncService` itself does not invalidate these keys. Fixture season upsert inserts/updates an unknown season with `current=None`; it does not select or change current status. `PlayerMasterRebuildService.resolve_scope(persist=True)` can update current flags, but no application call site was found in the current repository.

### Proposed cutover and ongoing invalidation

1. Use versioned response keys for the cutover, e.g. `fover:league_response_v2:<id>` and `fover:leagues_grouped_v2`. This prevents pre-fix cached null payloads from being returned after deployment without clearing Redis. Existing v1 keys expire under their current TTL.
2. Update cache reads, writes, and every invalidator to use the same v2 keys. Keep the one-hour TTL as a recovery bound, not as the primary freshness mechanism.
3. After any transaction that changes a League's current season commits, delete that League's detail key and the grouped key. Reuse the existing post-commit invalidation pattern where practical; never invalidate before commit. Rollback must not publish/delete as if the season change succeeded.
4. Ensure the main League sync's season changes invalidate both keys (it currently queues those keys while upserting the League). If the player-master rebuild path is ever enabled in runtime, add the same after-commit invalidation there.
5. The home endpoint remains uncached; no Redis invalidation is needed for it.
6. A cache deletion failure must be logged/monitored; TTL bounds stale results. A delete can race with an in-flight cache miss that fetched old DB state and then writes after deletion. If strict zero-staleness under concurrent transitions is a product requirement, add a generation/outbox protocol rather than claiming simple DEL is atomic with PostgreSQL. That stronger mechanism is outside this minimal design.

This treats cache as a delivery/freshness concern, not the root cause. The root cause remains reading the wrong column.

## 11. Database and migration impact

### Required for the response fix

- No new column.
- No new ORM relationship.
- No data backfill.
- No update of `leagues.season`.
- No migration is required to read `league_seasons`; the existing schema, FK, and parent index support the query.

### Recommended current-row integrity safeguard

Add a PostgreSQL partial unique index on `league_seasons(league_id) WHERE current IS TRUE`. It enforces **at most one** current row while allowing historical `false` rows and unverified `NULL` rows. It also provides a selective access path for the exact current-row lookup.

This is a separate schema migration, recommended because the current DB/model permits multiple current rows and the existing `(league_id, season)` unique constraint does not prevent them. The application must still validate reads; schema enforcement does not remove defensive handling requirements. It cannot ensure at least one current row.

Preflight the target database with a read-only query and stop the migration if duplicates exist:

```sql
SELECT league_id, COUNT(*) AS current_rows
FROM league_seasons
WHERE current IS TRUE
GROUP BY league_id
HAVING COUNT(*) > 1;
```

The inspected active database returned no duplicate groups. The migration must not silently choose, delete, or demote records in any environment. If another deployment has duplicates, resolve their ownership through an approved data decision before adding the constraint.

### Season-transition write consistency

When incoming provider data contains exactly one explicit `current=true`, update the other current row(s) for that League to `false` in the same transaction, then upsert the selected row. This avoids a unique-index violation if the provider's payload omits a previous season. If the payload contains no explicit current row, apply explicit false values to rows that were received, but do not blanket-clear omitted rows or guess a new current year. Continue rejecting payloads with multiple explicit current rows before writes.

## 12. Test strategy

No tests were run for this design-only task. Existing relevant tests include `tests/test_league_season_foundation.py` (provider current validation, fixture-created NULL current) and `tests/test_home_service.py` (grouping/order/response shape). `tests/test_api.py` currently covers grouped routing/filtering and admin League schema behavior.

| Case | Expected assertion | Suggested test location |
|---|---|---|
| One current plus multiple historical seasons | Only the true row's year is mapped | New `tests/test_league_read_service.py` |
| No current, but historical false rows | Mapping is `None`; never latest season | `test_league_read_service.py` |
| Current NULL | NULL row is not selected | `test_league_read_service.py` |
| Multiple current rows | Integrity exception; no arbitrary winner | `test_league_read_service.py` |
| No season rows / newly registered League | Mapping is `None`, no exception | `test_league_read_service.py` |
| Many IDs | One bulk season repository call; no per-League query | `test_league_read_service.py` |
| Grouped response | Same shape and fields; `season` uses mapped current value | Update `tests/test_api.py` |
| Detail response | Same schema/type; current value on DB path and fallback null when no season row | Update `tests/test_api.py` |
| Home response | `live_today`, `featured`, and country groups all use one shared mapping | Update `tests/test_home_service.py` |
| Admin registration and patch | `LeagueRegistrationResponse` / `LeagueSchema` retain fields and use same mapping | Update `tests/test_api.py` |
| Cache hit and miss | V2 keys; hit returns current payload; miss builds and caches mapped payload | Update `tests/test_api.py` or a focused cache/API test |
| Successful season transition | Previous current false, new current true in one transaction; after commit detail/group keys invalidated | Update `tests/test_league_season_foundation.py` and cache invalidation tests |
| Rollback | No successful cache invalidation for rolled-back season changes | Existing post-commit invalidation test or a focused test |
| Partial unique index | Migration metadata/DDL has unique `(league_id)` predicate `current IS TRUE` | Update `tests/test_league_season_foundation.py` or a migration-specific test |
| Response regression | All existing non-season fields, types, ordering, and nullability remain unchanged | `tests/test_api.py`, `tests/test_home_service.py` |

Integration tests should use a disposable test database or test transaction; do not run write tests against production data.

## 13. Performance and production safety

- **Query count:** one batched LeagueSeason query per response operation. Current routes already query allowed IDs and League rows separately; the proposed design adds a fixed query, not one query per League. Home fetches its three existing League sets and then performs one current-season query over their union.
- **Index use:** `league_seasons.league_id` is indexed, and the unique `(league_id, season)` index begins with `league_id`. The proposed partial unique index additionally covers current rows. Verify with `EXPLAIN (ANALYZE, BUFFERS)` against representative staging data before claiming a measurable improvement; no plan was captured for this design.
- **Async behavior:** explicit repository `await db.execute(...)` avoids implicit lazy-loading in async serializers. Keep serialization synchronous and use preloaded mapping.
- **Historical volume:** only current rows are returned by the batched lookup; do not eager-load every historical season for each League.
- **Concurrent syncs:** retain existing resource-lock orchestration where used and rely on the unique index as the database-level final guard. A uniqueness conflict should fail and roll back the transaction; it must not return a success-shaped partial response.
- **Transaction boundary:** repository/service writes do not commit independently. Keep the current-season demotion, upserts, and related League changes in one transaction; invalidate cache only after commit.
- **Provider payload completeness:** a payload with one explicit current row is adequate to select that row, but payloads with no explicit current row do not justify promoting the max year. Missing/incomplete provider data must not fabricate a current season.
- **Frontend compatibility:** the JSON shape and type stay constant, but null-to-string value semantics change. Confirm Flutter null handling and product expectations before rollout.
- **Data integrity response:** multiple-current state becomes an explicit server-side integrity error with logs/metrics, not a nondeterministic successful response.

## 14. Proposed implementation sequence

This is a future sequence only; nothing below was executed.

| Step | Files expected to change | Purpose / dependency | Verification |
|---|---|---|---|
| 1. Preflight | None | Run the duplicate-current SELECT in every target environment. Stop if duplicates exist; do not auto-correct. | Query returns no duplicate League IDs. Active audited DB currently returns none. |
| 2. Make sync transition atomic | `app/repositories/league_season_repository.py`, `app/services/league_season_sync_service.py` | Deploy transition logic before enforcing uniqueness: when exactly one provider season is explicitly current, demote any other current row in-transaction, then upsert the selected one. Preserve no-explicit-current behavior and reject multiple flags. | Unit tests for same-season update, transition when old row omitted, no-current, and rollback on duplicate payload. |
| 3. Add DB invariant | `app/models/league_season.py`; new Alembic revision | After the compatible sync code is deployed and sync writers are drained for the migration window, create a unique partial index on `league_id WHERE current IS TRUE`. Depends on Step 1 and Step 2. | Inspect generated DDL and `pg_indexes`; migration upgrade/downgrade on disposable DB. |
| 4. Add batched read | `app/repositories/league_season_repository.py`; new `app/services/league_read_service.py` | Return all `current=true` rows for a list of IDs without `LIMIT`; validate zero/one/many and create the mapping. | Repository query tests and service cardinality/query-count tests. |
| 5. Integrate every response path | `app/api/leagues.py`, `app/services/league_grouping_service.py`, `app/services/home_service.py`, `app/api/admin_leagues.py` | Use mapping in grouped/detail/home/admin response projections; leave other fields untouched. | Route and service regression tests; confirm home and grouped values agree. |
| 6. Version and invalidate caches | `app/api/leagues.py`, `app/api/admin_leagues.py`, `app/services/league_sync_service.py`, season-sync write orchestration, cache tests | Use v2 grouped/detail keys; update invalidators; delete affected keys after commit for authoritative current changes. Include any runtime-enabled season writer. | Cache hit/miss tests, commit/rollback ordering tests, and key-name audit. No global Redis flush. |
| 7. Test complete API behavior | `tests/test_league_read_service.py` (new), `tests/test_api.py`, `tests/test_home_service.py`, `tests/test_league_season_foundation.py` | Cover edge cases, fields, all routes, cache, and transition. | Targeted test suite plus type/lint checks used by the repository. |
| 8. Runtime verification | Staging Docker API/PostgreSQL/Redis only | Verify schema index, responses, season source, cache invalidation, and transitions against staging data. Do not trigger provider calls against production. | Read-only GETs and SELECTs after a controlled staging sync; compare API season to one current row. |
| 9. Production rollout | Deployment/migration runbook (future) | Confirm Step 2 sync compatibility is deployed, pause/drain season writers, apply the migration, then deploy response mapping and v2 cache keys. Resume writers after health checks. | Health check, read-only duplicate/current queries, sample allowed detail/grouped/home responses, cache hit verification. |

## 15. Risks and rollback strategy

| Risk | Mitigation |
|---|---|
| Consumers expect `season` to remain null | Confirm Flutter decoding/product semantics; retain optional string and exact JSON structure; communicate null-to-current-year semantic change. |
| Multiple current rows exist in an environment | Preflight query; abort migration if duplicates exist; service fails explicitly rather than picking one. |
| Season sync receives incomplete seasons | Do not select max year or clear current without an explicit authoritative signal; only transition on exactly one explicit current row. |
| Cache entries remain stale | Version detail/group keys on cutover; invalidate both after commit on every authoritative current-season write; retain TTL fallback. |
| Cache deletion races an in-flight read | Acknowledge bounded stale window under simple DEL + TTL; use a generation/outbox design only if strict zero-staleness is required. |
| New/unseasoned League has no current row | Return null; do not provider-fetch or infer as part of response mapping. |
| Index creation changes future write behavior | Test all sync paths with transition order; uniqueness violation must roll back and be observable. |
| Rollback reintroduces old cache semantics | Do not reuse v1 keys after rollback; use a new cache namespace/version for the rollback build. Dropping the partial index is a separate approved operation and again permits duplicates. |

Rollback of the application can restore the old response code, but then it will again read `leagues.season` and return null. Do not roll back to pre-transition sync code while retaining the partial unique index unless that code is proven compatible with the constraint. Any application/index rollback must be coordinated; dropping the index is a separate approved operation and again permits duplicates. Do not drop it automatically as part of code rollback.

## 16. Evidence gaps and unresolved decisions

1. No Flutter/Dart source is present in this backend workspace, so client decoding behavior and whether clients treat null specially are unknown.
2. No external API contract or product requirement was available to prove that the existing `season` key is formally defined as “current season.” That is the desired semantics in this design because the task explicitly asks to expose authoritative current season while preserving the field.
3. The provider completeness contract for its `seasons` array was not independently verified. The proposed sync transition handles an explicit single current flag and avoids guessing when none is present.
4. The active database had no multiple-current rows, and the `current IS NULL` row count was zero. Edge-case behavior is therefore supported by schema/code inspection and proposed tests, not live examples.
5. The active API `/api/home` GET was verified; no other client environment was available.
6. No query plan or production-scale benchmark was run. Existing indexes and fixed query count support the design, but latency should be measured in staging.
7. The worktree contains pre-existing modifications, including the LeagueSeason sync/repository files. This design changed none of them and does not claim their local edits' history or ownership.

## 17. Final design verdict

### **DESIGN COMPLETE WITH EVIDENCE GAPS**

The root cause, existing code paths, current-season data, schema limitations, endpoint impact, cache keys, and existing sync behavior were verified. A single authoritative rule is defined: return the one `LeagueSeason` row with `current IS TRUE`; return null when none exists; report an integrity failure rather than select arbitrarily when multiple exist. The design preserves the response key, nullability, type, and structure, and covers grouped, detail, home, and admin League responses.

The remaining evidence gaps concern Flutter compatibility, external API contract, and provider payload completeness. They do not block the technical design, but should be resolved before implementation/rollout. **This deliverable authorizes no implementation.**
