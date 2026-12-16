# Event System Post-Repair Production Audit

**Audit date:** 2026-12-11
**Audit mode:** Read-only
**Scope:** Match Event database, provider mapping, synchronization, API, Redis cache, scheduler/worker, Docker runtime, tests, and frontend availability evidence

## 1. Executive Summary

The historical Match Event Team ID repair and Foreign Key migration are effective:

- Total Event rows: 979
- Invalid Team IDs: 0
- Invalid match ownership: 0
- Orphan Event Team references: 0
- Foreign Key: present
- Team index: present
- Alembic revision: `20261211_match_event_team_fk`

The running API and Worker source files match the host repository for the key repaired Event files.

Confirmed remaining issues:

1. Two exact duplicate Event shapes remain: 4 rows representing 2 extra duplicate rows.
2. The duplicate provider-payload prevention contract is not proven by data/service tests.
3. 904 terminal Matches have no Event rows. This is not proven to be a provider failure or sync defect, but it is an operational coverage gap.
4. API metrics are disabled in the running API configuration, while Prometheus is configured to scrape `/metrics`; API `/metrics` was observed as 404.

**Previous repair verdict:** the 463 invalid IDs and 33 affected matches are resolved.

**Current production readiness:** PRODUCTION READY WITH LIMITATIONS

The Event core is repaired and canonical, but duplicate prevention and terminal/empty Event coverage require follow-up.

## 2. Audit Scope

Inspected:

- Live PostgreSQL `match_events`, `matches`, `teams`, `players`
- Event provider and sync services
- Event repository and ORM model
- Event API routes
- Redis cache
- APScheduler and Worker startup
- Final match finalization
- Docker container source hashes
- Focused isolated tests
- Repository Flutter presence

No data, source, migration, Redis, Docker, or provider state was modified during this audit.

## 3. Previous Error Resolution Matrix

| Previous Issue | Previous Evidence | Current Verification | Status | Evidence |
|---|---|---|---|---|
| 463 invalid Event Team IDs | 463 invalid provider IDs | 0 invalid IDs | RESOLVED | Live `match_events`/`matches`/`teams` join |
| 49 historical Provider Team IDs | 49 distinct IDs | No invalid values remain | RESOLVED | 49 IDs were replaced by local IDs |
| 33 affected matches | 33 matches | 33 matches have canonical Event ownership | RESOLVED | Live match/Team join |
| Missing Team Foreign Key | No Event Team FK | FK exists | RESOLVED | `fk_match_events_team_id_teams` |
| Missing Team ID index | No Team index | Index exists | RESOLVED | `ix_match_events_team_id` |
| Incorrect Home/Away ownership | 463 mismatches | 0 mismatches | RESOLVED | Match-side join |
| Historical repair completeness | 463 repair target | 979 rows, 0 invalid, 979 not 979 provider IDs | RESOLVED | Live count plus orphan/mismatch queries |
| Migration integrity | Migration added separately | Alembic head and constraints verified | RESOLVED | `20261211_match_event_team_fk` |
| Event API incorrect Team IDs | API could expose provider IDs before fix | Sample match 1312 returns local IDs | RESOLVED | GET `/api/matches/1312/events` |
| Duplicate Event risk | Not previously fully audited | 2 exact duplicate shapes remain | PARTIALLY RESOLVED | 4 rows, 2 extra rows |
| Event cache consistency | Historical cache risk | Cached/API sample consistent for 1312/1356/1919 | RESOLVED | Redis keys and API reads |
| Final Event synchronization | Finalization service existed | 40 finalization records are SUCCESS, no failures/exhaustions; terminal coverage still has 904 terminal Matches without Events | PARTIALLY RESOLVED | Finalization table and terminal-match query |

## 4. Database Integrity Results

### 4.1 Event Record Integrity

Live results:

| Check | Result |
|---|---:|
| Total Event rows | 979 |
| NULL Team IDs | 0 |
| Orphan Team references | 0 |
| Invalid match references | 0 |
| Invalid Team/match ownership | 0 |
| NULL elapsed | 0 |
| Negative elapsed | 0 |
| Invalid extra | 0 |
| Invalid required type | 0 |
| Missing Team name | 0 |

Evidence:

- Live PostgreSQL queries against `match_events`, `matches`, `teams`
- `app/models/match_event.py`

### 4.2 Duplicate Event Records

Two exact duplicate shapes were found:

| Match | Team | Time | Type | Details | IDs | Extra rows |
|---|---|---:|---|---|---|---:|
| 1356 | 79 Portugal | 86 | Card | Yellow Card / Argument / player 1395 | 1161, 1162 | 1 |
| 1919 | 153 Viktoriya Mykolaivka | 50 | Card | Yellow Card / no player | 1227, 1228 | 1 |

