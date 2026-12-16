# Player Transfer Handling — Post-Implementation Production Audit

## 1. Executive Summary

Audit mode: read-only. No source code, database records, migrations, Docker containers, Provider state, Redis state, or Scheduler state were changed.

The implementation provides a durable evidence state machine, PostgreSQL constraints, Player advisory locks, PENDING omission protection, lazy seven-day expiry, and Squad membership reconciliation. The migration is applied to production and the running API and Worker containers match the corresponding source files by SHA-256. The production database currently has no transfer evidence rows.

The implementation is **not fully production-ready**. The approved rule that duplicate snapshots must not increase the Team A generation count is not enforced in the source path: successful snapshot processing always increments `successful_generation`, and no snapshot identity or content digest is persisted. The omission lock path is also incomplete because only Player IDs present in the incoming Squad are locked; omitted Player IDs are not locked. Runtime verification of the full real-Squad, stop/start Worker, A → B → C, and A → B → A scenarios is incomplete.

**Final verdict: NOT PRODUCTION READY**

## 2. Current Architecture and Workflow

The actual workflow is:

1. Squad collection and snapshot validation — `app/services/player_sync_service.py`, `sync_team_squad()`.
2. Local Team and Provider Team validation.
3. Provider Player identity resolution through `PlayerRepository` and `PlayerIdentityResolutionService`.
4. Local Player upsert and local `player_id` collection.
5. A complete snapshot enters `app/services/player_team_membership_service.py`, `record_complete_squad()`.
6. Transfer evidence is read or created through `app/repositories/player_team_transfer_evidence_repository.py`.
7. Complete-Team-A omissions call `_reconcile_team_a_omission()`.
8. Complete-Team-B appearances call `_reconcile_team_b_appearance()`.
9. Confirmation requires evidence for Team B, one second Team A omission generation, historical or current Team A membership, a resolvable Team B, and a safe current membership state.
10. Confirmation closes the old membership and creates or reuses the new membership in a nested SQL transaction/savepoint.
11. The evidence row is set to `CONFIRMED` and stores old/new membership IDs.
12. Squad success state and generation are persisted by `TeamSquadSyncStateRepository.record_success()`.

The database operations are committed by the caller after `sync_team_squad()` (manual API path) or the Squad Auto Sync transaction path.

## 3. Actual Implementation Inventory

Implemented source:

- `app/models/player_team_transfer_evidence.py`
- `app/repositories/player_team_transfer_evidence_repository.py`
- `app/repositories/player_team_membership_repository.py`
- `app/services/player_team_membership_service.py`
- `app/services/player_sync_service.py`
- `app/services/squad_auto_sync_service.py`
- `app/services/resource_lock.py`
- `app/models/player_team_membership.py`
- `app/models/team_squad_sync_state.py`
- `alembic/versions/20261127_add_player_team_transfer_evidence.py`
- `app/api/admin_player_sync.py`

Database table:

- `player_team_transfer_evidence`
- Foreign keys to `players`, `teams`, and `player_team_memberships`
- PENDING partial unique index
- CONFIRMED identity partial unique index
- Status, Team, Player, and expiry indexes

Runtime integration:

- Manual Squad sync is exposed by `app/api/admin_player_sync.py`.
- Squad Auto Sync is registered in `app/services/scheduler.py` as `sync_squad_auto`.
- The running production Worker has the Scheduler enabled and is healthy.
- The running production API has the Scheduler disabled, as expected for dedicated Worker scheduling.

## 4. Approved Design Compliance

### PENDING evidence

**Implementation:** PENDING is created when Team B is observed while the Player has a current Team A membership, or when a complete Team A snapshot omits a currently observed Player.

**Evidence:** `PlayerTeamMembershipService._reconcile_team_b_appearance()` and `_reconcile_team_a_omission()`.

**Limitation:** Team-A omission PENDING creation is based on a complete snapshot and current membership; it does not persist a snapshot identity or snapshot content digest.

### Distinct Team A generation counting

