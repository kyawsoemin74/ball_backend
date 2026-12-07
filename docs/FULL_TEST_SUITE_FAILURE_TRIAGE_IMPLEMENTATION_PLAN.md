# Full Test Suite Failure Triage - Implementation Plan

## 1. Executive Summary

This plan defines a safe, evidence-based remediation for the **29 failures**
recorded in `docs/FULL_TEST_SUITE_FAILURE_TRIAGE_AUDIT.md`. The recorded
baseline was 1,453 passed, 29 failed, and 15 skipped under Python 3.14.0.
This plan is planning-only: no tests, migrations, service operations, or
implementation changes were performed while preparing it.

The proposed approach is to correct stale test doubles and fixtures without
changing production behavior, fix the confirmed `observe_sync` telemetry
defect with the smallest compatible production change, and block contract-
dependent changes until their owners confirm the intended behavior. The
previously approved evidence-based Player transfer contract is treated as
authoritative unless explicitly superseded.

The full suite ran in the isolated test environment documented in
`docs/ISOLATED_TEST_ENVIRONMENT_IMPLEMENTATION_REPORT.md`. Python 3.11
compatibility remains unverified. The current Windows host has Python 3.14
but not a locally available Python 3.11 runtime; the existing CI workflow
selects Python 3.11 but does not provision the isolated services or the
environment variables required by the pytest guard.

**Implementation status for every failure below: NOT STARTED.**

## 2. Failure-to-Fix Traceability Matrix

The classifications and observed failure causes below follow the triage
audit. Test changes must preserve meaningful assertions; a passing test must
exercise the current path instead of merely weakening its checks.

