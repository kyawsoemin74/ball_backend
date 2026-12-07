# Full Test Suite Reverification Report

Completed: 2026-12-05

## 1. Executive Summary

**Final verdict: BLOCKED.**

The test PostgreSQL databases, their schemas, and isolated Redis endpoint are
present and healthy. However, the current process has none of the required
pytest environment variables, including `APP_ENV`, the primary database and
Redis URLs, and either audit database URL. The fail-closed guard would reject
pytest before collection. Per the safety requirements, no pytest command was
run and no environment values or credentials were supplied or changed.

The most recent full-suite result is therefore not established. The prior
reported baseline of 1,453 passed, 29 failed, and 15 skipped is historical;
none of those failures can be classified as resolved or remaining from this
review.

## 2. Setup Report Verification

Reviewed [the audit database setup report](./AUDIT_TEST_DATABASES_SETUP_REPORT.md)
against the current repository and live test resources.

### Confirmed

- The test PostgreSQL container is `fover_match_test-postgres-1`
  (`6a27d51a56e9`), with Compose project `fover_match_test`, service
  `postgres`, loopback host binding `127.0.0.1:55432`, and healthy status.
- Read-only connections to all three databases on that instance reported
  Alembic revision `20261202_squad_auto_sync`. The primary database is owned
  by `fover_match_test`; the two audit databases are owned by their
  corresponding audit roles.
- The injury database contains the required `leagues`, `matches`,
  `match_injuries`, and `match_injury_sync_states` tables. The transfer
  database contains the required `players`, `teams`,
  `player_team_memberships`, `team_squad_sync_state`, and
  `player_team_transfer_evidence` tables.
- Both audit roles exist, can log in, and have no superuser, database/role
  creation, replication, or bypass-RLS privileges. Their current login
  credentials were not tested: no audit URLs or credentials are configured
  in this process.
- The test Redis container is in Compose project `fover_match_test`, service
  `redis`, bound to `127.0.0.1:56379`. A read-only ping to DB 15 succeeded.
- The test PostgreSQL/Redis services are distinct from the application
  PostgreSQL/Redis services, which carry project label `fover_backend`.
- [pytest.ini](../pytest.ini) loads `isolated_test_guard` with
  `addopts = -p isolated_test_guard`. The guard requires explicit test
  settings and validates the primary database, both audit databases, and
  Redis against fixed test-only targets
  ([isolated_test_guard.py](../isolated_test_guard.py):16-32, 35-75,
  87-119, 189-240).
- Test application initialization suppresses notification and WebSocket
  background workers when effective `APP_ENV` is `test`
  ([app/main.py](../app/main.py):48-62, 168-178). The guard additionally
  requires scheduler and Squad Auto Sync settings to be disabled.
- The setup report's combined result of **16 passed, 12 warnings** is
  corroborated as a historical result in that report only; it was not rerun
  here.

### Discrepancies and unresolved limitations

- **Current effective test configuration is absent.** `APP_ENV`,
  `SCHEDULER_ENABLED`, `SQUAD_AUTO_SYNC_ENABLED`, `DATABASE_URL`, `REDIS_URL`,
  `INJURY_AUD02_TEST_DATABASE_URL`, `TRANSFER_AUDIT_TEST_DATABASE_URL`, and
  `TEST_DATABASE_URL` are all unset in the current process. The setup report
  also says the temporary audit-role passwords were not retained.
- The setup report recorded API/worker IDs `f5a2ed902747` and
  `c2393a8f1765`. Current API/worker IDs are `a0e109fa0974` and
  `acf04c7f111d`, created and started on 2026-12-05 at approximately
  08:18 UTC. They still belong to the separate `fover_backend` project.
  This review did not restart or modify them; the reason for the ID change
  cannot be determined from read-only evidence.
- The report says no `.gitignore` change was made during the audit-database
  setup. The current worktree does contain seven added test allowlist entries
  in `.gitignore`; they expose league/squad tests, not the transfer or
  background-worker tests listed below. Because the worktree was already
  dirty, the provenance of these lines is unresolved.
- Python 3.11 is not installed locally and no CI result is available.
  `py -0p` lists only Python 3.14.

