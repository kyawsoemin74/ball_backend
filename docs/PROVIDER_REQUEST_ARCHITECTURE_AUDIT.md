# FOVER GLOBAL PROVIDER REQUEST ARCHITECTURE AUDIT

**Audit date:** 2026-12-02

**Final verdict:** `PROVIDER REQUEST ARCHITECTURE PARTIALLY VERIFIED`

**Audit status:** Read-only

No Provider API request was sent. No synchronization job was executed. No database or Redis record was changed. No migration was created. No source code was modified. No service or container was restarted. Existing Git changes were preserved.

## 1. Executive Summary

Fover has one common HTTP implementation class for API-Football:

- `app/services/base/football_client.py`
- class `FootballAPIClient`

However, the application creates many independent `FootballAPIClient` instances. Each instance contains the same API key and base URL but no shared quota state, global in-memory limiter, or durable rate-limit reservation.

All audited API-Football Provider classes call one of:

- `FootballAPIClient.get()`
- `FootballAPIClient.request()`
- `FootballAPIClient.get_with_metadata()`
- `FootballAPIClient.post()`

The architecture is **PARTIALLY CENTRALIZED**:

- **Centralized execution implementation:** verified
- **Centralized authentication and HTTP error handling:** verified
- **Centralized quota enforcement:** not present
- **Centralized request reservation:** not present
- **Shared request rate/credit budget:** not present

There is no source evidence of a direct API-Football request bypassing `FootballAPIClient`, except the Google authentication HTTP path, which targets Google and is not API-Football.

Key Provider request modules:

- Live and scheduled fixtures
- League synchronization
- Team synchronization
- Standings
- Odds
- Lineups
- Events
- Statistics
- H2H
- Squad/Players
- Injuries
- Coaches
- Referees
- Venues
- League/top-scorers

News is database/Redis-backed and was not found to make API-Football requests.

## 2. Audit Scope and Method

Inspected:

- `app/providers/`
- `app/providers/base/`
- `app/services/base/`
- `app/core/config.py`
- Scheduler and Worker files
- API and Admin routes
- Prometheus and Grafana configuration
- Existing tests
- Existing request cost and design audit documents

Search categories included:

- API-Football base URLs
- `x-apisports-key`
- `/fixtures`, `/teams`, `/players`, `/leagues`, `/odds`
- `httpx`
- `AsyncClient`
- `client.get()`
- `get_with_metadata()`
- `paging`
- retry loops
- APScheduler registrations

No Provider endpoint was called.

## 3. Complete Provider Request Inventory

### 3.1 HTTP client implementation

**VERIFIED**

`FootballAPIClient.__init__()` uses:

- base URL `settings.FOOTBALL_API_BASE_URL`
- default base URL `https://v3.football.api-sports.io`
- header `x-apisports-key`
- content type `application/json`

Evidence:

- `app/services/base/football_client.py:134-143`
- `app/core/config.py:17-20`

The central request implementation:

- uses `httpx.AsyncClient`
- creates a new client for each attempt
- default timeout is 30 seconds
- default retries are 2 additional attempts
- maximum attempts are 3
- uses `GET` or `POST`

Evidence:

- `app/services/base/football_client.py:145-181`
- `app/services/base/football_client.py:181-182`
- `app/services/base/football_client.py:304`

The protocol-only provider interface is in `app/providers/base/football_api_client.py:16-21`.

### 3.2 Endpoint inventory