| # | Test node ID | Audit classification / verified root cause | Proposed disposition | Target file | Workstream | Dependencies | Verification | Status |
|---:|---|---|---|---|---|---|---|---|
| 1 | `tests/test_allowed_leagues.py::test_standing_service_sync_standings_skips_unallowed_league` | Stale expectation: test expects `success=True` and an old message; current `StandingSyncService.sync_standings` returns `success=False`, `reason="league_not_allowed"` and the current message (`app/services/standing_sync_service.py:237-255`). | Do not change production code to match the old assertion. After confirming the existing blocked-league result convention, assert the current reason, result, and message. Do not recast the skip as success without an explicit API contract decision. | `tests/test_allowed_leagues.py` | A | Supplemental decision note in Section 5; no production change absent a contrary approved contract. | This node; then `tests/test_allowed_leagues.py`. | NOT STARTED |
| 2 | `tests/test_allowed_leagues.py::test_standing_service_sync_standings_multi_group_flattened_rows` | Fixture mismatch: fake DB returns no League/LeagueSeason identity, so synchronization exits before provider flattening and upsert (`test_allowed_leagues.py:308-335`; `standing_sync_service.py:256+`). | Supply valid local League and LeagueSeason repository results, and update the fake DB to return valid identity rows. Update the recording override to accept the current `league_season_id` keyword. Keep assertions for multiple provider groups, flattened rows, and upsert inputs. | `tests/test_allowed_leagues.py` | A | None. | This node; then `tests/test_allowed_leagues.py`. | NOT STARTED |
| 3 | `tests/test_allowed_leagues.py::test_standing_service_persists_standing_metadata_fields` | Same missing League/LeagueSeason fixture as #2; the metadata INSERT is never reached (`test_allowed_leagues.py:308-335,1138-1195`). | Reuse the valid League/LeagueSeason setup from #2. Keep the write-capture assertion and verify the metadata fields and correct LeagueSeason association are still persisted. | `tests/test_allowed_leagues.py` | A | #2 fixture helper. | This node; then `tests/test_allowed_leagues.py`. | NOT STARTED |
| 4 | `tests/test_league_scheduler_hardening.py::test_refresh_odds_continues_after_match_exception` | Test double mismatch: `FakeQueryResult` lacks `.scalars().all()`, now used by pending-odds reconciliation (`odds_refresh_state_repository.py:51-62`). The fake's first result also assumes candidate selection is the first query. | Implement the current scalar-result interface and return an empty reconciliation result before candidate rows; dispatch fake results by expected query operation rather than relying on the old query order. Preserve assertions that one match exception does not prevent later candidates from being processed. | `tests/test_league_scheduler_hardening.py` | A | None. | This node; then the module. | NOT STARTED |
| 5 | `tests/test_league_scheduler_hardening.py::test_refresh_odds_skips_fresh_snapshot` | Same missing scalar-result/reconciliation setup as #4; the failure occurs before the fresh-snapshot assertion. | Reuse the updated query fake. Provide empty pending reconciliation, the candidate row, then the fresh snapshot timestamp. Preserve the no-provider-call and skipped-match assertions. | `tests/test_league_scheduler_hardening.py` | A | #4 fake helper. | This node; then the module. | NOT STARTED |
| 6 | `tests/test_league_structure_resolver.py::test_resolver_uses_match_season_before_league_season` | Stale SQL expectation: test looks for `standings.season`; current resolver joins `LeagueSeason` and filters `league_seasons.season` (`league_structure_resolver.py:87-96`). | Replace the obsolete rendered-SQL check with an assertion on the current query's LeagueSeason join and expected match-season bind/value. Preserve the precedence assertion that the match season wins over the League current season. | `tests/test_league_structure_resolver.py` | A | None. | This node; then the module. | NOT STARTED |
| 7 | `tests/test_league_structure_resolver.py::test_resolver_falls_back_to_league_season_and_logs` | Same stale table/column expectation as #6; current query uses the joined LeagueSeason season value. | Assert the current LeagueSeason filter and the expected 2026 fallback value, while retaining the log/fallback assertions. Avoid coupling the test to an incidental SQL alias or formatting. | `tests/test_league_structure_resolver.py` | A | #6 assertion helper if shared. | This node; then the module. | NOT STARTED |
| 8 | `tests/test_live_active_registry_phase4.py::test_phase3_provider_identity_regression` | Contract unresolved: the test calls absent `OddsSyncService.classify_retry_state("PROVIDER_FIXTURE_MISMATCH")`; current service exposes retry eligibility/state methods (`odds_sync_service.py:67-99,227+`). Odds planning documents assign classification to the sync service but do not establish this exact helper and mapping as an authorized current API. | Do not add a test-only unused method or delete the test. Hold until the decision in Section 5 chooses between testing current retry/outcome APIs or approving a classifier API and its caller-visible mapping. | `tests/test_live_active_registry_phase4.py`; conditional `app/services/odds_sync_service.py` | C | Retry classification decision. | This node plus the approved Odds retry/scheduler tests. | NOT STARTED |
| 9 | `tests/test_live_identity_phase3.py::test_live_sync_uses_live_feed_and_returns_persisted_registry_update` | Test double mismatch and stale expectation: `MagicMock().execute()` is synchronous, but the live sync lock awaits it; the fake also expects no `get_live_stale` call although the current service performs stale recovery (`fixture_sync_service.py:1420+`). | Provide an awaitable lock/query result or patch the correct lock boundary using the repository's existing pattern. Add the expected `get_live_stale` result to the repository fake and assert the recovery lookup occurs, while preserving assertions for the live feed, persisted update, and no unintended provider fallback. | `tests/test_live_identity_phase3.py` | A | None. | This node; `tests/test_live_identity_phase3.py`; `tests/test_resource_lock.py`. | NOT STARTED |
| 10 | `tests/test_phase5_transaction_cache_verification.py::test_success_commits_before_match_cache_invalidation` | Fake DB has no awaited `execute()` for the current inner resource lock; the test only patches the older outer lock helper. | Add an async `execute()` fake returning the scalar lock result expected by the lock helper. Preserve the transaction event ordering and assert commit precedes cache invalidation and registry publication. | `tests/test_phase5_transaction_cache_verification.py` | A | None. | This node; then the module and `tests/test_resource_lock.py`. | NOT STARTED |
| 11 | `tests/test_phase5_transaction_cache_verification.py::test_failure_rolls_back_without_registry_or_cache` | Same missing async lock-query fake as #10; provider-failure assertions are not reached. | Reuse #10's lock result fake; keep the rollback assertion and verify neither registry publication nor cache invalidation occurs. | `tests/test_phase5_transaction_cache_verification.py` | A | #10 fake helper. | This node; then the module. | NOT STARTED |
| 12 | `tests/test_phase5_transaction_cache_verification.py::test_commit_failure_rolls_back_without_publishing_derived_state` | Same missing async lock-query fake as #10; commit behavior is not reached. | Reuse #10's fake; preserve commit-failure, rollback, and no-derived-state assertions. | `tests/test_phase5_transaction_cache_verification.py` | A | #10 fake helper. | This node; then the module. | NOT STARTED |
| 13 | `tests/test_phase5_transaction_cache_verification.py::test_redis_failure_after_commit_does_not_rollback_database` | Same missing async lock-query fake as #10; cache failure is not reached. | Reuse #10's fake; preserve that the database remains committed when Redis invalidation fails. | `tests/test_phase5_transaction_cache_verification.py` | A | #10 fake helper. | This node; then the module. | NOT STARTED |
| 14 | `tests/test_phase5_transaction_cache_verification.py::test_registry_failure_isolated_after_commit` | Same missing async lock-query fake as #10; registry behavior is not reached. | Reuse #10's fake; preserve that registry failure is isolated after commit and does not fabricate a rollback. | `tests/test_phase5_transaction_cache_verification.py` | A | #10 fake helper. | This node; then the module. | NOT STARTED |
| 15 | `tests/test_phase5_transaction_cache_verification.py::test_provider_failure_releases_lock_and_retry_can_succeed` | Same missing async lock-query fake as #10; provider failure and retry assertions are not reached. | Reuse #10's fake; retain lock release and subsequent retry assertions, including the existing provider-call and transaction expectations. | `tests/test_phase5_transaction_cache_verification.py` | A | #10 fake helper. | This node; then the module. | NOT STARTED |
| 16 | `tests/test_phase7_observability.py::test_sync_observer_records_success_and_failure_without_resource_labels` | Confirmed production defect: `observe_sync` counts only `status="SUCCESS"` as success, while decorated services return `{"success": True, ...}` (`monitoring.py:290-318`; e.g. `event_sync_service.py:168,245`). | In `observe_sync`, retain current status-based behavior and additionally classify an explicit boolean `success=True` as success when no contradictory status is supplied. Preserve `CANDIDATE_READY` as pending, non-success results as failures, exception propagation, and bounded metric labels. Add focused cases for both success shapes, pending, false, and exceptions. | `app/monitoring.py`; `tests/test_phase7_observability.py` | B | None. | Focused observer tests; `tests/test_phase7_observability.py`; decorated-service regression. | NOT STARTED |
| 17 | `tests/test_player_master_rebuild_service.py::test_multi_team_membership_keeps_one_canonical_player` | Audit marked contract unresolved. Current `record_current_squad` fails closed when another Team owns a current membership; this pre-existing worktree change is consistent with the newer approved transfer evidence plan, not the older direct-close behavior. | Keep one canonical Player and fail closed on direct cross-Team membership. Rewrite the test to assert Team 10 remains current, Team 11 is not created by this legacy path, and the conflict is reported. Exercise confirmed transfer only through the evidence-backed complete-snapshot path covered by transfer tests. | `tests/test_player_master_rebuild_service.py`; evidence-path verification in transfer suites | A / C | Confirm the approved Player Transfer Handling plan remains authoritative; separate PostgreSQL transfer-test target may be needed. | This node; `tests/test_squad_membership_sync.py`; `tests/test_player_team_transfer_evidence_repository.py`; authorized transfer PostgreSQL tests. | NOT STARTED |
| 18 | `tests/test_player_master_rebuild_service.py::test_player_membership_service_closes_previous_team_on_transfer` | Same direct-transfer expectation conflict as #17. Current `record_current_squad` returns `success=False`, `reason="current_membership_conflict"`, and `conflicts=1`; it does not close Team A (`player_team_membership_service.py:115-117`). | Change this test to verify fail-closed direct membership and unchanged Team A state. Do not use this API to simulate a confirmed transfer. Retain transfer lifecycle coverage through the approved evidence-based workflow and its required integration tests. | `tests/test_player_master_rebuild_service.py`; evidence-path verification in transfer suites | A / C | Same as #17. | This node; transfer-focused unit and isolated PostgreSQL integration suites. | NOT STARTED |
| 19 | `tests/test_player_master_rebuild_service.py::test_player_sync_service_marks_membership_failure_as_failed` | Primary audited cause: `object()` cannot satisfy the current awaited Team lookup (`player_sync_service.py:519-529`). The test also uses the old provider/membership API, while current code requires a validated complete snapshot and returns top-level outcome/count fields. | Refactor the fake setup around a valid Team, injected `SUCCESS_COMPLETE` snapshot, squad-state fake, nested transaction fake, and mocked player upsert. Exercise the current identity-conflict result path and assert `success=False`, `outcome="IDENTITY_ERROR"`, and the recorded attempt; do not expect an obsolete nested `membership` object. | `tests/test_player_master_rebuild_service.py` | A | None. | This node; remaining #20-24; player squad suites. | NOT STARTED |
| 20 | `tests/test_player_master_rebuild_service.py::test_player_sync_service_keeps_success_when_membership_is_skipped` | Same missing Team/snapshot dependencies as #19; “membership skipped” and nested result expectations are from the prior API. | Use a valid same-Team complete snapshot/repeat and assert the current successful outcome, generation, and membership counts. Do not invent a skip result not emitted by the complete-snapshot service. | `tests/test_player_master_rebuild_service.py` | A | #19 fixture helper. | This node; `tests/test_squad_membership_sync.py`. | NOT STARTED |
| 21 | `tests/test_player_master_rebuild_service.py::test_player_sync_service_sync_team_squad_membership_success_keeps_outer_success` | Same missing Team/snapshot dependencies and stale nested `membership` result expectation as #19. | Supply a valid complete snapshot and assert top-level success, outcome, generation, and `memberships_created`/`memberships_updated`/`memberships_closed` as applicable. Preserve evidence that a successful snapshot remains successful. | `tests/test_player_master_rebuild_service.py` | A | #19 fixture helper. | This node; player squad suites. | NOT STARTED |
| 22 | `tests/test_player_master_rebuild_service.py::test_player_sync_service_sync_team_squad_membership_failure_sets_outer_failure` | Same missing Team/snapshot dependencies and obsolete failure dictionary contract as #19. | Exercise the current `PlayerMembershipIdentityConflict` path using the complete-snapshot service; assert top-level identity failure and that no success-generation/membership result is claimed. | `tests/test_player_master_rebuild_service.py` | A | #19 fixture helper. | This node; `tests/test_squad_membership_sync.py`. | NOT STARTED |
| 23 | `tests/test_player_master_rebuild_service.py::test_player_sync_service_sync_team_squad_skipped_membership_does_not_fail_outer_result` | Same missing Team/snapshot dependencies; old skipped-membership result shape is no longer the current contract. | Represent the valid no-player case as `SUCCESS_EMPTY`; assert it succeeds with zero collected players and the expected empty-snapshot membership counts, while retaining the protection against treating a valid empty snapshot as an error. | `tests/test_player_master_rebuild_service.py` | A | #19 fixture helper. | This node; `tests/test_squad_membership_sync.py`. | NOT STARTED |
| 24 | `tests/test_player_master_rebuild_service.py::test_player_sync_service_sync_team_squad_membership_exception_returns_failure_result` | Same missing Team/snapshot dependencies. Current code catches defined identity exceptions but lets unexpected write exceptions propagate from the nested transaction; old assertion expects a returned failure dictionary. | With the valid setup and a failing membership write, assert the unexpected exception propagates and the nested transaction rolls back. Do not add a broad production catch merely to produce a failure-shaped return. | `tests/test_player_master_rebuild_service.py` | A | #19 fixture helper; confirm current exception contract in the implementation diff review. | This node; nested-transaction assertions and player squad suites. | NOT STARTED |
| 25 | `tests/test_standings_hardening.py::test_scheduler_registers_refresh_lineups_job` | Fake scheduler's `add_job` omits `coalesce` and `misfire_grace_time`, used by current scheduler startup (`scheduler.py:648-659`). | Extend the fake to accept and record current APScheduler options. Keep lineup job ID, name, and `max_instances` assertions; add assertions for the new options on the job that uses them. | `tests/test_standings_hardening.py` | A | None. | This node; scheduler registration tests. | NOT STARTED |
| 26 | `tests/test_standings_hardening.py::test_scheduler_registers_refresh_events_job` | Same `add_job` signature mismatch as #25; startup fails while registering an earlier job. | Reuse #25's fake; retain assertions for the events job and ensure startup registers the earlier job with its required options. | `tests/test_standings_hardening.py` | A | #25 fake helper. | This node; scheduler registration tests. | NOT STARTED |
| 27 | `tests/test_standings_hardening.py::test_scheduler_registers_refresh_statistics_job` | Same `add_job` signature mismatch as #25. | Reuse #25's fake; retain assertions for the statistics job and current scheduler options. | `tests/test_standings_hardening.py` | A | #25 fake helper. | This node; scheduler registration tests. | NOT STARTED |
| 28 | `tests/test_sync_boundary_freeze.py::test_live_sync_updates_terminal_match_without_child_orchestration` | Fake repository lacks `get_live_stale`, which current live sync calls after provider-feed processing (`fixture_sync_service.py:1420+`; `match_repository.py:230+`). | Add `get_live_stale` returning an empty result and assert it is called. Retain the terminal match update assertions; do not classify the required stale-recovery query as child orchestration. | `tests/test_sync_boundary_freeze.py` | A | None. | This node; `tests/test_sync_boundary_freeze.py`; `tests/test_match_repository_live_stale.py`. | NOT STARTED |
| 29 | `tests/test_team_upsert_on_conflict.py::test_ensure_teams_exist_resolves_existing_masters_and_reports_missing` | Contract unresolved: the assertion expects only counters, while current `ensure_teams_exist` also returns a `resolved` mapping (`team_sync_service.py:331-394`). No approved public return contract was located. | Do not loosen exact equality or remove the mapping until the owner decides whether it is part of the service contract. Follow the Section 5 decision; then test either the mapping contents or the exact counter-only result. | `tests/test_team_upsert_on_conflict.py`; conditional `app/services/team_sync_service.py` | C | Team result-shape decision. | This node; `tests/test_team_upsert_on_conflict.py`; Team service suites. | NOT STARTED |

