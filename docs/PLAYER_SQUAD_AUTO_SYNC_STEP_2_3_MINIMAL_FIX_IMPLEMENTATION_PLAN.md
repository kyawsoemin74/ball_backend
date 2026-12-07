# Squad Auto Sync Step 2.3 — Minimal Fix Implementation Plan

**Final verdict: `IMPLEMENTATION PLAN INCOMPLETE`**

The implementation sequence and file-level scope are complete. Implementation must wait for three Provider-contract and operational blockers: proof that the existing `/leagues` endpoint always returns complete, authoritative season arrays with explicit Boolean `current` fields for every target League; confirmation that the approved schedule fits the Provider quota; and approval of the exact recovery apply step. No implementation may begin until these gates are closed.

No source, test, migration, database, Provider, Redis, or runtime state was changed.

## 1. Executive Summary

The approved Step 2.2 design requires two minimal changes:

1. Prevent fixture-only LeagueSeason writes from changing `LeagueSeason.current` to `NULL`. Existing `TRUE`/`FALSE` values must remain unchanged unless an authoritative sync supplies an explicit Boolean.
2. Add a recurring Worker-only authoritative season maintenance job that validates Provider data and atomically reconciles current-season flags one League at a time.

Existing six null rows require separate dry-run recovery. No recovery write is part of implementation preparation or deployment.

This plan proposes no model, migration, Squad eligibility change, Shared Provider Quota Manager, queue, or new table. The only justified runtime addition is one APScheduler job in the existing `LiveUpdateScheduler`.

## 2. Approved Design Reference

Primary approved source:

- [PLAYER_SQUAD_AUTO_SYNC_STEP_2_2_MINIMAL_FIX_DESIGN.md](./PLAYER_SQUAD_AUTO_SYNC_STEP_2_2_MINIMAL_FIX_DESIGN.md)

Database evidence:

- [PLAYER_SQUAD_AUTO_SYNC_STEP_2_1_ROOT_CAUSE_CONFIRMATION_REPORT.md](./PLAYER_SQUAD_AUTO_SYNC_STEP_2_1_ROOT_CAUSE_CONFIRMATION_REPORT.md)

The plan preserves these approved decisions:

- Fixture season information is not authoritative.
- Existing `TRUE`/`FALSE` values are not cleared by unknown fixture data.
- A recurring maintenance process is Worker-only.
- Updates are atomic per League.
- Failed/incomplete Provider responses preserve state.
- Existing null rows require controlled recovery.
- Squad eligibility remains unchanged.
- Phase 1 Transfer Handling remains frozen.

## 3. Scope and Non-Goals

### In scope

- `LeagueSeasonRepository.upsert_one()` behavior.
- Strict Provider snapshot validation in the existing Season/League sync layers.
- One recurring Worker season-maintenance job.
- Unit, fake-provider, and isolated-PostgreSQL tests.
- Separate recovery dry-run/apply tooling.
- Read-only eligibility verification after recovery.

### Not in scope

- Squad Auto Sync enablement.
- Squad eligibility rule changes.
- Manual Squad Sync behavior.
- Fixture sync, team sync, or match sync redesign.
- Redis cache redesign.
- Phase 1 Transfer Handling.
- Schema constraints or migrations unless the implementation discovers a demonstrated need.
- API endpoints or API-started scheduling.
- Shared Provider quota management.
- Production database writes or Docker runtime changes during planning.

## 4. Confirmed Root Causes

### Root Cause A: fixture write ownership

Confirmed in source and database:

- `FixtureSyncService` extracts `match.season` and calls `LeagueSeasonSyncService.upsert_season()` without a `current` value.
- `upsert_season()` defaults `current` to `None`.
- `LeagueSeasonRepository.upsert_one()` writes `insert_stmt.excluded.current` during conflict updates.
- This can insert `current=NULL` or overwrite an existing value with `NULL`.
- The live database has six matching rows, all with `current=NULL`.

Historical overwrite of a previously true value is not proven.

### Root Cause B: missing lifecycle maintenance

Confirmed:

- The live and source scheduler has no recurring LeagueSeason/all-Leagues season maintenance job.
- The authoritative full League sync is available only as an existing admin/API flow or can be reused from a future Worker orchestration.
- Existing League detail and season sync code already consume a `seasons` array and a Boolean `current` field.

## 5. Provider Contract Verification

### Verified repository facts

The repository confirms:

- `LeagueProvider.get_all_leagues()` calls `GET /leagues`.
- `LeagueProvider.get_league_details()` calls `GET /leagues?id=<provider_id>`.
- `LeagueService.get_all_leagues()` returns that Provider result through the existing `football_service` facade.
- Existing code consumes `response[*].league.id` and `response[*].seasons[*].year/current`.
- The existing `_current_season()` helper expects exactly one season with `current=True`.
- Real Provider verification reports have examples of `/leagues?id=1` and `/leagues?id=1236` returning a `seasons` array with `"current": true`.

References:

- [league_provider.py](../app/providers/league_provider.py#L15)
- [league_season_sync_service.py](../app/services/league_season_sync_service.py#L42)
- [player_master_rebuild_service.py](../app/services/player_master_rebuild_service.py#L124)

### Verified limitations

The evidence does not prove:

- `/leagues` without an ID always returns every LeagueSeason for every League.
- `current` is always present and Boolean.
- The all-Leagues response contains complete historical season coverage.
- The response can be safely mapped to all Allowed League Provider IDs.
- Pagination exists or is required for `/leagues`.
- The exact quota cost, remaining Provider capacity, or account-level response limits.
- Which League population will fit the approved schedule.

The real response documents cover examples, not a complete contract or population-level sample.

### Required pre-implementation evidence

Before implementation begins, an authorized Provider contract and quota check must establish:

1. For `GET /leagues`, whether `response[*].seasons` is complete and whether each season includes `current`.
2. Whether the all-Leagues endpoint is paginated and, if so, how the existing LeagueProvider handles it.
3. Whether current season should be read from a dedicated League detail response rather than the all-Leagues catalogue.
4. Actual quota cost and retry behavior for the chosen endpoint.
5. Whether repeated use will remain within the operational Provider limit as the League population grows.

This can be completed outside implementation by a read-only provider verification approved by the user. The implementation plan must not call the Provider.

If `/leagues` cannot be proven complete, implementation must use the existing `/leagues?id=<provider_id>` fallback. That would require an implementation-ready per-League request budget and pagination decision before code work.

## 6. Fixture Ingestion Implementation Plan

### Workstream A objective

Preserve authoritative current-season state when incoming fixture season data supplies no current flag.

### Existing behavior

- [FixtureSyncService.parse_fixture_to_match](../app/services/fixture_sync_service.py#L250) extracts `f_league.season`.
- [FixtureSyncService fixture processing](../app/services/fixture_sync_service.py#L586) calls `upsert_season(..., league_id, season, provider="api-football")` and omits `current`.
- [LeagueSeasonSyncService.upsert_season](../app/services/league_season_sync_service.py#L141) defaults `current=None`.
- [LeagueSeasonRepository.upsert_one](../app/repositories/league_season_repository.py#L34) writes `excluded.current` on conflict.

### Concrete implementation

1. Extend `LeagueSeasonRepository.upsert_one()` so it dynamically omits `"current"` from the conflict update set when `row["current"] is None`.
2. Keep `provider`, `provider_id`, `start_date`, and `end_date` conflict updates unchanged for this narrow fix.
3. For an insert, preserve `current=row["current"]`; fixture inserts therefore remain `NULL`.
4. For explicit `current=True` or `False`, include that key in conflict updates.
5. In `LeagueSeasonSyncService.sync_league_seasons()`, retain strict validation that explicit flags are Boolean and reject more than one current season.
6. Do not change `FixtureSyncService.parse_fixture_to_match()` season extraction or Match persistence.

The proposed repository-level conditional behavior is preferable to a fixture-specific branch because it protects every caller that passes unknown `current=None` without changing fixture parsing or Match synchronization.

### Regression risks

- A test fake that models only one row-by-row upsert may not verify real PostgreSQL conflict semantics.
- `sync_league_seasons()` currently compares `existing.current == row["current"]`; `row["current"]=None` should not trigger an update when the existing value is unknown, but explicit authoritative false/true should.
- The fixture path updates `provider_id` and date metadata to `NULL` on conflict. This plan does not broaden the implementation to protect those fields.

## 7. Authoritative Season Maintenance Implementation Plan

### Proposed existing-component reuse

Implementation should add a season-only orchestration method to [LeagueSyncService](../app/services/league_sync_service.py#L258), rather than scheduling `sync_all_leagues()` unchanged.

It should reuse:

- `AllowedLeagueRepository.get_allowed_ids()`
- `LeagueRepository.get_all_leagues(db, allowed_ids)`
- `football_service.get_all_leagues()` or, if approved, `LeagueProvider.get_league_details()`
- `LeagueSeasonSyncService.sync_league_seasons()`
- `LeagueSeasonRepository`
- `run_with_resource_lock()`
- existing scheduler advisory-lock helpers

### Candidate selection

1. Load the current Allowed League IDs dynamically.
2. Load matching local League rows.
3. Restrict to `provider="api-football"` and a positive numeric, non-empty Provider ID.
4. Do not accept a blank or malformed Provider ID.
5. Do not select or update a League by current Team population or Team count.

### Provider snapshot validation

Before database work for a League:

1. Require a dict envelope containing `response` as a list and no Provider `errors`.
2. Require exactly one matching Provider League item.
3. Require exactly matching `league.id`.
4. Require a non-empty `seasons` list.
5. Require every season item to be a dict with a positive integer/year, explicit Boolean `current`, unique year, and valid optional date fields.
6. Require at most one `current=true`.
7. Require every existing local season for that League to exist in the Provider list. Omitted existing seasons make the snapshot incomplete.
8. Reject duplicate Provider League items, duplicate seasons, multiple current seasons, malformed data, or HTTP/transport failure for that League.

No write occurs before the entire target League snapshot passes these checks.

### Current/no-current reconciliation

- Exactly one Provider season `current=true`: set that season true and all explicitly returned other seasons false.
- Every returned season explicitly `false`: this is a valid no-current snapshot, preserving no previous unknown value through guessing. Set returned seasons false.
- Empty, missing, partial, unknown, or malformed: preserve every existing flag.
- Omitted existing season: treat the snapshot as incomplete and preserve that League.
- New returned season: insert the explicit authoritative Boolean.
- Provider failure/timeout: preserve existing state.
- Database failure: roll back the League transaction.

### Atomic transaction plan

For each valid League:

1. Fetch and validate Provider data outside the write transaction.
2. Open an existing `AsyncSession`.
3. Use `run_with_resource_lock(db, "league", "all", operation)`.
4. Inside one transaction, call the existing season sync method for only that validated League.
5. Commit after all rows for the League complete.
6. Roll back only that League on persistence or callback failure.
7. Continue the loop after a failure of one League.

No HTTP request occurs while the database transaction is held.

The existing League resource lock is transaction-scoped. A session-level APScheduler advisory lock prevents duplicate maintenance jobs. Both are required.

## 8. Worker Scheduling Plan

### Registration

Future implementation should add:

- A new method on `LiveUpdateScheduler`, for example `_sync_league_seasons_job()`, but only if the exact implementation name follows repository conventions.
- A job ID such as `sync_league_seasons` in `EXPECTED_JOB_IDS`.
- Registration only in `LiveUpdateScheduler.start()`.
- No API startup registration.
- No duplicate registration.

The recommended schedule is daily at 03:00 Myanmar time, after the existing 00:01 fixture job and 02:00 repair job. This is a proposed implementation choice inherited from the approved design. It must be accepted as part of implementation approval.

### Scheduler properties

- `max_instances=1`
- `coalesce=True`
- bounded `misfire_grace_time`
- one global session-level advisory lock
- one Provider fetch per execution
- no fixed League count or population assumption
- configurable batch limit if a per-job write/HTTP budget is needed, but no fixed 133/6 or 19/daily target

### Lock behavior

Use:

- `_acquire_advisory_lock()` / `_release_advisory_lock()` for cross-Worker global exclusion.
- `run_with_resource_lock(db, "league", "all", ...)` inside each per-League transaction for compatibility with Admin League Sync.

If the global lock is unavailable, return `lock_skipped=True` and make no Provider request. If the shared League lock is unavailable for one League, skip that League and continue.

### Retry behavior

The existing HTTP client retries transport failures up to the configured attempt count. The maintenance job should not add an independent shared retry loop. Failures should be recorded and retried by the next scheduled run. No Provider 429 policy, retry-after, or quota behavior should be invented before the quota evidence gate is closed.

## 9. Database and Migration Decision

**No migration is required for the approved fix.**

Reasons:

- `LeagueSeason.current` already exists and is nullable.
- The pair `(league_id, season)` already has a unique constraint.
- The foreign key to `leagues` already exists.
- The defect is application conflict-update behavior.
- The lifecycle issue is missing orchestration.
- No data representation or constraint change is required.

No partial unique index is proposed. The existing season sync validates at most one current season, and application locking serializes known League Sync writers. Independent direct writers would require a separate constraint review.

## 10. NULL Recovery Implementation Plan

Recovery is separately controlled and should not be scheduled or exposed through an API endpoint.

### Selection

In the implementation environment, add a read-only dry-run query that finds:

- `LeagueSeason.current IS NULL`
- an Allowed League membership
- an API-Football local League with a valid Provider ID
- an existing season matching an existing Team’s `current_league_id/current_season`

Do not hard-code the six known rows.

### Provider verification

For every affected League:

1. Obtain the authoritative response through the approved Provider method.
2. Require complete, validated season coverage.
3. Match the stored season ID/year to exactly one Provider season.
4. Require an explicit Boolean for that season.
5. If multiple/no current seasons, null/missing data, partial coverage, or Provider failure: leave all affected rows unchanged.

### Candidate-only output

The dry-run should return League ID, LeagueSeason ID, season, proposed Boolean, and reason per row. It should not emit SQL that blindly sets flags.

### Apply gate

A separate explicit apply option is required. It should be disabled by default. Apply mode must:

- Update only already-null selected row IDs.
- Never insert or delete seasons.
- Leave non-null values unchanged.
- Run one transaction per League.
- Roll back the League on any mismatch or database failure.
- Require the exact affected ID/League/year set to match immediately before apply.

No script or SQL should be executed during this plan. The optional script location is not yet established and must be approved as an implementation file before creation.

### Verification

Before apply:

- Read-only affected-row count.
- Dry-run candidate count.
- Skipped/ambiguous League count.
- Provider evidence summary.

After apply:

- Re-read only selected IDs.
- Confirm no unrelated row changed.
- Confirm at most one current season per League.
- Re-run the existing eligibility SQL-equivalent query.
- Record before/after eligible count, but do not hard-code or force that count.

Rollback:

- Do not truncate or reset tables.
- Stop apply on validation mismatch.
- Roll back the transaction for the affected League.
- Preserve a before-row snapshot for the separately approved apply run.

## 11. Exact File-Level Change Map

### Existing application files

| File | Existing responsibility | Planned change | Reason | Dependencies | Tests | Risk |
|---|---|---|---|---|---|---|
| [app/repositories/league_season_repository.py](../app/repositories/league_season_repository.py) | PostgreSQL upsert for LeagueSeason | Omit `current` conflict assignment when incoming value is `None`; preserve explicit Boolean assignments | Fix fixture/null overwrite | LeagueSeason model and sync service | Add real PostgreSQL and fake-repository cases | Incorrect dynamic conflict set could preserve stale metadata; PostgreSQL-specific behavior requires real DB tests |
| [app/services/league_season_sync_service.py](../app/services/league_season_sync_service.py) | Normalize and reconcile Provider season payload | Add/strengthen complete authoritative snapshot validation, explicit Boolean handling, and no-current semantics | Preserve fail-closed Provider authority | Normalizer, repository | Expand season foundation tests | Valid payload semantics must match actual Provider contract |
| [app/services/league_sync_service.py](../app/services/league_sync_service.py) | Existing full League synchronization | Add a season-only orchestration method using existing Allowed League/League/Provider/repository components | Reuse existing Provider and service architecture | Allowed League, League repository, season sync | Add league sync tests | Avoid accidentally triggering full League onboarding/master writes |
| [app/services/fixture_sync_service.py](../app/services/fixture_sync_service.py) | Persists fixtures and LeagueSeason season context | No behavior change if repository protection is sufficient; only adjust call if implementation identifies need to pass an explicit unknown marker | Preserve normal fixture sync while protecting current | Season sync/repository | Normal fixture suite plus null-preservation test | Unnecessary broader call-site change could affect fixtures |
| [app/providers/league_provider.py](../app/providers/league_provider.py) | `/leagues` and detail Provider transport | Change only if pagination or metadata-aware request behavior is required by verified contract | Obtain authoritative season data correctly | Football client | Provider transport tests | Pagination/quota impact |
| [app/services/football.py](../app/services/football.py) | Public service facade | Expose/use existing all-Leagues or detail method only as needed | Worker access through existing facade | LeagueService/LeagueProvider | Facade/fake-provider tests | Facade expansion may be unnecessary |
| [app/services/scheduler.py](../app/services/scheduler.py) | Worker APScheduler job registration and advisory locks | Add one season-maintenance job, expected ID, transaction orchestration, lock handling, metrics/logging | Recurring Worker maintenance | LeagueSyncService, async_session, locks | Scheduler registration and hardening tests | Duplicate/misconfigured jobs or lock leaks |
| [app/services/resource_lock.py](../app/services/resource_lock.py) | Transaction-scoped named resource lock | No change unless callback contract evidence shows a needed reuse fix | Serialize maintenance with League sync | SQLAlchemy transaction | Existing resource-lock suite | Avoid unrelated architecture changes |
| [app/core/config.py](../app/core/config.py) | Runtime settings | Add configuration only if schedule/interval/batch values are not already adequate; no fixed population assumptions | Operational cadence | `.env.example` only if approved | Settings tests | Scope/config leak |
| [app/monitoring.py](../app/monitoring.py) | Existing scheduler and Provider metrics | Add bounded season-maintenance counters/gauges only if no existing metric covers the outcome | Operational observability | Scheduler | Metrics or unit assertions | High-cardinality labels must be avoided |

### Tests to add or modify

| File | Planned coverage |
|---|---|
| [tests/test_league_season_foundation.py](../tests/test_league_season_foundation.py) | Explicit/unknown current behavior, complete payload validation, no-current response, multiple current, missing data |
| [tests/test_league_sync.py](../tests/test_league_sync.py) | Allowed-League selection, exact Provider identity mapping, season-only orchestration, no write on invalid payload |
| [tests/test_scheduler_runtime.py](../tests/test_scheduler_runtime.py) | Job registration, trigger, `max_instances`, coalescing, Worker-only ownership |
| [tests/test_league_scheduler_hardening.py](../tests/test_league_scheduler_hardening.py) | Lock skip, exception rollback, lock release, per-League continuation |
| [tests/test_transaction_ownership.py](../tests/test_transaction_ownership.py) | Repositories do not commit/rollback; caller owns transaction |
| New isolated-PostgreSQL test file, name to be approved in implementation | Real `ON CONFLICT`, rollback, concurrent execution; must not target `fover_db` |

### New files

No new application abstraction or service is required. A recovery-only management script is optional and should be created only after the implementation approval names the repository convention and location; no scripts directory currently exists, so no path is pre-approved here.

### Migrations

None planned.

### Explicit exclusions

- `app/repositories/team_repository.py`
- Squad eligibility queries and state calculations
- `app/services/squad_auto_sync_service.py`
- Manual Squad Sync handlers
- Transfer Handling models/services/migrations
- Redis cache services
- FastAPI startup/router files
- Existing Docker Compose files
- Existing `fover_db` records

The only existing file exclusion from [app/services/fixture_sync_service.py](../app/services/fixture_sync_service.py) would occur if repository protection proves sufficient and no call-site change is necessary.

## 12. Dependency and Implementation Sequence

### Phase 0 — Provider contract and quota approval

Objective:

- Prove the authoritative endpoint and response contract.

Changes:

- None.

Dependencies:

- Explicit user approval for a read-only, separate Provider verification.

Tests:

- Inspect real payloads for a single and no-current season without database writes.

Acceptance:

- Documented completeness and current semantics.
- Quota estimate that fits operational limits.

Stop condition:

- Do not begin implementation if `/leagues` completeness or all-League pagination cannot be established.

### Phase 1 — Fixture protection

Objective:

- Stop null overwrite.

Changes:

- Repository conditional conflict update.
- Narrow season-sync tests.

Dependencies:

- Existing model/repository.

Tests:

- True/false/null/new row unit cases and real PostgreSQL conflict cases.

Acceptance:

- Incoming `None` never clears an existing Boolean.

Stop condition:

- No repository test can pass against isolated PostgreSQL if conflict behavior is uncertain.

### Phase 2 — Authoritative validation and reconciliation

Objective:

- Implement season-only authoritative application.

Changes:

- Season sync validation.
- Season-only League orchestration.

Dependencies:

- Phase 0 contract evidence.
- Phase 1 repository behavior.

Tests:

- Valid, timeout, error, invalid, incomplete, no-current, multiple-current, new season, rollback cases.

Acceptance:

- Invalid data has zero database writes for that League.

### Phase 3 — Worker scheduling

Objective:

- Add one Worker-only periodic job.

Changes:

- Scheduler method and registration.
- Advisory-lock and transaction-lock handling.
- Metrics/logging.

Dependencies:

- Phase 2.

Tests:

- Scheduler registration, concurrency, lock release, restart, misfire, and one-fetch-per-run behavior.

Acceptance:

- Exactly one job runs and no API process owns it.

### Phase 4 — Isolated test suite

Objective:

- Verify no regressions.

Changes:

- Test-only files.

Dependencies:

- Phases 1–3.

Tests:

- Focused season/League/Scheduler suites.
- Broader relevant fixture/transaction suites.
- Static compile/checks.

Acceptance:

- Targeted suites pass; PostgreSQL-specific tests use an isolated database.

### Phase 5 — NULL recovery dry-run

Objective:

- Generate authoritative recovery candidates.

Changes:

- Optional dry-run script and read-only SQL, no write path.

Dependencies:

- Provider contract approved.
- Implementation and tests passing.
- Separate explicit user approval.

Tests:

- Dry-run candidate/ambiguous/unavailable cases.

Acceptance:

- Every candidate has Provider evidence and a single explicit Boolean.

Stop condition:

- If no candidate can be proven, do not apply.

### Phase 6 — Controlled apply

Objective:

- Update only proven existing null rows.

Changes:

- Recovery apply mode.

Dependencies:

- Separate explicit approval after dry-run review.
- Docker/production stop conditions approved separately.

Acceptance:

- Only selected IDs change.
- Historical seasons remain unchanged.
- Existing eligibility query can show the natural result.

Stop condition:

- Stop on mismatch, failure, lock conflict, or missing evidence.

### Phase 7 — Runtime eligibility verification

Objective:

- Confirm season maintenance reaches real eligibility without changing rules.

Changes:

- No source changes.

Dependencies:

- Controlled apply approval and successful isolated tests.

Tests:

- Read-only funnel against isolated or existing database as separately approved.

Acceptance:

- Eligibility is derived only from valid `current=true` records.

## 13. Detailed Test Plan

### A. Fixture ingestion

Required cases:

- Existing true remains true with incoming null.
- Existing false remains false with incoming null.
- Existing null remains null with incoming null.
- New row is created with null.
- Explicit authoritative true/false remains writable.
- Normal FixtureSyncService tests are unchanged.
- Real PostgreSQL conflict test proves `ON CONFLICT` semantics.

No SQLite-only test is accepted for PostgreSQL conflict behavior.

### B. Authoritative season maintenance

Required cases:

- Valid response with one current season.
- Valid response with no current season.
- New season transition.
- Old season becomes inactive.
- Timeout, HTTP failure, malformed JSON, wrong envelope, and missing League.
- Missing/empty season list.
- Missing/null/non-Boolean `current`.
- Duplicate season year.
- Duplicate League response.
- Multiple current seasons.
- Partial coverage that omits existing local rows.
- Per-League transaction rollback.
- Valid next League continues after one failure.
- Repeated execution produces the same final state.
- Concurrent Worker execution remains excluded by advisory lock.

### C. Worker scheduler

- One job registration.
- No API startup registration.
- Expected trigger and job ID.
- `max_instances=1`.
- Coalescing/misfire behavior.
- Global lock skip and release.
- Shared League lock conflict.
- Restart recovery.
- Provider fetch count is one per run for all-Leagues mode.

### D. Recovery

- Dry-run exact affected ID selection.
- Valid Provider candidate.
- Unknown/partial response produces no candidate.
- Provider failure produces no candidate.
- Apply updates only existing null rows.
- Historical rows remain unchanged.
- Retry does not insert/delete or broaden updates.

### E. Eligibility integration

- Existing candidate query remains unchanged.
- Valid true season raises eligibility naturally.
- Valid false/null season does not.
- Eligible count is data-derived.
- No Team is force-added.
- Frozen Transfer Handling suite remains unchanged.

### Real PostgreSQL requirements

Real PostgreSQL tests must cover:

- Insert and conflict upsert behavior.
- Per-League rollback.
- Concurrent global/transaction locks.
- Existing unique pair constraint.
- Existing null/true/false distributions.

SQLite must not be used as evidence for these behaviors.

## 14. Provider Request and Resource Impact

### Recommended all-Leagues mode

- One initial `/leagues` Provider request per successful job run.
- Existing client default: 30-second timeout and up to 3 attempts on a failed request.
- No pagination is implemented in `LeagueProvider.get_all_leagues()` today.
- Database writes scale with valid Allowed Leagues.
- No fixed number of Leagues or Teams is planned.
- Multiple Workers are expected to be serialized by the global advisory lock.

### Retry impact

- On a normal failed HTTP request, existing client behavior may make up to 3 attempts.
- The next daily scheduler run is the normal recovery retry.
- No additional per-League retry is proposed for the first implementation.
- An HTTP 429 policy must use verified `Retry-After`/project conventions and must not invent quota assumptions.

### Failure scenarios

- Provider unavailable: 1 request plus configured retries; no writes.
- Invalid target League: 1 Provider request plus no writes for that League.
- One valid League and one invalid League: valid League commits, invalid League preserves state.
- Database conflict/lock: no HTTP held under the write transaction; skipped or rolled back League.
- Concurrent Worker: second Worker makes no Provider request if the global lock is acquired by the first.

### Growth and capacity

As Allowed Leagues grow:

- All-Leagues request count remains one request per run plus retries.
- Validated database work grows with the allowed population.
- Per-League detail fallback would grow to one or more requests per League and must be blocked on quota/implementation approval.

### Unresolved budget

Exact daily and retry request totals cannot be stated until Provider pagination/contract and quota information are verified. This plan does not assume the account is within capacity.

## 15. Production Deployment and Rollback Plan

### Pre-deployment

- Confirm the approved Provider contract evidence and Provider quota.
- Record current Git status and isolate proposed changed files.
- Run focused tests in an environment with an isolated PostgreSQL database.
- Inspect the final diff.
- Run read-only queries against `fover_db` only after separate production/read-only approval.
- Confirm no migration is required.

### Deployment

1. Deploy repository and season maintenance code.
2. Deploy scheduler registration only to `fover_worker`.
3. Keep Squad Auto Sync disabled unless separately approved.
4. Do not restart Worker or API as part of this plan.
5. Do not execute maintenance or recovery after deployment without separate runtime approval.

### Activation

Activation of the new recurring job and any schedule change requires separate Worker configuration/runtime approval.

### Recovery approval

Recovery requires separate review of:

- Dry-run affected IDs.
- Provider evidence.
- Exact proposed values.
- Before/after SQL/read-only verification.
- Explicit apply approval.

No recovery applies automatically.

### Runtime verification

Only after runtime approval:

- Verify job registration on the Worker.
- Verify one no-write run against Provider? Do not trigger Provider unless separate approval allows it.
- Verify metrics, lock release, and no API job.
- Re-run read-only eligibility funnel.

### Rollback

- If the repository fix causes wrong conflict behavior, roll back/deploy a prior application artifact as a separate approved operation.
- If maintenance has invalid data, disable or remove the job through a separate approved deployment/configuration change; preserve database values.
- No migration rollback is required.
- Recovery apply is per-Library/League transactional and can be rolled back by an approved review if a mismatch is found. Do not run a full database reset or truncate.

## 16. Acceptance Gates

### Gate A — Fixture Protection

PASS when:

- Real PostgreSQL tests prove incoming null cannot overwrite existing true/false/null.
- New fixture season rows remain null.
- Normal fixture suite passes.

FAIL if:

- Existing Boolean values are cleared.
- Unknown data becomes false.
- Repository behavior is validated only with a fake DB.

### Gate B — Provider Authority

PASS when:

- Provider contract completeness and Boolean semantics are documented.
- Valid data produces explicit state.
- Invalid/partial/missing data causes no writes for that League.

FAIL if:

- `/leagues` completeness or pagination is unknown.
- Provider quota is unknown.
- Current status is inferred from fixture dates or existing seasons.

### Gate C — Transaction Safety

PASS when:

- Real PostgreSQL tests show League rollback.
- No partial League update remains after failure.
- Shared resource and global advisory locks are released.

FAIL if:

- A failed League leaves mixed season flags.
- HTTP is held during an open transaction.
- Repository owns commit/rollback.

### Gate D — Worker Safety

PASS when:

- Job exists only in Worker scheduler.
- `max_instances=1` and global advisory lock prevent duplicates.
- Restart/misfire behavior is verified.
- No API startup job is present.

FAIL if:

- API also schedules the job.
- Two Workers can fetch/write concurrently.
- Lock cleanup fails on exception.

### Gate E — Recovery Safety

PASS when:

- Dry-run identifies exact IDs dynamically.
- Every proposed update has one authoritative Boolean.
- Apply changes only existing null rows.
- Ambiguous/unavailable Provider data remains null.

FAIL if:

- Any blind null=true/false update is possible.
- A historical or unrelated season changes.
- Apply has no explicit approval gate.

### Gate F — Squad Eligibility

PASS when:

- Eligibility query remains unchanged.
- Valid current-season records naturally increase candidate count.
- Null/false records remain ineligible.
- No Team override or Transfer Handling change exists.

FAIL if:

- Eligibility SQL changes.
- Teams are manually forced eligible.
- Transfer Handling rules or tests change.

## 17. Risks and Unresolved Evidence

### Confirmed risks

- Fixture ingestion may create or clear current state today.
- The all-Leagues path is not a recurring lifecycle owner.
- Existing null rows cannot be repaired safely without Provider evidence.

### Unresolved blockers

- `/leagues` response completeness.
- `/leagues` pagination behavior.
- Explicit Boolean coverage for all historical seasons.
- Provider quota and 429/retry limits.
- Exact accepted schedule.
- Optional recovery script location/convention.
- Whether existing deployment artifacts match workspace source for every relevant file.

### Explicit implementation blocker

No implementation should start until the Provider contract and quota evidence is available and separately approved. The plan is ready structurally but incomplete as an execution authorization.

## 18. Explicit User Approval Requirements

Before implementation:

1. Approve this implementation plan.
2. Approve any read-only Provider contract verification.
3. Approve the exact authoritative endpoint and pagination behavior.
4. Approve the schedule and request-budget limit.
5. Approve the exact implementation file set and optional recovery tooling convention.

Before runtime:

1. Approve code deployment.
2. Approve Worker restart or runtime activation if required.
3. Approve Provider synchronization execution.
4. Approve the recovery dry-run.
5. Approve the recovery apply.
6. Approve actual Squad eligibility verification and any later Auto Sync enablement.

No implementation approval is inferred from approval of this plan.

**Final verdict: `IMPLEMENTATION PLAN INCOMPLETE`**
