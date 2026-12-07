# PLAYER SQUAD AUTO SYNC IMPLEMENTATION PLAN

**Status:** Implementation planning only

**Plan date:** 2026-12-02

**Compatibility revision date:** 2026-12-07

**Revision status:** REVISED FOR DESIGN-CODE COMPATIBILITY; AWAITING APPROVAL

**Final verdict:** `REVISED IMPLEMENTATION PLAN — EXPLICIT APPROVAL REQUIRED`

This plan does not implement any phase. It creates no migration, modifies no source file, executes no database-mutating test, sends no Provider request, and changes no runtime state.

## Compatibility Revision Summary

This revision incorporates [`PLAYER_SQUAD_AUTO_SYNC_DESIGN_CODE_COMPATIBILITY_AUDIT.md`](./PLAYER_SQUAD_AUTO_SYNC_DESIGN_CODE_COMPATIBILITY_AUDIT.md). It supersedes the implementation interpretation in the sections below where the compatibility audit identifies a changed technical constraint.

### Confirmed compatibility findings

The implementation already has:

- a durable per-Team state row and migration;
- an atomic row-lock claim and claim-token/lease structure;
- a dynamic database-backed eligible-Team query;
- a Provider metadata-aware snapshot collector using `retries=0`;
- the existing Scheduler/Worker and Team advisory-lock integration;
- Redis cache invalidation after successful database commit.

The following findings require an explicit revised approach:

1. `run_with_resource_lock()` requires a zero-argument callback, and the current Auto Sync implementation now closes over the active `AsyncSession`. The callback contract mismatch is structurally resolved. The resource lock is transaction-scoped and must not be held across Provider network I/O.
2. Provider collection is currently inside the `"player_squad_photo"` lock callback. The revised plan must move collection outside the long DB transaction while retaining durable Team ownership and stale-worker fencing.
3. `SQUAD_AUTO_SYNC_OPERATIONAL_DAILY_CAPACITY` is currently reused as a per-invocation limit. It must become a genuinely daily dynamic limit or be renamed/documented if an approved per-run interpretation is accepted.
4. `TeamSquadSyncStateRepository.record_success()` currently sets `sync_status=PENDING`. The revised lifecycle must persist an explicit success state after commit.
5. `_record_provider_failure()` currently treats every `PARTIAL` and `FAILED` outcome as retryable. Error classification must distinguish transient, permanent, and unknown failure classes.
6. The batch loop does not isolate every unexpected per-Team exception. The revised plan must isolate Teams and continue the batch for ordinary Team failures.
7. A real PostgreSQL claim/concurrency/recovery test, real Worker restart test, and real Provider pagination/failure test are not available.

### Changes from the previous plan

- **CHANGED:** Provider fetch ownership moves outside the long Team advisory-lock transaction.
- **CHANGED:** Team advisory lock is retained for persistence, not for HTTP collection.
- **ADDED:** explicit claim, lease, token, and generation fencing lifecycle.
- **ADDED:** a genuinely dynamic daily window/capacity mechanism.
- **CHANGED:** success transitions to explicit `SUCCESS` after commit; `SUCCESS_EMPTY` remains an outcome in `last_attempt_outcome`, unless a separately approved migration adds a status value.
- **CHANGED:** retry classification becomes permanent/transient/unknown instead of snapshot-outcome-only.
- **CHANGED:** all ordinary Team failures become per-Team batch outcomes.
- **ADDED:** post-fix real PostgreSQL, Worker restart, Provider, Redis, and Docker gates.
- **UNCHANGED:** existing Player Master, membership, transfer evidence, Redis read, Manual Sync, and Team lock identity remain authoritative.

## Revision Audit Findings Incorporated

| Compatibility finding | Revised requirement |
|---|---|
| Resource lock callback mismatch | Keep the existing zero-argument callback API; use a zero-argument closure only for the short persistence transaction |
| Provider fetch in DB transaction | Mark RUNNING, close claim transaction, collect Provider data outside DB lock/session, revalidate before short commit |
| No daily accounting | Add a durable or epoch/UTC-window-based daily Team consumption mechanism, with dynamic target and retry reservation |
| Success state reset to PENDING | Persist `SUCCESS` after commit and use PENDING only for ready unscheduled work; distinguish empty snapshots through `last_attempt_outcome=SUCCESS_EMPTY` |
| Retry classification too broad | Classify snapshot/HTTP/transport/database/identity outcome explicitly |
| Batch exception isolation | Catch ordinary per-Team exceptions and append a structured failure; continue later Teams |
| Single Worker only at local runtime | Preserve global job lock, row claim, lease, token, and generation fencing |
| Missing runtime evidence | Add mandatory isolated PostgreSQL, Worker, Provider, Redis, and Docker gates |

## Implementation Scope

This revision is limited to Squad Auto Sync and direct dependencies:

- `app/services/squad_auto_sync_service.py`
- `app/repositories/team_squad_sync_state_repository.py`
- `app/repositories/team_repository.py`
- `app/services/team_service.py`
- `app/providers/player_provider.py`
- `app/services/resource_lock.py`
- `app/services/scheduler.py`
- `app/models/team_squad_sync_state.py`
- `app/monitoring.py`
- `app/core/config.py`
- `alembic/versions/20261202_squad_auto_sync_state.py` only if a migration is approved
- relevant Squad, Scheduler, lock, Provider, capacity, retry, and migration tests

Do not reopen Phase 1 transfer business rules. Direct integration through `PlayerSyncService` and `PlayerTeamMembershipService` remains frozen unless an approved Phase 2 test exposes a direct defect.

## Architecture and Transaction Strategy

The revised lifecycle is:

```text
Scheduler global job lock
  -> recover expired leases
  -> recalculate eligible Teams
  -> calculate dynamic daily capacity/backlog
  -> select batch
  -> atomic row claim
  -> mark RUNNING
  -> close short DB session/transaction
  -> collect Provider pages outside DB
  -> record snapshot only locally
  -> open short persistence AsyncSession
  -> acquire Team pg_try_advisory_xact_lock
  -> recheck claim owner/token/lease/generation/eligibility
  -> call PlayerSyncService.sync_team_squad()
  -> record complete/empty success or failure
  -> commit once
  -> invalidate Redis after commit
  -> release Team lock with transaction end
```

### Ownership boundaries

1. **Batch ownership:** the PostgreSQL global job advisory lock prevents overlapping Scheduler batch owners.
2. **Team ownership:** `TeamSquadSyncState.claim_token`, `lease_owner`, `lease_expires_at`, and `successful_generation` protect a claimed Team.
3. **Persistence lock:** the existing `fover:sync:player_squad_photo:<team_id>` transaction-scoped lock coordinates Manual Sync and Auto Sync.
4. **Player/Membership ownership:** existing `PlayerTeamMembershipService` and its Player locks remain authoritative.
5. **Data ownership:** PostgreSQL state/membership/Player tables remain authoritative; Redis remains cache-only.

### Lease and claim lifecycle

```text
PENDING
  -> CLAIMED
  -> RUNNING
  -> COMMITTING (only complete/empty snapshot revalidation)
  -> SUCCESS

RUNNING
  -> RETRY_WAIT
  -> PENDING (when retry due)

RUNNING
  -> FAILED (non-retryable)
  -> EXHAUSTED (retry limit)

CLAIMED | RUNNING | COMMITTING
  -> PENDING (expired lease recovery)
```

For a claim:

- owner = unique Worker/batch owner;
- token = UUID;
- lease expiry = now + configured lease duration;
- expected generation = successful_generation at claim time.

The lease must cover claim-to-provider-fetch work. If provider collection can exceed the configured lease, implementation must either require lease renewal or use the conservative behavior that a renewed/expired lease invalidates the old snapshot. No stale Worker may renew another owner’s claim.

### Provider fetch without DB lock

Provider collection must not hold `run_with_resource_lock()`.

After `RUNNING`:

1. read the local Team identity and eligibility in a short read session;
2. close the session;
3. call `collect_team_squad()` outside a DB transaction;
4. collect attempt/page metrics and a typed snapshot;
5. open a short persistence session;
6. acquire the existing Team advisory lock;
7. validate claim owner/token/lease/generation and eligibility;
8. if stale, rollback/close and persist no success/failure;
9. otherwise enter `COMMITTING` and persistence.

Provider collection may finish after its lease expires. It must not write database or Redis in that case.

## 1. Executive Summary

This plan translates the approved `docs/PLAYER_SQUAD_AUTO_SYNC_FINAL_TECHNICAL_DESIGN.md` into incremental implementation phases.

The implementation should extend, not replace:

- `PlayerProvider.collect_team_squad()`
- `PlayerSyncService.sync_team_squad()`
- `PlayerTeamMembershipService.record_complete_squad()`
- `TeamSquadSyncState`
- `TeamSquadSyncStateRepository`
- `resource_lock.py`
- existing `LiveUpdateScheduler`
- existing Redis read and invalidation behavior
- existing Admin Manual Squad Sync
- existing Player Transfer Handling

The implementation must not introduce a Shared Provider Quota Manager.

## 2. Approved Design Reference

Primary authority:

- `docs/PLAYER_SQUAD_AUTO_SYNC_FINAL_TECHNICAL_DESIGN.md`

Supporting sources:

- `docs/PLAYER_SQUAD_AUTO_SYNC_PHASE_A_ELIGIBILITY_CAPACITY_AUDIT.md`
- `docs/PLAYER_SQUAD_AUTO_SYNC_PHASE_B_FINAL_TECHNICAL_DESIGN.md`
- `docs/PLAYER_SQUAD_AUTO_SYNC_PHASE_B_DESIGN_REVIEW.md`
- `docs/PLAYER_SQUAD_PROVIDER_REQUEST_COST_AUDIT.md`
- `docs/PROVIDER_REQUEST_ARCHITECTURE_AUDIT.md`
- `docs/PLAYER_TRANSFER_HANDLING_IMPLEMENTATION_PLAN.md`
- `docs/PLAYER_TRANSFER_HANDLING_IMPLEMENTATION_REPORT.md`

The approved design has not authorized:

- fixed Team population values;
- fixed daily targets;
- production quota values;
- production migration execution;
- implementation before separate approval.

## 3. Existing Architecture and Source Verification

### Provider and Sync

Verified:

- Squad endpoint: `GET /players/squads`
- first parameters: `{"team": provider_team_id}`
- later parameters: `{"team": provider_team_id, "page": page}`
- pagination is controlled by `paging.total`
- default HTTP timeout: 30 seconds
- normal client default: two retries plus the initial attempt
- normal 429 behavior: retried with no backoff in `request()`
- metadata-aware `get_with_metadata()` exists

Evidence:

- `app/providers/player_provider.py:20-178`
- `app/services/player_sync_service.py:519-760`
- `app/services/base/football_client.py:145-303`

### Squad state

Verified existing fields:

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

### Worker and Scheduler

The dedicated Worker starts APScheduler:

- `worker.py:7-40`
- `scheduler_service.py:1-18`

Existing jobs are registered in:

- `app/services/scheduler.py:528-632`

Session advisory locks exist in:

- `app/services/scheduler.py:1741-1829`

Transaction-scoped Team locks exist in:

- `app/services/resource_lock.py:9-86`

### GET and Redis

Squad read behavior is Redis-first/PostgreSQL-fallback:

- `app/services/team_service.py:189-251`

GET and V2 GET are read-only.

Manual Admin sync is in:

- `app/api/admin_player_sync.py:54-164`

### Transfer Handling

Phase 1 transfer evidence and membership reconciliation are implemented in:

- `app/models/player_team_transfer_evidence.py`
- `app/repositories/player_team_transfer_evidence_repository.py`
- `app/services/player_team_membership_service.py:491-675`
- `app/services/player_sync_service.py:723-732`

The implementation plan will not modify transfer business rules.

## 4. Implementation Scope

Implementation scope:

1. Extend Squad sync state for durable claim/lease/retry metadata.
2. Add dynamic eligibility/backlog repository queries.
3. Add a Squad orchestration service.
4. Add metadata-aware, bounded Squad HTTP collection.
5. Add an atomic claim and stale recovery workflow.
6. Add one APScheduler job in the existing Worker.
7. Integrate success/empty/partial/failed snapshots with existing sync core.
8. Add monitoring and structured logs.
9. Add isolated unit and PostgreSQL concurrency tests.

## 5. Explicit Non-Goals

Do not implement:

- Shared Provider Quota Manager;
- Redis quota ledger;
- fixed population/daily targets;
- Provider credit conversion;
- a second Scheduler;
- a separate Auto Sync Worker;
- public Squad API changes;
- Team active/status field unless source evidence identifies an existing field or a separate approved migration requirement;
- transfer evidence redesign;
- unrelated Scheduler interval changes;
- production migration execution.

## Revised Phase-by-Phase Implementation Plan

> The sections below are the compatibility-revised implementation sequence and supersede the older file-impact and phase interpretations in this document where they conflict. The existing core Player/Squad/transfer implementation remains reused.

### Phase 0 — Pre-Implementation Baseline

**Objective**

Establish a verified baseline before source edits.

**Tasks**

1. Record Git branch and HEAD.
2. Preserve every uncommitted and untracked file.
3. Confirm the current `SquadAutoSyncService`, Team repository, sync state repository, Provider, Scheduler, and resource-lock implementations.
4. Run read-only Alembic head checks; current graph head is `20261202_squad_auto_sync`.
5. Confirm that `TeamSquadSyncState` migration columns and indexes exist in the isolated target.
6. Confirm `APP_ENV=test`, `SCHEDULER_ENABLED=false`, and `SQUAD_AUTO_SYNC_ENABLED=false` for tests.
7. Require a dedicated test PostgreSQL database and dedicated Redis DB through `isolated_test_guard.py`.
8. Confirm the eligible-Team SQL join and current LeagueSeason data in the isolated database.
9. Confirm no required test will point to `fover_db`, Redis DB 0, Docker application containers, or production credentials.

**Acceptance**

- source baseline and worktree state documented;
- Alembic graph and migration revision independently verified;
- fail-closed test environment proven;
- no application database/Redis/Provider mutation is in scope.

**Verification level:** SOURCE-LEVEL CHECK PASS

### Phase 1 — Resource Ownership and Transaction Architecture

**Objective**

Separate batch ownership, Team synchronization ownership, Provider I/O, and persistence transactions.

**Implementation tasks**

1. Keep `run_with_resource_lock()` as a zero-argument callback helper. It is transaction-neutral and does not commit or rollback.
2. Use it only around a short final persistence callback.
3. Preserve the existing `"player_squad_photo"` Team lock identity for Manual and Auto Sync compatibility.
4. Keep the global `SQUAD_AUTO_SYNC_LOCK_KEY` in the Scheduler for batch-owner exclusion.
5. Keep the durable Team claim/lease/token/fenced-generation workflow.
6. Move Provider collection to a separate phase outside `run_with_resource_lock()` and outside `db.begin()`/implicit write transaction.
7. Re-open a session and acquire the Team lock immediately before eligibility/generation revalidation and `PlayerSyncService` persistence.
8. Commit once after Player/Membership/state updates.
9. Invalidate Redis only after successful commit.
10. Roll back once on persistence/callback exception and record the per-Team failure according to the error classification.

**Required transaction behavior**

- claim/mark/RUNNING: short independent transaction;
- Provider fetch: no DB transaction or Team advisory lock;
- persistence: one short transaction;
- lock acquisition and stale claim validation: inside the persistence transaction;
- cache: outside the transaction and after commit;
- session close: after callback completion or rollback.

**Tests**

- resource-lock callback contract;
- lock-before-persistence-only ordering;
- no Team lock held during Provider I/O;
- no Provider call after lease/token/generation stale;
- callback exception rollback once;
- cache not deleted on rollback/failure;
- Manual Sync and Auto Sync Team-lock overlap.

**Acceptance**

- Provider network duration is not inside a DB transaction;
- stale Worker cannot enter persistence;
- no lock leak after session close;
- Manual Sync and Auto Sync share the existing Team lock.

**Verification level:** UNIT TEST PASS, ISOLATED POSTGRESQL INTEGRATION PASS

### Phase 2 — Database and Durable State

**Objective**

Preserve the existing state table while correcting lifecycle and adding only strictly required fields.

**Existing schema review**

Reuse:

- `TeamSquadSyncState.team_id` primary key/Team foreign key;
- `successful_generation`;
- `last_attempted_at`;
- `last_attempt_outcome`;
- `last_complete_at`;
- `last_complete_player_count`;
- `last_error_code`;
- `sync_status`;
- `next_retry_at`;
- `retry_count`;
- `lease_owner`;
- `lease_expires_at`;
- `claim_token`;
- `last_error_category`;
- `last_provider_attempt_count`;
- `last_page_count`.

**Required schema decisions**

Before migration, determine whether to add:

- claim lease version or monotonically incremented fencing generation;
- execution duration or last error detail;
- durable daily capacity usage/cycle fields.

The current claim token plus lease plus successful generation is sufficient for initial stale-write fencing. It is not necessary to add a redundant database table unless daily consumption cannot be implemented safely by an existing state/table pattern.

**Status transitions**

- successful complete snapshot: `COMMITTING -> SUCCESS`;
- successful empty snapshot: `COMMITTING -> SUCCESS`, with `last_attempt_outcome=SUCCESS_EMPTY`;
- retryable failure: `RUNNING -> RETRY_WAIT`;
- retry due: `RETRY_WAIT -> PENDING` only when `next_retry_at <= now`;
- permanent failure: `RUNNING -> FAILED`;
- retry exhausted: `RETRY_WAIT -> EXHAUSTED`;
- stale/expired lease: `CLAIMED/RUNNING/COMMITTING -> PENDING`;
- ineligible Team: clear lease/token and return PENDING or remove from candidate population; do not delete data.

Do not delete `PENDING`, `FAILED`, `EXHAUSTED`, or existing successful-generation fields. Preserve backward compatibility with the migration head.

**Migration gate**

No migration is required for callback/fetch-only corrections. A migration is required only if implementation adds columns/constraints not already present. Any migration must:

- upgrade/downgrade safely;
- backfill existing rows;
- preserve successful generation;
- preserve existing membership/Player/transfer data;
- pass isolated migration upgrade/downgrade tests.

**Acceptance**