### Workstream A implementation principles

- Correct only the fake, fixture, or expectation that is demonstrably stale.
- Keep provider-call, transaction, cache, lock, identity, persistence, and
  result assertions meaningful.
- Do not use a looser subset assertion when exact behavior is the point of a
  test.
- Where a source/test mismatch is a business contract question, stop at the
  decision gate rather than changing either side by assumption.

## 3. Production Source Changes

### Confirmed, narrowly scoped production change

| File | Current behavior | Proposed change | Reason / impact | Regression risk |
|---|---|---|---|---|
| `app/monitoring.py` (`observe_sync`, around lines 290-318) | Recognizes `status="SUCCESS"` and `status="CANDIDATE_READY"`; dictionaries with `success=True` but no status are counted as failures. | Preserve status classification and recognize explicit `success is True` as success when status does not contradict it. Keep explicit pending status precedence; classify `success=False` and unknown/error statuses as failures. | Fixes the confirmed metric/log classification bug without changing decorated service return shapes. | A contradictory status/boolean pair could be misclassified if precedence is undefined. The implementation must specify precedence, use exact booleans, and test pending, success, failure, and exceptions. No exception swallowing. |

### Conditional changes, not implementation-ready

| File | Condition | Current plan |
|---|---|---|
| `app/services/odds_sync_service.py` | Only if the owner approves `classify_retry_state` as a required public/internal contract and defines its mapping and caller. | No method-only addition. Any change must connect to actual retry/scheduler behavior and have state-transition tests. |
| `app/services/team_sync_service.py` | Only if the owner decides that `ensure_teams_exist` must return counters only rather than the current `resolved` mapping. | No source change until the result contract is decided. |
| `app/services/standing_sync_service.py` | Only if the API owner decides a blocked/unallowed league should be a successful skip rather than the current explicit failure result. | No production change proposed; current source behavior is the test baseline unless a contrary contract is approved. |
| `app/services/player_team_membership_service.py`, `app/services/player_sync_service.py` | Only if the approved evidence-based transfer policy is explicitly overturned. | No such change is proposed. Direct transfer closure is not an acceptable test-only workaround. |

