# Squad Auto Sync Step 2.2 — Minimal Fix Design

**Design verdict: `DESIGN COMPLETE`**

**Status:** Design only. No source, test, configuration, migration, database, or runtime changes were made. No Provider request or synchronization was triggered.

## 1. Executive Summary

The [Step 2.1 database confirmation report](./PLAYER_SQUAD_AUTO_SYNC_STEP_2_1_ROOT_CAUSE_CONFIRMATION_REPORT.md) verified that all 133 Teams pass the Team Provider ID, Allowed League, League identity, and matching-season stages. All six LeagueSeason rows matching those Teams have `current IS NULL`; therefore the existing `current IS TRUE` eligibility predicate excludes all 133.

Two tightly scoped fixes are recommended:

1. **Protect fixture writes:** make `LeagueSeasonRepository.upsert_one()` treat incoming `current=None` as unknown. Do not include `current` in an `ON CONFLICT DO UPDATE` unless the caller supplied a Boolean. New fixture-only rows may remain `NULL`; existing `TRUE` and `FALSE` values remain unchanged.
2. **Maintain authoritative state:** add one daily Worker job that reuses the existing `GET /leagues` Provider integration and `LeagueSyncService`/`LeagueSeasonSyncService` path, but updates seasons only for dynamically discovered Allowed Leagues with valid API-Football identities. Validate each league’s response before writing and commit one league atomically.

Provider-response failures, missing fields, unknown current flags, conflicting seasons, and incomplete snapshots must leave that league’s persisted current flags unchanged. A valid non-empty snapshot in which every season explicitly reports `current=false` represents “no current season”; all returned seasons are then stored as false. An empty or ambiguous snapshot is not interpreted as “no season.”

Recovering existing null rows is a separate, operator-controlled operation using the same validation rules. It updates only existing season rows for affected leagues, never guesses current status, creates no records, and is not executed by this design.

The existing eligibility query, Team/League business rules, API/Worker separation, Manual Squad Sync, Redis behavior, and frozen Phase 1 Transfer Handling remain unchanged. No migration or new table is indicated.

## 2. Confirmed Root Causes and Evidence

### Confirmed database facts

- `fover_db` contains 133 Teams and six LeagueSeason rows matching their current League/season contexts.
- All six rows have `current IS NULL`; the database contains zero `TRUE` and zero `FALSE` current flags.
- All 133 Teams pass the other actual eligibility joins and filters; zero pass the current-season predicate.
- The six LeagueSeason rows and their matching fixture/Match timestamps strongly corroborate fixture-path insertion. The database does not retain row history proving that a previously `TRUE` flag was overwritten.
- The live Worker has a registered daily fixture job, but no recurring LeagueSeason-maintenance job.

### Confirmed source behavior

- Fixture parsing takes the season from the fixture’s `league.season`; fixture persistence calls `upsert_season()` without `current`.
- `upsert_season()` defaults `current` to `None`, and the repository currently writes the excluded value to `current` on conflict.
- The existing API-Football League provider supports both `GET /leagues` and `GET /leagues?id=<provider-league-id>`. Existing League sync consumes the `/leagues` response’s `response[*].seasons` payload.
- The Worker scheduler owns scheduled jobs. The FastAPI application does not register these APScheduler jobs.

### Evidence limit

The source establishes the unsafe write capability; the live database’s null values and timestamp correlations strongly support fixture-path creation. They do not prove a prior-`TRUE` overwrite. The design protects both that possibility and new fixture-only rows without claiming the historical overwrite occurred.

## 3. Existing Architecture and Source-Code Trace

### LeagueSeason persistence