| Module | Endpoint | Provider class/method | HTTP client | Trigger |
|---|---|---|---|---|
| Fixtures | `/fixtures` | `FixtureProvider.get_fixtures/get_fixtures_by_date/get_live_fixtures/get_fixtures_by_ids` | Shared implementation, independent instances | Scheduler, API, Admin |
| Teams | `/teams` | `TeamProvider.get_team_details/get_league_teams` | Shared implementation, independent instances | Scheduler, API, Admin |
| Team statistics | `/teams/statistics` | `TeamProvider.get_team_statistics` | Shared implementation, independent instances | API/Scheduler sync services |
| Team squad | `/players/squads` | `PlayerProvider.get_team_squad/collect_team_squad`, `TeamProvider.get_team_squad` | Shared implementation, independent instances | Manual/Admin, rebuild, future/local code |
| Players | `/players` | `PlayerProvider.get_player` | Shared implementation, independent instances | Player identity/service flows |
| Top scorers | `/players/topscorers` | `LeagueProvider.get_league_top_scorers` | Shared implementation, independent instances | API/Admin/sync services |
| Leagues | `/leagues` | `LeagueProvider.get_league_details/get_leagues_by_name/get_all_leagues` | Shared implementation, independent instances | API/Admin/scheduler identity |
| Standings | `/standings` | `StandingProvider.get_league_standings` | Shared implementation, independent instances | 6-hour scheduler, API, Admin |
| Odds | `/odds` | `OddsProvider.get_match_odds` | Metadata path for real Odds class; independent client instance | 3-hour scheduler, Admin, retries |
| Lineups | `/fixtures/lineups` | `LineupProvider.get_match_lineup` | Metadata-aware if supported; normal client fallback | 15-minute scheduler, API/Admin |
| Events | `/fixtures/events` | `EventProvider.get_match_events` | Shared implementation, independent instances | 10-minute scheduler, Admin historical backfill |
| Statistics | `/fixtures/statistics` | `StatisticsProvider.get_match_statistics` | Shared implementation, independent instances | 10-minute scheduler, Admin |
| H2H | `/fixtures/headtohead` | `H2HProvider.get_match_h2h/get_h2h_by_team_ids` | Shared implementation, independent instances | 6-hour scheduler, Admin |
| Injuries | `/injuries` | `InjuryProvider.get_injuries` | Metadata path, retries disabled | 15-minute scheduler, Admin |
| Coaches | `/coachs` | `CoachProvider.get_team_coach_response` | Shared implementation, independent instances | Sync services |
| Referee | `/fixtures` | `RefereeProvider.get_fixture_referee/get_fixture_referee_payload` | Shared implementation, independent instances | Fixture sync/finalization flow |
| Venue | `/fixtures` and `/teams` | `VenueProvider.get_fixture_venue/get_team_venue/get_stadium_data` | Shared implementation, independent instances | Fixture/team sync flows |

The exact base URL and authentication are central to `FootballAPIClient`, not defined in individual Provider classes.

## 4. Provider HTTP Client Architecture

### 4.1 Client construction

**VERIFIED**

The application constructs independent clients in:

- `FootballAPIService.__init__()` via `FootballAPIClient()` at `app/services/football.py:48-68`
- Scheduler injury code via `FootballAPIClient()` at `app/services/scheduler.py:2486-2490`
- Coach sync service at `app/services/coach_sync_service.py:26-31`
- Referee sync service at `app/services/referee_sync_service.py:26-31`
- Venue sync service at `app/services/venue_sync_service.py:26-31`
- Player sync service fallback at `app/services/player_sync_service.py:58-64`
- Manual injury endpoint at `app/api/matches.py:440-446`
- Manual Squad endpoint via `football_service.client` at `app/api/admin_player_sync.py:46-50`

Search also found no central singleton for HTTP client instances. There is one application singleton `football_service`, but its internal client is reused by all providers attached to that service; independent services may construct new clients.

### 4.2 Connection lifecycle

**VERIFIED**

`FootballAPIClient.request()` creates `httpx.AsyncClient(timeout=timeout)` for every attempt and exits the context after each attempt.

Evidence: `app/services/base/football_client.py:159-168` and `app/services/base/football_client.py:211-230`.

This implementation does not maintain a process-wide `httpx.AsyncClient` connection pool. No explicit client shutdown lifecycle exists.

### 4.3 Direct HTTP bypass

**VERIFIED**

No direct API-Football `httpx`, `requests`, or `aiohttp` call was found outside `FootballAPIClient`.

`google_requests.Request()` in `app/api/auth.py:131-134` is a Google OAuth verifier dependency, not API-Football.

`import httpx` in fixture/finalization services is exception handling support or unused direct transport, not a separate API-Football request path.

Therefore, current API-Football outbound request execution appears to funnel through `FootballAPIClient`.

## 5. Module-by-Module Request Paths

### 5.1 Live matches