## 3. Git Change Review

`git status --short`, `git diff --stat`, the full unstaged `git diff` output with setup-relevant
hunks reviewed, `git diff --cached --stat`, the `.gitignore`/`pytest.ini`
hunks, and `git check-ignore -v` were inspected. At the inventory snapshot
there were **31 modified tracked files**, **64 untracked non-ignored files**,
and **no staged files**. This report, created after that snapshot, is an
additional untracked file. The pre-existing worktree is broad; this review
does not attribute all of it to the audit database setup.

### Modified tracked files

```text
.env.example
.gitignore
alembic/env.py
app/api/admin_leagues.py
app/api/admin_player_sync.py
app/api/leagues.py
app/api/teams.py
app/api/v2/player_contracts.py
app/core/config.py
app/main.py
app/models/__init__.py
app/models/player_team_membership.py
app/monitoring.py
app/providers/base/football_api_client.py
app/providers/player_provider.py
app/repositories/league_season_repository.py
app/repositories/player_team_membership_repository.py
app/repositories/team_repository.py
app/services/home_service.py
app/services/league_grouping_service.py
app/services/league_identity_recovery_service.py
app/services/league_season_sync_service.py
app/services/league_sync_service.py
app/services/player_sync_service.py
app/services/player_team_membership_service.py
app/services/scheduler.py
app/services/team_service.py
pytest.ini
tests/test_injury_postgresql_aud02.py
tests/test_resource_lock.py
tests/test_squad_photo_sync.py
```

### Untracked, non-ignored files

