# PLAYER SQUAD AUTO SYNC - PHASE B DESIGN REVIEW

**Review date:** 2026-12-02

**Review status:** Independent review only

**Final verdict:** `DESIGN NOT APPROVED - CORRECTIONS REQUIRED`

## 1. Executive Summary

The Phase B design is conceptually aligned with Fover's existing Worker, Provider, Squad, and Player Membership architecture. It correctly identifies the missing durable lease/retry state and correctly proposes reuse of `PlayerSyncService.sync_team_squad()` instead of inventing a second sync engine.

However, the design is not ready for implementation approval:

- The 931 and other weekly request calculations are mathematically inconsistent with a one-refresh-per-Team-per-configured-cycle model.
- The dynamic target does not include an explicit backlog/catch-up calculation for overdue and never-synchronized Teams.
- The Provider budget design does not define a shared, enforceable quota ledger for Squad and existing jobs.
- The per-HTTP-page attempt count and existing metrics do not support the design's claimed exact request-cost accounting.
- HTTP 429 handling is incomplete in the actual Squad path.
- State lifecycle contains a concrete status-name mismatch.
- Lease claiming and stale recovery are not bound end-to-end to `PlayerSyncService.sync_team_squad()` and final commit.

The design should not be implemented until the quota model, catch-up formula, exact request accounting, and claim lifecycle are corrected.

## 2. Documents Reviewed

- `docs/PLAYER_SQUAD_AUTO_SYNC_PHASE_B_FINAL_TECHNICAL_DESIGN.md`
- `docs/PLAYER_SQUAD_AUTO_SYNC_PHASE_A_ELIGIBILITY_CAPACITY_AUDIT.md`
- `docs/PLAYER_SQUAD_AUTO_SYNC_PHASE_2_1_AUDIT_REPORT.md`
- `docs/PLAYER_SQUAD_AUTO_SYNC_PHASE_2_2_FINAL_TECHNICAL_DESIGN.md`

## 3. Source Files Inspected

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
- `app/services/base/football_client.py`
- `app/core/config.py`
- `app/monitoring.py`
- `worker.py`
- `scheduler_service.py`
- `app/services/allowed_league_service.py`
- `app/repositories/allowed_league_repository.py`
- `app/models/league_season.py`
- `alembic/versions/20261127_team_squad_membership.py`
- Relevant Squad, membership, and scheduler tests

Git status was inspected before the review. Existing changes remain present and untouched.

## 4. Architecture Review

### B-REV-001 - VERIFIED: Existing architecture is reused correctly

**Severity:** VERIFIED

**Related design sections:** 2, 5, 9, 10, 14

**Evidence:**

- The dedicated Worker owns APScheduler in `worker.py:7-40` and `scheduler_service.py:1-18`.
- Job registration is in `app/services/scheduler.py:528-632`.
- The API app is independent of background Scheduler startup in `app/main.py:45-150`.
- `PlayerSyncService.sync_team_squad()` is the existing Squad write orchestration entry point in `app/services/player_sync_service.py:519-760`.
- `PlayerProvider.collect_team_squad()` is the existing Provider transport and validation layer in `app/providers/player_provider.py:20-178`.
- `PlayerTeamMembershipService.record_complete_squad()` remains the membership and transfer integration boundary in `app/services/player_team_membership_service.py:491-675`.

**Why it matters:** The proposed layering is consistent with `Provider -> Service -> SyncService -> Repository -> Database`.

**Required action:** Preserve this architecture during implementation.

**Implementation blocked:** No.

### B-REV-002 - VERIFIED: GET and Manual Sync behaviors are compatible

**Severity:** VERIFIED

**Related design sections:** 14

**Evidence:**

- `TeamService.get_cached_team_squad()` is Redis-first and PostgreSQL-fallback in `app/services/team_service.py:189-251`.
- `GET /api/teams/{team_id}/squad` has no Provider call in `app/api/teams.py:28-35`.
- Manual Sync is in `app/api/admin_player_sync.py:54-164` and commits before Redis invalidation.

**Why it matters:** The design preserves the existing read and manual paths.

**Required action:** Preserve Team lock, commit-first cache behavior, and read-only GET behavior.

**Implementation blocked:** No.

### B-REV-003 - VERIFIED: State migration is necessary

**Severity:** VERIFIED

**Related design sections:** 12

