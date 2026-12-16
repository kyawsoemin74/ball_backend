# Player Transfer Handling - PT-L1 Final Deployment Readiness Audit

## 1. Executive Summary

Audit date: 2026-12-13

Git baseline:

- Branch: `old-working`
- Commit: `4a4af0375b16`
- Working tree: modified/untracked repository state existed before this audit and was preserved.
- Alembic source head: `20261213_pt_l1_snapshot`

This audit was read-only. No application or test file was changed, no migration was applied,
no database record was changed, no production container was restarted, and no Provider API call
was made.

Final verdict: **NOT READY**

No confirmed PT-L1 source-code defect was found, and strong positive evidence exists:

- The PT-L1 migration is already present in production revision history.
- The running production API and Worker contain source hashes matching the audited host files.
- Production `team_squad_sync_state` rows have valid positive generations.
- Production has no PENDING transfer evidence at audit time.
- All existing state digest fields are NULL, which is compatible with the approved bootstrap
  behavior.
- The latest corrected Squad unit suite passed `33/33`.
- Focused isolated PostgreSQL/PT-L1 regressions passed `6/6`.
- Migration upgrade/downgrade/re-upgrade passed in a prior isolated verification.

The deployment is not ready because the following mandatory evidence remains incomplete:

- Concurrent identical/different Squad snapshot runtime verification.
- Real Worker retry and application restart replay.
- Transaction rollback injection.
- Complete A -> B -> C and A -> B -> A runtime verification.
- Older-snapshot-after-newer-snapshot behavior cannot be established with the available
  Provider contract.
- Current isolated pytest credentials were unavailable during this audit rerun, so the suite
  guard blocked collection instead of providing a fresh audit-run result.
- Production backup, rolling-deployment, and maintenance-window evidence was not established.

The implementation should remain under deployment hold until these conditions are satisfied or
project owners explicitly accept the listed runtime gaps.

## 2. Scope and Audit Limitations

Evidence sources reviewed:

- `docs/PLAYER_TRANSFER_HANDLING_PT_L1_ROOT_CAUSE_FIX_PLAN.md`
- `docs/PLAYER_TRANSFER_HANDLING_PT_L1_IMPLEMENTATION_REPORT.md`
- `docs/PLAYER_TRANSFER_HANDLING_PT_L1_POST_IMPLEMENTATION_VERIFICATION_REPORT.md`
- `docs/PLAYER_TRANSFER_HANDLING_PT_L1_FAILED_TEST_EXPECTATION_REVIEW.md`
- `app/services/player_sync_service.py`
- `app/repositories/team_squad_sync_state_repository.py`
- `app/models/team_squad_sync_state.py`
- `app/services/player_team_membership_service.py`
- `alembic/versions/20261213_pt_l1_snapshot_identity.py`
- Relevant Squad and transfer tests

Limitations:

- No synthetic or live Provider request was made.
- No production write or container restart was performed.
- The isolated pytest rerun in this audit was blocked before collection because
  `APP_ENV=test` was absent.
- The latest corrected unit and PostgreSQL results are previously recorded, separately
  documented evidence; they were not re-executed under fresh credentials during this audit.
- Full concurrent snapshot service behavior was not runtime-executed.
- Worker retry/restart and rollback injection were not runtime-executed.
- A production backup or deployment window was not verified.

## 3. Approved PT-L1 Rules Compliance

| Approved rule | Compliance evidence | Status |
|---|---|---|
| Canonical digest identifies distinct complete snapshots | `build_squad_snapshot_digest()` uses Team ID, digest version, and sorted unique Provider Player IDs | PASS |
| Identical snapshots are idempotent | `is_duplicate` and repository duplicate recheck disable generation advancement | PASS |
| Player ordering has no identity effect | Numeric sorting of Provider Player IDs before canonical JSON/SHA-256 | PASS |
| Profile-only changes have no identity effect | Digest excludes name, photo, position, shirt number, and other profile fields | PASS |
| New valid snapshot advances once | Fresh state and different-digest branch increment once | PASS |
| Repeated snapshots do not advance | Duplicate branch and repository recheck | PASS |
| Existing counters bootstrap correctly | Existing positive counter plus digest NULL preserves counter and skips bootstrap transfer evidence | PASS |
| Empty snapshots duplicate by digest | Empty canonical membership list and repeat duplicate branch | PASS |
| Partial/failed snapshots do not advance | Outcome validation precedes digest/generation logic | PASS |
| PENDING and 7-day evidence remain intact | PT-L1 changes do not alter evidence model/repository rules | PASS — source reviewed |
| Two Team A omission generations remain required | Existing evidence logic remains unchanged | PASS — source reviewed |
| Team A reappearance cancellation remains | Existing membership service branch remains unchanged | PASS — source reviewed |
| A -> B -> C/A -> B -> A | No complete isolated lifecycle runtime test was found | LIMITATION |

