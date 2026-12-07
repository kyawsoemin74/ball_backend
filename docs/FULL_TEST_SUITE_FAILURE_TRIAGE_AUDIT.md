# Full Test Suite Failure Triage Audit

## 1. Executive Summary

The saved full-suite run is the final Step 3 run: **1,453 passed, 29 failed,
15 skipped, 33 warnings**. Its short-traceback output was available, so no
tests were rerun. The full-suite failures are not explained by PostgreSQL or
Redis isolation: both dedicated services remain separate from the application
project, and the audit performed only read-only identity/connectivity probes.

The 29 failures resolve into:

- test doubles missing current async database/repository contracts;
- stale SQL, result-shape, and behavior expectations;
- one verified observability defect in `observe_sync`;
- three source/test contract questions that cannot be settled from the
available evidence alone.

No application source, tests, database records, migrations, containers, or
Redis keys were changed by this audit. The only deliverable created is this
report.

**Audit outcome:** Root causes are identified for the test-double failures and
most expectation mismatches. Contract ownership remains unresolved for the
missing retry classifier, membership-transfer expectations, and the extra
team result field. A separate authorized implementation/review is required
before changing any of them.

## 2. Scope and Evidence

### Verified run evidence

- Branch: `old-working`
- HEAD: `767774d0081eefd4432f8cecdcf97aff8d384765`
- Python: 3.14.0; pytest 9.0.3; pytest-asyncio 1.4.0, according to the
  Step 3 implementation report.
- Full-suite command:
  `python -m pytest -p isolated_test_guard --disable-warnings -q --tb=short`
- Final result: **1,453 passed, 29 failed, 15 skipped, 33 warnings**.
- The Step 3 report notes that some skipped tests require separate PostgreSQL
  audit databases whose target variables were intentionally unset. The saved
  run suppressed warning detail with `--disable-warnings`; the 33 warnings
  were not individually audited here.
- The saved output used `--tb=short`. It preserves each failing node ID,
  assertion, and relevant exception, but not expanded full tracebacks.
- No tests were rerun during this audit. The previous run was already
  available at
  `C:\Users\USER\AppData\Local\Temp\1796453052556-copilot-tool-output-18948-f3a15d86-f870-4a8d-90a0-791ac17c9114.txt`.

### Current isolated-resource verification

Read-only checks confirmed:

| Target | Observed evidence |
|---|---|
| Test Docker project | `fover_match_test`; PostgreSQL container `6a27d51a56e9`, Redis container `ed7f200f64b2`; both have the test-project/service labels and were healthy. |
| PostgreSQL host connection | Connected through `127.0.0.1:55432`; `current_database=fover_match_test`, `current_user=fover_match_test`, database owner `fover_match_test`; server-side port is `5432`; Alembic revision is `20261202_squad_auto_sync`. |
| Redis | Test Redis on `127.0.0.1:56379`, database 15, returned `PONG`. Read-only `INFO keyspace` showed no populated keyspace. |
| Application project | Application containers retain the IDs recorded in the Step 3 report, including PostgreSQL `49541349134e`, Redis `d563cb4d0526`, API `f5a2ed902747`, and worker `c2393a8f1765`. No application container was started, stopped, or modified. |
| Current process environment | `APP_ENV`, `DATABASE_URL`, `REDIS_URL`, and alternate test database URLs were unset. No pytest process was run during this audit. |

`pytest.ini` automatically loads `isolated_test_guard` (`pytest.ini:3`). The
guard requires explicit test targets before collection and checks effective
application DB/Redis settings (`isolated_test_guard.py:76-157`). The prior
full-suite invocation used the approved isolated target, as recorded in the
Step 3 report. The host's current variables being unset is not evidence that
the prior pytest process used a fallback.

No Python 3.11 run was available. CI is reported as Python 3.11, so
compatibility with CI remains **NOT VERIFIED**. The saved failure output
contains no Python-version or database/Redis connection failure; its failures
are assertions, missing methods, and incompatible fakes. This does not prove
the absence of other compatibility issues.