- Trigger: `_sync_live_matches_job`
- Schedule: every 60 seconds
- Endpoint: `/fixtures?live=all`
- Provider: `FixtureProvider.get_live_fixtures`
- Minimum known call: one logical live fixture request
- Retry: central client defaults to up to 3 attempts
- Concurrency: local `max_instances=1`, plus advisory lock protection

Evidence: `app/services/scheduler.py:528-533`, `app/services/scheduler.py:1011`, `app/providers/fixture_provider.py:116-117`.

### 5.2 Fixtures and match details

- Scheduled daily fixture sync: cron 00:01 Myanmar time
- Repair: cron 02:00
- `/fixtures` with date, league/season, live, or ids
- Pagination: yes for league/team/date fixture collection
- Manual: full-season and daily-date endpoints
- Final match: fixture-by-ID path

Evidence:

- `app/services/scheduler.py:540-569`
- `app/services/scheduler.py:1150-1245`
- `app/providers/fixture_provider.py:12-120`
- `app/api/matches.py:1121-1180`

### 5.3 Leagues

- `/leagues`
- `/players/topscorers`
- `/leagues` by ID or name
- Triggered by admin sync, league identity recovery, and service flows
- Pagination: not implemented for `/leagues` provider methods

Evidence:

- `app/providers/league_provider.py:12-22`
- `app/api/leagues.py:107-145`

### 5.4 Teams

- `/teams?id=...`
- `/teams?league=...&season=...&page=...`
- `/teams/statistics`
- `/teams` Team Squad endpoint
- Team pagination is implemented

Evidence: `app/providers/team_provider.py:12-123`.

### 5.5 Standings

- Schedule: every 6 hours
- Endpoint `/standings`
- Manual/Admin endpoint
- No additional application pagination loop found

Evidence:

- `app/services/scheduler.py:583-589`
- `app/services/scheduler.py:1662`
- `app/providers/standing_provider.py:12`

### 5.6 Odds

- Schedule: every 180 minutes
- Endpoint `/odds`
- Uses `get_with_metadata(..., retries=0)` where available
- Manual odds sync
- HTTP 429 and Retry-After are supported in metadata path
- Stateful odds retry/reconciliation exists

Evidence:

- `app/services/scheduler.py:596-601`
- `app/providers/odds_provider.py:12-19`
- `app/services/base/football_client.py:185-293`
- `app/services/odds_sync_service.py:473-476`

### 5.7 Lineups

- Schedule: every 15 minutes
- Endpoint `/fixtures/lineups`
- Uses metadata path when available
- Manual and scheduled refresh
- No application pagination found

Evidence:

- `app/services/scheduler.py:604-609`
- `app/services/scheduler.py:1851`
- `app/providers/lineup_provider.py:24-43`

### 5.8 Events

- Schedule: every 600 seconds
- Endpoint `/fixtures/events`
- Manual historical backfill endpoint
- No application pagination found

Evidence:

- `app/services/scheduler.py:612-617`
- `app/services/scheduler.py:1990`
- `app/providers/event_provider.py:12-13`

### 5.9 Statistics

- Schedule: every 600 seconds
- Endpoint `/fixtures/statistics`
- Manual sync endpoint
- No application pagination found

Evidence:

- `app/services/scheduler.py:620-625`
- `app/services/scheduler.py:2081`
- `app/providers/statistics_provider.py:12-13`

### 5.10 H2H

- Schedule: every 6 hours
- Endpoint `/fixtures/headtohead`
- Parameters either `fixture` or `h2h=team1-team2`
- Manual H2H endpoint
- No application pagination found

Evidence:

- `app/services/scheduler.py:544-550`
- `app/services/scheduler.py:2160`
- `app/providers/h2h_provider.py:12-35`

### 5.11 Squad / Players

- Manual endpoint `/api/admin/players/squad-photos/sync/{team_id}`
- Player rebuild paths
- `/players/squads`
- Pagination based on `paging.total`
- Up to 3 attempts per page in normal `get()` path
- No maximum page limit

Evidence:

- `app/api/admin_player_sync.py:54-164`
- `app/services/player_sync_service.py:519-760`
- `app/providers/player_provider.py:20-178`

### 5.12 Injuries

