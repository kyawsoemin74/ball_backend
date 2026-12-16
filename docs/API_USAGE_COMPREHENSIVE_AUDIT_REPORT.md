# Fover Backend — API Usage & Credit Consumption Comprehensive Audit

**Audit date:** 2026-12-14
**Mode:** Read-only
**Final verdict:** **INSUFFICIENT EVIDENCE**

## A. Executive Summary

The backend uses one external provider: API-Football at
`https://v3.football.api-sports.io`. The live worker has a configured
`FOOTBALL_API_KEY`, but the current quota, remaining credits, and provider
account identity could not be inspected without an external Provider request.

The source has a centralized `FootballAPIClient` and endpoint-level Prometheus
counters, but the current metrics do not provide an authoritative historical
usage ledger:

- current worker metrics showed one completed `/fixtures` request with
  `status="timeout"` and four retry attempts;
- provider metrics are process-local and reset when the worker restarts;
- no database table or central request ledger was found;
- Redis DB 0 was empty in the live project container.

The historical observation in the task — 7,500 allocated credits, about 80%
consumed, and `/coachs` 202 of 249 observed requests — was not independently
reproduced. It is retained only as historical evidence.

The current source has many endpoint-specific provider calls and several
automatic jobs. It has retry and cache mechanisms, but usage cannot be
attributed to a module or accounted for over a day/month because no durable
request ledger is present.

The final verdict is **INSUFFICIENT EVIDENCE**. The code and live metrics
prove request paths and one current retry pattern, but they cannot prove the
current quota, remaining credits, daily/monthly consumption, or which module
is currently responsible for the highest usage.

## B. Provider Inventory

### B.1 External provider

| Provider | Base URL | Key configuration | Current key present |
|---|---|---|---|
| API-Football | `https://v3.football.api-sports.io` | `FOOTBALL_API_KEY` | Yes in live worker |

The live worker's key identity/account was not inspected or printed.

### B.2 Quota and usage

| Item | Evidence |
|---|---|
| Configured quota | UNKNOWN |
| Remaining quota | UNKNOWN |
| Current daily consumption | UNKNOWN |
| Current monthly consumption | UNKNOWN |
| Provider account | UNKNOWN |
| Multiple containers sharing key | Source/config shows API and worker use the same environment configuration; exact live key equality was not printed |
| Central usage ledger | NOT FOUND |

Historical observations supplied with this audit:

- allocation: 7,500;
- approximately 80% consumed;
- `/coachs`: 202 of 249 observed requests (81.1%).

These figures are historical, not current.

## C. Endpoint Inventory

The complete source inventory is listed below. All are API-Football `GET`
requests through `FootballAPIClient`.