## 4. Implementation Integrity Findings

### F-001 — Canonical snapshot digest

| Field | Required Information |
|---|---|
| Finding ID | F-001 |
| Category | Code |
| Severity | INFO |
| Evidence | `app/services/player_sync_service.py:85-108` |
| Expected Behavior | Stable canonical membership identity excludes profile-only metadata |
| Actual Behavior | The implementation JSON-encodes Team Provider ID, version `1`, and sorted Provider Player IDs, then hashes with SHA-256 |
| Risk | No confirmed defect demonstrated |
| Recommendation | Preserve the canonicalization version and fields |

### F-002 — Generation duplicate detection

| Field | Required Information |
|---|---|
| Finding ID | F-002 |
| Category | Code |
| Severity | INFO |
| Evidence | `app/services/player_sync_service.py:715-753`; `app/repositories/team_squad_sync_state_repository.py:82-108` |
| Expected Behavior | Duplicate digest must not increment successful generation |
| Actual Behavior | Both the service and repository independently suppress duplicate increments |
| Risk | Defense-in-depth, but concurrency runtime remains incomplete |
| Recommendation | Retain repository recheck and add concurrent PostgreSQL proof |

### F-003 — Bootstrap behavior

| Field | Required Information |
|---|---|
| Finding ID | F-003 |
| Category | Code / DB |
| Severity | INFO |
| Evidence | `app/services/player_sync_service.py:740-753`; production read-only state |
| Expected Behavior | Existing counters and missing digest bootstrap without false increments |
| Actual Behavior | Positive existing counters remain unchanged and the digest is established; transfer evidence reconciliation is skipped for bootstrap |
| Risk | Low based on production data shape |
| Recommendation | Complete the first-snapshot bootstrap test for each production state row |

### F-004 — Partial snapshot protection

| Field | Required Information |
|---|---|
| Finding ID | F-004 |
| Category | Code / Test |
| Severity | INFO |
| Evidence | Snapshot validation occurs before digest generation and nested transaction; partial tests exist |
| Expected Behavior | Partial/failed/invalid snapshots do not advance or overwrite accepted state |
| Actual Behavior | Source and existing unit tests reject these outcomes before success recording |
| Risk | No confirmed defect |
| Recommendation | Retain existing validation tests |

### F-005 — Out-of-order snapshot chronology

| Field | Required Information |
|---|---|
| Finding ID | F-005 |
| Category | Code / Deployment |
| Severity | HIGH |
| Evidence | Canonical digest contains no Provider timestamp/sequence. The approved plan explicitly notes chronology cannot be proven from digest alone |
| Expected Behavior | An older observation must not overwrite newer accepted evidence |
| Actual Behavior | Different digests arriving serially are accepted in arrival order; Provider chronology is unknown |
| Risk | A delayed stale snapshot could become the accepted last snapshot and advance generation |
| Recommendation | Do not claim this scenario verified. Keep PT-L3 chronological ordering as a separate approved design decision |

## 5. Alembic Migration Audit

Migration source:

- `alembic/versions/20261213_pt_l1_snapshot_identity.py`
- Revision: `20261213_pt_l1_snapshot`
- Down revision: `20261211_match_event_team_fk`

Source graph:

- `20261213_pt_l1_snapshot (head)`
- No multiple heads found.

Upgrade audit:

- Adds `last_accepted_snapshot_digest` as nullable `varchar(64)`.
- Adds `snapshot_digest_version` as nullable `integer`.
- Adds `snapshot_digest_version IS NULL OR snapshot_digest_version > 0`.
- No existing value is rewritten.
- No existing row is deleted.
- No transfer evidence or membership is changed.

Downgrade audit:

- Drops the digest-version constraint.
- Drops `snapshot_digest_version`.
- Drops `last_accepted_snapshot_digest`.
- Does not reset `successful_generation`.
- Does not delete evidence or membership data.

Read-only production verification:

- Production Alembic revision: `20261213_pt_l1_snapshot`.
- Production contains both snapshot identity columns.
- Both columns are nullable.
- The digest-version check constraint exists in production.

Migration conclusion:

- Structurally valid.
- Idempotent existing-row compatibility is suitable because new columns are nullable.
- Downgrade is structurally safe but is not application-safe while a new application version
  depends on those columns.

### F-006 — Migration/downgrade application compatibility

