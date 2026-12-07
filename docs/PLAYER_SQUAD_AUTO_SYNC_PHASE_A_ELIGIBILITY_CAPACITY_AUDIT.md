# PLAYER SQUAD AUTO SYNC - PHASE A ELIGIBILITY & CAPACITY AUDIT

**Audit status:** `AUDIT COMPLETE WITH EVIDENCE GAPS`

**Audit date:** 2026-12-02

## 1. Executive Summary

The current PostgreSQL evidence identifies **133 Teams** in the approved Squad synchronization context. This is the same historical count, but it was independently recalculated rather than reused.

Key findings:

- **133 of 133 PostgreSQL Teams** are in the locally verified allowed/current Team context.
- **133 Teams** have a valid positive `api-football` `provider_id`.
- **Eligible Team count: 133**.
- **131 eligible Teams** have no Squad synchronization state and have never been confirmed synchronized.
- **2 eligible Teams** have successful complete snapshots.
- **0 eligible Teams** are stale under a seven-day `last_complete_at` rule.
- **0 eligible Teams** have `PARTIAL`, `FAILED`, or `IDENTITY_ERROR` state.
- **0 eligible Teams** have existing current membership with missing or invalid Squad state.
- No source-code active/supported flag exists; eligibility therefore does not invent one.
- The system does not need to synchronize approximately 2,000 arbitrary Teams. Only 133 verified eligible Teams require consideration.
- **300 Teams/day is unnecessary**. The verified seven-day requirement is **19 Teams/day**: `CEILING(133 / 7)`.
- **A single 50-Team batch per day is sufficient** for a 133-Team eligible set under the verified seven-day target.
- Baseline provider consumption is **133 HTTP requests per one complete pass**, assuming one successful page per Team.
- The 7-day baseline is **931 HTTP requests** if 133 Teams are refreshed once and each snapshot uses one page.
- Pagination and retry overhead are unresolved by runtime evidence.
- The API-Football plan, credit budget, and daily request quota are not present in the repository.

## 2. Audit Scope and Safety

### Source-code and document scope

Reviewed:

- `docs/PLAYER_SQUAD_AUTO_SYNC_PHASE_2_1_AUDIT_REPORT.md`
- `docs/PLAYER_SQUAD_AUTO_SYNC_PHASE_2_2_FINAL_TECHNICAL_DESIGN.md`
- `app/providers/player_provider.py`
- `app/services/player_sync_service.py`
- `app/services/player_team_membership_service.py`
- `app/repositories/team_squad_sync_state_repository.py`
- `app/models/team_squad_sync_state.py`
- `app/models/team.py`
- `app/repositories/team_repository.py`
- `app/services/base/football_client.py`
- `app/services/team_service.py`
- `app/api/teams.py`
- `app/api/admin_player_sync.py`
- `app/services/scheduler.py`
- `app/services/resource_lock.py`
- Relevant Squad, membership, and transfer tests.

### Database safety

The local Docker PostgreSQL container was positively identified as:

- Container: `fover_postgres`
- Database: `fover_db`
- Host: container-local socket
- Port: 5432
- Compose role: `user`

The compose configuration identifies this container as the local `fover_postgres` development database, not a provider endpoint or production service. All database inspection used `BEGIN READ ONLY` and `COMMIT` without mutations.

No Provider endpoint was called, no synchronization endpoint was triggered, no Redis key was read or changed, and no service or container was restarted.

No application source file or migration was modified for this audit. Existing pre-audit Git changes were preserved.

## 3. Verified Team Eligibility Counts

### 3.1 Exact read-only SQL

The main classification used this logic:

