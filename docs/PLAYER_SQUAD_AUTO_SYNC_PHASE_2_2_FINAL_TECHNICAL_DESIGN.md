# PLAYER SQUAD AUTO SYNC - PHASE 2.2 FINAL TECHNICAL DESIGN

## 1. Executive Summary

Phase 2.2 adds automatic Squad synchronization by reusing the existing Squad Sync core. The existing Worker-owned APScheduler will run one `squad_auto_sync` job. The job will call a new `SquadAutoSyncService`, which will select a maximum of five eligible Teams and invoke `PlayerSyncService.sync_team_squad()` for each Team.

The design preserves the existing:

- `PlayerProvider.collect_team_squad()`
- complete snapshot validation
- `PlayerSyncService.sync_team_squad()`
- Player identity resolution and Player Master upsert
- `PlayerTeamMembershipService.record_complete_squad()`
- Player Team transfer evidence workflow
- PostgreSQL transaction boundaries
- Team and Player advisory locks
- Redis read cache behavior

No second synchronization engine or separate transfer system will be introduced.

The minimum persistence change is an extension of the existing `team_squad_sync_state` table with retry, lease, and claim fields. A no-migration fallback is not sufficient for durable cross-Worker scheduling and abandoned-execution recovery.

The main unresolved design item is whether `teams` has a verified active/supported field. The current model has no active/status field, so that requirement must be supplied by a verified current relationship or a schema decision before implementation.

## 2. Phase 2.1 Audit Findings Relevant to Phase 2.2

### 2.1 Verified existing behavior

- One manual external Squad entry point exists:
  `POST /api/admin/players/squad-photos/sync/{team_id}`.
- `PlayerSyncService.sync_team_squad()` resolves the local Team, requests the Provider snapshot, validates completeness, reconciles membership, advances generation, and records state.
- `PlayerProvider.collect_team_squad()` requests `/players/squads`, validates pagination and Player/Team identities, and returns:
  - `SUCCESS_COMPLETE`
  - `SUCCESS_EMPTY`
  - `PARTIAL`
  - `FAILED`
  - `IDENTITY_ERROR`
- Empty Squad snapshots are valid complete snapshots.
- Failed, partial, and identity-error snapshots do not affect existing memberships or successful generation.
- The current state table stores generation and latest attempt/completion information.
- The Squad read path uses Redis but falls back to PostgreSQL; it never calls the Provider.
- The existing Team lock is `fover:sync:player_squad_photo:{team_id}`.
- The existing Player lock is `fover:sync:player:api-football:{player_id}`.
- The membership service already integrates the accepted Phase 1 transfer evidence workflow.

Evidence:

- `app/api/admin_player_sync.py:54-164`
- `app/providers/player_provider.py:20-178`
- `app/services/player_sync_service.py:519-760`
- `app/services/player_team_membership_service.py:491-620`
- `app/models/team_squad_sync_state.py:7-37`
- `app/repositories/team_squad_sync_state_repository.py:10-75`
- `app/services/resource_lock.py:9-86`
- `app/services/team_service.py:189-251`

### 2.2 Verified gaps

- No APScheduler Squad job exists.
- No eligible- and stale-Team query exists for automatic synchronization.
- The current state table has no retry time, retry count, owner, lease, or claim token.
- The rebuild/batch path does not use `PlayerSyncService.sync_team_squad()` and must not become an automatic second Squad Sync path.
- `PlayerMasterRebuildService.rebuild()` has no source caller or scheduler registration.
- `FootballAPIClient.get()` performs internal retries, but `collect_team_squad()` does not receive HTTP 429 metadata or `Retry-After`.
- `Team` has no active/status field.
- Production `fover_db` has 133 Teams, 133 valid API-Football identities, 133 Teams linked to allowed leagues by `current_league_id`, 132 without Squad State, and one successfully synchronized Team.

## 3. Verified Existing Architecture

```mermaid
flowchart LR
  API[Admin HTTP Trigger] --> TL[Team Advisory Lock]
  TL --> PSS[PlayerSyncService.sync_team_squad]
  PSS --> PP[PlayerProvider.collect_team_squad]
  PP --> FA[/players/squads]
  PP --> SV[Snapshot Validation]
  SV -->|Complete or Empty| PU[Player Upsert]
  PU --> PMS[Player Team Membership Service]
  PMS --> MR[Membership and Transfer Repositories]
  MR --> PG[PostgreSQL]
  PSS --> SS[TeamSquadSyncState]
  PG -->|Commit| CI[Redis Cache Invalidation]
```

The current read path is separate:

```mermaid
flowchart LR
  READ[Squad Read API] --> TS[TeamService.get_cached_team_squad]
  TS --> RC[Redis]
  RC -->|Miss| PG[PostgreSQL State and Current Membership]
  PG --> TS
  TS --> RC
```

