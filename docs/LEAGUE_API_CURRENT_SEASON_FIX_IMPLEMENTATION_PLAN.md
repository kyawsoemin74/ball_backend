# League API Current-Season Fix — Implementation Plan

**Status:** Planning only; no implementation authorized or performed
**Prepared:** 2026-12-05
**Design authority:** [LEAGUE_API_CURRENT_SEASON_FIX_DESIGN.md](LEAGUE_API_CURRENT_SEASON_FIX_DESIGN.md)

This plan follows the approved design. It does not change application code, database records, migrations, or Redis. Any behavior not specified by the approved design is identified as an unresolved decision rather than assumed.

## 1. Executive Summary

Public League payloads currently serialize `leagues.season`, while the authoritative current-season value is stored separately in `league_seasons`. The legacy column is `NULL` for all 1,254 League records in the audited Docker database; the five allowed Leagues have valid current-season rows. The confirmed result is `season: null` in grouped, detail, and `/api/home` payloads even when a current season exists.

Implement the fix by adding one batched `league_seasons` read, sharing its result across each response path, and continuing to serialize the existing optional string field named `season`. The service must fail fast with HTTP 500 for duplicate current rows or invalid current-season data; no row may be selected, guessed, normalized, or substituted. A missing current row remains a successful response with `season: null`. Validate current-season data on cache hits as well as misses so a previously valid cached payload cannot hide newly detected integrity violations. Version the affected Redis keys so old null-season payloads are not served after deployment. Add the optional partial unique index only after the migration graph and preflight are verified.

The approved design identifies the relevant public and admin response paths as League Detail, Grouped/List, Home, and Admin registration/update responses. `GET /api/admin/allowed-leagues` currently returns no `season` property and is not to be expanded merely for this fix.

## 2. Current Evidence and Constraints

### 2.1 Verified source behavior

- [`LeagueGroupingService.build_groups`](../app/services/league_grouping_service.py) builds grouped output; its `_serialize` method currently reads `league.season`.
- [`HomeService.get_home_payload`](../app/services/home_service.py) independently retrieves live-today, featured, and all League collections. It delegates serialization to `LeagueGroupingService._serialize`, so those collections and country groups need the same current-season mapping.
- [`GET /api/leagues/grouped` and `GET /api/leagues/{league_id}`](../app/api/leagues.py) cache and return League data. Grouped output uses `LeagueGroupingService`; detail output uses `LeagueSchema.from_orm`.
- [`LeagueBase.season` and `LeagueRegistrationResponse.season`](../app/schemas/league.py) are already `Optional[str]`; retain the property name, type, and payload shape.
- [`LeagueSeasonRepository.get_current_season`](../app/repositories/league_season_repository.py) applies ordering and `LIMIT 1`; it must not be used by the new multi-League lookup because that would conceal duplicate current rows.
- [`LeagueSeasonSyncService.sync_league_seasons`](../app/services/league_season_sync_service.py) already rejects multiple current seasons in one provider payload. Its fixture-facing `upsert_season` path can receive `current=None`.
- [`LeagueSyncService`](../app/services/league_sync_service.py) queues detail and grouped cache invalidation after commit. Admin League routes and identity recovery have additional direct invalidation call sites.

### 2.2 Verified database evidence

Read-only inspection of the active Docker database found:

- The database revision marker is `20261202_squad_auto_sync`.
- The existing `league_seasons` table has a nullable `current` flag and unique `(league_id, season)` identity; it has no unique-current partial index.
- Current-flag distribution was 5 true, 65 false, and 0 null.
- A query for League IDs with more than one `current IS TRUE` row returned no rows.
- The legacy `leagues.season` field was null on all 1,254 League rows in the prior audit; valid current 2026 rows exist for the five allowed Leagues.

These are a database snapshot, not a guarantee about data at implementation or deployment time. Repeat the read-only preflight immediately before any proposed index migration.

### 2.3 Newly approved fail-fast decisions

These decisions are binding implementation requirements:

- More than one row with `current IS TRUE` for a League is a data-integrity violation. The service raises a typed domain error with code `MULTIPLE_CURRENT_SEASONS`; the API returns HTTP 500 with a stable, non-sensitive error body. It must not choose a row by ordering or return a successful response.
- A selected current row is validated before its season is returned. Invalid year data, invalid/non-parseable supplied dates, or `start_date > end_date` is a data-integrity violation. The service raises a typed domain error with code `INVALID_CURRENT_SEASON_DATA`; the API returns HTTP 500 and does not fall back to `leagues.season` or another season.
- No row with `current IS TRUE` is not an error. It returns HTTP 200 with `season: null`, whether historical rows exist or the League has no season rows.
- Diagnostics are logged internally, not returned in the public error body. Duplicate logs include local League ID, number of current rows, their season values and record IDs, endpoint/operation, and an ISO-8601 UTC timestamp. Invalid-data logs include League ID, current row ID, invalid field, safe reason, endpoint/operation, and an ISO-8601 UTC timestamp. Do not expose SQL, raw database diagnostics, or stack traces to API clients.
- Service validation is shared. Routes only translate the domain errors through a common handler; validation must not be copied into each API route.

