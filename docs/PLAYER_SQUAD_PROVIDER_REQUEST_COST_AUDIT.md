# FOVER TEAM SQUAD PROVIDER REQUEST COST AUDIT

**Audit date:** 2026-12-02

**Audit status:** `REQUEST COST PARTIALLY VERIFIED`

**Safety status:** Read-only source and test audit. No Provider call, synchronization trigger, database change, Redis change, migration, Scheduler change, or service restart was performed.

## 1. Executive Summary

The real Team Squad collection path is:

```text
Admin or rebuild caller
  -> PlayerProvider.collect_team_squad()
  -> PlayerProvider.get_team_squad()
  -> app.services.base.football_client.FootballAPIClient.get()
  -> GET https://v3.football.api-sports.io/players/squads
```

Verified request behavior:

- **Minimum HTTP page calls for one complete one-page Squad:** 1.
- **Minimum physical HTTP attempts for one complete one-page Squad:** 1.
- **Maximum HTTP attempts per one page under existing `request()` defaults:** 3.
- Pagination is implemented and sequential.
- The number of pages is `paging.total` returned by API-Football.
- A 2-page snapshot requires 2 successful page calls.
- A 3-page snapshot requires 3 successful page calls.
- An N-page snapshot requires N successful page calls when every page succeeds.
- There is no application-level maximum page count.
- The HTTP client retries its own `GET` up to 2 additional times, for 3 attempts total per logical page.
- It retries timeouts, transport errors, HTTP 429, HTTP 5xx, malformed JSON, and other exceptions in `FootballAPIClient.request()` because of the generic exception loop.
- It does not use exponential backoff.
- Squad collection uses `get()`, not `get_with_metadata()`, so `Retry-After` is not consumed in this path.
- A failed logical page can use 3 physical attempts and stops pagination.
- `collect_team_squad()` reports `pagination.requests` as the number of `get()` calls that returned payload or `None`, not physical HTTP attempts.
- The 931 Phase A weekly estimate is **INCORRECT** under the source-supported assumption of one page per Team per refresh cycle. The 133-Team, one-page baseline is 133 requests for one complete pass.

## 2. Actual Squad Sync Call Chain

### 2.1 Manual Admin call chain

The exact manual call chain is:

```text
POST /api/admin/players/squad-photos/sync/{team_id}
  app/api/admin_player_sync.py:54-164
  -> build_player_sync_service()
     app/api/admin_player_sync.py:46-50
  -> football_service.client
     app/services/football.py:48-68
  -> PlayerProvider(football_service.client)
  -> PlayerSyncService.sync_team_squad()
     app/services/player_sync_service.py:519-760
  -> self.player_provider.collect_team_squad(provider_team_id)
     app/services/player_sync_service.py:552-553
  -> PlayerProvider.get_team_squad()
     app/providers/player_provider.py:20-22
  -> FootballAPIClient.get()
     app/services/base/football_client.py:181-182
```

Evidence:

- `build_player_sync_service()` explicitly creates `PlayerProvider(football_service.client)` at `app/api/admin_player_sync.py:46-50`.
- `football_service` uses `FootballAPIClient()` when no client is injected at `app/services/football.py:48-68`.
- `PlayerSyncService.sync_team_squad()` calls `collect_team_squad()` at `app/services/player_sync_service.py:552-553`.

### 2.2 Direct rebuild call chain

`PlayerMasterRebuildService.sync_team_squad_photos()` and `rebuild()` also call `collect_team_squad()` directly:

- `app/services/player_master_rebuild_service.py:59-72`
- `app/services/player_master_rebuild_service.py:269-272`

This is a separate caller and can generate Provider traffic, but it does not alter `collect_team_squad()`'s request behavior.

## 3. Exact Provider Endpoint

The concrete endpoint is:

```text
GET https://v3.football.api-sports.io/players/squads
```

Evidence:

- Base URL: `app/core/config.py:17-20`
- Path: `app/providers/player_provider.py:20-22`
- HTTP method and central HTTP call: `app/services/base/football_client.py:181-182`

First page parameters:

```json
{"team": 123}
```

Later page parameters:

```json
{"team": 123, "page": 2}
```

Evidence: `app/providers/player_provider.py:38-45`.