```sql
BEGIN READ ONLY;

WITH base AS (
    SELECT t.*,
           EXISTS (
               SELECT 1
               FROM allowed_leagues a
               WHERE a.league_id = t.current_league_id
           ) AS allowed_league,
           EXISTS (
               SELECT 1
               FROM league_seasons ls
               WHERE ls.league_id = t.current_league_id
                 AND ls.season = t.current_season
           ) AS approved_current_context,
           (
               t.provider = 'api-football'
               AND t.provider_id IS NOT NULL
               AND t.provider_id ~ '^[1-9][0-9]*$'
           ) AS valid_provider_id
    FROM teams t
)
SELECT
    (SELECT count(*) FROM teams) AS total_teams,
    (SELECT count(*) FROM base WHERE allowed_league) AS allowed_league_teams,
    (SELECT count(*) FROM base WHERE approved_current_context) AS approved_current_context_teams,
    (SELECT count(*) FROM base WHERE valid_provider_id) AS valid_provider_id_teams,
    (SELECT count(*) FROM base
     WHERE allowed_league AND approved_current_context AND valid_provider_id) AS eligible_teams,
    (SELECT count(*) FROM base b
     LEFT JOIN team_squad_sync_state s ON s.team_id = b.team_id
     WHERE b.allowed_league AND b.approved_current_context AND b.valid_provider_id
       AND s.team_id IS NULL) AS eligible_never_synced,
    (SELECT count(*) FROM base b
     JOIN team_squad_sync_state s ON s.team_id = b.team_id
     WHERE b.allowed_league AND b.approved_current_context AND b.valid_provider_id
       AND s.successful_generation > 0
       AND s.last_complete_at IS NOT NULL) AS eligible_successful_complete,
    (SELECT count(*) FROM base b
     JOIN team_squad_sync_state s ON s.team_id = b.team_id
     WHERE b.allowed_league AND b.approved_current_context AND b.valid_provider_id
       AND s.successful_generation > 0
       AND s.last_complete_at IS NOT NULL
       AND s.last_complete_at < now() - interval '7 days') AS eligible_stale_complete,
    (SELECT count(*) FROM base b
     JOIN team_squad_sync_state s ON s.team_id = b.team_id
     WHERE b.allowed_league AND b.approved_current_context AND b.valid_provider_id
       AND s.last_attempt_outcome IN ('PARTIAL', 'FAILED', 'IDENTITY_ERROR')) AS eligible_failed_partial_unresolved;

COMMIT;
```

### 3.2 Count table

| Category | Team Count | Percentage of 133 Eligible |
|---|---:|---:|
| Total Teams in PostgreSQL | 133 | 100.0% |
| Allowed League Teams | 133 | 100.0% |
| Approved current Team context | 133 | 100.0% |
| Valid positive `api-football` Provider Team IDs | 133 | 100.0% |
| Eligible Teams | 133 | 100.0% |
| Eligible Teams with no sync state / never synchronized | 131 | 98.5% |
| Eligible Teams with successful complete snapshots | 2 | 1.5% |
| Eligible Teams stale after 7 days | 0 | 0.0% |
| Eligible Teams with failed/partial/unresolved state | 0 | 0.0% |
| Eligible Teams with membership but missing/invalid state | 0 | 0.0% |

Calculation: `2 + 131 = 133` for never-synced and successful complete categories. The two successful states are Team 181 and Team 196. Their latest complete timestamps are 2026-12-01 and 2026-11-27 respectively.

### 3.3 Active/supported gap

`app/models/team.py:7-30` exposes provider, Provider Team ID, current league, and current season, but no `is_active`, `status`, `supported`, or similar field. Therefore:

- No inactive/unsupported Team count can be verified.
- The report does not assume or invent an active-state policy.
- The approved context is verified from allowed League membership plus an exact `league_seasons` season relationship.

There are five allowed League IDs and six relevant `league_seasons` rows. All 133 allowed/current-context Teams matched an exact League/season row.

## 4. Existing Squad Sync Core Findings

### 4.1 Provider collection

- Endpoint: `GET /players/squads`
- Parameters: first page `{"team": provider_team_id}`; later pages `{"team": provider_team_id, "page": page}`
- Sequential pages are implemented in `app/providers/player_provider.py:24-118`.
- Page count comes from `paging.total`; collection requires `paging.current == page`, `total >= 1`, and stable total across pages.
- One page with no players is a valid `SUCCESS_EMPTY` snapshot.
- Malformed identity or pagination can become `PARTIAL` or `IDENTITY_ERROR`.
- Source: `app/providers/player_provider.py:20-178`.

### 4.2 Synchronization transaction

`PlayerSyncService.sync_team_squad()` in `app/services/player_sync_service.py:519-760`:

- Resolves the local Team and validates provider identity.
- Calls `PlayerProvider.collect_team_squad()`.
- Rejects non-complete outcomes before membership changes.
- Uses a nested transaction for Player upsert, membership reconciliation, and Squad success state.
- Records failed/partial identity outcomes with `TeamSquadSyncStateRepository.record_attempt()`.
- Advances `successful_generation` only for complete or empty snapshots.

Empty snapshots are complete and can close/reconcile the Team membership set. Failed, partial, and identity-error snapshots preserve the last valid complete membership state and successful generation.

### 4.3 State model

`TeamSquadSyncState` contains:

- `successful_generation`
- `last_attempted_at`
- `last_attempt_outcome`
- `last_complete_at`
- `last_complete_player_count`
- `last_error_code`

Evidence: `app/models/team_squad_sync_state.py:7-37`.