### 2.4 Worktree and migration-graph constraints

The worktree is already dirty. In particular, preserve and integrate the existing local changes in:

- [`league_season_repository.py`](../app/repositories/league_season_repository.py): an upsert with `current=None` omits `current` from conflict updates.
- [`league_season_sync_service.py`](../app/services/league_season_sync_service.py): a `current=None` fixture discovery is treated as unknown and does not overwrite existing authoritative current metadata.
- [`test_league_season_foundation.py`](../tests/test_league_season_foundation.py): tests cover that null-current preservation.

Do not revert, replace, or broaden these unrelated working-tree changes. The Alembic CLI was unavailable during the prior planning inspection, so the local migration-script head graph could not be verified. The live revision marker above is verified; `down_revision` for any new migration remains subject to confirming the local graph in the project’s normal Python environment. No migration has been created or run.

## 3. File-by-File Change Plan

| File | Existing function/class | Required change | Reason and dependency | Risk |
|---|---|---|---|---|
| [`app/repositories/league_season_repository.py`](../app/repositories/league_season_repository.py) | `LeagueSeasonRepository` | Add a batched method such as `list_current_by_league_ids(db, league_ids)` that selects rows where `league_id IN (...)` and `current IS TRUE`, returning all matching rows without ordering/limiting away duplicates. Empty input should return an empty result without issuing SQL. Keep the existing `get_current_season` behavior for its existing callers. Preserve the current dirty `current=None` upsert changes. | Foundation for the shared read service; use existing async SQLAlchemy `select` conventions. | Incorrect filtering or accidental one-row-per-league selection could hide integrity violations. |
| **New:** `app/services/league_read_service.py` | New `LeagueReadService` | Add a method that calls the repository once, groups rows by local `league_id`, and returns `dict[int, str]` only after validating each current row. More than one row raises a typed `MULTIPLE_CURRENT_SEASONS` domain error carrying safe diagnostic fields. A malformed year, invalid/non-parseable supplied date, or `start_date > end_date` raises a typed `INVALID_CURRENT_SEASON_DATA` domain error. No match means no mapping entry (serialized as `None`). | Shared duplicate detection and data validation for every endpoint; depends on the repository method. | Any fallback, normalization-as-repair, or swallowed domain error could return misleading data. |
| [`app/services/league_grouping_service.py`](../app/services/league_grouping_service.py) | `build_groups`, `_serialize` | Accept a current-season mapping and pass it to `_serialize`; set output `season` from `mapping.get(league.league_id)`, not `league.season`. Preserve ordering, group names, all other serialized fields, and output shape. | Used by grouped League API and by Home country groups. Depends on the shared mapping being supplied. | Direct callers/tests must be updated; do not retain a fallback to the legacy field. |
| [`app/services/home_service.py`](../app/services/home_service.py) | `HomeService.__init__`, `get_home_payload`, `_serialize` | Inject/use `LeagueReadService`. After loading live-today, featured, and all-league lists, form the unique union of their local League IDs and perform one current-season lookup. Pass that mapping to the grouping service and Home direct-list serialization. Continue returning `live_today`, `featured`, and `countries` as today. | `/api/home` has three response collections plus grouped country output; all must share one batched result. | Omitting an ID from the union could leave a Home sub-list with stale/null season data. |
| [`app/api/leagues.py`](../app/api/leagues.py) | `get_grouped_leagues`, `get_league_details` | Resolve and validate current seasons on both cache hits and misses. On a grouped cache hit, filter by allowed IDs, batch-resolve every League ID in the retained payload, and overlay each `season`; on a miss, use the same mapping before caching. On detail hits/misses, resolve the one local League ID and overlay `season`; also do this after the existing provider fallback/upsert path and commit. Preserve allowed-League checks, fallback behavior, and response schemas. | Public grouped and detail paths. Depends on repository/service and grouping changes. A current-season query on each response is required so cached data cannot hide a newly invalid or duplicate current row. | Cache-hit validation adds one current-season query per request, but avoids N+1 queries and prevents stale cached season values from bypassing validation. |
| [`app/api/admin_leagues.py`](../app/api/admin_leagues.py) | `register_league`, `patch_admin_league` | Before returning `LeagueRegistrationResponse` or `LeagueSchema`, retrieve and validate the current-season mapping for the returned local League ID and override `season`. Keep transaction handling and commit-before-invalidation ordering. Ensure the registration route’s broad exception handling re-raises these typed domain errors to the common handler rather than replacing their codes. Do not add a season field to `/allowed-leagues`. | Approved Admin response paths, distinct from public serializers. Depends on `LeagueReadService` and common API error handling. | Registration may create a League with no seasons; it must retain `season: null`. A broad catch must not mask integrity errors. |
| [`app/services/league_season_sync_service.py`](../app/services/league_season_sync_service.py) | `sync_league_seasons` | Review the write transition against the partial unique index. When provider data identifies a new current season, ensure other `current IS TRUE` rows for that League are made false in the same transaction before/with the new current upsert. Keep the existing rejection of multiple current seasons in one provider payload and preserve null-current fixture behavior. Coordinate clearing via a repository method rather than embedding ad hoc SQL in the service. | Necessary if the optional database invariant is installed; must preserve the dirty null-current behavior. | Update ordering, transaction boundaries, or concurrent syncs could cause an index violation or temporarily leave no current row. |
| [`app/repositories/league_season_repository.py`](../app/repositories/league_season_repository.py) | `upsert_one` plus new write helper if required | If implementing the index, add a narrowly scoped repository operation to clear other true-current rows for the League. It must run in the same caller-owned transaction as the target-season upsert and must not commit. | Supports the sync transition above and retains repository transaction ownership. | Incorrect scope could clear another League’s current season; it must filter by local `league_id`. |
| [`app/models/league_season.py`](../app/models/league_season.py) | `LeagueSeason.__table_args__` | If the optional index is approved for implementation, declare a partial unique index on `league_id` with predicate `current IS TRUE`, matching the migration’s name and predicate. | Keep model metadata aligned with the actual schema. | SQLAlchemy/PostgreSQL predicate mismatch can cause metadata/schema drift. |
| **New Alembic migration** under `alembic/versions/` | New revision | Create the partial unique index on `league_seasons(league_id) WHERE current IS TRUE`; downgrade drops only that index. Set `down_revision` only after verifying the actual local migration graph. | Optional database safeguard in the approved design; not required for batched reads. | Pre-existing duplicates make index creation fail; an incorrect revision link can break deployments. |
| [`app/services/league_sync_service.py`](../app/services/league_sync_service.py) | `_LEAGUES_GROUPED_CACHE_KEY`, `_queue_league_cache_invalidation` | Change detail and grouped invalidation keys to the same v2 keys used by API reads. Preserve existing post-commit handling and synchronous fake-session behavior. | Prevent stale v2 data after master/season synchronization. | A read/write key mismatch leaves stale responses until TTL expiry. |
| [`app/services/league_identity_recovery_service.py`](../app/services/league_identity_recovery_service.py) | `LeagueIdentityRecoveryService._recover_locked` | Update its post-commit detail/grouped invalidation keys to v2. Preserve existing exception logging and transaction behavior. | This is another confirmed invalidation path. | Missed invalidation can leave a v2 detail/group payload stale after identity recovery. |
| [`app/api/admin_leagues.py`](../app/api/admin_leagues.py) | Cache invalidation in `register_league`, `create_allowed_league`, `patch_admin_league` | Use the v2 detail/grouped keys consistently in existing invalidation sites. Preserve after-commit timing and current logging behavior. | Admin writes can affect cached payloads or membership. | Grouped creation invalidation or detail invalidation may be missed during the key change. |
| [`app/main.py`](../app/main.py) | Exception handlers | Register one narrow handler for the typed current-season integrity errors. Return HTTP 500 and a stable, non-sensitive JSON error body containing the approved `error_code` and generic message only. Log safe structured diagnostics once, with request path/operation and UTC timestamp; never include SQL or diagnostics in the public body. | Consistent propagation from the shared service across all response paths. | A broad handler could expose internals, double-log, or mask unrelated failures. |
| [`tests/test_league_season_foundation.py`](../tests/test_league_season_foundation.py) | Existing sync/repository tests | Extend coverage for batched lookup and season transitions without removing current dirty null-current tests. | Protects existing non-authoritative fixture discovery behavior. | Rewriting existing tests could hide a regression in the current dirty change. |
| [`tests/test_league_grouping_service.py`](../tests/test_league_grouping_service.py), [`tests/test_home_service.py`](../tests/test_home_service.py), [`tests/test_api.py`](../tests/test_api.py) | Existing grouping/Home/API tests | Supply current-season mappings in fakes; assert every response path uses the mapping and preserves the payload shape. Add endpoint coverage for detail DB and fallback cases and grouped output. | Covers independent serializers and routing. | Tests that only assert non-null season may miss response-shape regressions. |
| [`tests/test_admin_league_registration.py`](../tests/test_admin_league_registration.py), [`tests/test_api.py`](../tests/test_api.py) | Registration and admin route tests | Add route-level assertions for the current season on registration and patch responses, including no-season behavior. Keep the registration service unit tests’ identity/provider scope unchanged. | Admin serialization is separate from public grouped/detail serialization. | Mocking only the service may fail to exercise response serialization. |
| [`tests/test_admin_allowed_league_authorization.py`](../tests/test_admin_allowed_league_authorization.py), [`tests/test_display_order_priority.py`](../tests/test_display_order_priority.py) | Cache invalidation assertions | Update expected v1 key strings to the exact v2 keys, asserting invalidation still occurs after commit. | These tests currently assert old detail/grouped keys. | Updating expectations without testing ordering could weaken transaction guarantees. |

