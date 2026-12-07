# TEAM SQUAD GET ENDPOINT - PROVIDER REQUEST AND CACHE BEHAVIOR AUDIT

## 1. Executive Summary

`GET /api/teams/{team_id}/squad` is a **DB/Redis-only read endpoint** in the verified current source code.

The endpoint does not call `PlayerProvider`, `PlayerProvider.collect_team_squad()`, or any HTTP Provider client.

Verified flow:

`GET route -> FootballService.get_team_squad -> TeamService.get_cached_team_squad -> Redis lookup -> optional PostgreSQL fallback`

There is no Provider branch in this flow.

On a Redis hit, the endpoint returns one cached PostgreSQL-derived payload and performs no database or Provider request.

On a Redis miss or Redis failure, the endpoint:

1. Loads the Team.
2. Reads Squad Sync State.
3. Requires `last_complete_at != null` and `successful_generation > 0`.
4. Queries the current membership projection for that generation.
5. Transforms the projection into the API payload.
6. Attempts to write the payload to Redis with a 86400-second TTL.

It never calls API-Football.

The Admin synchronization endpoint is the verified external Squad synchronization entry point in the inspected code. It calls `PlayerSyncService.sync_team_squad()`, Provider collection, membership reconciliation, PostgreSQL commit, and post-commit Redis invalidation.

Provider credit risk currently comes from Admin Sync and any other direct calls to `collect_team_squad()`, not from this GET route.

## 2. Endpoint Execution Trace

### 2.1 Legacy route

- File: `app/api/teams.py`
- Router: `router = APIRouter()`
- Method: `get_team_squad`
- Route: `GET /{team_id}/squad`
- Full mounted prefix: `/api/teams/{team_id}/squad`
- Team path validation: `team_id: int = Path(..., gt=0)`
- Dependency: `db: AsyncSession = Depends(get_db)`
- Evidence: `app/api/teams.py:27-35`

Execution:

```text
HTTP GET
-> app.api.teams.get_team_squad
-> football_service.get_team_squad(db, team_id)
-> TeamService.get_cached_team_squad(db, team_id)
-> Redis lookup
-> optional PostgreSQL fallback
-> HTTP response
```

The route does not read Team records directly before calling the service.

### 2.2 V2 route

- File: `app/api/v2/player_contracts.py`
- Method: `get_team_squad_v2`
- Route: `GET /api/v2/teams/{team_id}/squad`
- Evidence: `app/api/v2/player_contracts.py:60-78`

It calls the same `football_service.get_team_squad(db, team_id)` path and does not add Provider fallback or Player lookup behavior.

### 2.3 Football service bridge

- File: `app/services/football.py`
- Method: `FootballService.get_team_squad`
- Evidence: `app/services/football.py:296-297`

This method directly delegates to `TeamService.get_cached_team_squad`.

### 2.4 Team read service

- File: `app/services/team_service.py`
- Class: `TeamService`
- Method: `get_cached_team_squad`
- Evidence: `app/services/team_service.py:189-255`

The method:

1. Builds the Squad cache key.
2. Calls Redis.
3. Accepts cache only when:
   - value is a dict
   - `_cache_source == "postgres_squad_v1"`
   - `payload` is a dict
4. Otherwise loads the Team from PostgreSQL.
5. Loads Squad Sync State.
6. Requires a successful complete snapshot.
7. Queries the current membership projection.
8. Returns a payload and writes it to Redis.

No `TeamProvider.get_team_squad()` or `PlayerProvider.collect_team_squad()` call exists in this method.

### 2.5 Team validation

The read service calls `TeamRepository.get_by_id(db, team_id)`.

- File: `app/repositories/team_repository.py`
- Method: `get_by_id`
- Evidence: `app/repositories/team_repository.py:35-36`

If Team is absent, it returns `None`.

The HTTP route converts:

- `squad_not_synced` to HTTP 503
- no payload or any other error to HTTP 404

Evidence: `app/api/teams.py:31-35`, `app/api/v2/player_contracts.py:66-70`.

## 3. Provider Request Findings

### 3.1 Direct Provider call

**No.**