- every terminal/nonterminal state has a documented transition owner;
- no lease fields remain on terminal states;
- stale rows return to PENDING;
- no membership or Player data is deleted as a state repair.

### Phase 3 — Provider Fetch and Persistence

**Objective**

Preserve existing snapshot validation and complete-snapshot integrity.

**Provider lifecycle**

Reuse `PlayerProvider.collect_team_squad()` and `FootballAPIClient.get_with_metadata(..., retries=0)`.

For each Team:

1. validate local Team and exact Provider identity;
2. collect all advertised pages sequentially;
3. preserve page count and physical attempt count;
4. validate stable paging total and Team identity;
5. validate duplicate/conflicting Player IDs and names;
6. return a typed complete/empty/partial/failed/identity outcome.

**Partial response behavior**

- no Player/Membership write;
- no successful generation advance;
- no cache invalidation;
- record partial/failed attempt metadata;
- schedule retry when the outcome is classified retryable.

**Persistence transaction**

Reuse `PlayerSyncService.sync_team_squad()`. It must remain responsible for:

- snapshot validation;
- Player normalization/upsert;
- membership reconciliation;
- existing transfer evidence integration;
- successful generation increment.

The orchestration service owns claim/lease/revalidation and cache only.

**Commit**

- acquire Team advisory lock;
- revalidate claim owner/token/lease/generation/eligibility;
- set `COMMITTING`;
- call `PlayerSyncService`;
- commit once;
- set `SUCCESS` as part of the same transaction and retain `SUCCESS_EMPTY` as the outcome field;
- invalidate cache after commit.

**Failure handling**

- Provider failure: no persistence transaction, only retry/terminal state update;
- stale claim: no success/failure or cache mutation;
- identity conflict: mark non-retryable/identity terminal;
- DB commit failure: rollback and classify transient/terminal according to database error;
- Redis failure: log only; committed DB snapshot remains successful.

**Acceptance**

- complete and empty snapshots only advance generation;
- partial/failed/identity snapshots never touch membership;
- stale worker cannot persist;
- Manual Sync continues to use the same Team lock.

### Phase 4 — Retry and Recovery

**Error classification**

`PlayerProvider`/orchestration must retain:

- `http_status`;
- `retry_after`;
- `provider_attempt_count`;
- `page_count`;
- `error_code/category`;
- `exception_type`.

**Retryable**

- network/transport/timeout;
- HTTP 429;
- HTTP 5xx;
- missing page payload;
- pagination timeout/page failure;
- partial page response;
- transient DB failure.

**Non-retryable**

- invalid local or Provider Team;
- mismatched Team identity;
- invalid or duplicate Player identity;
- deterministic malformed pagination;
- authentication/configuration errors;
- permanent HTTP 4xx other than 429;
- permanent identity conflict.

**Unknown**

- bounded retry according to existing max retry limit and exponential policy;
- classify with `UNKNOWN`/`PROVIDER_ERROR`;
- never retry indefinitely.

**Retry policy**

```text
retry_count += 1
delay = MIN(base_delay * 2^(retry_count - 1), max_delay)
HTTP 429: respect Retry-After if valid; otherwise bounded exponential delay
if retry_count >= max_retries: EXHAUSTED
else RETRY_WAIT and next_retry_at
```

Use the existing provider metadata attempt count. Do not double-count Provider attempts or 429 metrics.

**Batch isolation**

One ordinary Team failure must append a structured result and continue. Only infrastructure-wide or cancellation conditions may abort the batch. No unhandled exception may bypass state/lease cleanup.

**Recovery**

- expired `CLAIMED/RUNNING/COMMITTING` rows reset to PENDING;
- stale Worker cannot commit after owner/token/generation mismatch;
- lease expiry during Provider fetch only blocks persistence;
- DB commit failure rolls back all snapshot/membership/state mutations and schedules retry or terminal failure;
- Worker restart recovery uses PostgreSQL state, never Redis state.

**Acceptance**

- permanent failures do not consume retry slots;
- retry count is physical-attempt-aware;
- one Team failure does not stop the batch;
- exhausted Teams are terminal until a separate approved reset/recovery action;
- stale recovery is durable.

### Phase 5 — Dynamic Daily Capacity and Scheduling

**Required variables**

Use dynamic values only:

- `E`: current eligible Team count;
- `C`: configured refresh-window in days;
- `H`: configured catch-up horizon;
- `N`: never synchronized;
- `O`: overdue;
- `D`: due;
- `R`: retry due;
- `B`: batch maximum;
- `DTC`: configured operational Team capacity for the UTC/local daily window;
- `RT`: reserved retry/recovery capacity;
- `PA`: actual Provider pages;
- `A`: actual Provider attempts per page;
- `PL`: Provider/request budget ceiling if operationally approved.

**Dynamic targets**

```text
steady_target = CEILING(E / C)
catch_up_debt = N + O
catch_up_target = CEILING(catch_up_debt / H)
effective_target = MAX(steady_target, catch_up_target)

retry_reserve = MIN(R, CEILING(DTC * retry_share))
normal_remaining_capacity = MAX(0, DTC - retry_reserve)

batch_limit = MIN(
    B,
    backlog_remaining,
    remaining_daily_team_capacity
)
```

Provider request estimate:

```text
provider_requests = SUM over selected Teams of SUM(P_i)
provider_attempts = SUM over selected Teams of SUM(A_i,p)
```

This estimate must include retries and pagination. It must not claim that a Team count equals Provider quota usage.

**Daily mechanism**

Implementation requires one of two approved interpretations:

1. persist UTC/local calendar-window consumption in PostgreSQL and reset at the configured boundary; or
2. explicitly document `operational_daily_capacity` as a per-batch ceiling rather than a daily ceiling.

The revised plan recommends option 1 because the approved Design names it a daily capacity. The open approval is the exact storage location and timezone boundary.

**Fairness**

- category priority: overdue, never-synchronized, due, retry-due;
- retry quota capped by `retry_share`;
- ordinary remaining slots go to overdue/never/due;
- stable Team ID ordering plus last-complete age tie-break;
- FAILED/EXHAUSTED are excluded from normal claims until an approved manual/reset policy or state transition exists.

**Population growth/shrink**

- add newly eligible never-synchronized Teams dynamically;
- remove ineligible Teams from candidate/backlog without deleting membership or state;
- recalculate all targets at batch start;
- if capacity is insufficient, expose shortfall and projected cycle.

**Scheduling**

- retain one APScheduler job and global session advisory lock;
- retain `max_instances=1`;
- configurable interval remains separate from daily capacity;
- scheduled batch must not exceed the remaining daily limit.

**Acceptance**

- growth and shrink alter dynamic targets;
- no fixed Team population/daily target in code;
- retry reserve prevents retry backlog from consuming all work;
- no Team is permanently skipped by a stable category bug;
- batch limit is measurable and reported.

### Phase 6 — Monitoring and Observability

Reuse existing Provider, Scheduler, dependency, and Squad metrics. Add or modify:

**Gauges**

- eligible;
- pending/never-synchronized;
- claimed/running/committing;
- retry waiting/due;
- exhausted/failed;
- overdue/due/fresh;
- stuck/expired claims;
- daily remaining capacity;
- daily completion progress;
- capacity shortfall;
- projected cycle/backlog.

**Counters**

- complete/empty/partial/failed/identity outcomes;
- provider pages;
- provider physical attempts;
- retries;
- HTTP 429/5xx/4xx/transport categories;
- lease expiry/recovery;
- stale claim rejection;
- cache invalidation success/failure;
- batch success/partial/failure;
- manual/Auto lock conflicts.

**Timestamps**

- last batch start/end;
- last successful sync per Team;
- last attempt and retry due;
- stale lease recovery time.

No monitoring read may trigger Provider traffic or synchronization.

**Acceptance**

- operators can identify never-synchronized, stuck, retry, failed, and exhausted Teams;
- Provider and DB failures are distinguishable;
- daily usage/progress is observable;
- metrics are exposed across Worker/API process boundaries.

### Phase 7 — Isolated Verification

All implementation tests run only with the isolated test guard:

1. `APP_ENV=test`;
2. dedicated `fover_match_test`/audit DB as approved;
3. dedicated Redis DB;
4. `SCHEDULER_ENABLED=false`;
5. `SQUAD_AUTO_SYNC_ENABLED=false` unless a specifically controlled test requires an isolated override.

Required test cases:

- concurrent duplicate Team claim;
- Worker crash during Provider fetch;
- Worker crash during persistence;
- lease expiry and stale token;
- stale Worker persistence attempt;
- manual and Auto Team-lock overlap;
- timeout/transport;
- 429 with and without Retry-After;
- 400/401/403/5xx;
- partial/missing pagination;
- invalid Player/Team identity;
- DB commit failure and rollback;
- cache invalidation failure after successful commit;
- retry fairness and exhaustion;
- dynamic population growth/shrink;
- due/overdue/never-synced disjoint categories;
- daily capacity reset/exhaustion;
- repeated complete snapshot duplicate prevention;
- Worker restart after abandoned claim;
- Phase 1 transfer evidence compatibility.

**Verification levels**