| Endpoint | Calling module/function | Trigger | Pagination/cache/retry |
|---|---|---|---|
| `/fixtures` | `FixtureProvider.get_fixtures()` | scheduler/manual sync | pagination; no provider cache; client retries |
| `/fixtures` | `FixtureProvider.get_fixtures_by_date()` | daily fixture sync | pagination, deduplicates fixture IDs; client retries |
| `/fixtures` | `FixtureProvider.get_live_fixtures()` | live match scheduler | no pagination; cache at live-matches API layer |
| `/fixtures` | `FixtureProvider.get_fixtures_by_ids()` | scheduler/recovery | batched IDs; client retries |
| `/fixtures` | `RefereeProvider.get_fixture_referee()` | fixture/referee sync | no cache found; client retries |
| `/fixtures` | `VenueProvider.get_fixture_venue()` | fixture/venue sync | no cache found; client retries |
| `/fixtures/events` | `EventProvider.get_match_events()` | event scheduler/manual sync | no pagination; event cache/invalidation |
| `/fixtures/events` | `PlayerProvider.get_fixture_events()` | player/event reconciliation | no cache found; client retries |
| `/fixtures/statistics` | `StatisticsProvider.get_match_statistics()` | statistics scheduler/manual sync | no pagination; statistics cache/invalidation |
| `/fixtures/lineups` | `LineupProvider.get_match_lineup()` | lineup scheduler/manual sync | metadata call; lineup cache/invalidation |
| `/fixtures/lineups` | `PlayerProvider.get_fixture_lineups()` | player/lineup reconciliation | no cache found; client retries |
| `/fixtures/headtohead` | `H2HProvider.get_match_h2h()` | H2H scheduler/manual sync | no pagination; H2H cache/invalidation |
| `/fixtures/headtohead` | `H2HProvider.get_team_h2h()` | H2H pair sync | no pagination; H2H cache/invalidation |
| `/odds` | `OddsProvider.get_match_odds()` | odds scheduler/manual sync | metadata with `retries=0`; odds state/cooldown |
| `/standings` | `StandingProvider.get_league_standings()` | standings scheduler/manual sync | standings cache/invalidation |
| `/players` | `PlayerProvider.get_player()` | player profile lookup | no cache found; client retries |
| `/players/squads` | `PlayerProvider.collect_team_squad()` | admin/manual, Squad Auto Sync | paginated; no provider cache; `retries=0` metadata |
| `/players/squads` | `TeamProvider.get_team_squad()` | team/player rebuild paths | no pagination in this method; client retries |
| `/players/topscorers` | `LeagueProvider.get_league_top_scorers()` | top-scorers API/sync | cache at league service |
| `/players/topscorers` | `PlayerProvider.get_league_top_scorers()` | player reconciliation | no cache found |
| `/teams` | `TeamProvider.get_team_details()` | team identity/detail sync | no pagination; team cache |
| `/teams` | `TeamProvider.get_league_teams()` | league/team rebuild | paginated; no provider cache |
| `/teams` | `VenueProvider.get_team_venue()` | team/venue sync | no cache found |
| `/teams` | `VenueProvider.get_stadium_data()` | team/venue sync | no cache found |
| `/teams/statistics` | `TeamProvider.get_team_statistics()` | team statistics API | statistics cache |
| `/coachs` | `CoachProvider.get_team_coach_response()` | `TeamSyncService.sync_team_coach()` | TTL decision in TeamSyncService; client retries |
| `/injuries` | `InjuryProvider.get_injuries()` | injury scheduler | metadata `retries=0`; injury state/cooldown |
| `/leagues` | `LeagueProvider.get_league_details()` | league sync/recovery | no cache found |
| `/leagues` | `LeagueProvider.get_leagues_by_name()` | identity recovery | no cache found |
| `/leagues` | `LeagueProvider.get_all_leagues()` | league sync | no cache found |

The source search found no direct external call to News, Ads, or authentication
providers. Those modules use local database/cache data.

## D. Credit Consumption Analysis

### D.1 Verified current usage

Live worker metrics at inspection:

```text
fover_provider_requests_total{method="GET",path="/fixtures",status="timeout"} = 1
fover_provider_retries_total{method="GET",path="/fixtures"} = 4
```

This proves one terminal `/fixtures` timeout outcome after four retry attempts,
for five physical HTTP attempts. The metrics process is only about two minutes
old and is not a daily/monthly ledger.

No current metrics were present for `/coachs`, `/players/squads`, or other
endpoints.

### D.2 Historical coach observation

The supplied historical observation is:

- `/coachs`: 202 of 249 observed requests (81.1%);
- 7,500 allocation and approximately 80% consumed.

This is not current evidence and cannot be used for a current quota estimate.

### D.3 Endpoint credit cost

API-Football request cost per endpoint was not verified from a current plan or
Provider response headers. Request counts are reported separately from credit
estimates. No endpoint is assigned a credit cost.

### D.4 Actual request count

Actual historical/current request counts by endpoint are unavailable.
No durable provider request ledger or database usage table was found.

## E. Scheduler Analysis

The live worker had:

- `SCHEDULER_ENABLED=true`
- `SQUAD_AUTO_SYNC_ENABLED=false`
- 13 registered jobs.

| Job | Interval | Provider impact |
|---|---|---|
| `sync_live_matches` | 60 seconds | `/fixtures?live=all` |
| `finalize_due_matches` | 30 seconds | fixture finalization, often database-only |
| `recover_league_identities` | 15 minutes | `/leagues`, `/teams`, possibly `/fixtures` |
| `sync_daily_fixtures` | daily 00:01 Myanmar | `/fixtures` by date, paginated |
| `repair_daily_matches` | daily 02:00 | `/fixtures` by date/IDs |
| `refresh_standings` | 6 hours | `/standings` |
| `refresh_odds` | 180 minutes | `/odds` |
| `refresh_lineups` | 15 minutes | `/fixtures/lineups` |
| `refresh_events` | 10 minutes | `/fixtures/events` |
| `refresh_statistics` | 10 minutes | `/fixtures/statistics` |
| `refresh_h2h` | 6 hours | `/fixtures/headtohead` |
| `refresh_injuries` | 15 minutes | `/injuries` |
| `sync_squad_auto` | 3600 seconds configured | `/players/squads`; disabled |