**Evidence:** `TeamSquadSyncState` in `app/models/team_squad_sync_state.py:7-37` and its repository in `app/repositories/team_squad_sync_state_repository.py:10-75` contain successful generation and latest attempt fields but no status, retry timestamp, retry count, lease owner, lease expiry, or claim token.

**Why it matters:** The existing state cannot safely represent pending/running/retry recovery or prevent duplicate claims across Workers.

**Required action:** Implement the proposed state extension, rather than Redis queues or in-memory claims.

**Implementation blocked:** No, but migration is conditional on the final lifecycle corrections.

## 5. Dynamic Capacity Review

### B-REV-004 - CRITICAL: The 931 weekly and all weekly capacity examples are wrong for a once-per-7-day refresh

**Severity:** CRITICAL

**Related design sections:** 3, 16

**Evidence:**

- `collect_team_squad()` makes one HTTP call in `app/providers/player_provider.py:38-118` and adds later calls only for additional returned pages.
- A 133-Team population refreshed once in a 7-day cycle requires 133 baseline successful page requests, not 931.
- The design itself states `133 eligible Teams x 1 page per Team x 7-day pass = 931`, but it combines Team count with a 7-day multiplication.
- The scenario table in design Section 16 similarly reports 500 -> 3,500, 1,000 -> 7,000, 2,000 -> 14,000, 5,000 -> 35,000, and 10,000 -> 70,000 one-page requests.

**Why it matters:** The figures overstate weekly baseline Provider requests by seven times. Quota reservations and approval decisions could be made with the wrong scale.

**Required action:**

- Replace weekly baseline with one complete eligible-population pass:

```text
weekly_baseline_requests =
    eligible_team_count * verified_average_pages
```

- Define whether “weekly” means one pass or a number of daily passes. It must not multiply population by 7 unless the refresh policy intentionally refreshes every Team every day.
- Recalculate all 133, 500, 1,000, 2,000, 5,000, and 10,000 scenarios.

**Implementation blocked:** Yes.

### B-REV-005 - HIGH: Required throughput omits explicit backlog/catch-up capacity

**Severity:** HIGH

**Related design section:** 7

**Evidence:**

- The design calculates `CEILING(eligible_team_count / refresh_cycle_days)`.
- It also defines daily target remaining by successful completions today.
- It does not calculate how many overdue or never-synchronized Teams must be processed to return to a healthy refresh state.

**Why it matters:**

- If a population of 10,000 suddenly becomes overdue, normal 1,429/day throughput will take many days to clear the backlog.
- The first days of a population jump can increase backlog faster than the steady-state formula removes it.
- Available Provider budget can be sufficient for the steady-state target but insufficient for catch-up.

**Required action:**

Add a catch-up formula. At minimum define:

```text
overdue_work = count(overdue)
never_synced_work = count(generation=0 or no state)
target_backlog = overdue_work + never_synced_work
catch_up_deadline_days = configured finite catch-up horizon
daily_catch_up_target =
    CEILING(target_backlog / catch_up_deadline_days)
effective_required_daily =
    MAX(normal_daily_refresh_target, daily_catch_up_target)
```

The design must state whether backlog work displaces retry work and what happens to overdue Teams that fail repeatedly.

**Implementation blocked:** Yes.

### B-REV-006 - MEDIUM: Daily success reset and quota accounting are underspecified

**Severity:** MEDIUM

**Related design section:** 7

**Evidence:**

- The design proposes `successful_complete_or_empty_today`.
- It does not specify timezone, boundary, persisted daily counter, or whether manual sync counts toward daily target.
- `last_complete_at` in `team_squad_sync_state` is available, but no repository query or timezone policy is specified.

**Why it matters:** Two implementations could process a different number of Teams per day because of UTC/local time boundaries and manual synchronization.

**Required action:** Define UTC/local-day ownership, manual sync counting, and a PostgreSQL count query or equivalent durable daily counter.

**Implementation blocked:** Not by itself, but must be resolved before implementation.

## 6. Provider Quota Review

### B-REV-007 - CRITICAL: No enforceable shared API-Football quota ledger is defined

**Severity:** CRITICAL

**Related design sections:** 8

**Evidence:**

- `FOOTBALL_API_BASE_URL` and `FOOTBALL_API_KEY` are the only Provider settings in `app/core/config.py:17-35`.
- The central client has no remaining-budget API in `app/services/base/football_client.py:145-293`.
- Existing jobs call the same shared HTTP client and consume Provider requests.
- The design says a PostgreSQL or configuration-based ledger could be used, but does not define the ledger, required transaction, shared callers, reservation updates, or reset logic.

