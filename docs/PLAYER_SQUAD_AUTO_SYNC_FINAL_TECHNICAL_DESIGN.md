# PLAYER SQUAD AUTO SYNC - FINAL TECHNICAL DESIGN

**Status:** Final technical design

**Design date:** 2026-12-02

**Implementation status:** Design-only. No source code, migration, database, Redis, Scheduler, Provider, or runtime change is included.

## 1. Executive Summary

This design adds durable, dynamic Squad Auto Sync to the existing Fover Worker architecture while preserving:

- `PlayerProvider.collect_team_squad()`
- `PlayerSyncService.sync_team_squad()`
- `PlayerTeamMembershipService.record_complete_squad()`
- Player Team membership and transfer evidence repositories
- PostgreSQL Team and Player advisory locks
- Redis cache-first/PostgreSQL-fallback reads
- Admin Manual Squad Sync
- Existing APScheduler job ownership and intervals
- Phase 1 Player Transfer Handling

The system will:

1. Recalculate eligible Teams from PostgreSQL.
2. Classify Teams as never-synchronized, fresh, due, overdue, retry-waiting, running, or ineligible.
3. Dynamically calculate the refresh and catch-up targets.
4. Atomically claim one Team for one Worker.
5. Fetch Provider data outside a long-running database transaction.
6. Revalidate claim ownership and the existing Team lock before commit.
7. Commit membership and Squad state with existing complete-snapshot rules.
8. Invalidate Redis only after a successful commit.
9. Recover stale claims using leases and generation/token fencing.
10. Preserve existing complete-snapshot and transfer evidence behavior.

The existing HTTP client remains the only API-Football transport. This design does not introduce a Shared Provider Quota Manager, Redis quota counters, a separate queue framework, or a second Scheduler.

## 2. Design Goals and Non-Goals

### Goals

- Dynamic eligible population.
- Seven-day freshness target, configurable rather than hard-coded.
- Bounded batch and retry processing.
- Safe duplicate prevention across Workers.
- Crash and stale lease recovery.
- Complete snapshot integrity.
- Transfer evidence compatibility.
- Scheduler and Admin behavior compatibility.
- Observable backlog and capacity shortfall.

### Non-Goals

- No new global Provider quota manager.
- No global Provider credit assumptions.
- No fixed 133 or 19-Team production target.
- No fixed 300-Team target.
- No rebuilding of the existing transfer system.
- No new public Squad API.
- No separate Auto Sync Worker or scheduler.
- No use of Redis as a retry queue or source of truth.
- No Provider call on GET.

## 3. Verified Existing Architecture

### 3.1 Squad write chain

The existing write chain is:

```text
Admin/Auto caller
  -> PlayerSyncService.sync_team_squad()
  -> PlayerProvider.collect_team_squad()
  -> FootballAPIClient
  -> GET /players/squads
  -> Snapshot validation
  -> Player upsert
  -> PlayerTeamMembershipService.record_complete_squad()
  -> PostgreSQL commit
  -> Redis invalidation
```

Evidence:

- `app/providers/player_provider.py:20-178`
- `app/services/player_sync_service.py:519-760`
- `app/services/player_team_membership_service.py:491-675`
- `app/api/admin_player_sync.py:54-164`

### 3.2 Existing state

`TeamSquadSyncState` contains:

- `team_id`
- `successful_generation`
- `last_attempted_at`
- `last_attempt_outcome`
- `last_complete_at`
- `last_complete_player_count`
- `last_error_code`
- `updated_at`

Evidence:

- `app/models/team_squad_sync_state.py:7-37`
- `app/repositories/team_squad_sync_state_repository.py:10-75`

The existing table has no durable status, retry time, retry count, owner, lease, or claim token.

### 3.3 Existing locks

The existing canonical Team lock is:

```text
fover:sync:player_squad_photo:{team_id}
```

Implementation:

- `app/services/resource_lock.py:9-86`
- `run_with_resource_lock()` transaction-scoped advisory lock

Existing Scheduler session-level advisory locks are in `app/services/scheduler.py:1741-1829`.

### 3.4 Existing read path

Squad reads use Redis first, then PostgreSQL:

- `app/services/team_service.py:189-251`
- `app/api/teams.py:28-35`
- `app/api/v2/player_contracts.py:61-78`

GET does not call the Provider.

### 3.5 Existing HTTP behavior

