# PLAYER SQUAD AUTO SYNC - PHASE B FINAL TECHNICAL DESIGN

**Status:** `PHASE B DESIGN COMPLETE - AWAITING USER APPROVAL`

**Design date:** 2026-12-02

**Implementation status:** Design-only. No implementation, migration, database change, Provider request, Redis change, scheduler change, or runtime change has been performed.

## 1. Executive Summary

This design adds a durable, quota-aware Squad Auto Sync orchestrator to the existing `fover_worker` while reusing the established Squad synchronization core:

- `app/providers/player_provider.py`
- `app/services/player_sync_service.py`
- `app/services/player_team_membership_service.py`
- `app/repositories/team_squad_sync_state_repository.py`
- `app/models/team_squad_sync_state.py`
- `app/services/resource_lock.py`
- `app/services/base/football_client.py`
- `app/services/team_service.py`
- existing PostgreSQL advisory-lock conventions

The design does not introduce a second synchronization engine or replace Player Transfer Handling.

The final recommendation is:

1. Dynamically count currently eligible Teams from PostgreSQL on every scheduling cycle.
2. Calculate a refresh target from a configurable refresh cycle.
3. Cap execution by a configurable batch size.
4. Respect a configurable Provider budget with a mandatory reserve for existing jobs.
5. Persist retry and lease state in `team_squad_sync_state`.
6. Run one recurring batch job in the existing APScheduler-owned Worker.
7. Use a PostgreSQL session advisory lock for global Worker duplicate prevention.
8. Keep the existing transaction-scoped Team and Player advisory locks.
9. Keep GET read-only and Redis cache-first/PostgreSQL-fallback.
10. Preserve existing Admin Manual Sync and Phase 1 transfer behavior.

### Most important verified findings

- PostgreSQL currently contains 133 Teams in the Phase A local database evidence.
- 133 are allowed/current-context Teams with valid positive `api-football` Provider IDs.
- 131 currently have no Squad Sync State.
- 2 have successful complete snapshots.
- The Team model has no active/status/supported field.
- `collect_team_squad()` may make multiple HTTP requests for paginated snapshots.
- The central HTTP client defaults to 30-second timeouts and two retries, giving up to three attempts per HTTP page.
- The HTTP client increments Provider request and retry metrics, but it does not expose API-Football plan quota or remaining credit.
- `team_squad_sync_state` has no retry, lease, owner, claim, or running-state fields.
- The existing Provider core and membership core support complete/empty/partial/failed outcomes correctly.
- The old Phase 2.2 design proposed a fixed five-Team batch, but Phase B supersedes that proposal: batch size must be configurable and dynamically bounded by quota.

## 2. Current Architecture Audit

### 2.1 Existing Worker and Scheduler

The dedicated Worker is `worker.py:1-43`. It starts dependency metrics and APScheduler, waits for a shutdown signal, and stops the scheduler.

The `scheduler_service.py:1-18` module delegates to `LiveUpdateScheduler`.

`app/services/scheduler.py:528-632` registers existing jobs with `IntervalTrigger` or `CronTrigger` and uses `max_instances=1` for each job.

`app/services/scheduler.py:1741-1829` implements session-level PostgreSQL advisory locks for several scheduled jobs. This pattern is reusable for a Squad global lock.

The existing `max_instances=1` setting only protects one Scheduler instance. It is not cross-process protection. PostgreSQL advisory locking is still required for multiple Worker processes.

### 2.2 Existing Squad core

`app/providers/player_provider.py:20-178`:

- Calls `GET /players/squads`.
- Sends `{"team": provider_team_id}` for the first page.
- Sends `{"team": provider_team_id, "page": page}` for later pages.
- Sequentially validates pagination and Team identity.
- Validates Player IDs and names.
- Returns complete, empty, partial, failed, or identity-error outcomes.
- Returns the physical HTTP page count under `pagination.requests`.

`app/services/player_sync_service.py:519-760`:

- Resolves the local Team.
- Requires `provider == "api-football"` and positive numeric `provider_id`.
- Calls the Provider core.
- Uses a nested transaction for Player and membership reconciliation.
- Advances the successful generation only for complete or empty snapshots.
- Records attempt state for failed, partial, and identity outcomes.

`app/services/player_team_membership_service.py:491-675` reconciles complete snapshots, acquires Player locks, preserves transfer evidence, and closes missing current memberships according to existing Phase 1 rules.

`app/models/team_squad_sync_state.py:7-37` is the current durable generation and latest-attempt state.

`app/repositories/team_squad_sync_state_repository.py:10-75` provides row creation with `get_or_create_for_update()`, attempt recording, and successful-generation advancement.

### 2.3 Existing HTTP client

`app/services/base/football_client.py:145-181`:

- Uses `GET`.
- Uses 30-second timeout by default.
- Uses three attempts per HTTP page by default.
- Does not wait or back off between attempts.
- Has separate success, rate-limit, HTTP-error, timeout, provider-error, and retry metrics.
- Returns `None` after normal retry exhaustion.

`app/services/base/football_client.py:236-259` also has metadata support for HTTP status and `Retry-After`, but `PlayerProvider.collect_team_squad()` uses `FootballAPIClient.get()`, not `get_with_metadata()`. Therefore, the current Squad path cannot reliably classify 429 or read `Retry-After`.

### 2.4 Existing read and manual-sync behavior

`app/services/team_service.py:189-251` reads Redis first and PostgreSQL second.

`app/api/teams.py:28-35` exposes `GET /api/teams/{team_id}/squad`.

`app/api/v2/player_contracts.py:61-78` exposes the V2 read endpoint.