**Why it matters:** A Squad-specific remaining budget cannot be enforced unless every relevant Provider caller participates or an externally verified quota counter is available. Static configuration alone does not protect the existing critical jobs from actual remaining-budget exhaustion.

**Required action:**

- Supply a verified daily/monthly quota and credit conversion or keep activation disabled.
- Define one shared quota ownership service.
- Wire all Provider HTTP calls that consume the shared quota, or state exactly why existing jobs are not counted.
- Define durable deduction timing, reset timezone, reservation, 429 re-credit behavior, and transaction/commit semantics.
- Define the mandatory reserve and expose whether it is unconsumed or available.

**Implementation blocked:** Yes.

### B-REV-008 - HIGH: `pagination.requests` does not include retry attempts

**Severity:** HIGH

**Related design section:** 7.3

**Evidence:**

- `collect_team_squad()` increments `requests` after each successful `await` return in `app/providers/player_provider.py:38-118`.
- A retrying `FootballAPIClient.request()` can consume two additional physical attempts before `collect_team_squad()` receives `None` or a payload.
- The returned `pagination.requests` is therefore page-call count, not exact physical HTTP attempt count.

**Why it matters:** Provider budget accounting must count physical HTTP attempts and likely credits. The design cannot claim exact request usage from `pagination.requests`.

**Required action:**

- Extend the snapshot result with explicit fields for:
  - successful pages
  - failed page attempts
  - retry attempts
  - physical HTTP requests
  - credit cost if verified
- Reconcile metrics and state with the same request-count source.

**Implementation blocked:** Yes.

### B-REV-009 - HIGH: Existing HTTP 429 handling is unsafe for Squad Auto Sync

**Severity:** HIGH

**Related design section:** 8.3

**Evidence:**

- `FootballAPIClient.request()` retries exceptions in `app/services/base/football_client.py:145-179`, including 429s, with no explicit backoff.
- Default behavior performs up to three attempts per page.
- `PlayerProvider.get_team_squad()` calls `FootballAPIClient.get()` in `app/providers/player_provider.py:20-22`, not `get_with_metadata()`.
- `get_with_metadata()` has 429 metadata and `Retry-After`, but `collect_team_squad()` is not connected to it.

**Why it matters:** Auto Sync could repeat 429 attempts immediately and could not durably cool down an entire batch.

**Required action:** Adopt a metadata-aware, bounded 429 path before implementation. On 429, stop the current batch, schedule backoff, and avoid normal no-delay retries.

**Implementation blocked:** Yes.

### B-REV-010 - MEDIUM: 931 should not be used as a fixed quota baseline

**Severity:** MEDIUM

**Related design sections:** 3, 16

**Evidence:** Source returns a per-snapshot request count, but no historical runtime log proves the 931 figure or real pagination distribution.

**Why it matters:** 931 is both a historical Phase A arithmetic result and incorrectly derived in the 7-day formulation.

**Required action:** Reclassify it as a hypothetical or remove it. Use the formula from B-REV-004 and actual observed pagination.

**Implementation blocked:** Yes until corrected.

## 7. Batch & Worker Review

### B-REV-011 - VERIFIED: The Worker-only and global-lock model is appropriate

**Severity:** VERIFIED

**Related design sections:** 9, 10

**Evidence:**

- `worker.py:7-40` owns the Scheduler and metrics.
- `max_instances=1` is configured on existing Scheduler jobs in `app/services/scheduler.py:528-632`.
- Session-level advisory lock implementation exists in `app/services/scheduler.py:1741-1829`.

**Why it matters:** A global Squad job lock can follow existing patterns.

**Required action:** Acquire the global lock before claims and release it on the same pinned connection pattern.

**Implementation blocked:** No.

### B-REV-012 - HIGH: Lease claim is not bound to the existing sync core at commit

**Severity:** HIGH

**Related design sections:** 9.2, 9.3, 12

**Evidence:**

- `PlayerSyncService.sync_team_squad()` does not accept a claim token or lease owner.
- It calculates and advances `successful_generation` inside the current database transaction in `app/services/player_sync_service.py:672-732`.
- The membership service uses blocking Player locks and nested savepoints in `app/services/player_team_membership_service.py:491-675`.
- The proposed claim token is orchestration state outside the SyncService contract.