The exact Provider client is `app/services/base/football_client.py:134-304`.

Verified:

- endpoint: `/players/squads`
- method: GET
- timeout default: 30 seconds
- normal client retries: two additional attempts
- normal maximum: three attempts per page
- normal 429 and 5xx retry behavior: generic retry in `request()`
- no exponential backoff in normal `request()`
- metadata `Retry-After` support exists in `get_with_metadata()`
- normal Squad collection uses `get()`, not `get_with_metadata()`

Evidence:

- `app/providers/player_provider.py:20-178`
- `app/services/base/football_client.py:145-293`

## 4. Existing Squad Synchronization Workflow

For a complete or empty Provider snapshot:

1. Validate local and Provider Team identity.
2. Collect and validate pages.
3. Normalize Players.
4. Enter a nested database transaction.
5. Upsert Player Master rows.
6. Reconcile membership and transfer evidence.
7. Advance `successful_generation`.
8. Record successful complete/empty state.
9. Outer API caller commits.
10. On successful commit, invalidate the Squad Redis key.

For partial, failed, or identity-error snapshots:

1. Record the latest failed/partial attempt.
2. Do not upsert or reconcile membership.
3. Do not advance `successful_generation`.
4. Do not invalidate Redis.

This complete-snapshot boundary must remain unchanged.

## 5. Eligibility Rules

### 5.1 Eligible Team

A Team is eligible only if all verified rules pass:

```text
t.provider = 'api-football'
t.provider_id is positive numeric
t.current_league_id exists in allowed_leagues
League provider = 'api-football'
League provider_id is present
League Season matches t.current_season
League Season.current is true
```

Approved SQL shape:

```sql
SELECT t.team_id
FROM teams t
JOIN allowed_leagues al
  ON al.league_id = t.current_league_id
JOIN leagues l
  ON l.league_id = t.current_league_id
 AND l.provider = 'api-football'
 AND l.provider_id IS NOT NULL
JOIN league_seasons ls
  ON ls.league_id = t.current_league_id
 AND ls.season = t.current_season
 AND ls.current IS TRUE
LEFT JOIN team_squad_sync_state s
  ON s.team_id = t.team_id
WHERE t.provider = 'api-football'
  AND t.provider_id IS NOT NULL
  AND btrim(t.provider_id) <> ''
  AND t.provider_id ~ '^[1-9][0-9]*$';
```

### 5.2 Active/supported status

The current `Team` model has no `is_active`, `status`, or `supported` field.

Source:

- `app/models/team.py:7-30`

No active flag is invented. If future source schema gains a verified supported indicator, it may be added to eligibility with a migration; otherwise it remains excluded only through the scope rules above.

### 5.3 Team categories

Categories must be assigned once to prevent double-counting:

| Category | Definition |
|---|---|
| Eligible | Passes scope and identity rules |
| Ineligible | Leaves allowed League/season or has invalid Provider identity |
| Never synchronized | No State row or `successful_generation <= 0` |
| Fresh | Complete snapshot younger than refresh cycle |
| Due | Complete snapshot age reaches refresh deadline |
| Overdue | Due for longer than zero refresh cycles |
| Retry waiting | Retryable failure and `next_retry_at > now` |
| Retry due | Retryable failure and `next_retry_at <= now` |
| Running | Valid current lease and Team claim |
| Failed/exhausted | Retry limit reached or non-retryable failure |

### 5.4 Category priority

Selection priority:

1. Overdue
2. Never synchronized
3. Due
4. Retry due
5. Fresh

Fresh Teams are never normally selected.

If a Team belongs to multiple categories, the priority order assigns it once.

Stable tie-breaker: `team_id ASC`, then `last_complete_at ASC NULLS FIRST`.

### 5.5 Population changes

- New eligible Team: no state or zero generation => never-synchronized.
- Team becomes ineligible: removed from eligible query.
- Existing state/membership remains unchanged and is not deleted.
- Eligibility count is recalculated at the start of every batch job.

## 6. Dynamic Backlog Model

The backlog must be calculated from disjoint categories.

Let:

```text
E = eligible Team count
N = never-synchronized Team count
D = due but not overdue Team count
O = overdue Team count
R = retry-due Team count
```

At selection time, `RUNNING` is excluded and `FRESH` is not due.

The non-stale backlog is:

```text
backlog = N + D + O + R
```