- Schedule: every 15 minutes
- Endpoint `/injuries`
- Uses metadata client with `retries=0`
- Manual API sync
- HTTP 429 metadata and Retry-After are handled in provider result

Evidence:

- `app/services/scheduler.py:625-632`
- `app/services/scheduler.py:2459-2610`
- `app/providers/injury_provider.py:70-100`

### 5.13 Coaches

- Endpoint `/coachs`
- Invoked by Coach sync services, not by a standalone coach Scheduler job
- Uses central HTTP client

Evidence:

- `app/providers/coach_provider.py:10-11`
- `app/services/coach_sync_service.py:26-31`

### 5.14 Referees

- Endpoint `/fixtures?id=...`
- Extracts the referee field from fixture payload
- No dedicated documented Scheduler job found
- Used by fixture sync and finalization flows

Evidence:

- `app/providers/referee_provider.py:10-29`
- `app/services/referee_sync_service.py`

### 5.15 Venues

- `/fixtures?id=...`
- `/teams?id=...`
- Used by fixture/team sync flows
- No dedicated documented Scheduler job found

Evidence:

- `app/providers/venue_provider.py:23-73`
- `app/services/venue_sync_service.py`

### 5.16 News

**NOT APPLICABLE**

News endpoints read local database rows and Redis cache. No API-Football URL or Provider client call was found in `app/api/news.py`.

## 6. Scheduler and Background Request Paths

### 6.1 Scheduler registration

The `LiveUpdateScheduler.start()` registers:

| Job | Interval/Cron | max_instances |
|---|---|---|
| Live matches | 60 seconds | 1 |
| Finalize matches | 30 seconds | 1 |
| League identity recovery | 15 minutes | 1 |
| Daily fixtures | cron 00:01 | 1 |
| Repair daily matches | cron 02:00 | 1 |
| Standings | 6 hours | 1 |
| Odds | 180 minutes | 1 |
| Lineups | 15 minutes | 1 |
| Events | 600 seconds | 1 |
| Statistics | 600 seconds | 1 |
| H2H | 6 hours | 1 |
| Injuries | 15 minutes | 1 |

Evidence: `app/services/scheduler.py:528-632`.

### 6.2 Scheduler instance protection

**VERIFIED**

`max_instances=1` protects against overlapping executions inside one `AsyncIOScheduler` instance.

It does not protect multiple Worker processes.

Several jobs use a session-level PostgreSQL advisory lock:

- live matches
- daily fixtures
- repair
- standings

Evidence: `app/services/scheduler.py:1741-1829`.

Lock coverage is job-specific. It does not encompass every possible API or manual request.

### 6.3 Cross-job concurrency

**VERIFIED**

Different Scheduler jobs can execute concurrently. For example:

- live matches every 60 seconds
- lineups every 15 minutes
- odds every 180 minutes
- standings every 6 hours
- H2H every 6 hours
- injuries every 15 minutes

They share API credentials and no common quota counter.

### 6.4 Worker startup

`worker.py:7-40` starts:

- metrics server
- dependency health check
- `start_scheduler()`

`scheduler_service.py:1-18` starts `live_scheduler`.

No global Provider admission control exists in Worker startup.

### 6.5 Failed jobs and recovery

**VERIFIED/PARTIALLY VERIFIED**

Existing retry state exists for Odds and Match finalization. It can generate additional Provider calls after failure or cache ambiguity.

The HTTP client also retries transport, timeout, 429, and server errors before returning `None`.

Because these retry layers operate without a shared budget ledger, multiple recovery jobs may generate attempts concurrently.

## 7. Admin and Manual Request Paths

Manual/Admin-triggered endpoints include:

- `/api/leagues/sync`
- `/api/leagues/sync/standings/{league_id}`
- `/api/matches/sync/season`
- `/api/matches/sync/{date_val}`
- `/api/matches/{match_id}/sync/injuries`
- `/api/matches/sync/{match_id}/h2h`
- `/api/matches/sync/{match_id}/odds`
- `/api/matches/sync/{match_id}/lineup`
- `/api/matches/sync/{match_id}/events`
- `/api/matches/sync/{match_id}/statistics`
- `/api/admin/players/squad-photos/sync/{team_id}`