The Team model has:

- `provider`
- `provider_id`
- `current_league_id`
- `current_season`

It does not have `is_active`, `status`, or `supported` in the verified model.

## 4. Approved Design Decisions

1. Reuse `PlayerProvider.collect_team_squad()`.
2. Reuse `PlayerSyncService.sync_team_squad()`.
3. Reuse existing identity, membership, transfer, lock, snapshot, and cache behavior.
4. Run exactly one APScheduler job in `fover_worker`.
5. Add `SquadAutoSyncService` only for Team discovery, prioritization, batch control, retry, lease, and global locking.
6. Synchronize only current Squad state.
7. Never automatically select every Team.
8. A batch contains at most five Teams.
9. A Team failure does not stop the remaining batch.
10. Freshness target is seven days.
11. Never-synced and stale Teams are prioritized over retry work; fair-category quotas prevent retry starvation.
12. A valid empty snapshot remains a successful complete snapshot.
13. Partial, failed, identity, timeout, and 429 results remain unsuccessful and do not invalidate cache or replace membership state.
14. Use a PostgreSQL source of truth for retry and recovery.
15. Redis is cache only, never a retry queue.
16. Preserve the existing transfer evidence workflow.
17. Use both a global job lock and a per-Team lock.
18. Add no season-specific Squad history.
19. Add no second Provider integration or scheduler.

## 5. Target Architecture

```mermaid
flowchart TD
  WRK[fover_worker] --> ASJ[APScheduler squad_auto_sync job]
  ASJ --> GL[Global PostgreSQL Advisory Lock]
  GL --> SAS[SquadAutoSyncService]
  SAS --> SEL[PostgreSQL Eligible Team Query]
  SEL --> BAT[Maximum Five-Team Batch]
  BAT --> CLAIM[Atomic Claim and Lease]
  CLAIM --> TL[Per-Team PostgreSQL Advisory Lock]
  TL --> PSS[Existing PlayerSyncService.sync_team_squad]
  PSS --> PP[Existing PlayerProvider.collect_team_squad]
  PP --> PGAPI[API-Football /players/squads]
  PSS --> PMS[Existing Membership and Transfer Services]
  PMS --> PG[PostgreSQL]
  PSS --> CACHE[Existing Redis Invalidation]
  SAS --> STATE[TeamSquadSyncState retry and lease fields]
  STATE --> PG
```

`SquadAutoSyncService` responsibilities:

- acquire and verify the global lock
- recover expired leases
- select eligible, due, and retry-due Teams
- claim at most five Teams
- acquire per-Team locks
- invoke existing `PlayerSyncService.sync_team_squad()`
- commit result state
- classify outcome
- schedule retry or next stale time
- record batch metrics

`SquadAutoSyncService` must not:

- validate Provider payloads independently
- upsert Players directly
- reconcile memberships directly
- implement transfer detection
- query or mutate Redis as a retry queue
- call `PlayerMasterRebuildService.rebuild()`

## 6. Squad Auto Sync Execution Flow

```mermaid
sequenceDiagram
  participant W as Worker Scheduler
  participant G as Global Job Lock
  participant S as SquadAutoSyncService
  participant D as PostgreSQL
  participant T as Per-Team Lock
  participant P as PlayerSyncService
  participant R as Redis

  W->>G: Try global advisory lock
  alt Lock unavailable
    G-->>W: Skip, no batch
  else Lock acquired
    G->>S: Run batch
    S->>D: Recover expired leases
    S->>D: Select and prioritize eligible Teams
    S->>D: Claim up to five Teams
    loop Each claimed Team
      S->>T: Try per-Team lock
      alt Team locked
        T-->>S: Skip Team
      else Team available
        T->>P: sync_team_squad(team_id)
        P->>D: Provider identity and snapshot reconciliation
        P->>D: Commit complete snapshot
        alt Complete or empty
          P->>R: Delete Squad cache key
        else Failed or incomplete
          P-->>S: No cache invalidation
        end
        S->>D: Finish claim with outcome
      end
    end
  end
```

### Execution steps

1. APScheduler invokes the job.
2. The service opens a PostgreSQL session.
3. It acquires the global lock `fover:sync:squad_auto_sync:global`.
4. It recovers leases whose `lease_expires_at` is past.
5. It selects at most five eligible due Teams.
6. It atomically claims each Team and writes `RUNNING`, owner, lease, and claim token.
7. It attempts to acquire the per-Team lock `fover:sync:player_squad_photo:{team_id}`.
8. If the per-Team lock is unavailable, it releases the state claim without executing Provider work.
9. It invokes `PlayerSyncService.sync_team_squad()` using a separate transaction for the Team.
10. On complete/empty success, existing cache invalidation is performed after commit.
11. On failure, state is updated to retry waiting or to a due eligibility state depending on error classification.
12. The state claim is released and the lease fields are cleared.
13. The next batch job does not select a currently claimed or newly selected stale Team until due.