The scheduler uses `max_instances=1` for the listed jobs, but this prevents
overlap within one worker only. Multiple API/worker processes can share the
same provider key.

### E.1 Theoretical volume

No exact eligible-record counts or Provider response sizes were available.
Theoretical request volume is therefore:

- live fixtures: up to 1,440 `/fixtures` requests/day;
- daily fixtures: at least 1 request/day plus pagination;
- standings: 4 requests/day plus eligible league/season combinations;
- odds: 8 scheduler runs/day, multiplied by eligible matches;
- lineups: 96 runs/day, multiplied by eligible matches;
- events/statistics: 144 runs/day each, multiplied by eligible matches;
- H2H: 4 runs/day, multiplied by eligible pairs;
- injuries: 96 runs/day, multiplied by eligible fixtures;
- squad: configured but disabled.

These are upper/structural estimates, not observed counts.

## F. Module-Level Usage Report

| Module | Endpoint(s) | Current evidence |
|---|---|---|
| Fixture/Live Match | `/fixtures` | live metrics prove timeout/retry pattern |
| Event | `/fixtures/events` | source path; no current metrics |
| Statistics | `/fixtures/statistics` | source path; no current metrics |
| Lineup | `/fixtures/lineups` | source path; no current metrics |
| Standing | `/standings` | source path; no current metrics |
| Odds | `/odds` | metadata call, `retries=0`; no current metrics |
| H2H | `/fixtures/headtohead` | source path; no current metrics |
| Team Master | `/teams`, `/teams/statistics` | source path; no current metrics |
| Player Master | `/players`, `/players/squads`, `/players/topscorers` | source path; no current metrics |
| Squad Auto Sync | `/players/squads` | disabled in live worker |
| Coach | `/coachs` | source path; historical observation only |
| League | `/leagues`, `/players/topscorers` | source path; no current metrics |
| Venue | `/fixtures`, `/teams` | source path; no current metrics |
| Injury | `/injuries` | metadata call, `retries=0`; no current metrics |
| Referee | `/fixtures` | source path; no current metrics |

The module responsible for the highest current usage cannot be determined.

## G. Cache & Deduplication Report

### G.1 Cache protection

The code has Redis cache keys and TTLs for:

- live matches: 20 seconds;
- league/team: 3600 seconds;
- top scorers: 300 seconds;
- team fixtures: 21600 seconds;
- team squads: 86400 seconds;
- team statistics: 86400 seconds;
- standings: 21600 seconds;
- lineups: 21600 seconds;
- odds: 3000 seconds;
- news: 120 seconds.

### G.2 Live Redis

The live project Redis DB 0 had:

```text
dbsize = 0
```

No cache hit/miss count was available. Redis DB 0 is empty at inspection time.

### G.3 Missing protection

- no cache stampede/single-flight mechanism was found;
- no request deduplication ledger was found;
- no in-flight request key was found;
- no durable cache hit/miss counter was found;
- provider calls for `/coachs`, `/players`, `/leagues`, and venue/referee
  paths do not show a consistent provider cache.

## H. Retry & Recovery Report

`FootballAPIClient.request()` defaults to `retries=2`, making up to three
HTTP attempts. `request_with_metadata()` also supports retries.

The live metrics prove `/fixtures` consumed four retry attempts before the
terminal timeout. The current metrics do not identify the caller.

Specialized providers:

- odds: `get_with_metadata(..., retries=0)`;
- injuries: `get_with_metadata(..., retries=0)`;
- squad collection: metadata `retries=0`.

Therefore, these specialized paths do not use the client retry loop but may
have domain-level recovery jobs.

No durable retry-attempt ledger was found.

## I. Root Cause Analysis

### API-001 — No durable provider usage ledger

**Severity:** CRITICAL

**Evidence:** no request usage table; only process-local Prometheus counters.

**Impact:** current quota and module attribution cannot be established.

### API-002 — Process-local metrics reset on worker restart

**Severity:** HIGH

**Evidence:** live metrics were only about two minutes old and contained one
terminal `/fixtures` request.

**Impact:** historical daily/monthly usage is unavailable.

### API-003 — No current Provider quota response

**Severity:** HIGH

**Evidence:** no current external request was made and no quota header was
captured.

**Impact:** remaining credits and account quota are unknown.

### API-004 — Coach usage cannot be attributed

**Severity:** HIGH

**Evidence:** `/coachs` is called from `TeamSyncService.sync_team_coach()`,
which is reached by team synchronization. Historical 202/249 is not current.