This GET endpoint cannot call API-Football in the verified current source path.

The `TeamProvider.get_team_squad()` method exists, but it is not called by `TeamService.get_cached_team_squad()`:

- `app/providers/team_provider.py:120-121`
- `app/services/team_service.py:189-255`

### 3.2 Why the Provider collector is not reached

`PlayerProvider.collect_team_squad()` exists and can call:

- `/players/squads`
- parameters `{"team": team_id}`
- later parameters `{"team": team_id, "page": page}`

Evidence: `app/providers/player_provider.py:20-45`.

It is reached through `PlayerSyncService.sync_team_squad()`, not through `TeamService.get_cached_team_squad()`:

- `app/services/player_sync_service.py:519-553`

Therefore, a GET cache miss is not a synchronization trigger.

### 3.3 Maximum Provider requests from one GET

**Zero.**

One Team Squad GET operation:

- performs at most Redis + PostgreSQL reads
- writes Redis only on a cache miss with DB data
- generates no HTTP request to API-Football

### 3.4 Underlying retry behavior

The underlying HTTP client supports retries, but it is not invoked by this GET path.

For completeness:

- `FootballAPIClient.request()` defaults to 2 retries after the first attempt.
- Timeout is 30 seconds.
- On an exception, it retries 2 times, then returns `None`.
- It can classify 429 as `rate_limit`.
- The standard `get()` method does not expose `Retry-After`.

Evidence: `app/services/base/football_client.py:120-178`.

For the metadata client:

- 5xx responses may be retried.
- 429 and 4xx responses return metadata, including `Retry-After`.
- Evidence: `app/services/base/football_client.py:213-290`.

This behavior is relevant to Admin Sync and future Provider synchronization, not to the GET route.

## 4. Redis Cache Findings

### 4.1 Cache key

The exact key is generated by:

```python
make_cache_key("team", team_id, "squad")
```

Implementation:

- `app/services/team_service.py:190`
- `app/cache.py:19-22`

Default key shape:

```text
fover:team:{team_id}:squad
```

The prefix comes from `REDIS_CACHE_PREFIX`, whose configured default is `fover`.

Evidence:

- `app/core/config.py:29`
- `app/cache.py:19-22`

### 4.2 Cache lookup

The cache lookup uses `CacheService.get_json()`:

- `app/services/team_service.py:191-200`
- `app/services/cache_service.py:7-16`
- `app/cache.py:93-114`

Cache lookup errors are caught. The read service logs a fallback warning and continues to PostgreSQL:

`SQUAD_CACHE_READ_FAILED_FALLING_BACK_TO_DATABASE`

Evidence: `app/services/team_service.py:192-200`.

### 4.3 Cache serialization

Redis values are JSON-serialized with sorted keys and compact separators:

- `_serialize()` in `app/cache.py:28-33`

Redis cache data for a Squad has this outer shape:

```json
{
  "_cache_source": "postgres_squad_v1",
  "payload": {}
}
```

The cache is accepted only with `_cache_source == "postgres_squad_v1"`.

Evidence: `app/services/team_service.py:201-207`.

### 4.4 Cache write

On PostgreSQL fallback, the service writes:

```python
await cache_service.set_json(
    cache_key,
    {"_cache_source": "postgres_squad_v1", "payload": payload},
    settings.REDIS_TTL_TEAM_SQUAD,
)
```

Evidence: `app/services/team_service.py:240-250`.

Write errors are caught and logged; they do not change the database result.

### 4.5 TTL

The verified TTL is:

- `REDIS_TTL_TEAM_SQUAD = 86400`
- source: `app/core/config.py:33`

This is 24 hours.

The Redis TTL is applied using `ex=ttl`:

- `app/cache.py:82-89`

No other Squad-specific TTL value was found.

### 4.6 Cache hit/miss metrics

The generic cache implementation increments:

- `fover_cache_hits_total`
- `fover_cache_misses_total`

Evidence:

- `app/monitoring.py:45-52`
- `app/cache.py:63-67`
- `app/cache.py:109-114`

There is no endpoint-specific Squad cache metric or cache-hit log for the GET route.

### 4.7 Cache invalidation