**Status: FAIL.** `sync_team_squad()` derives a generation as `successful_generation + 1` for every successful snapshot. It does not retain an identity for the raw Provider snapshot or compare duplicate snapshot contents. A repeated valid omission snapshot can therefore advance the generation. `_reconcile_team_a_omission()` guards lower/equal generations but cannot recognize identical snapshot payloads at a different generation.

**Evidence:** `app/services/player_sync_service.py:676-731`; `app/repositories/player_team_transfer_evidence_repository.py:update_team_a_omission`.

### Newer Team A snapshot / reappearance cancellation

**Partially implemented.** A Player appearing in a valid complete Team A snapshot cancels PENDING evidence with `PLAYER_REAPPEARED_IN_TEAM_A`. Stale generation updates are rejected by Team B and Team A evidence methods, but stale Provider responses are not assigned or validated by Provider snapshot time. Local successful-generation monotonicity is the only ordering mechanism.

### Omission closure protection

**Implemented.** PENDING Player IDs are excluded from `close_memberships_missing_for_two_generations()`. Ordinary closure is withheld while PENDING exists for the old Team.

**Residual risk:** The omitted Player is not protected by a Player advisory lock during an empty or omission-only snapshot.

### Seven-day expiry

**Implemented.** `expires_at = observed_at + 7 days`, lazy `expire_due()` cancellation is present, and `_try_confirm_transfer()` also refuses confirmation at or after expiry. Timezone-aware datetimes are used. No wall-clock job is required by the approved design.

## 5. Transfer State Machine

Actual states:

- `PENDING`: evidence exists; Team B appearance and/or Team A omission evidence is unresolved.
- `CONFIRMED`: evidence linked to closed old membership and created/reused new membership.
- `CANCELLED`: used for reappearance and lazy stale evidence expiry.
- `REJECTED`: used for identity or unsafe evidence conflicts.

Evidence transitions:

```text
[none]
  -> PENDING (Team B appearance or Team A omission)
PENDING -> CONFIRMED (Team B + qualifying Team A omissions + safe membership)
PENDING -> CANCELLED (reappearance or expires_at reached)
PENDING -> REJECTED (conflict or unsafe/unresolved evidence)
CANCELLED -> [terminal]
CONFIRMED -> [terminal]
REJECTED -> [terminal]
```

Confirmed constraints protect status vocabulary and terminal evidence metadata. The PENDING partial unique index permits only one PENDING row per `provider, player_id`.

No separate `EXPIRED` state exists; expiration uses `CANCELLED` with `STALE_EVIDENCE`, as implemented.

Race and stuck-state risks are addressed below.

## 6. Database Integrity Results

Production database revision: `20261211_match_event_team_fk`.

The transfer table, membership table, and migration are present. Production currently contains 137 current memberships and zero transfer evidence rows.

Membership constraints:

- One current membership per `provider, player_id` via partial unique index.
- Foreign keys between membership, Player, and Team.
- Historical membership rows are preserved as closed rows.

Transfer constraints:

- Player, old Team, new Team, old membership, and new membership foreign keys.
- PENDING partial uniqueness.
- CONFIRMED duplicate-prevention partial uniqueness.
- Status and terminal-state checks.

Potential integrity issue:

- **Confirmed data-integrity risk:** Concurrent omission and appearance processing may update the same PENDING evidence without both operations holding the Player advisory lock. `record_complete_squad()` acquires locks only for `player_ids` in the incoming Squad. Omitted Player IDs are not included in that lock set.

## 7. Identity Mapping Results

Implemented:

- Provider Player identity uses exact provider namespace and Provider Player ID.
- Local Player identity uses resolved local `player_id`.
- Team identity is checked against local Team + exact Provider Team ID.
- Duplicate local Player IDs in a normalized Squad are rejected.
- Duplicate Provider Player IDs are rejected before membership reconciliation.
- Unknown local Players are skipped or cause identity failure depending on the sync path.

Potential risk:

- Transfer evidence stores local IDs and Provider namespace but does not store Provider Player ID or Provider Team ID as separate evidence keys. The resolution is required to occur before reconciliation, so exactness is enforced at the call boundary.

## 8. Sync and Recovery Results

Implemented:

- Repeated PENDING creation is PostgreSQL-idempotent.
- Player advisory locks serialize locked Player operations.
- PENDING evidence and timestamps are durable in PostgreSQL.
- Lazy expiry survives process restarts.
- Provider, partial, failed, and invalid snapshot outcomes do not enter complete-snapshot reconciliation.
- Empty snapshots do not create membership rows.

Limitations:

- No Worker startup reconciliation for existing PENDING evidence was found.
- PENDING evidence can remain unresolved until a relevant valid Squad reconciliation occurs or expiry is evaluated.
- No automatic retry/repair job is registered for transfer evidence.
- A crash after the evidence update but before outer transaction commit depends on outer transaction rollback.
- No snapshot digest or successful-snapshot identity is stored.

## 9. Real Transfer Scenario Results

| Scenario | Test exists | Executed here | Actual result | Remaining gap |
|---|---|---:|---|---|
| A — Normal transfer | Repository/service tests | Not by this audit | Unit/repository evidence exists; full PostgreSQL flow unconfirmed | End-to-end Provider → Player Master → both snapshots |
| B — Temporary omission | Existing membership tests | Existing reports: 29 passed | One omission remains PENDING/without ordinary closure | Real transfer timing and expiry |
| C — A → B → C | No complete regression test found | No | Historical/current behavior is code-supported but unverified | Full repeated transfer integration |
| D — A → B → A | No complete regression test found | No | Historical/current behavior is code-supported but unverified | Full repeated transfer integration |
| E — Newer Team A snapshot | Repository unit coverage | Existing report only | Reappearance cancellation implemented | Controlled complete-Snapshot service test |
| F — Duplicate snapshot | No snapshot-identity test found | No | **Not verified; generation can be incremented for repeated snapshots** | Snapshot deduplication or snapshot identity verification |
| G — Expired evidence | Repository test exists | Existing report | Lazy expiry implementation | Wall-clock/next-sync integration |
| H — Worker interruption | No real Worker lifecycle test found | No | PENDING PostgreSQL reload passed in a fresh Python process, not real Worker | Stop/start and automatic reconciliation |
| I — Concurrent processing | PENDING/concurrency tests exist | Existing reports; current suite blocked | Duplicate PENDING passed in isolated PostgreSQL reports | Real Team A omission vs Team B appearance race |

The previously reported 29-test targeted suite passed, but the environment guard prevented a fresh focused rerun in this audit.

## 10. Squad Auto Sync Integration

Squad Auto Sync uses `TeamSquadSyncState` generation and `PlayerSyncService.sync_team_squad()`. Complete and empty snapshots are processed through the same membership reconciliation path.

Implemented protections:

- Global Scheduler lock and Squad sync state lease/claim logic.
- Complete snapshot validation.
- Partial/failed snapshot protection.
- PENDING omission exclusion.
- Dynamic eligible-team processing.

Verified source/runtime consistency:

- The host source, running API container, and running Worker container have matching SHA-256 hashes for the key transfer, membership, migration, Scheduler, and Worker files.
- Production Alembic revision is present and the transfer table exists.
- Production contains 0 transfer evidence rows.

## 11. API and Runtime Results

The manual API calls `PlayerSyncService.sync_team_squad()` and commits after success. API errors are returned and cache invalidation failures are logged.

Production containers:

- `fover_api`: production, APP_ENV=production, Scheduler disabled.
- `fover_worker`: production, APP_ENV=production, Scheduler enabled.
- `fover_postgres`: healthy; Alembic revision `20261211_match_event_team_fk`.
- Transfer table exists and is migration-applied.
- Both key containers match host source hashes.

No production database mutation or container restart was performed during this audit.

## 12. Test Coverage and Execution Results

Transfer test files:

- `tests/test_player_team_transfer_evidence_repository.py`
- `tests/test_player_team_transfer_evidence_migration.py`
- `tests/test_player_team_transfer_postgresql_runtime.py`
- `tests/test_player_team_transfer_concurrency_postgresql.py`
- `tests/test_player_team_transfer_full_service_postgresql.py`
- `tests/test_squad_membership_sync.py`

Existing implementation reports state:

- 29 targeted tests passed and 4 warnings in a prior suite.
- Isolated PostgreSQL migration, repository, cancellation, confirmation, and duplicate-PENDING probes passed.
- Fresh-process PENDING reload passed.
- Real Worker stop/start and full A/B/C/A/B/A service flows were not completed.

The fresh rerun attempted by this audit was blocked by repository test guards. Unit/guard setup required `INJURY_AUD02_TEST_DATABASE_URL`, `TRANSFER_AUDIT_TEST_DATABASE_URL`, approved host/port/database credentials, Redis target, and `APP_ENV=test`.

No test count is reported as executed in this audit unless an existing report explicitly provides evidence.

## 13. Production Readiness Checklist

| Area | Status | Evidence |
|---|---|---|
| Player Identity Mapping | PASS | Exact provider/local ID resolution and duplicate identity rejection |
| Team Identity Mapping | PASS | Exact local/Provider Team validation |
| Transfer Evidence | PARTIAL | Durable evidence implemented; snapshot identity missing |
| PENDING Rules | PARTIAL | PENDING creation and one-row uniqueness implemented; repeated-snapshot gap |
| Generation Counting | FAIL | Successful-generation increments without snapshot identity/dedup |
| Newer Snapshot Cancellation | PARTIAL | Reappearance cancellation exists; stale Provider response ordering not verified |
| Omission Protection | PARTIAL | Pending IDs excluded from ordinary closure; omitted IDs lack advisory lock coverage |
| 7-Day Expiration | PASS | 7-day timezone-aware lazy expiry implemented |
| Transfer Confirmation | PARTIAL | Membership/evidence transition implemented; end-to-end scenarios incomplete |
| Transfer History | PARTIAL | Historical rows preserved by implementation; A/B/C and A/B/A unverified |
| Database Integrity | PASS | Constraints, foreign keys, indexes, and current-membership uniqueness exist |
| Transaction Safety | PARTIAL | Nested savepoints and outer commit are used; crash windows lack full integration proof |
| Idempotency | PARTIAL | PENDING upsert and membership operations support repeats; snapshot dedup absent |
| Concurrency Safety | FAIL | Omitted Player IDs are not locked; full transfer race unverified |
| Retry and Recovery | PARTIAL | Durable evidence and database transactions exist; no evidence repair job |
| Worker Stop/Start Recovery | NOT VERIFIED | Fresh process reload verified; real Worker lifecycle not verified |
| A → B → C | NOT VERIFIED | No complete execution evidence |
| A → B → A | NOT VERIFIED | No complete execution evidence |
| Squad Auto Sync Integration | PARTIAL | Source integration and hash consistency verified; end-to-end runtime gaps remain |
| API Behavior | PASS | Manual endpoint commits and reports sync outcomes |
| Production Runtime | PASS | Migration applied, source consistent, containers healthy |
| Test Coverage | PARTIAL | Repository/migration/unit coverage exists; key end-to-end gaps remain |
| Monitoring and Logging | PARTIAL | Scheduler and Worker metrics/logging exist; no transfer-specific reconciliation metrics found |

## 14. Confirmed Defects

### PT-H1 — Repeated snapshots can advance Team A generations

- **Severity:** P1
- **Affected files/functions:** `app/services/player_sync_service.py:676-731`, `sync_team_squad()`; `TeamSquadSyncState.successful_generation`
- **Root cause:** Generation is incremented for every successful complete snapshot; no snapshot identity or payload digest is stored.
- **Evidence:** Source inspection and absence of snapshot dedup logic.
- **Production impact:** Repeated empty/omission payloads can satisfy the two-distinct-generation approval rule and possibly confirm or advance false evidence.
- **Classification:** Confirmed defect in implementation of the approved rule.
- **Recommended action:** Add an approved snapshot identity/dedup mechanism before counting a successful snapshot as a distinct generation.