Total extra duplicate rows: 2.

Evidence:

- Live SQL grouping over match, minute, Team, Team name, player, assist, type, detail, and comments
- Full rows at IDs 1161/1162 and 1227/1228

**Severity:** P1

**Root cause:** not fully proven. The current replacement service deletes and re-inserts each provider snapshot, so the database should not append duplicates under normal replacement. The live duplicates are consistent with provider payload duplication or an older synchronization path.

**Note:** no database unique constraint can currently prevent two identical Event rows.

### 4.3 Player and Assist References

Live results:

- Invalid Player references: 0
- Invalid assist references: 0

Optional player values are accepted for events with no player identity. This matches the provider payload contract and existing Pydantic schema.

### 4.4 Event Data Quality

Live Event types:

- Card: 230
- Goal: 169
- subst: 563
- Var: 17

No invalid required fields or negative timing values were found.

## 5. Foreign Key Verification

Live constraint:

```text
fk_match_events_team_id_teams
FOREIGN KEY (team_id) REFERENCES teams(team_id)
ON DELETE RESTRICT
```

Live index:

```text
ix_match_events_team_id
CREATE INDEX ix_match_events_team_id ON public.match_events USING btree (team_id)
```

SQLAlchemy model:

- `app/models/match_event.py`
- `team_id` is integer
- `team_id` is non-null
- `ForeignKey("teams.team_id", ondelete="RESTRICT")`
- `index=True`

Migration state:

- `20261211_match_event_team_fk`

**Status:** RESOLVED

## 6. Provider Mapping Results

### Team ID mapping

Current `EventSyncService`:

1. Reads provider `event.team.id`
2. Resolves it with `TeamRepository.find_by_provider_identity("api-football", provider_team_id)`
3. Uses `Team.team_id`
4. Requires it to equal the Match home or away local Team ID
5. Adds `canonical_team_id`
6. Sends the canonical ID to `EventRepository`

Evidence:

- `app/services/event_sync_service.py:184-242`
- `app/repositories/team_repository.py`
- `app/repositories/event_repository.py:20-38`

**Status:** RESOLVED

### Provider Player mapping

Event sync resolves player/assist identities through the existing player identity service.

Evidence:

- `_resolve_event_identities`
- `_resolve_provider_player`
- `app/services/event_sync_service.py:36-84`

Live database currently has no invalid Player or assist references.

### Empty/invalid provider response

`EventSyncService._validate_event_response(...)` rejects:

- Invalid response shape
- Provider `errors`
- Empty response list
- Malformed Event
- Invalid elapsed
- Invalid Team ID
- Invalid player/assist IDs
- Invalid optional string fields

Evidence:

- `app/services/event_sync_service.py:86-150`
- `tests/test_event_service_freshness.py`

`empty_response` returns before `replace_match_events(...)`, so an empty provider response cannot delete the existing snapshot in the current sync path.

**Status:** RESOLVED

## 7. Event Sync Results

### Replacement behavior

`EventRepository.replace_match_events(...)`:

1. Deletes only the Match snapshot
2. Inserts the replacement snapshot
3. Requires explicit canonical Team ID

Evidence:

- `app/repositories/event_repository.py:16-50`

### Duplicate prevention

The replacement algorithm prevents snapshot append/accumulation, but it does not deduplicate identical provider events inside one response.

Live exact duplicates prove that duplicate provider or historical payload entries can persist.

**Status:** PARTIALLY RESOLVED

### Transaction behavior

Event sync:

- Uses caller-owned transaction
- Flushes but does not commit
- Uses per-Match `"events"` resource lock
- Caller owns rollback and cache invalidation

Evidence:

- `app/services/event_sync_service.py:241-245`
- `app/services/resource_lock.py`
- `app/services/scheduler.py:2030-2119`

### Provider failure

Failed and malformed provider responses return before snapshot replacement.

Isolated tests cover:

- Empty response
- Provider error
- Invalid response
- Malformed event
- Missing Team identity
- Match ownership mismatch

### Concurrency

Advisory lock and unit tests exist.

Real PostgreSQL concurrent Event sync was not executed in this audit.

**STATUS:** PARTIALLY VERIFIED

## 8. Final Event Sync Results

The terminal finalization path:

- Detects Live-to-terminal transition
- Creates `MatchFinalization`
- Acquires Match result lock
- Calls `FinalMatchSyncService`
- Calls Event sync while holding Event resource lock
- Marks finalization success or failure
- Invalidates terminal Match caches

Evidence:

- `app/services/fixture_sync_service.py:805-816`
- `app/services/final_match_sync_service.py:48-278`
- `app/services/scheduler.py:718-900`

### Live database finalization

- Finalization records: 40
- SUCCESS: 40
- FAILED: 0
- EXHAUSTED: 0

Terminal Match coverage:

- Terminal Matches: 969
- Terminal Matches with Events: 65
- Terminal Matches without Events: 904

The 904 terminal Matches without Events are **NOT VERIFIED** as failures. They may represent Matches with no events, no provider events, or unsynchronized historical snapshots.

**Final Event Sync Status:** PARTIALLY VERIFIED

No failed finalization records are present.

## 9. API Results

### GET Event endpoint

Route:

- `GET /api/matches/{match_id}/events`

Evidence:

- `app/api/matches.py:331-341`

Behavior:

- Verifies match access
- Reads DB/cache
- Returns 404 when no Events
- Returns canonical local `team_id`

Live sample:

- Match 1312 returned canonical Team IDs 102 and 106

### POST Event sync endpoint

Route:

- `POST /api/matches/sync/{match_id}/events`

Evidence:

- `app/api/matches.py:1026-1075`

Behavior:

- Requires admin authorization
- Requires terminal finished Match
- Refuses existing snapshots as historical repair
- Uses the canonical Event sync service
- Uses per-Match lock
- Commits or rolls back in the caller

HTTP checks:

- Match ID 0: 422
- Missing ID 2147483647: 404

**API Status:** RESOLVED for canonical Team IDs and normal read behavior

## 10. Cache and Redis Results

Live Redis:

- Database key count: 1
- Event cache keys:
  - `fover:match:1312:events`
  - `fover:match:1356:events`
  - `fover:match:1919:events`

Verified:

- Match 1312 cache/API sample contains canonical IDs
- Match 1312 Redis payload matches the API Event Team IDs
- Cache invalidation is present after successful sync

Evidence:

- `app/services/event_service.py:116-139`
- `app/services/scheduler.py:2074-2081`

**Cache Status:** RESOLVED for repaired sample and normal cache invalidation

**Operational gap:** Redis cache entries can remain stale if a caller bypasses the current invalidation path. No repository-wide cache consistency defect was reproduced.

## 11. Worker and Scheduler Results

### Scheduler registration

The Worker registered:

- Live Match sync
- Finalize due Matches
- Event refresh
- Final Match sync
- 13 expected scheduler jobs

Evidence:

- Live Worker startup log
- `app/services/scheduler.py`

### Event scheduler

- Trigger: every 600 seconds
- `max_instances=1`
- Refreshes only active matches with live statuses
- Uses per-Match `"events"` resource lock
- Uses a 300-second refresh window
- Invalidates cache after commit

Evidence:

- `app/services/scheduler.py:74-75`
- `app/services/scheduler.py:628-633`
- `app/services/scheduler.py:2030-2119`

### Worker health

- Worker dependency health: PostgreSQL true, Redis true
- Scheduler metric: `fover_scheduler_up 1.0`
- Worker metrics endpoint: HTTP 200

No recent Event-specific failure was found in the sampled Worker logs.

**Worker/Scheduler Status:** PRODUCTION READY WITH LIMITATIONS

The 904 terminal Matches without Events are not definitively explained by Worker logs.

## 12. Flutter Integration Results

No Flutter project, `pubspec.yaml`, `lib/`, or `.dart` files exist in this repository.

**Flutter Status:** NOT VERIFIED

Backend response shape is available and canonical:

- `team_id`
- `team_name`
- `player_id`
- `provider_player_id`
- `type`
- `detail`
- `time_elapsed`
- `time_extra`

No frontend repository evidence is available to verify home/away positioning or rendering.

## 13. Test Results

Executed in the isolated environment:

- 123 passed
- 0 failed
- 4 Pydantic deprecation warnings

Tests included:

- Event Team identity
- Event freshness
- Event lock alignment
- Repair mapping
- Repair migration
- Phase 3D Event sync
- Final Match sync
- Live-to-final handoff

No test failure was found.

### Missing test coverage

No focused test was found for:

- Exact duplicate Event payload deduplication
- Provider return of two identical Event entries
- Duplicate Event prevention
- Real PostgreSQL concurrent Event sync
- 904 terminal-Match Event population across provider snapshots
- Full Flutter parsing/rendering

**Test status:** PARTIAL

The 123 passing tests do not represent the entire backend suite.

## 14. Docker Runtime Results

### Container health

- `fover_api`: running, healthy
- `fover_worker`: running, healthy
- PostgreSQL: healthy
- Redis: healthy

### Image/source consistency

The running API and Worker source hashes matched host repository files for:

- `app/models/match_event.py`
- `app/services/event_sync_service.py`
- `app/repositories/event_repository.py`
- `alembic/versions/20261211_match_event_team_fk.py`

Therefore the running containers are using the updated key source content. A full image/release Git commit identity was not verified, but the source-file hash match is strong evidence.

### API metrics

The API container's `ENABLE_API_METRICS=false`.

Prometheus configuration scrapes:

- FastAPI `/metrics`
- Worker `/metrics`

API `/metrics` was observed as 404 in container logs.

**Docker Status:** PRODUCTION READY WITH LIMITATIONS

## 15. New Error and Regression Inventory

### A. Previous errors still unresolved

#### ES-1 — 904 terminal Matches without Event data

- Severity: P2
- Component: Terminal finalization/Event coverage
- Evidence: 969 terminal Matches, 65 with Event rows
- Root cause: UNKNOWN
- Impact: Cannot prove every terminal Match has synchronized Events
- Status: NOT PROVEN DEFECT

### B. New errors discovered

#### ES-2 — Exact duplicate Event rows

- Severity: P1
- Component: `match_events`, Event sync, provider payload handling
- Evidence:
  - Match 1356: IDs 1161/1162
  - Match 1919: IDs 1227/1228
- Extra duplicate rows: 2
- Root cause: Provider payload duplication or historical synchronization ambiguity
- Impact: Duplicate timeline rendering and Event data inflation
- Status: CONFIRMED DATA DEFECT

#### ES-3 — No duplicate prevention constraint

- Severity: P1
- Component: `match_events`
- Evidence: No business-unique constraint on Match/Team/time/type/player/detail
- Impact: Repeated synchronization or duplicate provider payload can persist duplicates
- Status: CONFIRMED INTEGRITY GAP

#### ES-4 — API metrics endpoint unavailable

- Severity: P2
- Component: Docker/API runtime
- Evidence: API metrics disabled; Prometheus/API logs show `/metrics` 404
- Impact: API metrics are not visible through existing Prometheus scrape path
- Status: CONFIRMED OPERATIONAL GAP

### C. Regressions caused by repair

No confirmed repair regression was found.

The historical repair preserved Event row count and updated only Team IDs.

### D. Operational verification gaps

- Provider API snapshot for the duplicate rows was not retrieved.
- Full terminal Match Event coverage was not externally verified.
- Flutter integration repository unavailable.
- Real concurrent PostgreSQL Event sync not executed.
- Full backend suite not executed.
- Full image Git commit/build provenance not established.

### E. Non-critical improvements

- Add exact Event duplicate detection.
- Centralize cache invalidation.
- Expose Event sync failure metrics.
- Define provider duplicate Event normalization semantics.
- Add terminal-Match Event coverage report.

## 16. Unverified Items

- Provider API output that originally produced IDs 1161/1162 and 1227/1228
- Why 904 terminal Matches have no Event rows
- Full Event provider snapshot correctness
- Real concurrent synchronization
- Full backend suite
- Flutter source/repository behavior
- Full Docker image build provenance
- Exact cache hit/miss history

## 17. Production Readiness Verdict

**PRODUCTION READY WITH LIMITATIONS**

Quantified state:

- Total Event records: 979
- Invalid Team ID count: 0
- Invalid match ownership count: 0
- Duplicate extra Event rows: 2
- Orphan Event count: 0
- Foreign Key status: PRESENT
- Event API status: WORKING
- Event Sync status: WORKING WITH DUPLICATE RISK
- Final Event Sync status: 40 success states; 904 terminal Matches no Event data is unverified
- Cache status: CONSISTENT on inspected repaired keys
- Worker/Scheduler status: HEALTHY
- Flutter integration status: NOT VERIFIED
- Test status: 123 isolated focused tests pass

The repair resolved the original 463-ID and Team ownership problem. There is no remaining invalid Team reference and no database FK gap.

The system is not fully production-perfect because exact provider/API duplicates can still be persisted and terminal Event coverage is not fully explained.

## 18. Recommended Next Steps

These are recommendations only; no implementation is authorized by this audit.

1. Investigate exact duplicate IDs 1161/1162 and 1227/1228 against provider payload evidence.
2. Decide whether identical provider Event entries should be deduplicated.
3. Add a focused duplicate Event test.
4. Investigate terminal Matches without Events.
5. Verify whether 904 terminal Matches naturally have no provider Events or missing sync coverage.
6. Enable API metrics or remove the mismatch in Prometheus configuration.
7. Run the full isolated backend suite.
8. Obtain Flutter integration evidence from the frontend repository.
9. Verify the Docker image/release commit before the next deployment.