Evidence:

- `app/api/leagues.py:107-145`
- `app/api/matches.py:427-446`
- `app/api/matches.py:540-660`
- `app/api/matches.py:993-1125`
- `app/api/matches.py:1121-1180`
- `app/api/admin_player_sync.py:54-164`

Manual endpoints generally use resource locks for individual resources or global fixture scopes.

They do not reserve or decrement a shared Provider budget.

Admin sync can run concurrently with Scheduler jobs unless a resource/global lock is shared and covers the exact path.

## 8. Retry and Pagination Analysis

### 8.1 Retry behavior

Normal `FootballAPIClient.request()` behavior:

- 30-second timeout
- default retries = 2
- maximum 3 physical attempts
- retries generic exceptions
- HTTP 429 is categorized and retried
- HTTP 5xx is retried
- no exponential backoff
- no `Retry-After` handling

Evidence: `app/services/base/football_client.py:145-179`.

Metadata-aware `request_with_metadata()`:

- supports HTTP status
- supports `Retry-After`
- has special 5xx retry handling
- may return metadata for odds, injuries, and lineups

Evidence: `app/services/base/football_client.py:185-293`.

Odds and Injury provider paths use `retries=0` or metadata. This reduces or changes HTTP client retry behavior for those modules.

### 8.2 Pagination

Pagination implementations found:

| Endpoint | Pagination method |
|---|---|
| `/fixtures` | `paging.total` |
| `/teams` | `paging.total` |
| `/players/squads` | `paging.total` |

Evidence:

- `app/providers/fixture_provider.py:12-120`
- `app/providers/team_provider.py:15-42`
- `app/providers/player_provider.py:24-178`

No application page cap was found for:

- squad collection
- fixture pagination
- Team pagination

The fixture/Team implementations can loop over Provider-reported totals; invalid later pages can stop collection.

No direct pagination implementation was found for standings, odds, lineups, events, statistics, H2H, injuries, or coaches.

### 8.3 Failed request and retry behavior

Normal client final failure returns `None`. Calling services then classify missing or invalid data according to their own logic.

Provider request metrics count terminal success/failure and retry scheduling separately.

Service-level retries or recovery:

- can generate additional logical operations;
- can therefore multiply HTTP attempts beyond one HTTP client call;
- are not centrally budgeted.

## 9. Existing Metrics and Quota Monitoring

### 9.1 Prometheus metrics

`app/monitoring.py:117-132` defines:

| Metric | Labels | Meaning |
|---|---|---|
| `fover_provider_requests_total` | method, path, status | Terminal Provider request outcomes |
| `fover_provider_request_duration_seconds` | method, path | Terminal attempt duration histogram |
| `fover_provider_retries_total` | method, path | Count of HTTP retry scheduling events |

### 9.2 Metric semantics

**VERIFIED**

In normal `request()`:

- success increments `fover_provider_requests_total` once on payload success
- final failure increments once with category
- each scheduled retry increments `fover_provider_retries_total`
- intermediate failures do not increment final request failure

In metadata-aware `request_with_metadata()`:

- 5xx retries increment retry metric
- final HTTP errors increment final failure/request outcome
- success increments success counter

### 9.3 Metric gaps

Existing metrics do not record:

- remaining Provider quota
- API-Football credits
- credit/request conversion
- Team or operation ID
- logical Auto Sync operation
- page number
- page count per logical operation
- pagination requests per Team
- shared reserved quota
- Squad versus rebuild attribution
- 429 Retry-After
- cross-process shared remaining budget

Prometheus counters reset or change when processes restart. They are process metric series and are not a durable quota ledger.

The Grafana dashboard has a provider failure query at `grafana/dashboards/fover-backend-monitoring.json:274-278`, but no Provider quota panel was found.

### 9.4 Existing quota tracking

**NOT FOUND**

No implementation of:

- daily request counter
- monthly credit counter
- remaining quota
- API-Football 429 budget reservation
- shared reservation
- global token bucket
- process-to-process semaphore
- Redis quota ledger
- PostgreSQL quota ledger

was found in the inspected source.

## 10. Shared Client and Quota Coordination Analysis

### 10.1 Shared client classification