- source-level: static source/repository/migration checks;
- unit: fake in-memory/session behavior;
- transaction ownership: commit/rollback/cache ordering;
- isolated PostgreSQL integration: real SQLAlchemy/PG transaction;
- PostgreSQL concurrency: real two-session claims/advisory locks;
- Worker restart: isolated Worker process and durable claim;
- Provider: fake deterministic HTTP for most tests plus bounded real-Provider smoke verification if approved;
- Docker E2E: dedicated containers/database/Redis, no application/production mutation;
- production readiness: only after all mandatory gates pass.

No unit or mock test counts as PostgreSQL concurrency evidence.

### Phase 8 — Docker End-to-End Verification

Use only the existing dedicated isolated test environment, never application `fover_db` for mutations.

Procedure:

1. verify Docker Compose project/container identity;
2. verify isolated PostgreSQL revision and role;
3. verify Redis target and key isolation;
4. verify Worker starts with Auto Sync disabled;
5. confirm Scheduler registration;
6. enable Auto Sync only in an isolated test process/configuration;
7. seed an isolated eligible population;
8. verify claim/RUNNING/Provider/COMMITTING/SUCCESS states;
9. verify complete/empty/partial/failed outcomes;
10. verify cache commit ordering;
11. verify Worker restart stale/expired recovery;
12. verify multi-Worker duplicate prevention;
13. verify metrics;
14. clean only isolated test data/keys permitted by the guard.

No real Provider request is mandatory in the Docker fake-Provider gate. If real Provider behavior is mandatory, it must use an explicitly authorized, bounded test and dedicated target.

### Phase 9 — Production Readiness Gate

Squad Auto Sync remains disabled until:

- all Phase 0-7 mandatory gates pass;
- PostgreSQL lease/concurrency/recovery passes;
- Docker E2E passes in an isolated environment;
- no confirmed critical or high gap remains;
- daily capacity semantics are approved and verified;
- migration upgrade/downgrade/backfill passes;
- manual overlap and cache behavior pass;
- monitoring can identify stuck/failed/retry Teams;
- the user separately approves enabling the feature.

## Revised Technical File Impact Matrix

| File | Current Responsibility | Classification | Required Change | Reason | Dependencies | Tests |
|---|---|---|---|---|---|---|
| `app/services/squad_auto_sync_service.py` | batch, claim, Provider orchestration, retry and cache flow | MODIFY | separate fetch from final lock transaction; isolate Team failures; add success/retry states; dynamic remaining daily capacity | confirmed compatibility adjustments | state repository, resource lock, Provider, PlayerSyncService | unit, PG integration, concurrency, retry |
| `app/services/resource_lock.py` | zero-argument transaction-scoped Team lock helper | VERIFY ONLY | preserve API unless an actual session/lock flaw is proven | callback contract is already compatible | PostgreSQL advisory lock | lock callback, exception, contention |
| `app/repositories/team_squad_sync_state_repository.py` | claim, lease, attempt, success, stale recovery | MODIFY | explicit success state, CAS/fencing checks, terminal retry transitions, no stale commit | lifecycle correctness | migration/model, PlayerSyncService | PG claim, lease, restart |
| `app/models/team_squad_sync_state.py` | durable state/check constraints | MODIFY/VERIFY ONLY | add fields only if migration decision requires; verify status constraints | current fields mostly complete | Alembic migration | model/migration tests |
| `alembic/versions/20261202_squad_auto_sync_state.py` | Phase 2 claim/retry/lease migration | VERIFY ONLY | no change required for callback/fetch-only remediation; migration only for approved added fields | migration head and existing columns | isolated PG | upgrade/downgrade/backfill |
| `app/repositories/team_repository.py` | dynamic eligible/current-season candidate query | MODIFY/VERIFY ONLY | preserve dynamic joins; fix disjoint candidate/state handling if tests prove it | new/ineligible Team behavior | AllowedLeague, League, LeagueSeason | eligibility growth/shrink |
| `app/models/league_season.py` | season/current data | VERIFY ONLY | no Phase 2 field unless multi-current constraint is separately approved | eligibility prerequisite | LeagueSeason sync | season integrity |
| `app/services/league_season_sync_service.py` | Provider season upsert/current metadata | VERIFY ONLY | preserve NULL/multiple/current behavior; no Phase 1 redesign | eligibility dependency | LeagueSeason repository | season sync tests |
| `app/providers/player_provider.py` | complete snapshot collection | MODIFY/VERIFY ONLY | preserve `retries=0`, strengthen error category/attempt/page metadata where needed | retry and fetch separation | metadata HTTP client | timeout/pagination/429/HTTP test |
| `app/providers/base/football_api_client.py` | HTTP metadata protocol | VERIFY ONLY | no change unless diagnostics/error category is insufficient | Provider status metadata | client implementation | protocol/mocked HTTP |
| `app/services/base/football_client.py` | normal and metadata HTTP transport | MODIFY/VERIFY ONLY | keep no nested retries for Squad; preserve bounded no-retry metadata | avoid retry multiplication | Provider client | 429/5xx/timeout |
| `app/services/player_sync_service.py` | snapshot validation, Player upsert, membership orchestration | VERIFY ONLY | no business replacement; receive pre-fetched snapshot only | existing core remains authoritative | membership/transfer/repositories | snapshot core suite |
| `app/services/player_team_membership_service.py` | membership/transfer reconciliation | VERIFY ONLY | no Phase 1 change unless direct Phase 2 test proves defect | frozen transfer rules | evidence/membership repos | transfer suite |
| `app/services/scheduler.py` | one recurring Worker job/global job lock | MODIFY/VERIFY ONLY | retain job; adapt fetch/callback orchestration and batch outcome metrics | scheduler integration | Worker, resource lock | Scheduler registration/lock |
| `worker.py` | Worker startup/shutdown | VERIFY ONLY | no change unless lifecycle recovery exposes a startup dependency | existing Worker owner | scheduler | restart test |
| `scheduler_service.py` | starts shared Scheduler | VERIFY ONLY | no change unless lifecycle contract is proven inadequate | existing lifecycle | Worker/Scheduler | restart test |
| `app/services/team_service.py` | Redis/PostgreSQL Squad read | VERIFY ONLY | retain read-through fallback; no Provider trigger | cache/GET compatibility | Redis/State/Membership | cache miss/hit test |
| `app/api/admin_player_sync.py` | Manual Team lock sync | MODIFY/VERIFY ONLY | verify stale claim/generation overlap; preserve manual behavior | Manual/Auto coordination | resource lock/core Sync | overlap and cache test |
| `app/api/teams.py`, `app/api/v2/player_contracts.py` | read-only Squad APIs | VERIFY ONLY | no public schema change required | cache and DB response unchanged | TeamService | GET API tests |
| `app/monitoring.py` | Worker/API metrics | MODIFY | add state, stuck, retry, provider, daily, cache, batch metrics | approved observability | Prometheus/Worker | metrics unit/scrape |
| `app/core/config.py`, `.env.example` | feature/capacity/retry/lease settings | MODIFY | retain existing keys; document/reconcile daily semantics and add only approved keys | configuration | deployment/test guard | settings guard tests |
| `isolated_test_guard.py` | fail-closed test target validation | VERIFY ONLY | preserve fail-closed target requirements; use for all implementation verification | test isolation | dedicated DB/Redis | guard tests |

## Database Migration Plan

### Existing schema

The migration head is `20261202_squad_auto_sync`.

Existing `team_squad_sync_state` already contains the claim/lease/retry fields described by the design. The 2026-12-07 compatibility audit and read-only database check confirmed the revision in `fover_db`.

### Proposed schema

No migration is mandatory for:

- callback contract correction;
- Provider fetch separation;
- success-state source change;
- retry classification;
- batch isolation.

A migration is required only if implementation adds a durable field not already present.

Potential approved additions to evaluate:

- UTC/local capacity window identifier;
- consumed Team count for the active window;
- consumed Provider attempt count for the active window;
- claim fencing/version separate from successful generation;
- last execution duration;
- stuck/stale recovery timestamp.

The plan does not automatically choose the daily capacity table/columns. PostgreSQL state is preferred over Redis for durable capacity accounting unless a separate approved design explicitly selects Redis as a bounded cache with PostgreSQL reconstruction.

### Migration dependencies

- migration revision must descend from `20261202_squad_auto_sync`;
- existing state/Player/Membership/transfer rows must remain unchanged;
- no Provider request or cache mutation may run as migration behavior;
- backfill must set nullable fields and retry counts safely;
- existing PENDING rows must remain PENDING.

### Upgrade verification

- `alembic current` equals the approved head;
- required columns/indexes/check constraints exist;
- existing rows remain readable;
- no orphan state row is created;
- no successful generation is reset.

### Downgrade considerations

- no downgrade may delete successful generations or membership history;
- added daily counters may be dropped only after all capacity enforcement code is disabled;
- preserve state rows that map to existing Phase 2 data.

### Rollback strategy

- deployment can disable Auto Sync before migration rollback;
- retain membership/Player snapshots as completed data;
- do not treat cache inconsistency as a database rollback reason;
- migration rollback is an approved maintenance operation only.

## Dynamic Capacity Calculation

The implementation must not use historical Team counts or targets.

### Variables

- `E = current eligible Team count`
- `C = refresh window days`
- `H = catch-up horizon days`
- `N = never synchronized`
- `O = overdue`
- `D = due`
- `R = retry due`
- `B = configured batch maximum`
- `DTC = remaining daily Team capacity`
- `RTR = retry reserve`
- `P_i = provider pages for Team i`
- `A_i,p = physical attempts for page p of Team i`