No Team is counted twice because each row is classified once.

### 6.1 Steady-state target

For configured refresh cycle `C` in days:

```text
steady_daily_target = CEILING(E / C)
```

`C` must be positive. Invalid configuration prevents job execution.

### 6.2 Catch-up target

Overdue and never-synchronized work should be cleared within a configurable catch-up horizon `H`:

```text
catch_up_debt = N + O
catch_up_target = CEILING(catch_up_debt / H)
```

`H` is a configuration default and must be approved, not derived from Provider quota.

The effective minimum daily target is:

```text
effective_daily_target =
  MAX(steady_daily_target, catch_up_target)
```

### 6.3 Due versus catch-up

Ordinary `D` due-but-not-overdue Teams are handled by the steady-state target.

Retry backlog `R` is separate. It must have a bounded quota:

```text
retry_slot_limit =
  MIN(configured_retry_share, CEILING(batch_size * retry_share))
```

Retries must not consume the entire batch.

### 6.4 Population growth

The effective target is recalculated as E changes. New Team growth increases catch-up and steady-state workload immediately.

### 6.5 Population shrink

The eligible query naturally decreases backlog. Existing state does not create a new backlog after the Team becomes ineligible.

## 7. Dynamic Capacity and Refresh-Cycle Calculation

### 7.1 Daily capacity

The design needs a configured operational Team request capacity:

```text
operational_daily_team_capacity
```

This is not a claim of API-Football quota. It is the safe local concurrency/throughput limit supported by the approved deployment.

Effective batch target:

```text
batch_target =
  MIN(
    configured_batch_size,
    effective_daily_target_remaining,
    backlog_remaining
  )
```

### 7.2 Capacity shortfall

If the operational capacity is lower than the required Team throughput:

```text
capacity_shortfall =
  MAX(0, effective_daily_target - operational_daily_team_capacity)

projected_backlog =
  MAX(
    0,
    backlog -
    (operational_daily_team_capacity - retry_and_lock_loss)
  )

projected_cycle_days =
  CEILING(E / operational_daily_team_capacity)

target_achievable =
  operational_daily_team_capacity >= effective_daily_target
```

If target days exceed `C`, the system reports shortfall instead of claiming success.

### 7.3 Provider request capacity

The Provider cost model is separate from Team capacity:

```text
provider_request_estimate =
  sum over selected Teams of (
    actual_pages *
    actual_attempts_per_page
  )
```

There is no existing global budget ledger. Therefore, the Squad design can enforce only a separate configurable operational request ceiling. It cannot claim to control or protect the entire Provider quota.

### 7.4 Worked examples

The following are hypothetical one-page baselines:

| E | C | Steady Daily | 50-Team Batches |
|---:|---:|---:|---:|
| 133 | 7 | 19 | 1 |
| 500 | 7 | 72 | 2 |
| 1,000 | 7 | 143 | 3 |
| 2,000 | 7 | 286 | 6 |
| 5,000 | 7 | 715 | 15 |
| 10,000 | 7 | 1,429 | 29 |

These are Team-throughput examples, not Provider request evidence.

One complete one-page pass costs `E` Provider HTTP attempts.

It must not be interpreted as `E × C` requests.

## 8. Provider Request Cost Model

Let:

```text
T = number of Teams in one batch
P_i = returned pages for Team i
A_i,p = actual attempts for page p of Team i
```

Baseline successful cost:

```text
C_success = sum(P_i)
```

Actual cost:

```text
C_actual = sum(A_i,p)
```

Examples:

- one page, success: 1 attempt
- two pages, success: 2 attempts
- N pages, success: N attempts
- one failed page with three attempts: 3 attempts
- N pages, every page exhausts three attempts: 3N attempts

The existing normal HTTP client may make up to three attempts per page.

The final Squad policy should use metadata-aware one-attempt HTTP calls for each page and implement retries in the Squad orchestration state:

```text
PlayerProvider.collect_team_squad
  -> get_with_metadata(..., retries=0)
```

This is a configured implementation choice to prevent nested retry multiplication. It must not be implemented until explicit HTTP metadata support is approved.

The alternatives are:

- retain normal `get()` with up to three client attempts, or
- use metadata and `retries=0`, with one Squad-level retry per failure.

The recommended default is metadata plus `retries=0` because it provides status and `Retry-After` without nested retry loops.

This design does not claim an API-Football credit conversion.

