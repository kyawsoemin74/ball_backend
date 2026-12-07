# Squad Auto Sync Step 2.3 — Phase 2 Season Maintenance Evidence Audit

**Final verdict: `NOT READY — EVIDENCE GAPS`**

The repository supports a bounded implementation, and Phase 1 correctly protects existing LeagueSeason current values from unknown fixture data. However, the evidence does not prove API-Football `/leagues` current-season semantics, complete response coverage, pagination behavior, or Provider quota impact. Season Maintenance implementation must remain blocked until these evidence gaps are closed through separately approved verification.

## 1. Executive Summary

### Verified

- `LeagueProvider.get_all_leagues()` implements `GET /leagues`.
- `LeagueProvider.get_league_details()` implements `GET /leagues?id=<provider_league_id>`.
- Existing League synchronization consumes `response[*].league.id` and `response[*].seasons`.
- Exact local-to-Provider League identity matching is available by `(provider, provider_id)`.
- Existing season synchronization validates positive season years, `current` Boolean types, duplicate seasons, and multiple `current=true` seasons.
- Existing PostgreSQL and scheduler primitives can support per-League atomic writes and cross-Worker/global locking.
- Phase 1 changed the LeagueSeason conflict upsert so `current=NULL` does not overwrite an existing TRUE/FALSE value; new rows still insert unknown status.
- Existing provider response records prove one real response can contain a League ID and a `seasons` array with `current=true`.

### Not verified

- Whether `/leagues` always returns complete historical seasons for every target League.
- Whether `current=true` is guaranteed to represent exactly one Provider-authoritative current season for every League.
- Whether a League can report no current season or multiple current seasons.
- Whether `/leagues` is paginated and whether the implementation handles it.
- Whether an empty or partial catalogue is distinguishable from success.
- Whether response data is authoritative for historical deactivation decisions.
- Actual Provider daily quota, remaining credits, 429 behavior, and whether `/status` is available for this account.
- Whether a daily all-Leagues maintenance request would overlap/supplement existing League Sync usage within quota.

### Assessment

The architecture is implementable only after the above contract and quota evidence is established. Source review does not constitute Provider contract evidence.

## 2. Audit Scope and Safety Confirmation

This audit was source/documentation/read-only review only.

No:

- source code or tests were modified;
- migration or database operation was run;
- database record was changed;
- Provider or external API request was made;
- synchronization or Scheduler job was triggered;
- Docker container or Worker was restarted;
- configuration or environment changed;
- Redis data was changed;
- Squad Auto Sync was enabled.

Existing Phase 1 changes and all other uncommitted work were preserved.

The audit inspected repository evidence, existing recorded Provider reports, tests, and approved design documents. It did not attempt live Provider verification.

## 3. Existing Provider `/leagues` Integration

### A1 evidence table

