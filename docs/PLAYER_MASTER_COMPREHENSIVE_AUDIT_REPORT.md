# Fover Player Master — Comprehensive System Audit

**Audit date:** 2026-12-14
**Mode:** Read-only
**Final verdict:** **NOT PRODUCTION READY**

## A. Executive Summary

The current Player Master implementation has a coherent core identity and
persistence design:

- canonical player identity is `(provider, provider_id)`;
- PostgreSQL enforces a unique provider/provider-ID tuple;
- complete squad synchronization uses a Team state row lock and Player locks;
- membership/history and transfer evidence tables exist;
- the current project database has no duplicate current memberships and no
  duplicate pending transfer evidence;
- the API and worker containers run source files whose hashes match the
  current worktree.

However, the system is not production-ready as a complete Player Master
platform.

The strongest evidence is the live project database:

- `fover_db` on `fover_postgres`;
- Alembic revision `20261213_pt_l1_snapshot`;
- 2,082 Player rows;
- 137 current memberships;
- 0 historical memberships;
- 0 transfer-evidence rows;
- 4 Team sync-state rows;
- 0 digest/version values persisted;
- 2,082 Players missing nationality and birth date;
- 855 Players missing position;
- 1,729 Players missing photo.

The actual worker has `SCHEDULER_ENABLED=true` but
`SQUAD_AUTO_SYNC_ENABLED=false`. Squad Auto Sync is implemented and dynamically
configured, but it is disabled in the live worker. No approved isolated test
environment was available for test execution, so no Player Master test
claim is made.

The current Git baseline does not contain the PT-L1 source/migration changes
present in the worktree and deployed container source. The database is at
the PT-L1 revision, while `HEAD=4a4af03` lacks the PT-L1 migration files.
This is a release reproducibility and deployment-history gap.

The final assessment is **NOT PRODUCTION READY** because operational
readiness requires more than source existence:

- Squad Auto Sync is disabled;
- no real Player Master runtime tests were executed;
- worker restart/recovery was not independently verified;
- transfer evidence is empty in the live database;
- profile completeness is weak;
- no dedicated profile-refresh scheduler exists;
- retry/recovery contracts are inconsistent and partly unwired;
- clean Git checkout reproducibility is not demonstrated.

## B. Existing Architecture

### B.1 Actual module flow

The implemented path is:

```text
Provider API
  -> PlayerProvider / FootballAPIClient
  -> PlayerSyncService
  -> PlayerIdentityResolutionService
  -> PlayerRepository
  -> PostgreSQL players

Complete Team Squad
  -> PlayerSyncService.sync_team_squad()
  -> TeamSquadSyncStateRepository state row lock
  -> PlayerTeamMembershipService.record_complete_squad()
  -> PlayerTeamMembershipRepository
  -> PostgreSQL player_team_memberships

Transfer evidence
  -> PlayerTeamTransferEvidenceRepository
  -> PostgreSQL player_team_transfer_evidence

Squad API read
  -> TeamService.get_cached_team_squad()
  -> Redis cache or PostgreSQL membership projection
  -> API response
```

### B.2 Core modules

| Area | Actual module |
|---|---|
| Player model | `app/models/player.py` |
| Membership model | `app/models/player_team_membership.py` |
| Evidence model | `app/models/player_team_transfer_evidence.py` |
| Sync-state model | `app/models/team_squad_sync_state.py` |
| Player repository | `app/repositories/player_repository.py` |
| Membership repository | `app/repositories/player_team_membership_repository.py` |
| Evidence repository | `app/repositories/player_team_transfer_evidence_repository.py` |
| Sync-state repository | `app/repositories/team_squad_sync_state_repository.py` |
| Provider transport | `app/providers/player_provider.py` |
| Identity resolution | `app/services/player_identity_resolution_service.py` |
| Player write orchestration | `app/services/player_sync_service.py` |
| Membership/evidence orchestration | `app/services/player_team_membership_service.py` |
| Squad Auto Sync | `app/services/squad_auto_sync_service.py` |
| Read-only Player service | `app/services/player_service.py` |
| Rebuild orchestration | `app/services/player_master_rebuild_service.py` |
| Squad API read | `app/services/team_service.py` |
| Scheduler | `app/services/scheduler.py` |