`app/api/admin_player_sync.py:54-164` exposes manual sync and uses the existing Team resource lock.

Manual sync commits before Redis invalidation. Only complete or empty success invalidates cache.

## 3. Verified Phase A Findings

The following findings come from the Phase A report and were independently verified against source or local database evidence:

| Finding | Evidence |
|---|---|
| 133 PostgreSQL Teams | Phase A read-only database audit |
| 133 allowed/current-context Teams | Allowed League + exact League Season season match |
| 133 valid Provider Team IDs | Positive numeric `api-football` Provider IDs |
| 131 never-synchronized Teams | No `team_squad_sync_state` row |
| 2 successfully synchronized Teams | Successful complete state for Teams 181 and 196 |
| 0 stale complete snapshots under 7 days | `last_complete_at` not older than 7 days |
| 0 failed/partial identity-error states | No unresolved outcomes observed |
| No Team active/status field | `app/models/team.py:7-30` |

Phase A's 931 HTTP-request weekly number is a one-page baseline:

```text
133 eligible Teams x 1 HTTP page per Team x 7-day pass = 931 requests
```

It is not verified Provider runtime usage. The actual number requires pagination metadata and retry outcomes.

## 4. Evidence Gaps

The design distinguishes evidence categories as follows.

### Verified

- Eligibility relationships
- Team and League models
- Provider endpoint and parameters
- Sequential pagination implementation
- Snapshot outcome rules
- Three-attempt default behavior
- Existing metrics
- Existing state fields
- Existing locks
- Existing read and manual-sync architecture

### Not verified

- API-Football daily or monthly quota
- Credit-to-request conversion
- Remaining Provider budget
- Real pagination distribution
- Real 429 frequency
- Real 429 retry behavior
- Average HTTP duration
- Available quota shared by other jobs

### Must be supplied before production activation

- `provider_daily_request_budget`
- `provider_reservation_requests`
- `provider_shared_quota_enabled`
- `provider_request_credit_multiplier` or definitive credit conversion
- `provider_429_max_deferral`
- `provider_refresh_cycle_days`
- `batch_size`

If no plan quota is available, Squad Auto Sync must remain disabled or operate in a dry-run/posture mode.

## 5. Final Design Principles

1. PostgreSQL is the source of truth.
2. Redis is cache only.
3. Eligibility is dynamically recalculated.
4. Refresh cycles are configured, not hard-coded.
5. Batch size is configured, not treated as population size.
6. Team requests do not make unlimited quota assumptions.
7. Existing jobs receive a protected Provider reserve.
8. No failed Team can block healthy Teams.
9. No incomplete snapshot advances state or membership.
10. Every automatic claim is durable and lease-protected.
11. Manual and automatic sync share one existing Team lock.
12. Worker restarts recover stale claims.
13. Multiple Workers are coordinated by PostgreSQL advisory locks.
14. Capacity shortfall is exposed and does not silently claim success.

## 6. Dynamic Eligibility Model

### 6.1 Eligible definition

A Team is eligible if all verified rules are true:

1. `Team.provider == "api-football"`.
2. `Team.provider_id` is a positive numeric string.
3. `Team.current_league_id` exists in `allowed_leagues`.
4. The League exists and has `provider = "api-football"` and a non-null provider ID.
5. A matching current League Season exists:
   - `league_seasons.league_id = teams.current_league_id`
   - `league_seasons.season = teams.current_season`
   - `league_seasons.current IS TRUE`
6. No verified active/supported field currently exists.

Until an existing active/supported field is found or approved, the Team availability policy remains unresolved. The design must not invent `is_active = true`.

### 6.2 Dynamic eligibility SQL shape

```sql
SELECT t.team_id
FROM teams t
JOIN allowed_leagues al
  ON al.league_id = t.current_league_id
JOIN leagues l
  ON l.league_id = t.current_league_id
JOIN league_seasons ls
  ON ls.league_id = t.current_league_id
 AND ls.season = t.current_season
 AND ls.current IS TRUE
WHERE t.provider = 'api-football'
  AND t.provider_id IS NOT NULL
  AND btrim(t.provider_id) <> ''
  AND t.provider_id ~ '^[1-9][0-9]*$'
  AND l.provider = 'api-football'
  AND l.provider_id IS NOT NULL;
```

The service should execute this through a repository, not through raw SQL in the Scheduler.

### 6.3 Team states

| State | Definition | Scheduling behavior |
|---|---|---|
| Eligible | Passes scope, identity, and League Season rules | Can enter the scheduler |
| Ineligible | Leaves allowed League/season or has invalid Provider ID | Removed safely; no Provider call |
| Never synchronized | No state row or `successful_generation = 0` | Highest initial priority |
| Fresh | Complete snapshot is within configured freshness window | Not selected |
| Due | Complete snapshot age equals or exceeds freshness window | High priority |
| Overdue | Due age has passed by additional time | Highest selection priority |
| Failed | Last attempt failed transport/provider/database validation | Retry waiting if retryable |
| Partial | Snapshot had incomplete pagination or malformed response | Retry waiting |
| Retry Pending | `next_retry_at <= now()` | Eligible in retry category |
| Running | Valid unexpired lease exists | Excluded |
| Permanent failure | Retry count reached maximum or identity/validation failure is classified non-retryable | Excluded until manual intervention or explicit policy reset |

No Team must be inferred fresh solely from `last_attempted_at`. Freshness is based on `last_complete_at`, because an attempt may fail.

### 6.4 Priority and fairness

Selection priority:

1. Overdue Teams.
2. Never-synchronized Teams.
3. Due Teams.
4. Retry-due Teams.
5. Fresh oldest-complete Teams only if a quota surplus exists.

Do not treat `last_attempted_at` as successful completion.

Within each category:

```text
order by overdue_seconds desc,
         never_synced desc,
         last_complete_at asc NULLS FIRST,
         retry_count asc,
         team_id asc
```

Retry work must not consume more than 20% of a batch by default, with the percentage configurable. The remaining slots are reserved for overdue/never-synced/due work.

Stable `team_id` ordering prevents accidental reshuffling and allows deterministic replay.

### 6.5 Newly eligible and ineligible Teams

New eligible Teams appear because the eligibility query is executed at job start. A new Team with no state row is never-synchronized and enters the highest initial category.

Teams removed from allowed Leagues or current seasons leave the query naturally. Their existing membership and successful state are not deleted. The Auto Sync service will skip them. A separate manual/ineligible cleanup must not mutate transfer evidence or current membership.

## 7. Dynamic Capacity Calculation

### 7.1 Team workload

For refresh cycle `C` days:

```text
eligible_team_count = COUNT eligible Teams
required_daily_team_throughput =
    CEILING(eligible_team_count / C)
```

The configured cycle must be positive.

The effective batch:

```text
daily_target_remaining =
    required_daily_team_throughput -
    successful_complete_or_empty_today

batch_size_effective =
    MIN(
        configured_batch_limit,
        daily_target_remaining,
        due_candidate_count,
        provider_budget_remaining_request_limit
    )
```

Never count a retry attempt as successful refresh.

### 7.2 Scheduling frequency

A single recurring job can run every e.g. 60 minutes or once per work window. The job must calculate due work and remaining daily target each run.

This design does not require six scheduled APScheduler jobs:

- one job executes one database-claimed batch;
- running at each interval distributes work and naturally resumes partial backlog;
- each run is protected by global and per-Team locks.

The batch schedule should be configurable. A proposed default is one job every hour, subject to budget and production approval.

### 7.3 Provider workload

Actual requests per Team:

```text
baseline_requests =
    sum(pagination.requests for a successful or failed snapshot)

estimated_requests =
    sum over selected teams (
        estimated_pages(team) *
        average_attempt_count
    )
```

`PlayerProvider.collect_team_squad()` already reports page count in `pagination.requests` for each snapshot. `PlayerSyncService.sync_team_squad()` should propagate this value to the orchestration metrics and state repository.

Where runtime history is unavailable:

- `estimated_pages = 1`
- `expected_attempt_count = 1`
- retry overhead remains explicitly marked hypothetical.

No Provider request cost or credit conversion is assumed.

### 7.4 Capacity shortfall

The Worker must expose:

```text
theoretical_daily_team_need
effective_daily_team_capacity_by_quota
quota_shortfall
completion_shortfall_days
refresh_cycle_achievable
```

If quota is insufficient:

```text
achievable_cycle_days =
    CEILING(
        eligible_team_count /
        floor(provider_team_capacity_per_day)
    )
```

This must be reported as metrics and logs. The system must not claim the configured refresh cycle is achievable.

## 8. Provider Quota & Request Budget

### 8.1 Required configurable interface

Recommended settings:

| Setting | Purpose |
|---|---|
| `SQUAD_AUTO_SYNC_ENABLED` | Explicit production activation gate |
| `SQUAD_AUTO_SYNC_REFRESH_DAYS` | Configured refresh cycle |
| `SQUAD_AUTO_SYNC_BATCH_SIZE` | Maximum Teams per batch |
| `SQUAD_AUTO_SYNC_INTERVAL_SECONDS` | Scheduler interval |
| `SQUAD_AUTO_SYNC_DAILY_REQUEST_BUDGET` | Quota available to all jobs, if known |
| `SQUAD_AUTO_SYNC_REQUEST_RESERVE` | Requests reserved for critical jobs |
| `SQUAD_AUTO_SYNC_DAILY_TEAM_REQUEST_CEILING` | Optional hard safety ceiling |
| `SQUAD_AUTO_SYNC_REQUEST_COST_MULTIPLIER` | Credit conversion, only when verified |
| `SQUAD_AUTO_SYNC_LEASE_SECONDS` | Running claim expiry |
| `SQUAD_AUTO_SYNC_MAX_RETRIES` | Maximum retry attempts |

No default quota will be invented. A missing quota is a hard blocker for production activation.

### 8.2 Shared-backend budget reserve

The design must reserve quota for:

- live matches
- fixtures
- odds
- lineups
- events
- H2H
- standings
- injuries
- manual operations

The simplest safe implementation is a PostgreSQL or configuration-based daily token ledger shared across the Worker. The Squad service consumes only the remaining Squad allocation.

Redis must not be the quota ledger because Redis failure must not grant or lose durable budget.

### 8.3 429 behavior

Current `collect_team_squad()` uses `get()`, so HTTP 429 is converted to retry attempts and ultimately `None`; it does not receive `Retry-After`.

The future implementation should:

1. Use `get_with_metadata()` or equivalent status metadata.
2. Recognize 429 as retryable.
3. Read `Retry-After` when provided.
4. Apply a bounded server delay or exponential backoff.
5. Stop the current batch rather than continue when 429 indicates budget exhaustion.
6. Mark remaining Teams retry waiting.
7. Prevent ordinary retries until `next_retry_at`.

No existing HTTP credit conversion will be assumed.

### 8.4 Budget states