| Field | Required Information |
|---|---|
| Finding ID | F-006 |
| Category | Migration / Rollback |
| Severity | MEDIUM |
| Evidence | Migration source lines 20-42; application model lines 46-47 |
| Expected Behavior | Rolling rollback must not break active application instances |
| Actual Behavior | New app query/model can require the migrated columns; old app can run against the extra nullable columns |
| Risk | Downgrade while new app instances remain running may break startup/query behavior |
| Recommendation | Roll application back first, then downgrade only after no PT-L1 application instance references the columns |

## 6. Production Database Compatibility

Read-only production evidence:

| Item | Result |
|---|---|
| Database | `fover_db` |
| Role | `user` |
| Alembic revision | `20261213_pt_l1_snapshot` |
| Team Squad state rows | `4` |
| Generations `1` | `4` |
| Invalid/negative generations | `0` |
| Digest NULL rows | `4` |
| Digest version NULL rows | `4` |
| PENDING evidence | `0` |
| Current memberships | `137` |
| Closed memberships | `0` |

The production Team Squad state shape is exactly a digest-null bootstrap case:

- Existing positive generation values are preserved.
- Historical digest data does not exist.
- The first post-migration complete snapshot establishes a digest.
- The PT-L1 bootstrap branch prevents false generation increment and transfer evidence processing.

No PENDING evidence exists at audit time, so no current PENDING row can be falsely confirmed or
cancelled by migration/bootstrap behavior.

No existing digest values exist to validate for format or version. There is no historical
backfill, which is consistent with the approved plan.

### F-007 — Production compatibility

| Field | Required Information |
|---|---|
| Finding ID | F-007 |
| Category | DB |
| Severity | INFO |
| Evidence | Read-only production schema/count output above |
| Expected Behavior | Migration preserves existing counters, memberships, and evidence |
| Actual Behavior | Migration is applied, counters are positive/valid, digests are NULL, PENDING evidence is zero |
| Risk | Low for existing data |
| Recommendation | Preserve this bootstrap behavior and require a post-deploy first-snapshot audit |

## 7. Test Verification Results

### 7.1 Latest independently observed unit evidence

The latest corrected test result recorded before this audit:

```text
33 passed, 3 warnings
```

Suite:

```text
tests/test_squad_membership_sync.py
tests/test_squad_auto_sync_service.py
tests/test_squad_auto_sync_migration.py
```

Corrected tests:

- `test_empty_snapshot_bootstraps_existing_generation_without_increment`
- `test_partial_does_not_interrupt_repeated_empty_generation`

Both passed in the recorded evidence.

### 7.2 Latest PostgreSQL/PT-L1 evidence

Recorded result:

```text
6 passed, 3 warnings
```

Coverage included:

- transfer PostgreSQL runtime,
- full-service PostgreSQL,
- duplicate-PENDING concurrency,
- identical complete snapshot,
- Player ordering/profile digest helper behavior.

### 7.3 Audit rerun

During this audit, the repository guard blocked the suite before collection:

```text
Isolated test environment guard: APP_ENV must be explicitly set to test.
```

No isolated credentials were substituted and no guard was bypassed.

Therefore the unit suite is not freshly executed within this audit. The passing recorded results
remain valid evidence but are not audit-rerun evidence.

### F-008 — Test rerun credential availability

| Field | Required Information |
|---|---|
| Finding ID | F-008 |
| Category | Test / Environment |
| Severity | MEDIUM |
| Evidence | Audit rerun guard output above |
| Expected Behavior | Fresh isolated credentials and guard pass |
| Actual Behavior | Fresh rerun blocked before collection |
| Risk | Latest results are recorded but not independently refreshed under this audit |
| Recommendation | Complete a fresh guarded rerun before deployment approval |

### F-009 — Concurrency runtime evidence

| Field | Required Information |
|---|---|
| Finding ID | F-009 |
| Category | Test / Concurrency |
| Severity | HIGH |
| Evidence | Existing concurrency test verifies duplicate PENDING evidence only |
| Expected Behavior | Concurrent identical/different snapshot state transitions must be serialized and idempotent |
| Actual Behavior | No real two-session complete-Squad duplicate/different snapshot test was found |
| Risk | A state/digest race could increment or reconcile incorrectly |
| Recommendation | Require isolated PostgreSQL concurrent snapshot test before deployment |

## 8. Regression and Concurrency Findings

### A -> B

Source evidence preserves existing PENDING creation and confirmation rules. No complete
PostgreSQL A -> B runtime test was found in this audit.

### A -> B -> C

No complete runtime lifecycle test was found.