No other production source change is currently justified by the 29 audited
failures.

## 4. Test-Only Changes

Expected test files, subject to the decision gates:

- `tests/test_allowed_leagues.py` — current blocked-league result assertion
  after confirming its API convention; add valid League/LeagueSeason fixture
  setup for standing synchronization and metadata persistence.
- `tests/test_league_scheduler_hardening.py` — fake SQLAlchemy scalar results
  and reconciliation/candidate/snapshot query results.
- `tests/test_league_structure_resolver.py` — current LeagueSeason join and
  season-value assertions.
- `tests/test_live_active_registry_phase4.py` — held pending the retry
  classifier decision.
- `tests/test_live_identity_phase3.py` — async lock fake and live-stale
  repository behavior.
- `tests/test_phase5_transaction_cache_verification.py` — async lock-query
  fake; preserve commit/rollback/cache/registry event ordering.
- `tests/test_phase7_observability.py` — success boolean, status-based success,
  pending, explicit failure, and exception observer cases.
- `tests/test_player_master_rebuild_service.py` — current Team lookup,
  complete-snapshot, and membership outcome fakes; fail-closed direct
  cross-Team behavior; no obsolete nested result shape.
- `tests/test_standings_hardening.py` — scheduler fake accepts and records
  current job options.
- `tests/test_sync_boundary_freeze.py` — live stale-recovery repository method.
- `tests/test_team_upsert_on_conflict.py` — held pending the `resolved` field
  contract decision.

The transfer policy is already specified in
`docs/PLAYER_TRANSFER_HANDLING_IMPLEMENTATION_PLAN.md` and documented as
implemented in `docs/PLAYER_TRANSFER_HANDLING_IMPLEMENTATION_REPORT.md`.
Those documents require exact identity evidence and complete-snapshot
confirmation; direct Team B observation alone must not close Team A. The
older `docs/SQUAD_PLAYER_MEMBERSHIP_AUDIT.md` describes an earlier direct
transfer behavior and conflicts with the later approved plan. The test
correction must follow the later approved evidence-based contract unless it
is explicitly superseded.

The existing transfer PostgreSQL tests include separate database-target
requirements. The prior full-suite run skipped tests requiring those
separate audit databases. Their execution is a verification prerequisite
only when the dedicated database targets are provisioned and positively
verified; do not point them at the application DB or the general test DB.

## 5. Unresolved Design Decisions

