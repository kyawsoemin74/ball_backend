# Phase 2 — Squad Auto Sync: Complete Implementation Gap Audit

**Audit date:** 2026-12-07
**Scope:** Read-only source and document audit
**Primary design authority:** `docs/PLAYER_SQUAD_AUTO_SYNC_FINAL_TECHNICAL_DESIGN.md`

## 1. Executive Summary

**Final Phase 2 readiness verdict: NOT COMPLETE**

The repository contains a substantial implementation of Phase 2:

- dynamic eligible-Team discovery based on Allowed League, API-Football identity, current LeagueSeason, and Team current-season context;
- durable Team sync state for successful generations, status, retry, lease, owner, and claim token;
- atomic claim and stale-lease recovery repository operations;
- bounded batch and retry-share selection;
- metadata-aware Squad snapshot collection with pagination validation;
- APScheduler registration and a PostgreSQL global batch lock;
- Squad metrics and Redis cache integration.

The implementation is not ready to be declared complete. The primary correctness blocker is that the enabled Auto Sync persistence callback is incompatible with the existing zero-argument resource-lock contract. An isolated historical runtime dispatch reproduced `TypeError` and left a live `COMMITTING` lease; the current source still defines the callback with a required `db` parameter. No successful end-to-end production or isolated current runtime evidence exists.

Other material gaps are:

- provider collection occurs inside the database resource-lock callback, contrary to the approved fetch-outside-transaction design;
- the operational “daily” capacity is enforced per batch invocation, not over a rolling or calendar day;
- permanent and transient failures are not fully classified;
- a failed/exhausted row can become unclaimable or cannot re-enter normal retry processing;
- successful completion records `PENDING` rather than lifecycle `SUCCESS`;
- database failures can abort the batch instead of continuing to other Teams;
- several approved monitoring counters and gauges are missing;
- most Phase 2 unit/PostgreSQL/scheduler tests are ignored or untracked.

## 2. Actual Implementation Status

| Area | Implemented in source | Tested and passed | Docker/runtime verified | Status |
|---|---|---|---|---|
| Durable claim/retry/lease migration | Yes | Migration unit test exists, ignored and untracked; not independently rerun | Migration state reported in Docker by historical reports | PARTIAL |
| Dynamic eligibility | Yes | Small unit scenarios exist | One local runtime case added/excluded an eligible Team | PARTIAL / limited evidence |
| Dynamic capacity/backlog | Yes | 3 unit tests cover classification/retry/share/delay | Empty existing database only; no real workload | PARTIAL |
| Batch claiming | Yes | State claim logic not covered by passing focused suite; resource-lock tests provide mocks | Not verified with multiple Workers | PARTIAL |
| Scheduler/Worker registration | Yes | No Squad-specific scheduler test found | Worker registration reported in historical Docker report | UNVERIFIED for execution |
| Provider snapshot/pagination | Yes | Provider snapshot unit tests exist | Fake Provider only in local runtime; real Provider blocked | PARTIAL |
| Player and membership persistence | Existing core exists | Membership/snapshot unit tests exist | No successful Auto Sync commit verified | UNVERIFIED in Auto Sync |
| Resource-lock callback | **Defect remains** | Historical isolated runtime failure | Historical runtime failure | NOT COMPLETE |
| Retry and 429 handling | Partial | Some bounded-delay tests only | Not verified | PARTIAL |
| Lease/stale recovery | Source exists | No direct passing recovery test found | Not runtime-verified | PARTIAL |
| Manual Sync coordination | Source lock same lock | Resource-lock unit tests are mock/fake | Not runtime-verified | UNVERIFIED |
| Transfer integration | Existing core exists | Not part of a complete Squad Auto Sync flow | Not runtime-verified | UNVERIFIED |
| Redis success invalidation | Source exists | Mocked resource-lock tests verify order | Local failure cache remained | PARTIAL |
| Monitoring | Some gauges/counters exist | No dedicated metrics test found | Historical `/metrics` endpoint verified partly | PARTIAL |

### Document availability

All five requested documents exist:

- [`docs/PLAYER_SQUAD_AUTO_SYNC_FINAL_TECHNICAL_DESIGN.md`](./PLAYER_SQUAD_AUTO_SYNC_FINAL_TECHNICAL_DESIGN.md)
- [`docs/PLAYER_SQUAD_AUTO_SYNC_IMPLEMENTATION_PLAN.md`](./PLAYER_SQUAD_AUTO_SYNC_IMPLEMENTATION_PLAN.md)
- [`docs/PLAYER_SQUAD_AUTO_SYNC_EXISTING_DOCKER_END_TO_END_VERIFICATION_REPORT.md`](./PLAYER_SQUAD_AUTO_SYNC_EXISTING_DOCKER_END_TO_END_VERIFICATION_REPORT.md)
- [`docs/PLAYER_SQUAD_AUTO_SYNC_LOCAL_RUNTIME_VERIFICATION_REPORT.md`](./PLAYER_SQUAD_AUTO_SYNC_LOCAL_RUNTIME_VERIFICATION_REPORT.md)
- [`docs/PLAYER_MASTER_COMPLETE_IMPLEMENTATION_AUDIT.md`](./PLAYER_MASTER_COMPLETE_IMPLEMENTATION_AUDIT.md)