### B.3 Transaction ownership

The admin Squad endpoint and Squad Auto Sync own the outer transaction:

- `app/api/admin_player_sync.py::sync_team_squad_photos()` commits after
  `PlayerSyncService.sync_team_squad()`;
- `app/services/squad_auto_sync_service.py::run_batch()` commits after
  `sync_team_squad()`;
- `PlayerSyncService.sync_team_squad()` uses `db.begin_nested()` for
  digest classification, membership reconciliation, and success-state
  persistence.

The API and worker source hashes match the current worktree source hashes.

### B.4 Architectural deviations

1. `PlayerIdentityResolutionService` contains provider identity resolution,
   local candidate matching, and—through direct imports—Player creation
   orchestration.
2. `PlayerMasterRebuildService` calls Provider endpoints and performs
   persistence orchestration in one service.
3. `PlayerTeamMembershipService` contains substantial business logic,
   evidence state transitions, and database transition scopes.
4. `PlayerSyncService` contains Provider response normalization, identity
   resolution, persistence, transaction savepoint logic, and retry handling.
5. `PlayerProvider` is transport-only for the direct methods, but
   `collect_team_squad()` contains response validation and completeness
   classification.

These deviations are not necessarily invalid, but they increase the
coordination surface for retry, rollback, and identity behavior.

## C. Feature Implementation Matrix

| Component | Status | Evidence |
|---|---|---|
| Canonical `(provider, provider_id)` player identity | IMPLEMENTED & VERIFIED | Model constraint and live database unique constraint |
| Provider player ID to local ID mapping | IMPLEMENTED BUT NOT FULLLY VERIFIED | Exact lookup/upsert exists; cross-ID aliasing is not proven |
| Concurrent player creation safety | IMPLEMENTED BUT NOT FULLLY VERIFIED | PostgreSQL unique constraint exists; real concurrency test not run |
| Complete Squad snapshot collection | IMPLEMENTED BUT NOT FULLLY VERIFIED | Provider validation exists; runtime test unavailable |
| Snapshot digest idempotency | IMPLEMENTED BUT NOT FULLLY VERIFIED | Source and DB schema exist; live sync-state digest values are NULL |
| Current membership persistence | IMPLEMENTED & VERIFIED | Live database has 137 current memberships, no duplicates |
| Historical membership preservation | PARTIALLY IMPLEMENTED | Table supports history; live database has zero historical rows |
| Transfer evidence generation | IMPLEMENTED BUT NOT FULLLY VERIFIED | Source exists; live database has zero evidence rows |
| Transfer confirmation/cancellation | IMPLEMENTED BUT NOT FULLLY VERIFIED | Source exists; no real runtime test executed |
| Squad Auto Sync | PARTIALLY IMPLEMENTED | Dynamic capacity exists, but live worker has it disabled |
| Retry contract | PARTIALLY IMPLEMENTED | Contract exists but is not the central wired path |
| Worker restart recovery | UNKNOWN / INSUFFICIENT EVIDENCE | State fields exist; no restart runtime verification |
| Dedicated profile refresh | NOT IMPLEMENTED | No dedicated profile-refresh job/state found |
| Player API delivery | IMPLEMENTED BUT NOT FULLLY VERIFIED | Routes exist; no API runtime test executed |
| Monitoring | PARTIALLY IMPLEMENTED | Metrics/logging exist; no Player-specific alerting verified |
| Clean Git reproducibility | PARTIALLY IMPLEMENTED | Worktree/source/migration integration exists; HEAD lacks it |

## D. Database Integrity Report

### D.1 Actual database identity

Read-only inspection used:

```text
Container: fover_postgres
Database: fover_db
Role: user
Owner: user
Server port: local container socket
Alembic revision: 20261213_pt_l1_snapshot
```