| State | Behavior |
|---|---|
| Budget sufficient | Continue batches and refresh target |
| Budget low | Reduce batch size, prioritize overdue/never-synced work |
| Budget exhausted | Pause Squad Auto Sync until budget window resets |
| Pagination increases cost | Recalculate per-team average and reduce capacity |
| Provider unavailable | Apply backoff and do not consume unlimited retries |
| 429 | Stop current batch, set cooldown, preserve existing state |

## 9. Batch Processing Design

### 9.1 Batch selection

The job:

1. Recovers stale claims.
2. Locks the global job.
3. Counts eligible Teams.
4. Calculates remaining daily target.
5. Calculates remaining quota.
6. Selects due and retry candidates.
7. Applies category fairness.
8. Atomically claims Teams.
9. Processes only claimed Teams.
10. Records batch outcome.
11. Releases the global lock.

The maximum batch size is configurable. A batch size of 50 is a proposal only, not a population or daily target.

### 9.2 Atomic claim

The state table should use a row-level claim with `SELECT ... FOR UPDATE` or PostgreSQL `UPDATE ... WHERE` CAS.

The claim must set:

- `sync_status = RUNNING`
- `lease_owner`
- `lease_expires_at`
- `claim_token`

The claim token is required for safe completion: a late Worker must not complete or advance state after a lease expires.

### 9.3 Processing

For each claimed Team:

1. Acquire the existing transaction-scoped Team lock `fover:sync:player_squad_photo:{team_id}`.
2. Confirm the database claim token is still owned.
3. Invoke `PlayerSyncService.sync_team_squad()`.
4. Commit successful or state-recorded outcome.
5. Invalidate Redis only after commit and only for complete/empty success.
6. Finish the claim with next retry or next stale date.
7. Continue to the next Team after an isolated failure.

The existing Team lock prevents concurrent manual sync and auto sync for the same Team.

### 9.4 Partial batch and Worker restart

After Worker restart:

- all stale or expired claims are reset to `PENDING_RETRY` or `PENDING`;
- overdue and never-synced Teams remain selectable;
- committed successful snapshots advance state normally;
- uncommitted transactions rollback;
- Redis invalidation occurs only after commit;
- no batch is marked complete unless all claimed Teams are resolved or lease recovery is scheduled.

Partially processed batches resume through PostgreSQL eligibility and fairness queries.

### 9.5 Batch concurrency

The recommended concurrency is:

- one global batch per Worker process;
- cross-Worker global PostgreSQL lock;
- sequential Team processing inside a batch;
- no concurrent Team processing in the first implementation.

Sequential processing is simpler and minimizes Player lock contention and Provider burst load.

## 10. Worker Scheduler Integration

### 10.1 Existing integration

The implementation should:

- add one Job ID to `LiveUpdateScheduler.start()`;
- register an interval trigger;
- set `max_instances=1`;
- acquire a session advisory lock using or generalizing `LiveUpdateScheduler._acquire_advisory_lock()`;
- keep all work in `SquadAutoSyncService`;
- keep Provider calls out of the API process.

A fixed lock key should represent the Squad global job, e.g. `SQUAD_AUTO_SYNC_GLOBAL_LOCK_KEY`.

The global lock must pin a PostgreSQL connection for the job lifetime. On connection loss or Worker shutdown, PostgreSQL releases it.

### 10.2 Multiple Workers

`max_instances=1` remains a local Scheduler guarantee only.

Global duplication protection requires a PostgreSQL advisory lock. This lock must be acquired before claim/query operations.

If lock acquisition fails:

- the job logs a skip;
- it does not claim or process Teams;
- no Redis or database synchronization mutation occurs.

### 10.3 Job frequency

The suggested first implementation interval is configurable and low-frequency, such as hourly. It must not be derived from live match activity.

The first implementation should avoid distributed batching or adding a queue framework.

## 11. Retry & Recovery Design

### 11.1 Failure classification

| Category | Retryable | Policy |
|---|---|---|
| Timeout | Yes | Exponential backoff |
| Transport exception | Yes | Exponential backoff |
| HTTP 429 | Yes, budget/cooldown | Read Retry-After if available; stop batch |
| HTTP 5xx | Yes | Exponential backoff |
| Invalid pagination | Yes for a limited period | Retry when Provider response may change |
| Missing response or payload | Yes | Limited retry |
| Partial response | Yes | Limited retry |
| Invalid Team identity | No | Permanent identity failure |
| Invalid or duplicate Player identity | No | Identity review |
| Database transaction failure | Yes | Retry claim after rollback |
| Redis invalidation failure | Not Provider retry | Database snapshot is successful; cache retry can be independent |
| Worker shutdown | Yes | Lease recovery |

### 11.2 Backoff

A proposed exponential policy:

```text
retry_delay = MIN(base_delay * 2^(retry_count - 1), max_delay)
```

Suggested initial values, subject to approval:

- base: 15 minutes
- maximum: 24 hours
- maximum retries: 5

These values are design recommendations, not code constants.

No failure should consume endless retries. Permanent failure should remain visible and avoid repeated Provider calls.

### 11.3 Stale RUNNING recovery

At job start:

```sql
UPDATE team_squad_sync_state
SET sync_status = 'PENDING_RETRY',
    lease_owner = NULL,
    lease_expires_at = NULL,
    next_retry_at = now() + recovery_delay
WHERE sync_status = 'RUNNING'
  AND lease_expires_at <= now();
```

The operation should increment or reset retry count according to explicit policy.

No stale claim should allow the expired Worker to finish state changes after the SQL lease update.

### 11.4 Database failure

For `sync_team_squad()`:

- transaction failure rolls back snapshot/membership/state changes;
- the Team claim records retry waiting;
- no cache invalidation occurs;
- a later retry may invoke Provider work again only after backoff.

A successful database commit and failed Redis invalidation is not a Provider failure. The database snapshot is complete and Redis will recover or expire.

## 12. Database & State Lifecycle

### 12.1 Required schema change

The current state table is missing clear technical requirements for auto sync. The least disruptive change is to extend `team_squad_sync_state` rather than introduce a second table.

Recommended fields:

| Field | Type | Purpose |
|---|---|---|
| `sync_status` | varchar | PENDING, RUNNING, RETRY_WAITING, PERMANENT_FAILURE |
| `next_retry_at` | timestamptz nullable | Retry eligibility |
| `retry_count` | integer default 0 | Bounded retry |
| `lease_owner` | varchar nullable | Worker identity |
| `lease_expires_at` | timestamptz nullable | Stale claim recovery |
| `claim_token` | uuid nullable | CAS completion validation |
| `last_error_category` | varchar nullable | timeout, 429, 5xx, partial, identity, database |
| `last_provider_requests` | integer nullable | Actual page count or HTTP attempts |

Keep existing:

- `successful_generation`
- `last_attempted_at`
- `last_attempt_outcome`
- `last_complete_at`
- `last_complete_player_count`
- `last_error_code`
- `updated_at`

### 12.2 Constraints

Recommended status constraint:

```sql
CHECK (
    sync_status IN (
        'PENDING',
        'RUNNING',
        'RETRY_WAITING',
        'PERMANENT_FAILURE'
    )
)
```

Recommended nonnegative constraints:

```sql
retry_count >= 0
last_provider_requests >= 0
```

Running state should require both `lease_owner` and `lease_expires_at`. This can be enforced by application transaction logic or a migration constraint if complexity is low.

### 12.3 Required indexes

Add:

```sql
CREATE INDEX ix_team_squad_sync_state_next_retry
ON team_squad_sync_state (next_retry_at);

CREATE INDEX ix_team_squad_sync_state_status_lease
ON team_squad_sync_state (sync_status, lease_expires_at);

CREATE INDEX ix_team_squad_sync_state_last_complete
ON team_squad_sync_state (last_complete_at);
```

Never-synchronized Teams are not represented in the state table. Their selection uses a `LEFT JOIN` and `team_id`, so no extra index is needed for a missing row; application monitoring should count that category.

### 12.4 Unique key

`team_id` remains the primary key. No new duplicate work row is necessary.

This is a clear migration requirement because the existing table cannot represent retry or cross-Worker claims.

### 12.5 State transitions

```mermaid
stateDiagram-v2
  [*] --> PENDING: eligible Team with no state
  PENDING --> RUNNING: atomic claim
  RUNNING --> PENDING: complete snapshot and no retry needed
  RUNNING --> RETRY_WAITING: retryable failure
  RUNNING --> PERMANENT_FAILURE: non-retryable failure
  RETRY_WAITING --> PENDING: retry_due
  RUNNING --> PENDING: stale lease recovery
  PERMANENT_FAILURE --> PENDING: explicit operator reset
```

Pending is a scheduling state, while `never_synchronized` remains an eligibility classification based on generation zero or missing state.

### 12.6 Migration risks

- Existing State rows must get `sync_status = PENDING`.
- `retry_count = 0`.
- `next_retry_at = NULL`.
- Lease fields remain NULL.
- Existing successful generations remain unchanged.
- Migration must not change memberships or Provider state.
- Migration must be verified in an isolated PostgreSQL database.

## 13. Transfer Handling Integration

Phase 1 Player Transfer Handling remains frozen.

The Auto Sync path must call `PlayerSyncService.sync_team_squad()` and must not independently upsert Players or reconcile memberships.

The existing integration:

- complete snapshot calls `PlayerTeamMembershipService.record_complete_squad()` at `app/services/player_sync_service.py:723-732`;
- membership reconciliation acquires Player locks;
- evidence expiry is performed;
- Team A omission and Team B appearance follow existing evidence rules;
- transfer evidence remains seven-day freshness-based;
- missing Team membership closure follows the existing two-generation contract;
- transfer pending memberships are excluded from closure as designed;
- current membership and evidence changes remain in the same nested transaction.

Source: `app/services/player_team_membership_service.py:491-675`.

No Auto Sync-specific transfer logic may be added.

### Integration risks

- Worker restarts during Player or membership reconciliation are mitigated by database rollback and Team lease recovery.
- A stale lease must not advance membership generation after another Worker starts the Team.
- Manual and automatic sync must share the existing Team advisory lock.
- If the Team lock is unavailable, Auto Sync must release or defer the claim rather than wait indefinitely.

## 14. GET & Manual Sync Integration

### 14.1 GET

GET remains:

```text
Redis -> if miss, PostgreSQL Squad state/current membership -> optional Redis write
```

GET must:

- not call `/players/squads`;
- not create a State row;
- not claim a Team;
- not trigger Auto Sync.

This behavior is already established in `app/services/team_service.py:189-251`.

### 14.2 Manual Sync

Manual sync remains available under:

`POST /api/admin/players/squad-photos/sync/{team_id}`

It must continue to:

- acquire `fover:sync:player_squad_photo:{team_id}`;
- invoke `PlayerSyncService.sync_team_squad()`;
- commit complete/empty state;
- invalidate Redis after commit;
- preserve existing HTTP error behavior.

Manual sync may complete a due Team outside the batch; the next selection query must observe the new `last_complete_at` and remove it from freshness work.

### 14.3 Coordination