## 3. Failure Inventory

Classifications:

- **TEST DOUBLE / FIXTURE MISMATCH** — the test fake does not implement the
  production collaborator's current contract.
- **STALE EXPECTATION** — the assertion expects a prior query/result/behavior
  shape.
- **PRODUCTION DEFECT** — the current implementation contradicts its stated
  behavior and existing decorated service return contracts.
- **CONTRACT UNRESOLVED** — the observed mismatch is verified, but the
  authoritative intended behavior is not established by this audit.

| # | Failing test | Classification and evidence |
|---:|---|---|
| 1 | `tests/test_allowed_leagues.py::test_standing_service_sync_standings_skips_unallowed_league` | **STALE EXPECTATION.** The test expects `success=True` and the old message. Current `StandingSyncService.sync_standings` deliberately returns `success=False`, `reason="league_not_allowed"`, and “League is not allowed for standings synchronization” for a blocked league (`standing_sync_service.py:237-255`; test at `test_allowed_leagues.py:1026`). Whether callers should represent a skip as success is a product-contract decision, but it is not an environment failure. |
| 2 | `tests/test_allowed_leagues.py::test_standing_service_sync_standings_multi_group_flattened_rows` | **TEST FIXTURE MISMATCH.** `FakeSyncDB` returns `None` for `scalar_one_or_none()` (`test_allowed_leagues.py:308-335`). The current sync path first resolves the local League and LeagueSeason; `LeagueRepository.get_by_id` returns `None` from that fake (`standing_sync_service.py:256+`, `league_repository.py:49-62`). The method exits with unresolved League identity before provider flattening/upsert. |
| 3 | `tests/test_allowed_leagues.py::test_standing_service_persists_standing_metadata_fields` | **TEST FIXTURE MISMATCH.** Same missing League/LeagueSeason setup as #2; the fake DB cannot satisfy the current identity reads, so no `INSERT INTO standings` is reached (`test_allowed_leagues.py:308-335,1138-1195`; `standing_sync_service.py:256+`). |
| 4 | `tests/test_league_scheduler_hardening.py::test_refresh_odds_continues_after_match_exception` | **TEST DOUBLE MISMATCH.** The scheduler now begins with pending-odds reconciliation (`scheduler.py:227-235,1305+`). `OddsRefreshStateRepository.get_pending_reconciliations` calls `result.scalars().all()` (`odds_refresh_state_repository.py:51-62`), but the test's `FakeQueryResult` has no `scalars()` (`test_league_scheduler_hardening.py:61-84`). Reconciliation catches the fake-contract error and aborts with `ODDS_RECONCILIATION_STATE_READ_FAILED`, leaving `processed_matches=0`. |
| 5 | `tests/test_league_scheduler_hardening.py::test_refresh_odds_skips_fresh_snapshot` | **TEST DOUBLE MISMATCH.** Same missing `scalars()` support in the fake result; the new reconciliation read aborts before the intended snapshot/refresh assertions (`test_league_scheduler_hardening.py:146+`; `odds_refresh_state_repository.py:51-62`). |
| 6 | `tests/test_league_structure_resolver.py::test_resolver_uses_match_season_before_league_season` | **STALE SQL EXPECTATION.** The test asserts the compiled query contains `standings.season = '2028'` (`test_league_structure_resolver.py:76+`). Current resolver joins `LeagueSeason` and filters `league_seasons.season` (`league_structure_resolver.py:87-96`). The actual query uses season 2028 and the test's expected table/column string is obsolete. |
| 7 | `tests/test_league_structure_resolver.py::test_resolver_falls_back_to_league_season_and_logs` | **STALE SQL EXPECTATION.** Same mismatch as #6; the query correctly uses the joined `LeagueSeason.season` for 2026 (`test_league_structure_resolver.py:106+`; `league_structure_resolver.py:87-96`). |
| 8 | `tests/test_live_active_registry_phase4.py::test_phase3_provider_identity_regression` | **CONTRACT UNRESOLVED.** The test calls `OddsSyncService.classify_retry_state("PROVIDER_FIXTURE_MISMATCH")`, which does not exist in the current class; the class exposes `check_retry_eligibility` and retry-state persistence methods (`test_live_active_registry_phase4.py:86-88`; `odds_sync_service.py:67-99,227+`). Repository history search found no implementation of that method. This establishes a test/source API discrepancy, not whether the test is stale or a production feature is missing. |
| 9 | `tests/test_live_identity_phase3.py::test_live_sync_uses_live_feed_and_returns_persisted_registry_update` | **TEST DOUBLE MISMATCH.** The test supplies `MagicMock()` for `db`; its implicit `execute()` is synchronous/non-awaitable. Current `acquire_resource_lock` awaits `db.execute()` (`resource_lock.py:42-77`), producing the captured `TypeError`. The fake also asserts `get_live_stale` is not called, while current live sync performs that recovery query; fixing the first fake gap may expose a second stale expectation (`fixture_sync_service.py:1420+`). |
| 10 | `tests/test_phase5_transaction_cache_verification.py::test_success_commits_before_match_cache_invalidation` | **TEST DOUBLE MISMATCH.** The test's `FakeDB` has commit/rollback only (`test_phase5_transaction_cache_verification.py:14-25`). Its patched scheduler lock helpers bypass the outer lock, but current `_sync_live_matches_job` also wraps the sync operation in `run_with_resource_lock`, which awaits `db.execute()` (`test_phase5_transaction_cache_verification.py:41-79`; `scheduler.py:1051-1100`; `resource_lock.py:63-77`). The inner lock fails before the mocked sync/commit sequence. |
| 11 | `tests/test_phase5_transaction_cache_verification.py::test_failure_rolls_back_without_registry_or_cache` | Same cause as #10: the DB fake lacks async `execute()` and the current lock path is not replaced by the patched helper. |
| 12 | `tests/test_phase5_transaction_cache_verification.py::test_commit_failure_rolls_back_without_publishing_derived_state` | Same cause as #10; lock failure occurs before sync and commit. |
| 13 | `tests/test_phase5_transaction_cache_verification.py::test_redis_failure_after_commit_does_not_rollback_database` | Same cause as #10; the Redis failure path is never reached because lock acquisition fails first. |
| 14 | `tests/test_phase5_transaction_cache_verification.py::test_registry_failure_isolated_after_commit` | Same cause as #10; the fake async DB/lock contract fails before registry/cache behavior. |
| 15 | `tests/test_phase5_transaction_cache_verification.py::test_provider_failure_releases_lock_and_retry_can_succeed` | Same cause as #10; neither provider failure nor retry behavior is exercised. |
| 16 | `tests/test_phase7_observability.py::test_sync_observer_records_success_and_failure_without_resource_labels` | **PRODUCTION DEFECT.** The test returns `{"success": True}` and expects a success metric (`test_phase7_observability.py:33-54`). `observe_sync` only classifies `result["status"] == "SUCCESS"` as success; otherwise a dict is logged/counted as failure (`monitoring.py:290-318`). This is not an isolated test fake: the decorated `EventSyncService` also returns `{"success": True, ...}` (`event_sync_service.py:168,245`), and the Standing sync path returns the same contract (`standing_sync_service.py:236-348`). Successful syncs on these paths are therefore misreported by the current observer. `observe_sync` itself was not changed in the pre-existing worktree diff. |
| 17 | `tests/test_player_master_rebuild_service.py::test_multi_team_membership_keeps_one_canonical_player` | **CONTRACT UNRESOLVED; WORKTREE CHANGE IS RELEVANT.** The test expects an existing current membership at Team 10 to be closed when Team 11 is observed (`test_player_master_rebuild_service.py:103-160`). Current `record_current_squad` instead increments a conflict and skips (`player_team_membership_service.py:115-117`). The pre-existing worktree diff changed this exact branch from closing the other membership to fail-closed conflict handling, with transfer-evidence workflows added. The test describes older direct-transfer behavior; whether it should be updated or behavior changed requires transfer-policy approval. |
| 18 | `tests/test_player_master_rebuild_service.py::test_player_membership_service_closes_previous_team_on_transfer` | **CONTRACT UNRESOLVED; WORKTREE CHANGE IS RELEVANT.** The test expects `created=1` after observing a different Team (`test_player_master_rebuild_service.py:209-252`), but current `record_current_squad` returns a conflict without creating the membership. The modified service explicitly removed direct `close_other_current_memberships` from this path and introduced evidence-based transfer confirmation. Existing transfer implementation documentation describes pending/confirmed evidence; this test's expectation is inconsistent with that safety model unless it supplies confirmed evidence. |
| 19 | `tests/test_player_master_rebuild_service.py::test_player_sync_service_marks_membership_failure_as_failed` | **TEST FIXTURE MISMATCH.** The test passes `object()` as `db` (`test_player_master_rebuild_service.py:319-340`). Current `sync_team_squad` first loads Team through `TeamRepository.get_by_id`, which awaits `db.execute()` (`player_sync_service.py:519-529`; repository `team_repository.py:124+`). The test never injects a fake TeamRepository. |
| 20 | `tests/test_player_master_rebuild_service.py::test_player_sync_service_keeps_success_when_membership_is_skipped` | Same missing Team lookup setup as #19 (`test_player_master_rebuild_service.py:343-365`). |
| 21 | `tests/test_player_master_rebuild_service.py::test_player_sync_service_sync_team_squad_membership_success_keeps_outer_success` | Same missing Team lookup setup as #19 (`test_player_master_rebuild_service.py:368-392`). |
| 22 | `tests/test_player_master_rebuild_service.py::test_player_sync_service_sync_team_squad_membership_failure_sets_outer_failure` | Same missing Team lookup setup as #19 (`test_player_master_rebuild_service.py:395-417`). |
| 23 | `tests/test_player_master_rebuild_service.py::test_player_sync_service_sync_team_squad_skipped_membership_does_not_fail_outer_result` | Same missing Team lookup setup as #19 (`test_player_master_rebuild_service.py:420-443`). |
| 24 | `tests/test_player_master_rebuild_service.py::test_player_sync_service_sync_team_squad_membership_exception_returns_failure_result` | Same missing Team lookup setup as #19 (`test_player_master_rebuild_service.py:446-467`). The pre-existing `player_sync_service.py` diff replaced the prior provider-only flow with Team identity validation and a complete-snapshot contract, so these older mocks no longer reach their stated membership assertions. |
| 25 | `tests/test_standings_hardening.py::test_scheduler_registers_refresh_lineups_job` | **TEST DOUBLE MISMATCH.** `FakeSchedulerEngine.add_job` accepts only `(func, trigger, id, name, max_instances)` (`test_standings_hardening.py:671-680`). `LiveUpdateScheduler.start()` now registers the injury refresh job with `coalesce=True` and `misfire_grace_time=900` (`scheduler.py:648-659`); the fake raises on `coalesce` before the lineup assertion. Scheduler configuration is a pre-existing worktree change. |
| 26 | `tests/test_standings_hardening.py::test_scheduler_registers_refresh_events_job` | Same `FakeSchedulerEngine.add_job` signature mismatch as #25; startup fails while registering the earlier injury job. |
| 27 | `tests/test_standings_hardening.py::test_scheduler_registers_refresh_statistics_job` | Same `FakeSchedulerEngine.add_job` signature mismatch as #25. |
| 28 | `tests/test_sync_boundary_freeze.py::test_live_sync_updates_terminal_match_without_child_orchestration` | **TEST DOUBLE MISMATCH / STALE EXPECTATION.** Its local `Repo` has no `get_live_stale` (`test_sync_boundary_freeze.py:69-97`). Current `FixtureSyncService.sync_live_matches` always calls that repository method after processing the provider's live feed (`fixture_sync_service.py:1420+`; `MatchRepository.get_live_stale` at `match_repository.py:230+`). This recovery lookup is part of the current production contract; no test evidence establishes that it is “child orchestration.” |
| 29 | `tests/test_team_upsert_on_conflict.py::test_ensure_teams_exist_resolves_existing_masters_and_reports_missing` | **CONTRACT UNRESOLVED.** The exact-equality assertion omits `resolved` (`test_team_upsert_on_conflict.py:239-258`), while `TeamSyncService.ensure_teams_exist` returns that provider-to-local-ID mapping (`team_sync_service.py:331-394`). The extra field is present in current source, but this audit found no authoritative public response contract establishing whether it is intended. It is a response-shape mismatch, not a database/environment failure. |