### 3.1 Files expected to remain untouched

Unless implementation inspection reveals a direct dependency not captured here, leave these unchanged:

- [`app/schemas/league.py`](../app/schemas/league.py): existing `season: Optional[str]` contract is already correct.
- [`app/models/league.py`](../app/models/league.py): the legacy field remains present for compatibility; do not repurpose or backfill it.
- [`app/api/home.py`](../app/api/home.py): it delegates to `HomeService`; no route/schema contract change is needed.
- [`app/cache.py`](../app/cache.py): existing cache helpers and TTL behavior suffice; version the key arguments at the League call sites.
- [`app/services/league_service.py`](../app/services/league_service.py): provider registration/upsert logic is not the source of the response bug.
- [`app/services/football.py`](../app/services/football.py), Fixture/Match sync code, and `LeagueSeason` read helpers not used by these response paths.
- `GET /api/admin/allowed-leagues` implementation and response shape.
- Flutter/client files; none were found in this backend workspace. Client compatibility beyond the observed JSON contract remains unverified.

## 4. Ordered Implementation Sequence and Dependencies

### Step 0 — Establish implementation baseline

1. Review the working-tree diff before editing; preserve pre-existing changes, especially the null-current season behavior listed in §2.4.
2. Confirm current schema and migration-script graph in the project environment. Read the migration head(s) and verify that the active database marker is a valid ancestor.
3. Rerun read-only duplicate-current and schema checks against the intended database. Do not proceed with index creation if duplicates are found.
4. Confirm the existing supported-year business rule used by `normalize_season`; do not invent a finite upper bound if none exists.

