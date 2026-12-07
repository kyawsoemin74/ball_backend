# Player Squad Auto Sync — Design-to-Code Compatibility Audit

**Audit date:** 2026-12-07
**Mode:** Read-only source, Git, Docker, PostgreSQL, Redis, and documentation inspection
**Final verdict:** COMPATIBLE WITH ADJUSTMENTS

## 1. Executive Summary

The Phase 2 implementation is materially compatible with the existing Squad synchronization architecture:

- it reuses `PlayerProvider.collect_team_squad()`;
- it reuses `PlayerSyncService.sync_team_squad()`;
- it reuses `PlayerTeamMembershipService.record_complete_squad()` and transfer evidence reconciliation;
- it reuses the existing `"player_squad_photo"` Team advisory-lock identity;
- it reuses Redis as cache-only data and PostgreSQL as the durable source of truth;
- it does not introduce a second Worker or a shared Provider quota manager.

The current worktree has a substantial uncommitted implementation. Core Phase 2 files such as `app/services/squad_auto_sync_service.py`, its repository, model, and migration are currently untracked. This means the implementation is present in the worktree but is not yet in Git HEAD.

The approved Design and current code are **compatible with adjustments**, not fully compatible. The principal blockers and adjustments are:

1. `run_with_resource_lock()` is an established zero-argument, transaction-scoped callback helper. The current Auto Sync call site now uses a zero-argument closure and closes over the active `AsyncSession`, so the previous callback `TypeError` is structurally fixed.
2. Provider collection is intentionally inside the per-Team lock/callback in the current Step 1 fix. This differs from the approved Design, which requires Provider fetch outside the database transaction. A safe compatibility adjustment must fetch outside the Team advisory-lock transaction while retaining the claim/lease/generation fencing contract.
3. The “daily” capacity setting is not implemented as remaining daily capacity. It is used as a per-batch limit, so the configured 50-Team value can be applied every scheduled invocation.
4. Successful state recording does not set `sync_status='SUCCESS'`; it returns successful state to `PENDING`.
5. Retry classification is still coarse: every `PARTIAL` or `FAILED` snapshot is retryable.
6. Real PostgreSQL advisory-lock concurrency, stale-Worker commit fencing, real Worker dispatch, and real Provider behavior are not verified.

## 2. Audit Scope and Safety Confirmation

The audit did not modify source, tests, configuration, environment, database records, Redis data, Docker configuration, or runtime state.

Read-only operations performed:

- inspected Git branch, HEAD, status, diffs, and relevant files;
- read all required design/report documents;
- inspected Docker container and Compose status;
- ran PostgreSQL `SET TRANSACTION READ ONLY` eligibility/revision/state queries;
- read Redis DB 0 `DBSIZE`;
- read the local Worker metrics endpoint from inside the Worker container;
- attempted the previously documented focused pytest command, but the isolated-test guard stopped collection because `APP_ENV=test` was not set.

No migration, synchronization, Provider request, cache mutation, database mutation, container restart, or Scheduler trigger was performed.

Pre-existing worktree changes were preserved.

## 3. Documents Reviewed

All required documents exist.

1. [`PLAYER_SQUAD_AUTO_SYNC_FINAL_TECHNICAL_DESIGN.md`](./PLAYER_SQUAD_AUTO_SYNC_FINAL_TECHNICAL_DESIGN.md)
2. [`PLAYER_SQUAD_AUTO_SYNC_IMPLEMENTATION_PLAN.md`](./PLAYER_SQUAD_AUTO_SYNC_IMPLEMENTATION_PLAN.md)
3. [`PLAYER_SQUAD_AUTO_SYNC_COMPLETE_GAP_AUDIT.md`](./PLAYER_SQUAD_AUTO_SYNC_COMPLETE_GAP_AUDIT.md)
4. [`PLAYER_SQUAD_AUTO_SYNC_STEP_1_RUNTIME_BLOCKER_FIX_REPORT.md`](./PLAYER_SQUAD_AUTO_SYNC_STEP_1_RUNTIME_BLOCKER_FIX_REPORT.md)
5. [`PLAYER_SQUAD_AUTO_SYNC_EXISTING_DOCKER_END_TO_END_VERIFICATION_REPORT.md`](./PLAYER_SQUAD_AUTO_SYNC_EXISTING_DOCKER_END_TO_END_VERIFICATION_REPORT.md)
6. [`PLAYER_SQUAD_AUTO_SYNC_LOCAL_RUNTIME_VERIFICATION_REPORT.md`](./PLAYER_SQUAD_AUTO_SYNC_LOCAL_RUNTIME_VERIFICATION_REPORT.md)
7. [`PLAYER_MASTER_COMPLETE_IMPLEMENTATION_AUDIT.md`](./PLAYER_MASTER_COMPLETE_IMPLEMENTATION_AUDIT.md)