```text
alembic/versions/20261127_add_player_team_transfer_evidence.py
alembic/versions/20261127_team_squad_membership.py
alembic/versions/20261202_squad_auto_sync_state.py
app/models/player_team_transfer_evidence.py
app/models/team_squad_sync_state.py
app/repositories/player_team_transfer_evidence_repository.py
app/repositories/team_squad_sync_state_repository.py
app/services/league_read_service.py
app/services/squad_auto_sync_service.py
docker-compose.match-test.yml
docs/AUDIT_TEST_DATABASES_SETUP_REPORT.md
docs/FULL_TEST_SUITE_FAILURE_TRIAGE_AUDIT.md
docs/FULL_TEST_SUITE_FAILURE_TRIAGE_IMPLEMENTATION_PLAN.md
docs/FULL_TEST_SUITE_FAILURE_TRIAGE_IMPLEMENTATION_REPORT.md
docs/ISOLATED_TEST_ENVIRONMENT_IMPLEMENTATION_PLAN.md
docs/ISOLATED_TEST_ENVIRONMENT_IMPLEMENTATION_REPORT.md
docs/LEAGUE_API_CURRENT_SEASON_FIX_DESIGN.md
docs/LEAGUE_API_CURRENT_SEASON_FIX_IMPLEMENTATION_PLAN.md
docs/LEAGUE_API_CURRENT_SEASON_NULL_ROOT_CAUSE_AUDIT.md
docs/LEAGUE_CURRENT_SEASON_DATABASE_INTEGRITY_AUDIT.md
docs/LEAGUE_MASTER_SYSTEM_DOCKER_DATABASE_AUDIT.md
docs/LEAGUE_MASTER_SYSTEM_FULL_AUDIT.md
docs/LEAGUE_SEASON_VALIDATION_RULE_AUDIT.md
docs/MATCH_REGRESSION_FAILURES_ROOT_CAUSE_AUDIT.md
docs/MATCH_TEST_FAILURE_FIX_IMPLEMENTATION_PLAN.md
docs/MATCH_TEST_FAILURE_FIX_IMPLEMENTATION_REPORT.md
docs/PLAYER_SQUAD_AUTO_SYNC_DOCKER_RUNTIME_VERIFICATION_REPORT.md
docs/PLAYER_SQUAD_AUTO_SYNC_EXISTING_DOCKER_END_TO_END_VERIFICATION_REPORT.md
docs/PLAYER_SQUAD_AUTO_SYNC_FINAL_TECHNICAL_DESIGN.md
docs/PLAYER_SQUAD_AUTO_SYNC_IMPLEMENTATION_PLAN.md
docs/PLAYER_SQUAD_AUTO_SYNC_LOCAL_RUNTIME_VERIFICATION_REPORT.md
docs/PLAYER_SQUAD_AUTO_SYNC_PHASE_2_1_AUDIT_REPORT.md
docs/PLAYER_SQUAD_AUTO_SYNC_PHASE_2_2_FINAL_TECHNICAL_DESIGN.md
docs/PLAYER_SQUAD_AUTO_SYNC_PHASE_A_ELIGIBILITY_CAPACITY_AUDIT.md
docs/PLAYER_SQUAD_AUTO_SYNC_PHASE_B_DESIGN_REVIEW.md
docs/PLAYER_SQUAD_AUTO_SYNC_PHASE_B_FINAL_TECHNICAL_DESIGN.md
docs/PLAYER_SQUAD_AUTO_SYNC_RUNTIME_VERIFICATION_REPORT.md
docs/PLAYER_SQUAD_AUTO_SYNC_STEP_1_RUNTIME_BLOCKER_FIX_REPORT.md
docs/PLAYER_SQUAD_AUTO_SYNC_STEP_1_TEST_FAILURE_ROOT_CAUSE_AUDIT.md
docs/PLAYER_SQUAD_AUTO_SYNC_STEP_2_1_ROOT_CAUSE_CONFIRMATION_REPORT.md
docs/PLAYER_SQUAD_AUTO_SYNC_STEP_2_2_MINIMAL_FIX_DESIGN.md
docs/PLAYER_SQUAD_AUTO_SYNC_STEP_2_3_MINIMAL_FIX_IMPLEMENTATION_PLAN.md
docs/PLAYER_SQUAD_AUTO_SYNC_STEP_2_3_PHASE_1_FIXTURE_NULL_PROTECTION_REPORT.md
docs/PLAYER_SQUAD_AUTO_SYNC_STEP_2_3_PHASE_2_1_PROVIDER_EVIDENCE_VERIFICATION_REPORT.md
docs/PLAYER_SQUAD_AUTO_SYNC_STEP_2_3_PHASE_2_SEASON_MAINTENANCE_EVIDENCE_AUDIT.md
docs/PLAYER_SQUAD_AUTO_SYNC_STEP_2_ELIGIBILITY_ZERO_ROOT_CAUSE_AUDIT.md
docs/PLAYER_SQUAD_GET_PROVIDER_CACHE_AUDIT_REPORT.md
docs/PLAYER_SQUAD_PROVIDER_REQUEST_COST_AUDIT.md
docs/PLAYER_TRANSFER_HANDLING_CONCURRENCY_RESTART_VERIFICATION_REPORT.md
docs/PLAYER_TRANSFER_HANDLING_IMPLEMENTATION_PLAN.md
docs/PLAYER_TRANSFER_HANDLING_IMPLEMENTATION_REPORT.md
docs/PLAYER_TRANSFER_HANDLING_POSTGRESQL_RUNTIME_VERIFICATION_REPORT.md
docs/PROVIDER_REQUEST_ARCHITECTURE_AUDIT.md
docs/SQUAD_PLAYER_MEMBERSHIP_AUDIT.md
docs/SQUAD_PLAYER_MEMBERSHIP_DESIGN_PROPOSAL.md
isolated_test_guard.py
requirements-test.txt
tests/test_league_cache_versioning.py
tests/test_league_current_season_api.py
tests/test_league_read_service.py
tests/test_player_provider_squad_snapshot.py
tests/test_squad_membership_sync.py
tests/test_team_squad_membership_migration.py
tests/test_team_squad_postgres_reads.py
```

### Required files present but ignored by Git

The `.gitignore` rule `tests/*` ignores the following files, confirmed by
`git check-ignore -v`. They exist in the workspace but are not tracked:

- `tests/test_isolated_background_worker_guard.py`
- `tests/test_player_team_transfer_postgresql_runtime.py`
- `tests/test_player_team_transfer_full_service_postgresql.py`
- `tests/test_player_team_transfer_concurrency_postgresql.py`