**Depends on:** none.
**No writes:** all baseline checks are read-only.

### Step 1 — Add batched current-season repository read

Implement the repository query returning all current rows for a set of local League IDs. Do not call `get_current_season` in a loop and do not use `LIMIT 1`. The returned rows must retain enough information to detect multiple current seasons.

**Depends on:** Step 0.
**Acceptance:** one SQL query for any non-empty input; zero queries for empty input; no hidden duplicate selection.

### Step 2 — Add shared current-season read service and explicit duplicate signal

Add a small `LeagueReadService` that converts repository rows into `dict[league_id, season]` only after validation. It must:

1. Count `current IS TRUE` rows first. If there are multiple, raise `MULTIPLE_CURRENT_SEASONS` before attempting single-row validation, retaining the count, all row IDs, and season values for internal diagnostics.
2. Validate the selected season string using the existing supported-year rule (currently `normalize_season`: positive ASCII-digit integer). Validation must not rewrite the stored value; if normalization would change the value, treat it as invalid rather than returning a normalized substitute.
3. Validate each supplied date as a valid/parseable date. Missing optional dates remain acceptable. If both dates exist, reject `start_date > end_date`.
4. Raise `INVALID_CURRENT_SEASON_DATA` with the League ID, current row ID, invalid field, and safe reason when validation fails.
5. Treat `current IS NULL` and `current IS FALSE` as non-current. No matching row means no mapping entry, not an error and not a historical fallback.

The service must not repair or mutate a row during a read. Domain errors carry only the safe fields needed for structured logging; a common handler logs the failure once and translates it to HTTP 500. No route may catch and convert the error to null or another success-shaped response.

**Depends on:** Step 1.
**Acceptance:** one valid current gives its unchanged stored string; no current gives no mapping entry; duplicates and invalid current data raise their respective typed errors; no-season League is represented as missing from the mapping.

### Step 3 — Integrate grouped and Home serializers

1. Change `LeagueGroupingService.build_groups` / `_serialize` to use the provided map.
2. In `HomeService.get_home_payload`, collect unique IDs across live-today, featured, and all-league result sets and query once.
3. Pass the same map to both direct Home lists and the `countries` grouping.
4. Retain the current sorting and grouping semantics.
5. Keep the current-season resolver outside any fallback that handles unrelated Home data; integrity errors must propagate to the common HTTP 500 handler.