## 4. Root-Cause Grouping and Environment Assessment

### Test double / fixture contract drift

Verified mismatches account for the failures in #2-5, #9-15, #19-27, and #28:

- SQLAlchemy result fakes omit `.scalars()`;
- DB fakes omit awaited `execute()` or Team identity setup;
- tests patch an old lock seam while production uses `run_with_resource_lock`;
- a scheduler fake omits newly used APScheduler keyword arguments;
- a match repository fake omits `get_live_stale`.

These are reproducible from the saved tracebacks and current source contracts.
They do not require a live database or Redis to explain.

### Stale assertions and open behavior contracts

- #1, #6-7 are assertions for older standings skip/SQL behavior.
- #8 and #29 are verified API/result shape mismatches whose intended contract
  is unknown.
- #17-18 conflict with the current evidence-based transfer policy; the
  implementation's worktree diff and transfer documentation support that
  policy, but tests and product ownership must decide whether the older
  expectations remain valid.

### Verified production behavior defect

Failure #16 is not an infrastructure problem: `observe_sync` misclassifies
successful decorated functions that return the established `success` boolean
shape. Metrics and log level/event are wrong for those successes. This audit
does not modify the observer; it should be addressed under separate
authorization.

### Database, Redis, and Python

- No full-suite failure traceback reports a PostgreSQL connection refusal,
  wrong database identity, migration failure, Redis connection failure, or
  cache isolation failure.