The database is the actual project database container specified by the audit.
No Production `.env` credential was read.

### D.2 Tables inspected

The following Player-related tables were inspected:

- `players`
- `teams`
- `player_team_memberships`
- `player_team_transfer_evidence`
- `team_squad_sync_state`
- `match_injuries`
- `match_injury_sync_states`

### D.3 Counts

| Object | Count |
|---|---:|
| Players | 2,082 |
| Teams | 133 |
| Current memberships | 137 |
| Historical memberships | 0 |
| Transfer evidence rows | 0 |
| Team sync-state rows | 4 |

### D.4 Integrity queries

The following read-only checks were executed:

```sql
SELECT count(*)
FROM (
    SELECT provider, provider_id
    FROM players
    GROUP BY provider, provider_id
    HAVING count(*) > 1
) AS duplicate_players;

SELECT count(*)
FROM (
    SELECT provider, player_id
    FROM player_team_memberships
    WHERE is_current IS TRUE
    GROUP BY provider, player_id
    HAVING count(*) > 1
) AS duplicate_current;

SELECT count(*)
FROM (
    SELECT provider, player_id
    FROM player_team_transfer_evidence
    WHERE status = 'PENDING'
    GROUP BY provider, player_id
    HAVING count(*) > 1
) AS duplicate_pending;

SELECT count(*)
FROM player_team_transfer_evidence AS evidence
LEFT JOIN players AS player
  ON player.player_id = evidence.player_id
LEFT JOIN teams AS old_team
  ON old_team.team_id = evidence.old_team_id
LEFT JOIN teams AS new_team
  ON new_team.team_id = evidence.new_team_id
LEFT JOIN player_team_memberships AS old_membership
  ON old_membership.player_team_membership_id =
     evidence.old_membership_id
LEFT JOIN player_team_memberships AS new_membership
  ON new_membership.player_team_membership_id =
     evidence.new_membership_id
WHERE player.player_id IS NULL
   OR (evidence.old_team_id IS NOT NULL
       AND old_team.team_id IS NULL)
   OR (evidence.new_team_id IS NOT NULL
       AND new_team.team_id IS NULL)
   OR (evidence.old_membership_id IS NOT NULL
       AND old_membership.player_team_membership_id IS NULL)
   OR (evidence.new_membership_id IS NOT NULL
       AND new_membership.player_team_membership_id IS NULL);
```

Results:

- duplicate Players: `0`
- duplicate current memberships: `0`
- duplicate pending evidence: `0`
- dangling evidence: `0`

The zero evidence result is not proof that transfer workflows work; it means
the live database has no evidence rows to inspect.

### D.5 Constraints and indexes

Verified in PostgreSQL:

- `players`: unique `(provider, provider_id)`
- `player_team_memberships`: unique membership identity
- `player_team_memberships`: partial unique current membership
  `uq_player_team_membership_one_current`
- `player_team_memberships`: partial unique current identity where
  `valid_from IS NULL`
- `player_team_transfer_evidence`: pending unique partial index
- `player_team_transfer_evidence`: confirmed identity partial index
- transfer evidence status/team-difference/confirmed/cancelled/rejected checks
- Team and Player foreign keys
- Team sync-state primary key and foreign key
- digest-version positive check

### D.6 Profile completeness

| Attribute | Missing count |
|---|---:|
| Nationality | 2,082 |
| Birth date | 2,082 |
| First name | 2,082 |
| Last name | 2,082 |
| Position | 855 |
| Photo | 1,729 |
| Height | 2,082 |
| Weight | 2,082 |

No invalid provider ID, invalid height/weight, future birth date, orphan
membership Player, or orphan membership Team was found.

The database has 11 name/birth-date/nationality duplicate groups. Provider
IDs are unique, so these are not database-level provider identity duplicates.
They may be distinct Players with the same profile or unresolved identity
aliases. No merge was performed.

### D.7 Sync-state findings