Auto and manual sync share the existing Team lock. If the lock is unavailable:

- Manual Sync returns conflict;
- Auto Sync releases or defers the claim without advancing retry state unnecessarily.

If Manual Sync has already refreshed a Team while Auto Sync has claimed it, the stale claim token must prevent the duplicate/late Auto Sync completion unless the service revalidates Team state and freshness.

The safest operation is to recheck claim ownership and Team freshness immediately before Provider call.

## 15. Monitoring & Metrics

### 15.1 Existing metrics

Reuse:

- `fover_provider_requests_total`
- `fover_provider_request_duration_seconds`
- `fover_provider_retries_total`
- APScheduler execution metrics

Source: `app/monitoring.py:117-132`.

### 15.2 Suggested Squad gauges

- `fover_squad_eligible_teams`
- `fover_squad_never_synced_teams`
- `fover_squad_fresh_teams`
- `fover_squad_due_teams`
- `fover_squad_overdue_teams`
- `fover_squad_pending_teams`
- `fover_squad_running_teams`
- `fover_squad_retry_waiting_teams`
- `fover_squad_permanent_failure_teams`
- `fover_squad_refresh_shortfall_teams`
- `fover_squad_estimated_completion_hours`
- `fover_squad_daily_provider_requests`
- `fover_squad_provider_budget_remaining`
- `fover_squad_average_requests_per_team`
- `fover_squad_batch_success_rate`
- `fover_squad_worker_duration_seconds`
- `fover_squad_stale_claims_recovered`

### 15.3 Suggested counters

- complete snapshot success
- empty snapshot success
- partial snapshot
- failed provider snapshot
- identity error
- database failure
- 429
- stale claim recovery
- manual/auto lock conflict
- cache invalidation success/failure
- ineligible removal

### 15.4 Useful logs

Each batch should log:

- eligible count
- required daily Team target
- selected count
- batch request estimate
- remaining budget
- shortfall
- claim count
- success count
- failure categories
- stale claims recovered
- lock skips

This provides a direct operational answer to whether the system is keeping up with population growth.

## 16. Capacity Scenarios

The following calculations use only Team throughput. Provider request counts use a clearly labeled one-page baseline and do not include retry or pagination overhead.

### 16.1 133 Teams

At 7 days:

```text
daily throughput = CEILING(133 / 7) = 19
single pass = 133 pages
weekly baseline = 133 x 7 = 931
```

At a 50-Team batch limit:

```text
required batches = CEILING(19 / 50) = 1/day
```

### 16.2 500 Teams

```text
daily throughput = CEILING(500 / 7) = 72
one-pass baseline = 500
weekly baseline = 500 requests if each Team remains one page
required batches = CEILING(72 / 50) = 2/day
```

### 16.3 1,000 Teams

```text
daily throughput = CEILING(1000 / 7) = 143
one-pass baseline = 1000
weekly baseline = 1000 requests
required batches = CEILING(143 / 50) = 3/day
```

### 16.4 2,000 Teams

```text
daily throughput = CEILING(2000 / 7) = 286
one-pass baseline = 2000
weekly baseline = 2000 requests
required batches = CEILING(286 / 50) = 6/day
```

### 16.5 5,000 Teams

```text
daily throughput = CEILING(5000 / 7) = 715
one-pass baseline = 5000
weekly baseline = 5000 requests
required batches = CEILING(715 / 50) = 15/day
```

### 16.6 10,000 Teams

```text
daily throughput = CEILING(10000 / 7) = 1429
one-pass baseline = 10000
weekly baseline = 10000 requests
required batches = CEILING(1429 / 50) = 29/day
```

### 16.7 Hypothetical pagination

If every Team requires `P` pages:

```text
daily_provider_requests =
    required_daily_team_throughput * P
weekly_provider_requests =
    eligible_team_count * P
```

If the average is unknown, this must remain a hypothetical.

### 16.8 Hypothetical retries

If each page averages `A` attempts:

```text
weekly_provider_attempts =
    eligible_team_count * average_pages * average_attempts
```

No exact value is claimed until runtime metrics or Provider data are available.

### 16.9 Scenario summary

| Eligible Teams | Daily Teams | 50-Team Batches/Day | One-Page One-Pass Requests | Seven-Day Baseline |
|---:|---:|---:|---:|---:|
| 133 | 19 | 1 | 133 | 931 |
| 500 | 72 | 2 | 500 | 3,500 |
| 1,000 | 143 | 3 | 1,000 | 7,000 |
| 2,000 | 286 | 6 | 2,000 | 14,000 |
| 5,000 | 715 | 15 | 5,000 | 35,000 |
| 10,000 | 1,429 | 29 | 10,000 | 70,000 |

The scenario table does not include retries or pagination.

## 17. Architecture Diagrams

### 17.1 Component architecture

```mermaid
flowchart LR
  W[fover_worker APScheduler] --> G[Global PostgreSQL Advisory Lock]
  G --> ORCH[SquadAutoSyncService]
  ORCH --> EL[Eligibility Repository]
  EL --> PG[(PostgreSQL)]
  ORCH --> SEL[Fair Due Selection]
  SEL --> CLAIM[Atomic Lease Claims]
  CLAIM --> TL[Existing Team Advisory Lock]
  TL --> PSS[PlayerSyncService.sync_team_squad]
  PSS --> PP[PlayerProvider.collect_team_squad]
  PP --> PF[Provider /players/squads]
  PSS --> PMS[Player Team Membership Service]
  PMS --> PT[Phase 1 Transfer Evidence]
  PMS --> MR[Membership Repositories]
  MR --> PG
  PSS --> STATE[Team Squad Sync State]
  STATE --> PG
  PSS -->|commit success| RC[Redis Invalidation]
```

