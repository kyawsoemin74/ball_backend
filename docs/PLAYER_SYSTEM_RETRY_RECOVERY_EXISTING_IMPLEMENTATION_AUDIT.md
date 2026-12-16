# Phase 3.1 — Player System Retry / Recovery Existing Implementation Audit

**Audit date:** 2026-12-07
**Mode:** Read-only source, migration, test, and prior-report audit
**Verdict:** **PASS WITH GAPS**

## 1. Executive Summary

The repository does not contain one Player-wide retry or recovery subsystem. It has separate mechanisms with different guarantees:

- **Injury ingestion** has the clearest durable retry lifecycle: PostgreSQL state, a two-minute token-fenced claim, bounded backoff intervals, and scheduled rediscovery. However, the retry policy treats HTTP 400, 401, and 403 like other provider errors and can retry them indefinitely. “Maximum attempts” is a per-scheduler-run candidate limit, not a lifetime attempt ceiling.
- **Squad Auto Sync** has durable per-Team claims, retries, lease recovery, fencing, and historical isolated Docker crash/restart evidence. It is explicitly closed by the project owner and must remain inactive; the feature flag defaults to false. This audit did not activate or run it.
- **Lineup, event, and identity writes** rely mainly on periodic Match refreshes and transaction rollback, not a Player retry queue. Lineup diagnostics have a `retry_eligible` field, but no repository query or worker consumes that field. Event candidate discovery depends on Redis-backed active-Match keys.
- **Transfer evidence** is durable and replayed through later successful Squad snapshots. It is not a retry queue and has no independent scheduled recovery job. Phase 1 remains treated as accepted and is not redesigned here.
- **Player profile refresh** is not implemented as a lifecycle. The Provider exposes `GET /players?id=...`, but no caller, scheduled job, refresh timestamp, or retry state was found.
- **Player identity readiness flags** can label some outcomes retryable in memory, but do not by themselves persist a retry attempt or schedule work.

The canonical provider identity, injury claim fencing, Squad claim fencing, and membership uniqueness have strong source-level safeguards. No critical data-loss defect was established in this source-only audit. The main gaps are inconsistent Provider error policy, missing durable retry state for several Player writes, incomplete operator recovery visibility, and no fresh runtime verification for this audit.

## 2. Audit Scope and Safety Confirmation

Inspected the Player model/repository, identity resolution, Provider clients, injury ingestion and state, Squad sync and state, membership and transfer evidence, lineup/event integration, database session/lock ownership, Worker/Scheduler, Player-related APIs, monitoring, migrations, tests, and existing technical/runtime reports.

**Safety:** No source, test, migration, database record/schema, Redis key, service, Worker, Scheduler, or configuration was changed. No database or Redis connection was opened. No tests, migrations, API requests, Provider requests, Docker commands, or sync operations were run. No `.env` credentials were inspected. The requested report did not exist at baseline and was created as the only audit deliverable.

## 3. Git / Worktree Baseline

- **Branch:** `old-working`
- **HEAD:** `767774d0081eefd4432f8cecdcf97aff8d384765`
- **Initial `git status --short --untracked-files=all`:** 106 entries (31 modified, 75 untracked).
- The entries below were present before the audit; they were preserved. The requested report was absent initially.
- **During-audit revision change:** The branch subsequently advanced to `4a4af0375b16775e2c605142800a439cb5a4afa8` (`auto sync`), whose parent is the recorded initial HEAD. This commit was not created by this audit. Its 107 changed paths correspond to the initial dirty source/docs/tests plus the first draft of this report.
- **Recheck at final HEAD:** Player source files are clean in the worktree and the core retry/recovery paths cited below were rechecked against `4a4af03`. The audit conclusions apply to that committed source state. The final worktree has only this report modified for source citations and whitespace cleanup; no application source change is present.

Modified:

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