| Question | Classification | Evidence | Line-range/source |
|---|---|---|---|
| `/leagues` implemented | VERIFIED | `LeagueProvider.get_all_leagues()` calls `/leagues` | [league_provider.py](../app/providers/league_provider.py#L21) |
| Detail implementation | VERIFIED | `get_league_details(provider_id)` calls `/leagues` with `id` | [league_provider.py](../app/providers/league_provider.py#L15) |
| Name lookup implementation | VERIFIED | `get_leagues_by_name(name)` calls `/leagues` with `name` | [league_provider.py](../app/providers/league_provider.py#L18) |
| Service calling all-Leagues method | VERIFIED | `LeagueService.get_all_leagues()` delegates to `LeagueProvider` | [league_service.py](../app/services/league_service.py#L213) |
| Public facade | VERIFIED | `football_service.get_all_leagues()` delegates to LeagueService | [football.py](../app/services/football.py#L287) |
| Existing League sync use | VERIFIED | `LeagueSyncService.sync_all_leagues()` calls injected `fetch_all_leagues` | [league_sync_service.py](../app/services/league_sync_service.py#L258) |
| Admin route use | VERIFIED | `POST /api/leagues/sync` calls `football_service.sync_all_leagues()` | [leagues.py](../app/api/leagues.py#L108) |
| Pagination support | UNVERIFIED | `get_all_leagues()` performs one HTTP GET and has no paging loop | [league_provider.py](../app/providers/league_provider.py#L21) |
| League detail pagination | NOT APPLICABLE | Detail query is identity-filtered; no pagination loop exists | [league_provider.py](../app/providers/league_provider.py#L15) |
| Generic response validation | PARTIALLY VERIFIED | Client returns JSON; LeagueSync requires top-level `response`, but no complete season contract validation exists | [league_sync_service.py](../app/services/league_sync_service.py#L258), [league_season_sync_service.py](../app/services/league_season_sync_service.py#L42) |
| HTTP error handling | VERIFIED | Shared client retries, records status categories, and returns `None` or metadata depending on method | [football_client.py](../app/services/base/football_client.py#L145) |
| 429/Retry-After handling | PARTIALLY VERIFIED | Normal `get()` categorizes 429 and retries generically; it does not specially parse Retry-After | [football_client.py](../app/services/base/football_client.py#L145) |

The normal League methods use `FootballAPIClient.get()`, not `get_with_metadata()`. They receive `None` on final transport/HTTP failure or a JSON payload on a successful HTTP response, but do not provide structured Provider diagnostic data in the League result.

## 4. Provider Response Contract

### Recorded response fields

| Field | Exists | Source | Validation | Classification |
|---|---|---|---|---|
| Provider League ID | Yes in examples | Real `/leagues?id=1` and catalog response | Existing code consumes `league.id` | VERIFIED |
| League name | Yes in examples | Real `/leagues?id=1` and `/leagues?id=1236` | Season sync does not require name; onboarding validates | VERIFIED |
| Country information | Yes in examples | Recorded real responses | Country sync/onboarding logic consumes it | VERIFIED |
| Season year | Yes in examples | Season arrays in real and test responses | `normalize_season()` requires a positive integer/year | VERIFIED |
| Season start | Yes in implementation schema | `_parse_provider_date()` exists | Optional ISO date parsing | PARTIALLY VERIFIED |
| Season end | Yes in implementation schema | `_parse_provider_date()` exists | Optional ISO date parsing | PARTIALLY VERIFIED |
| Explicit `current` | Yes in examples | Real League detail and League catalog fixtures | Sync code requires Boolean if non-`None`; missing/`None` is permitted | PARTIALLY VERIFIED |
| Season Provider ID | Optional in implementation | Sync reads `season_data.id` | Stored as string or `None`; no uniqueness rule beyond year | PARTIALLY VERIFIED |
| Paging envelope | No League-specific implementation | HTTP payload may contain paging | No LeagueProvider paging validation | UNVERIFIED |

Evidence of a real recorded response:

```json
{
  "league": {"id": 1, "name": "World Cup", "type": "Cup"},
  "country": {"name": "World", "code": null},
  "seasons": [{"year": 2026, "current": true}]
}
```

This is recorded evidence for two example/sanitized Provider League responses, not evidence for all Leagues or for historical completeness.

The same real catalog audit reports 1,245 League records and a current `2026` season for its selected record. It does not include a paging envelope or prove complete/authoritative coverage. [PHASE_4_REAL_DB_PROVIDER_VERIFICATION_REPORT.md](./PHASE_4_REAL_DB_PROVIDER_VERIFICATION_REPORT.md#L32).

## 5. Current-Season Semantics

| Question | Classification | Evidence |
|---|---|---|
| `current` explicitly supplied by Provider in recorded examples | VERIFIED | Recorded League responses include `"current": true` |
| Does it mean “authoritative current season” universally? | UNVERIFIED | No complete Provider contract, account, or multi-League evidence |
| Calculated locally? | REJECTED | The existing code preserves Provider `current` rather than deriving it locally |
| Multiple seasons marked current | UNVERIFIED | Sync rejects a payload containing multiple `current=true`; recorded evidence does not prove Provider can never do this |
| No season marked current | UNVERIFIED | Sync permits `current=None`, but no real no-current response is recorded |
| Historical seasons included | UNVERIFIED | Example arrays show seasons, but coverage of all historical seasons is not proven |
| Response completeness | UNVERIFIED | No League paging/coverage validation exists |
| Indicator changes during a season | UNVERIFIED | No Provider lifecycle/transition evidence |
| Response can be stale or incomplete | UNVERIFIED | Empty/partial response handling is local behavior, not Provider semantics |

The code interprets the Provider's explicit Boolean only. It does not infer current from year, fixture, Match activity, start/end date, or Team context.

The existing `_current_season()` helper in `PlayerMasterRebuildService` requires exactly one `current=true` season, but this helper is implementation logic, not proof of Provider semantics. [player_master_rebuild_service.py](../app/services/player_master_rebuild_service.py#L124).

## 6. Response Completeness and Pagination

### Existing `/leagues` behavior

- `get_all_leagues()` calls `/leagues` once and does not inspect `paging`.
- `get_league_details()` calls `/leagues?id=<id>` once.
- No LeagueProvider pagination or coverage merge is implemented.
- `LeagueSyncService.sync_all_leagues()` takes `result.get("response", [])`.
- It does not prove that an absent or empty response is complete.
- It onboards or updates allowed Leagues from whatever response it receives.
- An empty response is currently logged and processed without a separate maintenance-specific fail-safe.

The generic Football client retries transport/HTTP failures and finally returns `None` from `get()`, but the League flow does not combine metadata with the result. An empty list therefore cannot be distinguished reliably from a failed, incomplete, or complete no-League response by the existing all-Leagues path.

### Response validation evidence required

Before maintenance can use `/leagues` for writes, separate evidence must establish:

1. The `/leagues` request returns all relevant Leagues or the same League only.
2. Pagination metadata and page count are present and stable.
3. Every target League response includes a complete season array.
4. Every season entry supplies explicit Boolean `current`.
5. Multiple and zero-current semantics are Provider-defined.
6. An empty response has a success/error distinction.
7. Provider errors cannot be represented as an apparently successful empty payload.
8. Stale/cached response behavior is not being relied upon.

Until that is proven, a complete all-Leagues response is not established.

## 7. League Identity Matching

### Verified

- The canonical existing identity is `League.provider + League.provider_id`.
- `LeagueRepository.find_by_provider_identity()` requires exact Provider and Provider-ID match.
- Duplicate local matches for one identity raise an ambiguity error.
- `LeagueRepository.attach_provider_identity()` preserves local League ID and attaches Provider identity.
- `PlayerMasterRebuildService` does exact numeric Provider-ID lookup when a local League already has Provider ID.
- Maintenance can be safely keyed by Allowed League ID plus exact Provider ID.

[league_repository.py](../app/repositories/league_repository.py#L12)
[league_repository.py](../app/repositories/league_repository.py#L42)

### Partially verified

- Country/name matching is used by identity recovery and only as a fallback.
- It requires exactly one exact name match and may also check country.
- It is not evidence that name/country matching should drive authoritative season writes.

For Season Maintenance, exact Provider ID match is required. Name-only matching must not be used.

### Unverified

- Whether duplicate Provider League IDs exist in real `/leagues` response.
- Whether one Provider League ID could map to multiple local rows despite repository ambiguity checks.
- Whether stale local Provider-ID mappings exist for the affected local Leagues.

The current six affected local Leagues in the existing audit have valid local API-Football Provider IDs. Their Provider-season values remain unverified.

## 8. Provider Quota and Request Cost

### Existing implementation accounting

- `FootballAPIClient.request()` retries transport/HTTP failures and has request metrics for success, HTTP, timeout, provider, and retry outcomes.
- `PROVIDER_REQUESTS`, `PROVIDER_DURATION`, and `PROVIDER_RETRIES` are available in monitoring.
- There is no `/status` helper or stored account/quota model.
- There is no API-credit/daily-accounting state in the repository.
- League sync and identity recovery do not use a global quota manager.
- `/leagues` calls are not cached in an existing LeagueSeason maintenance component.
- Redis is not used as a lease for Provider League catalogue requests.

[football_client.py](../app/services/base/football_client.py#L145)
[monitoring.py](../app/monitoring.py#L117)
[config.py](../app/core/config.py#L1)

### Request scenarios

| Scenario | Verified/request estimate | Evidence | Confidence |
|---|---|---|---|
| One non-paginated all-Leagues maintenance run | 1 HTTP request | `LeagueProvider.get_all_leagues()` has exactly one `client.get("/leagues")` call | PARTIALLY VERIFIED |
| Daily maintenance, no pagination/failure | 1 request/day | A future scheduler would call once/day; no existing job exists | ESTIMATE |
| Pagination required | 1 + additional page requests | No verified `/leagues` paging implementation; provider response could require merge | UNVERIFIED |
| Per-League detail fallback | `N` requests where `N` is dynamic Allowed League count | Existing detail method supports ID parameters; no maintenance loop exists | ESTIMATE |
| Failure/retry | Up to 3 attempts for normal `get()` default | `retries=2` means initial request plus 2 retries | VERIFIED from code |
| HTTP 429 | Attempt behavior not fully constrained by Retry-After | Generic client categorizes 429; no delay-aware 429 handling in normal League method | UNVERIFIED |
| Existing League Sync overlap | Possible on admin execution or future schedule | Admin route invokes same all-Leagues endpoint; no quota/overlap manager | PARTIALLY VERIFIED |
| Other workflows | Additional unrelated `/leagues` calls can occur via identity/admin flows | Search found League detail/all-Leagues methods in API and identity recovery | PARTIALLY VERIFIED |

No actual quota limit or live credit balance is available. The Provider return from the real 1,245-League catalog request is recorded, but it does not establish account daily quota or remaining credits.

The existing API-Football `/status` possibility is external product/account information and is not implemented in code. It was not queried during this audit.

No fixed daily target or League batch count is recommended. Per-League detail fallback must not be approved until quota evidence is available.

## 9. Season Maintenance Architecture Readiness

### Update operations

Existing `sync_league_seasons()` can:

- normalize season years;
- parse Provider dates;
- validate explicit Boolean `current`;
- reject duplicate seasons;
- reject multiple `current=true`;
- upsert metadata and current flags;
- preserve other season metadata according to repository behavior.

[league_season_sync_service.py](../app/services/league_season_sync_service.py#L42)

Existing `LeagueSeasonRepository.upsert_one()` can:

- insert unknown/explicit state;
- omit `current` from conflict updates when incoming state is `None`;
- write explicit Boolean state with `EXCLUDED.current`;
- preserve existing TRUE/FALSE when fixture input supplies `NULL`.

[league_season_repository.py](../app/repositories/league_season_repository.py#L34)

This proves the storage primitive can support safe unknown state and explicit authoritative updates, subject to PostgreSQL behavior tests.

### Update safety gaps

The existing full League sync is not a season-only maintenance primitive:

- It also resolves/onboards League masters.
- It updates/creates League master metadata.
- It iterates all returned filtered Leagues.
- It does not fully preflight a complete season snapshot against every existing local season.
- It does not separate Provider request failure from an empty response.
- It is API-triggered and not Worker-scheduled.

Therefore the existing `sync_all_leagues()` should not be used unchanged as a recurring authority-maintenance job.

### Atomic transaction support

- Repositories do not commit or rollback.
- Service/API callers own commits.
- The existing transaction-scoped resource lock can protect a named resource.
- A maintenance implementation can open one async session and one transaction per League.
- No HTTP request should occur while holding the write transaction.
- One League can be processed independently while later Leagues continue.

[resource_lock.py](../app/services/resource_lock.py#L87)

The existing season sync does not itself own `commit`/`rollback`. Atomicity must be enforced by the future job/service caller, not by the repository.

## 10. Atomicity and Failure Handling

| Scenario | Required future behavior | Existing support | Classification |
|---|---|---|---|
| Valid complete League snapshot | Commit all season rows for that League together | Repository upserts; caller owns transaction | PARTIALLY VERIFIED |
| Invalid/missing League snapshot | No write for that League | Sync validates some fields but does not implement completeness/preflight | PARTIALLY VERIFIED |
| Provider timeout/failure | Preserve state | HTTP client returns `None` in normal path; caller must fail closed | PARTIALLY VERIFIED |
| Empty response | Not automatically authoritative | Existing sync sees no/empty data ambiguously | UNVERIFIED |
| Partial response | Must preserve all existing state | No coverage/preflight exists | UNVERIFIED |
| Multiple current seasons | Reject no writes | Existing season sync rejects >1 `current=true` | VERIFIED |
| Duplicate season records | Reject no writes | Existing sync rejects duplicate normalized year | VERIFIED |
| Persistence exception | Rollback only affected League | SQLAlchemy transaction conventions; repository-neutral ownership | PARTIALLY VERIFIED |
| Other valid Leagues | Continue after isolated League failure | Not implemented in existing season sync; future job loop can add it | PROPOSED, not verified |
| Partial update within one League | No commit | Requires caller transaction | VERIFIED architecture pattern |

The existing service has no database transaction wrapper and no explicit check that every existing LeagueSeason row is covered by the Provider snapshot. Those checks are required before implementation.

## 11. Worker Scheduling and Concurrency

### Verified conventions

- `LiveUpdateScheduler.start()` registers all current jobs and starts APScheduler.
- `max_instances=1` exists on existing jobs.
- A dedicated scheduler service is started only in `worker.py`/`scheduler_service.py`.
- The API does not start the APScheduler jobs.
- Pinned PostgreSQL advisory locks support cross-Worker exclusion.
- `_acquire_advisory_lock()` and `_release_advisory_lock()` exist and verify unlock on the pinned connection.
- `run_with_resource_lock(db, "league", "all", ...)` is used by the existing Admin League Sync route.

[scheduler.py](../app/services/scheduler.py#L554)
[worker.py](../worker.py#L1)
[scheduler_service.py](../scheduler_service.py#L1)
[scheduler.py](../app/services/scheduler.py#L1781)
[leagues.py](../app/api/leagues.py#L108)

### Missing maintenance

- There is no existing `sync_league_seasons` Scheduler job.
- `EXPECTED_JOB_IDS` does not include Season Maintenance.
- The existing Worker does not periodically call `sync_all_leagues()`.
- Therefore no current recurring current-season maintenance is verified.

### Concurrency assessment

The existing architecture can support:

- a global pinned-connection advisory lock for duplicate maintenance job execution;
- a separate transaction-scoped `"league","all"` lock for coexistence with Admin League Sync;
- `max_instances=1` for duplicate submissions inside one process.

No maintenance implementation exists yet, so actual two-Worker overlap behavior is not runtime verified.

## 12. NULL Season Recovery Readiness

### Known local evidence

The existing Step 2.1 audit verified:

- six matching LeagueSeason rows with `current=NULL`;
- local League IDs and Provider League IDs for all six;
- season values `2025` for League 1293 and `2026` for five/all remaining contexts;
- 133 Teams pass every condition except `current=true`.

The exact mapping from local League to Provider League is:

| Local League | Provider League ID | Season |
|---|---:|---|
| 1293 | 39 | 2025 and 2026 |
| 1295 | 135 | 2026 |
| 1338 | 334 | 2026 |
| 1421 | 99 | 2026 |
| 1689 | 5 | 2026 |

This mapping is historical database evidence, not a live Provider-authority verification.

### Recovery readiness

| Requirement | Status | Explanation |
|---|---|---|
| Identify exact affected local rows | VERIFIED | Read-only audit reports exact IDs and League/season values |
| Map local League to Provider League | VERIFIED locally | Valid non-null API-Football Provider IDs exist |
| Obtain Provider season records | UNVERIFIED | No approved live Provider request was made |
| Prove response is complete | UNVERIFIED | Pagination/completeness contract remains unknown |
| Prove exact season is current | UNVERIFIED | Multiple/no-current/stale semantics not verified |
| Independently process one League | PARTIALLY VERIFIED | Architecture supports per-League transactions; job implementation absent |
| Safely handle missing evidence | BLOCKED | Requires Provider verification and implementation guards |

Automatic recovery is not safe yet. It must remain dry-run-only until at least one authoritative response is proven complete and exact season semantics are documented. Ambiguous, partial, failed, or stale evidence must leave rows `NULL`.

Separate approval is required for:

- read-only Provider verification;
- recovery query implementation;
- dry-run review;
- apply approval;
- database backup/snapshot procedure;
- post-recovery read-only verification.

## 13. Phase 1 Regression Check

Phase 1 source behavior is verified in code:

- unknown `row["current"]` omits `current` from the PostgreSQL conflict update set;
- explicit Boolean values include `current`;
- `LeagueSeasonSyncService` no longer treats unknown status as a mismatch solely against an existing TRUE/FALSE value;
- fixture ingestion still calls `upsert_season()` without `current`;
- fixture season information is not treated as TRUE or FALSE.

[league_season_repository.py](../app/repositories/league_season_repository.py#L34)
[league_season_sync_service.py](../app/services/league_season_sync_service.py#L105)
[fixture_sync_service.py](../app/services/fixture_sync_service.py#L586)

Regression evidence:

- 42 relevant LeagueSeason/League/fixture-pagination tests passed.
- 14 existing fixture integration tests passed.
- Focused SQL-construction tests verify the conditional conflict set.

This does not prove real PostgreSQL conflict behavior. It must be tested against an isolated PostgreSQL database in implementation verification.

No phase 1 conflict with:

- Squad eligibility: no eligibility rule was changed;
- fixture season parsing: unchanged;
- Redis: no cache behavior changed;
- Transfer Handling: no transfer code changed.

## 14. Evidence Gaps

### Critical

1. Official/recorded Provider contract for `/leagues` pagination and completeness.
2. Provider meaning of `current` across seasons and seasons that are not yet/currently historical.
3. Cases with zero, multiple, missing, or null `current`.
4. Live/sanitized response for at least all affected local Leagues or exact detail IDs.
5. Live account quota, remaining credits, `/status` availability, and 429/Retry-After behavior.

### Operational

1. Production/Worker replica count.
2. Whether existing manual/full League sync can overlap maintenance.
3. Quota consumption from unrelated `/leagues` calls.
4. Isolated PostgreSQL conflict/transaction test evidence.
5. Runtime lock behavior across duplicate Workers.

### Not required to solve the audit but unresolved

1. Exact date at which current-season indicators change.
2. Whether season arrays include only active/historical seasons or all Provider seasons.
3. Whether stale response caching exists outside this codebase.

## 15. Implementation Risks

- Using `/leagues` without pagination or coverage checks could silently omit target Leagues.
- Treating an empty or partial response as no-current could deactivate valid seasons.
- Inferring current by latest year/date could select wrong/currently unavailable seasons.
- Per-League detail fallback could consume excessive quota.
- Normal daily `get()` retries may make up to three HTTP attempts and are not quota-budget aware.
- Scheduling without a global lock can duplicate all-Leagues Provider requests.
- Scheduling without a transaction-scoped League lock can race Manual League Sync.
- Updating Season metadata and current flags without a complete snapshot could create partial state.
- Name/country identity fallback can map to the wrong local League.
- Existing full League sync can mutate unrelated master data.
- Phase 1 protection is insufficient if an authoritative maintenance service later passes `current=None` from an incomplete snapshot.

## 16. Final Verdict

**`NOT READY — EVIDENCE GAPS`**

Implementation is not safe to begin as Season Maintenance because:

- the current-season semantics are not fully proven;
- `/leagues` completeness and pagination are unverified;
- the quota/account budget is unverified;
- complete response-to-null/no-current handling has no Provider evidence;
- actual provider detail coverage for the six affected local Leagues is unverified.

The existing architecture and Phase 1 changes are compatible with a future fail-closed implementation. They do not replace the missing Provider evidence.

## 17. Recommended Next Step

The next action should be a separately approved, read-only Provider evidence operation using existing credentials only if account and environment approval is granted.

Minimum evidence to collect:

1. Sanitized `GET /leagues?id=<one known provider league>` response, including paging fields and all season entries.
2. Sanitized `GET /leagues` catalog response metadata and paging if present.
3. `/status` or equivalent account/quota result, if available and permitted.
4. Examples for a known no-current season and, if possible, a confirmed transition state.
5. Exact Provider contract/response documentation for League seasons and `current`.

No implementation should proceed until the evidence establishes:

- response completeness;
- pagination behavior;
- explicit Boolean semantics;
- no-current/multiple-current rules;
- quota cost and retry impact.

Only after that evidence and a revised, evidence-based implementation gate should a separate Phase 2 implementation approval be requested.