The state table cannot represent `next_retry_at`, retry count, owner, lease expiry, or claim token. It can support never-synced and stale selection, but it cannot durably support cross-Worker claims or abandoned-execution recovery.

### 4.4 Locks and isolation

- Team lock: `fover:sync:player_squad_photo:{team_id}`
- Player lock: `fover:sync:player:{provider}:{player_id}`
- Locks use PostgreSQL transaction-scoped advisory locks in `app/services/resource_lock.py:9-86`.
- Membership processing also acquires blocking Player locks in `app/services/player_team_membership_service.py:531-675`.

The existing locks prevent duplicate manual execution for a Team when they run in the same transaction scope. They do not provide a durable queue or Team claim.

### 4.5 Cache behavior

Successful complete and empty snapshots invalidate the Squad Redis key after commit in `app/api/admin_player_sync.py:67-83`.

Redis read behavior is cache-first, PostgreSQL fallback in `app/services/team_service.py:189-251`.

## 5. Provider Request and Credit Analysis

### 5.1 HTTP behavior

The central HTTP client:

- Uses `GET`.
- Uses a 30-second default timeout.
- Performs `retries + 1` attempts, with default `retries=2`; the default is therefore up to 3 physical attempts.
- Retries transport, timeout, HTTP, 429, and other exceptions in `FootballAPIClient.request()` without backoff.
- Exposes Prometheus `fover_provider_requests_total`, `fover_provider_request_duration_seconds`, and `fover_provider_retries_total`.
- Source: `app/services/base/football_client.py:145-181` and `app/monitoring.py:117-132`.
- It does not expose a response quota or remaining-credit counter to the Squad collector.
- `collect_team_squad()` treats `None` and all retry-exhausted responses as failed snapshots.

The metadata client can expose `Retry-After`, but Squad collection uses `get()`, not `get_with_metadata()`. Therefore HTTP 429 metadata is not used by current Squad collection.

### 5.2 Request scenarios

Baseline assumptions:

- Successful snapshot: one HTTP page.
- Paginated snapshot: `1 + (paging.total - 1)` HTTP requests.
- Retry: up to three attempts per page in `FootballAPIClient.request()`.

| Scenario | Teams | Provider Requests - Baseline |
|---|---:|---:|
| One batch | 50 | 50 |
| One day | 300 | 300 |
| Seven days | 2,000 | 2,000 |
| Seven days | 133 eligible | 931 |
| 133 eligible, one pass, worst 3 attempts per page | 133 | 399 if 1 page and every page fails or retries; 399 is a best-known retry ceiling for the one-page assumption |

The 399 number is not a stable runtime measurement. It is the arithmetic maximum for a one-page snapshot and three attempts per page. Real failure patterns may stop before the third attempt or succeed on an earlier attempt.

For unknown pagination:

`Provider requests = sum over each Team of (paging.total page count × attempts used per page)`.

### 5.3 Credit and plan gap

No API-Football plan name, daily quota, monthly quota, credit conversion, or request-credit formula exists in:

- `app/core/config.py`
- `.env.example`
- repository source
- existing audit documents

Therefore:

- Provider HTTP request count is verified from source.
- API-Football credit consumption is **unverified**.
- No evidence supports assuming one HTTP request equals one paid credit.
- Plan sufficiency cannot be approved until an official plan/quota value is supplied.

## 6. Seven-Day Refresh Capacity Calculations

Required daily throughput:

`CEILING(133 eligible Teams / 7 days) = CEILING(19.0) = 19 Teams/day`.

Required batch count:

`CEILING(19 required Teams / 50 Team batch) = CEILING(0.38) = 1 batch/day`.

Weekly capacity:

`19 × 7 = 133 Teams/week`.

This is exactly the eligible set for each complete seven-day pass.

### 6.1 Scenario table

| Daily Teams | Batch Size | Daily Batches | Weekly Capacity |
|---:|---:|---:|---:|
| 50 | 50 | 1 | 350 |
| 100 | 50 | 2 | 700 |
| 150 | 50 | 3 | 1,050 |
| 200 | 50 | 4 | 1,400 |
| 250 | 50 | 5 | 1,750 |
| 300 | 50 | 6 | 2,100 |

### 6.2 Actual result

- `300 Teams/day` is sufficient but unnecessarily large.
- `19 Teams/day` is sufficient for seven-day refresh.
- One 50-Team batch/day is sufficient.
- Seven-day baseline provider requests: `133 Teams × 1 request = 133 requests/day/pass × 7 = 931`.
- Seven-day feasibility is source-code feasible for the eligible set, but final Provider-plan feasibility is unresolved.