Only the Admin synchronization endpoint was found to explicitly delete the exact Squad key:

- key: `make_cache_key("team", team_id, "squad")`
- operation: `cache_delete(cache_key)`
- evidence: `app/api/admin_player_sync.py:71-84`

No other exact Squad key invalidation was found in the source search.

There is a separate Team invalidation mechanism for `make_cache_key("team", team_id)`, but it does not match `fover:team:{team_id}:squad`.

Evidence:

- `app/services/team_sync_service.py:75-78`

## 5. PostgreSQL Fallback Findings

### 5.1 PostgreSQL state gate

On a cache miss or Redis failure, the service reads the Team.

It then reads `TeamSquadSyncState` and requires:

- state exists
- `last_complete_at != null`
- `successful_generation > 0`

Evidence:

- `app/services/team_service.py:211-217`
- `app/models/team_squad_sync_state.py:15-37`

Without these conditions, it returns:

```json
{"error": "squad_not_synced", "team_id": team_id}
```

This branch does not call the Provider.

### 5.2 Membership projection

For a successfully synchronized Team, PostgreSQL is queried for current memberships matching:

- Team ID
- Provider
- `is_current = true`
- `last_seen_generation = successful_generation`

Evidence:

- `app/services/team_service.py:218-239`
- `app/repositories/player_team_membership_repository.py:239-267`

The projection joins:

- `player_team_memberships`
- `players`
- `teams`

It returns Player ID, name, birth date, nationality, position, photo, and Team name.

### 5.3 Valid empty Squad

A successful empty snapshot has:

- `last_complete_at != null`
- `successful_generation > 0`
- no current membership rows for that generation

The payload is therefore an empty `players` list and is cached.

The read path correctly distinguishes never-synchronized from valid empty only if the state exists and the successful generation is positive.

### 5.4 Stale PostgreSQL data

The read path does not determine whether last successful Squad data is stale.

It has no 7-day freshness check and does not call Provider for stale data.

Staleness policy would require synchronization elsewhere.

## 6. Cache Miss Behavior

| Condition | Redis | PostgreSQL | Provider request | Final response |
|---|---|---|---|---|
| Cache hit with valid tagged payload | Hit | Not read | 0 | Cached payload |
| Cache miss, valid DB snapshot | Miss | Team + state + membership projection | 0 | PostgreSQL payload, then Redis write |
| Cache miss, no DB snapshot | Miss | Team + state missing or generation zero | 0 | `squad_not_synced`, HTTP 503 |
| Redis unavailable | Read failure | Team + state + membership fallback | 0 | DB payload or 503/404 |
| Redis write unavailable after DB miss | Miss/error | DB data read | 0 | DB payload |
| Team does not exist | N/A | Team lookup returns null | 0 | HTTP 404 |
| Provider timeout | N/A | N/A | 0 | N/A; GET has no Provider call |
| Provider returns empty Squad | N/A | N/A | 0 | N/A; GET has no Provider call |
| Provider returns invalid/partial data | N/A | N/A | 0 | N/A; GET has no Provider call |

The cache-miss fallback is database-only. It is not API-Football fallback.

## 7. API Credit Consumption Analysis

### 7.1 Normal GET

`Provider HTTP requests = 0`.

The GET endpoint cannot consume API-Football credits in the verified source path.

### 7.2 Admin Sync

Admin Sync calls `collect_team_squad()` and can consume Provider requests.

For a properly paginated Team snapshot:

```text
Logical collection calls = paging.total
```

For one page:

```text
Logical collection calls = 1
```

For 3 pages:

```text
Logical collection calls = 3
```

The underlying standard HTTP client uses up to:

```text
up to 3 HTTP attempts per logical page
```

only if the transport repeatedly fails and no immediate success is returned.

Therefore:

```text
Maximum GET-generated Provider requests = 0
```

Admin Sync formula:

```text
Estimated Provider attempts =
  logical pages × attempts per page
```

API-Football credit consumption cannot be calculated from repository source. No code or reliable runtime evidence here exposes:

- account credit balance
- credits charged per endpoint/page
- account plan

### 7.3 Cache expiration