Four sync-state rows exist:

- Team 181: generation 1, PENDING, no digest/version
- Team 182: generation 1, SUCCESS, no digest/version
- Team 196: generation 1, PENDING, no digest/version
- Team 205: generation 1, SUCCESS, no digest/version

All four have positive generations and no persisted digest/version.
This is consistent with an existing-generation bootstrap state, but it does
not prove that the current digest lifecycle was executed after migration.

## E. Workflow Verification Report

### E.1 New Player discovery

**Static evidence:** `PlayerSyncService.upsert_player()` resolves exact
`(provider, provider_id)`, then uses the repository PostgreSQL upsert.

**Database evidence:** 2,082 provider IDs are unique.

**Verification gap:** no real PostgreSQL creation/concurrency test was run.

### E.2 Existing Player profile update

**Static evidence:** `upsert_player()` normalizes fields and uses
`PlayerRepository.upsert_one()`, which uses `COALESCE` to preserve existing
values when incoming values are NULL.

**Database evidence:** profile completeness is weak.

**Verification gap:** no dedicated profile-refresh job exists and no runtime
provider refresh test was run.

### E.3 Player joins a new Team

**Static evidence:** present-player reconciliation creates evidence if
current membership belongs to another Team.

**Database evidence:** 137 current memberships exist.

**Verification gap:** no real A→B lifecycle test was run.

### E.4 Player leaves a Team

**Static evidence:** omission reconciliation records Team A omission
evidence and can close membership after two complete omission generations.

**Database evidence:** zero historical memberships and zero evidence rows.

**Verification gap:** omission lifecycle not runtime-verified.

### E.5 A→B transfer

**Static evidence:** Team B appearance updates evidence and invokes
`_try_confirm_transfer()` after required Team A evidence exists.

**Database evidence:** zero evidence rows.

**Verification gap:** no real PostgreSQL transfer test execution.

### E.6 A→B→C

**Static evidence:** contradictory/new Team evidence is rejected or
cancelled according to the current service logic.

**Verification gap:** no real runtime test.

### E.7 A→B→A

**Static evidence:** reappearance can cancel applicable PENDING evidence.

**Verification gap:** no real runtime test.

### E.8 Worker restart

**Static evidence:** Team sync-state claim/lease fields and
`recover_expired_leases()` exist.

**Verification gap:** no worker restart test or live recovery observation.

### E.9 Incomplete Provider response

**Static evidence:** `PlayerProvider.collect_team_squad()` rejects malformed
pagination, mismatched Team IDs, provider errors, and incomplete response
lists.

**Verification gap:** no live Provider call was made.

### E.10 Recovery of failed operation

**Static evidence:** Squad Auto Sync persists retry status and
`next_retry_at`.

**Verification gap:** no real failure/recovery test was executed.

## F. Retry & Recovery Report

### F.1 Implemented retry mechanisms

1. `PlayerSyncService.sync_team_squad()` retries PostgreSQL SQLSTATE
   `40P01` and `40001` up to three attempts.
2. `SquadAutoSyncService` has provider failure classification, retry count,
   exponential delay, retry status, and stale lease recovery.
3. `TeamSquadSyncStateRepository` supports claim, lease, running, retry,
   failure, exhausted, and success status transitions.
4. `PlayerIdentityResolutionService` exposes retryable/terminal readiness
   fields.

### F.2 Not centralized

`app/services/player_retry_contract.py` exists as a standalone contract,
but it is not the central execution path for `PlayerSyncService`,
`SquadAutoSyncService`, or identity resolution.

The system currently has inconsistent retry owners:

- database retry inside `PlayerSyncService`;
- provider/claim retry inside `SquadAutoSyncService`;
- readiness retry flags inside identity resolution;
- no dedicated general Player recovery worker.

### F.3 Recovery gaps

- no verified orphan-state recovery beyond expired Team lease recovery;
- no verified recovery of ambiguous commit outcomes;
- no verified resume after worker restart;
- no verified recovery for a permanent failure with manual intervention;
- no verified retry across the complete Player profile, event, lineup, and
  injury paths.