Untracked:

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
docs/FULL_TEST_SUITE_REVERIFICATION_REPORT.md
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
docs/PLAYER_MASTER_COMPLETE_IMPLEMENTATION_AUDIT.md
docs/PLAYER_SQUAD_AUTO_SYNC_503_RETRY_BUG_FIX_REPORT.md
docs/PLAYER_SQUAD_AUTO_SYNC_COMPLETE_GAP_AUDIT.md
docs/PLAYER_SQUAD_AUTO_SYNC_CRASH_RESTART_RECOVERY_REPORT.md
docs/PLAYER_SQUAD_AUTO_SYNC_DESIGN_CODE_COMPATIBILITY_AUDIT.md
docs/PLAYER_SQUAD_AUTO_SYNC_DOCKER_E2E_VERIFICATION_REPORT.md
docs/PLAYER_SQUAD_AUTO_SYNC_DOCKER_RUNTIME_VERIFICATION_REPORT.md
docs/PLAYER_SQUAD_AUTO_SYNC_EXISTING_DOCKER_END_TO_END_VERIFICATION_REPORT.md
docs/PLAYER_SQUAD_AUTO_SYNC_FINAL_TECHNICAL_DESIGN.md
docs/PLAYER_SQUAD_AUTO_SYNC_FULL_DOCKER_E2E_REVERIFICATION_REPORT.md
docs/PLAYER_SQUAD_AUTO_SYNC_IMPLEMENTATION_PLAN.md
docs/PLAYER_SQUAD_AUTO_SYNC_IMPLEMENTATION_REPORT.md
docs/PLAYER_SQUAD_AUTO_SYNC_LOCAL_RUNTIME_VERIFICATION_REPORT.md
docs/PLAYER_SQUAD_AUTO_SYNC_PHASE_2_1_AUDIT_REPORT.md
docs/PLAYER_SQUAD_AUTO_SYNC_PHASE_2_2_FINAL_TECHNICAL_DESIGN.md
docs/PLAYER_SQUAD_AUTO_SYNC_PHASE_A_ELIGIBILITY_CAPACITY_AUDIT.md
docs/PLAYER_SQUAD_AUTO_SYNC_PHASE_B_DESIGN_REVIEW.md
docs/PLAYER_SQUAD_AUTO_SYNC_PHASE_B_FINAL_TECHNICAL_DESIGN.md
docs/PLAYER_SQUAD_AUTO_SYNC_PRODUCTION_READINESS_AUDIT_REPORT.md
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
docs/PLAYER_SQUAD_AUTO_SYNC_WORKER_RUNTIME_VERIFICATION_REPORT.md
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

The dirty source files were read in their current worktree form, not compared against or restored to HEAD. No pre-existing report was overwritten.

## 4. Player System Module Inventory