**Why it matters:** A Worker can recheck the claim before Provider work but may lose it while HTTP processing continues. If lease expiry and recovery occur while the old Worker remains alive, the design needs a final CAS verification before state/membership commit or a claim-aware transaction wrapper.

**Required action:**

- Acquire/revalidate the Team lock before Provider work.
- Revalidate `lease_owner` and `claim_token` immediately before the final state/membership commit.
- Ensure stale Worker cannot commit a snapshot after recovery, or perform completion atomically inside the claim transaction.
- Document that `sync_team_squad()` remains no second Sync engine and that claim ownership is an orchestration pre/post guard.

**Implementation blocked:** Yes.

### B-REV-013 - MEDIUM: Batch fairness and retry percentage need an exact selection algorithm

**Severity:** MEDIUM

**Related design sections:** 6.4

**Evidence:** The design defines category priority and a default 20% retry batch share but does not define rounding, category backfill, and repeated retry starvation behavior exactly.

**Why it matters:** Two developers could implement meaningfully different batch fairness behavior.

**Required action:** Define integer slot allocation and deterministic backfill, including what happens with zero candidates in each category.

**Implementation blocked:** Not alone, but implementation detail must be explicit.

### B-REV-014 - MEDIUM: Sequential processing is safe, but timeout/window assumptions are missing

**Severity:** MEDIUM

**Related design sections:** 9.1, 9.5

**Evidence:** No maximum batch wall-clock duration or lease duration is derived from HTTP timeout and Provider retry count.

**Why it matters:** A 50-Team batch could outlive a short lease or Scheduler interval.

**Required action:** Define `lease_duration >= maximum_batch_execution_estimate + safety_margin`, and provide a formula for expected batch duration.

**Implementation blocked:** Not alone, but must be resolved.

## 8. Database & State Review

### B-REV-015 - HIGH: Stale recovery state name conflicts with the state constraint

**Severity:** HIGH

**Related design sections:** 12.2, 12.5

**Evidence:**

- The constraint proposed in Section 12.2 allows `PENDING`, `RUNNING`, `RETRY_WAITING`, `PERMANENT_FAILURE`.
- Section 11.3 recovery SQL sets stale claims to `PENDING_RETRY`.
- `PENDING_RETRY` is not in the proposed constraint.

**Why it matters:** Implementation or migration would fail constraint validation or require an undocumented third status set.

**Required action:** Standardize on `RETRY_WAITING` or add exactly one approved status and use it consistently in diagrams and SQL.

**Implementation blocked:** Yes.

### B-REV-016 - HIGH: Claim transaction and late commit semantics are not fully specified

**Severity:** HIGH

**Related design section:** 12

**Evidence:**

- The design proposes `claim_token`, `lease_owner`, and `lease_expires_at`.
- It does not specify a row-lock/cas SQL statement or whether claim completion and successful snapshot commit use the same PostgreSQL transaction.
- `TeamSquadSyncStateRepository.record_success()` increments the generation using `get_or_create_for_update()` in `app/repositories/team_squad_sync_state_repository.py:59-75`.

**Why it matters:** Claim finalization, state advancement, membership reconciliation, and lease release must be ordered atomically enough to prevent stale/duplicate finalization.

**Required action:** Specify exact claim SQL, finalization SQL, transaction boundaries, and rollback behavior.

**Implementation blocked:** Yes.

### B-REV-017 - VERIFIED: Existing fields support generation integrity

**Severity:** VERIFIED

**Related design section:** 12

**Evidence:** `successful_generation`, `last_complete_at`, and attempt outcome are present in `TeamSquadSyncState` and advanced only for complete/empty snapshots.

**Why it matters:** The migration can retain existing snapshot integrity and extend, not replace, it.

**Required action:** Preserve these fields and behavior.

**Implementation blocked:** No.

## 9. Transfer Handling Integration Review

### B-REV-018 - VERIFIED: Complete-snapshot transfer integration is reuse-only

**Severity:** VERIFIED

**Related design sections:** 13

**Evidence:** `PlayerSyncService.sync_team_squad()` calls `PlayerTeamMembershipService.record_complete_squad()` in `app/services/player_sync_service.py:723-732`. The membership service implements transfer evidence, omissions, reappearances, and closure in `app/services/player_team_membership_service.py:491-675`.