Provider Team ID must be positive numeric. Invalid local IDs return `IDENTITY_ERROR` without a Provider call at `app/providers/player_provider.py:24-35`.

## 4. HTTP Request Cost Breakdown

Let:

- `P` = number of paging pages for one Team.
- `A_p` = physical HTTP attempts for page `p`.
- `C` = total physical HTTP attempts for one logical Squad operation.

Verified minimum:

```text
C_min = P
A_p = 1
```

Verified maximum per page:

```text
A_p_max = 1 + retries
         = 1 + 2
         = 3
```

Verified maximum for an N-page operation:

```text
C_max = 3N
```

This upper bound assumes every page consumes all retry attempts. In normal successful HTTP behavior:

```text
C_success = P
```

For mixed outcomes:

```text
C_actual =
  sum physical attempts for all successfully returned pages
  + sum physical attempts for the page that terminates collection
```

### 4.1 Logical operation versus HTTP attempts

| Classification | Definition |
|---|---|
| Logical Squad Sync operation | One call to `sync_team_squad()` or `collect_team_squad()` |
| Logical page call | One call from collector to `client.get()` |
| Physical HTTP attempt | One call through `httpx.AsyncClient.request()` |
| Successful HTTP response | HTTP response parsed successfully |
| Failed HTTP response | 429, 5xx, timeout, transport, or malformed response |
| Retry attempt | A subsequent HTTP attempt for the same logical page |
| Pagination request | A later page call with `page=2...N` |

### 4.2 Batch cost

For `B` Teams:

```text
B_min = sum(P_i)
B_max_retry = sum(P_i * 3)
```

For a batch of 50 one-page Teams:

| Outcome | HTTP attempts |
|---|---:|
| All one page, no retries | 50 |
| One Team exhausts retries, all others one page | 52 |
| All Teams exhaust 3 attempts on page 1 | 150 |

The one-team exhausted case is `49 + 3 = 52`, not `50 + 2`.

For all Teams, failures on a later page may stop each collection at a different number of pages.

## 5. Pagination Behavior

### 5.1 Metadata requirements

Each response must contain:

- `response` as a list
- `paging` as a dict
- integer `paging.current`
- integer `paging.total`
- `paging.total >= 1`
- `paging.current == page`
- stable `paging.total` across pages

Evidence: `app/providers/player_provider.py:74-118`.

The implementation rejects:

- missing pagination
- boolean current/total values
- `total < 1`
- `current > total`
- mismatch between `current` and requested page
- changing total across pages

### 5.2 Page determination

Page count is determined only from `paging.total` in the first valid page. It has no Team roster-size calculation.

```python
while True:
    payload = first page or page-N request
    ...
    if page == expected_total:
        break
    page += 1
```

Evidence: `app/providers/player_provider.py:38-118`.

The page loop starts at `page=1`.

### 5.3 Maximum page limit

**NOT APPLICABLE / UNVERIFIED:**

- No maximum page limit exists in source.
- A malicious or Provider-provided changing/huge `paging.total` can cause unbounded sequential loop count until collection completes or a page fails.
- The existing provider result validation rejects values inconsistent with integer page conditions, but it does not cap the absolute total.

This is a production safety gap for orchestration.

### 5.4 Page failure behavior

If a page returns `None`, malformed payload, Provider `errors`, missing `response`, missing pagination, or identity mismatch:

- collection stops immediately;
- no later pages are requested;
- `FAILED`, `PARTIAL`, or `IDENTITY_ERROR` is returned;
- the existing memberships and successful Squad generation are not changed.

Evidence: `app/providers/player_provider.py:48-118` and `app/services/player_sync_service.py:588-670`.

The HTTP retry layer may have consumed up to three physical attempts before `client.get()` returns `None`.

### 5.5 Concrete examples

| Response | Successful HTTP calls | Maximum HTTP attempts |
|---|---:|---:|
| 1 page | 1 | 3 |
| 2 pages | 2 | 6 |
| 3 pages | 3 | 9 |
| N pages | N | 3N |

The test suite verifies 2-page collection in `tests/test_player_master_rebuild_service.py:18-35`.

Tests cover missing paging and pagination mismatch in `tests/test_player_provider_squad_snapshot.py:36-71`.

### 5.6 Partial pagination acceptance

Partial pagination is not accepted as complete:

- missing paging -> `PARTIAL`;
- changed `paging.total` -> `PARTIAL`;
- missing page/response/malformed data -> `PARTIAL`;
- invalid Team/Player identity -> `IDENTITY_ERROR`;
- only complete/empty provider outcomes advance membership.

Therefore the existing Squad core will not accept partial page coverage as a successful Squad snapshot.

No duplicate-page prevention exists beyond `current == page`. The implementation does not cache repeated page calls or detect duplicate page payload content between separate pages.

## 6. Retry & HTTP 429 Behavior

### 6.1 Retry configuration

`FootballAPIClient.request()`:

- default `retries=2`;
- loop count `attempt in range(retries + 1)`;
- therefore up to 3 attempts for the same logical request.

Evidence: `app/services/base/football_client.py:145-179`.

`FootballAPIClient.get()` passes the default retry value:

```text
get(...) -> request("GET", ..., timeout=timeout)
```

Evidence: `app/services/base/football_client.py:181-182`.

### 6.2 Exception and status retry behavior

For this exact `request()` implementation:

- timeout exceptions are retried;
- transport exceptions are retried;
- HTTP 429 raises `HTTPStatusError` and is retried;
- HTTP 4xx other than 429 is retried on every attempt by the generic exception loop;
- HTTP 5xx is retried;
- JSON parsing exceptions are retried;
- malformed/missing API payload is handled after a response and may also trigger no HTTP retry.

The `request()` implementation increments `PROVIDER_RETRIES` before retrying and does not wait or sleep.

No exponential backoff exists in `FootballAPIClient.request()`.

### 6.3 HTTP 429

Because `collect_team_squad()` uses `get()`:

- a 429 is raised through `response.raise_for_status()`;
- HTTP 429 is classified as `rate_limit`;
- 429 is retried up to the existing 2 additional attempts;
- no `Retry-After` header is read;
- no cooldown is applied;
- after final failure, `None` is returned.

The metadata implementation supports `Retry-After`, but it is used only by `request_with_metadata()` / `get_with_metadata()` and is not used by Squad collection.

Evidence:

- Normal path: `app/services/base/football_client.py:145-179`
- Metadata path: `app/services/base/football_client.py:185-293`
- Squad call: `app/providers/player_provider.py:20-22`

### 6.4 Multiple retry layers

**NOT VERIFIED / NOT PRESENT:**

- The collector does not implement retries.
- `PlayerSyncService.sync_team_squad()` does not retry the collector.
- One HTTP page call therefore has one retry layer inside `FootballAPIClient.request()`.
- Pagination and client retries can multiply sequentially, but they are not nested retry loops: after each page's client retry loop completes, the collector decides whether to fetch the next page.

## 7. Timeout & Error Handling

The default timeout is 30 seconds:

- default `timeout=30.0` in `request()` at `app/services/base/football_client.py:145-149`;
- default `get()` timeout `30.0` at `app/services/base/football_client.py:181-182`.

The HTTP client creates a fresh `httpx.AsyncClient` for each attempt.

For final failure:

- request metrics are incremented with the final exception category;
- `None` is returned;
- `collect_team_squad()` converts the missing payload to `FAILED`;
- `PlayerSyncService` records `FAILED` state;
- existing Squad state and membership remain unchanged.

Evidence:

- `app/services/base/football_client.py:169-179`
- `app/providers/player_provider.py:48-64`
- `app/services/player_sync_service.py:588-598`

There is no application-level total timeout spanning all pages or retries.

## 8. Provider Request Metrics Audit

### 8.1 Existing metrics

`app/monitoring.py:117-132` exposes:

- `fover_provider_requests_total`
  - labels: `method`, `path`, `status`
- `fover_provider_request_duration_seconds`
  - labels: `method`, `path`
- `fover_provider_retries_total`
  - labels: `method`, `path`

Grafana also has a Provider failure query for these counters at `grafana/dashboards/fover-backend-monitoring.json:274-278`.

### 8.2 What existing counters establish

On success:

- one success series increment occurs for the HTTP call that ultimately returns payload.
- intermediate failed attempts do not increment success.

On final failure:

- one terminal failure series increments for the final category.
- intermediate HTTP failures do not increment a separate terminal failure series.

On every retry scheduled:

- `PROVIDER_RETRIES` increments once.

Therefore, for a call to `/players/squads`, a reasonable metric-derived physical attempt formula is:

```text
physical_attempts =
  terminal_success_or_failure_requests
  + provider_retries
```

This remains only an aggregate estimate because `PROVIDER_REQUESTS` may include successful and failed calls from manual sync, rebuild, or other `/players/squads` callers.

### 8.3 What metrics cannot establish

Existing metrics cannot establish:

- which exact Team was synchronized;
- whether requests belong to manual, rebuild, or future Auto Sync;
- exact pagination count per Team;
- exact retry attempt distribution per Team;
- remaining API-Football quota;
- API-Football credits consumed;
- HTTP 429 `Retry-After`;
- exact page number;
- successful page count for a paginated Team.

They can distinguish path and final status, because labels include `/players/squads` and status values.

They cannot directly distinguish logical Squad sync operations from HTTP attempts:

- success/failure metric is terminal per `FootballAPIClient.request()` call;
- retry metric records scheduled retries;
- pagination calls use the same path label.

## 9. Phase A 931 Weekly Request Validation

Phase A reported 931 as:

```text
133 Teams x 1 request per Team x 7 days
```

This calculation is **INCORRECT** for a 7-day refresh where each Team requires a refresh once during the cycle.

Evidence:

- `collect_team_squad()` makes at least one logical HTTP page call per Team.
- It does not schedule refreshes itself.
- Phase A source text conflates 133 Teams with seven daily refreshes at `docs/PLAYER_SQUAD_AUTO_SYNC_PHASE_A_ELIGIBILITY_CAPACITY_AUDIT.md:267-298`.
- The actual one-page complete-pass baseline is 133 HTTP page calls.

The correct 7-day-cycle formula under the one-page assumption is:

```text
133 Teams / 7-day pass
  = 133 logical HTTP page calls during the pass
  = 133 minimum physical HTTP attempts
```

If Phase A intended 7 complete daily passes, 931 would be the count:

```text
133 x 7 = 931
```

But that is not a one-refresh-per-Team in seven days. The source does not show daily one-page calls for each of 133 Teams.

Therefore:

- **931:** INCORRECT as the one-pass 7-day baseline.
- **133:** VERIFIED minimum complete-pass baseline only, assuming one page and no retries.
- **931:** UNVERIFIED as any actual Provider cost without logs or pagination evidence.

## 10. Verified Request Cost Model

### 10.1 Minimum model

For Teams `i=1..T`, where Team `i` requires `P_i` pages:

```text
C_min = sum(P_i)
```

Assumptions:

- every page receives a successful HTTP response;
- no HTTP retry;
- no invalid final response after a successful HTTP response.

### 10.2 Retry-aware model

For a known attempt count `A_i,p` for page `p`:

```text
C_actual = sum over i,p A_i,p
```

For theoretical retry maximum:

```text
C_upper = 3 * sum(P_i)
```

This assumes all pages exhaust retries. A collection usually stops after the first exhausted page, so the upper bound is conservative for a particular operation.

### 10.3 Mixed success/failure model

For a Team that successfully completes pages 1..k and fails on page k+1:

```text
C_Team = k + 3
```

where each earlier successful page contributes one attempt and the failed page contributes up to three attempts.

For a failure on page 1:

```text
C_Team = 3
```

For a 1-page success:

```text
C_Team = 1
```

### 10.4 API-Football credit cost

No API-Football plan or credit conversion is present in source. Therefore:

- HTTP attempt count is source-verified.
- API-Football credit consumption is UNVERIFIED.
- One HTTP attempt is not assumed to equal one credit.

## 11. Capacity Scenarios

The table below shows only:

- `T` Teams;
- one complete pass;
- one-page-per-Team assumption;
- no retries;
- 50-Team batch selection.

It is not actual pagination or retry cost.

| Eligible Teams T | One-Page Minimum One-Pass Requests | Theoretical Three-Attempt Upper Bound | 50-Team Batches for One Pass |
|---:|---:|---:|---:|
| 133 | 133 | 399 | 3 |
| 500 | 500 | 1,500 | 10 |
| 1,000 | 1,000 | 3,000 | 20 |
| 2,000 | 2,000 | 6,000 | 40 |
| 5,000 | 5,000 | 15,000 | 100 |
| 10,000 | 10,000 | 30,000 | 200 |