Each Redis expiry only causes the next GET to perform a PostgreSQL fallback and then re-cache. It does not call Provider.

Admin Sync invalidation also only removes Redis. The next GET reads PostgreSQL without Provider.

### 7.4 Repeated GET requests

Repeated GET requests can perform repeated PostgreSQL reads and Redis reads/writes after cache misses or Redis write failures.

They cannot create repeated Provider requests in the current implementation.

## 8. Concurrent Request and Cache Stampede Analysis

### 8.1 Existing protection

The Squad GET path has no cache stampede protection.

It does not use:

- Redis distributed lock
- database advisory lock
- per-Team lock
- request coalescing
- Provider call deduplication
- single-flight mechanism

The existing `run_with_resource_lock()` implementation is used by Admin Sync, not this GET path.

Evidence:

- `app/api/admin_player_sync.py:85-146`
- `app/services/resource_lock.py:9-86`

### 8.2 Concurrent cache miss behavior

If many concurrent GET requests find no Redis key:

1. every request executes PostgreSQL reads
2. every request may project the same Squad
3. every request may attempt to write the same Redis key

No duplicate Provider request occurs because the GET path never calls Provider.

No database write occurs in this read path.

### 8.3 Redis unavailable

Every concurrent GET may independently fall back to PostgreSQL.

No Redis lock or request coalescing is applied.

This can increase database read load, but not Provider credit usage.

### 8.4 Protection only in another path

The Team advisory lock protects concurrent Admin Sync operations:

`fover:sync:player_squad_photo:{team_id}`

It does not protect Squad GET requests.

The Player-level advisory lock protects Player membership reconciliation and is not used in the read path.

## 9. Admin Sync vs GET Comparison

| Behavior | Squad GET | Admin Sync |
|---|---|---|
| Calls Provider | No | Yes |
| Modifies Player Master | No | Yes |
| Modifies memberships | No | Yes |
| Creates Squad generation | No | Yes |
| Updates synchronization state | No | Yes |
| Invalidates Squad Redis key | No | Yes, after commit |
| Uses Player/Team locks | No | Team lock plus Player locks |
| Reads Redis | Yes | No direct read in Admin Sync |
| Writes Redis | Yes, cache miss | Yes, invalidation/delete |
| Writes PostgreSQL | No | Yes |
| Partial/failed snapshot | Not involved | Preserves existing state/cache |

Admin Sync source:

- `app/api/admin_player_sync.py:54-164`
- `app/services/player_sync_service.py:519-760`

No other verified current Squad HTTP synchronization endpoint was found. The rebuild service is an internal batch method, not a source-caller-confirmed HTTP endpoint.

## 10. Runtime Evidence

### 10.1 Source-code verified

- GET route is DB/Redis-only.
- Cache miss reads PostgreSQL.
- Redis failure falls back to PostgreSQL.
- Cache TTL is 86400 seconds.
- Cache write is PostgreSQL-derived.
- Admin Sync invalidates cache after commit.
- Provider collector exists only in synchronization paths.

### 10.2 Existing test evidence

`tests/test_team_squad_postgres_reads.py` verifies:

- cache miss reads PostgreSQL and never calls Provider
- cache hit avoids database and Provider
- Redis failure falls back to PostgreSQL
- legacy provider-shaped cache entry is not accepted
- never-synchronized state is not cached
- failed-first state is not cached

Evidence: `tests/test_team_squad_postgres_reads.py:84-167`.

Tests verify both public routes return never-synchronized as HTTP 503:

- `tests/test_team_squad_postgres_reads.py:213-230`

### 10.3 Existing runtime evidence

The read-only audit verified that `fover_db` contains:

- 1 Squad Sync State row
- successful generation on that row

No runtime HTTP GET log correlation was verified.

The local runtime probe found:

- no matching `/players/squads` or Squad log samples
- no matching Squad cache keys in Redis
- Redis `dbsize` was 0
- `/metrics` did not expose a route on the tested host URL

These observations do not prove historical cache-hit frequency or zero historical Provider traffic. They prove that no matching Squad runtime evidence was available during this audit.