**Impact:** a previous high coach pattern cannot be confirmed or disproven.

### API-005 — Cache effectiveness is unmeasured

**Severity:** MEDIUM

**Evidence:** cache keys exist, Redis DB 0 is empty, no hit/miss counters.

**Impact:** cache hits cannot be quantified.

### API-006 — Multiple workers may share the key

**Severity:** MEDIUM

**Evidence:** API and worker containers use the same provider environment
configuration pattern; exact key equality was not printed.

**Impact:** request budgets may be shared without central coordination.

## J. API Management Recommendations

Prioritized future capabilities:

1. **Centralized Provider Request Tracking** — durable request/response
   metadata, endpoint, caller, status, retry count, and provider request ID.
2. **Module and Endpoint Counters** — add caller/module labels to the existing
   metrics without exposing secrets.
3. **Shared API Credit Budget** — enforce a database/Redis budget across API,
   worker, and recovery processes.
4. **Request Deduplication** — single-flight keyed by endpoint and parameters.
5. **Cache Hit/Miss Telemetry** — measure cache effectiveness and invalidation.
6. **Retry Request Control** — classify retryable failures and cap attempts
   per endpoint.
7. **Provider Rate-limit Awareness** — record verified quota/rate-limit headers
   without assuming header semantics.
8. **Daily/Monthly Reporting** — durable aggregation and alerting.
9. **Priority-based Allocation** — protect live/essential flows from recovery
   spikes.
10. **Dashboard and Exhaustion Warning** — show remaining quota and anomaly
   trends.

No refresh interval or synchronization behavior was changed.

## K. Evidence Gaps

- current provider quota and remaining credits;
- current provider account identity;
- current endpoint request counts;
- current monthly/daily request distribution;
- exact caller for the current `/fixtures` timeout/retry metric;
- historical `/coachs` current pattern;
- cache hit/miss rates;
- provider response quota/rate-limit headers;
- actual API/worker key equality;
- actual scheduler eligible-record counts;
- exact retry request counts over a day/month;
- actual Provider request cost per endpoint.

## L. Implementation Priority

1. Preserve current behavior and collect durable request metadata.
2. Add module/endpoint attribution and quota/header capture.
3. Add Redis/database deduplication and cache hit/miss telemetry.
4. Add shared budget and retry controls.
5. Add daily/monthly reporting and exhaustion alerting.
6. Validate against real Provider response headers and usage data.

No implementation is authorized by this audit.

## M. Final Verdict

**INSUFFICIENT EVIDENCE**

The source proves the endpoint inventory, scheduler intervals, retry defaults,
and cache architecture. Live metrics prove a current `/fixtures` timeout with
four retry attempts. It is not possible to prove current quota, remaining
credits, daily/monthly consumption, endpoint distribution, or module-level
consumer ranking without current Provider quota data and a durable usage
ledger.

## N. Inspected Files and Jobs

Key provider/source files:

- `app/services/base/football_client.py`
- `app/providers/fixture_provider.py`
- `app/providers/event_provider.py`
- `app/providers/statistics_provider.py`
- `app/providers/lineup_provider.py`
- `app/providers/h2h_provider.py`
- `app/providers/odds_provider.py`
- `app/providers/standing_provider.py`
- `app/providers/player_provider.py`
- `app/providers/team_provider.py`
- `app/providers/coach_provider.py`
- `app/providers/injury_provider.py`
- `app/providers/league_provider.py`
- `app/providers/venue_provider.py`
- `app/providers/referee_provider.py`
- `app/services/scheduler.py`
- `app/services/squad_auto_sync_service.py`
- `app/monitoring.py`
- `app/core/config.py`

Scheduler jobs inspected:

- `sync_live_matches`
- `finalize_due_matches`
- `recover_league_identities`
- `sync_daily_fixtures`
- `repair_daily_matches`
- `refresh_standings`
- `refresh_odds`
- `refresh_lineups`
- `refresh_events`
- `refresh_statistics`
- `refresh_h2h`
- `refresh_injuries`
- `sync_squad_auto`

## O. Read-Only Queries and Checks

Executed:

- Docker container identity and health inspection;
- live worker provider key presence and scheduler settings;
- live worker metrics scrape;
- PostgreSQL table-name search for provider usage/request tables;
- Redis DB 0 `dbsize` and key scan;
- source-wide endpoint, scheduler, cache, and retry searches.

No external Provider request was made.

No source, database record, Redis key, container, configuration, or Git state
was modified.