## 7. Team Eligibility Rules

A Team is eligible only when all verified scope rules pass:

1. `teams.provider = 'api-football'`
2. `teams.provider_id` is not null.
3. `provider_id` is a positive numeric string. The SQL should reject zero and non-digit values:

```sql
provider_id ~ '^[0-9]+$'
AND provider_id::numeric > 0
```

4. `teams.current_league_id` exists in `allowed_leagues.league_id`.
5. The League is supported and has:
   - `leagues.provider = 'api-football'`
   - a non-null `leagues.provider_id`
6. A matching current League Season exists:
   - `league_seasons.league_id = teams.current_league_id`
   - `league_seasons.current IS TRUE`
   - `league_seasons.season = teams.current_season`
7. The Team is otherwise eligible for automatic synchronization.

The final eligibility rule is not fully verified:

`Team is active and supported`.

The current `teams` model and migrations inspected do not contain an active/status field. `is_featured` belongs to leagues and is not a Team active status. A future implementation must therefore:

- use an existing verified status field if one exists outside the inspected model, or
- define an explicit Team active/status migration; this is an unresolved design decision.

Until that decision is made, it would be unsafe to claim that every Team in a valid allowed League context is active.

### Recommended eligibility SQL shape

```sql
SELECT t.team_id,
       t.provider,
       t.provider_id,
       t.current_league_id,
       t.current_season
FROM teams t
JOIN allowed_leagues al
  ON al.league_id = t.current_league_id
JOIN leagues l
  ON l.league_id = t.current_league_id
JOIN league_seasons ls
  ON ls.league_id = t.current_league_id
 AND ls.season = t.current_season
 AND ls.current IS TRUE
LEFT JOIN team_squad_sync_state s
  ON s.team_id = t.team_id
WHERE t.provider = 'api-football'
  AND t.provider_id IS NOT NULL
  AND btrim(t.provider_id) <> ''
  AND t.provider_id ~ '^[0-9]+$'
  AND t.provider_id::numeric > 0
  AND l.provider = 'api-football'
  AND l.provider_id IS NOT NULL
  -- ACTIVE/SUPPORTED predicate intentionally unresolved
;
```

The production count of 133 valid/currently allowed Teams is not sufficient to prove that all 133 are active or currently supported.

## 8. Team Selection and Prioritization

The priority order is:

1. Eligible Teams that have no successful complete snapshot.
2. Eligible Teams whose `last_complete_at` is older than seven days.
3. Eligible Teams with due retry work.

Do not treat `last_attempted_at`, `last_attempt_outcome = PARTIAL`, `FAILED`, or `IDENTITY_ERROR` as successful completion.

### Fair batch selection

To avoid never-synced or stale work starving retry work:

- select up to two never-synced Teams;
- fill up to two additional slots with stale Teams;
- reserve up to one slot for a due retry;
- fill any remaining slots by oldest `last_complete_at`;
- apply `team_id` ascending as the deterministic tie-breaker;
- do not select a Team already in `RUNNING`;
- do not select a Team whose next retry time is after `now`.

The exact category query may use the following priority key:

```text
priority:
  1 = never successfully synchronized
  2 = successful snapshot older than seven days
  3 = retry due

then due_at/oldest timestamp
then team_id ascending
```

A Team can belong to multiple categories. It must be assigned exactly one category using the priority order.

Fairness is implemented at selection time, not by Redis queues:

- category counts are queried from PostgreSQL
- each category receives a bounded quota
- every due category is included when available
- lock contention skips the Team and does not block remaining Team selection

When all 133 current production Teams are fresh and none have retry work, no Team is selected.

## 9. Batch Processing Design

Each batch execution claims and processes at most five Teams.

Selection avoids repeatedly selecting the same Teams because:

- successful snapshots set a future stale-at date derived from `last_complete_at`
- retry rows set `next_retry_at`
- running claims set `lease_expires_at`
- a recently selected per-Team lock should not remain running

The batch implementation must be failure-isolated:

```python
for team in claimed_teams:
    try:
        result = await player_sync_service.sync_team_squad(db, team.team_id)
        await db.commit()
    except Exception:
        await db.rollback()
        result = operational_failure(team.team_id)
    finally:
        finish_team_claim(...)
```

A Team failure must not:

- leave the global lock held
- leave the Team in `RUNNING` without a finite lease
- stop the loop
- invalidate Redis
- create transfer evidence

Provider, database, and lock failures are recorded separately.

## 10. Squad Snapshot State Lifecycle

### 10.1 Existing state names

The existing table already defines:

- `SUCCESS_COMPLETE`
- `SUCCESS_EMPTY`
- `PARTIAL`
- `FAILED`
- `IDENTITY_ERROR`

