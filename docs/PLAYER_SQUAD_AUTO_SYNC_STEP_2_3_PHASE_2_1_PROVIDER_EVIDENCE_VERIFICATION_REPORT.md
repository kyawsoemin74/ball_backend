# Squad Auto Sync Step 2.3 — Phase 2.1 Provider Evidence Verification

**Final verdict: `NOT VERIFIED — REAL PROVIDER EVIDENCE MISSING`**

## 1. Executive Summary

No sanitized, complete `/leagues` response package sufficient to prove authoritative current-season semantics was available for this audit.

Existing project documentation contains two real-response examples:

- League `1` / World Cup / season `2026`, with `current=true`
- League `1236` / Como Cup / season `2026`, with `current=true`

It also records a real catalogue request that returned 1,245 League records. Those examples prove that real API-Football detail responses can contain Provider League ID, season year, and explicit `current=true`. They do not prove:

- complete historical season coverage;
- whether `/leagues` is paginated;
- whether `current=false` is explicit provider state rather than a missing/unknown value;
- whether multiple or zero seasons can be current;
- how stale or incomplete responses are identified;
- account quota or request credit cost;
- that the six affected local Leagues return authoritative current season values.

Official API-Football documentation could not be retrieved: the documentation URLs attempted returned HTTP 403. Existing source, tests, and mock fixtures are supporting implementation evidence only, not Provider contract proof.

## 2. Previous Phase 2 Evidence Gap Review

| Previous gap | Current status | Finding |
|---|---|---|
| `/leagues` implementation | RESOLVED | Existing Provider and service methods are verified |
| Provider League identity mapping | RESOLVED | Exact Provider ID mapping exists and is safe by source |
| Fixture NULL protection | RESOLVED | Phase 1 implementation was verified by source and focused tests |
| Complete real `/leagues` season contract | NOT VERIFIED | No complete sanitized response package |
| Meaning of `seasons[].current` | NOT VERIFIED | Recorded examples show true but do not establish universal semantics |
| Multiple/no-current seasons | NOT VERIFIED | No real response or official documentation establishes these cases |
| `/leagues` pagination/completeness | NOT VERIFIED | Catalogue implementation does not paginate; real paging metadata was not supplied |
| Account/request quota | NOT VERIFIED | No rate-limit headers or account balance evidence |
| NULL six-record recovery | NOT VERIFIED | Provider evidence for the six local identities is missing |

## 3. Audit Scope and Safety Confirmation

Read-only evidence verification was performed. No:

- source code or tests were modified;
- migration or database operation was run;
- database record was changed;
- Provider or external API request was made;
- League, Squad, or Scheduler synchronization was triggered;
- Docker, API, Worker, PostgreSQL, or Redis runtime state was changed;
- environment or configuration was changed;
- API key or account credential was exposed.

Existing Phase 1 changes and previous reports were preserved.

Evidence used:

1. Existing project documentation and recorded real Provider examples.
2. Existing source-code call paths.
3. Existing test fixtures and test-only evidence.
4. Official documentation URL attempts.

Official documentation and real response fetching could not be completed within the required restrictions.

## 4. Official Provider Contract Findings

### Documentation access

The following official documentation URLs were attempted and returned HTTP 403:

- `https://www.api-football.com/documentation-v3`
- `https://www.api-football.com/documentation-v3#tag/Leagues/operation/get-leagues`
- `https://v3.football.api-sports.io/documentation`
- `https://api-sports.io/documentation/football/v3`

Therefore official documentation evidence is `UNVERIFIED`.

| Question | Official Documentation Evidence | Verdict |
|---|---|---|
| Supported `/leagues` parameters | Not accessible | UNVERIFIED |
| `id` parameter behavior | Not accessible | UNVERIFIED |
| `season` parameter behavior | Not accessible | UNVERIFIED |
| `current` parameter behavior | Not accessible | UNVERIFIED |
| `country` parameter behavior | Not accessible | UNVERIFIED |
| `/leagues` response envelope | Recorded response examples, but no official contract | PARTIALLY VERIFIED |
| `seasons[]` fields | Recorded examples show year and current | PARTIALLY VERIFIED |
| Paging fields | No verified official or real paging evidence | UNVERIFIED |
| Rate-limit information | No official or live rate-limit evidence | UNVERIFIED |
| Whether multiple/no season can be current | No verified documentation | UNVERIFIED |