## 9. Batch Selection and Processing

### 9.1 Batch job

The existing APScheduler remains responsible for triggering a recurring Squad job.

The suggested initial interval is configurable and operational rather than fixed. Existing Scheduler intervals remain unchanged.

The job:

1. recovers expired leases;
2. acquires a global PostgreSQL job lock;
3. counts eligible and backlog categories;
4. calculates the effective target;
5. calculates local request ceiling;
6. selects a configured batch;
7. claims Teams atomically;
8. processes claimed Teams sequentially;
9. records aggregate results.

### 9.2 Batch size

Batch size is configurable.

The batch must be:

- never larger than configured maximum;
- reduced by remaining daily target;
- reduced by retry share;
- reduced by operational request ceiling;
- not confused with eligible population or daily Team target.

A 50-Team batch is not approved as a fixed default target.

### 9.3 Sequential processing

First implementation should process Teams sequentially.

Benefits:

- no unbounded concurrent HTTP burst;
- simple lock handling;
- simple partial-batch recovery;
- easy per-Team failure isolation.

### 9.4 Batch failure

One Team failure must not stop other Teams.

The batch loop records:

- success
- retry waiting
- failed
- exhausted
- lock conflict
- stale claim

## 10. Retry and HTTP 429 Policy

### 10.1 Retryable failures

Retryable:

- network/transport error
- timeout
- HTTP 429
- HTTP 5xx
- missing page payload
- pagination timeout or page failure
- partial page response
- database temporary failure

Non-retryable:

- invalid local or Provider Team identity
- mismatched Team identity
- invalid or duplicate Player identity
- malformed pagination that is deterministically invalid
- permanent conflict

### 10.2 Backoff

Recommended Squad orchestration:

```text
delay = MIN(base_delay * 2^(retry_count - 1), max_delay)
```

Initial values are implementation configuration, not verified production constants:

- base delay: 15 minutes
- maximum delay: 24 hours
- maximum retry count: 5

HTTP 429:

- respect `Retry-After` when supplied;
- otherwise use exponential backoff;
- stop claim execution for the current page;
- set `next_retry_at`;
- stop the rest of the batch if the 429 indicates a shared global rate limit.

The design does not know API-Football's Provider quota or credit state.

### 10.3 Retry state

Required fields:

```text
sync_status
next_retry_at
retry_count
lease_owner
lease_expires_at
claim_token
last_error_category
last_provider_attempt_count
```

`sync_status` values:

```text
PENDING
CLAIMED
RUNNING
COMMITTING
RETRY_WAIT
EXHAUSTED
FAILED
SUCCESS
```

Existing `SUCCESS` can be represented by complete `successful_generation` and `last_complete_at`. It does not require a separate status record if one status enum is not desired.

The most important existing fields remain:

- `successful_generation`
- `last_attempted_at`
- `last_attempt_outcome`
- `last_complete_at`
- `last_complete_player_count`
- `last_error_code`

### 10.4 Retry fairness

At most the configured retry share of a batch may be retry-due Teams.

Remaining batch slots go to overdue and never-synchronized Teams.

Repeated failure must increase backoff. Maximum retry is bounded and no Team is retried indefinitely.

### 10.5 Retry overhead

Every retry is another logical Provider page attempt and must increment attempt metrics.

The state must store actual HTTP attempt count and page count, not the old logical `pagination.requests` field alone.

## 11. Worker Lease and Claim Lifecycle

### 11.1 State lifecycle

```mermaid
stateDiagram-v2
  [*] --> PENDING
  PENDING --> CLAIMED: atomic claim
  CLAIMED --> RUNNING: Team work starts
  RUNNING --> COMMITTING: complete snapshot ready
  COMMITTING --> SUCCESS: commit and cache invalidation
  RUNNING --> RETRY_WAIT: retryable failure
  RETRY_WAIT --> PENDING: retry due
  RUNNING --> FAILED: nonretryable
  RETRY_WAIT --> EXHAUSTED: maximum retries
  RUNNING --> PENDING: stale lease recovery
```

`SUCCESS` should be represented by a generation-advancing complete snapshot; no old successful snapshot is replaced by partial/failed data.

### 11.2 Atomic claim

Claiming must use PostgreSQL `UPDATE ... WHERE` or `SELECT FOR UPDATE`.

The atomic claim:

```text
sync_status = PENDING or RETRY_WAIT and next_retry_at due
AND lease is absent or expired
```

sets:

```text
sync_status = CLAIMED
lease_owner = worker_identity
lease_expires_at = now + lease_duration
claim_token = random UUID
```

The claim must not hold a Team lock or Provider connection.

### 11.3 Lease duration

Lease duration must cover claim-to-commit time, with a safety margin.

Recommended operational constraint:

```text
lease_duration >=
  expected HTTP duration +
  max_page_count * per_page_timeout +
  DB commit margin
```

The exact value is configurable. It must not be estimated as a fixed number from this design alone.

### 11.4 Single-Worker and stale protection

Multiple Workers cannot claim the same Team because:

- claim is atomic;
- row state is durable;
- lease token is unique;
- final commit requires token revalidation.

A stale Worker cannot overwrite a newer claim or commit if:

- `lease_owner` and `claim_token` do not match;
- lease has expired;
- a newer successful generation exists;
- the state row was reclaimed.

## 12. Provider Fetch Lifecycle

### 12.1 Provider outside database transaction

After claim:

1. Set `RUNNING`.
2. Read the Team outside a long database transaction.
3. Call `collect_team_squad()` or its metadata-aware variant.
4. Collect pages sequentially.
5. Return snapshot and attempt/page metrics.
6. Do not hold an advisory lock or outer DB lock while waiting.

### 12.2 Snapshot completeness

A complete snapshot requires:

- matching Provider Team identity;
- complete page metadata;
- stable `paging.total`;
- valid player identities;
- valid Player names;
- complete or empty outcome.

Only `SUCCESS_COMPLETE` and `SUCCESS_EMPTY` enter commit.

Partial, failed, timeout, pagination, or identity outcomes enter attempt recording and no membership writes.

### 12.3 Provider call and lease expiry

If lease expires during Provider fetch:

- the old Worker may finish collecting locally;
- it must not update database membership;
- it must revalidate claim and lease before entering commit;
- if no longer owner, it exits and records no success or failure.

## 13. Atomic Database Commit

### 13.1 Commit transaction

Before commit:

1. Acquire existing Team advisory lock `fover:sync:player_squad_photo:{team_id}`.
2. Open database transaction.
3. Revalidate lease owner/token.
4. Revalidate Team/Provider identity.
5. Revalidate successful generation expected by the claim.
6. Enter existing membership savepoint.
7. Upsert Player Master.
8. Call `PlayerTeamMembershipService.record_complete_squad()`.
9. Advance successful generation.
10. Record complete/empty state.
11. Set status SUCCESS.
12. Commit.
13. Release Team lock with transaction end.
14. Invalidate Redis after commit.

### 13.2 Failure rollback

If any database operation fails:

- rollback membership and state changes;
- set retry wait or failed according to error classification;
- do not invalidate Redis;
- release Team lock with transaction end.

### 13.3 Snapshot commit

Empty snapshot commit is valid:

- advances successful generation;
- reconciles existing membership to an empty current set;
- remains a successful complete snapshot.

Partial snapshot must never enter this transaction.

## 14. Stale Worker Protection

Stale protection combines:

- Team advisory lock;
- lease owner;
- claim token;
- successful generation;
- existing membership lock behavior.

A stale Worker is rejected if:

```text
claim_token != state.claim_token
lease_owner != worker_identity
lease_expires_at < now
state.sync_status != COMMITTING/RUNNING
successful_generation changed unexpectedly
Team becomes ineligible
```

The exact fencing rule must be part of the implementation transaction.

Manual Sync must also follow the existing Team lock and, if it completes first, make an Auto snapshot stale by successful-generation/last-complete revalidation.

## 15. Failure Recovery

### Worker crash before Provider request

- lease expires;
- job recovery resets claim to retry/pending;
- Team returns to backlog.

### Worker crash after Provider request

- no database commit unless the stale Worker reaches final CAS;
- Team returns to backlog after lease expiry;
- snapshot is not marked complete.

### Worker crash before database commit

- transaction rolls back;
- lease expires;
- no cache invalidation;
- Team is retried.

### Worker crash after database commit

- successful state and membership are durable;
- Redis invalidation may have failed;
- cache expires or is repaired by read-through PostgreSQL behavior;
- no duplicate Provider call until freshness sees the complete snapshot.

### Database commit failure