`tests/test_injury_postgresql_aud02.py` is tracked and modified. The guard
plugin itself, `isolated_test_guard.py`, is untracked (but present and
referenced by `pytest.ini`). Thus, both the transfer regression tests and
background-worker guard test are missing from Git tracking.

The setup-related changes described by the setup report include the guard,
test-only background startup checks, injury/transfer test target assertions,
and two independently owned audit databases. The current diff also contains
many unrelated or pre-existing changes; no files were staged or altered in
this review except creation of this report.

## 4. Environment Safety Verification

| Check | Result | Evidence |
|---|---|---|
| Explicit `APP_ENV=test` | **FAIL — missing** | Process environment check reports `APP_ENV=UNSET`; guard requires it at `isolated_test_guard.py:88`. |
| Primary test DB URL | **FAIL — missing** | `DATABASE_URL=UNSET`; guard requires explicit exact target `fover_match_test`, role `fover_match_test`, host `127.0.0.1`, port `55432`. |
| Injury audit URL | **FAIL — missing** | `INJURY_AUD02_TEST_DATABASE_URL=UNSET`; no fallback is permitted. |
| Transfer audit URL | **FAIL — missing** | `TRANSFER_AUDIT_TEST_DATABASE_URL=UNSET`; no fallback is permitted. |
| Redis URL | **FAIL — missing** | `REDIS_URL=UNSET`; guard requires `127.0.0.1:56379/15`. |
| Scheduler/auto-sync disabled | **FAIL — not explicitly configured** | Both `SCHEDULER_ENABLED` and `SQUAD_AUTO_SYNC_ENABLED` are unset; guard requires explicit false/0. |
| Unsafe fallback variable | Pass | `TEST_DATABASE_URL` is unset. |
| Live test PostgreSQL isolation | Pass | Exact test Compose label, service, health, and loopback port verified. |
| Audit databases/schema | Pass, with credential limitation | Both owners, revisions, roles, and required tables verified read-only. Audit-role URL login was not tested. |
| Test Redis service | Pass, with URL limitation | Exact test project/service and loopback port verified; direct ping to DB 15 succeeded. The process-level URL is absent. |
| Guard configuration | Pass statically | `pytest.ini` loads the present guard; it validates targets before collection. The guard was not executed in this review. |
| Test worker suppression | Pass statically | `app/main.py` gates notification/WebSocket workers on test environment; no application test was initialized here. |
| Application service separation | Pass with discrepancy | App DB/Redis are in `fover_backend`; current API/worker IDs differ from the setup report. No cause established. |
| Application/production mutation during this review | None performed | Only repository reads, Docker inspection, direct DB metadata/table reads, and Redis PING were run. No pytest, migration, or service command was run. |

**Stop condition:** The missing environment variables are a safety blocker.
The guard would reject pytest during configuration (before test collection),
starting with the missing `APP_ENV`; additional required variables are also
absent. No full-suite or collection command was attempted.

## 5. Full Test Suite Results

| Item | Current review |
|---|---|
| Exact full-suite command | **None executed** |
| Python version | Python 3.14 is the only locally installed version (`py -0p`). |
| Pytest version | Not queried; no pytest command was run. |
| Tests collected / passed / failed / skipped / errors | Not available; suite was not run. |
| Duration | Not applicable. |

No current test result is claimed.

Historical setup verification only:

```text
py -3.14 -m pytest -q tests\test_injury_postgresql_aud02.py
  11 passed (after fixture cleanup correction)

py -3.14 -m pytest -q tests\test_player_team_transfer_postgresql_runtime.py tests\test_player_team_transfer_full_service_postgresql.py tests\test_player_team_transfer_concurrency_postgresql.py --tb=short
  4 passed

py -3.14 -m pytest -q tests\test_isolated_background_worker_guard.py --tb=short
  1 passed

py -3.14 -m pytest -q tests\test_injury_postgresql_aud02.py tests\test_player_team_transfer_postgresql_runtime.py tests\test_player_team_transfer_full_service_postgresql.py tests\test_player_team_transfer_concurrency_postgresql.py tests\test_isolated_background_worker_guard.py --tb=short
  16 passed, 12 warnings
```

These are results recorded in the setup report, not reruns from this
verification. Python 3.11 compatibility remains unverified; no CI run was
performed.