**Depends on:** Step 2.
**Acceptance:** every League occurrence in a single Home response gets the same season; no duplicate repository lookup per League.

### Step 4 — Integrate public League APIs

1. Grouped route: after filtering allowed Leagues, batch-resolve and validate current seasons on cache hits and misses. On a hit, overlay validated `season` values onto the cached payload; on a miss, pass the map to `build_groups` before caching.
2. Detail route: resolve and validate the local League ID on cache hits and misses, overlaying `season` on a cached payload rather than returning its old value. Preserve the existing provider-fallback side effects and commit order, then use the same resolver.
3. Change the grouped/detail read and write cache keys to v2.
4. Let the common exception handler translate typed integrity errors into HTTP 500 responses. Do not cache an invalid/ambiguous result and do not return a prior cache value after current-season validation fails.
5. Keep response models, field names, types, filtering, and all unrelated fields unchanged. The approved 500 behavior for data-integrity violations is the explicit exception to preserving existing status behavior.

**Depends on:** Steps 2–3.
**Acceptance:** a valid current season returns HTTP 200 with its value; no current row returns HTTP 200 with `season: null`; duplicate or invalid current data returns HTTP 500 with the corresponding stable code. Cached response fields retain their contract, but cached `season` is always replaced by a fresh validated result.

### Step 5 — Integrate Admin response paths and all cache invalidators

1. Map and validate current season for `register_league` and `patch_admin_league` responses.
2. Do not change `/allowed-leagues` because its response has no season field.
3. Change all affected detail/grouped invalidation call sites in `admin_leagues.py`, `LeagueSyncService`, and `LeagueIdentityRecoveryService` to the exact v2 read keys.
4. Preserve invalidation-after-commit behavior and existing best-effort logging.
5. Ensure typed current-season errors are not swallowed by route-level broad exception handling and reach the common HTTP 500 handler.

**Depends on:** Steps 2 and 4.
**Acceptance:** admin responses follow the same 200/null versus 500/error-code rules; every v2 cache write has matching v2 invalidation.

### Step 6 — Implement optional current uniqueness safeguard, if approved

This step is separate from fixing the API read and can be omitted if the approved design’s index remains optional or the migration graph/preflight is not ready.

1. Add model metadata and a new Alembic revision for `UNIQUE (league_id) WHERE current IS TRUE`.
2. Before enabling the index, update `sync_league_seasons` so the target season transition clears other current rows within the same caller-owned transaction.
3. Preserve current `None` handling for fixture-discovered seasons; they must not clear or replace the authoritative current season.
4. Run the preflight query immediately before migration and stop if any duplicate group is returned.
5. In deployment, apply the migration only through the project’s normal controlled migration process; this plan authorizes no migration execution.

**Depends on:** Steps 0 and 1; Step 2 can be deployed independently of the index.
**Acceptance:** sync transition succeeds with one current season; historical seasons remain; null-current fixture updates do not alter the current flag.

### Step 7 — Focused regression tests and rollout

Run the focused tests listed in §7, then the project’s normal relevant test suite. Deploy application code using v2 reads/writes first; no Redis flush is required. If the optional migration is selected, follow the approved deployment ordering after source transition behavior and preflight are verified. Confirm that cache hits still perform current-season validation, that integrity errors bypass successful cache writes, and that every managed authoritative season mutation invalidates v2 entries after commit.

**Depends on:** Steps 1–6 as applicable.
**Acceptance:** all endpoint and service cases in §7 pass, and normal deployment health checks succeed.

## 5. Endpoint-by-Endpoint Contract

| Path | Current construction | Planned season source | No current row | Duplicate current rows |
|---|---|---|---|---|
| `GET /api/leagues/{league_id}` | `LeagueSchema.from_orm` on DB path; provider upsert then schema on fallback. | `LeagueReadService` lookup by local League ID on both paths and on cache hits. | HTTP 200; response field remains present as `null`. | HTTP 500; `MULTIPLE_CURRENT_SEASONS` for duplicates or `INVALID_CURRENT_SEASON_DATA` for invalid data. |
| `GET /api/leagues/grouped` | `LeagueGroupingService.build_groups` serializes each ORM League. | One batch map for returned Leagues on cache hits and misses, used by `_serialize`. | HTTP 200; `season: null`; group and League remain in output. | HTTP 500 for the affected request with the corresponding stable error code; no partial successful payload. |
| `GET /api/home` | `HomeService` loads live, featured, all; grouping service builds countries. | One lookup for unique IDs across all result sets; same validated map passed to every serializer. | HTTP 200; `season: null` for the affected League entries. | HTTP 500 for the affected request with the corresponding stable error code; no mixed or partial successful payload. |
| `POST /api/admin/leagues` | `register_league` returns the registration response model. | Lookup by returned local League ID before response serialization. | Existing success status (201 for creation, 200 for idempotent existing registration); `season: null`. | HTTP 500 with the corresponding stable error code; route-level broad handling must not mask it. |
| `PATCH /api/admin/leagues/{league_id}` | Returns `LeagueSchema` after commit and refresh. | Lookup by local League ID and override serialized season. | HTTP 200; `season: null`. | HTTP 500 with the corresponding stable error code. |
| `GET /api/admin/allowed-leagues` | `AllowedLeagueService.list_allowed_leagues` partial admin projection. | No change; it currently has no season field. | Not applicable. | Not applicable. |