The 7-day daily throughput and batch count are separate from Provider cost:

| Eligible Teams T | 7-Day Required Daily Teams | Daily 50-Team Batches |
|---:|---:|---:|
| 133 | 19 | 1 |
| 500 | 72 | 2 |
| 1,000 | 143 | 3 |
| 2,000 | 286 | 6 |
| 5,000 | 715 | 15 |
| 10,000 | 1,429 | 29 |

If pagination average is `P_avg`:

```text
one-pass minimum = T * P_avg
one-pass retry upper = T * P_avg * 3
```

This formula remains hypothetical until actual `paging.total` distribution is known.

## 12. Evidence Gaps

### PARTIALLY VERIFIED

- pagination behavior;
- retry behavior;
- timeout behavior;
- metrics labels;
- single and multi-page examples.

### UNVERIFIED

- actual `paging.total` distribution;
- number of Teams with multiple pages;
- average page count per Team;
- average retry count;
- HTTP 429 frequency;
- HTTP 5xx frequency;
- timeout frequency;
- Provider credit cost;
- API-Football request quota;
- remaining shared quota;
- existing job quota consumption;
- runtime batch duration;
- historical production `/players/squads` distribution.

### NOT APPLICABLE

- no application page limit;
- no Squad-specific retry implementation outside the HTTP client;
- no retry/backoff in the normal Squad path;
- no `Retry-After` handling in the normal Squad path.

## 13. Risks and Findings

### Finding 1 - Pagination cost is unknown

**Classification:** UNVERIFIED

**Risk:** A single Team can cost more than one HTTP attempt, and the source provides no runtime distribution.

**Required evidence:** Existing logs or an isolated Provider payload sample showing `paging.total`.

### Finding 2 - Physical retry attempts are not represented in snapshot result

**Classification:** VERIFIED

**Risk:** `pagination.requests` can underreport Provider physical requests during retries.

**Required correction:** Future quota logic must derive or record physical attempts separately.

### Finding 3 - 429 is retried immediately

**Classification:** VERIFIED

**Risk:** HTTP 429 can generate up to three attempts and consume quota before a batch-level cooldown.

**Required correction:** Future implementation needs metadata and retry policy.

### Finding 4 - Metrics cannot isolate Teams

**Classification:** VERIFIED

**Risk:** Existing counters can show aggregate `/players/squads` use, but not per-Team request cost or Auto Sync-specific usage.

**Required correction:** Future logging should record snapshot result and attempts per Team.

### Finding 5 - Phase A 931 is incorrect under one-refresh assumptions

**Classification:** VERIFIED

**Risk:** It could cause incorrect budget reservation or misleading capacity approval.

**Required correction:** Replace with one-pass and average-pagination formulas.

### Finding 6 - No Provider budget or credit conversion

**Classification:** UNVERIFIED

**Risk:** HTTP request counts cannot prove plan-budget sufficiency.

**Required evidence:** Provider plan quota and credit conversion.

## 14. Final Conclusion

**Final verdict:** `REQUEST COST PARTIALLY VERIFIED`

- **Exact endpoint:** `GET https://v3.football.api-sports.io/players/squads`
- **Verified minimum requests per one-page Team:** 1 physical HTTP attempt
- **Verified successful page cost:** 1 HTTP attempt per returned page
- **Pagination:** Sequential pages, controlled by `paging.total`, no application maximum
- **Maximum retry attempts per logical page:** 3 physical attempts
- **Maximum retry attempts per successful N-page Team:** 3N if every page exhausts retries
- **HTTP 429:** Automatically retried three times in the normal Squad path, with no backoff or Retry-After handling
- **931 weekly estimate:** INCORRECT under one-refresh-per-Team assumptions
- **133-Team one-page complete-pass minimum:** 133 HTTP attempts
- **133-Team retry upper bound at one page:** 399 HTTP attempts
- **Actual pagination distribution:** UNVERIFIED
- **Actual retry overhead:** UNVERIFIED
- **API-Football credit cost:** UNVERIFIED

No Provider endpoint was called. No synchronization, database, Redis, migration, Scheduler, or runtime change occurred.

No quota design or implementation phase was started.