## 7. Scheduler and Worker Capacity

The existing `fover_worker` owns `AsyncIOScheduler` and registers jobs in `app/services/scheduler.py:528-632`.

Existing controls include:

- `max_instances=1`
- limited `coalesce=True` and `misfire_grace_time=900` usage
- PostgreSQL advisory locks for selected jobs
- Scheduler metrics and event handlers

The Worker architecture can support one Squad batch per day without a new Worker or scheduler.

### 7.1 Execution patterns

| Pattern | Risk | Verdict |
|---|---|---|
| A. Six scheduled batches distributed across the day | Unnecessary for 133 eligible Teams; more scheduler overlap and failure points | Reject |
| B. One scheduler execution that processes six sequential batches | Excess work and unnecessary Provider budget use | Reject |
| C. One recurring execution that processes up to 50 due Teams | Simplest; naturally satisfies 19/day and uses existing scheduler/lock primitives | Recommend |

For 133 Teams and a 7-day cycle, Pattern C should continue selecting due Teams in one batch with a maximum of 50. If state or scheduling fields are added, due selection should include never-synced/stale/retry-due categories fairly.

No Scheduler job or Worker configuration was modified.

## 8. Batch Size Evaluation

A batch of 50 Teams is operationally safe only as a selection limit; the system is not required to fill the batch because only 19 Teams/day are due if the eligible set is evenly refreshed.

The proposed 50 is not source-code unsafe because `PlayerSyncService.sync_team_squad()` performs an isolated snapshot and a nested transaction per Team. A failure for one Team records outcome state and returns, rather than automatically preventing other Team calls. However, the orchestration batch that would catch and isolate Team failures does not yet exist.

Known batch risks:

- Team failures do not stop a manually called batch because no automatic batch implementation exists.
- A Player advisory lock acquisition is blocking for membership reconciliation.
- Team and Player locks can create contention with manual sync and other jobs.
- Redis invalidation occurs only after successful complete/empty commit.
- Database transaction boundaries and nested savepoints provide rollback isolation for snapshot processing.

No reliable runtime batch duration exists in logs or tests. Therefore no numerical batch duration is claimed.

Estimation formula:

`estimated_batch_seconds = batch_size × average HTTP_duration + estimated_database_and_lock_time`.

Required runtime metrics:

- `/players/squads` duration and timeout
- successful and failed requests per page
- retry counts
- 429 responses
- batch start/end duration
- per-Team duration
- PostgreSQL lock wait time
- Redis invalidation duration

## 9. Team Selection and Fairness

The current state model supports:

- Never-synced: no `team_squad_sync_state` row.
- Stale: `successful_generation > 0`, `last_complete_at` older than seven days.
- Retry due: no retry timestamp exists, but `last_attempt_outcome` can classify failure.

Missing selection fields:

- No `next_retry_at`
- No retry count
- No owner
- No lease expiry
- No claim token
- No stable auto-sync priority or queue

Selection therefore cannot be safely implemented durably until a future design supplies necessary retry/lease fields or an equivalent PostgreSQL mechanism.

A fair future approach should:

1. Select never-synced Teams first.
2. Select stale successful snapshots second.
3. Select retry-due Teams only when they are within their backoff window.
4. Use stable ordering by `team_id`.
5. Atomically claim with a short lease.
6. Recover expired leases.
7. Prevent repeated claim by the same Worker using token/owner checks.
8. Use quotas or interleaving to prevent retry backlog starvation.

No such orchestrator currently exists.

## 10. GET and Manual Sync Interaction

### Existing read endpoints

- `GET /api/teams/{team_id}/squad` — `app/api/teams.py:28-35`
- `GET /api/v2/teams/{team_id}/squad` — `app/api/v2/player_contracts.py:61-78`

Both read through `FootballService.get_team_squad()` and `TeamService.get_cached_team_squad()`.

Read behavior:

1. Redis cache first.
2. PostgreSQL Squad state and current membership on cache miss.
3. No Provider request.
4. No automatic synchronization trigger.

`GET /api/teams/{team_id}/squad` therefore matches the intended read architecture.

### Manual endpoint

`POST /api/admin/players/squad-photos/sync/{team_id}`:

- Requires an active admin.
- Acquires `fover:sync:player_squad_photo:{team_id}`.
- Calls `PlayerSyncService.sync_team_squad()`.
- Commits success.
- Invalidates the Squad Redis key after a complete or empty snapshot.

Source: `app/api/admin_player_sync.py:54-164`.

No existing endpoint changes Player Master or membership independently outside the sync service.