### Formula

```text
steady_target = CEILING(E / C)
catch_up_debt = N + O
catch_up_target = CEILING(catch_up_debt / H)
effective_target = MAX(steady_target, catch_up_target)

retry_reserve = MIN(R, CEILING(DTC * configured_retry_share))
normal_capacity = MAX(0, DTC - retry_reserve)

batch_limit = MIN(
    B,
    N + D + O + R,
    remaining_daily_capacity
)

provider_requests = SUM(P_i for selected teams)
provider_attempts = SUM(A_i,p for selected teams)
```

The remaining-daily value must exclude Teams already processed successfully or otherwise consumed for the active daily window. Provider retries and lock loss must reduce the remaining operational capacity. Provider quota conversion is not a derived API-Football credit count unless Provider documentation or an approved quota source supplies it.

### Fair selection

1. overdue;
2. never-synchronized;
3. due;
4. retry-due, limited by retry reserve;
5. stable ID/last-complete tie-break.

FAILED/EXHAUSTED Teams remain terminal and do not consume ordinary retry slots unless an approved requeue/reset operation changes their state.

## Retry and Recovery Design

`PARTIAL`, `FAILED`, `http_status`, `retry_after`, and `exception_type` are separate inputs. No single snapshot string decides retryability alone.

### State transitions

```text
PENDING -> CLAIMED -> RUNNING
RUNNING -> COMMITTING -> SUCCESS
RUNNING -> RETRY_WAIT -> PENDING (when due) or EXHAUSTED
RUNNING -> FAILED
CLAIMED | RUNNING | COMMITTING -> PENDING (expired lease)
```

### Failure ownership

- Provider outcome: Provider/Auto orchestration;
- DB persistence outcome: PlayerSync/Membership/State transaction owner;
- Redis outcome: cache only, never database rollback;
- claim stale: no new success/failure write;
- infrastructure-wide cancellation: batch stop and Worker/lease recovery.

No existing state value is removed until migration and caller analysis proves no dependency.

## Testing and Verification Strategy

### Safe environment

Tests that use the application settings must set:

- `APP_ENV=test`;
- `SCHEDULER_ENABLED=false`;
- `SQUAD_AUTO_SYNC_ENABLED=false`, except a controlled isolated test can enable it in-process;
- `DATABASE_URL` to the approved `fover_match_test`/dedicated test database;
- Redis to the approved isolated Redis DB;
- audit database variables only for their assigned audit databases.

The isolated test guard must remain fail-closed. No test may silently select `fover_db`, Redis DB 0, or shared application services.

### Required pass evidence

- Unit PASS: deterministic fake/session tests, no DB mutation.
- Transaction ownership PASS: real commit/rollback/cache call ordering and one rollback.
- PostgreSQL integration PASS: real isolated SQLAlchemy transaction/revision.
- PostgreSQL concurrency PASS: two real sessions, real advisory locks, real claims.
- Worker recovery PASS: isolated process crash/restart and durable claim.
- Provider behavior PASS: fake or bounded real Provider, complete pagination and failures.
- Docker E2E PASS: isolated database/Redis/container configuration.
- Production readiness PASS: all mandatory gates plus separate enable approval.

## Risk and Dependency Register

| ID | Risk / Dependency | Evidence | Impact | Mitigation | Blocking? |
|---|---|---|---|---|---|
| R1 | Resource lock is transaction-scoped | `app/services/resource_lock.py:35-98` | Holding lock over Provider I/O extends DB locks | Provider outside lock; short persistence lock | **CONFIRMED BLOCKER** |
| R2 | Stale Worker persistence | claim token/generation exist but commit timing unverified | stale membership/state overwrite | validate in same persistence transaction; expected generation CAS | **CONFIRMED BLOCKER** |
| R3 | Duplicate claims | row claim is source-implemented | double Provider/persistence cost | preserve row-lock claim plus global lock and real two-Worker test | MEDIUM until verified |
| R4 | Provider quota unknown | design has no external quota source | request storms or missed cycles | dynamic attempts budget, configurable ceiling, no fixed credit conversion | **CONFIRMED DEPENDENCY** |
| R5 | Pagination overhead | collector returns actual pages/attempts | Team capacity underestimates requests | include `P_i`/`A_i,p` in provider estimate | MEDIUM |
| R6 | Retry backlog can starve normal work | retry share exists but terminal classification weak | never-synchronized Teams remain behind | retry reserve/fair selection/terminal FAILED handling | **CONFIRMED GAP** |
| R7 | LeagueSeason current data | eligible join requires exact current row | zero or wrong eligibility | LeagueSeason read/maintain and validate; current query is prereq | **CONFIRMED DEPENDENCY** |
| R8 | Migration compatibility | head is 20261202; existing state may contain rows | migration/backfill/data loss | verify upgrade/downgrade and preserve generations | MEDIUM |
| R9 | Test isolation | guard requires test environment and dedicated targets | accidental shared DB writes | fail-closed guard, target verification, no fallback | **CONFIRMED BLOCKER** |
| R10 | Worker crash recovery | lease recovery source exists | abandoned claim can block Team | real crash/restart test and stale CAS | **CONFIRMED VERIFICATION GAP** |
| R11 | Manual Sync overlap | both use Team advisory lock | stale Auto commit or duplicate sync | real overlap test and successful-generation revalidation | MEDIUM until verified |
| R12 | Redis cache stale after commit | cache invalidation is best effort | API can serve stale cache until TTL | keep DB fallback on miss; approved cache repair/retry only | LOW/MEDIUM |

## Rollback Strategy

### Application rollback

- leave or set `SQUAD_AUTO_SYNC_ENABLED=false`;
- stop future Scheduler batches;
- do not delete state/membership/Player/transfer records;
- retain successful generations and completed snapshots;
- stale/expired claims are recovered by the existing or revised stale-lease logic.

### Migration rollback

- apply only through an approved maintenance procedure;
- verify implementation code compatible with prior schema first;
- preserve existing state and generation fields;
- never rollback a schema merely to repair Redis/cache inconsistency.

### Redis rollback

- Redis is not authoritative;
- no DB transaction is rolled back solely because cache invalidation fails;
- use TTL/read-through PostgreSQL or an approved post-commit invalidation retry.

## Acceptance Criteria

The revised plan uses the following evidence levels:

- **IMPLEMENTATION COMPLETE:** source changes exist and old behavior is preserved.
- **UNIT TEST PASS:** deterministic unit suite passes in fail-closed test environment.
- **INTEGRATION TEST PASS:** isolated PostgreSQL/Redis test passes.
- **POSTGRESQL CONCURRENT PASS:** real claim/advisory-lock/stale-worker test passes.
- **WORKER RECOVERY PASS:** real isolated crash/restart test passes.
- **DOCKER E2E PASS:** isolated Docker containers/services complete the controlled procedure.

Before enabling Auto Sync, the following are mandatory:

1. Phase 0 baseline;
2. Phase 1 Resource Lock/transaction architecture;
3. Phase 2 durable state;
4. Phase 3 complete snapshot/persistence;
5. Phase 4 retry/recovery;
6. Phase 5 daily capacity;
7. isolated PostgreSQL concurrency;
8. Worker recovery;
9. Docker E2E;
10. separate production enable approval.

## Production Readiness Gate

**FAIL** until:

- no confirmed critical data-integrity/lease fencing gap remains;
- Provider fetch is outside DB lock/transaction;
- success and retry state transitions pass real PostgreSQL tests;
- per-Team failure isolation passes;
- dynamic daily capacity is verified;
- LeagueSeason eligibility is isolated and verified;
- real two-Worker, stale-worker, crash/restart, Manual overlap, and cache tests pass;
- test guard proves no application/production DB or Redis mutation;
- migration upgrade/downgrade/backfill passes.

No production deployment or Auto Sync enablement is authorized by this plan.

## Open Decisions Requiring User Approval

The following decisions cannot be safely resolved from current source evidence:

1. **Daily capacity accounting storage and timezone**
   - Option A: PostgreSQL daily-window counter/table.
   - Option B: no persisted daily accounting, with `operational_daily_capacity` explicitly renamed/documented as per-batch/per-run.
   - Consequences: option A adds migration and concurrency ownership; option B can repeat the 50-Team ceiling each hourly run.
   - Recommended: option A, subject to migration approval.

2. **Lease duration and renewal**
   - Option A: fixed lease with conservative 900-second default and stale snapshot rejection.
   - Option B: lease renewal with fencing-version increment.
   - Consequences: renewal adds complexity and must not permit stale workers to renew newer owners.
   - Recommended: fixed lease for the first implementation only if measured pagination/commit duration fits safely.

3. **Provider quota ceiling**
   - Option A: local attempt/page ceiling only.
   - Option B: external Provider budget integration.
   - Consequences: no existing Provider quota API or credit conversion is verified.
   - Recommended: local dynamic ceiling only; do not claim API-Football quota protection.

4. **Terminal reset/requeue policy for FAILED/EXHAUSTED**
   - Option A: operator/admin manual reset.
   - Option B: time-based/eligibility-based requeue.
   - Consequences: automatic requeue may reactivate permanent configuration failures; manual reset requires an owner.
   - Recommended: default terminal no requeue until explicit code-reviewed reset or eligibility change policy.