The `season` property remains an optional string everywhere it already exists. The implementation must not add, remove, rename, or change the type of response fields. For integrity failures, the common handler returns HTTP 500 with a minimal stable shape such as `{"detail":{"error_code":"MULTIPLE_CURRENT_SEASONS","message":"Current season data is inconsistent"}}`; use the corresponding `INVALID_CURRENT_SEASON_DATA` code and a generic message for invalid values. The code is safe to expose because it contains no row details. Never expose record IDs, season values, raw values, SQL, stack traces, or internal exception text in that response.

## 6. Redis Cache Plan

### 6.1 Versioned keys

Use the approved v2 namespace consistently:

- Grouped response: `make_cache_key("leagues_grouped_v2")` → `fover:leagues_grouped_v2`.
- League detail response: `make_cache_key("league_response_v2", league_id)` → `fover:league_response_v2:<id>`.

The exact generated key should be asserted in focused tests. Do not change unrelated top-scorer cache keys.

### 6.2 Read/write and invalidation call sites

- Reads/writes: `get_grouped_leagues`, `get_league_details`.
- Grouped invalidation: `LeagueSyncService`, `register_league`, `create_allowed_league`, and `LeagueIdentityRecoveryService`.
- Detail invalidation: `LeagueSyncService`, `register_league`, `patch_admin_league`, and `LeagueIdentityRecoveryService`.

The API read key and every corresponding invalidation key must match exactly. Preserve existing commit-before-invalidation semantics. Season sync reached through `LeagueSyncService` already participates in its League-level invalidation path; verify that a current-season-only change still invalidates v2 after commit. Fixture discoveries with `current=None` do not change authoritative current data and must not be made a new invalidation/authority path. Any independently invoked authoritative season writer must invalidate the affected v2 entries after commit.

### 6.3 Stale entries and deployment

The new code reads only v2 keys, so pre-deployment v1 payloads containing `season: null` are not served by the updated endpoints. Existing v1 keys are left untouched and expire under the existing `settings.REDIS_TTL_LEAGUE_TEAM` TTL. Do not flush Redis or delete keys globally. Keep TTLs unchanged.

Every affected cache hit must still call `LeagueReadService` before returning: grouped responses validate all retained League IDs in one batch, while detail responses validate their one League ID. Overlay the freshly validated season (including `None`) onto the cached response. This intentional read is required so a valid-but-old v2 response cannot hide a duplicate or invalid current row that now exists in PostgreSQL. It remains one batched query per grouped/Home response, not an N+1 query. Cache misses follow the same validation before cache writes. If validation raises, return HTTP 500 and do not write or return a successful cached response.

Continue invalidating v2 entries after all application-managed authoritative season changes. Direct database edits that bypass application invalidation are still detected on the next request because cache hits revalidate against PostgreSQL. Cache read/write failures follow existing cache-helper behavior, but a cache failure must not bypass database validation or turn a domain integrity error into success.

## 7. Test Plan

Inspect and extend the existing tests rather than introducing a separate test framework.

### 7.1 Repository/service tests

Add focused tests, preferably in `test_league_season_foundation.py` or a new `test_league_read_service.py`, for:

1. Empty ID set performs no repository query.
2. Many League IDs use one batched repository call.
3. Exactly one current row maps to its season.
4. `current=False` and `current=None` rows are excluded.
5. Historical-only and no-season Leagues yield no mapping entry.
6. A valid season value returns unchanged after validation; an invalid, unsupported, or non-canonical value raises `INVALID_CURRENT_SEASON_DATA` rather than being normalized.
7. Malformed supplied date values raise `INVALID_CURRENT_SEASON_DATA`; missing optional dates are accepted; `start_date > end_date` raises the same error.
8. Exactly two and more than two current rows each raise `MULTIPLE_CURRENT_SEASONS`; assert diagnostic data includes all relevant record IDs and season values.
9. Preserve existing sync tests for multiple current seasons in provider data and `current=None` fixture upserts.
10. If the optional index is implemented, test that the sync transition demotes the prior current row and leaves exactly one current row without repository-owned commit.