### F.4 Durable state

The database supports durable sync status, retry count, next retry time,
lease owner, lease expiry, and claim token. The live database has no active
lease or retry state.

## G. Test Coverage Report

### G.1 Test inventory

Relevant test modules include:

- `tests/test_player_identity_resolution_service.py`
- `tests/test_player_identity_integration.py`
- `tests/test_player_master_rebuild_service.py`
- `tests/test_player_photo_regressions.py`
- `tests/test_player_provider_squad_snapshot.py`
- `tests/test_player_retry_contract.py`
- `tests/test_player_team_membership_service.py`
- `tests/test_player_team_membership_migration.py`
- `tests/test_player_team_transfer_evidence_repository.py`
- `tests/test_player_team_transfer_evidence_migration.py`
- `tests/test_player_team_transfer_postgresql_runtime.py`
- `tests/test_player_team_transfer_full_service_postgresql.py`
- `tests/test_player_team_transfer_concurrency_postgresql.py`
- `tests/test_squad_membership_sync.py`
- `tests/test_squad_auto_sync_service.py`
- `tests/test_squad_auto_sync_migration.py`
- `tests/test_team_squad_postgres_reads.py`

### G.2 Test execution

No Player Master test was executed during this audit.

The isolated test environment was unavailable:

- `APP_ENV` unset;
- `DATABASE_URL` unset;
- `TRANSFER_AUDIT_TEST_DATABASE_URL` unset;
- `INJURY_AUD02_TEST_DATABASE_URL` unset;
- `REDIS_URL` unset;
- audit-role plaintext credentials unavailable.

The test guard was not bypassed.

No test result is claimed.

### G.3 Coverage categories

- Unit/mocked tests: extensive.
- Real PostgreSQL tests: present, but not executed.
- Concurrent real PostgreSQL tests: present, but not executed.
- Worker restart tests: not independently verified.
- End-to-end Provider tests: not performed.
- API runtime tests: not executed.

## H. Production Reliability Assessment

### H.1 Operational state

The live worker:

- `APP_ENV=production`
- `SCHEDULER_ENABLED=true`
- `SQUAD_AUTO_SYNC_ENABLED=false`
- interval 3600 seconds
- batch size 50
- operational capacity 50
- refresh days 7

The live worker logs show scheduler jobs running, including live matches,
finalization, lineup refresh, injury refresh, and event/statistics refresh.
No current Squad Auto Sync execution was observed.

### H.2 Live database state

The database is structurally consistent for the inspected constraints:

- no duplicate provider identity;
- no duplicate current membership;
- no orphan membership;
- no dangling evidence;
- no invalid timestamp/generation relationships.

The database is also operationally limited:

- no historical membership;
- no transfer evidence;
- no persisted digest/version;
- only 4 sync-state rows;
- profile completeness is weak.

### H.3 Monitoring

The system has:

- scheduler metrics;
- Squad Auto Sync gauges/counters;
- logging for job start, errors, and failures.

It lacks verified:

- Player-specific alert thresholds;
- unresolved transfer evidence dashboard;
- stuck operation alert;
- recovery visibility across all Player modules;
- alerting tied to profile completeness or stale Player data.

## I. Critical Findings

### PM-001 — Clean checkout and runtime source are divergent

**Severity:** CRITICAL

**Evidence:**

- `HEAD=4a4af03` lacks PT-L1 digest source/migration.
- Current worktree has modified PT-L1 source and untracked migrations.
- Container API/worker source hashes match the current worktree.
- Project database is at `20261213_pt_l1_snapshot`.

**Root cause:** PT-L1 changes are not represented in the committed baseline.

**Impact:** a clean checkout cannot reproduce the current runtime behavior.

**Recommended direction:** integrate the approved PT-L1 prerequisite in a
separate Git change; do not recreate or delete the existing migration.

### PM-002 — Squad Auto Sync is disabled in the live worker