5. **Success status**
   - Option A: set existing `SUCCESS` status after commit and preserve `SUCCESS_EMPTY` in `last_attempt_outcome`.
   - Option B: add `SUCCESS_EMPTY` status through migration.
   - Consequences: option A reuses existing state vocabulary; option B requires migration/caller updates.
   - Recommended: option A.

6. **Daily capacity migration scope**
   - Option A: add separate table/columns.
   - Option B: use existing Team state plus batch/window process state.
   - Consequences: a separate table may provide cleaner window/metrics ownership but increases migration scope.
   - Recommended: open until current database role/usage needs are measured.

## Legacy Original Phase Sections — Superseded

The original Phase 1–10 implementation breakdown and the later file/phase detailed sections remain historical context only. They are superseded by the compatibility-revised sections above where they conflict, especially for:

- Provider fetch inside a database transaction;
- true/daily capacity interpretation;
- success lifecycle state;
- retry classification;
- stale claim fencing;
- batch exception isolation.

Do not implement directly from the superseded legacy sections without revisiting the compatibility revisions.

### Phase 1 - Persistence and State Foundation

**Objective**

Make retry, lease, claim, and attempt state durable in PostgreSQL.

**Scope**

Extend `team_squad_sync_state`, not a second queue table.

**Likely database changes**

Add fields:

| Field | Type | Purpose |
|---|---|---|
| `sync_status` | varchar | PENDING, CLAIMED, RUNNING, COMMITTING, RETRY_WAIT, FAILED, EXHAUSTED |
| `next_retry_at` | timestamptz nullable | retry due time |
| `retry_count` | integer default 0 | bounded retry |
| `lease_owner` | varchar nullable | Worker identity |
| `lease_expires_at` | timestamptz nullable | stale lease recovery |
| `claim_token` | uuid nullable | CAS/fencing |
| `last_error_category` | varchar nullable | 429, timeout, 5xx, partial, identity, database |
| `last_provider_attempt_count` | integer nullable | actual HTTP attempts |
| `last_page_count` | integer nullable | returned/attempted page count |

Keep existing fields unchanged.

**Required constraints**

- status check constraint;
- `retry_count >= 0`;
- `last_provider_attempt_count >= 0`;
- `last_page_count >= 0`;
- application-level consistency for RUNNING/COMMITTING lease fields;
- claim token/lease owner uniqueness at the Team row level.

**Required indexes**

- `(sync_status, lease_expires_at)`
- `(next_retry_at)`
- `(last_complete_at)`

No index is required for never-synchronized Teams solely in the state table. That category uses `LEFT JOIN`.

**Likely source files**

- MODIFY `app/models/team_squad_sync_state.py`
- MODIFY `app/repositories/team_squad_sync_state_repository.py`
- CREATE one Alembic revision
- MODIFY model/repository tests

**Backfill**

Existing rows:

- `sync_status=PENDING`
- `retry_count=0`
- `next_retry_at=NULL`
- `lease_owner=NULL`
- `lease_expires_at=NULL`
- `claim_token=NULL`
- existing successful generation and timestamps remain unchanged.

Missing state rows remain missing and are selected as never-synchronized.

**Implementation tasks**

- add fields and constraints;
- add state transitions;
- add atomic state claim/finalize helpers;
- add stale lease recovery;
- add attempt/page count methods;
- add migration upgrade/downgrade tests.

**Required tests**

- existing state preserved;
- missing-state default behavior;
- status constraints;
- stale lease recovery;
- claim token mismatch;
- migration upgrade/downgrade.

**Failure risks**

- migration lock duration;
- status mismatch;
- stale existing rows;
- unbounded index migration.

**Rollback**

- migration downgrade in isolated DB;
- feature stays disabled until migration approved;
- no membership or successful generation changes;
- no production data mutation by tests.

**Acceptance gate**

- migration passes isolated DB upgrade/downgrade;
- existing successful generations remain equal;
- existing last-attempt/outcome fields remain intact;
- stale claim recovery unit tests pass;
- no source runtime behavior changes.

**Stop condition**

Stop if migration verification fails or existing row/backfill behavior is unsafe.

### Phase 2 - Atomic Team Claim and Worker Lease

**Objective**

Prevent duplicate or stale Team execution across Workers.

**Scope**

Add a durable claim mechanism around the existing Squad flow.

**Implementation tasks**

- create claim token with worker identity;
- atomically claim one eligible Team row;
- set `CLAIMED` and lease expiry;
- transition `CLAIMED -> RUNNING`;
- validate claim before Provider fetch;
- validate Team advisory lock immediately before commit;
- validate claim token and lease in commit transaction;
- add stale lease recovery;
- add claim release on success/failure;
- prevent stale Worker commit.

**PostgreSQL claim SQL**

The implementation should use a row lock or CAS condition equivalent to:

```sql
UPDATE team_squad_sync_state
SET sync_status = 'CLAIMED',
    lease_owner = :owner,
    lease_expires_at = :lease_expires_at,
    claim_token = :claim_token
WHERE team_id = :team_id
  AND (
    sync_status IN ('PENDING', 'RETRY_WAIT')
    OR lease_expires_at <= now()
  );
```

Missing state rows require `INSERT ON CONFLICT` followed by claim CAS, or equivalent repository logic.

**Concurrency**

- use Team state row as claim source;
- use canonical Team lock for manual/Auto sync;
- use global job advisory lock for only one Squad batch owner;
- do not rely on APScheduler `max_instances=1` for multiple Workers.

**Lease renewal**

Lease renewal is not required for the initial implementation unless a measured page/batch operation can exceed the lease duration. The implementation may use a fixed lease and reject stale Workers. If renewal is added later, it must increment/change fencing information and cannot reset a stale/expired claim.

**Required tests**

- two Workers claim one Team;
- one claim succeeds;
- lease expiry reclaim;
- stale claim token commit rejection;
- Manual Sync lock conflict;
- Worker crash before/after Provider fetch;
- database commit after lease expiry.

**Failure risks**

- lease too short;
- missing CAS at commit;
- stale Worker can commit;
- expired claim reclaimed and old Worker continues locally.

**Rollback**

- disable Auto job;
- stale claims expire naturally;
- no membership mutation from stale state;
- no migration rollback until isolated verification.

**Acceptance gate**

- only one Worker finalizes a Team;
- stale token cannot advance generation;
- Manual and Auto Team lock coordinate;
- lease recovery leaves no permanent `RUNNING` backlog.

**Stop condition**

Stop if atomic claim or final CAS cannot be verified in isolated PostgreSQL.

### Phase 3 - Dynamic Eligibility and Backlog

**Objective**

Discover eligible Teams and produce a disjoint backlog.

**Scope**

Add a repository/service query using existing `Team`, `AllowedLeague`, `League`, `LeagueSeason`, and state tables.

**Selection tasks**

- derive eligible population;
- classify never-synchronized;
- classify fresh/due/overdue;
- classify retry due;
- exclude running;
- exclude ineligible;
- assign exactly one category;
- stable `team_id` ordering.

**Priority**

1. overdue;
2. never synchronized;
3. due;
4. retry due;
5. fresh excluded.

**Disjoint count**

```text
backlog = never_synced + due + overdue + retry_due
```

Each row must belong to one category to prevent duplicate counting.

**Likely source files**

- MODIFY `app/repositories/team_repository.py`
- MODIFY or CREATE Squad state repository methods
- CREATE `app/services/squad_auto_sync_service.py`
- MODIFY only scheduler integration in a later phase

**Required tests**

- allowed League inclusion;
- current season mismatch exclusion;
- invalid Provider ID exclusion;
- never-synced discovery;
- overdue priority;
- retry fairness;
- Team population shrink/growth;
- no Team in multiple category counts.

**Failure risks**

- `Team.active/status` assumption;
- season mismatch;
- duplicate category assignment;
- never-synced starvation;
- retry starvation.

**Rollback**

- disable selection job;
- no membership/Redis mutation;
- remove only implementation code if required.

**Acceptance gate**

- dynamic query uses current DB;
- no fixed population constants;
- categories are disjoint;
- ineligible Teams are excluded.

**Stop condition**

Stop if no approved active/supported policy can be separated from the existing verified scope rules.

### Phase 4 - Dynamic Capacity and Batch Processing

**Objective**

Calculate target/catch-up and process a configurable bounded batch.

**Capacity formulas**

```text
steady_daily_target = CEILING(eligible / refresh_days)
catch_up_debt = never_synced + overdue
catch_up_target = CEILING(catch_up_debt / catch_up_days)
effective_target = MAX(steady_daily_target, catch_up_target)
batch_target = MIN(configured_batch_size,
                    effective_target_remaining,
                    backlog_remaining)
```

**Batch tasks**

- calculate eligible population;
- calculate backlog;
- calculate shortfall;
- calculate cycle feasibility;
- apply batch size;
- apply retry share;
- process sequentially;
- continue after single-Team failure;
- record batch metrics.

**Configurable values**

- refresh days;
- batch size;
- catch-up horizon;
- retry share;
- local operational daily capacity;
- job interval;
- lease duration.

**One-page Provider baseline**