### PT-H2 — Omitted Players are outside the Player lock set

- **Severity:** P1
- **Affected file/function:** `app/services/player_team_membership_service.py`, `record_complete_squad()`
- **Root cause:** The function acquires Player advisory locks only for IDs in `normalized_players`; omission reconciliation uses Player IDs absent from the snapshot.
- **Evidence:** Source lines acquire locks after building `player_ids` from incoming players.
- **Production impact:** Concurrent Team A omission and Team B appearance processing can race outside the same evidence lock boundary.
- **Classification:** Confirmed concurrency gap, not a measured data-corruption incident.
- **Recommended action:** Acquire locks for the union of incoming Player IDs and all affected omitted-membership Player IDs before evidence reconciliation.

## 15. Verification Gaps

- Real end-to-end normal transfer through complete Squad Provider payloads.
- Real B-first PENDING followed by two complete Team A omission generations.
- Newer complete Team A snapshot cancellation.
- A → B → C complete repeated-transfer verification.
- A → B → A return-transfer verification.
- Duplicate snapshot deduplication.
- Real `worker.py` stop/start lifecycle.
- Automatic startup and wall-clock reconciliation of existing PENDING evidence.
- Concurrent Team A omission and Team B appearance confirmation race.
- Crash injection at evidence/membership commit boundaries.
- Transfer-specific monitoring and alerting.

## 16. Final Production Readiness Verdict

# NOT PRODUCTION READY

The database structure and core evidence transitions are implemented and the running production containers are consistent with the source migration and implementation. However, duplicate snapshot counting is not reliably prevented, and omitted Players are not included in the advisory-lock set. Those gaps affect the approved evidence rules and concurrency safety. Full repeated-transfer and actual Worker lifecycle verification is also incomplete.

Answers to the required questions:

1. **How does it work?** Complete Squad snapshots feed exact local Player IDs into membership reconciliation. B appearances and A omissions create PENDING evidence; qualifying evidence confirms and moves membership.
2. **Fully implemented?** Evidence model/repository, constraints, lazy expiry, PENDING omission protection, reappearance cancellation, and membership close/create are implemented.
3. **Approved rules enforced?** 7-day expiry, PENDING uniqueness, omission protection, and reappearance cancellation are partially/fully implemented.
4. **Incomplete?** Snapshot deduplication/generation identity, full omitted-Player locking, startup/repair reconciliation, and complete runtime verification.
5. **Confirmed data-integrity problems?** No confirmed corrupted production row was found. Duplicate-generation and omission-lock concurrency defects are confirmed implementation gaps.
6. **Safe for normal transfers?** Not fully demonstrated; core confirmation logic exists but key edge and concurrency cases remain unverified.
7. **A → B → C and A → B → A verified?** No.
8. **Worker interruption/restart recovery?** PostgreSQL PENDING reload is proven in existing tests; real Worker lifecycle is not.
9. **Safe for production use?** No, because the duplicate-snapshot and omitted-ID concurrency gaps remain.
10. **What must be fixed or verified?** Implement snapshot identity/dedup and omitted-ID locking; then run isolated end-to-end, repeated-transfer, crash/restart, concurrency, and PostgreSQL tests before deployment approval.

## 17. Recommended Next Steps

1. Implement snapshot identity/deduplication so repeated complete snapshots do not advance Team A generations.
2. Expand Player advisory locking to include omitted affected Player IDs.
3. Add real isolated-PostgreSQL tests for normal transfer, A → B → C, A → B → A, duplicate snapshots, stale snapshots, expiry, and crash/restart.
4. Execute a real Worker stop/start lifecycle test.
5. Add transfer-specific reconciliation metrics and logs for PENDING, confirmation, cancellation, rejection, expiry, and conflicts.
6. Re-run migration and source/runtime consistency checks after corrective implementation.