- roll back membership/state;
- mark retry wait if transient;
- mark failed/exhausted if persistent.

### Redis invalidation failure

- database snapshot remains successful;
- Redis remains stale until TTL or a safe invalidation retry;
- GET falls back to PostgreSQL on cache miss, but Redis hit can retain stale snapshot.

Redis invalidation must not roll back a committed snapshot.

## 16. Transfer Handling Phase 1 Integration

Phase 1 rules remain frozen.

The implementation is:

```text
Complete Squad
  -> PlayerSyncService
  -> PlayerTeamMembershipService.record_complete_squad()
  -> PlayerTeamTransferEvidenceRepository
  -> existing PENDING/CONFIRM/CANCEL/REJECT rules
  -> membership repository
  -> single transaction commit
```

Complete snapshots preserve:

- PENDING evidence
- distinct successful Team A generations
- Team A reappearance cancellation
- seven-day lazy evidence expiry
- ordinary omission closure withholding
- atomic membership closure/creation
- historical membership preservation
- exact identity matching
- repeated transfer handling

Partial, failed, stale, invalid, or uncommitted snapshots do not create transfer evidence.

No Phase 1 migration or business rule is reopened.

## 17. Scheduler and Worker Integration

### Existing Scheduler

The existing `LiveUpdateScheduler` remains the Scheduler owner.

It will add one recurring Squad job through `app/services/scheduler.py`.

The existing Scheduler interval registrations remain unchanged.

No new Scheduler framework is introduced.

### Existing Worker

The Worker remains responsible for starting/stopping APScheduler.

No separate Squad Worker is introduced.

### Multi-Worker protection

For global Squad job duplicate prevention:

- session advisory lock with a unique lock key
- same pattern as existing Scheduler advisory locks

`max_instances=1` remains a local protection only.

The PostgreSQL claim protects per-Team duplicate execution.

## 18. GET Endpoint Compatibility

`GET /api/teams/{team_id}/squad` remains:

```text
Redis
  -> cache hit return
  -> cache miss read PostgreSQL Squad state/membership
  -> optional Redis write
```

GET remains read-only.

GET will not:

- call `/players/squads`;
- create State rows;
- claim Teams;
- trigger retry;
- start Auto Sync.

## 19. Admin Manual Sync Compatibility

Manual sync remains:

```text
POST /api/admin/players/squad-photos/sync/{team_id}
```

Manual sync behavior:

- keeps existing response codes;
- uses `PlayerSyncService.sync_team_squad()`;
- uses existing Team advisory lock;
- commits then invalidates Redis.

Manual sync coordination:

| State | Behavior |
|---|---|
| Manual owns Team lock | Auto claim skips or defers |
| Auto owns claim but not lock | Manual can sync; Auto commit CAS rejects stale claim |
| Manual sync succeeds first | Auto snapshot becomes stale; no duplicate commit |
| Auto sync succeeds first | Manual sync can later perform another explicit sync if lock is free |

Manual sync must not bypass the same Team lock or existing complete-snapshot integrity.

## 20. Redis Cache Invalidation

Redis invalidation:

- after successful database commit;
- only for complete or empty success;
- never on partial/failed/identity result;
- never on transaction rollback;
- best-effort on Redis failure.

Redis is not used for claim ownership or retry state.

## 21. Monitoring and Metrics

### Existing metrics

Reuse:

- `fover_provider_requests_total`
- `fover_provider_request_duration_seconds`
- `fover_provider_retries_total`
- scheduler metrics
- dependency health metrics

Evidence:

- `app/monitoring.py:117-132`

### Proposed minimum Squad gauges/counters

Gauges:

- eligible Teams
- fresh Teams
- due Teams
- overdue Teams
- never-synchronized Teams
- running Teams
- retry-waiting Teams
- exhausted Teams
- projected catch-up days
- refresh target achievable
- capacity shortfall

Counters:

- complete snapshots
- empty snapshots
- partial snapshots
- failed snapshots
- Provider pages
- Provider HTTP attempts
- retries
- HTTP 429
- lease expirations
- stale claim rejections
- cache invalidation failures
- batch success/failure

No proposed metric should call Provider.

## 22. Failure and Edge-Case Scenarios