| Module | Existing implementation / dependency | Retry or recovery ownership |
|---|---|---|
| Player identity resolution | [`PlayerIdentityResolutionService`](../app/services/player_identity_resolution_service.py#L90) resolves exact `(provider, provider_id)` identity; [`PlayerRepository`](../app/repositories/player_repository.py#L69) performs the upsert. | No independent queue. Readiness values such as `retryable=True` are in-memory results. |
| Player Master / repository | [`Player`](../app/models/player.py#L6) and PostgreSQL upserts store canonical identity and profile fields. | No profile freshness, attempt, retry, or lease state. |
| Profile fetch/update | [`PlayerProvider.get_player`](../app/providers/player_provider.py#L16) exposes the Provider request. | No call site or refresh lifecycle found; no scheduled retry. |
| Player-Team membership | [`PlayerTeamMembershipService`](../app/services/player_team_membership_service.py#L491) reconciles complete snapshots and transfer evidence. | Replayed snapshots can resume reconciliation; no separate membership retry queue. |
| Transfer evidence | [`PlayerTeamTransferEvidence`](../app/models/player_team_transfer_evidence.py#L16) and its repository persist PENDING/terminal evidence. | Expiry and transitions are evaluated during later successful complete-Squad reconciliation, not by a dedicated worker. |
| Squad processing | [`PlayerSyncService.sync_team_squad`](../app/services/player_sync_service.py#L519) validates and persists a complete snapshot. | Direct/manual path records attempt outcome; closed Auto Sync path owns retry/claim state when enabled. |
| Provider integration | [`FootballAPIClient`](../app/services/base/football_client.py#L145), [`PlayerProvider`](../app/providers/player_provider.py#L24), and `InjuryProvider`. | Generic transport retries are separate from Injury and Squad durable scheduling. |
| Database transactions | [`app/db`](../app/db/__init__.py) creates async sessions without automatic commit; [`resource_lock.py`](../app/services/resource_lock.py#L24) uses PostgreSQL transaction-scoped advisory locks. | Endpoint/Scheduler owns commit and rollback. Locks are not Redis locks. |
| Worker and Scheduler | [`worker.py`](../worker.py#L16) starts `scheduler_service`; [`LiveUpdateScheduler.start`](../app/services/scheduler.py#L560) registers periodic jobs. | Jobs are process-scheduled; durable state, where present, is in PostgreSQL. |
| APIs / manual operations | V2 Player routes are read-only; active-admin routes can trigger Squad-photo, Injury, lineup, or event sync. | Manual routes do not provide a general failed-operation list, retry history, or exhausted-operation recovery. |
| Monitoring and logging | Generic Provider/Scheduler metrics, structured sync logs, Squad-specific metrics, and Injury state fields. | Coverage differs by operation; no single Player retry dashboard or recovery history. |

`PlayerMasterRebuildService` and `PlayerEventReconciliationService` exist as service utilities, but repository search found no production API or Scheduler call site for their rebuild/reconciliation entry points. Their existence is not evidence of automatic recovery.

## 5. Existing Retry Mechanisms

| Operation / entry point | Trigger and mechanism | Delay / maximum / stored state | Final failure and recovery |
|---|---|---|---|
| Generic Provider request | `FootballAPIClient.request()` loops `retries + 1` times (default three total) and catches all exceptions, including `HTTPStatusError`. | No delay, jitter, or Retry-After handling; attempt count is in process only. Metrics count retries and request outcomes. | Returns `None` after final exception. No operation-level durable retry record from this method. |
| Metadata Provider request | `request_with_metadata()` retries HTTP 5xx and exceptions when configured with retries; 4xx are returned immediately. | Default is two retries, no delay. It captures status and Retry-After metadata. Actual `PlayerProvider.collect_team_squad()` and `InjuryProvider.get_injuries()` pass `retries=0`, leaving retry timing to their service layers. | Returns a diagnostic response. No persistence is owned by the HTTP client. |
| Injury scheduled/manual ingestion | `InjurySyncService.sync_initial_ingestion()` claims a fixture, commits the claim, calls Provider preparation, then persists success/failure under the claim token. | Two-minute lease; backoff 30m, 1h, 2h, then 6h (saturated). Parseable numeric/date Retry-After moves the retry to the later of backoff and Provider time. `consecutive_failure_count` is durable, but there is no lifetime maximum. `INJURY_REFRESH_MAX_ATTEMPTS=20` limits candidates selected per Scheduler run, not retries per fixture. | `FAILED` remains eligible at `next_eligible_at`; the 15-minute Scheduler rediscovers it. A committed abandoned PENDING claim is eligible after its lease time. |
| Closed Squad Auto Sync | Source has `SquadAutoSyncService.run_batch()`, a PostgreSQL claim, Provider collection, and fenced persistence. It is gated by `SQUAD_AUTO_SYNC_ENABLED` and the project owner has closed Phase 2. | Five retries by default; exponential delay, capped by configured maximum. HTTP 429 can use Retry-After; other 4xx are permanent, 5xx retry, identity errors permanent, PARTIAL retryable. Retry count, next retry, error category, provider-attempt count, lease owner/token persist in `team_squad_sync_state`. | Beyond configured retries becomes EXHAUSTED; permanent errors become FAILED. Expired claims are recovered at the start of `run_batch()`. Disabled early return occurs before recovery. No activation or runtime test was performed here. |
| Lineup refresh and Player identity | Scheduler selects upcoming Matches every 15 minutes; on failed sync it rolls back and does not touch the successful-refresh cooldown. On missing IDs it may persist a partial diagnostic and still touch the cooldown. | No Player-level attempt count or retry timestamp. Whole-match refresh/cooldown is the retry cadence. `missing_lineup_identities.retry_eligible` and `observation_count` are stored, but no worker query consumes `retry_eligible`. | Failures can be revisited by a later Match refresh; no bounded Player-level retries, dead-letter state, or operator retry history. |
| Event refresh and Player identity | Scheduled refresh re-fetches active Matches and upserts canonical Players while replacing Match events transactionally. | No Player retry state. Candidate IDs come from Redis active-Match keys; event job runs every 600 seconds. | Job retries only while Match remains a candidate and the event refresh interval is due. There is no durable Player event work queue. |
| Transfer reconciliation | New successful complete-Squad snapshots call Team A omission / Team B appearance reconciliation. | PENDING evidence has a seven-day expiry set by repository writes; no transfer attempt counter or retry timestamp. Expiry is lazy. | Later snapshots can confirm, cancel, reject, or expire evidence. Without a later valid snapshot, pending evidence is not independently swept. |
| Direct Squad photo/manual sync | Admin API invokes `PlayerSyncService.sync_team_squad()` under a PostgreSQL advisory lock and commits its result. | No durable retry classification or scheduled retry is provided by this endpoint. `record_attempt()` is called without `sync_status`, `next_retry_at`, or `retry_count` from these direct failure branches. | Request returns an error response; operator must invoke again. The attempt outcome/error code may be stored, but the prior status/retry schedule is not advanced by this path. |
| Profile refresh / rebuild utilities | `PlayerProvider.get_player()` and `PlayerMasterRebuildService.rebuild()` exist. | No discovered caller, durable attempt state, retry schedule, or Scheduler registration. | Not automatically recoverable as a profile-refresh operation. |

## 6. Failure Classification

| Failure | Verified current behavior | Assessment |
|---|---|---|
| Network timeout | Generic `request()` retries any exception up to its configured limit. Metadata requests retry exceptions if retries are enabled. Injury and Squad Provider calls disable nested retries and rely on service retry state. | No single policy. Injury failure is durably retried; direct generic calls have only in-process attempts. |
| HTTP 429 | Generic `request()` treats it as an exception and retries without honoring Retry-After. Metadata requests return 429 immediately when called with `retries=0`; Injury persists Retry-After-aware backoff; Squad Auto Sync persists Retry-After-aware retry. | Operation-dependent; Injury and Squad behavior is better defined than generic transport. |
| HTTP 500–599 | Generic request retries without delay. Metadata request can retry without delay when configured; current Injury/Squad call sites disable this inner retry. Injury and Squad schedule durable retries. | Durable Injury/Squad retry exists; global provider transport can produce duplicate fast requests if used with defaults. |
| HTTP 400 | Generic request retries it because it catches `HTTPStatusError` without excluding client errors. Metadata request returns it. Injury maps all HTTP >=400 to provider failure and schedules retry. Squad classifies 4xx other than 429 as permanent. | Inconsistent classification. Injury can repeatedly retry a deterministic bad request; generic transport does not distinguish it. |
| HTTP 401 / 403 | Generic request retries as an exception. Metadata request returns the status. Injury maps these to the same `provider_error` state as other HTTP failures, and durable backoff makes them eligible again indefinitely. Squad classifies them as non-retryable 4xx. | HIGH reliability gap in Injury policy; auth/configuration failures are not terminal there. No shared cross-Player policy. |
| Invalid / malformed Provider response | Squad maps incomplete payloads to PARTIAL (retryable) and identity errors to permanent. Injury maps malformed/invalid payloads to FAILED with backoff and rediscovery. Lineup returns a failure or partial result; event validation rejects the whole response. | Invalid data may be retried indefinitely in Injury; no permanent malformed-data classification or terminal cap is established. |
| Temporary database failure | No universal SQL transaction retry wrapper was found. Injury claims are committed before Provider I/O; after an unexpected persistence failure, an active token remains until lease deadline and can then be reclaimed. Squad claims are durable/fenced, with expired-lease recovery on a later batch. Match jobs generally rollback and depend on another scheduled pass. | Recoverable in some durable workflows, but retry delay/attempt accounting differs. |
| Integrity conflict | Player exact identity upsert uses `ON CONFLICT` on `(provider, provider_id)`. Other integrity errors are not treated as safe transient retries. Some per-row/batch code catches broadly and returns an error without its own rollback; caller owns rollback. | Do not blindly retry without preserving the database error and transaction boundary. |
| Identity conflict | Exact provider tuple is authoritative. Ambiguous/mismatched identity becomes terminal/error in identity and Squad flows; no approximate name-only Player match is used for ordinary provider identity. | Safe against silently assigning a different canonical Player, but resolution diagnostics are not uniformly durable or operator-visible. |

## 7. Durable State and Recovery

| State/table | Persisted fields and transition ownership | Recovery evidence / gap |
|---|---|---|
| `match_injury_sync_states` | `PENDING`, `SUCCESS`, `SUCCESS_EMPTY`, `FAILED`, `UNSUPPORTED`, `IDENTITY_ERROR`; attempt/success times, last error, next eligibility, failure count, UUID claim token. Repository claim/fail/complete updates are conditional on fixture and token. | PostgreSQL is authoritative. Candidate query reclaims an expired PENDING claim when `next_eligible_at` (lease deadline) is due. No separate owner column or explicit recovery worker is needed for this query path. |
| `team_squad_sync_state` | `PENDING`, `CLAIMED`, `RUNNING`, `COMMITTING`, `RETRY_WAIT`, `FAILED`, `EXHAUSTED`, `SUCCESS`; retry count/deadline, owner, token, lease, generation and last outcome. | Source has `recover_expired_leases()`, row locks, token/owner/generation validation and fencing. Historical isolated Docker report proves one actual Worker kill/restart recovery scenario with fake Provider. That report is historical, not repeated; owner has closed this feature. |
| `player_team_transfer_evidence` | PENDING/CONFIRMED/CANCELLED/REJECTED, expiry, observation generations/timestamps, reason, and membership IDs. Unique pending identity and terminal checks exist in model/migration. | Durable evidence survives process restart. No scheduler scans expired rows; future successful complete-Squad reconciliation calls `expire_due()` and evaluates evidence. No lifetime failure/attempt state. |
| `missing_lineup_identities` | Slot-unique diagnostic row, MISSING/RESOLVED, `retry_eligible`, observation count and seen times. | Persistent diagnostics exist, but no `get_retry_candidates` or scheduler consumer was found. Whole-lineup refresh can retry implicitly. |
| `players` | Provider identity/profile only; `(provider, provider_id)` unique. | No job, retry, profile freshness, attempt history, or last-success marker. |
| Match lineup/event records | Persisted payloads and timestamps; lineup missing-identity diagnostic separate. | Transaction rollback prevents many partial writes, but there is no Player-specific durable retry record. Event candidate membership is in Redis. |

**PostgreSQL vs. Redis:** Claims and resource locks use PostgreSQL. `resource_lock.py` uses transaction-scoped PostgreSQL advisory locks; a lock is released when the caller's transaction ends. Injury and Squad state are durable in PostgreSQL, so Redis loss does not erase their stored retry/claim state. By contrast, `ActiveMatchService` stores active-Match keys in Redis and the event Scheduler queries those keys. Redis loss/expiry can remove event-refresh candidates until they are marked active again. This is candidate-discovery loss, not deletion of already-persisted Player/event rows.

**Old-worker fencing:** Verified in source for Injury and Squad token-guarded writes; historical crash/restart evidence exists only for isolated Squad Auto Sync. Current Worker runtime was not tested.

**Manual recovery:** Injury has an admin sync endpoint, but it uses the same eligibility/claim policy and does not override a future retry time or expose a general exhausted reset. No Player/transfer/Squad-state operator requeue endpoint was found.

## 8. Player Data Integrity

### 8.1 Canonical Player identity and profile

- `Player.provider_id` is non-null and `(provider, provider_id)` is unique in the model. `PlayerRepository.upsert_one()` targets that constraint and uses `coalesce(incoming, stored)` for nullable fields, preserving existing data when a partial payload omits a field.
- Repeating the same exact provider identity cannot create a second canonical Player when the declared constraint is installed. `upsert_squad_photo()` uses conflict-safe insert/photo update.
- **Observation:** This is identity-idempotent, not source-order-idempotent. Non-null older values can overwrite newer values because there is no provider update timestamp or per-field ownership/freshness comparison. `updated_at` changes on partial upsert and is not a full-profile freshness indicator.
- The identity resolver's legacy null-provider-ID candidate search conflicts with the model's `provider_id NOT NULL`. No live database rows/schema were queried to establish whether it has practical effect.

### 8.2 Membership and transfer

- `player_team_memberships` has a unique provider/Player/Team/valid_from identity and a PostgreSQL partial unique index for one current membership per provider/Player. Membership FKs reference Player and Team.
- Complete-Squad writes and sync state are placed inside nested savepoint/outer transaction flow; callers own the commit/rollback. This supports atomic rollback of Player/Membership/Squad state on errors.
- Transfer evidence tracks exact Player/Team observation and blocks ordinary omission closure while evidence is pending. Replaying a successful snapshot updates current membership under uniqueness constraints rather than creating duplicate current memberships.
- **Integration dependency, not a Phase 1 redesign:** `record_complete_squad()` locks incoming Player IDs before processing; its Team A omitted-membership loop processes IDs not present in the new Squad. The source does not acquire those omitted Players' per-Player locks in that loop. Prior Player Master audit documented the cross-Team omission/appearance concurrency risk. This audit does not reopen Phase 1 or claim a fresh concurrent failure; it records that recovery/integration tests should include opposing Team snapshots.
- PENDING transfer expiry is populated by repository methods but is nullable in the model and no PENDING/expiry database check is declared. Expiry is lazy, so a Team with no later successful complete snapshot may leave expired evidence pending.

### 8.3 Partial failures and transaction ownership

- `get_db()` yields an `AsyncSession` but does not commit automatically. Repository methods generally flush; API/Scheduler paths decide commit/rollback.
- `ensure_players_exist()` catches per-player exceptions and continues, returning error strings. It does not roll back or create a savepoint per item. A database integrity error can leave the SQLAlchemy transaction failed until the caller rolls back; partial successful work is only durable if a caller commits it.
- `sync_team_squad()` uses a nested transaction for Player, Membership, and success-state writes. It catches identity/membership exceptions and records an attempt outcome; unrelated persistence exceptions propagate to the outer API/Scheduler transaction.
- Injury `reconcile_observations()` updates an exact existing fingerprint or inserts a new observation, and claim-token-guarded sync state is committed with the operation. This supports replay for keyed observations. No fresh database-level duplicate/orphan query was run.

## 9. Worker and Scheduler Recovery

- Actual Worker entry point is `worker.py:run_worker()`: it starts metrics, checks dependency health, calls `start_scheduler()`, then waits for shutdown. `scheduler_service.start_scheduler()` starts the in-process APScheduler; jobs are registered at Scheduler startup, not restored from a persistent APScheduler job store.
- Player-affecting registered jobs:
  - `refresh_lineups`: every 15 minutes; database candidate query for upcoming allowed-League Matches; refresh cooldown is touched on successful/partial results.
  - `refresh_events`: every 600 seconds; candidates come from Redis `active_match` keys and event-row freshness. It is not a durable Player work queue.
  - `refresh_injuries`: every 15 minutes, `coalesce=True`, 900-second misfire grace, up to 20 due Match candidates per run. PostgreSQL state determines due/retry/claim eligibility.
  - `sync_squad_auto`: source registration is present, but the project owner has closed Phase 2. `SQUAD_AUTO_SYNC_ENABLED` defaults false; the method returns before recovery while disabled. No enablement change or dispatch occurred.
- Multiple-worker coordination for Injury/Squad uses PostgreSQL claim conditions/tokens and transaction-scoped advisory locks, not Redis locks. Lineup/events also use PostgreSQL per-Match resource locks where invoked.
- Injury Worker restart recovery is source-supported by due-candidate selection and token lease, but no actual Docker crash/restart test for Injury was found in the cited evidence. Squad alone has historical real Docker kill/restart evidence.
- Scheduler restart re-registers periodic jobs; durable retry state is rediscovered on later runs where such state exists. Player profile refresh, transfer expiry sweep, and unresolved Player identity queue are not registered jobs.
- `SCHEDULER_ENABLED` appears in configuration, but `worker.py` starts the dedicated Scheduler directly; this audit did not change or test configuration behavior.

## 10. API and Manual Recovery

| HTTP operation | Behavior relevant to retry/recovery |
|---|---|
| `GET /api/v2/players/{player_id}` and `GET /api/v2/players/provider/{provider}/{provider_player_id}` | Read-only Player Master lookups. No status, attempt history, or retry action. |
| `GET /api/v2/teams/{team_id}/squad` | Read-only current Squad. Missing snapshot can return 503; no retry action. |
| `POST /api/admin/players/squad-photos/sync/{team_id}` | Active-admin manual complete-Squad sync under a PostgreSQL resource lock. Commits attempt state; maps identity conflicts to 409, partial Provider response to 502, and other failures to 503. It does not run Auto Sync's retry classifier or schedule retry state. |
| `GET /api/matches/{match_id}/injuries` | Returns sync status, last success, freshness, and records. It omits `last_error`, `next_eligible_at`, failure count, and claim details. |
| `POST /api/matches/{match_id}/sync/injuries` | Active-admin manual call to the same Injury claim/eligibility mechanism. It reports `next_eligible_at` and error code/message in its response, but cannot bypass a future retry deadline or reset a terminal state. |
| `POST /api/sync/{match_id}/lineup` and `/api/sync/{match_id}/events?operation=HISTORICAL_BACKFILL` | Active-admin Match operations that can write Player identities. They are transaction/lock bounded, not a general Player retry endpoint. |

No authorized operator API was found to list all failed Player operations, inspect their full attempt history, manually requeue exhausted work, or recover orphaned Player identity diagnostics. Injury exposes some durable retry information only from the manual sync response, not its normal GET response.

## 11. Monitoring and Observability

- Generic metrics include Provider request totals/duration/retries, Scheduler job runs/errors, and sync totals/durations/retries.
- Squad has feature-specific eligible/backlog/retry-wait/running/capacity/completion/failure/provider-attempt/429/stale-claim metrics. This feature remains closed and must not be reactivated as part of this audit.
- Injury Scheduler logs structured execution IDs, candidate/attempt/provider-call/success/empty/skipped/failed/cache counts and duration. Injury PostgreSQL state stores last error, last attempt/success, next eligibility, consecutive failure count, and status.
- Player lineup emits structured failure/partial logs and persists missing-identity slot diagnostics; the diagnostic `attempt_count` is explicitly `None` in the failure response path. No Player-specific alerting/recovery dashboard was found.
- Normal Injury GET does not expose last error, next retry, or consecutive failure count. Transfer state and Player profile freshness are not exposed through operator APIs found in scope.
- Logs/metrics are not a durable attempt history; several state tables store only latest attempt/result.

## 12. Existing Test Evidence

**No tests were run during this audit.** Tests with PostgreSQL cleanup, migration/schema operations, API sync calls, or Provider execution were not invoked.

| Evidence class | Existing tests / reports | What they establish (or do not establish) |
|---|---|---|
| Unit tests | `test_player_identity_resolution_service.py`, `test_player_provider_squad_snapshot.py`, `test_player_team_membership_service.py`, `test_squad_auto_sync_service.py`, Injury Provider/repository/service/sync tests. | Source coverage exists for identity outcomes, malformed snapshots, retry delay/status, claims, and service transitions. File presence is not a passing result. |
| PostgreSQL integration | `test_player_team_transfer_postgresql_runtime.py`, `test_player_team_transfer_full_service_postgresql.py`, `test_player_team_transfer_concurrency_postgresql.py`, `test_injury_postgresql_aud02.py`, `test_resource_lock.py`. | These can write/delete rows, install triggers, or exercise database state. None were run here. |
| Concurrency | Transfer duplicate-pending and resource-lock/PostgreSQL tests; Injury duplicate-initial-sync tests in AUD02. | Historical source/report evidence is mixed; a fresh race was not executed. |
| Worker runtime | [Squad crash/restart report](./PLAYER_SQUAD_AUTO_SYNC_CRASH_RESTART_RECOVERY_REPORT.md). | Historical report records actual isolated Docker Worker kill/restart, claim recovery, fencing, and one persistence using a fake Provider. It is Squad-specific; not repeated and not evidence for Injury or general Player recovery. |
| Provider failures | Squad snapshot and retry tests; Injury Provider and sync-service status/backoff tests. | Test cases exist for 429, response validity, backoff, and claim fencing. They were not run in this audit. |
| Manual recovery/API | `test_injury_sync_api.py` and admin Squad route tests. | Route behavior/authorization stubs exist. No manual exhausted-state reset or Player-wide retry-history test was found. |
| Profile refresh | No profile-refresh lifecycle or focused retry tests found. | The provider `/players?id=...` method has no caller in the source search. |

Historical results are kept separate from this audit:

- [Squad 503 bug-fix report](./PLAYER_SQUAD_AUTO_SYNC_503_RETRY_BUG_FIX_REPORT.md) records 44 focused, 68 regression, and 10 transfer tests passed plus isolated fake-Provider 503 verification. These are historical; not rerun here.
- [Squad Auto Sync implementation report](./PLAYER_SQUAD_AUTO_SYNC_IMPLEMENTATION_REPORT.md) records earlier focused/regression/PostgreSQL test results. They are not fresh evidence for this audit.
- [Transfer PostgreSQL runtime report](./PLAYER_TRANSFER_HANDLING_POSTGRESQL_RUNTIME_VERIFICATION_REPORT.md) concludes PASS WITH LIMITATIONS and lists unverified full-flow/concurrency scenarios; the implementation report separately records its own earlier unit results.
- Injury reports are not fully consistent: [Injury PostgreSQL runtime report](./INJURY_POSTGRESQL_RUNTIME_VERIFICATION_REPORT.md) records 4 passed, 2 failed, 5 errors in its 11-test AUD02 run and marks atomic claim/stale-token scenarios unverified. [Injury fresh integration audit](./INJURY_FRESH_INTEGRATION_AUDIT_REPORT.md) reports passing unit/regression counts but explicitly did not run AUD02 or sync-POST route tests. These are historical report claims and were not reconciled by rerunning tests.

## 13. Findings and Risk Classification

| ID / severity | Finding and root cause | Consequence / evidence | Recommended Phase 3 requirement |
|---|---|---|---|
| F1 — **HIGH** | Injury Provider errors do not distinguish permanent HTTP client/auth failures from transient errors. [`InjuryProvider.get_injuries`](../app/providers/injury_provider.py#L70) maps HTTP >=400 to `provider_error`; [`InjurySyncService._retry_at`](../app/services/injury_sync_service.py#L226) and [`sync_initial_ingestion`](../app/services/injury_sync_service.py#L589) schedule the same backoff. | 400/401/403 can be called again indefinitely, with delays eventually saturating at six hours. Injury state has no maximum-attempt/exhausted state. | Define status/error permanence by exact class, preserve Retry-After only where appropriate, and specify finite/operational handling for terminal failures. |
| F2 — **HIGH** | Retry policy is inconsistent by transport and operation. [`FootballAPIClient.request`](../app/services/base/football_client.py#L145) retries any exception, including 4xx, without delay; `request_with_metadata` and service-level policies differ. | A direct generic Player Provider path can retry bad credentials/client errors; repeated HTTP calls can occur before the durable layer. [`PlayerProvider.get_player`](../app/providers/player_provider.py#L16) has no caller found; no live Provider behavior was tested. | Establish a single documented retry boundary per operation; prohibit nested fast retry loops and explicitly define 400, 401/403, 429, 5xx, timeout, malformed response. |
| F3 — **MEDIUM** | [`PlayerIdentityResolutionService._failure`](../app/services/player_identity_resolution_service.py#L216) returns in-memory `retryable` flags; [`MissingLineupIdentity.retry_eligible`](../app/models/missing_lineup_identity.py#L33) and [`MissingLineupIdentityRepository`](../app/repositories/missing_lineup_identity_repository.py#L66) persist a diagnostic flag, but no worker consumes it. [`InjuryService.recover_unresolved_player_identities`](../app/services/injury_service.py#L307) has no production call site. | Resolution may depend on the whole lineup being re-fetched or a later successful Injury refresh. Old unresolved identities can remain unresolved when their source record is no longer eligible. | Persist retry attempts/deadlines and provide candidate discovery, ownership/fencing, terminal state, and replay semantics for each explicitly recoverable identity task. |
| F4 — **MEDIUM** | No Player profile refresh lifecycle exists. [`PlayerProvider.get_player`](../app/providers/player_provider.py#L16) has no caller found and [`Player`](../app/models/player.py#L6) has no refresh state/freshness. | Incomplete/stale profile fields can persist indefinitely; no automatic recovery after a failed profile fetch exists. | Define whether profiles are refreshed, source ownership/freshness, retry budget, and observable last-success/failure state before adding a workflow. |
| F5 — **MEDIUM** | Direct/manual [`PlayerSyncService.sync_team_squad`](../app/services/player_sync_service.py#L519) records attempt outcomes in [`record_attempt`](../app/services/player_sync_service.py#L541) but does not use Auto Sync's retry classification/deadline/status fields. The route is [`sync_team_squad_photos`](../app/api/admin_player_sync.py#L59). | A manual failed request returns an error and needs operator re-invocation; durable `last_attempt_outcome` may be updated without an explicit retry schedule. No attempt history or retry UI exists. | Define manual-vs-automatic semantics and make operator-visible failure/retry state truthful without reactivating the closed Auto Sync feature. |
| F6 — **MEDIUM** | [`ActiveMatchService.get_active_matches`](../app/services/active_match_service.py#L25) reads ephemeral Redis active-Match keys; [`_refresh_events_job`](../app/services/scheduler.py#L2030) uses them as candidates, with no PostgreSQL Player/event retry queue. | Redis key loss/expiry can defer event-derived Player updates until a Match becomes active again; persisted rows remain intact. | Identify whether event refresh must be reconstructible from PostgreSQL and specify candidate repair/reconciliation independently of ephemeral presence. |
| F7 — **MEDIUM** | Retry safety is not uniform across DB errors and cross-Team membership reconciliation. [`PlayerSyncService.ensure_players_exist`](../app/services/player_sync_service.py#L239) catches row errors without per-row rollback; [`PlayerTeamMembershipService.record_complete_squad`](../app/services/player_team_membership_service.py#L491) does not acquire incoming-player locks for omitted IDs in the transfer omission path. | Failed transaction state can require caller rollback; opposing Team snapshots may not share the same Player lock for omission evidence. Prior Player Master audit documented this risk; no fresh failing concurrency run was performed. | Specify transaction rollback ownership and include cross-Team omission/appearance race coverage as an integration dependency. This records, but does not reopen or redesign, accepted Phase 1 Transfer Handling. |
| F8 — **MEDIUM** | Runtime/database evidence is incomplete and historical Injury reports disagree. | Current deployed schema/data, current Worker settings, actual retries, and PostgreSQL race/restart behavior are not established by this audit. | Require isolated read-only schema/state evidence and clean repeatable integration/runtime reports before asserting deployment behavior. |
| F9 — **LOW** | Transfer expiry and retry observability are snapshot-driven; [`PlayerTeamTransferEvidenceRepository.expire_due`](../app/repositories/player_team_transfer_evidence_repository.py#L214) is called during complete-Squad reconciliation, not by an independent worker. | Expired PENDING evidence can remain stored until a later complete Squad is reconciled; operators cannot inspect it via a Player API found in scope. | Define whether lazy evaluation is sufficient and expose the retained state to authorized operations if required. |

No CRITICAL finding was established. HIGH findings relate to retry correctness/call amplification, not a reproduced current data corruption incident.

## 14. Missing Capabilities

1. A Player-wide operation catalogue and consistent retry/error contract.
2. Durable attempt history or clearly documented “latest attempt only” semantics for each operation.
3. Finite retry/exhaustion policy for Injury permanent errors and malformed data.
4. Durable, queryable recovery for unresolved lineup/Player identities.
5. Profile refresh state and scheduled refresh, if profile completeness is required.
6. Authorized failed-operation inspection and safe manual retry/requeue controls.
7. Player/Transfer/Injury alerting for stale claims, repeated errors, and exhausted work; no unified visibility was found.
8. Automated Redis-independent rediscovery for event-derived Player updates, if required.
9. Fresh isolated PostgreSQL concurrency and Worker-restart evidence beyond historical Squad-only verification.

## 15. Recommended Phase 3 Design Requirements

These are design requirements only, not an implementation plan:

- Specify failure classes separately: timeout, 429/Retry-After, each 4xx class, 5xx, invalid/malformed payload, database transient, integrity conflict, and identity conflict.
- Assign one retry owner per operation. Persist attempts, next-eligible time, last error/category, state, and terminal/exhausted reason when the operation is meant to recover automatically.
- Define idempotency keys and transactional boundaries for Player, Membership, Injury, event, and Transfer writes. Make old-worker fencing and multi-worker claim semantics explicit.
- Distinguish restart recovery from periodic resynchronization; identify which durable rows a restarted Worker discovers and the maximum recovery delay.
- Make candidate discovery reconstructible from durable state where loss of Redis keys must not suppress work.
- Define manual retry authorization, eligibility checks, duplicate-request behavior, and whether operators may requeue terminal work.
- Expose pending/running/retry-wait/failed/exhausted counts, attempt age, last error, next retry, stale leases, and last success to logs/metrics/admin views.
- Preserve Phase 1 Transfer Handling acceptance and Phase 2 Squad Auto Sync closure. Any future cross-Team concurrency or Squad activation change requires separate project approval.

## 16. Explicitly Excluded Scope

- No Phase 1 Transfer Handling redesign, code change, or migration.
- No Phase 2 Squad Auto Sync activation, scheduler enablement, or runtime dispatch. Source mechanisms were inspected only; the owner has closed Phase 2.
- No Player/Transfer API or schema changes.
- No production readiness reassessment, deployment, migration, Worker restart, or Provider request.
- No attempt to fix any documented gap.

## 17. Verification Limitations

- No live PostgreSQL schema or records were queried. Models and migration source establish declared schema only; installed constraints, data cleanliness, and current Alembic revision remain unverified here.
- No Redis keys, service health, actual Worker configuration, Scheduler state, or logs were queried.
- No tests were run. Historical test results above are report-derived and were not independently reproduced.
- No network/API behavior was exercised. Retry classification is source-derived.
- Historical source/runtime reports were written at different points in a dirty worktree and contain differing outcomes; current source was treated as authoritative for code-path findings, and historical results were labeled as such.
- The source tree already contained 106 modified/untracked entries. The baseline was captured before report creation and preserved.

## 18. Final Verdict

# PASS WITH GAPS

Core durable recovery exists for Injury ingestion and in the closed Squad Auto Sync implementation; Provider identity and membership uniqueness have database-backed safeguards. However, retry semantics are not system-wide, Injury retries permanent 4xx and invalid-response failures indefinitely, several Player operations rely on implicit periodic reruns, and operator/recovery observability is incomplete. Runtime/database behavior remains unverified in this audit.

No source, test, migration, database, Redis, service, Worker, Scheduler, or configuration state was changed. The only new file is this report.