## 6. Failure Comparison

The prior baseline was **1,453 passed, 29 failed, 15 skipped** under Python
3.14. The complete suite was not rerun, so:

- Failures resolved: **not determinable**.
- Failures still present: **not determinable**.
- New failures: **not determinable**.
- Comparison reliability: **none**; the old result predates this
  verification and there is no new pytest run.

The 29 entries below are the last recorded failure inventory from
[the triage audit](./FULL_TEST_SUITE_FAILURE_TRIAGE_AUDIT.md). They are not
asserted to remain current. The historical inventory records diagnoses and
test/source symptoms, not raw current-run traceback messages; no current
error messages exist because no tests ran.

## 7. Failure-by-Failure Classification

| # | Previously failing node ID | Last recorded symptom / diagnosis | Historical category | Current status |
|---:|---|---|---|---|
| 1 | `tests/test_allowed_leagues.py::test_standing_service_sync_standings_skips_unallowed_league` | Test expected legacy success; service returned `league_not_allowed`. | Incorrect/stale test expectation (skip contract unresolved in original audit). | Not rerun. |
| 2 | `tests/test_allowed_leagues.py::test_standing_service_sync_standings_multi_group_flattened_rows` | Fake DB did not resolve League/LeagueSeason; provider flatten path was not reached. | Test fixture defect. | Not rerun. |
| 3 | `tests/test_allowed_leagues.py::test_standing_service_persists_standing_metadata_fields` | Same missing League/LeagueSeason setup; insert path was not reached. | Test fixture defect. | Not rerun. |
| 4 | `tests/test_league_scheduler_hardening.py::test_refresh_odds_continues_after_match_exception` | Fake result lacked `scalars().all()` used by pending reconciliation; processed count remained zero. | Mock/patch defect. | Not rerun. |
| 5 | `tests/test_league_scheduler_hardening.py::test_refresh_odds_skips_fresh_snapshot` | Same fake result mismatch aborting before snapshot assertions. | Mock/patch defect. | Not rerun. |
| 6 | `tests/test_league_structure_resolver.py::test_resolver_uses_match_season_before_league_season` | Assertion expected `standings.season`; current query filters joined `league_seasons.season`. | Incorrect/stale test expectation. | Not rerun. |
| 7 | `tests/test_league_structure_resolver.py::test_resolver_falls_back_to_league_season_and_logs` | Same obsolete SQL expectation for the LeagueSeason join. | Incorrect/stale test expectation. | Not rerun. |
| 8 | `tests/test_live_active_registry_phase4.py::test_phase3_provider_identity_regression` | Test called absent `classify_retry_state`; current class exposes other retry methods. | Unknown / contract requires investigation. | Not rerun. |
| 9 | `tests/test_live_identity_phase3.py::test_live_sync_uses_live_feed_and_returns_persisted_registry_update` | Synchronous `MagicMock.execute()` was awaited; stale fake also omitted current recovery lookup. | Mock/patch defect. | Not rerun. |
| 10 | `tests/test_phase5_transaction_cache_verification.py::test_success_commits_before_match_cache_invalidation` | DB fake lacked async `execute()` for the current resource lock. | Mock/patch defect. | Not rerun. |
| 11 | `tests/test_phase5_transaction_cache_verification.py::test_failure_rolls_back_without_registry_or_cache` | Same resource-lock fake mismatch. | Mock/patch defect. | Not rerun. |
| 12 | `tests/test_phase5_transaction_cache_verification.py::test_commit_failure_rolls_back_without_publishing_derived_state` | Same resource-lock fake mismatch before commit path. | Mock/patch defect. | Not rerun. |
| 13 | `tests/test_phase5_transaction_cache_verification.py::test_redis_failure_after_commit_does_not_rollback_database` | Same resource-lock fake mismatch before Redis failure path. | Mock/patch defect. | Not rerun. |
| 14 | `tests/test_phase5_transaction_cache_verification.py::test_registry_failure_isolated_after_commit` | Same resource-lock fake mismatch before registry/cache behavior. | Mock/patch defect. | Not rerun. |
| 15 | `tests/test_phase5_transaction_cache_verification.py::test_provider_failure_releases_lock_and_retry_can_succeed` | Same resource-lock fake mismatch before provider/retry behavior. | Mock/patch defect. | Not rerun. |
| 16 | `tests/test_phase7_observability.py::test_sync_observer_records_success_and_failure_without_resource_labels` | `observe_sync` classified `{"success": True}` without `status="SUCCESS"` as failure; successful services use the boolean contract. | Application code defect (historical audit finding). | Not rerun. |
| 17 | `tests/test_player_master_rebuild_service.py::test_multi_team_membership_keeps_one_canonical_player` | Test expected automatic cross-Team close; current flow rejects without transfer evidence. | Incorrect expectation against approved transfer policy / prior contract conflict. | Not rerun. |
| 18 | `tests/test_player_master_rebuild_service.py::test_player_membership_service_closes_previous_team_on_transfer` | Test expected direct membership close/create without confirmed evidence. | Incorrect expectation against approved transfer policy / prior contract conflict. | Not rerun. |
| 19 | `tests/test_player_master_rebuild_service.py::test_player_sync_service_marks_membership_failure_as_failed` | Test passed `object()` as DB; current service first awaits Team lookup. | Test fixture defect. | Not rerun. |
| 20 | `tests/test_player_master_rebuild_service.py::test_player_sync_service_keeps_success_when_membership_is_skipped` | Same missing Team lookup setup. | Test fixture defect. | Not rerun. |
| 21 | `tests/test_player_master_rebuild_service.py::test_player_sync_service_sync_team_squad_membership_success_keeps_outer_success` | Same missing Team lookup setup; current complete-snapshot contract differs. | Test fixture / expectation mismatch. | Not rerun. |
| 22 | `tests/test_player_master_rebuild_service.py::test_player_sync_service_sync_team_squad_membership_failure_sets_outer_failure` | Same missing Team lookup setup; current identity outcome was not reached. | Test fixture / expectation mismatch. | Not rerun. |
| 23 | `tests/test_player_master_rebuild_service.py::test_player_sync_service_sync_team_squad_skipped_membership_does_not_fail_outer_result` | Same missing Team lookup setup; current empty-snapshot contract differs. | Test fixture / expectation mismatch. | Not rerun. |
| 24 | `tests/test_player_master_rebuild_service.py::test_player_sync_service_sync_team_squad_membership_exception_returns_failure_result` | Same missing Team setup; current service propagates unexpected write exceptions. | Test fixture / expectation mismatch. | Not rerun. |
| 25 | `tests/test_standings_hardening.py::test_scheduler_registers_refresh_lineups_job` | Fake scheduler did not accept current `coalesce`/`misfire_grace_time` options. | Mock/patch defect. | Not rerun. |
| 26 | `tests/test_standings_hardening.py::test_scheduler_registers_refresh_events_job` | Same scheduler fake signature mismatch during earlier job registration. | Mock/patch defect. | Not rerun. |
| 27 | `tests/test_standings_hardening.py::test_scheduler_registers_refresh_statistics_job` | Same scheduler fake signature mismatch during earlier job registration. | Mock/patch defect. | Not rerun. |
| 28 | `tests/test_sync_boundary_freeze.py::test_live_sync_updates_terminal_match_without_child_orchestration` | Fake repository lacked current `get_live_stale()` lookup. | Test fixture / stale expectation. | Not rerun. |
| 29 | `tests/test_team_upsert_on_conflict.py::test_ensure_teams_exist_resolves_existing_masters_and_reports_missing` | Exact-equality assertion omitted the current `resolved` mapping. | Incorrect test expectation / response-contract mismatch. | Not rerun. |

## 8. Final Verdict

**BLOCKED** — the test infrastructure exists, but required process-level
database, Redis, environment, and audit-role credentials are unavailable.
Running pytest would fail the guard before collection; bypassing the guard,
substituting `fover_match_test` for either audit database, or retrieving
credentials from an application `.env` would violate the requested safety
rules.

## 9. Recommended Next Step

Have the environment owner securely provide the approved test-only process
configuration and audit-role credentials, then rerun the guard and full suite.
Do not use application or production credentials, and do not weaken or bypass
the guard.