| Scenario | Trigger | State transition | Provider impact | Database/Recovery |
|---|---|---|---|---|
| New eligible Team | Eligibility row appears | PENDING/never-synced | Normal one or more pages | Selected by next job |
| Eligible count doubles | Repeated eligibility query | Recalculate target/backlog | Potentially doubles one-pass work | Expose catch-up and shortfall |
| Never-synced Team | no successful generation | Never -> claimed | one snapshot | complete advances state |
| Team overdue | last complete beyond deadline | due/overdue -> claimed | normal refresh | success resets deadline |
| Incomplete response | missing/partial page | RUNNING -> RETRY_WAIT | one or more attempts | membership unchanged |
| Multiple pages | paging.total > 1 | each page sequential | separate request per page | commit only after all pages |
| HTTP 429 | metadata 429 | RETRY_WAIT | actual retry attempt | Respect Retry-After/backoff |
| HTTP 500 | server error | RETRY_WAIT | actual retry attempt | bounded exponential retry |
| Network timeout | transport timeout | RETRY_WAIT | actual attempt | preserve successful state |
| Worker crash before fetch | process stop | CLAIMED/RUNNING -> stale PENDING | no attempt | lease recovery |
| Worker crash after fetch | process stop | stale RUNNING | no undo of Provider attempt | lease recovery |
| Two Workers claim | atomic claim | one succeeds, one skips | only one claims | claim token |
| Manual overlap | manual Team lock | one winner | Auto stale commit rejected | same membership core |
| Lease expires | delayed fetch/commit | stale PENDING/retry | no commit | stale Worker CAS rejection |
| DB commit fails | database error | RETRY_WAIT | Provider cost already spent | rollback, retry |
| Redis fails | delete failure | SUCCESS remains committed | no Provider retry | cache remains stale until TTL/recovery |
| Transfer detected | complete Team A/B evidence | membership and evidence commit | no extra request | preserve Phase 1 |
| PENDING cancelled | Team A reappearance | evidence cancelled | no extra request | atomic reconciliation |
| Team ineligible | League/season scope leaves | remove from eligibility | no request | existing data not deleted |
| retry backlog grows | repeated failures | bounded retry slots | each retry consumes requests | shortfall visible |
| cycle unachievable | capacity below target | PENDING backlog | requests continue safely | expected cycle cannot be met |

## 23. Database and Model Impact

### 23.1 Required Team Squad state extension

The existing model is insufficient for claims and leases.

Recommended additions:

```text
sync_status
next_retry_at
retry_count
lease_owner
lease_expires_at
claim_token
last_error_category
last_provider_attempt_count
last_page_count
```

Existing successful-generation fields remain unchanged.

### 23.2 Constraints

Required:

- check constraint for status values;
- nonnegative retry and request counts;
- claim token/lease owner consistency by application transaction.

### 23.3 Indexes

Recommended:

```text
ix_team_squad_sync_state_status_lease
ix_team_squad_sync_state_next_retry
ix_team_squad_sync_state_last_complete
```

Never-synchronized Teams use `LEFT JOIN` and do not require a separate queue table.

### 23.4 Migration risk

- existing rows default `PENDING`;
- `retry_count=0`;
- lease fields NULL;
- `successful_generation` unchanged;
- memberships unchanged;
- no Provider calls.

## 24. API and Configuration Impact

Recommended configuration keys:

| Setting | Purpose |
|---|---|
| `SQUAD_AUTO_SYNC_ENABLED` | explicit activation |
| `SQUAD_AUTO_SYNC_REFRESH_DAYS` | configured cycle |
| `SQUAD_AUTO_SYNC_BATCH_SIZE` | operational Team limit |
| `SQUAD_AUTO_SYNC_JOB_INTERVAL_SECONDS` | existing Worker trigger interval |
| `SQUAD_AUTO_SYNC_OPERATIONAL_DAILY_CAPACITY` | local capacity ceiling |
| `SQUAD_AUTO_SYNC_CATCH_UP_DAYS` | backlog recovery horizon |
| `SQUAD_AUTO_SYNC_RETRY_SHARE` | retry batch fraction |
| `SQUAD_AUTO_SYNC_MAX_RETRIES` | bounded retry |
| `SQUAD_AUTO_SYNC_BASE_RETRY_SECONDS` | backoff base |
| `SQUAD_AUTO_SYNC_MAX_RETRY_SECONDS` | backoff ceiling |
| `SQUAD_AUTO_SYNC_LEASE_SECONDS` | claim lease |

No Provider quota value is fabricated.