**PARTIALLY CENTRALIZED**

All API-Football outbound HTTP execution is implemented by `FootballAPIClient` or, for known metadata providers, its metadata methods. Providers receive client instances, often from `football_service.client`.

No outbound API-Football call bypass was found.

However, clients are not one globally shared instance. Independent modules create independent clients, and all clients independently apply retries and all share only credentials/configuration.

### 10.2 Quota coordination

**DISTRIBUTED / NOT CENTRALIZED**

Every client instance can send requests independently:

- API process can send manual requests
- Worker process can send Scheduler requests
- multiple Scheduler jobs run concurrently
- independent service instances can run recovery retries
- no shared ledger or reservation blocks a request

Therefore, separate Worker/API processes can independently consume quota.

### 10.3 Required answers

1. Do all modules use the same HTTP client implementation? **Yes, the same class.**
2. Do all request paths pass through one common method? **All audited API-Football paths use `FootballAPIClient`; most use `get()`/`request()`.**
3. Can a module bypass the common method? **No API-Football bypass was found.**
4. Are request limits enforced centrally? **No.**
5. Are quotas tracked centrally? **No.**
6. Can jobs consume quota independently? **Yes.**
7. Can API and Worker consume independently? **Yes.**
8. Can manual sync bypass controls? **Yes, no shared quota control exists.**
9. Is there a shared reservation mechanism? **No.**
10. Is there a global Provider limiter? **No.**

## 11. Request Usage Calculations

### 11.1 Minimum logical operation cost

Without pagination or retry:

```text
minimum HTTP attempts = 1
```

for:

- standings
- one lineup
- one events call
- one statistics call
- one H2H call
- one odds call
- one injury call
- one squad page
- one team detail
- one league detail

This is source-verified as a one-page/one-attempt operation.

### 11.2 Maximum normal retry cost

For normal `FootballAPIClient.request()`:

```text
maximum attempts per logical HTTP call = 3
```

For an N-page operation:

```text
maximum attempts = 3N
```

only if every page exhausts retries. More realistically, pagination stops after a failed final page.

### 11.3 Scheduled request opportunities

Theoretical per-day scheduling opportunities, not guaranteed successful requests:

| Job | Configured cadence | Maximum opportunities/day |
|---|---|---:|
| Live matches | 60 seconds | 1,440 |
| Finalize matches | 30 seconds | 2,880 |
| League identity recovery | 15 minutes | 96 |
| Daily fixtures | 1/day | 1 |
| Repair daily matches | 1/day | 1 |
| Standings | 6 hours | 4 |
| Odds | 180 minutes | 8 |
| Lineups | 15 minutes | 96 |
| Events | 600 seconds | 144 |
| Statistics | 600 seconds | 144 |
| H2H | 6 hours | 4 |
| Injuries | 15 minutes | 96 |

Actual HTTP requests can be lower or higher based on:

- eligibility
- active Match count
- cache/state records
- pagination
- retries
- resource locks
- duplicate/recovery jobs

### 11.4 Job-level request fan-out

The following jobs can fan out across database candidates:

- live fixtures
- daily fixture synchronization
- lineup refresh
- event refresh
- statistics refresh
- odds refresh
- H2H refresh
- injury refresh
- standings refresh

No exact runtime candidate counts are available. Therefore potential HTTP volume is **UNKNOWN** for these jobs.

### 11.5 Squad refresh

One N-page Team:

```text
minimum = N
maximum without retry = N
maximum with 3 attempts on every page = 3N
```

For 133 one-page Teams:

- minimum complete pass: 133 attempts
- theoretical maximum: 399 attempts

Actual pagination and retry distributions are UNVERIFIED.

## 12. Concurrency and Duplicate Request Risks

### 12.1 Cross-job concurrency

**HIGH**

Every registered Scheduler job can run independently. `max_instances=1` prevents overlap of the same job, not overlap across jobs.

There is no global Provider semaphore.

### 12.2 Multiple Worker processes

**HIGH**

If the dedicated Worker service is scaled to multiple instances, each process has an independent APScheduler instance and independently executes registered jobs unless every job has a PostgreSQL session lock.

Existing advisory locks cover selected jobs, not all API/Worker request paths.