### 7.2 Serialization and endpoint tests

- `test_league_grouping_service.py`: use a supplied map; prove that a legacy `League.season` value does not override the map, and missing map entries serialize as null.
- `test_home_service.py`: assert one current-season read for the union of live, featured, and all League IDs; assert the same authoritative value in `live_today`, `featured`, and `countries`.
- `test_api.py`: grouped and detail routes return HTTP 200 with the exact current season for valid data, and HTTP 200 with `season: null` for no current row, including when only historical rows exist. Cover both detail DB and provider-fallback paths; preserve allow-list behavior and existing 404 behavior.
- `test_home_service.py` and route-level Home tests: prove the same current-season behavior and error code as public League endpoints.
- `test_admin_league_registration.py` and/or route-level tests in `test_api.py`: registration and patch responses use the same validation and status rules; registration with no current row remains successful with null.
- Parameterize endpoint integrity tests across grouped, detail, Home, registration, and patch paths. For exactly two and more than two current rows, assert HTTP 500, `MULTIPLE_CURRENT_SEASONS`, and no arbitrarily selected season.
- For invalid year, malformed supplied date (where the DB/schema permits it or via a repository fixture), and `start_date > end_date`, assert HTTP 500, `INVALID_CURRENT_SEASON_DATA`, no legacy fallback, and no alternative season.
- Assert the public error body contains only the stable code and generic message, not record IDs, season values, raw values, SQL, stack traces, or internal exception text. Assert structured logs contain the required diagnostic fields and endpoint/operation timestamp.

### 7.3 Cache and transaction tests

- Update assertions in `test_admin_allowed_league_authorization.py` and `test_display_order_priority.py` to exact v2 keys.
- Assert invalidation happens only after successful commit and does not happen after commit failure.
- Add coverage for League sync and identity recovery invalidating both v2 key families.
- Verify grouped/detail cache reads never consult the old v1 key; retain existing TTL values.
- Seed a previously valid v2 cache payload, then make the repository return duplicate or invalid current data; assert the endpoint validates on the cache hit, returns HTTP 500 with the correct code, does not return the cached success, and does not cache an error response.
- Seed a cached season that differs from the current valid DB row; assert the cache-hit response overlays the current season. Seed no current row and assert the overlay is null.
- Assert application-managed current-season changes invalidate v2 keys after commit; a failed invalidation must be logged, and subsequent reads must still validate against the database.
- Preserve `test_cache_hardening.py` expectations for existing Redis failure behavior.
- Retain `test_transaction_ownership.py` transaction ownership guarantees; repository methods must not commit.

### 7.4 Validation commands

Use the project’s established test runner and smallest relevant selectors first, then the project test suite for affected API/services. The exact commands should be selected from the current project environment during implementation. Do not run migration commands as part of this planning task.

## 8. Edge Cases and Approved Fail-Fast Rules

| Case | Approved/verified behavior | Implementation requirement or unresolved decision |
|---|---|---|
| Exactly one valid `current IS TRUE` row | HTTP 200 and return the stored, validated season string unchanged. | Validate year and any supplied dates in `LeagueReadService`; never normalize or repair during a read. |
| No current row | HTTP 200 and `season: null`; do not substitute a historical season. | Fully specified; this is not an integrity failure. |
| `current IS NULL` | It is not current. | Fully specified; preserve the existing fixture-discovery behavior. |
| Historical rows but no current row | HTTP 200 and null. | Fully specified; do not select the latest historical season. |
| No `league_seasons` rows | HTTP 200 and null. | Fully specified; do not treat absence alone as invalid. |
| Exactly two current rows | HTTP 500, code `MULTIPLE_CURRENT_SEASONS`. | Raise a typed service error; do not choose either row. |
| More than two current rows | HTTP 500, code `MULTIPLE_CURRENT_SEASONS`. | Same behavior; diagnostics include count, all relevant record IDs, and season values. |
| Invalid/unsupported/non-canonical season value | HTTP 500, code `INVALID_CURRENT_SEASON_DATA`. | Validate using the existing supported-year rule and reject rather than normalize or substitute. No finite upper bound is currently identified; confirm any additional supported range before implementation. |
| Invalid or unparseable supplied date | HTTP 500, code `INVALID_CURRENT_SEASON_DATA`. | Log the invalid field and safe reason; test with repository fixtures if PostgreSQL's date type prevents malformed persisted values. |
| `start_date > end_date` | HTTP 500, code `INVALID_CURRENT_SEASON_DATA`. | Reject before serialization; absent optional dates remain acceptable. |
| Old Redis response has `season: null` | Versioned keys are recommended. | Read v2 only; do not clear v1 keys; let existing TTL expire. |
| Same League appears in multiple Home collections | All outputs should reflect one response-consistent current-season read. | Deduplicate IDs for the query and apply the same map everywhere. |
| A previously valid v2 cache entry exists when DB data becomes invalid | A cache hit must not bypass validation. | Resolve current-season rows from PostgreSQL before returning every cached grouped/detail response; overlay the current valid value or null. On duplicate/invalid data return HTTP 500 and do not return/cache a success. |
| Current season changes concurrently with a read | A single SQL statement supplies a consistent query result under the database’s normal statement snapshot. | No cross-request locking is proposed; every request, including cache hits, validates against the database. |
| Sync receives multiple provider current seasons | Existing `sync_league_seasons` rejects the payload. | Preserve existing behavior; do not overwrite with an arbitrary provider row. |
| Fixture sync discovers a season with `current=None` | Existing dirty changes preserve current metadata. | Preserve that behavior exactly; fixture discovery must not become an authority for current season. |