```text
one Team = one HTTP attempt
two pages = two HTTP attempts
N pages = N HTTP attempts
```

Retry attempts add actual attempts.

Do not calculate API-Football credit cost.

**Required tests**

- dynamic eligible population;
- 7-day formulas;
- catch-up debt;
- shortfall;
- batch limit;
- retry slot limit;
- Team count versus HTTP attempt separation.

**Failure risks**

- population changes during selection;
- target and backlog inconsistency;
- batch overrun;
- failure consumed Team slots.

**Acceptance gate**

- no fixed 133/19/300 values;
- formula is source-verifiable;
- shortfall is reported;
- no entire retry backlog consumes batch.

**Stop condition**

Stop if actual operational capacity or lease duration cannot be safely configured.

### Phase 5 - Retry and HTTP 429 Handling

**Objective**

Classify failures and schedule bounded retries without nested retry multiplication.

**HTTP implementation**

Recommended Squad change:

- use `get_with_metadata(..., retries=0)` for one controlled HTTP attempt;
- inspect status, payload, `Retry-After`, and diagnostic;
- pass page and attempt results to Squad state.

Alternative:

- retain `get()` and account for up to three attempts inside existing HTTP client.

This plan does not choose Provider quota or credit behavior.

**Retry policy**

Retryable:

- network and timeout
- HTTP 429
- HTTP 5xx
- missing/partial pagination
- transient database failure

Non-retryable:

- invalid local/Provider Team
- mismatched Team
- invalid/malformed Player identity
- permanent identity conflict

**Backoff**

Use exponential, configurable backoff. Exact defaults remain pending pre-implementation verification.

**Required tests**

- 429 with Retry-After;
- 429 without Retry-After;
- 5xx;
- timeout;
- page failure;
- nonretryable identity;
- retry exhaustion;
- no nested retry multiplication;
- actual attempt count.

**Failure risks**

- repeated 429 storm;
- nested retries;
- retry count undercount;
- repeated failed Team starvation.

**Acceptance gate**

- 429 respects Retry-After or bounded backoff;
- retry count is physical attempt-aware;
- one batch continues after one Team fails;
- exhausted Teams stop normal retry selection.

**Stop condition**

Stop if HTTP metadata cannot be safely integrated or nested retries cannot be bounded.

### Phase 6 - Squad Snapshot and Atomic Commit

**Objective**

Integrate Provider fetch and complete snapshot commit with existing sync core.

**Implementation tasks**

- claim Team;
- fetch Provider pages outside DB transaction;
- validate complete/empty/partial/failed outcomes;
- revalidate lease and claim;
- acquire existing Team advisory lock;
- open transaction;
- revalidate generation/token;
- call existing `PlayerSyncService.sync_team_squad()`;
- preserve existing membership/transfer integration;
- commit once;
- invalidate Redis after commit;
- finish claim.

**No source modifications**

The existing `PlayerSyncService` should remain responsible for Player, snapshot, membership, and state behavior.

Only orchestration code should add claims and retry state.

**Required tests**

- complete snapshot commit;
- empty snapshot commit;
- partial snapshot no commit;
- failed snapshot no commit;
- identity mismatch no commit;
- transfer pending behavior;
- Team A reappearance;
- DB rollback;
- cache invalidation after commit only;
- Redis invalidation failure.

**Failure risks**

- stale Worker commit;
- Provider fetch inside DB lock;
- partial snapshot membership change;
- Redis invalidation during uncommitted state.

**Acceptance gate**

- only complete/empty advances generation;
- membership changes commit atomically;
- stale claim cannot commit;
- Redis invalidates only after commit.

**Stop condition**

Stop on snapshot/transfer or commit integrity failure.

### Phase 7 - Scheduler and Worker Integration

**Objective**

Run one Squad batch job in the existing Worker scheduler.

**Likely source**

- MODIFY `app/services/scheduler.py`
- MODIFY `app/core/config.py` if settings are added
- MODIFY `scheduler_service.py` only if existing lifecycle requires it
- DO NOT modify existing job intervals

**Job behavior**

- new unique APScheduler job ID;
- `max_instances=1`;
- global PostgreSQL session advisory lock;
- process batch;
- coalescing/misfire policy only if explicitly approved;
- no separate Scheduler.

**Required tests**

- job registration;
- lock unavailable skip;
- global lock release;
- multiple Worker processes;
- previous batch still active;
- job misfire behavior;
- existing Scheduler jobs remain registered.

**Acceptance gate**

- existing unrelated schedules unchanged;
- API process does not own Scheduler;
- Worker duplicate batch skip works;
- per-Team claim remains final duplicate guard.

**Stop condition**

Stop if global lock or existing Scheduler lifecycle conflicts with multi-Worker behavior.

### Phase 8 - Admin Manual Sync Compatibility

**Objective**

Coordinate Manual and Auto sync.

**Likely source**

- `app/api/admin_player_sync.py`
- `app/services/resource_lock.py`
- new Auto claim service

**Behavior**

- retain existing authorization;
- retain existing response behavior;
- acquire existing Team lock;
- if Manual lock succeeds, Auto cannot commit concurrently;
- stale Auto claim rejects commit after Manual refresh;
- Manual refresh advances successful generation and freshness.

**Required tests**

- Manual overlap;
- lock contention;
- stale Auto completion;
- Manual success then Auto claim skip;
- cache invalidation.

**Acceptance gate**

- no same-Team concurrent sync;
- existing response codes remain compatible;
- Manual remains available.

**Stop condition**

Stop if claim CAS cannot coordinate with existing Team lock.

### Phase 9 - Monitoring and Operational Visibility

**Objective**

Expose eligibility, backlog, Provider attempt, lease, and capacity state.

**Existing metrics**

Reuse:

- `fover_provider_requests_total`
- `fover_provider_request_duration_seconds`
- `fover_provider_retries_total`

Evidence:

- `app/monitoring.py:117-132`

**Proposed Squad metrics**

- eligible Teams;
- never-synchronized Teams;
- fresh/due/overdue Teams;
- pending/retry/running/exhausted Teams;
- successful/failed/partial snapshots;
- HTTP attempts;
- page count;
- retry count;
- 429 count;
- lease expirations;
- stale commit rejections;
- projected cycle completion;
- capacity shortfall.

**Structured logs**

Include Team ID, claim token hash, page count, attempt count, outcome, retry delay, and lease expiry.

**Required tests**

- metric labels;
- counter increments;
- no Provider call caused by monitoring;
- batch summary.

**Acceptance gate**

- operator can identify backlog and shortfall;
- no duplicate Provider metric semantics;
- monitoring works across Worker/API process boundaries.

### Phase 10 - Final Integration and Regression

**Objective**

Run the complete isolated verification suite.

**Required coverage**

- dynamic discovery;
- 7-day feasibility;
- batch limit;
- retry/429;
- pagination;
- claim concurrency;
- lease expiration;
- Worker crash;
- atomic commit;
- partial safety;
- empty snapshot;
- transfer preservation;
- Redis post-commit;
- GET read-only;
- Manual compatibility;
- Scheduler regression.

**Acceptance gate**

- isolated suite passes;
- no production DB target;
- no Provider calls;
- no source diff beyond approved implementation;
- no existing suites regress.

## 7. Database and Migration Plan

**Migration ordering**

1. add migration state fields;
2. backfill existing rows;
3. add indexes;
4. add constraints;
5. verify upgrade;
6. verify downgrade.

**No production migration**

No migration is applied in this plan.

Production migration requires separate explicit approval.

**Compatibility**

The application must deploy after migration or use feature disabled until migration exists.

## 8. Worker Lease and Claim Plan

The implementation uses:

- PostgreSQL as source of truth;
- durable Team state row;
- UUID claim token;
- lease owner;
- lease expiry;
- Team advisory lock;
- final CAS at commit;
- stale claim recovery.

No Redis claim or lease is used.

## 9. Dynamic Eligibility and Backlog Plan

Eligibility is a PostgreSQL query using:

- allowed League;
- League/season current context;
- Provider Team identity;
- no invented Team active flag.

The backlog is disjoint by category.

## 10. Dynamic Capacity and Batch Plan

Capacity calculations remain dynamic.

Provider request cost:

- actual pages;
- actual attempts;
- retry overhead;
- no 931 estimate.

No Shared Provider Quota Manager is introduced.

## 11. Retry and HTTP 429 Plan

The implementation must:

- stop Squad nested retries;
- use metadata where approved;
- respect 429 `Retry-After`;
- apply bounded exponential backoff;
- count every actual attempt;
- stop infinite retry cycles.

## 12. Squad Snapshot and Atomic Commit Plan

The existing `sync_team_squad()` remains the snapshot write core.

The orchestration layer:

- claims;
- fetches;
- revalidates;
- invokes existing core;
- finalizes claim;
- invalidates Redis.

No transfer or membership logic is duplicated.

## 13. Transfer Handling Phase 1 Integration

Preserve:

- PENDING evidence;
- two distinct Team A generations;
- reappearance cancellation;
- seven-day lazy expiry;
- withholding ordinary omission closure;
- atomic closure/creation;
- historical preservation;
- exact identity.

Only complete/empty snapshots can enter this workflow.

## 14. Scheduler and Worker Integration

One new recurring job may be registered in `LiveUpdateScheduler`.