**Why it matters:** Auto Sync can preserve Phase 1 behavior by invoking the existing service.

**Required action:** Do not bypass or replicate the membership service.

**Implementation blocked:** No.

### B-REV-019 - VERIFIED: Partial and failed snapshots do not advance complete state

**Severity:** VERIFIED

**Related design section:** 13

**Evidence:** `PlayerSyncService.sync_team_squad()` excludes snapshots other than `SUCCESS_COMPLETE` and `SUCCESS_EMPTY` before membership reconciliation in `app/services/player_sync_service.py:588-670`.

**Why it matters:** Invalid or incomplete snapshots cannot create transfer evidence.

**Required action:** Preserve the outcome gate.

**Implementation blocked:** No.

## 10. GET, Manual Sync & Redis Review

### B-REV-020 - MEDIUM: Redis invalidation recovery is not durable

**Severity:** MEDIUM

**Related design sections:** 14

**Evidence:** Manual Sync invalidates Redis after commit in `app/api/admin_player_sync.py:67-79`. The design proposes the same, but Redis deletion failure is only best-effort.

**Why it matters:** A cache may briefly retain stale data after commit or indefinitely until TTL.

**Required action:** State cache invalidation TTL, retry/backoff, and read fallback behavior. Do not roll back an otherwise successful database snapshot solely because Redis invalidation fails.

**Implementation blocked:** Not alone, but it should be acceptance-tested.

## 11. Retry & Recovery Review

### B-REV-021 - HIGH: Retry policy can become quota-consuming even though it is bounded

**Severity:** HIGH

**Related design sections:** 8, 11

**Evidence:** The design proposes max 5 retries and 3 attempts per HTTP page, but the HTTP client currently retries every exception and does not implement backoff.

**Why it matters:** A Team can consume up to retry attempts per HTTP page before selection moves to another Team, and every Team can independently enter retry cycle.

**Required action:** Define team-level and batch-level attempt ceilings, 429 stop behavior, and a shared remaining-budget stop check between pages and Teams.

**Implementation blocked:** Yes.

### B-REV-022 - MEDIUM: Permanent failure reset is unspecified

**Severity:** MEDIUM

**Related design sections:** 11.1, 11.2

**Evidence:** The design introduces `PERMANENT_FAILURE` but does not define operator reset or which error categories are permanent.

**Why it matters:** A permanent Provider identity or Player identity issue can remain visible but not recover after a later correction.

**Required action:** Define permanent categories and an explicit auditable operator reset/action.

**Implementation blocked:** Not alone, but must be resolved.

## 12. Monitoring Review

### B-REV-023 - HIGH: Missing shared-quota and actual-attempt metrics

**Severity:** HIGH

**Related design sections:** 15

**Evidence:**

- Existing metrics are `fover_provider_requests_total`, `fover_provider_request_duration_seconds`, and `fover_provider_retries_total` in `app/monitoring.py:117-132`.
- The design proposes remaining budget and average requests per Team, but no shared remaining quota source or actual physical HTTP request label exists.

**Why it matters:** Operators cannot verify whether the refresh is achievable or whether retry consumption is increasing.

**Required action:** Add actual page, attempt, 429, blocked-batch, remaining shared budget, catch-up debt, and refresh-achievable metrics.

**Implementation blocked:** Yes until quota instrumentation is specified.

### B-REV-024 - MEDIUM: Scheduling health metrics need a backlog horizon

**Severity:** MEDIUM

**Related design sections:** 15

**Evidence:** The design lists eligible, due, overdue, running, and estimated completion, but it does not specify catch-up debt or whether estimated completion includes retries.

**Why it matters:** Estimated completion could claim a population can catch up even when retry and backlog time exceed the refresh horizon.

**Required action:** Include:

- backlog debt
- projected catch-up days
- retry-only debt
- quota-blocked debt
- refresh-cycle-achievable boolean

**Implementation blocked:** Not alone.

## 13. Implementation Readiness

The design is detailed in architecture and state intent, but it does not define:

- exact one-pass weekly Provider formula
- exact catch-up formula
- shared quota ledger
- actual physical attempt counter
- final claim/CAS transaction
- exact stale status naming
- exact selection slot rounding
- exact timezones and success counting
- 429 metadata implementation
- exact lease/batch wall-clock relationship

These are implementation-critical decisions, not minor clarifications.

## 14. Findings by Severity