## 9. Optional Partial Unique Index Assessment

### Evidence and necessity

The live database currently has no unique-current index and the read-only duplicate query found no duplicates. The approved design treats the index as an optional safeguard. The API fix works without it because the read service detects duplicates; the index is a separate defense against concurrent or future writers creating them.

### Pre-migration SQL (read-only)

Run immediately before migration against the intended database:

```sql
SELECT league_id, COUNT(*) AS current_count
FROM league_seasons
WHERE current IS TRUE
GROUP BY league_id
HAVING COUNT(*) > 1;
```

Proceed only if no rows are returned. Also verify the actual table, index, and constraint definitions and inspect the active `alembic_version`; do not rely solely on ORM metadata.

### Migration and rollback outline

- New migration creates a unique index on `league_seasons(league_id)` with predicate `current IS TRUE`.
- Model metadata declares the same index/predicate.
- Migration downgrade drops only that index. It must not alter or delete season records.
- `down_revision` must be the verified local migration-script head, not guessed from the database version marker alone.
- If index creation fails, stop and inspect the reported duplicate data; do not clean records automatically. The application read fix remains separable from the index.
- Before enabling the index, make authoritative sync transitions clear other current rows in the same caller-owned transaction. Retain the existing `current=None` no-op semantics.

## 10. API Compatibility, Rollback, and Deployment

### Compatibility

- Preserve existing route paths, methods, authentication, filtering, response field names, optionality, and types.
- For valid responses, the only intended payload value change is `season` for a League with exactly one authoritative current row. No-current remains HTTP 200 with `season: null`. Duplicate or invalid current data intentionally returns HTTP 500 with the stable error code.
- No historical fallback, schema expansion, or legacy-column backfill is part of this fix.
- Verify representative JSON for detail, grouped, Home, registration, and patch responses before/after; compare all keys and types, permitting only the expected `season` value difference.

### Rollback

- Application rollback: revert the application release to the previous version. The v1 Redis keys remain available until their normal TTL expiry; the previous release can resume reading its old namespace.
- Cache rollback: no Redis flush is required. If a new release must be rolled back, do not delete v1 keys as part of rollback.
- Migration rollback, only if the optional index was applied: run the approved downgrade through normal deployment operations to drop the index. No data restoration should be necessary because the index does not rewrite records. Confirm the application no longer relies on the index before downgrade.
- Integrity rollback: do not convert the failure to null or serve a cached season. Keep the v2 cache entry unchanged or evict it; requests continue to validate from PostgreSQL and return HTTP 500 until the data issue is remediated through a separately approved operation.
- If an integrity error is observed after deployment, preserve the stable error code and safe diagnostic log, then investigate the rows read-only before deciding on remediation; cleanup is outside this plan.

### Rollout checks

1. Confirm migration graph and selected index decision.
2. Re-run duplicate-current preflight.
3. Run focused tests and relevant suite.
4. Deploy code using v2 keys; verify grouped/detail/Home and Admin response payloads with safe reads.
5. Inspect logs/metrics for duplicate-current integrity errors and cache invalidation failures.
6. Do not trigger synchronization merely to validate the API fix.

## 11. Final Implementation Readiness

The fail-fast behavior is now specified: duplicate current rows return HTTP 500 with `MULTIPLE_CURRENT_SEASONS`; invalid season/date data returns HTTP 500 with `INVALID_CURRENT_SEASON_DATA`; no current row returns HTTP 200 with `season: null`. The shared service validates every response path, and cache hits revalidate against PostgreSQL before returning.

Remaining implementation checks are limited to confirming whether the project has a finite supported-year range beyond the existing positive-ASCII-integer rule, and verifying the local Alembic script graph before any optional index migration. The partial unique index remains optional and must not be authored until the migration graph and immediate preflight are verified. No implementation, migration, database update, or Redis operation has been performed for this plan.