| Decision | Evidence and conflict | Options and consequences | Required decision / status |
|---|---|---|---|
| Retry classification (`#8`) | The failing test expects `classify_retry_state("PROVIDER_FIXTURE_MISMATCH")`; the current OddsSyncService exposes retry eligibility/state methods but not this classifier. `ODDS_BLOCKER_RESOLUTION_PLAN.md` assigns status classification to OddsSyncService but is marked design/planning only and requires explicit approval. The later Odds design documents describe retry/recovery states but do not establish the exact helper signature and `NON_RETRYABLE` mapping expected by this test. | **A. Current API is authoritative:** rewrite the test to assert the active retry/outcome API and real scheduler decision; do not add `classify_retry_state`. **B. Classifier is required:** approve its input/output mapping, determine its production caller, and add service plus scheduler regression coverage. Adding an unused helper solely to satisfy the test is rejected. | **BLOCKED - DESIGN DECISION REQUIRED.** Owner must choose A or approve B with the precise mapping and caller. |
| Player transfer behavior (`#17-18`) | The newer approved `PLAYER_TRANSFER_HANDLING_IMPLEMENTATION_PLAN.md` requires complete Team B evidence plus two distinct complete Team A omission generations, exact identity, and atomic membership transition. Current direct `record_current_squad` is fail-closed. The older membership audit and the two failing tests expect direct closure. | **Follow the approved plan:** correct tests to assert direct calls fail closed, and verify transfer only through the evidence workflow. **Override the approved plan:** would require an explicit new product decision and a separate source-change scope; it risks false transfers and violates the existing evidence model. | **Resolved for this plan by the prior approved contract.** No new business-rule decision is needed unless an authorized owner explicitly supersedes that plan. Test updates remain NOT STARTED. Confirm the separate transfer PostgreSQL test DB before claiming runtime transfer verification. |
| Team result field (`#29`) | Current `ensure_teams_exist` returns counters plus `resolved`; the test expects exactly counters. No authoritative API/service contract was found, and current usages do not establish whether the mapping is required. | **A. Mapping is contractual:** preserve production return and assert exact resolved IDs plus counters. **B. Mapping is not contractual:** remove it from production and preserve the exact counter-only contract. A permissive assertion that ignores the extra field would conceal the decision and is not recommended. | **BLOCKED - DESIGN DECISION REQUIRED.** Team service/API owner must decide the returned shape. |
| Blocked standings skip convention (`#1`, supplemental) | Current source returns `success=False` with an explicit `league_not_allowed` reason and message; the test expects success and an older message. Audit notes the caller-facing skip convention is a product contract. | **Current service result is intended:** update the test to assert the explicit failure/reason. **Skip is intended to be success:** approve that API contract before changing production and test. | **Decision required before changing the expectation.** No production behavior change is proposed by this plan. |

## 6. Python 3.11 Compatibility Plan

### Verified environment and dependencies

- The recorded full suite ran on Python 3.14.0, pytest 9.0.3, and
  pytest-asyncio 1.4.0.
- The Windows host's recorded Python launcher inventory contained Python
  3.14 only; Python 3.11 is not available for a local run.
- `.github/workflows/docker-compose-up.yml` selects Python 3.11, but installs
  `requirements.txt pytest black flake8`, invokes pytest without the explicit
  test environment variables, and runs an Alembic upgrade without first
  provisioning the isolated test services. `pytest.ini` autoloads
  `isolated_test_guard`; the workflow as currently written therefore does not
  establish the conditions required for this suite to collect safely.
- `requirements-test.txt` already includes `-r requirements.txt`,
  `pytest>=8.3,<10`, and `pytest-asyncio>=0.24,<2`. Do not add those test
  dependencies to production `requirements.txt` or upgrade pins without an
  install failure and separate justification.

### Recommended runner and environment

Use an isolated GitHub Actions test job on `ubuntu-latest` with a Python
matrix of **3.11 and 3.14**. The matrix gives both runtimes the same OS,
source revision, test selectors, test dependency file, and disposable
PostgreSQL/Redis setup. Do not use the deployment job or application Compose
project for test infrastructure.

The implementation phase must first receive approval for any required
workflow change. That job should:

1. Install `requirements-test.txt` plus existing lint tools, without changing
   production requirements.
2. Generate a cryptographically random PostgreSQL password at job runtime
   (for example via Python `secrets.token_hex(32)`) and pass it only through
   the workflow process environment and Compose. Do not commit or print it.
3. Render and inspect the dedicated test Compose configuration before
   startup; verify project `fover_match_test`, test-only container/volume
   labels, ports 55432/56379, and absence of application volume references.
4. Start only its PostgreSQL and Redis services. Each matrix job runs on its
   own hosted runner, so the project name and ports do not collide.
5. Set explicit `APP_ENV=test`,
   `DATABASE_URL=postgresql+asyncpg://fover_match_test:<ephemeral-password>@127.0.0.1:55432/fover_match_test`,
   `REDIS_URL=redis://127.0.0.1:56379/15`,
   `SCHEDULER_ENABLED=false`, and
   `SQUAD_AUTO_SYNC_ENABLED=false`. The pytest guard must validate the
   effective SQLAlchemy target and Redis target before test imports/collection.
6. Positively verify DB host, port, name, role and owner, Redis host, port and
   DB index, container identities and project labels. Fail closed if any
   target or effective setting cannot be verified.
7. Run migrations only after the verified target check, using the
   synchronous PostgreSQL URL required by the current Alembic online
   environment. Restore the async test URL for pytest. Never allow an
   application URL fallback.
8. Run the same staged selectors below under both Python versions, preserve
   per-node outcomes, and clean up only resources verified to belong to the
   exact test Compose project after test completion. Never use broad Docker
   cleanup commands.

The current process settings and pytest guard already recognize
`APP_ENV`, `SCHEDULER_ENABLED`, and `SQUAD_AUTO_SYNC_ENABLED`; do not invent
additional setting names. The guard must remain the first pytest plugin
boundary before application imports and test collection.

### Python 3.11 verification sequence and acceptance