Existing intervals remain unchanged.

Existing unrelated APScheduler job behavior remains unchanged.

The API process does not become a Scheduler owner.

## 15. Admin Manual Sync Compatibility

Manual sync retains existing endpoint and authorization.

Manual and Auto share:

- existing Team advisory lock;
- claim/fencing state;
- final snapshot integrity.

## 16. Monitoring and Metrics

Reuse existing Provider metrics.

Add only Squad operational metrics not already represented.

No metric query or dashboard update should send Provider traffic.

## 17. File Impact Matrix

| File | Change Type | Planned Responsibility | Dependency | Test Coverage |
|---|---|---|---|---|
| `app/models/team_squad_sync_state.py` | MODIFY | Add claim/retry/lease fields | Migration | Model/migration tests |
| `app/repositories/team_squad_sync_state_repository.py` | MODIFY | Claim, retry, lease, success/attempt methods | Model | Unit/PostgreSQL tests |
| `alembic/versions/*squad_auto_sync*.py` | CREATE | State extension migration | Migration verification | Upgrade/downgrade |
| `app/repositories/team_repository.py` | MODIFY | Eligible/due/backlog queries | Allowed League/season | Eligibility tests |
| `app/services/squad_auto_sync_service.py` | CREATE | Selection, claim, batch, capacity, recovery | State repository, existing Sync core | Unit/PostgreSQL/scheduler |
| `app/providers/player_provider.py` | MODIFY only if metadata fetch adopted | Page/attempt accounting | HTTP metadata client | Pagination/429 tests |
| `app/services/base/football_client.py` | MODIFY only if approved | Metadata-aware bounded retry support | Existing provider classes | HTTP client tests |
| `app/providers/base/football_api_client.py` | VERIFY/possibly MODIFY | Protocol metadata signature | Player/Squad provider | Interface tests |
| `app/services/player_sync_service.py` | MODIFY only if claim/attempt result integration needs it | Preserve core snapshot transaction | membership/transfer | Squad tests |
| `app/services/player_team_membership_service.py` | NO CHANGE | Existing complete snapshot transfer rules | existing evidence repositories | transfer suite |
| `app/services/resource_lock.py` | VERIFY ONLY | Existing Team lock | PostgreSQL | lock tests |
| `app/services/scheduler.py` | MODIFY | Register and execute one Squad job | Squad service | scheduler tests |
| `worker.py` | NO CHANGE | Existing Worker lifecycle | Scheduler | Worker tests |
| `scheduler_service.py` | NO CHANGE unless lifecycle method changes | Scheduler start/stop | Scheduler | scheduler runtime |
| `app/api/admin_player_sync.py` | MODIFY/VERIFY | Manual overlap coordination | claim state, Team lock | Admin Sync tests |
| `app/services/team_service.py` | NO CHANGE | GET cache/PostgreSQL behavior | Redis/State | Squad read tests |
| `app/api/teams.py` | NO CHANGE | Read-only Squad GET | Team service | API tests |
| `app/monitoring.py` | MODIFY | Add Squad operational metrics | implementation state | metrics tests |
| `grafana/dashboards/fover-backend-monitoring.json` | VERIFY/OPTIONAL MODIFY | Display Squad backlog/shortfall | metrics | dashboard validation |
| `tests/test_player_provider_squad_snapshot.py` | MODIFY | Pagination/attempt accounting | Provider | unit |
| `tests/test_squad_membership_sync.py` | MODIFY | orchestration/core integration | Sync/State | unit |
| `tests/test_squad_photo_sync.py` | MODIFY | Manual compatibility | Admin/Sync | unit |
| `tests/test_resource_lock.py` | MODIFY/VERIFY | Team lock behavior | lock implementation | unit |
| `tests/test_team_squad_postgres_reads.py` | MODIFY/VERIFY | GET behavior | Team service | unit |
| `tests/test_team_scheduler_hardening.py` | MODIFY | global job lock behavior | Scheduler | unit |
| transfer test suite | VERIFY ONLY | frozen rules | existing implementation | transfer suites |

## 18. Dependency Graph

```text
Isolated DB
  -> migration/model
  -> repository state methods
  -> eligibility repository
  -> claim/lease service
  -> Provider metadata/result accounting
  -> existing PlayerSyncService
  -> membership/transfer core
  -> Redis invalidation
  -> Scheduler job
  -> monitoring
  -> integration tests
```

Blocking dependencies:

- migration before state repository;
- state repository before claim service;
- claim service before Scheduler;
- HTTP metadata before retry accounting;
- isolated PostgreSQL before concurrency approval.

Independent tasks:

- migration tests;
- eligibility unit tests;
- monitoring;
- documentation.

## 19. Isolated Test Database Strategy

Use a dedicated database separate from production and local application database.

Existing tests demonstrate URL verification patterns:

- `TEST_DATABASE_URL`
- `INJURY_AUD02_TEST_DATABASE_URL`
- `TRANSFER_AUDIT_TEST_DATABASE_URL`

The Squad implementation should use a dedicated `SQUAD_AUTO_SYNC_TEST_DATABASE_URL` and require the database name to be explicitly isolated.

Test setup must:

- reject production-style host/database names;
- verify `current_database()` before mutation;
- use a transaction/read-only preflight;
- clean or recreate only isolated fixtures;
- never use `DATABASE_URL` unless positively verified as isolated;
- run migration upgrade/downgrade in isolation;
- execute concurrency tests in separate sessions.

No implementation test may mutate the production database.

## 20. Test and Regression Matrix

| Area | Required Test |
|---|---|
| eligibility | allowed League, current season, Provider ID |
| population | growth, shrink, never-synced |
| backlog | disjoint category, overdue priority |
| capacity | 7-day formula, catch-up, shortfall |
| provider | one page, two page, N page |
| retry | timeout, 429, 5xx, identity, exhaust |
| claim | two Workers, stale token, lease expiry |
| batch | sequential, failure isolation, batch limit |
| commit | complete, empty, partial, rollback |
| transfer | PENDING, cancellation, confirmation, omission |
| Redis | success commit invalidation, failure no invalidation |
| manual | overlap, lock conflict, stale claim |
| Scheduler | registration, lock skip, existing job preservation |
| migration | upgrade/downgrade/backfill |

## 21. Phase Acceptance Gates

Each phase follows:

1. objective;
2. scope;
3. files;
4. database impact;
5. dependencies;
6. implementation tasks;
7. required tests;
8. failure risks;
9. rollback;
10. acceptance;
11. stop condition.

No later phase should begin after a failed gate.

## 22. Deployment Plan

Production deployment, when separately approved:

1. apply migration during an approved window;
2. verify upgrade and existing data;
3. deploy API and Worker compatible application versions;
4. keep Auto Sync disabled;
5. verify metrics and state;
6. enable one Worker batch job;
7. monitor backlog and HTTP attempts;
8. expand batch/cadence only after observed evidence.

No production migration or service restart is included in this plan.

## 23. Rollback Plan

Application rollback:

- disable Auto Sync feature flag;
- stop future batch execution;
- retain existing successful states;
- do not roll back successful membership snapshots blindly.

Migration rollback:

- only in an approved maintenance procedure;
- downgrade only after verifying no implementation fields are in use;
- preserve existing successful generation fields.

Redis rollback:

- no database rollback solely for cache invalidation failure;
- clear or expire cache only through approved post-deployment operation.

## 24. Evidence Gaps and Verification Tasks

| Gap | Classification | Required verification |
|---|---|---|
| actual pagination distribution | PRE-IMPLEMENTATION VERIFICATION | existing logs or isolated Provider evidence |
| retry frequency | PRE-IMPLEMENTATION VERIFICATION | metrics/log distribution |
| Provider quota/credit | IMPLEMENTATION BLOCKER for capacity approval | verified plan and credit information |
| lease duration | PRE-IMPLEMENTATION VERIFICATION | page/commit timing |
| batch/cadence defaults | CONFIGURABLE VALUE | production-safe operator setting |
| catch-up horizon | CONFIGURABLE VALUE | approved backlog policy |
| retry count/backoff | CONFIGURABLE VALUE | test and operational evidence |
| active/supported field | PRE-IMPLEMENTATION VERIFICATION | confirm no existing field or approve separate schema change |

## 25. Risks and Mitigations

| Risk | Mitigation |
|---|---|
| stale Worker commit | claim token + lease + final CAS |
| two Workers claim Team | PostgreSQL atomic claim |
| retry storm | bounded retries and retry share |
| 429 | metadata and Retry-After |
| pagination cost | actual page/attempt accounting |
| unachievable refresh | shortfall reporting |
| no active flag | do not invent one |
| Redis stale cache | invalidate post-commit only |
| transfer regression | reuse existing membership core |
| migration failure | isolated upgrade/downgrade |
| scheduler overlap | existing lock plus global batch lock |

## 26. Final Implementation Readiness Verdict

**Verdict: IMPLEMENTATION PLAN READY WITH PRE-IMPLEMENTATION GATES**

The plan is complete and follows the approved final design.

Implementation is blocked only until:

- isolated test database strategy is provisioned;
- actual pagination/retry evidence is reviewed;
- operational lease/batch/catch-up values are set;
- Provider/credit evidence is supplied if Provider capacity approval is required.

These gates do not require changing the approved architecture.