- The final audit probes used only read-only PostgreSQL `SELECT`, Redis
  `PING`, and Redis `INFO`; they did not write database/Redis state.
- The dedicated containers remain running. Application containers and volumes
  were not cleaned up or touched.
- Python 3.14 was used for the recorded run. Python 3.11 compatibility is not
  verified; none of the 29 observed failures is identified as a Python
  interpreter/dependency incompatibility from the available short tracebacks.

## 5. Worktree and Scope Safety

The repository already had extensive pre-existing unstaged and untracked
worktree changes, including changes to `app/services/scheduler.py`,
`app/services/player_sync_service.py`,
`app/services/player_team_membership_service.py`, and `app/monitoring.py`.
Those changes were preserved. The audit did not stage, revert, amend, or
commit anything.

The full suite was not rerun because the original final output exists and
tests can exercise database/cache behavior. No code/test fixes are proposed
or applied in this audit.

## 6. Follow-up Decisions Required

Before any remediation:

1. Decide whether `observe_sync` must recognize both `status="SUCCESS"` and
   the established `success=True` contract; the current behavior is a verified
   telemetry defect.
2. Decide whether `classify_retry_state` is a required `OddsSyncService` API
   or an obsolete test-only expectation.
3. Keep the fail-closed transfer semantics or explicitly authorize restoring
   direct membership transfer behavior; if keeping current semantics, align
   tests with the evidence-based transition path rather than bypassing it.
4. Confirm whether `TeamSyncService.ensure_teams_exist`'s `resolved` field is
   intended to be part of the return contract.
5. Update the stale fakes/assertions and missing League/LeagueSeason test
   setup only after the above decisions and a separate implementation scope
   are approved.
6. Run required regression stages under a verified Python 3.11 environment
   if CI parity is required. Any test execution must use the existing
   `fover_match_test` isolation guard and approved targets.

No environment cleanup or test rerun is authorized by this audit.