### 12.3 Manual versus scheduled sync

**HIGH**

Manual sync endpoints can overlap scheduled or manual operations unless:

- the exact resource lock is the same;
- the lock scope is acquired correctly;
- no distinct lock bypasses the same resource.

Manual and scheduled calls use the same common HTTP client implementation but no shared quota accounting.

### 12.4 Duplicate request risk

**MEDIUM/HIGH**

Duplicate requests can occur:

- from multiple Worker processes;
- from manual and Scheduler paths;
- after Worker restart;
- after a transaction ambiguity;
- through independent retries;
- through service-level and HTTP-client-level retries.

## 13. Evidence Gaps

### UNVERIFIED

- API-Football plan quota
- credit/request conversion
- actual runtime `/players/squads` pagination
- average actual requests per scheduled job
- active Match candidate counts
- production 429 frequency
- Retry-After behavior across normal `get()` paths
- shared API-key quota consumption by API and Worker
- actual metrics retained across process restart
- whether API-Football enforces stricter per-second or per-minute limits

### PARTIALLY VERIFIED

- per-module endpoint inventory
- Scheduler cadence
- retry behavior
- pagination behavior
- metrics
- manual and scheduled trigger paths

### NOT APPLICABLE

- News Provider integration
- direct API-Football bypass

## 14. Findings and Risk Classification

### CRITICAL

**FINDING-01: No centralized quota manager**

Evidence:

- No quota code or ledger exists in inspected source.
- Independent `FootballAPIClient` instances exist.
- API and Worker can send requests independently.

Impact: API-Football quota exhaustion can occur without an application-level stop.

Required evidence/action: Define verified quota and credit budget before Shared Quota Manager design can be approved.

### CRITICAL

**FINDING-02: No shared remaining-budget visibility**

Evidence:

- Existing metrics are process-level counters.
- No remaining quota or credit field exists.

Impact: Jobs cannot defer work according to actual remaining capacity.

Required evidence/action: Add or obtain Provider quota data and a durable ledger.

### HIGH

**FINDING-03: Cross-job and cross-process concurrency**

Evidence:

- Scheduler registers concurrent interval jobs.
- `max_instances=1` is local to each process.
- only selected advisory locks exist.

Impact: The quota can be consumed rapidly and unpredictably.

### HIGH

**FINDING-04: Retry and pagination can multiply quota**

Evidence:

- normal client has up to 3 attempts per page
- fixtures, Teams, and Squads paginate
- service-level recovery can retry logical operations

Impact: Logical operation count cannot be converted to request cost without runtime data.

### HIGH

**FINDING-05: Manual and scheduled jobs lack shared quota reservation**

Evidence:

- each route and Scheduler job uses a client but no quota reservation
- manual endpoints are outside Scheduler locks

Impact: Manual operations can reduce budget reserved for critical jobs.

### MEDIUM

**FINDING-06: Metrics cannot isolate logical operations**

Evidence:

- metrics include path, method, status, and retry count
- no operation, page, Team, or batch labels

Impact: Existing Prometheus data cannot derive exact Squads or credits.

### MEDIUM

**FINDING-07: Normal 429 path does not use Retry-After**

Evidence:

- `request()` retries generic exceptions
- `collect_team_squad()` uses `get()`
- metadata path exists but is not used by normal Squad collection

Impact: A 429 can be retried with no cooldown.

### INFORMATIONAL

**FINDING-08: Common HTTP implementation is verified**

Evidence:

- all audited API-Football classes use `FootballAPIClient`
- no direct API-Football bypass was found

Impact: A future quota mechanism has one central HTTP implementation surface, even though separate instances exist.

## 15. Final Verdict

`PROVIDER REQUEST ARCHITECTURE PARTIALLY VERIFIED`

The complete HTTP implementation and major request paths are verified. The actual runtime request volume, pagination distribution, retry distribution, API-Football quota, and credit cost remain unverified.

The current architecture is **PARTIALLY CENTRALIZED** for HTTP execution and **DISTRIBUTED** for quota consumption.

No Provider API request was sent, no synchronization was executed, no database or Redis change occurred, no source file was modified, no migration was created, and no service or container was restarted.