Provider request frequency, cache miss frequency, and credit consumption remain unknown.

## 11. Architectural Risk Assessment

| Risk | Classification | Evidence and assessment |
|---|---|---|
| GET unexpectedly triggering Provider requests | Low | Source has no Provider call in GET path |
| API credits from ordinary frontend reads | Low | GET is DB/Redis-only |
| Cache expiration causing Provider request bursts | Low for Provider, Medium for DB | Expiry causes PostgreSQL reads; no Provider call |
| Cache invalidation causing repeated Provider requests | Low for Provider, Medium for DB/Redis | Admin invalidation causes DB reads; no Provider call |
| Concurrent cache miss duplicate Provider requests | Low | No Provider request in GET path |
| Provider outage affecting Squad GET | Low | GET uses only Redis/PostgreSQL |
| GET performing unexpected database writes | Low | Cache miss performs Redis write, DB reads only |
| Partial Provider data affecting existing Squad data | Low through GET | GET does not trigger Provider or reconciliation |
| Redis failure causing excessive Provider requests | Low for Provider, Medium for DB | Redis failure falls back to DB only |
| Admin Sync and GET inconsistent state | Medium | Cache is invalidated after successful commit; Redis failure may leave stale cache |

The highest relevant risk is stale Redis payload after cache invalidation failure, not unexpected Provider credit usage.

## 12. Recommended Target Behavior

### 12.1 GET Provider policy

The safest target is:

**GET should remain strict DB/Redis-only and never call API-Football.**

Provider synchronization should occur only through:

- explicit Admin/operational sync
- approved future Worker Auto Sync

### 12.2 Cache-miss policy

Cache miss should continue to fall back to PostgreSQL.

It should not trigger:

- Provider request
- Player upsert
- membership reconciliation
- transfer evidence
- generation advancement

### 12.3 Missing Squad response

The existing 503 response for `squad_not_synced` is appropriate.

The existing V2 and legacy routes should remain consistent.

Unknown Teams should return 404.

### 12.4 Preserve last valid Squad

Failed or partial synchronization should preserve the last successful PostgreSQL Squad.

The existing behavior already:

- excludes incomplete snapshots from membership reconciliation
- does not advance successful generation
- does not invalidate cache on failed/partial attempts

### 12.5 Request coalescing

Provider request coalescing is not necessary for this GET because no Provider request occurs.

Database-read coalescing is not required at current verified risk level.

If Redis miss volume becomes an observed database load issue, a read-side cache stampede mechanism may be considered later, but it is not the minimum required change.

### 12.6 Minimum change

No GET implementation change is required to prevent Provider credit consumption.

The minimum future change is stronger operational separation:

- preserve DB/Redis-only read behavior
- document it
- add endpoint-specific cache metrics
- ensure future Auto Sync is Worker-only
- keep Provider calls outside read routes

## 13. Unresolved Questions

1. Actual Redis cache hit/miss frequency is unknown.
2. Historical `/api/teams/{team_id}/squad` traffic volume is unknown.
3. Cache invalidation failure frequency is unknown.
4. API-Football credit cost per request/page is unknown.
5. Runtime `/metrics` route availability in the deployed environment was not positively verified.
6. Cache key presence was empty in the inspected Redis instance, but it is unknown whether that instance was isolated or representative.
7. Whether other internal callers use `TeamProvider.get_team_squad()` is unresolved from source search.
8. Whether the Flutter frontend performs polling or repeated GET requests was not source-traceable in this backend audit.
9. Exact cache stampede database concurrency was not runtime-tested.

## 14. Final Verdict

**AUDIT COMPLETE WITH EVIDENCE GAPS**

The source-code result is definitive:

`GET /api/teams/{team_id}/squad` does not call API-Football.

Redis miss falls back to PostgreSQL, and Redis failure also falls back to PostgreSQL.

Provider request risk for ordinary GET traffic is therefore Low.

Database read load and stale-cache behavior remain the relevant GET risks.

The only evidence gaps are runtime cache hit/miss frequency, endpoint traffic volume, deployed metrics visibility, and Provider credit measurement. These gaps do not change the definitive Provider-call conclusion.