### A -> B -> A

No complete runtime lifecycle test was found.

### Repeated identical snapshots

PASS from source and isolated real-service evidence.

### Profile-only changes

PASS from source and digest helper/runtime evidence.

### Repeated empty snapshots

PASS from source and recorded unit test correction.

### Partial snapshot interruptions

PASS from existing unit source and test suite.

### Older snapshot after newer snapshot

NOT VERIFIED. The canonical digest does not store Provider timestamp/sequence. The implementation
serializes accepted transitions but cannot prove Provider chronology.

### Concurrent identical/different snapshots

NOT VERIFIED for complete snapshots. Team row locking and state locking are source-supported,
but no real two-session snapshot test establishes runtime behavior.

### PENDING expiration

Existing evidence/repository tests remain relevant, but production PENDING count is currently zero.

### Historical memberships

No PT-L1 migration rewrites historical memberships. No runtime A -> B -> C/A -> B -> A test was
completed in this audit.

## 9. Deployment Risk Assessment

### F-010 — Rolling deployment coexistence

| Field | Required Information |
|---|---|
| Finding ID | F-010 |
| Category | Deployment |
| Severity | HIGH |
| Evidence | Migration adds nullable columns; old and new repository methods use different success semantics |
| Expected Behavior | Old/new app instances must not create duplicate generations during rollout |
| Actual Behavior | Schema can coexist, but an old application instance may continue incrementing every complete snapshot because it does not use digests |
| Risk | PT-L1 duplicate-generation defect could recur during a mixed-version period |
| Recommendation | Quiesce Scheduler/Workers or deploy with a maintenance window and no old PT-L1-unaware sync instance |

### F-011 — Migration/application order

| Field | Required Information |
|---|---|
| Finding ID | F-011 |
| Category | Deployment |
| Severity | MEDIUM |
| Evidence | New model references the two migration columns; old model can coexist with extra nullable columns |
| Expected Behavior | Migration precedes new application queries and mixed-version instances are controlled |
| Actual Behavior | Migration is already at production head; running API/Worker hashes match audited source |
| Risk | Future redeployments could be reversed or started in the wrong order |
| Recommendation | For future rollout: backup -> quiesce sync -> migration -> deploy API/Worker -> smoke -> resume sync |

### F-012 — Backup evidence

| Field | Required Information |
|---|---|
| Finding ID | F-012 |
| Category | Deployment |
| Severity | MEDIUM |
| Evidence | No production backup timestamp or restore test was established in this audit |
| Expected Behavior | Pre-deployment backup/restore readiness for migration recovery |
| Actual Behavior | No backup evidence is attached to this audit |
| Risk | Recovery could be slower or incomplete |
| Recommendation | Record and verify a pre-deployment backup/restore plan |

## 10. Rollback and Recovery Assessment

### Migration succeeds, application deployment fails

- The extra columns are nullable and old application SQLAlchemy behavior can run against the
  migrated schema.
- The old application will not perform digest idempotency.
- PT-L1 protection may be lost until the new application is restored.
- A forward redeploy is preferable to a database downgrade.

### Application succeeds, Squad Sync fails

- Preserve migration and existing digest NULL bootstrap state.
- Stop or pause Scheduler/Worker before destructive recovery.
- Re-run only isolated, provider-validated complete snapshots after the application is healthy.
- Do not backfill historical digests.

### Duplicate detection behaves incorrectly

- Pause Squad Sync for affected Teams.
- Preserve PENDING evidence and membership records.
- Do not reset successful generations or evidence rows.
- Investigate digest/repository state and use a forward fix.

### Generation values become inconsistent

- Stop successful-sync writes.
- Snapshot and compare `successful_generation`, memberships, PENDING evidence, and
  `last_seen_generation`.
- Do not increment or rewrite counters until root cause is established.
- Preserve evidence and historical memberships.

### Previous application against migrated schema

- The previous application is schema-compatible because the new columns are nullable and old
  repository code does not require them.
- PT-L1 behavior is not preserved in the old application.

### Alembic downgrade

- Structurally safe:
  - drops constraint,
  - drops digest columns,
  - preserves counters and membership/evidence tables.
- Application unsafe while new application instances remain active.
- Roll back application first, then downgrade only as an approved release rollback.

### Data lost during rollback

- No transfer evidence or membership data is deleted by the PT-L1 migration downgrade.
- It loses digest identity state only.
- Existing PENDING evidence remains subject to existing 7-day and reappearance logic.

### Forward-fix recommendation

Forward-fix recovery is safer than repeated downgrade/upgrade for this migration.