**Severity:** HIGH

**Evidence:** live worker settings report
`SQUAD_AUTO_SYNC_ENABLED=false`.

**Impact:** dynamic Squad Auto Sync does not operate in the current production
worker.

**Recommended direction:** keep it disabled until approved runtime
verification is complete.

### PM-003 — Player profile completeness is weak

**Severity:** HIGH

**Evidence:** live database counts show 2,082 missing nationality/birth date,
855 missing position, 1,729 missing photo.

**Impact:** Player Master does not provide complete profile information for
many records.

**Recommended direction:** define profile refresh eligibility and provider
field completeness policy before adding a scheduler.

### PM-004 — No dedicated profile refresh scheduler

**Severity:** HIGH

**Evidence:** no dedicated Player profile refresh job was found in the
scheduler; profile updates occur as side effects of lineup/event/injury
sync and Squad synchronization.

**Impact:** profile refresh is incidental and not predictable.

**Recommended direction:** separately approve a profile refresh design.

### PM-005 — Retry/recovery contracts are fragmented

**Severity:** HIGH

**Evidence:** `player_retry_contract.py` is standalone; PlayerSyncService,
Squad Auto Sync, and identity resolution use different retry mechanisms.

**Impact:** inconsistent failure classification and recovery behavior.

**Recommended direction:** audit and unify the execution contract only after
the separate Phase 3 design is approved.

### PM-006 — Transfer workflow lacks live evidence

**Severity:** HIGH

**Evidence:** source implementation exists, but live database has zero
transfer-evidence rows and no real PostgreSQL test was executed.

**Impact:** A→B, A→B→C, A→B→A, and restart recovery remain unverified.

**Recommended direction:** preserve Phase 1 acceptance and perform separate
runtime verification.

### PM-007 — Historical membership data is absent

**Severity:** MEDIUM

**Evidence:** 137 current memberships and zero historical memberships.

**Impact:** historical team joins/leaves cannot be reconstructed from the
current database.

**Recommended direction:** verify whether a historical row exists only when
the application has closed a membership; do not add a new table.

### PM-008 — Cross-provider-ID aliasing is not modeled

**Severity:** MEDIUM

**Evidence:** exact `(provider, provider_id)` uniqueness is enforced; only
legacy null-provider candidates can be reused.

**Impact:** provider ID reassignment or a provider alias cannot be resolved
as one canonical Player safely.

**Recommended direction:** require explicit evidence and separate design
before any alias reconciliation.

### PM-009 — No real runtime test evidence

**Severity:** HIGH

**Evidence:** test environment URLs and audit-role credentials are unavailable;
the guard was not bypassed.

**Impact:** source-level and unit-test claims cannot substitute for real
PostgreSQL/worker verification.

**Recommended direction:** obtain approved isolated test credentials and
run the required test scope separately.

## J. Missing Capabilities

### Genuinely missing

- Dedicated Player profile-refresh scheduler.
- General cross-module recovery worker.
- Verified Provider-ID alias reconciliation.
- Verified historical membership population in the live database.
- Verified operational alerting for unresolved transfer evidence.

### Implemented but not fully verified

- snapshot digest idempotency;
- transfer evidence lifecycle;
- concurrent membership locking;
- worker claim/lease recovery;
- Squad Auto Sync dynamic capacity;
- real PostgreSQL retry/rollback behavior;
- API squad projection accuracy;
- clean checkout reproducibility.

## K. Dependency & Implementation Priority

1. Preserve the current runtime and Git worktree.
2. Resolve PT-L1 Git/migration reproducibility before broader changes.
3. Establish approved isolated test credentials and run real PostgreSQL tests.
4. Verify transfer lifecycle and worker restart recovery.
5. Decide whether profile refresh should be a dedicated job.
6. Consolidate retry/recovery contracts after runtime evidence.
7. Add monitoring and alerting for stuck/retry/exhausted operations.
8. Improve profile completeness only after provider field policy is approved.