1. Verify Python version and install the existing test dependency manifest
   without upgrades; record all resolved versions.
2. Run pytest collection/import verification with the isolated services and
   explicit guard environment.
3. Run corrected failure nodes and relevant focused modules.
4. Run the combined Match/League/other regression selectors and full suite
   under each matrix version.
5. Compare node-level pass/fail/skip outcomes and collection counts between
   3.11 and 3.14 in the same CI environment. Treat a Python-only difference
   as unresolved until its cause is classified; do not call compatibility
   verified based only on package installation or collection.
6. Report test failures separately from package-install, migration, service
   health, and isolation-guard failures.

Acceptance requires successful Python 3.11 dependency installation,
collection, and required regression execution against verified isolated
services. Any Python 3.11-specific failure remains open and must be reported;
do not upgrade dependencies speculatively.

### Separate audit database limitation

The previous full-suite report records 15 skipped tests, including tests
requiring separate PostgreSQL audit database URLs intentionally left unset.
The normal test DB must not be reused for these tests unless their isolation
requirements explicitly permit it. Provisioning those dedicated audit DBs
and passing their guarded URLs is a separate implementation prerequisite;
until then, their skips must remain visible and the final report must not
claim those paths were runtime-verified.

## 7. Phased Implementation Sequence

1. **Resolve decision gates.** Decide retry classification, Team result shape,
   and blocked-league skip semantics. Reconfirm that the already-approved
   transfer plan remains authoritative. No production or test edits for a
   blocked item before its decision.
2. **Implement isolated test-only corrections.** Update fixtures, async
   results, repository fakes, current SQL expectations, current scheduler
   options, complete-snapshot test setup, and stale-recovery fakes. Preserve
   all existing behavior assertions.
3. **Implement the telemetry correction.** Make the minimal `observe_sync`
   change and update focused tests. Do not alter decorated service return
   shapes.
4. **Add/update focused regression coverage.** Cover telemetry return shapes,
   decision-approved retry behavior, evidence-based transfer boundaries,
   Team result contract, and nested-transaction rollback as applicable.
5. **Run targeted tests for all corrected nodes.** Use the exact nodes in
   Section 2; stop on a failure and classify it before proceeding.
6. **Run relevant module suites.** Run affected League, Odds, Match/H2H,
   Fixture, Player, Team, scheduler, and resource-lock suites.
7. **Run combined regression suites.** Include corrected nodes and related
   modules in one guarded invocation.
8. **Run complete `tests/test_api.py`.** This suite was previously verified
   separately and is relevant to broader Match/API behavior.
9. **Run the full test suite.** Only after all previous stages pass and all
   DB/Redis targets are verified. Preserve skipped-test counts and traceback
   output.
10. **Verify Python 3.11 and compare with Python 3.14.** Use the approved
    isolated matrix described in Section 6; do not claim compatibility unless
    both required test outcomes are recorded.
11. **Produce an implementation report.** Record exact commands, runtime and
    dependency versions, per-stage pass/fail/skip totals, failure
    classification, isolation evidence, and remaining gaps.

Each phase depends on completion of the previous phase. In particular,
contract-dependent tests and full-suite results are not meaningful before
the decision gates and isolated target validation are complete.

### Verification commands, environment, outcomes, and evidence

All commands below are planned only; none were run for this planning task.
Run them from the repository root in the verified isolated test environment
defined in Section 6. Before invoking pytest, set the explicit test-only
variables from Section 6 and positively verify the effective database and
Redis targets. Never substitute values from `.env` or use application
resources.