### CRITICAL

1. B-REV-004 - Incorrect weekly request calculations.
2. B-REV-007 - No enforceable shared quota ledger.

### HIGH

1. B-REV-005 - Missing backlog/catch-up formula.
2. B-REV-008 - Retry attempts absent from request count.
3. B-REV-009 - Incomplete 429 handling.
4. B-REV-012 - Claim state not bound at commit.
5. B-REV-015 - Status name mismatch.
6. B-REV-016 - Claim/finalization transaction not exact.
7. B-REV-021 - Retry can consume provider budget.
8. B-REV-023 - Missing actual-attempt/quota metrics.

### MEDIUM

1. B-REV-006 - Daily success boundary unspecified.
2. B-REV-013 - Retry fairness slot rules incomplete.
3. B-REV-014 - Lease duration vs batch wall-clock missing.
4. B-REV-020 - Redis invalidation recovery incomplete.
5. B-REV-022 - Permanent failure reset unspecified.
6. B-REV-024 - Estimated completion needs backlog/retry debt.

### LOW

No low-severity findings requiring separate implementation action were identified.

### VERIFIED

- B-REV-001 - Worker and Provider architecture.
- B-REV-002 - GET and Manual Sync compatibility.
- B-REV-003 - State migration requirement.
- B-REV-011 - Global-lock approach.
- B-REV-017 - Existing successful-generation integrity.
- B-REV-018 - Transfer Handling reuse.
- B-REV-019 - Incomplete snapshots remain unsuccessful.

## 15. Unresolved Decisions

1. API-Football daily/monthly quota.
2. HTTP request-to-credit conversion.
3. Shared Provider budget ownership.
4. Squad reserve percentage or fixed reserve.
5. Default refresh cycle.
6. Default batch size.
7. Hourly or other scheduling interval.
8. Exact retry count and backoff.
9. 429 `Retry-After` behavior.
10. Team active/supported policy.
11. Daily success timezone and manual sync counting.
12. Catch-up backlog horizon.
13. Permanent failure reset.
14. Lease duration and batch wall-clock ceiling.

## 16. Required Corrections

Before implementation, the Phase B design must be corrected to:

1. Replace all population-times-days weekly examples with explicit one-pass formulas and actual/pagination/retry factors.
2. Add catch-up and backlog debt formulas.
3. Define and implement a shared quota ledger or stop production activation until one is available.
4. Add physical attempt and credit accounting.
5. Add metadata-aware 429 handling and batch stopping.
6. Reconcile claim token, Team lock, state commit, and stale recovery.
7. Standardize status names.
8. Specify exact atomic claim/finalization SQL and transaction boundaries.
9. Define exact category slot allocation.
10. Define daily success counting and timezone.
11. Add quota, attempt, backlog, and refresh-achievable Prometheus metrics.

## 17. Capacity Corrections Required

The corrected one-page, one-pass table should be calculated as:

| Eligible Teams | 7-Day Daily Teams | 50-Team Batches/Day | Baseline One-Page One-Pass Requests |
|---:|---:|---:|---:|
| 133 | 19 | 1 | 133 |
| 500 | 72 | 2 | 500 |
| 1,000 | 143 | 3 | 1,000 |
| 2,000 | 286 | 6 | 2,000 |
| 5,000 | 715 | 15 | 5,000 |
| 10,000 | 1,429 | 29 | 10,000 |

Correct weekly baseline after an entire current population pass is the same as the one-pass request count. It should not be multiplied by seven unless every Team is refreshed seven times in seven days.

## 18. Final Approval Verdict

## C. NOT APPROVED

The design contains two critical quota/capacity problems and one or more critical implementation blockers:

- incorrect weekly Provider cost scaling;
- no shared enforceable Provider quota ledger;
- missing backlog/catch-up scaling;
- no exact physical retry accounting;
- incomplete 429 and claim/commit semantics.

The overall architecture is compatible with Fover, but implementation must not start until these corrections are approved.

## 19. Review Verification

- No Phase B design document was modified.
- No application source file was modified.
- No migration was created.
- No PostgreSQL record was changed.
- No Redis data was changed.
- No Provider request was made.
- No synchronization was triggered.
- No Scheduler or Worker configuration was changed.
- No API or Worker container was restarted.
- Existing Git changes were preserved.

**Final status:** `DESIGN NOT APPROVED - CORRECTIONS REQUIRED`