No implementation is recommended before these dependencies are resolved.

## L. Final Verdict

**NOT PRODUCTION READY**

The core database identity and membership constraints are real and internally
consistent for the inspected data. The current runtime source and project
database schema are aligned for the current worktree. The live database has
no duplicate current membership or dangling transfer evidence.

The system is not production-ready as a complete Player Master platform
because:

- Squad Auto Sync is disabled;
- real PostgreSQL and worker-restart tests were not executed;
- transfer evidence is empty;
- profile completeness is weak;
- no dedicated profile refresh exists;
- retry/recovery contracts are fragmented;
- clean Git checkout reproducibility is not demonstrated;
- current runtime source is not represented by the committed HEAD.

## M. Files Inspected

Key source files:

- `app/models/player.py`
- `app/models/player_team_membership.py`
- `app/models/player_team_transfer_evidence.py`
- `app/models/team_squad_sync_state.py`
- `app/repositories/player_repository.py`
- `app/repositories/player_team_membership_repository.py`
- `app/repositories/player_team_transfer_evidence_repository.py`
- `app/repositories/team_squad_sync_state_repository.py`
- `app/providers/player_provider.py`
- `app/services/player_identity_resolution_service.py`
- `app/services/player_sync_service.py`
- `app/services/player_team_membership_service.py`
- `app/services/player_service.py`
- `app/services/player_master_rebuild_service.py`
- `app/services/player_retry_contract.py`
- `app/services/squad_auto_sync_service.py`
- `app/services/team_service.py`
- `app/services/scheduler.py`
- `app/api/admin_player_sync.py`
- `app/api/v2/player_contracts.py`
- `app/api/teams.py`
- `app/main.py`

Key migration and test files:

- `alembic/versions/20261117_player_team_membership_current_index.py`
- `alembic/versions/20261127_team_squad_membership.py`
- `alembic/versions/20261127_add_player_team_transfer_evidence.py`
- `alembic/versions/20261202_squad_auto_sync_state.py`
- `alembic/versions/20261211_match_event_team_fk.py`
- `alembic/versions/20261213_pt_l1_snapshot_identity.py`
- `tests/test_player_identity_resolution_service.py`
- `tests/test_player_master_rebuild_service.py`
- `tests/test_player_photo_regressions.py`
- `tests/test_player_provider_squad_snapshot.py`
- `tests/test_player_retry_contract.py`
- `tests/test_player_team_membership_service.py`
- `tests/test_player_team_transfer_full_service_postgresql.py`
- `tests/test_player_team_transfer_concurrency_postgresql.py`
- `tests/test_squad_membership_sync.py`
- `tests/test_squad_auto_sync_service.py`
- `tests/test_squad_auto_sync_migration.py`

## N. Tests Executed

No test was executed.

The test guard was not bypassed. Required isolated test URLs and audit-role
credentials were unavailable. This audit used static source inspection,
read-only database queries, Docker container identity checks, and worker
configuration/log inspection.

## O. Workflows Not Verified

- real new Player creation under concurrent workers;
- real A→B transfer confirmation;
- real A→B→C lifecycle;
- real A→B→A lifecycle;
- worker restart during a transfer;
- real retry exhaustion and recovery;
- real digest persistence and duplicate generation;
- real profile refresh;
- real Squad Auto Sync execution;
- real API response accuracy;
- real Provider response handling.

## P. Confirmed Facts vs Evidence Gaps

### Confirmed facts

- actual project database identity and revision;
- table counts and inspected constraints;
- no duplicate current membership in live data;
- no dangling evidence in live data;
- no historical membership rows;
- no transfer evidence rows;
- live worker scheduler settings;
- live container source hashes match current worktree.

### Evidence gaps

- runtime test results;
- Provider API behavior;
- worker restart recovery;
- production API response correctness;
- real concurrent synchronization;
- actual alerting and recovery visibility;
- exact historical Git authorship of PT-L1 migration files.

No source code, migration, database record, test, container, or Git state was
modified by this audit.