| Stage | Planned command or exact selectors | Required environment | Expected result | Failure handling and evidence |
|---|---|---|---|---|
| 0. Isolation preflight | Render and inspect the dedicated Compose config; run the guard's target probes before migrations. No pytest command until all checks pass. | Exact `fover_match_test` project, test PostgreSQL and Redis only, explicit APP_ENV/DB/Redis values, scheduler and squad sync disabled. | Project/service/container/volume labels and target addresses match the plan; DB owner/role/name and Redis DB 15 are verified; no app volume is referenced. | Stop immediately if any target is unknown or mismatched. Capture rendered Compose output, labels, port mappings, DB identity query, Redis probe, and effective settings. |
| 1. Collection/import | `python -m pytest -p isolated_test_guard --collect-only -q` | Same verified test environment; migrations applied only to the verified test database. | Collection succeeds before importing tests that require the application; record the collected count. The previous full run had 1,497 outcomes (1,453 passed + 29 failed + 15 skipped); new regression cases may increase collection count. | Stop on guard/import/collection failure. Save full traceback, interpreter and dependency versions, guard output, and collected count. Do not start test bodies if guard validation fails. |
| 2. Corrected original failures | Run the exact node IDs in Section 2 after their dependencies and decisions are resolved, for example: `python -m pytest -p isolated_test_guard -q --tb=long <approved Section 2 node IDs>`. | Isolated test environment; all relevant product-contract decisions recorded. Do not include decision-blocked nodes until decided. | Every approved corrected node passes. No unapproved retry, transfer, Team result, or blocked-league contract is inferred. | On any failure, stop before later stages; save full traceback and classify as environment, fake/fixture, test expectation, or source defect. Any newly exposed source defect requires a scope decision. |
| 3. `observe_sync` | `python -m pytest -p isolated_test_guard -q --tb=long tests/test_phase7_observability.py` | Verified isolated environment. The observer tests must not require external provider calls. | Status success and boolean success are counted as success; pending remains pending; false result is failure; exception propagates and is counted as failure; no resource IDs become metric labels. | Stop if an outcome or label differs. Capture metric exposition, relevant log records, and full traceback. |
| 4. Resolved logic contracts | `python -m pytest -p isolated_test_guard -q --tb=long tests/test_live_active_registry_phase4.py::test_phase3_provider_identity_regression tests/test_player_master_rebuild_service.py::test_multi_team_membership_keeps_one_canonical_player tests/test_player_master_rebuild_service.py::test_player_membership_service_closes_previous_team_on_transfer tests/test_team_upsert_on_conflict.py::test_ensure_teams_exist_resolves_existing_masters_and_reports_missing` | Run only nodes whose contract decision is recorded. Transfer end-to-end nodes require their separately verified audit DB target; do not silently substitute the general test DB. | Each node asserts the approved retry mapping, evidence-backed transfer boundary, or Team return shape. | Do not mark a gated node skipped as passed. Save decision reference, exact DB identity for any integration test, outcome, and full traceback. Stop on any mismatch. |
| 5. Relevant module regressions | Run the following module groups as separate guarded invocations: **Match/H2H:** `tests/test_active_match_service.py tests/test_h2h_provider.py tests/test_h2h_publication.py tests/test_h2h_sync_work.py tests/test_h2h_v2.py tests/test_match_hybrid_transactions.py tests/test_match_repository_live_stale.py tests/test_match_repository_ordering.py tests/test_match_transaction_improvement.py tests/test_match_upsert_on_conflict.py`; **Fixture:** `tests/test_batch_fixture_locking.py tests/test_final_match_sync_phase3.py tests/test_fixture_provider_pagination.py tests/test_sync_boundary_freeze.py tests/test_venue_fixture_integration.py`; **League:** `tests/test_allowed_leagues.py tests/test_league_cache_versioning.py tests/test_league_current_season_api.py tests/test_league_read_service.py tests/test_league_scheduler_hardening.py tests/test_league_structure_resolver.py`; **Odds:** `tests/test_live_active_registry_phase4.py tests/test_odds_identity_mapping.py tests/test_odds_identity_resolution_bridge.py tests/test_odds_lock_alignment.py tests/test_odds_phase3_hardening.py tests/test_odds_precision.py tests/test_odds_service_myanmar_sync.py`; **Player:** `tests/test_player_identity_integration.py tests/test_player_identity_resolution_service.py tests/test_player_master_rebuild_service.py tests/test_player_provider_squad_snapshot.py tests/test_player_team_membership_service.py tests/test_player_team_transfer_evidence_repository.py tests/test_squad_membership_sync.py`; **Team:** `tests/test_team_architecture.py tests/test_team_finished_matches.py tests/test_team_foundation.py tests/test_team_identity_resolver_regression.py tests/test_team_matches.py tests/test_team_profile_standings.py tests/test_team_scheduler_hardening.py tests/test_team_squad_postgres_reads.py tests/test_team_upsert_on_conflict.py`; **Scheduler/resource locks:** `tests/test_league_scheduler_hardening.py tests/test_resource_lock.py tests/test_scheduler_recovery_gate.py tests/test_scheduler_runtime.py tests/test_standings_hardening.py tests/test_team_scheduler_hardening.py`. Prefix each invocation with `python -m pytest -p isolated_test_guard -q --tb=long`. | Each test uses only the verified isolated resources; leave separate audit database variables unset unless their distinct targets are provisioned and verified. Disable scheduler/provider background execution using the existing recognized settings. | All focused module invocations pass; any intentionally skipped separate-DB tests are itemized rather than counted as verified. | Stop on failure. Save exact command, interpreter/dependency versions, per-module pass/fail/skip counts, tracebacks, and target-verification evidence. |
| 6. Combined regression | One guarded invocation of the corrected-node selectors plus the relevant module paths listed in Stage 5: `python -m pytest -p isolated_test_guard -q --tb=long <corrected Section 2 node IDs> <Stage 5 module paths>`. | Same environment and decision gates as prior stages. | Combined run passes, including all relevant Match/H2H/Fixture/League/Odds/Player/Team/Scheduler coverage; no isolated component passes only when run alone. | Stop on first failure and retain full traceback. Classify interaction/state-order issues separately; do not proceed to the full suite until resolved. |
| 7. Complete API module | `python -m pytest -p isolated_test_guard -q --tb=long tests/test_api.py` | Verified isolated DB/Redis and required schema. `tests/test_api.py` was previously ignored by Git but present and ran in the earlier isolated verification; preserve its current worktree state. | All collected API tests pass; compare with the previous 69-pass isolated run and explain any intentional collection changes. | Stop on failure; capture full traceback and exact current file status. Do not alter the ignored test file without reviewing its existing contents/diff. |
| 8. Full suite | `python -m pytest -p isolated_test_guard -q --tb=long` | Same verified isolated environment. Separate audit DB tests remain skipped unless their own safe targets are approved. | Zero failures; all skips and warnings are listed. Compare against the previous 1,453/29/15 baseline and account for newly added cases. | Stop and classify each failure; no suite-level PASS claim while failures remain. Preserve full output, node IDs, warning/skip reasons, and target evidence. |
| 9. Python 3.11 compatibility | Repeat Stages 1-8 in the approved Python 3.11 and 3.14 CI matrix using the same selectors and test service configuration. The 3.11 job must install `requirements-test.txt`; do not change production dependency pins pre-emptively. | Separate hosted runner and dedicated test services per matrix leg; explicit guarded targets and ephemeral credentials. | Python 3.11 installs, collects, and passes required tests. Compare per-node results with Python 3.14 on the same OS; explain any difference. | Treat install, guard, migration, and test failures separately. Save matrix logs, package versions, test outcome diff, and full failure tracebacks. Python 3.11 remains unverified until this stage actually passes. |

## 8. Risk Assessment