No official documentation claim is inferred into an implementation fact.

## 5. Real Provider Response Evidence

### Existing recorded real evidence

#### `REAL PROVIDER RESPONSE: AVAILABLE — PARTIAL`

1. [PHASE_4_REAL_DB_PROVIDER_VERIFICATION_REPORT.md](./PHASE_4_REAL_DB_PROVIDER_VERIFICATION_REPORT.md)
   - Records a real Provider catalogue request returning 1,245 League records.
   - Records a detailed `/leagues?id=1` response.
   - Response status is not recorded in this report.
   - `results` and paging values are not recorded.
   - Retrieval date is not recorded.

2. [PHASE_4_REAL_LEAGUE_RUNTIME_SYNC_VERIFICATION_REPORT.md](./PHASE_4_REAL_LEAGUE_RUNTIME_SYNC_VERIFICATION_REPORT.md)
   - Records a real response for League `1236` / Como Cup.
   - Contains a season array with one `year=2026` and `current=true`.
   - Retrieval date and raw envelope/paging metadata are not recorded.

3. [PHASE_4_REAL_LEAGUE_IDENTITY_RUNTIME_VERIFICATION_REPORT.md](./PHASE_4_REAL_LEAGUE_IDENTITY_RUNTIME_VERIFICATION_REPORT.md)
   - Records the same real League `1236` response shape.
   - It is corroborating runtime evidence, not an independent complete contract sample.

### Required evidence that is unavailable

- Complete raw sanitized `/leagues` response for the affected Leagues.
- `/leagues` catalogue response with paging fields.
- Sanitized detail responses for the six known Provider League identities:
  - `39`
  - `135`
  - `334`
  - `99`
  - `5`
- A real no-current response.
- A real multiple-current response or official statement that it is possible.
- Real rate-limit headers or account quota/status evidence.
- Retrieval date and raw HTTP status for all evidence.

No synthetic response was created to fill these gaps.

## 6. Response Field Validation

| Field | Real Evidence | Null/Missing Unknown | Type | Intended Maintenance Use |
|---|---|---|---|---|
| `response[].league.id` | Verified in two real League examples and one catalogue summary | Unknown for malformed rows | Integer in examples | Safe exact identity only |
| `league.name` | Verified in examples | Unknown | String in examples | Not authoritative for season state |
| `country` | Verified in examples | Code may be null in real examples | Object/string variants | Not needed for season state |
| `seasons[].year` | Verified in examples | Unknown | Integer in examples | Safe only after positive-year validation |
| `seasons[].start` | Source parsing support only | Unknown | ISO string in implementation assumptions | Not needed to prove current |
| `seasons[].end` | Source parsing support only | Unknown | ISO string in implementation assumptions | Not needed to prove current |
| `seasons[].current` | Verified `true` in real examples | Missing/null behavior unknown | Boolean in examples | Cannot yet be used for universal maintenance |
| `seasons[].id` | Not proven in real examples | Unknown | Unknown | Optional, not a matching key |
| `paging.current` | Not recorded | Unknown | Unknown | Pagination status unverified |
| `paging.total` | Not recorded | Unknown | Unknown | Pagination status unverified |
| `results` | Not recorded for real League examples | Unknown | Unknown | Completeness unverified |

Classification:

- Direct real evidence: Provider League ID, name, country, season year, and `current=true`.
- Unverified real evidence: null/missing fields, complete season arrays, paging, no-current and multiple-current semantics.

## 7. Current-Season Semantics

### Verified

- The real recorded examples contain `seasons[].current=true` for a Provider League.
- Fover currently does not derive current status locally from fixture activity or season dates.
- Fover's existing season sync validates `current` as Boolean when supplied and rejects multiple `current=true`.

Evidence:

- [league_season_sync_service.py](../app/services/league_season_sync_service.py#L42)
- [season real League examples](./PHASE_4_REAL_LEAGUE_RUNTIME_SYNC_VERIFICATION_REPORT.md#L38)

### UNVERIFIED

- Universal meaning of `current=true`.
- Whether false is an explicit Provider assertion.
- Difference between missing `current` and `current=false`.
- Whether zero seasons can be current.
- Whether multiple seasons can be current.
- Whether the indicator changes during the season.
- Whether historical seasons are always included.
- Whether every real League response is authoritative and complete.

### Scenario evaluation

| Scenario | Evidence | Safe Handling |
|---|---|---|
| Exactly one current season | Real examples show one true season | Candidate only after complete snapshot validation |
| No current season | NOT VERIFIED | Preserve existing state; do not infer false |
| Multiple current seasons | NOT VERIFIED | Reject ambiguous League response |
| Missing `current` field | NOT VERIFIED for Provider behavior | Treat unknown as unknown |
| Missing season year | Source validation exists | Reject invalid season record |
| Duplicate season records | Source validation exists | Reject or isolate ambiguous records |
| Incomplete response | NOT VERIFIED | Preserve existing state |
| Provider error | Source/HTTP implementation exists | Preserve existing state |

No Provider evidence establishes that the latest year or newest date is current.

## 8. Response Completeness and Pagination

`LeagueProvider.get_all_leagues()` currently performs exactly one call to `/leagues`:

- [league_provider.py](../app/providers/league_provider.py#L21)

It does not inspect `paging.current` or `paging.total`, and it does not collect additional pages.

`LeagueProvider.get_league_details(id)` performs a single identity-filtered detail call:

- [league_provider.py](../app/providers/league_provider.py#L15)

Known real catalogue evidence says 1,245 League records were returned. It does not state whether:

- that was the whole catalogue;
- one or multiple pages were used;
- all historical seasons were included;
- paging metadata existed;
- `response` was complete.

Filtering by `id` in Fover is source-verified. It does not prove complete historical season coverage or Provider completeness semantics.

### Completeness requirements

Before a response can be authoritative, evidence must establish:

1. exact Provider identity;
2. complete target League season array;
3. explicit Boolean `current` for every relevant season;
4. uniqueness of Provider season year;
5. one or zero/multiple-current semantics;
6. no response truncation or omitted historical seasons;
7. valid success envelope and paging coverage;
8. Provider errors and 429/timeout do not masquerade as success.

Without this evidence, `/leagues` cannot be classified as sufficient for automatic writes.

## 9. Provider Request and Quota Impact

### Verified source behavior

- Normal `/leagues` calls use `FootballAPIClient.get()`.
- Timeout is 30 seconds and default retries are 2, for up to three attempts.
- HTTP 429 is categorized but normal League calls do not use Retry-After-aware delay logic.
- Provider metrics track success, HTTP, timeout, provider, duration, and retry attempts.
- No local `/status` helper or account quota model exists.
- No League request cache or global quota manager exists.

Evidence:

- [football_client.py](../app/services/base/football_client.py#L145)
- [monitoring.py](../app/monitoring.py#L117)
- [league_provider.py](../app/providers/league_provider.py#L21)

### Request scenarios

| Scenario | Verified Count | Estimated Count | Evidence |
|---|---:|---:|---|
| Single League lookup | 1 | 1 | `get_league_details(id)` calls `/leagues` once |
| Multiple League lookup | 1 source call for all-Leagues, no pagination | Unknown | `get_all_leagues()` has one call; pagination unverified |
| One maintenance cycle | 1 if all-Leagues path is chosen | 1 or `N` by implementation | No maintenance implementation exists |
| Daily maintenance | No existing job | 1 per run, plus overlap | No schedule exists |
| Pagination | UNVERIFIED | 1 + pages | LeagueProvider does not paginate |
| Retry | Up to 3 attempts | 3 for default retry settings | Source code proves only retry count |
| Per-League detail fallback | One per target League | `N` requests | Detail method supports ID parameter |

`ACCOUNT QUOTA: NOT VERIFIED`

No account daily allowance, remaining credit, plan limit, or rate-limit header was available. No API-Football `/status` call was made. The Provider's 1,245-League catalogue response does not establish request cost or account quota.

## 10. Fover League and Season Identity Mapping

### Verified

- Canonical local League identity is independent from Provider ID.
- `LeagueRepository.find_by_provider_identity()` performs exact Provider/Provider-ID lookup.
- It raises ambiguity for duplicate local identities.
- Maintenance should key by local League ID plus exact Provider League ID.
- Season matching in Fover uses local League ID plus normalized season string.
- Duplicate `(league_id, season)` rows are blocked by a unique constraint.

Evidence:

- [league_repository.py](../app/repositories/league_repository.py#L12)
- [league_season.py](../app/models/league_season.py#L8)
- [league_season_sync_service.py](../app/services/league_season_sync_service.py#L42)

### Source-code update safety

The repository's conflict update now:

- inserts `current=NULL` for unknown fixture-only data;
- omits `current` from conflict updates when the incoming value is `None`;
- writes explicit Boolean state from authoritative input.

Evidence:

- [league_season_repository.py](../app/repositories/league_season_repository.py#L34)

This prevents unknown fixture values from clearing existing state. It does not prove Provider authority.

## 11. NULL Season Recovery Readiness

Historical evidence from the prior database audit found six matching LeagueSeason rows:

| Local League | Provider Identity | Season | Recovery Readiness |
|---|---|---|---|
| 1293 | 39 | 2025 | NOT VERIFIED |
| 1293 | 39 | 2026 | NOT VERIFIED |
| 1295 | 135 | 2026 | NOT VERIFIED |
| 1338 | 334 | 2026 | NOT VERIFIED |
| 1421 | 99 | 2026 | NOT VERIFIED |
| 1689 | 5 | 2026 | NOT VERIFIED |

This table uses historical audit evidence. Live database verification was not repeated in this phase.

Recovery is not ready because:

- no complete/verified real response is available for these Provider IDs;
- exact current season status is not established;
- season array completeness is not established;
- no response demonstrates no/multiple current semantics;
- paging and provider quota are unverified.

No NULL record may be assigned TRUE or FALSE from guesswork.

## 12. Phase 1 Regression Confirmation

Verified in source:

- fixture parsing remains unchanged;
- fixture ingestion calls `upsert_season()` without `current`;
- `upsert_season()` defaults `current=None`;
- repository conflict updates omit `current` for unknown status;
- explicit TRUE/FALSE remains writable;
- new unknown seasons remain NULL;
- unknown status is not converted to FALSE.

Evidence:

- [fixture_sync_service.py](../app/services/fixture_sync_service.py#L586)
- [league_season_sync_service.py](../app/services/league_season_sync_service.py#L141)
- [league_season_repository.py](../app/repositories/league_season_repository.py#L34)

Existing Phase 1 report records 42 relevant tests and 14 fixture integration tests passing. The report's real-PostgreSQL behavior remains an isolated verification gap.

No Phase 1 regression was found in source. No source or test modification was performed during this audit.

## 13. Evidence Gaps Still Open

### Critical

1. Official Provider documentation response contract.
2. Sanitized complete `/leagues` response.
3. Sanitized detail responses for the six affected Provider League IDs.
4. Paging/`results` metadata and complete season-array coverage.
5. Meaning of `current=true`, `current=false`, missing, and null.
6. Multiple/no-current-season semantics.
7. Account quota and remaining credits.
8. Real 429/Retry-After behavior.

### Operational

1. Whether all-Leagues or per-League lookup is authoritative.
2. Whether existing League Sync call and maintenance overlap.
3. Exact request count for paginated responses.
4. Runtime Worker replica count and overlap.
5. Isolated PostgreSQL conflict and concurrency behavior.

### Data recovery

1. Live confirmation of the six stored local identities.
2. Provider verification for exact season/year status.
3. Dry-run and explicit apply approval.

## 14. Final Verdict

**`NOT VERIFIED — REAL PROVIDER EVIDENCE MISSING`**

Existing real response records prove only that the Provider can return explicit `current=true` in a one-season response. They do not prove the complete contract required for an authoritative maintenance process. Official documentation could not be retrieved.

Implementation planning should remain blocked until the real evidence package listed below is provided.

## 15. Recommended Next Step

The user should obtain and sanitize the following evidence manually, using Postman or an approved API client:

1. One `/leagues?id=<known provider league id>` response.
2. If testing the maintenance design, the `/leagues` all-Leagues response or a relevant set of responses.
3. Do not include the API key or authorization headers.
4. Include:
   - request endpoint;
   - non-secret query parameters;
   - retrieval date;
   - HTTP status;
   - `get`, `parameters`, `errors`, `results`, `paging`, and `response`;
   - all `seasons` entries for the selected League.
5. If available, include sanitized response headers:
   - `Retry-After`;
   - rate-limit headers;
   - remaining/daily request headers.
6. Do not provide account credentials or secrets.

Also obtain official documentation or a sanitized official contract page covering:

- `/leagues` parameters;
- pagination;
- seasons and `current`;
- no/multiple-current behavior.

If the evidence is supplied, implementation planning can proceed to a revised evidence-based plan. NULL recovery must remain separate and explicitly approved.