Keep the migration columns, stop faulty sync workers, preserve state and evidence, correct the
application/repository logic, redeploy, then bootstrap digests from valid complete snapshots.

## 11. Findings Register

| Finding ID | Category | Severity | Evidence | Expected | Actual | Risk | Recommendation |
|---|---|---|---|---|---|---|---|
| F-001 | Code | INFO | `player_sync_service.py:85-108` | Canonical stable digest | Sorted Player IDs plus Team/version, SHA-256 | Low | Preserve |
| F-002 | Code | INFO | `player_sync_service.py:715-753,799-810`; `team_squad_sync_state_repository.py:82-108` | Duplicate no increment | Service/repository both suppress increment | Low source, concurrency unverified | Add concurrent runtime proof |
| F-003 | Code/DB | INFO | Existing positive counters with digest NULL | Preserve bootstrap counter | Production shape matches bootstrap | Low | Verify first snapshot |
| F-004 | Code/Test | INFO | Outcome validation precedes digest logic | Failed/partial no advance | Rejected before success state | Low | Preserve tests |
| F-005 | Code | HIGH | No Provider timestamp/sequence; canonical digest only | Older cannot overwrite newer | Arrival-order acceptance, chronology unavailable | Delayed stale snapshot could become accepted | Separate approved PT-L3 ordering design |
| F-006 | Migration/Rollback | MEDIUM | Migration drops columns; new app references columns | Downgrade after app rollback | Downgrade unsafe with new app active | Startup/query failure | App rollback first |
| F-007 | DB | INFO | Read-only production counts/revision | Preserve existing data | Migration present; 4 positive counters, 4 NULL digests, 0 PENDING | Low | Post-deploy bootstrap audit |
| F-008 | Test/Environment | MEDIUM | Audit rerun blocked by missing APP_ENV | Fresh guarded rerun | Guard blocked collection | Recorded pass not audit-fresh | Configure isolated env |
| F-009 | Test/Concurrency | HIGH | Duplicate-PENDING test only; no complete snapshot race | Concurrent snapshot idempotency | Missing runtime proof | False/duplicate generation risk | PostgreSQL concurrency test |
| F-010 | Deployment | HIGH | Old/new app semantics differ | No mixed-semantic sync period | Old app can increment repeated snapshots | PT-L1 defect recurrence | Quiesce or maintenance window |
| F-011 | Deployment | MEDIUM | Migration already applied; API/Worker hashes match host | Ordered migration/application rollout | Production already in migrated state | Future redeploy misorder risk | Backup/quiesce/migrate/deploy |
| F-012 | Deployment | MEDIUM | No backup timestamp/restore evidence | Verified backup | Missing evidence | Recovery risk | Attach restore evidence |

## 12. Required Pre-deployment Actions

1. Perform or document a fresh guarded isolated pytest rerun with explicit test credentials.
2. Run complete concurrent identical/different snapshot tests against real PostgreSQL.
3. Run rollback injection and uncertain-commit replay tests.
4. Run real Worker retry/restart replay tests.
5. Complete controlled A -> B -> C and A -> B -> A lifecycle tests.
6. Complete older-snapshot-after-newer-snapshot evidence or explicitly accept the PT-L3 limitation.
7. Verify and document a production backup plus restore procedure.
8. Quiesce Scheduler/Worker before migration or mixed-version deployment.
9. Confirm no PT-L1-unaware application instance remains during rollout.
10. Define digest bootstrap monitoring for the first post-migration snapshots.
11. Keep PENDING evidence and historical memberships unchanged during migration.
12. Use forward-fix recovery instead of first response downgrade.

## 13. Final Deployment Readiness Verdict

### NOT READY

Reason:

1. No confirmed PT-L1 implementation defect was found.
2. The migration is structurally valid and already present in production.
3. Production data is compatible with the nullable-column bootstrap design.
4. Running API/Worker key files match the audited PT-L1 host source hashes.
5. Latest recorded unit and PostgreSQL focused tests are positive.
6. However, complete concurrent snapshot runtime proof, rollback/restart proof,
   A -> B -> C/A -> B -> A lifecycle proof, Provider chronology evidence, fresh guarded audit
   rerun, backup evidence, and mixed-version rollout controls are incomplete.

Given the direct concurrency and rolling-deployment risk, deployment approval should remain
blocked until the required runtime evidence and operational controls are documented.

## Concise Deployment Decision

**NOT READY — do not approve deployment or rollout until concurrent snapshot, rollback/restart,
production lifecycle, backup, fresh guarded test, and mixed-version rollout evidence is complete.
No source fix or migration change is authorized by this audit.**