| Risk | Assessment and mitigation |
|---|---|
| Production behavior changes | The only confirmed production change is telemetry classification. Keep it narrow and backward-compatible. Other production edits remain conditional on explicit decisions. |
| Test coverage regression | Fakes must model current async/repository contracts, not bypass the behavior under test. Retain assertions for identity, persistence, transaction ordering, cache/registry behavior, snapshots, and failure handling. |
| Telemetry accuracy | A boolean-only result must count as success, while pending commit remains pending and explicit failure/exception remains failure. Test status precedence and ensure metrics contain no resource identifiers. |
| Retry behavior | The missing classifier's expected API and mapping are not proven. Do not add an unused method, change retry timing, or classify provider errors without approval. |
| Transfer behavior | Direct transfer tests conflict with the later approved evidence-based design. Fail closed and verify transfer only through its complete-snapshot evidence workflow; preserve historical memberships. |
| Database/Redis isolation | `pytest.ini` guard is mandatory. Confirm effective SQLAlchemy/Redis settings and live service identity before migration or collection. Do not use app `.env`, application containers, shared Redis, or production endpoints. |
| Python compatibility | Python 3.11 has not been run in the current local environment. Existing CI's Python version alone is not evidence because its test job lacks the isolated test configuration. Use the approved matrix and report all skips. |
| Existing user worktree changes | Baseline is branch `old-working`, HEAD `767774d0081eefd4432f8cecdcf97aff8d384765`, with extensive modified and untracked files. In particular, `app/monitoring.py`, scheduler, Player services, test configuration, and transfer files already have worktree changes. Review diffs before editing and patch only the necessary hunks; never revert whole files or clean up unrelated work. |

## 9. Acceptance Criteria

- Every one of the 29 original failures has an individual disposition in
  Section 2; no node is merged or omitted.
- Every fix has focused evidence using the current source contract.
- Contract-gated tests remain blocked until the corresponding owner decision
  is recorded.
- The confirmed telemetry defect is fixed without altering service return
  shapes or swallowing exceptions.
- No assertion is removed or weakened merely to obtain a pass.
- Corrected modules and combined regressions pass; the complete
  `tests/test_api.py` and full-suite outcomes are explicitly recorded.
- Python 3.11 compatibility is either demonstrated with the isolated
  regression run or reported unresolved with its exact blocker.
- PostgreSQL/Redis effective targets are positively verified before migration
  and pytest; no test connects to the application DB or shared Redis.
- Any tests requiring separate audit DBs are either run against separately
  verified isolated targets or reported as skipped/unverified.
- No production deployment, production migration, provider sync, or
  production/shared-state mutation occurs.
- The implementation report includes exact commands, result counts, full
  relevant tracebacks for failures, and production-protection evidence.

## 10. Rollback Strategy

| Change area | Rollback boundary | Regression detection / safety |
|---|---|---|
| `app/monitoring.py` telemetry classification | Revert only the new `observe_sync` classification hunk if focused observer tests or decorated-service metrics regress. Do not revert the whole file: it already contains unrelated user modifications. | Run focused observer tests and the affected service tests before and after the change; compare metric status/category and exception propagation. |
| Conditional Odds service change | Only if separately approved: revert the exact classifier/caller hunks in `app/services/odds_sync_service.py`; do not revert unrelated retry-state work. | Re-run approved classifier, scheduler retry, and Odds regression tests; preserve provider state and DB isolation. |
| Conditional Team result change | Only if separately approved: revert the exact return-shape hunk in `app/services/team_sync_service.py`. | Re-run the exact node and Team service/API consumers identified during decision review. |
| Conditional standings skip change | Only if separately approved: revert the exact return-semantics hunk in `app/services/standing_sync_service.py`. | Re-run the exact blocked-league node and API caller tests. |
| Test-only changes | Revert only the specific test helper/assertion hunks added for this task, preserving pre-existing edits in the same files. | Re-run the affected nodes to confirm the prior failure and the newly corrected contract are understood. |
| CI/Python 3.11 runner changes | Revert only the isolated test job/configuration hunk; do not remove or alter the deployment job. | Confirm no production workflow path or application Compose resource was changed; inspect the rendered test Compose config before any cleanup. |
| Isolated test resources | Do not remove the currently retained environment as part of this plan. Any future cleanup requires separate authorization and exact project/container/volume label verification. | Never use broad Docker cleanup. Verify no application container, volume, or network is selected. |

Rollback must preserve all pre-existing worktree changes and must not use
whole-file checkout/reset operations.

## 11. Approval Checklist

### Ready for implementation after this plan is approved

- Update test doubles and fixtures for the verified current SQLAlchemy,
  repository, scheduler, LeagueSeason, and live-stale contracts.
- Correct stale resolver SQL expectations without weakening season-selection
  assertions.
- Correct the `observe_sync` boolean-success classification and add focused
  tests.
- Align the two direct-transfer tests with the already-approved evidence-
  based transfer contract; do not change transfer production behavior.

### Requires a product/design decision

- Whether `classify_retry_state` is a required Odds API and its mapping/caller
  (`#8`).
- Whether `ensure_teams_exist` includes the `resolved` mapping (`#29`).
- Whether blocked standings leagues are failures or successful skips (`#1`).

### Requires additional environment verification or approval

- Provision an isolated Python 3.11 test runner and services, or approve the
  necessary isolated CI workflow change.
- Provision separately verified PostgreSQL audit DB targets for tests that
  currently skip; do not reuse application or general test resources without
  proving the tests' isolation contract.
- Verify the exact test Compose project, service/container/volume labels,
  rendered configuration, published ports, and absence of application
  volume references before startup and cleanup.
- Review current Git diffs before any implementation because the worktree is
  substantially modified.

### Explicitly excluded

- Production deployment, production database/Redis access or mutation,
  migrations against production, and provider sync jobs.
- Unapproved retry policy changes, direct-transfer behavior, or Team API
  contract changes.
- Dependency upgrades without a demonstrated Python 3.11 installation or
  compatibility failure.
- Cleanup of the currently retained isolated test environment without
  separate authorization.
- Commit or push.

**Final planning status: NOT READY FOR IMPLEMENTATION until the decision and
environment gates above are resolved and implementation is separately
approved.**