- [LeagueSeason](../app/models/league_season.py#L8) has nullable `current` and a unique `(league_id, season)` constraint.
- [LeagueSeasonRepository.upsert_one](../app/repositories/league_season_repository.py#L34) uses PostgreSQL `INSERT .. ON CONFLICT DO UPDATE`; the current conflict update currently assigns `EXCLUDED.current`.
- The table migration creates the same pairwise unique constraint and foreign key. There is no partial unique index limiting a League to one current season. No schema change is proposed.
- [LeagueSeasonSyncService.sync_league_seasons](../app/services/league_season_sync_service.py#L42) normalizes all input seasons before writing, rejects invalid years and multiple `current=true` rows, and maps Provider dates/IDs/current values. It currently permits `current=None`.
- [LeagueSeasonSyncService.upsert_season](../app/services/league_season_sync_service.py#L141) defaults `current` to `None`; fixture ingestion uses this method.

### Provider and League sync

- [LeagueProvider.get_all_leagues](../app/providers/league_provider.py#L21) calls `GET /leagues`.
- [LeagueProvider.get_league_details](../app/providers/league_provider.py#L15) calls `GET /leagues?id=<id>`.
- [LeagueService.get_all_leagues](../app/services/league_service.py#L217) and the `football_service` facade expose the existing all-leagues call.
- [LeagueSyncService.sync_all_leagues](../app/services/league_sync_service.py#L258) consumes the all-leagues response, filters to Allowed Leagues, and passes each Provider item’s `seasons` to `sync_league_seasons()` ([call site](../app/services/league_sync_service.py#L332)).
- The admin-only [POST `/api/leagues/sync`](../app/api/leagues.py#L108) currently invokes the full League sync, not a season-only scheduled operation.
- [PlayerMasterRebuildService](../app/services/player_master_rebuild_service.py#L168) also obtains League details and calls season sync from its persistence path; no application/API caller was found for this service.

The source confirms the Provider envelope shape consumed by current code (`response` items containing a League and `seasons`). It does **not** establish that every response is complete or that all Provider season entries always contain Boolean `current` values. The proposed job therefore validates each target response and fails closed.

### Fixture persistence

- [FixtureSyncService.parse_fixture_to_match](../app/services/fixture_sync_service.py#L250) extracts the Provider fixture’s league season.
- [FixtureSyncService fixture processing](../app/services/fixture_sync_service.py#L586) invokes `upsert_season()` without `current`, before persisting the Match.
- The daily fixture job is registered in [LiveUpdateScheduler.start](../app/services/scheduler.py#L554) and calls the existing daily fixture sync path ([scheduler.py](../app/services/scheduler.py#L1190)).

### Worker, lock, and observability conventions

- [worker.py](../worker.py#L1) starts the dedicated scheduler service; [scheduler_service.py](../scheduler_service.py#L1) starts `LiveUpdateScheduler`. API router setup in [main.py](../app/main.py#L96) does not start the scheduler.
- Scheduler jobs are listed in `EXPECTED_JOB_IDS` and registered in `LiveUpdateScheduler.start`; existing patterns use APScheduler `CronTrigger`/`IntervalTrigger`, `max_instances=1`, coalescing, and misfire grace where appropriate ([scheduler.py](../app/services/scheduler.py#L448), [scheduler.py](../app/services/scheduler.py#L554)).
- The scheduler already has a pinned-connection PostgreSQL advisory lock helper ([scheduler.py](../app/services/scheduler.py#L1781)) for cross-Worker exclusion.
- Existing League sync uses the transaction-scoped shared resource lock `("league", "all")` ([resource_lock.py](../app/services/resource_lock.py#L87), [leagues.py](../app/api/leagues.py#L125)). The maintenance job should use the same resource identity during its short database write transaction to serialize with Manual League Sync.
- Scheduler observability already provides `SCHEDULER_JOB_RUNS` and `SCHEDULER_JOB_ERRORS` ([monitoring.py](../app/monitoring.py#L79)); the Provider client records request, duration, and retry metrics.

### Eligibility

The existing candidate query is [TeamRepository.list_squad_auto_sync_candidates](../app/repositories/team_repository.py#L53). It remains unchanged. It requires the existing Team and League Provider identities, Allowed League membership, matching current League/season, and `LeagueSeason.current IS TRUE`. Sync state is outer-joined and is not an eligibility prerequisite.

## 4. Root Cause A — Minimal Fixture Ingestion Fix

### Recommended change

Change only the conflict-update construction in `LeagueSeasonRepository.upsert_one()`:

- Always preserve the existing metadata update behavior for this narrow fix.
- Include `"current": EXCLUDED.current` in the conflict `set_` only when the incoming row has an actual Boolean (`True` or `False`).
- Treat `None` as “unknown/not supplied,” never as `False`.
- For a brand-new row, inserting `current=NULL` remains valid.
- An explicit authoritative `False` remains a valid update; explicit `True` remains a valid update.

This repository-level rule covers fixture writes and any other caller that has no authoritative current flag. It also preserves existing `TRUE`, `FALSE`, or `NULL` values when a caller sends `None`. It does not infer a value from the fixture season, dates, Team context, or existing rows.

### Alternatives

| Approach | Advantages | Risks / trade-offs | Decision |
|---|---|---|---|
| Conditional `current` assignment in the existing repository upsert | Smallest change; atomic with existing PostgreSQL upsert; protects all callers from null-clobbering; preserves explicit Provider booleans | Requires repository tests for both unknown and explicit values; other metadata fields may still be set to null by fixture upserts | **Recommend** for the stated `current` defect |
| Add a fixture-specific insert-if-missing repository operation | Clearly expresses that fixture data cannot own season metadata; avoids changing existing authoritative upsert behavior | Additional repository method and call-site branching; would also prevent fixture updates to non-current metadata; new season rows still correctly start unknown | Viable if the project wants fixture writes isolated from all authoritative season metadata |
| Skip all fixture LeagueSeason persistence | Eliminates the write path completely | Stops fixture ingestion from creating useful season rows; larger behavior change and no benefit over the guarded upsert | Reject |

### Scope note

The existing fixture path also supplies `provider_id=None` and null dates, and the repository currently updates those fields on conflict. This design does not broaden Root Cause A to redesign season metadata ownership; the focused change protects `current`. If preserving those metadata fields is separately required, prefer the fixture-specific alternative and test its intended metadata semantics rather than silently expanding this fix.

## 5. Root Cause B — Authoritative Season Maintenance Design

### Recommended Provider flow

Add a dedicated season-only method to the existing `LeagueSyncService`; do not schedule `sync_all_leagues()` itself.

1. Load current Allowed League IDs using `AllowedLeagueRepository.get_allowed_ids()`.
2. Load corresponding local League records using `LeagueRepository.get_all_leagues(db, allowed_ids)`.
3. Keep only `provider == "api-football"` Leagues whose Provider ID is a non-empty positive numeric ID. Do not hard-code League or Team counts.
4. Fetch one existing `football_service.get_all_leagues()` response (`GET /leagues`) for the maintenance cycle. This endpoint and response are already used by `LeagueSyncService.sync_all_leagues()`.
5. Match Provider response entries to local Leagues by exact Provider league ID. Do not onboard, create, or modify League master records in this job.
6. Validate the overall envelope and each targeted League’s season snapshot before writing. A missing/malformed League item affects only that League; it must not be used to clear its current flags.
7. Process each valid League independently through the existing `LeagueSeasonSyncService`/`LeagueSeasonRepository` path, in one database transaction per League.

Using `GET /leagues` avoids one Provider request per League and reuses the existing all-leagues request path. It still downloads the Provider catalogue; only locally allowed, correctly mapped Leagues are written. The workload and database updates scale with the actual allowed League set.

### Validation before any write for a League

Require all of the following before applying a League snapshot:

- The top-level result is a dictionary, has no Provider `errors`, and contains a `response` list.
- The target Provider League appears exactly once, with a matching `league.id`.
- Its `seasons` key exists and is a non-empty list. An absent key, invalid type, or empty list is ambiguous and must preserve state.
- Every item is a dictionary with a positive, unique year and an explicit Boolean `current`; `None`, missing flags, invalid dates, or malformed fields make the snapshot incomplete.
- There is no more than one `current=true` season.
- Every existing local LeagueSeason year for that League appears in the Provider snapshot. If any existing season is omitted, do not reconcile that League from an unverified partial list.

This uses the existing season normalizer/date parser and its current multiple-current validation where appropriate. Strict validation belongs at the authoritative maintenance boundary; it should not make fixture season data authoritative.

### Current/no-current and transition rules

- **One current season:** persist that season as `TRUE` and every other returned season as `FALSE`.
- **No current season:** if the non-empty, complete snapshot explicitly marks every season `FALSE`, persist those values and report `NO_CURRENT_SEASON`. This is a valid result, not a Provider failure.
- **Empty list or unknown flags:** preserve all existing values and report an unresolved/incomplete response. Do not translate unknown into false.
- **New season:** insert it with the Provider’s explicit Boolean; old returned seasons become false when the Provider says so.
- **Old season omitted from snapshot:** treat the response as incomplete for that League and preserve all current flags. Do not infer deactivation from omission.
- **Multiple current seasons, duplicate years, mismatched Provider identity, errors, timeout, malformed response, or request failure:** make no database changes for that League and log a bounded failure category.

### Alternatives

| Approach | Advantages | Risks / trade-offs | Decision |
|---|---|---|---|
| Schedule the existing full `LeagueSyncService.sync_all_leagues()` | Reuses the existing Provider call and full sync implementation | Also onboards/updates League master data; currently writes while iterating and is not a season-only all-target preflight; unsuitable as a recurring maintenance operation without broader behavior changes | Reject for this fix |
| Fetch `GET /leagues?id=<provider-id>` once per allowed League | Targeted response and straightforward identity validation; existing method is used by League services | `N` Provider calls per cycle, where `N` is the current eligible local League population; potentially unnecessary polling and larger quota impact | Fallback if all-league response completeness is not reliable |
| Add a season-only method to existing `LeagueSyncService`, fetching the existing `GET /leagues` endpoint once | Reuses the established endpoint, provider wrapper, existing repositories, and season sync service; one Provider call per run; updates only mapped Allowed Leagues | Requires explicit response coverage checks; downloads all returned leagues; Provider response completeness/current-flag semantics must be confirmed before rollout | **Recommend**, with fail-closed per-League validation |

## 6. Database and Transaction Design

- Fetch and validate Provider data **before** opening a write transaction. Do not hold a database transaction while waiting on HTTP.
- Use one transaction per League. The season list is validated fully before the first upsert; all row updates/inserts for that League commit together. On any persistence error, roll back that League’s transaction and continue to other Leagues.
- Under the transaction, call `run_with_resource_lock(db, "league", "all", operation)`, matching the existing Admin League Sync lock. If the lock is unavailable, skip that League without writing and record a lock-conflict result.
- Hold a separate, unique scheduler session-level advisory lock for the whole maintenance job using the existing `_acquire_advisory_lock` / `_release_advisory_lock` helpers. Release it in `finally` on every path. This prevents duplicate all-league Provider fetches from multiple Workers; it is not a replacement for the shared transaction lock with the API route.
- Make the current-flag updates atomic per League. Since the validated Provider snapshot contains explicit Boolean values for every known season, `sync_league_seasons()` can upsert each row in the same transaction. The existing unique `(league_id, season)` constraint protects row identity.
- No migration or partial unique index is proposed. There is no demonstrated requirement for a new constraint: the sync validates at most one current season and serializes through the shared League lock. A database-level single-current constraint can be reconsidered only if other independent writers are later introduced.
- Repositories remain transaction-neutral; the Worker/job caller owns commit/rollback, consistent with `test_transaction_ownership.py`.

## 7. Existing NULL Data Recovery Design

Recovery is a separate, explicit one-time operation after the fix is approved and deployed. It is not part of scheduler startup and is not triggered by GET endpoints.

1. Dry-run select only League IDs with `LeagueSeason.current IS NULL` rows that match an existing Team’s current League and season and are in an Allowed League with a valid API-Football identity. Do not hard-code six rows.
2. Fetch the authoritative all-leagues Provider snapshot using the same existing endpoint and validation rules.
3. For each affected League, require a valid complete snapshot covering every stored season row for that League. If a target season is absent, invalid, or unknown, leave it null and report it unresolved.
4. In a per-League transaction and under the shared League resource lock, update only existing `LeagueSeason.current IS NULL` rows in the selected affected League to the matching Provider Boolean. Do not insert or delete seasons. Existing non-null values are untouched by this recovery path; if they conflict with the authoritative snapshot, stop that League and require review rather than silently broadening recovery.
5. Provide an explicit `--apply`/approval gate after a dry-run preview of proposed `(season_id, league_id, season, current)` changes. The implementation may use a small one-shot management script that invokes the same service; it must not add an API endpoint or be wired into periodic startup.
6. Verify with a read-only before/after record diff limited to selected IDs, then rerun the existing SQL-equivalent eligibility funnel. Only Provider-authoritative `TRUE` records may naturally restore eligibility.

If authoritative data is unavailable or cannot distinguish current from non-current, leave affected values `NULL`, report the unresolved League/season, and do not guess.

## 8. Worker Scheduling and Provider Request Impact

- Add one daily APScheduler job at 03:00 Myanmar time, after the existing 00:01 fixture sync and 02:00 daily repair jobs. Use `max_instances=1`, `coalesce=True`, and a bounded misfire grace consistent with existing jobs.
- Add the job ID to `EXPECTED_JOB_IDS` and register it only in `LiveUpdateScheduler.start()`. The existing `worker.py` owns this scheduler; do not register it in FastAPI `main.py`.
- Acquire a distinct global advisory lock so multiple Worker instances do not each fetch `/leagues`.
- Use one `GET /leagues` call per scheduled cycle. The existing client uses a 30-second request timeout and default two retries; the maximum is therefore up to three HTTP attempts for a failed fetch. Do not add a second retry loop or a quota manager.
- Process local League seasons sequentially, not as a burst of per-League HTTP requests. The number of local validations/writes adapts to the current Allowed League population; no Team count or fixed daily target is introduced.
- Reuse `PROVIDER_REQUESTS`, `PROVIDER_DURATION`, `PROVIDER_RETRIES`, `SCHEDULER_JOB_RUNS`, and `SCHEDULER_JOB_ERRORS`. Emit one completion summary with counts for candidates, updated, no-current, skipped/incomplete, lock-conflicted, and failed Leagues. Log League IDs and bounded reason codes; never log API keys or raw payloads.
- The Provider quota and the completeness semantics of `/leagues` must be confirmed before scheduling. If the all-leagues result cannot be shown complete enough to validate target Leagues, use the per-League detail endpoint only after an explicit request-budget review.

## 9. Integration and Compatibility Analysis

- **Fixture Sync:** continues to create missing season metadata and persist fixtures. `current=None` no longer clobbers an existing Boolean. New fixture-only season rows remain ineligible until authoritative sync sets a Boolean.
- **Existing League Sync:** `sync_all_leagues()` continues to use the same Provider payload and season service. Explicit `TRUE`/`FALSE` continue to update; unknown `None` preserves an existing current flag via the repository rule.
- **Squad Auto Sync:** query and eligibility rules remain unchanged. It begins recognizing Teams only after valid Provider-derived season state is committed.
- **Manual Squad Sync:** untouched; no Provider call is introduced into API GET or manual Squad Sync paths.
- **API/Worker separation:** the new recurring job is Worker-only.
- **Redis:** the maintenance operation changes season rows only and requires no cache invalidation; current eligibility is database-query based. Existing League cache behavior remains unchanged.
- **Phase 1 Transfer Handling:** no files, models, tables, synchronization rules, or tests in the frozen transfer flow are modified.

## 10. Alternatives Considered

1. **Set all six existing rows current:** rejected. It guesses Provider state, risks misclassifying historical seasons, and can incorrectly make Teams eligible.
2. **Infer current from fixture season or dates:** rejected. Fixture season is not authoritative current-season evidence; dates may overlap or be incomplete.
3. **Make Squad eligibility ignore `current`:** rejected. It changes accepted business rules and admits stale/inactive seasons.
4. **Schedule full League sync unchanged:** rejected. It adds unrelated League onboarding/master-data writes and lacks the per-League fail-closed maintenance semantics required here.
5. **Use one Provider call per League:** acceptable fallback, but more quota-intensive than the existing all-League endpoint.
6. **Add a new schema table/queue or Provider quota manager:** rejected as unnecessary for one daily job using existing repository, scheduler, and Provider infrastructure.

## 11. Recommended Minimal Solution

1. Guard the repository conflict update so `current` changes only for explicit booleans; `None` preserves existing state and remains `NULL` on insert.
2. Add strict authoritative snapshot validation and a season-only sync operation using existing `LeagueSyncService`, `LeagueSeasonSyncService`, repositories, and the existing all-leagues Provider call.
3. Register one daily Worker job. Use a global scheduler advisory lock and the existing `("league", "all")` transaction resource lock; commit/rollback one League at a time.
4. Keep current flags unchanged for failed, timed-out, invalid, incomplete, empty, missing, or ambiguous Provider data.
5. Perform a separate dry-run-first recovery of only the existing null-current records for affected Leagues. Require explicit `--apply` approval; do not execute recovery as part of deployment.
6. Verify the existing database read-only after the separately approved recovery. Do not enable Squad Auto Sync or trigger a Squad synchronization as part of this design.

## 12. Exact Files Expected to Change in a Future Implementation

### Required application files

- [app/repositories/league_season_repository.py](../app/repositories/league_season_repository.py) — conditional `current` update for null inputs; possibly a narrow existing-row flag update helper for recovery.
- [app/services/league_season_sync_service.py](../app/services/league_season_sync_service.py) — strict authoritative season snapshot validation/application, without changing fixture data into authority.
- [app/services/league_sync_service.py](../app/services/league_sync_service.py) — season-only Allowed League synchronization using its existing `fetch_all_leagues`, repositories, and `LeagueSeasonSyncService`.
- [app/services/scheduler.py](../app/services/scheduler.py) — Worker-only daily job registration, expected ID, locking, per-League transaction orchestration, metrics, and logs.

### Required focused tests

- [tests/test_league_season_foundation.py](../tests/test_league_season_foundation.py) — repository null-preservation, explicit booleans, snapshot validation, and no-current behavior.
- [tests/test_league_sync.py](../tests/test_league_sync.py) — allowed-League mapping and season-only sync behavior.
- [tests/test_scheduler_runtime.py](../tests/test_scheduler_runtime.py) — new Worker job registration, trigger, and single-instance settings.
- [tests/test_league_scheduler_hardening.py](../tests/test_league_scheduler_hardening.py) — lock release, per-League continuation, and failures.
- A focused isolated-PostgreSQL test may be added for actual `ON CONFLICT` behavior and transaction rollback; it must not use `fover_db`.

### Optional recovery-only file

- `scripts/recover_null_league_seasons.py` — add only if the approved recovery needs a standalone operator command. It must default to dry-run and require an explicit apply option. Do not add a public API route.

No model, Alembic migration, Redis, Transfer Handling, or Squad Auto Sync eligibility file is expected to change.

## 13. Test and Verification Plan

### Fixture upsert protection

- Existing `TRUE` plus incoming `None` remains `TRUE`.
- Existing `FALSE` plus incoming `None` remains `FALSE`.
- Existing `NULL` plus incoming `None` remains `NULL`.
- New row plus incoming `None` is inserted as `NULL`.
- Explicit authoritative `TRUE` and `FALSE` update the stored flag.
- Repeated identical explicit snapshots are idempotent.
- Exercise real PostgreSQL `ON CONFLICT` behavior in an isolated test database; verify rollback restores the pre-transaction values.

### Authoritative maintenance validation

- A valid response with one current season updates that season true and the other returned seasons false.
- A new season transition updates the new season and deactivates the prior season in the same League transaction.
- A valid non-empty response with every `current=false` is recorded as no-current and sets all returned seasons false.
- `None`, timeout, Provider errors, missing response, wrong Provider ID, duplicate League response, missing/empty `seasons`, invalid years/dates, missing/null `current`, duplicate years, multiple current seasons, and incomplete season coverage cause no writes for that League.
- A database failure partway through updates rolls back all season-state changes for that League; another valid League can still be processed.
- Repeated daily runs are idempotent.
- Verify one `/leagues` fetch per job run, dynamic Allowed League selection, and no call to the per-League endpoint in the recommended path.

### Scheduling and concurrency

- Scheduler registers the new Worker job once with the expected trigger, coalescing, misfire behavior, and `max_instances=1`.
- A second Worker cannot run duplicate maintenance while the global advisory lock is held.
- Manual `/api/leagues/sync` and season maintenance serialize through the same `("league", "all")` resource lock.
- Resource-lock conflict skips writes; advisory locks release after success, exception, timeout, and rollback.
- The job produces bounded completion metrics/logs and does not change `SQUAD_AUTO_SYNC_ENABLED`.

### Recovery and eligibility

- Dry-run lists only existing null-current rows in affected Allowed Leagues and proposes only Provider-validated changes.
- Apply mode changes only selected existing rows; no insert/delete and no unrelated LeagueSeason updates.
- Unresolved Provider data leaves nulls untouched and is visible in the report.
- Run the existing SQL-equivalent eligibility query after recovery; the eligible count must equal the actual matching Teams whose season is authoritatively current, not a hard-coded target.
- Confirm Fixture Sync, Manual Squad Sync, Redis behavior, and frozen Transfer Handling tests remain unchanged.

## 14. Risks, Limitations, and Unresolved Questions

- Existing source proves the `/leagues` response structure is used, but not that the endpoint always returns a complete season list or explicit Boolean `current` for every season. Confirm the Provider contract before implementation. The design fails closed if fields or existing seasons are omitted.
- A valid “no current season” is recognized only when a non-empty validated season list explicitly marks every entry false. Whether an empty season list is authoritative is unverified; it is treated as incomplete.
- One full `/leagues` response per day is the minimal request pattern in source, but actual Provider quota and response-size limits were not inspected. Confirm both before enabling the recurring job.
- The deployed Worker’s `squad_auto_sync_service.py` hash differed from the workspace version at the Step 2.1 audit; its deployed capacity path called the same Team candidate repository, whose hash matched. Verify the deployment artifact/version before implementation rollout.
- Existing `LeagueSeasonSyncService` currently treats missing/null Provider IDs and dates as changed metadata. This design’s minimal Root Cause A change only protects `current`; broader metadata-preservation semantics require a separate scope decision.
- No current-season uniqueness constraint exists. The proposed validation, per-League transaction, and shared resource lock avoid concurrent application-level conflicts; a partial unique index is not justified by current evidence.
- The one-time recovery may leave some rows `NULL` if Provider data is incomplete or ambiguous. That is the safe outcome; do not force eligibility.

## 15. Implementation Sequence and Approval Gate

After explicit approval only:

1. Implement and test null-safe `current` upsert behavior.
2. Implement strict season snapshot validation and per-League atomic update in the existing sync layers.
3. Add the Worker-only daily job and scheduler registration tests.
4. Run focused isolated tests and review the exact Git diff; verify no Transfer Handling or eligibility-rule changes.
5. Confirm Provider completeness/quota assumptions and target Worker artifact.
6. Separately prepare a dry-run recovery preview for currently null-current rows. Obtain explicit approval before applying any recovery writes.
7. Verify the post-recovery eligibility funnel read-only. Do not enable Auto Sync or execute a squad synchronization without further approval.

No implementation plan has been executed and no code changes are included in this design.

## 16. Final Verdict

**`DESIGN COMPLETE`**

The source establishes the existing Provider endpoint, response integration, transaction-neutral repository pattern, Worker scheduler ownership, and shared League resource lock. The design is fail-closed for unverified Provider data and leaves explicit implementation gates for Provider response completeness and quota limits. No assumptions about the historical overwrite sequence or current-season values are presented as proven.