The Step 1 report was treated as historical evidence, not proof. It explicitly disclaims real PostgreSQL and real Worker verification.

## 4. Git/Worktree Baseline

- current branch: `old-working`
- HEAD: `767774d` (`Injuries`)
- branch worktree contains extensive pre-existing modifications and untracked files.

Relevant current committed/uncommitted state:

### Core Phase 2 committed or tracked changes

The tracked diff adds:

- Squad Auto Sync settings in [`app/core/config.py`](../app/core/config.py#L43);
- dynamic eligibility methods in [`app/repositories/team_repository.py`](../app/repositories/team_repository.py#L17);
- scheduler registration and global batch-lock code in [`app/services/scheduler.py`](../app/services/scheduler.py#L525);
- Auto Sync lock/callback unit coverage in [`tests/test_resource_lock.py`](../tests/test_resource_lock.py#L390).

The HEAD baseline does not include the Phase 2 implementation files unless they are present because of untracked worktree additions.

### Relevant untracked implementation

The following files are present but not tracked:

- `app/services/squad_auto_sync_service.py`
- `app/models/team_squad_sync_state.py`
- `app/repositories/team_squad_sync_state_repository.py`
- `alembic/versions/20261202_squad_auto_sync_state.py`
- `tests/test_squad_auto_sync_service.py`
- `tests/test_squad_auto_sync_migration.py`
- `tests/test_team_scheduler_hardening.py`

Therefore:

- **Committed implementation:** minimal baseline/config/repository/scheduler/test changes that appear in Git diff.
- **Uncommitted implementation:** Squad orchestration, state model/repository, migration, and several tests.
- **Previously documented implementation:** the historical Step 1 fix and runtime reports describe the callback fix and verification gaps.
- **Changes not verifiable:** any runtime behavior that has not been exercised against PostgreSQL/Redis/Provider/Worker.

## 5. Current Architecture Overview

The actual lifecycle currently follows:

```text
APScheduler
  -> _sync_squad_auto_job()
  -> global PostgreSQL session advisory lock
  -> SquadAutoSyncService.run_batch()
  -> lease recovery
  -> dynamic candidate/eligibility query
  -> batch/capacity calculation
  -> per-Team row claim
  -> mark RUNNING
  -> open AsyncSession
  -> Team pg_try_advisory_xact_lock
  -> collect squad Provider snapshot
  -> revalidate claim/generation
  -> PlayerSyncService.sync_team_squad()
  -> nested membership savepoint
  -> db.commit()
  -> Redis invalidation
  -> Team advisory lock released by transaction/session
```

This differs from the approved Design in that Provider network I/O occurs after transaction-scoped Team-lock acquisition.

## 6. Resource Lock and Transaction Compatibility

### 6.1 Current resource lock

[`run_with_resource_lock()`](../app/services/resource_lock.py#L87) is zero-argument:

- accepts `operation: Callable[[], Awaitable[object]]`;
- calls `await operation()` with no arguments;
- releases scope in `finally`.

[`acquire_resource_lock()`](../app/services/resource_lock.py#L35) uses `pg_try_advisory_xact_lock(hashtextextended(..., 0))`.

This lock is transaction-scoped. The SQL executes through the supplied `AsyncSession`, and the lock is held until transaction commit/rollback or connection/session lifecycle.

`release_resource_lock()` only logs scope exit; it does not issue `pg_advisory_unlock`, because PostgreSQL xact-lock release is transaction-owned.

### 6.2 Callback contract claim

The current [`run_batch()`](../app/services/squad_auto_sync_service.py#L367) defines `sync_and_commit()` with no parameters and closes over `db`, `team_id`, `claim_token`, `claimed_generation`, and `provider_team_id`.

This is compatible with `run_with_resource_lock()` and removes the original callback-signature mismatch.

The current route-level Manual Sync closure in [`admin_player_sync.py`](../app/api/admin_player_sync.py#L59) is already zero-argument and compatible.

### 6.3 Transaction lifetime and Provider lifetime

The current callback:

1. executes the Team advisory-lock SQL;
2. holds the implicit transaction/open `AsyncSession`;
3. rechecks eligibility;
4. calls `collect_team_squad()`;
5. waits for HTTP/pagination completion;
6. revalidates claim;
7. executes Player/Membership persistence;
8. commits.

Therefore Provider fetching occurs while a database transaction/advisory-lock scope is open.

This is the reverse of the approved Design’s recommended Provider-fetch lifecycle.

### 6.4 Can Provider fetching happen outside the transaction while a Team lock remains safely held?

**Yes, but not with a transaction-scoped advisory lock held across a separate Provider session.**

A transaction-scoped PostgreSQL lock can only remain tied to the transaction that acquired it. The lock cannot be retained safely in the sessionless period while the Provider call occurs unless the same DB connection transaction remains open, which is exactly the current design and is not desirable.

The approved compatible design is:

1. claim and mark the Team RUNNING;
2. close the short claim/marking DB transaction;
3. fetch Provider pages without holding the Team advisory lock or DB transaction;
4. open a short commit transaction;
5. acquire the transaction-scoped Team advisory lock;
6. revalidate durable claim, lease, generation, eligibility, and expected snapshot;
7. persist and commit;
8. invalidate Redis after commit.

### 6.5 Does the current Resource Lock implementation support this separation?

**MODIFY**

The helper itself supports re-acquiring a lock in a short persistence transaction. It does not currently hold a lock across an external Provider phase, but it does not need to be changed if the Provider is moved outside.

No API/session changes are required in `run_with_resource_lock()` for this adjustment.

### 6.6 Smallest safe architectural adjustment

The smallest safe adjustment is orchestration-only:

- keep the existing resource lock helper and Team lock identity;
- keep the Team state row claim/lease/token;
- fetch in a DB-free or short-read-only phase after `RUNNING`;
- re-open `AsyncSession` only for a commit callback;
- acquire `"player_squad_photo"` immediately before persistence;
- revalidate claim and successful generation inside that transaction;
- call existing `PlayerSyncService.sync_team_squad()`;
- commit once;
- invalidate cache only after commit.

No new lock abstraction is required.

### 6.7 Stale Worker fencing

[`validate_claim()`](../app/repositories/team_squad_sync_state_repository.py#L170) already rechecks:

- lease owner;
- claim token;
- lease expiration;
- expected successful generation.

These checks provide the minimum fencing needed for stale Worker protection, provided they are executed inside the same commit transaction that performs membership mutations.

Before commit, the transaction should also recheck:

- Team eligibility;
- exact Team/Provider identity;
- successful generation;
- claim state.

Manual Sync should advance successful generation or otherwise invalidate the same claim before Auto commit. The existing successful-generation revalidation is intended to support this.

### 6.8 Duplicate synchronization and stale writes

The current durable claim and expected-generation checks are compatible with stale-write prevention. Provider collection outside the DB lock does not inherently create duplicates if:

- Provider fetch is only for the current owner;
- no membership mutation occurs until claim revalidation;
- only the winning Worker finalizes;
- Manual Sync advances the generation;
- stale workers cannot commit.

It would introduce a stale-write risk only if claim revalidation remains outside the persistence transaction or if a new Manual Sync can commit between revalidation and the Auto commit.

Therefore the revalidation and persistence must execute in one PostgreSQL transaction with row/Team locking.

## 7. Claim/Fetch/Persist Lifecycle

| Stage | Current implementation | Consistency and gaps |
|---|---|---|
| Eligible Team selection | DB joins in [`TeamRepository`](../app/repositories/team_repository.py#L53) | Dynamic, but eligibility is recalculated and not snapshot-locked across batch selection |
| Claim | `SELECT FOR UPDATE` and row state claim in [`TeamSquadSyncStateRepository`](../app/repositories/team_squad_sync_state_repository.py#L100) | Atomic at row level; lease/token fields exist |
| Mark running | [`mark_running()`](../app/repositories/team_squad_sync_state_repository.py#L209) | Revalidates claim, sets RUNNING |
| Team advisory lock | `pg_try_advisory_xact_lock` around callback | Prevents same-lock Manual/Auto overlap; currently acquired before Provider I/O |
| Provider fetch | `collect_team_squad()` inside callback | Network I/O under DB lock/transaction; no real Provider verification |
| Pagination | [`PlayerProvider.collect_team_squad()`](../app/providers/player_provider.py#L24) | Complete validation exists; `retries=0` prevents nested retry |
| Persistence | `PlayerSyncService.sync_team_squad()` and membership reconciliation | Complete/empty only; nested savepoint and outer commit |
| Commit | callback calls `db.commit()` | Cache follows commit |
| Cache invalidation | cache delete after commit | Best-effort; failure does not rollback committed DB |
| Success state | `record_success()` sets PENDING | Approved lifecycle conflict |
| Retry state | `_record_provider_failure()` | Coarse and incomplete permanent/transient classification |
| Recovery | `recover_expired_leases()` | Source exists; current real crash/reclaim behavior unverified |

The current lifecycle can be adapted to the approved Design without replacing the existing Player/Membership core.

## 8. Dynamic Capacity Compatibility

### 8.1 Actual eligible population

Eligibility is recalculated from PostgreSQL each batch:

- Team provider equals `api-football`;
- provider Team ID is positive numeric;
- Team `current_league_id` is in `allowed_leagues`;
- League provider equals `api-football`;
- League provider ID is present;
- LeagueSeason season matches Team current season;
- `LeagueSeason.current=true`.

Evidence: [`team_repository.py`](../app/repositories/team_repository.py#L17) and [`team_repository.py`](../app/repositories/team_repository.py#L53).

There is no fixed 133-Team population or 19-Team/day target in source.

### 8.2 Read-only current database evidence

At audit time:

- database: `fover_db`;
- Alembic revision: `20261202_squad_auto_sync`;
- Teams: 133;
- Allowed Leagues: 5;
- LeagueSeason rows current=true: 5;
- eligible Teams by the source SQL: 130;
- eligible Teams with sync state: 2;
- eligible Teams without sync state: 128;
- active claims: 0;
- PENDING state rows: 2;
- leagues with multiple current seasons: 0.

This is more current than the historical report, which reported zero eligibility. It also confirms that the historical zero result is not current evidence.

The database read was isolated to `SET TRANSACTION READ ONLY`; no records were changed.

### 8.3 Actual capacity formula

[`get_capacity_and_backlog()`](../app/services/squad_auto_sync_service.py#L75) calculates:

```text
refresh_window = configured refresh days
steady_daily_target = CEILING(eligible_count / refresh_days)
catch_up_debt = never_synced + overdue
catch_up_target = CEILING(catch_up_debt / catch_up_days)
effective_daily_target = MAX(steady_target, catch_up_target)
capacity_shortfall = MAX(0, effective_target - operational_daily_capacity)
backlog = never_synced + overdue + due + retry_due
projected_cycle_days = CEILING(eligible_count / operational_daily_capacity)
```

`run_batch()` then calculates:

```text
batch_limit = MIN(
    configured_batch_size,
    backlog_count,
    operational_daily_capacity
)
```

This is a population formula, but it is not a daily consumption formula.

### 8.4 Dynamic compatibility

Classification:

- eligible population: **REUSE**;
- steady/catch-up target: **MODIFY**;
- batch size configuration: **REUSE**;
- daily remaining capacity: **NEW**;
- provider physical-cost ceiling: **NEW**;
- retry workload in capacity: **MODIFY**;
- fairness/tie-breaking: **MODIFY**.

The configured “operational daily capacity” is applied every invocation. The default hourly interval means the limit can repeat once per hour. No persisted consumption window or reset boundary exists.

### 8.5 Recommended compatible calculation — NOT IMPLEMENTED

Only as a design adjustment, not implementation:

```text
selected_limit = MIN(
    configured_batch_size,
    remaining_effective_target,
    remaining_daily_team_capacity,
    current_backlog
)
```

The remaining values need a persisted daily-window/reset mechanism or a documented per-run interpretation. No Redis quota ledger is required or approved.

## 9. Retry and Recovery Compatibility

### 9.1 Current retry behavior

[`_record_provider_failure()`](../app/services/squad_auto_sync_service.py#L267):

- 429 is retryable;
- every snapshot `PARTIAL` or `FAILED` outcome is retryable;
- `IDENTITY_ERROR` is non-retryable;
- retry count increments;
- 429 uses `Retry-After`;
- otherwise exponential backoff is bounded;
- retry count beyond 5 becomes `EXHAUSTED`.

This is **MODIFY**, not complete compliance.

Permanent HTTP 4xx other than 429, missing API key/configuration, deterministic malformed data, and permanent Provider conflicts are not fully distinguished. The design requires network/timeout/429/5xx/partial/database temporary retry and permanent identity/configuration/malformed conflict as non-retryable.

### 9.2 State and recovery

Claim/recovery source exists:

- `recover_expired_leases()` resets expired `CLAIMED/RUNNING/COMMITTING` rows to PENDING;
- `claim_team()` row-locks and only claims PENDING/RETRY_WAIT;
- `validate_claim()` fences owner/token/lease/generation;
- `mark_running()` moves to RUNNING.

This is **MODIFY/UNVERIFIED**:

- no real Worker crash test;
- no two-Worker test;
- no expired lease test;
- no stale commit test;
- no PostgreSQL concurrency test;
- no real Provider timeout/429 test.

### 9.3 Batch failure isolation

Provider-declared failures are recorded and returned without stopping the loop. However, an exception in callback/provider failure recording/state repository/DB commit can propagate out of `run_batch()` and abort the loop.

The design requires one Team failure not to stop others. This remains **MODIFY**.

### 9.4 Retry fairness

`_select_batch()` reserves a retry share, but uses floor division rather than the design’s ceiling calculation and does not implement the approved `last_complete_at ASC NULLS FIRST` tie-break. This is **MODIFY**.

## 10. Scheduler and Worker Compatibility

### 10.1 Registration

[`LiveUpdateScheduler.start()`](../app/services/scheduler.py#L554) registers:

- job ID `sync_squad_auto`;
- interval `SQUAD_AUTO_SYNC_JOB_INTERVAL_SECONDS`;
- default 3600 seconds;
- `max_instances=1`.

The existing [`worker.py`](../worker.py#L20) starts the scheduler through `scheduler_service.start_scheduler()`.

### 10.2 Duplicate execution

The implementation uses:

- APScheduler `max_instances=1` for one process;
- PostgreSQL global batch advisory lock;
- per-Team row claim/token/lease.

These are compatible with the design.

### 10.3 Current feature state

The read-only Worker environment check found:

- `APP_ENV=production`;
- `SCHEDULER_ENABLED=true`;
- no explicit `SQUAD_AUTO_SYNC_ENABLED` environment override.

The Settings default is false in [`app/core/config.py`](../app/core/config.py#L43). Therefore, current Worker Auto Sync remains disabled unless configuration elsewhere supplies an override.

The historical Docker report also found it disabled. The current source and environment are consistent with that setting.

### 10.4 Worker metrics

Inside the Worker container:

- `fover_scheduler_up=1`;
- Squad eligible/backlog/running gauges and complete/stale counters were zero or present at 0.

Redis DB 0 `DBSIZE=0`.

These metrics are not evidence of a successful Squad batch because no eligible population gauge is recalculated until a batch/job executes.

### 10.5 Restart recovery

Source can reset expired lease states only when a future batch calls `recover_expired_leases()`.

No evidence exists that a Worker restart will always produce a scheduled job soon enough or that an interrupted process’s DB state will remain safe. The source and migration support recovery, but runtime is unverified.

## 11. LeagueSeason Eligibility Dependency

### 11.1 Model

[`LeagueSeason`](../app/models/league_season.py#L7) has:

- unique `(league_id, season)`;
- nullable `current`;
- season/provider/dates metadata.

No database constraint requires exactly one or no current season per League.

### 11.2 Maintenance

[`LeagueSeasonSyncService.sync_league_seasons()`](../app/services/league_season_sync_service.py#L42):

- rejects duplicate seasons;
- rejects multiple `current=true` seasons in one Provider payload;
- upserts seasons;
- leaves existing `current` unchanged if provider `current` is null.

[`LeagueReadService`](../app/services/league_read_service.py#L43) validates that a requested League has at most one current row and rejects multiple-current data.

### 11.3 Eligibility impact

`NULL current` excludes Teams because `LeagueSeason.current.is_(True)` is required.

Multiple current seasons in DB are not guarded by a unique constraint. The Squad eligibility join can produce duplicate candidate rows if a Team season matches multiple current rows; however, for a League/season key, the unique `(league_id, season)` constraint prevents duplicate rows for one exact season. If a League has multiple current seasons, a Team only matches its own `current_season`, so it can match at most one exact season row. No duplicate League/Team candidate was found in the read-only query.

Read-only current DB evidence found zero Leagues with multiple current-season rows.

### 11.4 Fixture and League sync dependency

Squad Auto Sync depends on another synchronized domain’s data:

- Allowed League list;
- League provider identity;
- Team `current_league_id`;
- Team `current_season`;
- LeagueSeason `current=true`.

League sync and LeagueSeason sync are the owners. Fixture sync can update match and Team contexts, but no direct source evidence shows it overwrites Squad sync state or membership.

The approved current-season remediation is partially implemented and can support eligibility. It is not a dependency that blocks source compatibility, but current data quality remains relevant.

## 12. Database/API Impact

### 12.1 Existing state and migration

The Phase 2 migration [`20261202_squad_auto_sync_state.py`](../alembic/versions/20261202_squad_auto_sync_state.py) adds:

- `sync_status`;
- `next_retry_at`;
- `retry_count`;
- `lease_owner`;
- `lease_expires_at`;
- `claim_token`;
- `last_error_category`;
- `provider_attempt_count`;
- `page_count`.

The read-only database currently reports Alembic revision `20261202_squad_auto_sync`, so the migration is installed in the inspected database.

### 12.2 Schema assessment

The existing schema already contains the approved core fields:

- status;
- retry time/count;
- lease owner/expiry;
- claim token;
- provider attempt/page count.

Indexes for state/lease/retry/last complete are present in the migration.

No additional table is required.

Potential adjustments may require:

- status consistency constraints;
- a daily capacity ledger or per-run semantics documented without migration;
- successful state storage that is consistent with `record_success()`;
- maybe an execution/duration table for deeper observability.

No migration is required for the callback contract adjustment.

A fetch-outside-transaction adjustment requires no schema change.

True daily capacity may require schema or a separate durable counter, but it is a design/configuration decision rather than a verified requirement in the current code.

### 12.3 API impact

No new public API endpoint is required:

- Squad GET remains cache/PostgreSQL read-only;
- Manual Sync endpoint remains unchanged;
- Scheduler executes Auto Sync internally.

No response-schema change is required for the core lifecycle.

Monitoring endpoints are affected by new/updated metrics, not public Squad API.

## 13. Test Coverage and Verification Gaps

### 13.1 Relevant tests inspected

- [`test_resource_lock.py`](../tests/test_resource_lock.py): callback contract, lock contention, Auto Sync mock ordering, rollback/cache behavior.
- [`test_squad_auto_sync_service.py`](../tests/test_squad_auto_sync_service.py): backlog classification, retry share, backoff.
- [`test_squad_auto_sync_migration.py`](../tests/test_squad_auto_sync_migration.py): migration field list.
- [`test_scheduler_runtime.py`](../tests/test_scheduler_runtime.py): Scheduler job registration and interval.
- [`test_squad_photo_sync.py`](../tests/test_squad_photo_sync.py): Manual Sync identity/photo behavior.
- [`test_transaction_ownership.py`](../tests/test_transaction_ownership.py): transaction/cache ownership patterns.
- [`test_squad_membership_sync.py`](../tests/test_squad_membership_sync.py): complete/empty/partial snapshot behavior.
- [`test_player_provider_squad_snapshot.py`](../tests/test_player_provider_squad_snapshot.py): snapshot pagination/Provider validation.
- [`test_team_squad_postgres_reads.py`](../tests/test_team_squad_postgres_reads.py): Redis/PostgreSQL Squad reads.

### 13.2 The 54-test claim

The previous Step 1 report claims 54 focused tests passed.

Current audit result:

- this claim was not independently rerun;
- an exact focused pytest command was attempted;
- pytest exited before collection because `isolated_test_guard.py` requires `APP_ENV=test`;
- no test database or Redis was configured for this audit.

Therefore the 54-pass count remains **historical, not independently current**.

No test passed status is claimed here beyond source inspection and report evidence.

### 13.3 Verification classification

| Item | Classification |
|---|---|
| Resource-lock callback shape | Source inspection verified; fake/unit coverage exists |
| Zero-argument callback | Source inspection verified |
| Callback session closure | Unit fake coverage exists; real session unverified |
| Transaction-scoped Team lock | Source inspection verified; PostgreSQL concurrency unverified |
| Cache commit ordering | Unit/mock coverage exists |
| Manual Sync | Unit source coverage; real Docker operation unverified |
| Dynamic eligibility | Source verified; two historical runtime cases; current DB SQL verified |
| Dynamic capacity formula | Source/unit formula; no real workload |
| Batch claim | PostgreSQL repository source; no real two-Worker test |
| Lease recovery | Source exists; PostgreSQL runtime unverified |
| Retry 429/5xx/network | Partial unit/source; real Provider unverified |
| Worker restart | Not tested |
| Player/membership persistence | Existing unit/PostgreSQL evidence outside complete Auto Sync; current end-to-end unverified |
| Real Provider pagination | Unit fake/metadata source; real Provider unverified |
| Redis invalidation | Unit/source; real Redis success path unverified |
| Docker Worker execution | Historical environment verified; current Auto Sync job disabled |

## 14. Design-to-Code Technical Impact Matrix

| Design Requirement | Current Implementation | Classification | Exact Files / Methods | Required Change | Dependencies | Verification Gap |
|---|---|---|---|---|---|---|
| Zero-argument Resource Lock callback | Closure captures active session; callback has no parameters | REUSE | [`resource_lock.py:87`](../app/services/resource_lock.py#L87), [`squad_auto_sync_service.py:451`](../app/services/squad_auto_sync_service.py#L451) | None for callback shape | Existing lock contract | Real session/rollback/concurrency |
| Transaction-scoped Team lock | `pg_try_advisory_xact_lock` through AsyncSession | REUSE | [`resource_lock.py:35`](../app/services/resource_lock.py#L35) | None for lock identity | PostgreSQL transaction | Concurrent Worker/Manual test |
| Provider outside DB transaction | Provider is collected inside Team lock callback | CONFLICT | [`squad_auto_sync_service.py:451`](../app/services/squad_auto_sync_service.py#L451) | Fetch outside lock/transaction | Claim/lease, stale revalidation | Slow Provider/lease expiry test |
| Durable claim/lease/token | state fields and row-lock claim exist | REUSE | [`team_squad_sync_state_repository.py:100`](../app/repositories/team_squad_sync_state_repository.py#L100) | Revalidate inside final commit | Migration | Two-Worker/restart test |
| Stale Worker fencing | owner/token/lease/generation validation exists | MODIFY | [`team_squad_sync_state_repository.py:170`](../app/repositories/team_squad_sync_state_repository.py#L170) | Ensure revalidation is in final commit transaction | Claim flow | PostgreSQL stale commit test |
| Persistence and commit | existing Sync core in nested savepoint and outer commit | REUSE | [`player_sync_service.py:519`](../app/services/player_sync_service.py#L519) | Keep core unchanged | Membership/transfer | Real end-to-end commit test |
| Cache invalidation | cache delete after `db.commit()` | REUSE | [`squad_auto_sync_service.py:451`](../app/services/squad_auto_sync_service.py#L451) | None in core ordering | Redis | Redis failure/commit test |
| Success state | record_success sets PENDING, not SUCCESS | CONFLICT | [`team_squad_sync_state_repository.py:80`](../app/repositories/team_squad_sync_state_repository.py#L80) | Set approved success state after commit | Migration/model already permits SUCCESS | State transition test |
| Dynamic eligibility | allowed/current LeagueSeason/Provider joins | REUSE | [`team_repository.py:53`](../app/repositories/team_repository.py#L53) | None at source structure | LeagueSeason maintenance | Population growth/shrink runtime |
| Dynamic capacity target | steady/catch-up formula exists | REUSE/MODIFY | [`squad_auto_sync_service.py:75`](../app/services/squad_auto_sync_service.py#L75) | Add remaining target/window semantics | Capacity policy | Real population test |
| Daily capacity | per-invocation batch limit | CONFLICT | [`squad_auto_sync_service.py:367`](../app/services/squad_auto_sync_service.py#L367) | True remaining daily capacity or documented per-run meaning | Daily accounting/config | Scheduled repetition test |
| Batch scheduling | hourly interval, sequential loop | REUSE | [`scheduler.py:525`](../app/services/scheduler.py#L525), [`scheduler.py:658`](../app/services/scheduler.py#L658) | Continue Team failure isolation | Worker | Real recurring batch |
| Retry classification | PARTIAL/FAILED broadly retryable | MODIFY | [`squad_auto_sync_service.py:267`](../app/services/squad_auto_sync_service.py#L267) | Permanent/transient classification | HTTP metadata | 400/429/5xx/timeout test |
| Retry fairness | retry share implemented with floor | MODIFY | [`squad_auto_sync_service.py:174`](../app/services/squad_auto_sync_service.py#L174) | Ceiling/tie-break and failed terminal handling | Capacity formula | Unit/PostgreSQL tests |
| Stale lease recovery | source recovery exists | MODIFY/UNVERIFIED | [`team_squad_sync_state_repository.py:111`](../app/repositories/team_squad_sync_state_repository.py#L111) | Add restart test/verify PENDING reset | Scheduler | Crash/recovery test |
| Scheduler Worker integration | existing Worker and global/session lock | REUSE | [`worker.py:20`](../worker.py#L20), [`scheduler.py:525`](../app/services/scheduler.py#L525) | Keep one job; handle feature flag | Worker deployment | Real multi-Worker |
| LeagueSeason eligibility | current-season join | REUSE | [`team_repository.py:53`](../app/repositories/team_repository.py#L53) | Preserve current-season integrity | League sync | Database data can support verification |
| Monitoring | partial gauges/counters | MODIFY | [`app/monitoring.py:133`](../app/monitoring.py#L133) | Add approved missing state/duration/batch metrics | Metrics process | Real scrape/test |
| Database migration | migration and indexes exist | REUSE | [`20261202_squad_auto_sync_state.py`](../alembic/versions/20261202_squad_auto_sync_state.py) | No migration needed for callback/fetch adjustment | Alembic | Upgrade/downgrade/runtime |
| End-to-end verification | no successful current runtime | UNVERIFIED | Worker/Squad/Provider/DB/Redis | Safe isolated runtime test | Isolated DB/Redis/Provider fake | PostgreSQL/Redis/Worker not fully verified |

## 15. Dependency Order

The actual safe dependency order should be:

1. **Preserve existing architecture and callback contract**
   - Keep `run_with_resource_lock()` zero-argument;
   - keep closure/session ownership explicit;
   - keep existing Manual Sync lock identity.

2. **Durable claim/lease/fencing contract**
   - retain Team state claim/token/generation;
   - ensure owner/token/generation revalidation occurs in the commit transaction;
   - define success and terminal states exactly.

3. **Provider fetch lifecycle**
   - mark running;
   - collect Provider pages without DB lock/transaction;
   - record attempt/page metrics;
   - revalidate before persistence.

4. **Persistence and stale-worker protection**
   - acquire existing Team lock;
   - open short DB transaction;
   - revalidate claim, eligibility, generation, and Team identity;
   - call existing Player/Membership sync core;
   - commit once;
   - invalidate cache after commit.

5. **Retry/recovery**
   - classify permanent/transient/unknown;
   - isolate per-Team exceptions;
   - preserve retry state across Worker restart;
   - recover stale lease rows.

6. **Dynamic capacity**
   - establish a real remaining daily target or update the setting semantics;
   - include retry workload and lock loss;
   - preserve population growth/shrink.

7. **Scheduler integration**
   - preserve global and per-Team locks;
   - verify Worker restart and overlap;
   - keep Auto Sync disabled until isolated gates pass.

8. **Monitoring**
   - expose lifecycle, provider, retry, lease, capacity, stale, and cache state.

9. **Isolated PostgreSQL verification**
   - two Workers;
   - stale Worker;
   - lease expiry;
   - Manual overlap;
   - commit rollback;
   - Redis success/failure.

10. **Docker runtime verification**
    - only after isolated verification;
    - no production database or Redis mutation;
    - bounded real or fake Provider behavior.

This order is compatible with existing architecture and avoids replacing the Phase 1 membership/transfer core.

## 16. Risks and Blockers

### Confirmed source/design risks

- Provider I/O occurs while a DB transaction/advisory lock is held.
- successful state does not become `SUCCESS`.
- daily capacity semantics are per invocation rather than a rolling/calendar day.
- retry classification is too coarse.
- per-Team unhandled exceptions can abort the batch.
- no current independent PostgreSQL concurrency/restart verification exists.
- the relevant Squad tests are mostly untracked/ignored.

### Verification blockers

- the isolated test guard blocked the focused pytest command because `APP_ENV=test` was not set;
- no dedicated safe Squad test environment was configured/verified for this audit;
- real Provider behavior was not exercised;
- no real concurrent Worker test was run;
- no real `COMMITTING`/lease failure was induced.

## 17. Recommended Design Adjustments

The approved Design does not need replacement. The following adjustments are recommended:

1. **Preserve the zero-argument callback contract** as the existing resource-lock API.
2. **Move Provider collection outside the Team database transaction**, but keep the lease and claim as the persistence owner.
3. **Keep the existing Team advisory lock** for the short commit phase and Manual Sync overlap.
4. **Revalidate claim/lease/generation/eligibility inside the commit transaction**, before `PlayerSyncService` writes.
5. **Set successful state to `SUCCESS` or `SUCCESS_EMPTY` after commit** rather than PENDING.
6. **Clarify the exact meaning of operational daily capacity** and implement remaining capacity only if the deployment requires it.
7. **Classify permanent 4xx/config/identity data failures separately from transient network/429/5xx/database failures**.
8. **Ensure per-Team exceptions are isolated** so the batch continues.
9. **Add real PostgreSQL lease/restart/concurrency tests** before enabling.

These are compatibility adjustments, not approval to rewrite approved transfer or membership behavior.

## 18. Final Verdict

**COMPATIBLE WITH ADJUSTMENTS**

The current implementation is compatible with the overall approved architecture:

- it reuses existing Player/Squad/Membership/transfer logic;
- it uses PostgreSQL for durable claim state;
- it uses existing advisory-lock and cache patterns;
- it recalculates eligible population dynamically;
- it adds no second worker or provider quota ledger;
- it uses a safe zero-argument callback contract after the Step 1 correction.

It is not fully compatible with every approved requirement:

- Provider fetch is inside the transaction instead of outside;
- successful lifecycle state is not persisted as SUCCESS;
- daily capacity is per invocation;
- retry classification and batch failure isolation are incomplete;
- stale Worker/PostgreSQL/Provider runtime behavior is not verified.

Accordingly, the design and code are sufficiently aligned for controlled remediation and verification, but the current implementation is not ready for declaration as fully compatible or production-ready.