No document was missing. The historical Docker report and local runtime report do not supersede source evidence.

## 3. Approved Design Compliance Matrix

| Requirement | Implementation | Evidence | Status |
|---|---|---|---|
| Recalculate eligible Teams each batch | Yes | [`TeamRepository.list_squad_auto_sync_candidates()`](../app/repositories/team_repository.py#L53) | Implemented |
| Allowed League/current LeagueSeason/Provider identity eligibility | Yes | [team_repository.py](../app/repositories/team_repository.py#L17) | Implemented |
| New/ineligible teams dynamically enter/leave workload | Source query naturally does this | No current broad runtime mutation evidence | Implemented in source / limited verification |
| Dynamic steady/catch-up targets | Yes | [`get_capacity_and_backlog()`](../app/services/squad_auto_sync_service.py#L75) | Implemented in source |
| Configurable batch and local capacity | Yes | [config.py](../app/core/config.py#L43) | Implemented |
| Capacity as daily throughput ceiling | No; it is a per-invocation bound | [`run_batch()`](../app/services/squad_auto_sync_service.py#L367) | **Gap** |
| Effective target remaining across scheduled runs | Not implemented | [run_batch](../app/services/squad_auto_sync_service.py#L397) only limits batch, backlog, and capacity | **Gap** |
| Retry share without backlog starvation | Partial | [`_select_batch()`](../app/services/squad_auto_sync_service.py#L174) | Partial |
| One recurring existing-Worker job | Yes | [`_sync_squad_auto_job()`](../app/services/scheduler.py#L525), [`start()`](../app/services/scheduler.py#L554) | Implemented |
| Global batch advisory lock | Yes | [scheduler.py](../app/services/scheduler.py#L525) | Implemented |
| Per-Team atomic claim/lease/token | Yes | [`TeamSquadSyncStateRepository.claim_team()`](../app/repositories/team_squad_sync_state_repository.py#L100) | Implemented |
| Stale lease recovery | Yes | [`recover_expired_leases()`](../app/repositories/team_squad_sync_state_repository.py#L111) | Implemented / unverified |
| Fetch Provider outside DB transaction | No | [`sync_and_commit()`](../app/services/squad_auto_sync_service.py#L451) calls collection under the callback/session | **Gap** |
| Complete/empty snapshot commit only | Yes in core | [`sync_team_squad()`](../app/services/player_sync_service.py#L519) | Implemented |
| Provider metadata/`retries=0` | Yes | [`collect_team_squad()`](../app/providers/player_provider.py#L24) | Implemented |
| Retry classification | Partial | [`_record_provider_failure()`](../app/services/squad_auto_sync_service.py#L267) | Partial |
| Bounded retry count/backoff | Yes | [squad_auto_sync_service.py](../app/services/squad_auto_sync_service.py#L56) | Implemented in source |
| One failed Team does not abort batch | No for unhandled callback/database errors | [`run_batch()`](../app/services/squad_auto_sync_service.py#L367) rethrows `BaseException` | **Gap** |
| Stale claim cannot commit | Intended; token/generation revalidation exists | [`validate_claim()`](../app/repositories/team_squad_sync_state_repository.py#L170) | Implemented / unverified |
| Manual Sync coordination | Same Team lock string | [`admin_player_sync.py`](../app/api/admin_player_sync.py#L59) | Partial / unverified |
| Redis invalidation after commit only | Yes | [squad_auto_sync_service.py](../app/services/squad_auto_sync_service.py#L451) | Implemented / callback blocked |
| Minimum Squad monitoring | Partial | [`app/monitoring.py`](../app/monitoring.py#L133) | Partial |
| Complete end-to-end execution | No | Local and Docker reports both fail/block | **Not complete** |

## 4. Implementation Component Audit

### 4.1 Scheduler and Worker

The Worker starts `LiveUpdateScheduler` in [`worker.py`](../worker.py#L20), while [`scheduler_service.py`](../scheduler_service.py#L13) starts/stops the shared scheduler.

[`LiveUpdateScheduler.start()`](../app/services/scheduler.py#L554) registers `sync_squad_auto` with an interval from `SQUAD_AUTO_SYNC_JOB_INTERVAL_SECONDS`, default 3,600 seconds, and `max_instances=1` ([scheduler.py](../app/services/scheduler.py#L662)).

The job checks `SQUAD_AUTO_SYNC_ENABLED`, acquires `SQUAD_AUTO_SYNC_LOCK_KEY`, calls `SquadAutoSyncService.run_batch()`, and always releases the global lock in `finally` ([scheduler.py](../app/services/scheduler.py#L525)).

**Verified source facts:**

- Job registration exists.
- Feature flag defaults false.
- APScheduler local duplicate protection exists.
- PostgreSQL global batch lock exists.
- Worker has no separate process or worker queue for Squad sync.

**Gaps:**

- No Squad-specific registered-job test was found in the current tracked suite.
- Historical runtime verification showed the existing Worker had Auto Sync disabled.
- Multi-Worker end-to-end duplicate execution was not run.
- The `SCHEDULER_ENABLED` setting is not used to gate `worker.py` startup.

### 4.2 Eligibility

[`TeamRepository`](../app/repositories/team_repository.py#L53) joins:

- Allowed League;
- API-Football League with a provider ID;
- matching Team current League/season;
- `LeagueSeason.current=true`;
- API-Football Team/provider identity.

This is dynamic and recalculated on every batch. There is no fixed Team count in the query.

Positive numeric provider-ID validation occurs both in SQL-adjacent filtering and Python.

**Implemented and limited runtime evidence:** The local runtime report seeded eligible and ineligible Teams and verified that the candidate query discovered an added Team and excluded a mismatched-season Team.

**No evidence:** Current database population under a broad real dataset, newly eligible Teams completing successfully, or ineligible Teams after their state row remains.

### 4.3 Capacity and batch selection

[`get_capacity_and_backlog()`](../app/services/squad_auto_sync_service.py#L75) derives:

- steady target `CEILING(E / refresh_days)`;
- catch-up target `CEILING((N + O) / catch_up_days)`;
- effective target `MAX(steady_target, catch_up_target)`;
- capacity shortfall.

The implementation is population-based and has no fixed population values.

[`_select_batch()`](../app/services/squad_auto_sync_service.py#L174) prioritizes overdue, never-synced, due, and retry-due Teams, and reserves a retry share.

**Gap:** [`run_batch()`](../app/services/squad_auto_sync_service.py#L397) sets batch limit to `MIN(batch_size, backlog, operational_daily_capacity)`. It does not retain a remaining-daily-target ledger or use `effective_daily_target_remaining` across invocations. The scheduler can invoke 50-Team batches hourly, while the setting is named “daily.”

**Gap:** retry-slot calculation uses `int(batch_limit * retry_share)`, while the design specifies `CEILING`. A 4-Team batch with 20% share gets zero retry slots.

**Gap:** `_select_batch()` categorizes retry only after selecting due/overdue/never. Retry slot logic is present, but the design's tie-break by `last_complete_at ASC NULLS FIRST` is not implemented.

### 4.4 Provider collection

[`collect_team_squad()`](../app/providers/player_provider.py#L24) uses sequential pages, validates:

- positive numeric Team ID;
- matching Provider Team;
- response shape;
- paging current/total;
- stable total across pages;
- duplicate/conflicting Player IDs;
- valid player identity/name.

It uses `get_with_metadata(..., retries=0)`, preventing generic HTTP-client retries for this path.

**Strength:** provider attempt/page metrics are included in snapshots.

**Limitations:**

- real HTTP/pagination behavior was not executed in a current isolated or Docker verification;
- missing/partial response outcomes are distinct in source;
- no provider call is made by monitored GET paths.

### 4.5 Persistence and state

[`sync_team_squad()`](../app/services/player_sync_service.py#L519) only advances successful generation for complete or empty snapshots. Player upserts and membership reconciliation occur in a nested DB transaction.

[`TeamSquadSyncStateRepository`](../app/repositories/team_squad_sync_state_repository.py#L25) provides:

- row-locked claim;
- stale lease recovery;
- claim validation;
- success recording;
- attempt recording.

**State integrity issue:** [`record_success()`](../app/repositories/team_squad_sync_state_repository.py#L80) sets `sync_status="PENDING"` instead of `"SUCCESS"`. The result is still generation-backed and has `last_complete_at`, but the explicit lifecycle state required by the design is not reached.

**Constraint issue:** the migration defines status/check constraints and attempt-count constraints, but no database constraint enforces application consistency among lease owner/token/status fields.

### 4.6 Retry and recovery

[`_record_provider_failure()`](../app/services/squad_auto_sync_service.py#L267):

- 429 is retryable;
- every `PARTIAL` or `FAILED` outcome is retryable;
- identity outcomes are non-retryable;
- retry count increments and backoff is bounded;
- HTTP 429 uses `Retry-After` if valid.

**Classification gaps:**

- HTTP 4xx other than 429 is not classified non-retryable;
- HTTP 5xx is treated retryable only indirectly through snapshot `FAILED`;
- missing key/timeout/transport details do not distinguish authentication/configuration/invalid data from transient network failure;
- database temporary failure is not classified in this method.

**Backoff:** the implementation uses exponential bounded delay and a max retry count from settings.

**Physical attempt accounting:** snapshot attempt/page fields exist. However, provider metrics are incremented at collection and again in `_record_provider_failure`, potentially double-counting attempt and 429 metrics.

**Stale recovery:** `recover_expired_leases()` resets active states to PENDING and clears owner/token/expiry. This is source-implemented but not runtime-verified.

### 4.7 Cache behavior

The GET path is Redis-first/PostgreSQL-fallback and never calls the Provider ([team_service.py](../app/services/team_service.py#L189)).

Auto Sync invalidates the cache after `db.commit()` for successful complete/empty snapshots. Failed snapshots do not invalidate.

Redis invalidation failure is logged and not retried as a database transaction.

## 5. Dynamic Eligibility & Capacity Audit

### 5.1 Eligibility

**PASS — source implementation**

Eligibility is database-driven and no fixed Team count or population is hard-coded.

**PASS — limited runtime evidence**

The historical local runtime report confirms seeded discovery and exclusion only.

**NOT VERIFIED**

Broad population growth, population shrink, newly eligible Team processing, and ineligible Team removal after successful previous synchronization.

### 5.2 Capacity

**PARTIAL**

The system calculates an effective target and a backlog/shortfall gauge. It can set a batch maximum.

**FAIL against approved design**

The same 50-Team operational capacity can be consumed every hourly invocation; the design calls for local operational daily Team capacity and batch target remaining. No persisted consumption window, remaining daily target, or reset boundary was found.

### 5.3 Starvation and fairness

Priority and retry share prevent retry-only batches, but no retry fair-share is guaranteed by the design in edge cases:

- `retry_slot_limit` floors instead of ceilings;
- FAILED/EXHAUSTED Teams can remain in candidate/backlog categories but cannot be claimed;
- candidate map and `category_ids` can repeat or omit states in ways that need a real disjoint-classification test;
- no “effective daily target remaining” prevents ordinary backlog slots from exceeding the intended target.

## 6. Scheduling & Concurrency Audit

The Scheduler path is implemented as one recurring job in the existing Worker with a global job advisory lock and per-Team row claim.

**Not verified:**

- two real Workers claiming one Team;
- stale claim commit rejection;
- lease expiry reclaim;
- lock conflict with Manual Sync;
- failure of an active batch and recovery on the next scheduled run;
- an expired/abandoned `COMMITTING` row;
- global lock behavior across processes.

The historical local runtime report executed exactly one isolated scheduler process and reproduced the callback TypeError. It did not establish duplicate suppression or recovery.

### Critical callback defect

[`run_with_resource_lock()`](../app/services/resource_lock.py#L87) invokes `await operation()` with no argument.

[`run_batch()`](../app/services/squad_auto_sync_service.py#L451) defines `sync_and_commit(db)` with a required `db` parameter and passes it at [line 555](../app/services/squad_auto_sync_service.py#L555).

The callback contract mismatch is explicit and historically reproduced with `TypeError: missing 1 required positional argument: 'db'`. This prevents successful end-to-end execution if reached.

This is stronger than a speculative risk: the current source structure preserves the mismatch and the prior isolated runtime report reproduced it.

## 7. Squad Data Integrity Audit

### Player and membership

The existing Squad core:

- validates exact provider Team/player identities;
- uses `(provider, provider_id)` Player upsert identity;
- uses partial unique current-membership protection;
- reconciles complete and empty snapshots;
- advances generation only after complete/empty success.

The untracked/ignored snapshot and membership tests cover:

- complete/empty snapshot behavior;
- non-complete snapshot no-membership-touch behavior;
- identity conflict rollback;
- partial snapshot generation behavior.

These tests are source evidence but not current passed-suite evidence.

### Duplicates

Source-level duplicate protections exist for Player and one-current-membership-per-provider/Player.

No current database duplicate/orphan audit was performed.

No successful Auto Sync commit establishes that duplicate protections hold in the complete orchestration path.

### Partial failure

Partial/failed snapshots do not enter `record_complete_squad()`; this is implemented in `sync_team_squad()`.

However, an unhandled database callback exception can abort `run_batch()` and leave no per-Team failure classification/continuation. The callback also leaves a state claim live until lease recovery if it fails before its own cleanup.

## 8. Retry & Recovery Audit

| Scenario | Source support | Runtime evidence |
|---|---|---|
| Network/timeout | Snapshot exception becomes FAILED; broad retry | Not verified |
| HTTP 429 | Retry delay/Retry-After; bounded retry | Not verified |
| HTTP 5xx | Snapshot FAILED and retryable | No real response verification |
| Malformed/partial page | PARTIAL and retryable | Unit snapshot tests exist |
| Invalid Team/player identity | IDENTITY_ERROR, non-retryable | Unit snapshot tests exist |
| Retry exhaustion | EXHAUSTED if retry_count exceeds max | No end-to-end test found |
| Worker crash before Provider | Lease expires/recovery source exists | Not verified |
| Worker crash after Provider | Lease expires, stale token blocks commit | Not verified |
| Database commit failure | Outer callback exception only; no robust per-Team classification | Not verified |
| Redis failure | Commit remains successful; cache best-effort | Mock test coverage/limited runtime |
| Manual overlap | Same Team lock intended | Not verified |

The approved design requires one batch to continue after one Team failure. `run_batch()` currently catches lock conflicts and provider snapshot outcomes, but an exception in `_record_provider_failure`, `_mark_running`, snapshot callback, or DB commit propagates. `_record_provider_failure` itself opens a second DB session; it can throw and skip later Teams.

## 9. Integration Audit

### Player Master

Auto Sync calls `PlayerSyncService.sync_team_squad()` and `PlayerRepository` upsert logic. Existing exact provider identity is reused. This is direct integration.

### Membership and transfer

Auto Sync calls `record_complete_squad()`, which performs membership and transfer evidence reconciliation. Transfer rules are therefore reused rather than duplicated.

No direct Phase 1 integration test executed an A→B transfer inside an enabled Auto Sync callback.

### League and LeagueSeason

Eligibility uses `AllowedLeague`, `League`, `LeagueSeason`, and `Team.current_*`.

This direct join makes the feature depend on league-season maintenance. Historical Docker evidence showed the source can return zero eligible Teams if no LeagueSeason is current.

### Scheduler and Worker

Integration is a single APScheduler job in the existing Worker. It does not add a separate process. The feature flag remains disabled by default.

### API and cache

Squad GET remains database/cache read-only and does not trigger synchronization. Auto Sync invalidates only the Team Squad key after success.

## 10. Test & Runtime Evidence

### Source-level tests present

- `tests/test_squad_auto_sync_service.py`: dynamic backlog, retry-share selection, bounded exponential delay.
- `tests/test_resource_lock.py`: Team lock/resource-lock behavior and mocked Auto Sync lock/Provider/commit/cache sequencing.
- `tests/test_player_provider_squad_snapshot.py`: snapshot pagination/identity/429 behavior.
- `tests/test_squad_membership_sync.py`: complete/empty/partial identity and generation behavior.
- `tests/test_team_squad_postgres_reads.py`: Redis/PostgreSQL Squad read behavior.
- `tests/test_squad_auto_sync_migration.py`: migration structure.

### Tracking evidence

The following relevant files are ignored/untracked:

- `tests/test_squad_auto_sync_service.py`
- `tests/test_squad_auto_sync_migration.py`
- `tests/test_team_scheduler_hardening.py`

The following relevant tests are untracked but explicitly unignored:

- `tests/test_player_provider_squad_snapshot.py`
- `tests/test_squad_membership_sync.py`
- `tests/test_team_squad_postgres_reads.py`

`tests/test_resource_lock.py` is tracked.

### Verified/passed claims

- No current full suite or focused suite was run for this audit.
- Historical reports may describe 29 passed transfer tests or local unit tests, but they are not evidence of a current Phase 2 passing suite.
- The historical local runtime report is the only evidence of an enabled scheduled dispatch and it reports failure.
- The historical Docker report verifies scheduler registration and disabled/zero-eligibility status, not successful synchronization.

### Required evidence matrix

| Scenario | Evidence | Result |
|---|---|---|
| Dynamic population growth | Seeded local add-one Team | Limited PASS |
| Population shrink | No test or runtime evidence | NOT VERIFIED |
| New eligible enters workload | Candidate query local runtime | Limited PASS |
| Ineligible leaves workload | Seeded mismatch local runtime | Limited PASS |
| Capacity recalculation | Unit formula and fake data | PARTIAL, no daily ledger |
| Batch processing | Mock resource-lock tests | Mocked only |
| Provider failure/retry | Snapshot unit tests and source | Not end-to-end |
| Database failure/rollback | Mock callback exception test | Mocked only |
| Duplicate execution prevention | Source claim/lock | NOT VERIFIED |
| Worker restart recovery | Source stale recovery | NOT VERIFIED |
| Interrupted synchronization | Source stale recovery | NOT VERIFIED |
| Repeated sync no duplicates | Existing membership unit coverage | NOT VERIFIED end-to-end |
| End-to-end Squad sync | Historical local runtime failure | FAIL |

## 11. Complete Gap Register

### P2-CR-01 — Zero-argument callback contract mismatch

- **Severity:** CRITICAL
- **Requirement:** enabled Auto Sync must enter and commit inside the existing Team resource lock.
- **Current implementation:** `run_with_resource_lock()` requires a zero-argument callback; `sync_and_commit(db)` requires `db`, and is passed without arguments.
- **Evidence:** [resource_lock.py](../app/services/resource_lock.py#L87), [squad_auto_sync_service.py](../app/services/squad_auto_sync_service.py#L451), [squad_auto_sync_service.py](../app/services/squad_auto_sync_service.py#L555).
- **Expected:** callback uses the already-bound session with no signature mismatch or explicitly receives `db`.
- **Actual:** current source can raise `TypeError` after snapshot collection and state has become `COMMITTING`.
- **Root cause:** orchestration and lock helper contracts were not reconciled.
- **Impact:** successful end-to-end Auto Sync cannot complete; a live claim/lease and stale cache can remain.
- **Migration:** No.
- **Runtime verification:** Required before enabling.

### P2-CR-02 — Provider collection under database lock/transaction

- **Severity:** CRITICAL
- **Requirement:** Provider fetch outside DB transaction and advisory lock.
- **Current implementation:** provider collection occurs inside `sync_and_commit()` under `run_with_resource_lock()`.
- **Evidence:** [squad_auto_sync_service.py](../app/services/squad_auto_sync_service.py#L451), [provider call](../app/services/squad_auto_sync_service.py#L481), [resource_lock.py](../app/services/resource_lock.py#L87).
- **Expected:** claim + mark running, fetch pages outside DB transaction, revalidate claim, open DB lock/commit.
- **Actual:** open DB session/Team lock surrounds HTTP work.
- **Root cause:** orchestration copied current session callback pattern instead of the approved fetch lifecycle.
- **Impact:** long DB locks, connection/transaction pressure, lease expiry, blocked Manual Sync and other Team operations.
- **Migration:** No.
- **Runtime verification:** Required, including slow Provider and lease expiry.

### P2-HG-01 — Daily capacity is not enforced daily

- **Severity:** HIGH
- **Requirement:** configured operational daily Team capacity with remaining-target/daily reset.
- **Current implementation:** batch limit is recalculated as batch size/backlog/per-invocation capacity.
- **Evidence:** [run_batch](../app/services/squad_auto_sync_service.py#L397).
- **Expected:** track remaining daily target and reset at the approved daily boundary.
- **Actual:** 50 Teams can be selected once per hourly run.
- **Root cause:** no consumption ledger or remaining-daily-target state.
- **Impact:** excessive Provider traffic and workload exceeding intended operational capacity.
- **Migration:** Possibly, if durable usage counters are added.
- **Runtime verification:** Required.

### P2-HG-02 — Retry classification is incomplete

- **Severity:** HIGH
- **Requirement:** distinguish transient, permanent, identity, and database failures.
- **Current implementation:** all PARTIAL/FAILED snapshots are retryable except 429-specific override; IDENTITY_ERROR is non-retryable.
- **Evidence:** [_record_provider_failure](../app/services/squad_auto_sync_service.py#L267).
- **Expected:** transient network/429/5xx/temporary DB retry; permanent 4xx/config/identity/malformed conflict no retry.
- **Actual:** HTTP 401/400, missing API key, malformed data, and permanent Provider payload states can be retryable by coarse outcome.
- **Root cause:** snapshot outcome is used instead of a complete error category contract.
- **Impact:** permanent storms and retries consuming Team slots/Provider attempts.
- **Migration:** No.
- **Runtime verification:** Required for 400/401/403/429/5xx/timeouts/malformed data.

### P2-HG-03 — One Team callback/database exception can abort the batch

- **Severity:** HIGH
- **Requirement:** one Team failure must not stop remaining Teams.
- **Current implementation:** `_record_provider_failure` and callback operations can raise; `run_batch()` catches `BaseException` and rethrows after rolling back.
- **Evidence:** [run_batch](../app/services/squad_auto_sync_service.py#L367), [provider failure](../app/services/squad_auto_sync_service.py#L267).
- **Expected:** classify and continue other Teams; only an infrastructure-wide stop condition should abort.
- **Actual:** unhandled persistence/status/DB exceptions propagate out of the loop.
- **Root cause:** no standardized per-Team exception boundary around claim/fetch/persist/failure recording.
- **Impact:** backlog starvation and incomplete batches.
- **Migration:** No.
- **Runtime verification:** Required.

### P2-HG-04 — FAILED/EXHAUSTED rows can become unclaimable

- **Severity:** HIGH
- **Requirement:** failed Teams can re-enter or stop normal retry selection according to durable state.
- **Current implementation:** `claim_team()` only accepts PENDING/RETRY_WAIT; backlog classification can include FAILED/EXHAUSTED rows.
- **Evidence:** [claim_team](../app/repositories/team_squad_sync_state_repository.py#L100), [get_capacity_and_backlog](../app/services/squad_auto_sync_service.py#L75).
- **Expected:** consistent disjoint category state and claimable transitions.
- **Actual:** an FAILED/EXHAUSTED row can be counted as never-synced/overdue or failed and then be skipped.
- **Root cause:** status categories do not reconcile with candidate/backlog classification.
- **Impact:** permanent backlog inflation or stranded Teams.
- **Migration:** Possible status-category constraint but source logic is primary.
- **Runtime verification:** Required.

### P2-HG-05 — Successful state is not recorded as SUCCESS

- **Severity:** HIGH
- **Requirement:** lifecycle state reaches `SUCCESS` after commit and cache invalidation.
- **Current implementation:** `record_success()` sets `sync_status="PENDING"` and clears the claim.
- **Evidence:** [team_squad_sync_state_repository.py](../app/repositories/team_squad_sync_state_repository.py#L80).
- **Expected:** COMMITTING then SUCCESS, or approved equivalent persisted success state.
- **Actual:** successful snapshots appear PENDING despite generation/last-complete fields.
- **Root cause:** success lifecycle method was not aligned with the migration/status design.
- **Impact:** inaccurate monitoring and category classification, although generation and last-complete remain usable.
- **Migration:** No.
- **Runtime verification:** Required.

### P2-MD-01 — Stale/recovery behavior lacks current runtime evidence

- **Severity:** MEDIUM
- **Requirement:** lease expiry, stale token, restart, and interrupted commit recovery.
- **Current implementation:** expired-lease recovery and claim validation exist.
- **Evidence:** [TeamSquadSyncStateRepository](../app/repositories/team_squad_sync_state_repository.py#L111), [validate_claim](../app/repositories/team_squad_sync_state_repository.py#L170).
- **Expected:** stale rows return PENDING; stale old Workers cannot commit.
- **Actual:** source path exists but no current isolated/multi-Worker runtime test passed.
- **Root cause:** runtime/test verification gaps.
- **Impact:** abandoned claims may remain blocked or successful jobs can be uncertain.
- **Migration:** No.
- **Runtime verification:** Required.

### P2-MD-02 — Provider/attempt metrics can be double-counted

- **Severity:** MEDIUM
- **Requirement:** one physical attempt counted once; no duplicate 429 semantics.
- **Current implementation:** attempt/429 metrics increment before `_record_provider_failure()`, which then increments them again.
- **Evidence:** [squad_auto_sync_service.py](../app/services/squad_auto_sync_service.py#L500), [squad_auto_sync_service.py](../app/services/squad_auto_sync_service.py#L267).
- **Expected:** exactly one increment per physical attempt/429.
- **Actual:** provider attempt and 429 counters may receive duplicate increments.
- **Root cause:** metrics owned in both orchestration and failure method.
- **Impact:** capacity/provider-cost observability is unreliable.
- **Migration:** No.
- **Runtime verification:** Metrics test required.

### P2-MD-03 — Batch and retry selection mismatches design

- **Severity:** MEDIUM
- **Requirement:** retry share uses ceiling and stable category tie-breaking.
- **Current implementation:** floors retry share and lacks explicit last-complete tie-break.
- **Evidence:** [_select_batch](../app/services/squad_auto_sync_service.py#L174).
- **Expected:** ceiling retry quota and `team_id ASC`, `last_complete_at ASC NULLS FIRST`.
- **Actual:** small batches can reserve no retry slot and teams are selected by sets/sorted IDs.
- **Root cause:** selection formula/ordering incomplete.
- **Impact:** retry starvation or fairness inconsistency.
- **Migration:** No.
- **Runtime verification:** Unit and population test required.

### P2-MD-04 — Top-level success masks Team failures

- **Severity:** MEDIUM
- **Requirement:** batch result accurately reflects success/failure.
- **Current implementation:** `run_batch()` always `success=True` for enabled batch, with per-Team results.
- **Evidence:** [run_batch](../app/services/squad_auto_sync_service.py#L367).
- **Expected:** top-level success/partial/failed semantics consistent with batch outcome.
- **Actual:** aggregate is success even if every selected Team result failed.
- **Root cause:** no batch outcome aggregation.
- **Impact:** scheduler and operators cannot detect batch failure from top-level output.
- **Migration:** No.
- **Runtime verification:** Unit test required.

### P2-MD-05 — Monitoring is incomplete

- **Severity:** MEDIUM
- **Requirement:** gauges/counters for eligibility, states, attempts, retry, stale claims, cache failure, and batch outcome.
- **Current implementation:** eligible/backlog/overdue/never/retry-running/shortfall, complete/failed, provider/429/stale exist.
- **Evidence:** [monitoring.py](../app/monitoring.py#L133).
- **Missing:** partial/empty snapshot counters, exhausted gauge, successful batch/failure counters, stale claim rejection, cache invalidation failure, execution duration, retry count, projected catch-up days.
- **Root cause:** monitoring implementation stopped before minimum approved design.
- **Impact:** weak operations visibility.
- **Migration:** No.
- **Runtime verification:** Metrics test and scrape required.

### P2-MD-06 — Relevant tests are ignored or untracked

- **Severity:** MEDIUM
- **Requirement:** regression suite tracks all approved Phase 2 tests.
- **Current implementation:** Squad Auto Sync service/migration/scheduler hardening tests are ignored/untracked.
- **Evidence:** `.gitignore` and Git tracking check.
- **Expected:** test files tracked and runnable in normal suite.
- **Actual:** implementation can change without CI coverage of key tests.
- **Root cause:** repository ignore/tracking policy.
- **Impact:** regressions may not execute.
- **Migration:** No.
- **Runtime verification:** Git/CI verification required.

### P2-MD-07 — Database temporary-failure recovery is not complete

- **Severity:** MEDIUM
- **Requirement:** transient DB failure is rolled back and retried while membership remains unchanged.
- **Current implementation:** no explicit catch/classification around commit or nested transaction; callback exception can propagate.
- **Evidence:** [sync_and_commit](../app/services/squad_auto_sync_service.py#L451), [sync_team_squad](../app/services/player_sync_service.py#L519).
- **Expected:** roll back Player/membership/state and set retry wait.
- **Actual:** failure handling depends on outer `BaseException` rollback/rethrow.
- **Root cause:** error ownership split between sessions and callback.
- **Impact:** batch abort and potentially stale lease.
- **Migration:** No.
- **Runtime verification:** PostgreSQL fault/rollback test required.

### P2-LW-01 — Manual/Auto runtime coordination evidence is absent

- **Severity:** LOW
- **Requirement:** Manual Sync and Auto Sync share Team lock and stale Auto commit protection.
- **Current implementation:** both use Team lock identity indirectly; claim generation revalidation exists.
- **Evidence:** [admin_player_sync.py](../app/api/admin_player_sync.py#L59), [squad_auto_sync_service.py](../app/services/squad_auto_sync_service.py#L451).
- **Expected:** overlap test proves one winner and no stale commit.
- **Actual:** no current integration runtime evidence.
- **Root cause:** verification not completed.
- **Impact:** overlap risk remains unverified, but no direct source conflict is confirmed.
- **Migration:** No.
- **Runtime verification:** Required.

## 12. Missing Requirements

The following approved requirements remain missing or only partially satisfied:

1. true daily remaining capacity / consumption ledger;
2. fetch-outside-transaction Provider lifecycle;
3. callback/resource-lock contract alignment;
4. complete retry classification for permanent 4xx/config/auth and transient 5xx/network/database;
5. continue-batch on all per-Team failures;
6. `SUCCESS` lifecycle state after successful commit;
7. reliable FAILED/EXHAUSTED re-entry/terminal semantics;
8. no duplicate metric semantics;
9. complete approved monitoring gauges/counters;
10. stable retry-share ceiling and tie-breaking;
11. stale lease/multi-Worker/restart runtime verification;
12. real Provider and real PostgreSQL end-to-end verification;
13. tracked test coverage for key Phase 2 tests.

## 13. Recommended Remediation Order

1. **Fix the callback contract and add a focused callback test.** This is the only confirmed runtime blocker.
2. **Add per-Team exception isolation and database rollback classification**, ensuring the batch continues.
3. **Move Provider fetch outside the DB transaction** and revalidate claim/lease/generation before commit.
4. **Implement complete retry classification** and remove coarse PARTIAL/FAILED retry behavior.
5. **Record `SUCCESS` after successful commit** and normalize FAILED/EXHAUSTED/PENDING transitions.
6. **Implement true remaining-daily capacity** or change the setting semantics and observability to a documented per-batch ceiling.
7. **Add stale claim/multi-Worker/Worker restart/Manual overlap/Redis failure PostgreSQL tests** with isolated targets.
8. **Track required tests and complete monitoring metrics**.
9. **Run a controlled isolated end-to-end test with fake Provider and real PostgreSQL/Redis**, then an isolated real-Provider-bounded test if authorization exists.
10. **Only then enable or expand scheduling**, reusing fresh runtime evidence rather than historical reports.

No remediation or implementation was performed during this audit.

## 14. Final Phase 2 Readiness Verdict

**NOT COMPLETE**

Phase 2 has core source implementation and some limited unit/runtime evidence, but it lacks:

- a successful end-to-end enabled execution;
- reconciliation of the callback/lock contract;
- the approved Provider-fetch transaction boundary;
- complete retry and batch-failure classification;
- a true daily capacity mechanism;
- reliable lifecycle success state and failed-team re-entry behavior;
- comprehensive multi-Worker, restart, DB, Redis, transfer, and real Provider verification.

The final verdict is therefore **NOT COMPLETE**, not merely a verification gap.