## 11. Operational Risk Assessment

| Risk | Classification | Evidence |
|---|---|---|
| Provider request budget exhaustion | **Critical** until plan/quota is verified | No budget or credit formula exists in source |
| Excessive daily batch load | **Low** for 133 Teams at 19/day; high if 300/day is incorrectly adopted | Actual eligible count is 133 |
| Batch overlap | **Medium** | APScheduler existing overlap protection is per existing job, no Squad job exists |
| Duplicate synchronization | **Medium** | Existing Team lock works manually, but no durable claim/orchestrator exists |
| Worker restart during batch | **Critical** currently unresolved | No Team claims, leases, or recovery fields exist |
| Provider HTTP 429 | **High** | HTTP client retries 429 with no 429 metadata/backoff in Squad path |
| Provider timeout | **High** | 30-second timeout and up to 3 attempts, but no runtime duration evidence |
| Partial Squad snapshot | **Low** | Partial snapshots are excluded and preserve successful state |
| Identity conflicts | **Medium** | Existing savepoint and Player lock handling isolates identity conflicts |
| Redis failure | **Low** | Read path falls back to PostgreSQL; invalidation failure is logged |
| Database transaction failure | **Medium** | Nested transaction/savepoint and Team state repository isolate complete snapshot changes |
| Retry backlog growth | **Critical** if retry fields and quotas are omitted | No retry scheduling or durable claim exists |
| Never-synced starvation | **Medium** until future selection is implemented | 131 Teams never-synced but no priority implementation exists |
| Stale Team starvation | **Low** at present because stale count is 0 | No stale data currently observed |
| Failure to meet seven-day target | **Medium** until scheduler and budget are approved | Source core exists, orchestration and plan budget do not |

## 12. Recommended Capacity Configuration

```yaml
eligible_teams: 133
refresh_cycle_days: 7
required_daily_throughput: 19
batch_size_limit: 50
recommended_daily_batches: 1
recommended_weekly_capacity: 133
```

Scheduling recommendation:

- Use one recurring daily job in the existing `fover_worker`.
- Process at most 50 due Teams per execution.
- Distribute across a single execution, not six separate executions.
- Reuse `PlayerProvider.collect_team_squad()`, `PlayerSyncService.sync_team_squad()`, existing locks, and PostgreSQL state.
- Do not process 300 Teams/day.

The recommended configuration is sufficient for the verified 133-Team set under a one-page baseline. It is not final Provider-budget approval.

## 13. Minimum Missing Capabilities for a Future Implementation

The existing core is reusable. The minimum missing orchestration capabilities are:

1. Eligible/due Team selection.
2. Atomic claim and lease fields or a durable PostgreSQL work table.
3. Retry scheduling and retry count.
4. Fair never-synced/stale/retry priority.
5. Expired claim recovery.
6. Batch Team failure isolation.
7. Scheduler global/Worker duplicate protection.
8. Batch and per-Team metrics for runtime throughput.
9. 429-aware retry/backoff and budget awareness.

No migration or source change is recommended in this audit.

## 14. Unresolved Questions

1. What is the account's API-Football plan and exact quota?
2. Is one HTTP request equal to one plan credit for this endpoint?
3. What is the actual `paging.total` for `/players/squads` across the eligible Teams?
4. What are actual HTTP 429, timeout, retry, and duration distributions?
5. Are Teams outside `allowed_leagues` or exact current League/season relationships intentionally ineligible?
6. Is the absence of an active/supported field acceptable, or does the schema need to gain one?
7. What retry interval is operationally acceptable for 429 and transport failures?
8. What batch execution window should the existing Worker reserve?

## 15. Final Verdict

**Final verdict:** `AUDIT COMPLETE WITH EVIDENCE GAPS`

The verified database and source-code evidence establishes that the system has **133 eligible Teams**, not approximately 2,000. It has sufficient source-level components for one Team and for complete snapshot processing, but it lacks a durable automatic scheduler/orchestration layer.

The seven-day target is feasible at **19 Teams/day** or **1 batch/day** of up to 50 Teams. The Provider-plan and pagination budget remain approval blockers.

## 16. Final Verification

- Report path: `docs/PLAYER_SQUAD_AUTO_SYNC_PHASE_A_ELIGIBILITY_CAPACITY_AUDIT.md`
- SQL: read-only transactions only
- Provider API calls: none
- Application source modifications: none
- Database migrations: none
- Database record changes: none
- Redis changes: none
- Scheduler or Worker configuration changes: none
- Containers/services restarted: none
- Pre-existing Git changes: preserved