### 17.2 Worker scheduling flow

```mermaid
sequenceDiagram
  participant APS as APScheduler
  participant W as Worker
  participant PG as PostgreSQL
  participant S as SquadAutoSyncService
  participant P as PlayerSyncService

  APS->>W: interval job
  W->>PG: acquire global advisory lock
  alt lock unavailable
    PG-->>W: skip
  else lock acquired
    W->>S: start
    S->>PG: recover stale leases
    S->>PG: count eligible/due Teams
    S->>PG: calculate budget/capacity
    S->>PG: select and claim batch
    loop each Team
      S->>PG: acquire Team advisory lock
      S->>P: sync_team_squad
      P->>PG: nested transaction snapshot/membership/state
      P-->>S: success/failure result
      S->>PG: finish claim/retry schedule
    end
    S->>PG: release global lock
  end
```

### 17.3 Batch selection flow

```mermaid
flowchart TD
  A[Job Start] --> B[Recover Stale Claims]
  B --> C[Count Eligible and Due]
  C --> D[Calculate Daily Target]
  D --> E[Calculate Remaining Provider Budget]
  E --> F{Budget Available}
  F -->|No| Z[Pause and Report Shortfall]
  F -->|Yes| G[Classify Overdue/Never/Due/Retry]
  G --> H[Apply Fairness Quotas]
  H --> I[Stable team_id Ordering]
  I --> J[Atomic Claim]
  J --> K{Claimed Team Lock Available}
  K -->|No| L[Release Claim]
  K -->|Yes| M[Invoke Existing Sync Core]
  M --> N{Complete Snapshot}
  N -->|Yes| O[Commit then Invalidate Redis]
  N -->|No| P[Record Retry/Failure State]
```

### 17.4 Provider request flow

```mermaid
sequenceDiagram
  participant P as PlayerSyncService
  participant C as FootballAPIClient
  participant V as collect_team_squad
  participant API as API-Football

  P->>V: collect Team
  loop each page
    V->>C: GET /players/squads
    C->>API: GET
    API-->>C: payload/status
    alt retryable
      C->>C: bounded retry
    else success
      C-->>V: payload
    end
  end
  V-->>P: outcome + pagination.requests
```

### 17.5 Database transaction flow

```mermaid
flowchart TD
  A[Claim Team] --> B[Acquire Team Lock]
  B --> C[Begin Team Session/Nested Transaction]
  C --> D[Provider Snapshot]
  D --> E{Complete or Empty}
  E -->|No| F[Record Attempt and Rollback Snapshot Changes]
  E -->|Yes| G[Upsert Players]
  G --> H[Reconcile Membership and Transfer Evidence]
  H --> I[Advance Successful Generation]
  I --> J[Commit]
  J --> K[Invalidate Redis]
```

## 18. Implementation Roadmap

### Phase B-1 — Design Approval

Scope:

- approve eligibility, quota interface, retry policy, and lease fields.

Likely files:

- no source files.

Database changes:

- none.

Dependencies:

- Phase A approval.
- Provider quota evidence.

Acceptance:

- unresolved decisions resolved.
- no implementation started.

Rollback:

- not applicable.

### Phase B-2 — Schema and State Model

Scope:

- add retry/lease fields and repository methods.

Likely files:

- `app/models/team_squad_sync_state.py`
- `app/repositories/team_squad_sync_state_repository.py`
- new isolated Alembic revision
- model exports if needed

Database changes:

- extend `team_squad_sync_state`.

Dependencies:

- Phase B-1 approval.

Required tests:

- migration upgrade/downgrade
- state transitions
- stale claim recovery
- constraint validation

Rollback:

- isolated migration downgrade; no Provider call.

Production migration:

- separate explicit approval.

### Phase B-3 — Eligibility and Selection Service

Scope:

- dynamic eligible/due/overdue/retry query.
- fair category selection.
- provider budget calculation interface.

Likely files:

- new `app/services/squad_auto_sync_service.py`
- new repository or repository methods
- allowed League/team repository integration
- configuration additions

Database changes:

- indexes on existing state table.

Dependencies:

- schema and repository complete.

Required tests:

- dynamic population growth
- never-synced/due/starvation
- ineligible removal
- stable order
- batch limit
- quota shortfall

Rollback:

- disable feature flag; no membership mutation.

### Phase B-4 — Worker Integration

Scope:

- add one APScheduler job.
- global PostgreSQL advisory lock.
- batch execution.
- stale claim recovery.
- metrics/logging.

Likely files:

- `app/services/scheduler.py`
- `app/services/squad_auto_sync_service.py`
- `app/core/config.py`
- `app/monitoring.py`
- scheduler tests

Database changes:

- none beyond B-2/B-3.

Dependencies:

- eligibility and quota service complete.

Required tests:

- multiple Workers
- duplicate job skip
- restart recovery
- manual sync lock conflict
- Redis invalidation after commit

Rollback:

- remove job registration or disable feature flag.
- no migration rollback unless state schema issue.

### Phase B-5 — Provider Metadata and Retry Hardening

Scope:

- preserve HTTP status and `Retry-After`;
- bounded retry/backoff;
- 429 cooldown;
- actual attempt metrics.

Likely files:

- `app/services/base/football_client.py`
- `app/providers/player_provider.py`
- provider tests
- monitoring

Database changes:

- none.

Dependencies:

- verified retry policy.
- isolated test environment.

Required tests:

- 429
- 5xx
- timeout
- pagination
- retry exhaustion
- metadata propagation

Rollback:

- revert HTTP metadata path or disable Auto Sync.

### Phase B-6 — Runtime and Production Readiness

Scope:

- isolated database runtime verification.
- Worker integration verification.
- Grafana dashboards.
- production readiness checklist.

Dependencies:

- quota evidence
- successful isolated tests
- separate production migration approval
- separate Worker restart approval

Rollback:

- feature flag off
- stop scheduled job
- preserve database state

## 19. Test Strategy

All database tests must use an isolated PostgreSQL database and read/write fixtures only in that database.

### Dynamic eligibility

- allowed League Team included
- Team outside allowed League excluded
- current season mismatch excluded
- invalid/missing Provider ID excluded
- newly eligible Team is never-synchronized
- newly ineligible Team leaves selection

### Dynamic capacity

- 133, 500, 1,000, 2,000, 5,000, 10,000 population targets
- refresh cycle change
- target decrease/increase
- shortfall reporting
- budget cut-off

### Fair selection

- overdue Team cannot starve
- never-synchronized Team cannot starve
- retry quota is bounded
- stable `team_id` ordering
- fresh Teams remain excluded
- a claimed Team is excluded

### Batch

- batch limit is enforced
- remaining target is enforced
- batch failure does not stop remaining Teams
- partial batch resumes
- lock conflict releases claim
- repeated claim is prevented

### Provider

- one page
- multi-page
- paging total mismatch
- missing paging
- partial response
- malformed player
- invalid Team identity
- retry exhaustion
- 429 with Retry-After
- 429 without Retry-After
- 5xx
- timeout

### Worker

- multiple Worker instances
- global lock collision
- restart during batch
- stale lease recovery
- lease token CAS
- duplicate job start

### Snapshot integrity

- complete snapshot advances generation
- empty snapshot advances generation
- partial snapshot preserves membership
- failed snapshot preserves successful state
- commit failure rolls back membership/state
- Redis invalidation occurs only after commit

### Transfer integration

- existing pending evidence remains
- Team A reappearance cancels evidence
- two-generation omission remains
- missing teams are preserved for pending transfer
- atomic closure and creation
- no behavior modifications to Phase 1

### Manual Sync

- Manual Sync and Auto Sync cannot synchronize concurrently
- manual refresh makes a Team fresh
- manual cache invalidation remains post-commit
- manual lock conflict remains isolated

### Scheduler regression

- existing jobs remain registered
- no Provider or cache regression
- existing `max_instances=1` behavior remains
- global lock release on shutdown

## 20. Risks & Mitigations

| Risk | Severity | Mitigation |
|---|---|---|
| Unknown Provider quota | Critical | Hard activation gate; configurable quota; no production activation |
| 429/credit exhaustion | Critical | 429 metadata, cooldown, reserve, batch stop |
| Duplicate synchronization | High | global and per-Team locks, CAS claim token |
| Worker restart | High | durable claims and stale lease recovery |
| Retry backlog starvation | High | category fairness and retry quota |
| Never-synced starvation | High | never-synced priority with stable order |
| Pagination cost growth | High | actual per-Team `pagination.requests` and budget recomputation |
| Partial snapshot replacing membership | High | preserve existing complete-only commit rule |
| Transfer integration conflict | High | reuse existing membership service only |
| Redis failure | Medium | read fallback and post-commit invalidation best effort |
| Database failure | High | nested transaction, rollback, retry claim |
| Batch concurrency | Medium | sequential first implementation and global lock |
| Stale claim | High | lease expiry and claim token |
| Dynamic population growth | Medium | dynamic SQL count and daily target recalculation |
| Population shrinks | Medium | due set naturally shrinks; no stale cleanup mutation |
| Provider API cost credit mismatch | Critical | do not assume one request equals one credit |

## 21. Unresolved Decisions Requiring Approval

1. Default refresh cycle.
2. Default batch size.
3. API-Football daily quota.
4. Reserve percentage for existing jobs.
5. Credit conversion multiplier, if any.
6. Default retry count and backoff.
7. Running lease duration.
8. Permanent failure handling and operator reset process.
9. Team active/supported field: verify existing field or approve migration.
10. Whether 429 response metadata can be safely added to the HTTP client.
11. Scheduled interval.
12. Whether Redis invalidation retry should be independent from Auto Sync claims.

## 22. Final Recommendation

Approve a phased implementation with these initial values only as configurable defaults:

- refresh cycle: 7 days
- batch limit: 50 Teams
- processing: sequential
- scheduling: one hourly recurring job
- retry: bounded exponential backoff
- claims: PostgreSQL state plus lease/CAS
- lock: existing Team lock plus global PostgreSQL advisory lock

Do not activate the implementation until the API-Football plan quota and shared reserve are verified.

Do not implement fixed 133/19/300 values. All eligibility and capacity calculations must be dynamic.

At 133 eligible Teams, the 7-day target is approximately 19 Teams/day. At larger populations, the job must calculate and expose the required daily throughput.

The existing Squad core is sufficient for snapshot and membership integrity. The missing implementation area is durable orchestration, budget-aware selection, lease/recovery state, and multi-Worker locking.

## 23. Phase B Verification

- Target document did not previously exist.
- Existing Git changes were preserved.
- Required audit and design documents were inspected.
- Current implementation was inspected.
- Source and runtime files were not modified.
- No migration was created.
- No database records were changed.
- No Redis data was changed.
- No Provider endpoint was called.
- No synchronization was triggered.
- No scheduler or Worker configuration was changed.
- No API or Worker service was restarted.