The existing fields remain authoritative:

- `successful_generation`
- `last_attempted_at`
- `last_attempt_outcome`
- `last_complete_at`
- `last_complete_player_count`
- `last_error_code`

`SUCCESS_COMPLETE` and `SUCCESS_EMPTY` are the only successful complete snapshot outcomes.

### 10.2 Proposed operational state names

The proposed persistent state must remain explicit and implementation-agnostic:

- `NEVER_SYNCHRONIZED`
- `DUE_FOR_SYNCHRONIZATION`
- `RUNNING`
- `SUCCESSFULLY_COMPLETED`
- `VALID_EMPTY_COMPLETED`
- `PARTIAL_INCOMPLETE`
- `RETRY_WAITING`
- `RETRY_RUNNING`
- `ABANDONED_EXECUTION_RECOVERY`

These names are derived operational states. They are not all required to become enum values. The source should be the existing outcome fields plus proposed retry/lease fields.

### 10.3 Minimum persistence fields

The following fields should be added to `team_squad_sync_state`:

| Field | Proposed type | Purpose |
|---|---|---|
| `next_retry_at` | `DateTime(timezone=True), nullable` | Earliest eligible retry |
| `retry_count` | `Integer, non-null, default 0` | Consecutive retryable failures |
| `in_progress_owner` | `String(100), nullable` | Worker/process owner |
| `lease_expires_at` | `DateTime(timezone=True), nullable` | Abandoned execution deadline |
| `claim_token` | `UUID(as_uuid=True), nullable` | Prevent stale worker finalization |
| `last_error_message` | `Text, nullable` | Safe bounded diagnostic; no secret data |

The existing `last_error_code` should remain the short category field.

No permanent `EXHAUSTED` state is required or recommended.

### 10.4 State lifecycle diagram

```mermaid
stateDiagram-v2
  [*] --> NEVER_SYNCHRONIZED
  NEVER_SYNCHRONIZED --> RUNNING: claim by Worker
  DUE_FOR_SYNCHRONIZATION --> RUNNING: claim by Worker
  RETRY_WAITING --> RETRY_RUNNING: retry due
  RETRY_RUNNING --> SUCCESSFULLY_COMPLETED: SUCCESS_COMPLETE
  RETRY_RUNNING --> VALID_EMPTY_COMPLETED: SUCCESS_EMPTY
  RETRY_RUNNING --> RETRY_WAITING: retryable failure
  RETRY_RUNNING --> PARTIAL_INCOMPLETE: partial snapshot
  RETRY_RUNNING --> ABANDONED_EXECUTION_RECOVERY: lease expires
  RUNNING --> SUCCESSFULLY_COMPLETED: SUCCESS_COMPLETE
  RUNNING --> VALID_EMPTY_COMPLETED: SUCCESS_EMPTY
  RUNNING --> RETRY_WAITING: retryable failure
  RUNNING --> PARTIAL_INCOMPLETE: non-retryable snapshot result
  RUNNING --> ABANDONED_EXECUTION_RECOVERY: Worker lost/lease expires
  SUCCESSFULLY_COMPLETED --> DUE_FOR_SYNCHRONIZATION: 7 days old
  VALID_EMPTY_COMPLETED --> DUE_FOR_SYNCHRONIZATION: 7 days old
  PARTIAL_INCOMPLETE --> DUE_FOR_SYNCHRONIZATION: normal re-evaluation
  ABANDONED_EXECUTION_RECOVERY --> RETRY_WAITING: recoverable
```

## 11. Retry and Recovery State Machine

### 11.1 Error classification

| Outcome/category | Retryable | Recommended next state |
|---|---|---|
| `SUCCESS_COMPLETE` | No | Success, generation advanced |
| `SUCCESS_EMPTY` | No | Valid empty, generation advanced |
| HTTP 429/rate limit | Yes | Retry waiting with provider backoff |
| Timeout/transport failure | Yes | Retry waiting with exponential cooldown |
| HTTP 5xx/Provider unavailable | Yes | Retry waiting |
| `FAILED` with unknown transient cause | Yes | Retry waiting |
| `PARTIAL` | Usually no immediate retry | Due again at normal freshness schedule |
| `IDENTITY_ERROR`/Team mismatch | No automatic rapid retry | Normal recovery/re-evaluation; investigate data |
| Invalid local Team identity | No automatic rapid retry | Normal recovery/re-evaluation |
| Database/transaction failure | Yes | Retry waiting with bounded delay |
| Redis cache invalidation failure | No snapshot failure | Snapshot remains successful; schedule cache retry only or rely on TTL |

Partial and identity-error outcomes must not count as complete snapshots and must not produce transfer evidence.

### 11.2 Backoff

No existing Squad retry policy exists. The following initial design is recommended:

- retry 1: 15 minutes
- retry 2: 30 minutes
- retry 3: 60 minutes
- subsequent retries: 120-minute maximum

These values are operational policy, not values currently present in Squad code.

An HTTP 429 must use `Retry-After` when that metadata is available. `Retry-After` may be honored as the minimum next retry time. The underlying existing `collect_team_squad()` currently does not expose it; this is an implementation prerequisite.

Identity and data-conflict errors should not burn a rapid retry budget. A normal refresh schedule or manual sync should remain available.

No permanent exhausted state:

- after the configured retry count, set `next_retry_at` to the normal next stale evaluation or a safe later cooldown
- clear or reduce the retry count after a successful complete snapshot
- allow future scheduler runs to select the Team again

This design does not specify a maximum retry count. The implementation-ready value must be approved during implementation planning. A recommended maximum is 5 consecutive retryable failures.

### 11.3 Lease and recovery

Recommended lease duration: 10 minutes.

A lease is considered abandoned if:

`lease_expires_at <= now`.

Recovery behavior:

1. find `RUNNING` rows with expired leases
2. set `last_attempt_outcome = FAILED`
3. set `last_error_code = WORKER_RESTART_RECOVERY`
4. set `next_retry_at = now`
5. increment `retry_count`
6. clear owner and claim token
7. count it as recovered in metrics

The owner/token check prevents an old Worker from finalizing a reclaimed claim.

## 12. Locking and Concurrency Strategy

### 12.1 Global lock

Use:

`fover:sync:squad_auto_sync:global`.

Acquisition:

```sql
SELECT pg_try_advisory_xact_lock(
  hashtextextended(:lock_identity, 0)
);
```

The lock is transaction-scoped, consistent with `app/services/resource_lock.py`.

Behavior:

- first Worker holds global lock
- second Worker skips the entire batch
- APScheduler `max_instances=1` is not relied upon across multiple Worker processes
- lock is released on session commit or rollback
- unexpected Worker termination releases it when the database connection ends

The global lock should be held for the batch transaction or for a dedicated short session. The existing transaction-scoped lock cannot span provider calls if the session is committed between Teams; but a global lock may cover Team selection and all batch processing if held in the session.

This design recommends a global lock for the full batch, while using separate Team transactions.

### 12.2 Per-Team lock

Reuse:

`fover:sync:player_squad_photo:{team_id}`.

This lock already exists as the manual admin Team lock.

Acquire with `pg_try_advisory_xact_lock`. Do not wait/block for a Team lock.

If unavailable:

- do not call Provider
- count the Team as lock-skipped
- release claim with no provider retry
- leave it eligible for a later batch

### 12.3 Player lock

Keep all existing Player-level locking in `PlayerTeamMembershipService.record_complete_squad()`. SquadAutoSyncService must not replace or duplicate it.

### 12.4 Lock matrix

| Situation | Result |
|---|---|
| Two Worker jobs | Global lock permits one batch |
| Manual and auto same Team | Per-Team lock permits one |
| Two manual requests | Existing Team lock permits one |
| Two auto batches | Global lock permits one |
| Team Player reconciliation | Existing Player locks serialize |
| Old Worker finalizes a reclaimed claim | Claim token mismatch prevents finalization |
| Process terminates | PostgreSQL releases locks; lease expires |

## 13. Player Transfer Handling Integration

The existing Squad Sync core must remain the only transfer orchestration path.

For every complete snapshot:

1. `PlayerSyncService.sync_team_squad()` passes normalized Player rows to membership reconciliation.
2. `PlayerTeamMembershipService.record_complete_squad()` supplies the Team, generation, observed time, and Player set.
3. Existing evidence repository creates or updates Team A omission and Team B appearance evidence.
4. PENDING evidence is not discarded.
5. Confirmation or cancellation follows existing Phase 1 rules.
6. Existing membership history is preserved.

No Team omission or PENDING transfer row may be created for:

- `PARTIAL`
- `FAILED`
- `IDENTITY_ERROR`
- transport failure
- HTTP 429
- timeout
- invalid Player identity

The smallest verified integration requirement is that `SquadAutoSyncService` call `PlayerSyncService.sync_team_squad()` directly. It must not reconstruct a Squad snapshot or call only `PlayerTeamMembershipService.record_current_squad()`.

No Phase 1 implementation change is required if the existing core remains unchanged.

## 14. Provider API Credit Protection

### 14.1 Existing request behavior

`PlayerProvider.collect_team_squad()`:

- sends first `/players/squads` call with `team`
- adds `page` for subsequent pages
- increments `pagination.requests` for logical collection calls
- stops immediately on invalid, failed, partial, or mismatched response
- does not maintain a Provider response cache

Actual HTTP behavior in `FootballAPIClient.request()`:

- default retries: 2 after first attempt
- timeout: 30 seconds
- HTTP 429 is classified, but `get()` returns `None`
- no `Retry-After` is returned through `collect_team_squad()`

Therefore, the exact credit consumption is not currently observable at the orchestration level.

### 14.2 Request budget

The batch is bounded to five Teams.

Recommended per-execution observability budget:

- count logical `/players/squads` page calls
- count HTTP retry attempts
- count 429, timeout, transport, and success responses
- stop scheduling remaining Teams when the execution request budget is exceeded
- leave unprocessed Teams due for later selection

The initial operational budget is not verified by source code. It must be measured from production metrics after implementation. Do not implement an arbitrary 429 credit assumption.

A safe initial design is a per-execution maximum of 50 logical page calls. This must be finalized only after measuring pagination totals. It is a design recommendation, not an existing setting.

Before implementation, the exact HTTP attempt budget should be exposed by:

- extending `collect_team_squad()` or a narrow metadata wrapper
- reporting returned page count
- reporting each HTTP 429/retry outcome
- recording actual duration

This may be a minimal integration correction to existing Provider infrastructure.

### 14.3 429 behavior

When HTTP 429 metadata is available:

- stop the remaining batch immediately
- set every unprocessed claimed Team to retry waiting
- set `next_retry_at` to `Retry-After` or an approved fallback
- do not immediately retry the same Team
- do not count a 429 as `SUCCESS_EMPTY`
- increment Provider 429 metrics

Until `collect_team_squad()` exposes 429, the result can only be classified as `FAILED` and the system must conservatively retry with exponential cooldown.

### 14.4 Timeout and transient failure

- use existing 30-second client timeout
- classify timeout separately from HTTP failure
- schedule bounded exponential retry
- do not invalidate cache
- do not advance generation

### 14.5 Repeated requests

Prevention:

- batch claim state
- per-Team lock
- global job lock
- no Provider cache
- stale/next retry query
- no retry on partial or identity result unless it is a verified transient state

## 15. Database Persistence Requirements

The following existing table is the correct persistence location:

`team_squad_sync_state`

Proposed migration fields:

```text
next_retry_at
retry_count
in_progress_owner
lease_expires_at
claim_token
last_error_message
```

The migration must also add:

- a retry-due index
- an expired-processing-lease index
- constraints to keep lease fields consistent

No queue table or Redis retry table is required.

A state row may be absent for never-synced Teams. The scheduler must use `LEFT JOIN` and treat no row as never synchronized.

### Recommended integrity constraints

- `retry_count >= 0`
- `lease_expires_at` and `claim_token` and `in_progress_owner` are used consistently
- `next_retry_at` exists for retry-waiting Teams
- only the Worker/claim token matching function may finish a running claim

The exact proposed enum is not to be added to `last_attempt_outcome`; preserve existing check values.

## 16. Transaction Boundaries and Failure Isolation

### 16.1 Claim transaction

Recovery and batch claims are committed before Provider calls.

This is required so Worker restart can observe pending/leasing state in PostgreSQL.

### 16.2 Team synchronization transaction

Reuse `PlayerSyncService.sync_team_squad()` transaction behavior.

The existing service uses `async with db.begin_nested()` around Player upsert and membership reconciliation.

The final state success and membership transaction should remain one database commit boundary.

### 16.3 Failure handling

If commit fails:

- rollback the Team transaction
- do not invalidate cache
- verify persisted state in a fresh session if ambiguity exists
- classify as retryable

If Redis invalidation fails:

- do not roll back PostgreSQL
- leave Redis TTL as fallback
- count cache invalidation failure

If lease finalization fails:

- leave or expire the lease
- do not clear another Worker claim
- allow recovery on a later batch

## 17. Redis Cache Invalidation Strategy

Existing key:

```text
fover:{REDIS_CACHE_PREFIX}:team:{team_id}:squad
```

The source key construction is `make_cache_key("team", team_id, "squad")`. The default prefix is `fover`.

The existing TTL is `settings.REDIS_TTL_TEAM_SQUAD`, currently 86400 seconds.

Rules:

- invalidate only after successful PostgreSQL commit
- invalidate for `SUCCESS_COMPLETE` and `SUCCESS_EMPTY`
- do not invalidate for `PARTIAL`, `FAILED`, or `IDENTITY_ERROR`
- do not let Redis failure roll back PostgreSQL
- do not invalidate on lock-skipped or lease-recovery-only paths
- log bounded key and Team ID
- count success and failure metrics

Avoid unnecessary invalidation:

- no invalidation for lock contention
- no invalidation for retry state updates
- no invalidation for partial snapshot
- no invalidation unless the complete snapshot committed

## 18. Scheduler and Worker Integration

### 18.1 Job registration

Add one job to `LiveUpdateScheduler.start()`:

- job ID: `squad_auto_sync`
- name: `Squad Auto Sync`
- interval: every 60 minutes
- `max_instances=1`
- `coalesce=True`
- `misfire_grace_time=900`

The job must call a method that opens an isolated PostgreSQL session and invokes `SquadAutoSyncService`.

### 18.2 Interval rationale

The initial 60-minute interval is compatible with a five-Team batch:

- 24 executions per day
- maximum nominal 120 Team selections per day
- production count: 133 eligible-looking Teams
- minimum 133 Team synchronization requests

At steady state, this can address the 133-Team population within roughly two execution cycles if Provider pagination and rate limits permit. It does not guarantee the seven-day freshness target because:

- some Teams can be paginated
- Provider failures consume attempts
- lock contention skips Teams
- Worker or database outages delay batches

The interval must be revisited after actual Provider request metrics and pagination totals are available.

The 7-day stale target is implemented in selection, not inferred from scheduler interval.

### 18.3 Worker restart

On startup:

- APScheduler registers the job
- the job waits for normal interval or immediate startup behavior as configured
- it recovers expired Team leases
- it then selects only due/retry/never-synced Teams

On shutdown:

- APScheduler wait behavior is existing
- running Team state retains its lease
- a later Worker run recovers the expired lease

No in-memory queue is required.

### 18.4 Job failure

A job-level exception must:

- release global lock naturally
- roll back the batch session
- increment `SCHEDULER_JOB_ERRORS`
- log exception type and job ID
- allow the next scheduled execution

The job must not add retries in memory across executions.

## 19. Monitoring and Observability

Use existing project conventions:

- `SCHEDULER_JOB_RUNS`
- `SCHEDULER_JOB_ERRORS`
- `SYNC_TOTAL`
- `SYNC_DURATION`
- `SYNC_RETRIES`
- `PROVIDER_REQUESTS`
- `PROVIDER_DURATION`
- `PROVIDER_RETRIES`

Minimum batch metrics:

- eligible Team count
- never-synced selected count
- stale selected count
- retry-due selected count
- selected Team count
- processed Team count
- successful complete snapshots
- valid empty snapshots
- partial snapshots
- failed snapshots
- identity errors/conflicts
- lock contention/skipped Teams
- recovered abandoned executions
- logical Provider page requests
- HTTP retry attempts
- HTTP 429 count
- cache invalidation success
- cache invalidation failure
- execution duration

Structured logs should include:

- `job=squad_auto_sync`
- `team_id`
- `provider_team_id`
- `generation`
- `outcome`
- `error_code`
- `retry_count`
- `lease_duration`
- `provider_requests`
- `cache_key`

Do not log API keys or raw Provider credential headers.

## 20. Error Handling Matrix

| Condition | Membership behavior | State behavior | Retry behavior | Cache behavior |
|---|---|---|---|---|
| Team not found | None | Existing identity error | No rapid retry | No invalidate |
| Invalid Team Provider ID | None | `IDENTITY_ERROR` | No rapid retry | No invalidate |
| HTTP 429 | None | `FAILED` + rate-limit code | Retry-after/backoff | No invalidate |
| Timeout | None | `FAILED` + timeout | Exponential retry | No invalidate |
| Provider 5xx | None | `FAILED` | Exponential retry | No invalidate |
| `PARTIAL` | None | `PARTIAL` | Normal refresh, no immediate repeat | No invalidate |
| Mismatched Team identity | None | `IDENTITY_ERROR` | Investigate/no rapid retry | No invalidate |
| Invalid Player identity | None | `IDENTITY_ERROR` | Investigate/no rapid retry | No invalidate |
| Duplicate conflicting Player | None | `IDENTITY_ERROR` | Investigate/no rapid retry | No invalidate |
| `SUCCESS_COMPLETE` | Existing reconciliation | Generation increment | Clear retry count | Invalidate after commit |
| `SUCCESS_EMPTY` | Existing omission reconciliation | Generation increment | Clear retry count | Invalidate after commit |
| Identity conflict in membership | Rollback nested scope | `IDENTITY_ERROR` | No rapid retry | No invalidate |
| Database commit failure | Rollback | Retryable failure | Backoff retry | No invalidate |
| Redis invalidation failure | Already committed | Success remains successful | No Squad retry | Log and rely on TTL |
| Per-Team lock contention | None | Keep/delay eligibility | Later scheduler batch | No invalidate |
| Global lock contention | No batch | No attempt state | Next job interval | No invalidate |
| Expired Worker lease | No in-progress Provider work | Recovery failure | Schedule retry | No invalidate |
| Stale claim token | No duplicate completion | Ignore stale completion | Preserve/continue claim | No invalidate |

## 21. Test Strategy and Required Test Cases

All PostgreSQL tests use an isolated `fover_aud02_test`-equivalent database.

Do not write to production.

### Unit tests