Unknown Provider plan quota remains an explicit evidence gap.

## 25. Security and Operational Considerations

- Provider API key remains server-side.
- no key or secret is logged;
- logs include Team ID and claim token only if token is non-sensitive or hashed;
- Provider endpoints are read-only;
- database migration and production activation require separate approval;
- Worker capacity must be bounded;
- Redis failures remain non-destructive;
- manual sync retains authentication.

## 26. Implementation Dependencies

- PostgreSQL migration extension.
- isolated PostgreSQL test database.
- metadata-aware Squad collection.
- bounded retry orchestration.
- Worker global advisory lock.
- one APScheduler job.
- transfer evidence test coverage.
- Prometheus metrics.

The existing HTTP client is reused; no Shared Provider Quota Manager is required for this design.

## 27. Implementation Phase Breakdown

### Phase 1: State and migration

Objective:

- add claim/lease/retry fields.

Dependencies:

- model and repository review.

Tests:

- state constraints
- stale claim recovery
- migration upgrade/downgrade

Acceptance:

- existing generations preserved
- existing rows recoverable
- no membership mutation

### Phase 2: Eligibility and backlog

Objective:

- dynamic eligibility and backlog calculation.

Dependencies:

- allowed League/current season queries.

Tests:

- dynamic growth/shrink
- category disjointness
- shortfall formulas

Acceptance:

- no hard-coded population
- no duplicate category count

### Phase 3: Provider metadata and retry

Objective:

- metadata-aware Squad HTTP result
- page/attempt accounting
- bounded retry/backoff

Dependencies:

- `get_with_metadata`

Tests:

- 429
- 5xx
- timeout
- pagination

Acceptance:

- no nested retry multiplication
- Retry-After respected

### Phase 4: Claim and batch orchestration

Objective:

- global job lock
- atomic claim
- sequential batch
- stale recovery

Dependencies:

- state migration
- eligible repository

Tests:

- two Workers
- Worker restart
- manual overlap
- batch partial completion

Acceptance:

- one claim per Team
- stale commit rejected

### Phase 5: Transfer and Redis integration

Objective:

- preserve complete snapshot commit and cache behavior.

Dependencies:

- existing transfer implementation
- Redis fallback

Tests:

- transfer evidence
- commit rollback
- cache post-commit invalidation

Acceptance:

- partial/failed snapshot cannot create evidence
- Redis failure is non-destructive

## 28. Acceptance Criteria

- Eligible population is recalculated dynamically.
- No 133/19/300 fixed business logic.
- 931 estimate is not used.
- no shared quota manager dependency.
- existing Scheduler ownership remains.
- one claim per Team.
- stale Workers cannot commit.
- Provider fetch occurs outside long DB transactions.
- complete/empty only advance successful generation.
- partial/failed preserve existing Squad state.
- Redis invalidates only after commit.
- Manual and Auto coordinate by Team lock and CAS.
- Phase 1 transfer behavior is preserved.
- capacity shortfall is observable.

## 29. Unresolved Evidence Gaps

1. Actual pagination distribution by Team.
2. Actual retry frequency.
3. API-Football quota and credit conversion.
4. Operational request capacity independent of Provider quota.
5. Safe default catch-up horizon.
6. Safe default lease duration.
7. Actual batch execution duration.
8. Exact current active/supported policy, if required.
9. Whether metadata HTTP path can be adopted for Squad.

These gaps do not invalidate core architecture. They prevent final production activation values.

## 30. Final Design Decisions

1. PostgreSQL remains source of truth.
2. Redis remains cache only.
3. Eligibility is dynamic.
4. Seven-day refresh is the target, configurable.
5. Batch size is configurable and separate from population.
6. A complete pass is `E` one-page requests at one request per page.
7. `931` is rejected as a verified weekly baseline.
8. Pagination and retries remain separately accounted.
9. No Shared Provider Quota Manager is introduced.
10. One recurring job remains in existing APScheduler.
11. Sequential batch processing is the safest initial pattern.
12. Claiming uses PostgreSQL state, lease, and token fencing.
13. Provider fetch is outside long database transactions.
14. Commit revalidates claim and Team lock.
15. Phase 1 transfer behavior remains frozen.
16. GET remains read-only.
17. Manual Sync remains available and shares Team lock/CAS protection.
18. Capacity shortfall is exposed instead of hidden.