1. Never-synced Team selection.
2. Stale Team selection after exactly seven days.
3. Fresh Team exclusion.
4. Batch limit of five.
5. Invalid/missing Provider ID exclusion.
6. Disallowed League exclusion.
7. Missing current League Season exclusion.
8. Unsupported League Provider exclusion.
9. Retry-due priority and fairness.
10. One Team failure does not stop remaining batch.
11. Lock-skipped Team remains eligible.
12. Partial snapshot does not advance generation or invalidate cache.
13. Valid empty snapshot advances successful generation.
14. HTTP 429 scheduling with `Retry-After`.
15. Timeout scheduling with bounded exponential backoff.
16. Claim token prevents stale Worker completion.
17. Lease recovery classifies expired running state.
18. Cache invalidation runs after commit only.
19. Redis failure does not roll back PostgreSQL.

### Transfer integration tests

20. Complete snapshot reaches existing membership and transfer evidence path.
21. Team A omission creates PENDING evidence only where existing rules require it.
22. Team B appearance plus complete snapshot confirms or updates evidence according to Phase 1.
23. Partial/failed/incomplete snapshot creates no transfer evidence.
24. PENDING evidence remains PENDING after failed or partial sync.
25. Membership history remains unchanged on snapshot failure.

### Concurrency tests

26. Two global auto-job executions: only one enters batch.
27. Manual and auto sync for same Team: one lock owner.
28. Two auto batches for same Team: per-Team lock or claim prevents duplicate Provider request.
29. Concurrent Player membership reconciliation retains existing one-current-row behavior.

### Restart tests

30. Worker restarts with RUNNING rows; expired leases are recovered.
31. Worker restarts with PENDING retry rows; due retry resumes.
32. Old Worker cannot finalize reclaimed claim.
33. Partial, failed, and identity outcomes do not become complete after process restart.

### Scheduler tests

34. Job is registered only in Worker scheduler.
35. Job interval and batch limit are visible.
36. Job-level exception releases global lock and metrics are recorded.

### Provider tests

37. Multi-page Squad collection reports logical request count.
38. Provider 429 exposes retry metadata.
39. Timeout returns retryable outcome.
40. Request budget stops remaining batch without Provider repetition.

## 22. Deployment and Operational Considerations

Implementation later will require:

- one database migration for retry/lease fields
- migration of existing state rows with zero retry count and no lease
- APScheduler job registration in `LiveUpdateScheduler`
- metrics registration
- Worker deployment with PostgreSQL and Redis access
- no API container scheduler ownership

The migration must preserve existing:

- successful generations
- last complete timestamps
- latest attempt outcomes
- player count
- error codes

The deployment should first run with a conservative scheduler interval and observe metrics.

No Redis restart or Redis queue migration is required.

## 23. Risks and Mitigations

| Risk | Mitigation |
|---|---|
| No active/status field in Team | Mark unresolved; do not add eligibility assumption |
| Batch stars retry work | Fair category quota |
| Batch repeats recently processed Team | Next retry/stale query and successful generation |
| Provider 429 unavailable in current snapshot collector | Add minimal metadata integration before implementation |
| Unknown pagination volume | Logical page and HTTP attempt metrics |
| Multiple Workers | Global PostgreSQL advisory lock |
| Manual and auto overlap | Shared per-Team lock |
| Worker restart | PostgreSQL lease recovery |
| Stale Worker finalization | Claim token |
| Redis stale data | 24-hour TTL and database fallback |
| Permanent retry exhaustion | Safe cooldown and normal re-evaluation |
| Separate rebuild path drift | Do not call rebuild; reuse `PlayerSyncService` |
| Phase 1 transfer regression | No transfer redesign; integration tests |

## 24. Explicitly Out of Scope

This phase does not include:

- season-specific Squad history
- historical Squad snapshot tables
- a new Player Master system
- a new Transfer Handling implementation
- replacement of existing Squad Sync core
- a second Provider integration
- a second scheduler or Worker process
- unnecessary public APIs
- a Redis retry queue
- new historical season membership architecture
- unrelated Player photos or frontend changes

## 25. Final Technical Design Decision

The approved Phase 2.2 design is:

`Existing APScheduler in fover_worker -> SquadAutoSyncService -> PlayerSyncService.sync_team_squad -> existing Provider, Membership, Transfer, Repository, PostgreSQL, and Redis behavior`

The design requires a minimum state-table migration for retry and lease state. It does not require a queue table or a new Provider.

The implementation is ready for implementation planning after the following open items are resolved:

1. Define the verified Team active/supported predicate.
2. Approve retry count and backoff constants.
3. Approve the 50 logical-page execution budget or measure and replace it.
4. Decide whether `collect_team_squad()` must expose HTTP 429 and `Retry-After`.
5. Verify whether the 60-minute scheduler interval is sufficient against measured pagination and failure behavior.
