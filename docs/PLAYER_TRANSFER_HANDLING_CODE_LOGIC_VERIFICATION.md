# Player Transfer Handling — Code Logic Verification

## 1. Executive Summary

Audit mode: read-only. This phase inspected source code, implementation documents, prior verification reports, and relevant tests. It did not modify source code or tests, apply migrations, write database records, start or stop containers, change Scheduler/Worker configuration, or execute synthetic transfer scenarios.

The implementation has a coherent evidence state machine and correctly uses PostgreSQL transactions, PENDING uniqueness, one-current-membership uniqueness, and timezone-aware timestamps. The service also prevents ordinary omission closure while a PENDING candidate exists.

Two source-level issues require classification:

1. **Confirmed implementation defect:** repeated successful processing of the same Team A snapshot increases `successful_generation`; the state contains no snapshot identity or payload digest. Therefore, repeated observations of the same omission snapshot can be assigned two different local generations and may satisfy the two-generation omission rule.
2. **Implementation logic gap:** omitted Player IDs are not included in the Player advisory-lock set. Only IDs present in the incoming Squad are locked, while omission reconciliation operates on each current membership absent from that Squad.

The source also has no snapshot timestamp or Provider snapshot sequence. It can compare or reject local generation numbers, but it cannot independently prove that a received Squad is newer or is distinct from the previously processed snapshot.

**Overall verdict: CONFIRMED IMPLEMENTATION DEFECTS FOUND**

This verdict is limited to source/logic verification. It does not claim that a specific production transfer was corrupted.

## 2. Audit Scope and Safety Confirmation

The following read-only activities were performed:

- Inspected the transfer model, repository, membership repository, membership service, Player sync service, Squad Auto Sync service, Scheduler, Worker, migration, API, and tests.
- Inspected the required implementation and verification documents.
- Checked repository and running-container source consistency in the preceding audit.
- Attempted no database write.
- Executed no pytest body.
- Did not start, stop, restart, rebuild, or redeploy Docker containers.
- Did not modify Redis or production data.

The isolated test containers for `fover_match_test` are not currently running. The required process environment variables are absent, including `APP_ENV=test`, `DATABASE_URL`, `INJURY_AUD02_TEST_DATABASE_URL`, `TRANSFER_AUDIT_TEST_DATABASE_URL`, `REDIS_URL`, and explicit disabled Scheduler settings. Synthetic execution was therefore not attempted.

## 3. Source and Document Inventory

### Core source

| File | Responsibility |
|---|---|
| `app/models/player_team_transfer_evidence.py` | Transfer evidence columns, status constraints, foreign keys, and indexes |
| `app/repositories/player_team_transfer_evidence_repository.py` | PENDING upsert, evidence updates, cancellation, rejection, expiry, confirmation |
| `app/services/player_team_membership_service.py` | B appearance, A omission, confirmation, omission closure protection |
| `app/services/player_sync_service.py` | Provider collection, snapshot validation, Player upsert, generation calculation, membership reconciliation |
| `app/repositories/player_team_membership_repository.py` | Current/historical membership reads and writes |
| `app/models/player_team_membership.py` | Membership identity and one-current-row constraint |
| `app/models/team_squad_sync_state.py` | Successful Team Squad generation and synchronization state |
| `app/repositories/team_squad_sync_state_repository.py` | State locking, generation increment, attempt/success recording |
| `alembic/versions/20261127_add_player_team_transfer_evidence.py` | Transfer table and constraints |
| `app/services/squad_auto_sync_service.py` | Batch claiming and complete snapshot persistence |
| `app/services/scheduler.py` | Squad Auto Sync job registration and execution |
| `worker.py` | Dedicated Worker entry point |
| `scheduler_service.py` | Scheduler start/stop integration |
| `app/api/admin_player_sync.py` | Manual Team Squad sync API |
| `app/services/resource_lock.py` | PostgreSQL advisory locks |

### Documents inspected

- `docs/PLAYER_TRANSFER_HANDLING_IMPLEMENTATION_PLAN.md`
- `docs/PLAYER_TRANSFER_HANDLING_IMPLEMENTATION_REPORT.md`
- `docs/PLAYER_TRANSFER_HANDLING_POSTGRESQL_RUNTIME_VERIFICATION_REPORT.md`
- `docs/PLAYER_TRANSFER_HANDLING_CONCURRENCY_RESTART_VERIFICATION_REPORT.md`
- `docs/PLAYER_TRANSFER_HANDLING_POST_IMPLEMENTATION_PRODUCTION_AUDIT.md`
- `docs/AUDIT_TEST_DATABASES_SETUP_REPORT.md`
- `docs/FULL_TEST_SUITE_FAILURE_TRIAGE_IMPLEMENTATION_REPORT.md`

## 4. Complete Workflow Call Graph

### Manual Squad API

```text
admin_player_sync.sync_team_squad_photos()
  -> build_player_sync_service()
  -> PlayerSyncService.sync_team_squad()
  -> db.commit() in API callback
```

The API wraps the callback in `run_with_resource_lock()` at the Team resource level. It owns commit/rollback at the API callback. Relevant code:

- `app/api/admin_player_sync.py:59-100`
- `app/services/resource_lock.py:40-90`

### Squad Auto Sync

```text
LiveUpdateScheduler._sync_squad_auto_job()
  -> SquadAutoSyncService.run_batch()
  -> validate/claim Team
  -> collect Provider snapshot
  -> run_with_resource_lock(team)
  -> PlayerSyncService.sync_team_squad(..., snapshot)
  -> db.commit()
```

Relevant code:

- `app/services/scheduler.py:525-540`
- `app/services/scheduler.py:662-668`
- `app/services/squad_auto_sync_service.py:600-635`

### Provider snapshot to evidence

```text
PlayerSyncService.sync_team_squad()
  -> Team identity validation
  -> Provider snapshot collection
  -> snapshot outcome/shape validation
  -> Provider Player ID/name/duplicate validation
  -> TeamSquadSyncStateRepository.get_by_team_id()
  -> generation = successful_generation + 1
  -> db.begin_nested()
  -> Player upsert
  -> PlayerTeamMembershipService.record_complete_squad()
  -> evidence expiry
  -> Team B appearance reconciliation
  -> Team A omission reconciliation
  -> membership create/update/close
  -> TeamSquadSyncStateRepository.record_success()
```

Relevant code:

- `app/services/player_sync_service.py:519-770`
- `app/repositories/team_squad_sync_state_repository.py:82-109`

### Evidence transitions

```text
Team B appearance
  -> current membership at Team A
  -> create PENDING (A, B)

Team A omission
  -> find PENDING
  -> store first omission generation
  -> next distinct local generation stores confirmation generation
  -> _try_confirm_transfer()
  -> close Team A membership
  -> create/reuse Team B membership
  -> CONFIRM evidence

Team A reappearance
  -> PENDING -> CANCELLED
  -> cancellation_reason = PLAYER_REAPPEARED_IN_TEAM_A

Expired evidence
  -> PENDING -> CANCELLED
  -> cancelled_at set
  -> cancellation_reason = STALE_EVIDENCE
```

Relevant code:

- `app/services/player_team_membership_service.py:141-489`
- `app/repositories/player_team_transfer_evidence_repository.py:48-232`

## 5. Database and State Transition Analysis

### Tables

- `team_squad_sync_state`: successful generation and claim/retry state.
- `players`: local Player Master.
- `teams`: local Team Master.
- `player_team_memberships`: historical and current membership rows.
- `player_team_transfer_evidence`: PENDING and terminal transfer evidence.

### Membership constraints

- A membership belongs to exactly one Player, Team, provider namespace, and Provider Team ID.
- Partial unique index permits only one current membership per provider/Player.
- Historical memberships remain closed by `is_current=false`, `valid_to`, and `end_reason`.

Relevant source:

- `app/models/player_team_membership.py`
- `app/repositories/player_team_membership_repository.py:181-230`

### Evidence constraints

- Status is restricted to `PENDING`, `CONFIRMED`, `CANCELLED`, or `REJECTED`.
- Old and new Team must differ when both are present.
- A CONFIRMED row requires confirmation timestamp and both membership IDs.
- A CANCELLED row requires cancellation timestamp and reason.
- A REJECTED row requires rejection timestamp and reason.
- Only one PENDING row may exist for `provider, player_id`.
- One confirmed identity index is unique for the Team/generation tuple.

Relevant source:

- `app/models/player_team_transfer_evidence.py:13-130`
- `alembic/versions/20261127_add_player_team_transfer_evidence.py:15-130`

### Allowed transitions

```text
[none] -> PENDING
PENDING -> CONFIRMED
PENDING -> CANCELLED
PENDING -> REJECTED
CONFIRMED -> terminal
CANCELLED -> terminal
REJECTED -> terminal
```

No explicit `EXPIRED` status exists; expiry is implemented as `CANCELLED / STALE_EVIDENCE`, matching the implementation report.

## 6. Approved Design Rule Verification Matrix

| Approved Rule | Source Verified | Test Coverage | Runtime Verified | Result |
|---|---|---|---|---|
| PENDING Evidence | Conditions and PENDING upsert are implemented | Repository and partial Postgres probes exist | Prior isolated reports exist; current execution not performed | PARTIALLY VERIFIED |
| Distinct Team A Generations | Generation increments but snapshot identity/dedup is absent | No duplicate-snapshot test found | No current or isolated end-to-end runtime evidence | NOT VERIFIED |
| Newer Snapshot Cancellation | Team A reappearance cancels PENDING; generation guard compares only local integers | Repository cancellation unit test exists | Prior repository reports exist; complete snapshot scenario not inspected as passing | PARTIALLY VERIFIED |
| Omission Closure Protection | PENDING Player IDs are excluded from ordinary closure | Squad omission and fake-repository tests exist | Partial isolated evidence exists in prior reports | PARTIALLY VERIFIED |
| 7-Day Expiration | `expires_at` is observed timestamp plus 7 days; `<= now` cancellation and confirmation guard | Repository unit and PostgreSQL runtime tests exist | Prior isolated repository runtime exists | PARTIALLY VERIFIED |
| Transaction Safety | Nested savepoints and outer commit/rollback ownership exist | Repository and rollback unit tests exist | Partial isolated evidence exists | PARTIALLY VERIFIED |
| Concurrency Safety | Advisory lock and PENDING/current-membership indexes exist; omission lock gap remains | Duplicate PENDING PostgreSQL test exists | Prior duplicate-PENDING probe exists; full race not verified | NOT VERIFIED |
| Worker Restart Recovery | PENDING is PostgreSQL-durable; no startup reconciliation function found | No real Worker lifecycle test found | Fresh-process reload reports exist; real Worker restart not verified | NOT VERIFIED |

## 7. Transaction and Concurrency Analysis

### PENDING creation and upsert

PENDING creation uses PostgreSQL `INSERT ... ON CONFLICT DO UPDATE` scoped to the PENDING partial unique index. This is idempotent at the evidence-row level. It is not a snapshot-deduplication mechanism.

The model stores `team_a_confirmation_generation` and `team_b_last_generation`, but no snapshot ID, snapshot hash, Provider returned timestamp, or Provider sequence number.

### Generation handling

`PlayerSyncService.sync_team_squad()` calculates:

```text
generation = state.successful_generation + 1
```

for every complete snapshot accepted as `SUCCESS_COMPLETE` or `SUCCESS_EMPTY`. `TeamSquadSyncStateRepository.record_success()` then increments the successful generation.

Partial and failed snapshots do not call `record_complete_squad()` or `record_success()`, so they do not advance Team A generations.

However, repeated complete snapshots do advance the generation. `_reconcile_team_a_omission()` treats `generation == first + 1` as a distinct second omission generation. Since no snapshot identity is persisted, the implementation cannot prove that the repeated payload is a genuinely distinct snapshot.

### Newer snapshot detection

Evidence repositories compare integer generations:

- Team B evidence ignores a generation lower than `team_b_last_generation`.
- Team A evidence ignores a generation at or below the currently stored omission generation.

This establishes monotonicity only for the locally assigned generation number. It does not establish Provider freshness or distinguish a duplicate snapshot.

### Omission locking

`record_complete_squad()` locks only Player IDs in `player_ids`, derived from the incoming normalized Squad. It then iterates `current_team_memberships` and reconciles any Player absent from the incoming Squad. Those omitted Player IDs are not included in the lock set.

If another Team snapshot or confirmation operation processes the same omitted Player without holding that Player lock, evidence/membership ordering may not be serialized at the omission point.

### Confirmation safety

Confirmation:

- Requires PENDING status.
- Requires old/new Team IDs.
- Requires Team B and Team A confirmation generations.
- Rejects evidence at or after expiry.
- Verifies old membership exists historically or currently.
- Rejects conflicting, unsafe, or missing target Team evidence.
- Closes current Team A membership.
- Creates or reuses Team B membership.
- Confirmed evidence stores membership IDs.

These operations occur inside nested savepoint scope. Outer commit ownership remains with the API or Squad Auto Sync caller.

## 8. Worker Restart and Recovery Analysis

PENDING evidence is persisted in PostgreSQL and does not depend on a Python object in memory. A later transaction can read it by provider and local Player ID.

No transfer-specific startup recovery call or wall-clock expiry job was found. The Squad Auto Sync job can process future complete snapshots, and the evidence is durable, but existing PENDING evidence is not automatically reconciled merely by Worker start.

The Worker entry point starts the Scheduler and APScheduler runs the Squad Auto Sync interval. A PENDING record can remain unresolved until its relevant Team snapshots arrive or a snapshot reconciliation evaluates it.

Therefore, restart persistence is source-supported, but automatic recovery of incomplete transfer processing after actual Worker restart is not verified.

## 9. Existing Test Quality Matrix

| Test | Behavior | Database | Mocks/Fakes | State assertions | Execution evidence |
|---|---|---|---|---|---|
| `tests/test_player_team_transfer_evidence_repository.py` | PENDING cancellation/rejection, 7-day value, lazy expiry call | Fake DB in unit tests | Fake evidence DB/session | Status/timestamps/window | Inspect only; not freshly executed |
| `tests/test_player_team_transfer_evidence_migration.py` | Migration structure | None | Monkeypatched migration operations | Table/index names and operation sequence | Inspect only; not freshly executed |
| `tests/test_player_team_transfer_postgresql_runtime.py` | PENDING/cancel/confirm and constraints | Real PostgreSQL, isolated target required | None for DB operations | Status, memberships, invalid status constraint | Prior report: 4 transfer tests passed in combined run; current execution blocked |
| `tests/test_player_team_transfer_full_service_postgresql.py` | Creates Team/Player/PENDING fixtures | Real PostgreSQL, isolated target required | No Provider/Service/Scheduler boundaries | PENDING status only | Inspect: not full end-to-end; prior combined report says 4 passed |
| `tests/test_player_team_transfer_concurrency_postgresql.py` | Concurrent duplicate PENDING creation | Real PostgreSQL, isolated target required | No mock repository or lock | One PENDING and one current membership | Inspect; prior isolated execution claimed pass |
| `tests/test_squad_membership_sync.py` | Complete/empty/partial snapshots and omission/membership behavior | Primarily fake DB/repositories | Fake session, membership, state, and Provider | Generation and closure state | Inspect; existing prior 29-test suite not freshly executed |

### Test coverage conclusions

- PENDING repository operations have unit and prior PostgreSQL evidence.
- Migration structure has unit evidence.
- Cancellation and confirmation repository operations have prior real-PostgreSQL evidence.
- Duplicate PENDING concurrency has prior isolated-PostgreSQL evidence.
- A → B → C and A → B → A do not have complete end-to-end tests.
- The duplicate-snapshot rule has no test.
- Genuine distinct generation counting has no dedicated end-to-end test.
- Real Team A omission vs Team B appearance concurrency is not covered.
- Real Worker stop/start is not covered.
- Expiry has unit/repository coverage but no complete controlled snapshot replay.

## 10. Synthetic Scenario Results

No synthetic scenario was executed.

### A — A → B → C

**NOT EXECUTED.** Existing source can support separate PENDING evidence and historical memberships, but no complete isolated test was found.

### B — A → B → A

**NOT EXECUTED.** Source logic shows Team A reappearance cancels PENDING, but no complete isolated test was found.

### C — Duplicate Snapshot

**NOT EXECUTED.** Source shows the repeated complete snapshot will increment generation. This is a source-confirmed behavior, not merely an execution gap.

### D — Newer Generation

**NOT EXECUTED.** Integer generation ordering exists, but snapshot identity/dedup is missing.

### E — Omission Protection

**NOT EXECUTED.** Source excludes PENDING IDs from ordinary closure. Prior unit tests inspect related behavior, but no current synthetic run was performed.

### F — Evidence Expiration

**NOT EXECUTED.** Repository and unit test coverage exists; complete snapshot boundary testing is not available.

### G — Interrupted Processing

**NOT EXECUTED.** PENDING durability can be inferred from the PostgreSQL model, but there is no real Worker lifecycle test.

### H — Concurrent Processing

**NOT EXECUTED.** Prior duplicate-PENDING isolated evidence exists, but the omitted-Player/admission race was not executed.

## 11. Confirmed Code Defects

### PT-L1 — Repeated snapshots create artificial Team A generations

- **Finding ID:** PT-L1
- **Category:** CONFIRMED CODE DEFECT
- **Severity:** P1
- **Exact file:** `app/services/player_sync_service.py`
- **Function:** `sync_team_squad()`
- **Line numbers:** 676-679 and 736-738
- **Additional file:** `app/repositories/team_squad_sync_state_repository.py`
- **Function:** `record_success()`
- **Line numbers:** 82-109
- **Actual code behavior:** Every complete snapshot uses `successful_generation + 1`; every success increments `successful_generation`. No snapshot signature or identity is stored.
- **Expected approved behavior:** Repeated observations of the same snapshot must not count as distinct generations.
- **Evidence:** Direct source trace; no snapshot ID/hash; no duplicate snapshot guard.
- **Impact:** Two identical Team A omission snapshots can be interpreted as first and second omission generations and can satisfy confirmation evidence.
- **Further verification:** Isolated synthetic reproduction is required to demonstrate the exact state sequence.

## 12. Implementation Logic Gaps

### PT-L2 — Omitted Player IDs are not lock-covered

- **Finding ID:** PT-L2
- **Category:** IMPLEMENTATION LOGIC GAP
- **Severity:** P1
- **Exact file:** `app/services/player_team_membership_service.py`
- **Function:** `record_complete_squad()`
- **Line numbers:** 530-539 and 611-625
- **Actual code behavior:** Locks are acquired only for `player_ids` in the incoming normalized Squad. Omitted current-membership Player IDs are reconciled afterward without acquiring their individual locks.
- **Expected approved behavior:** Concurrent evidence processing for the same Player should be serialized.
- **Evidence:** Lock set is derived solely from `player_ids` before omission reconciliation.
- **Impact:** A B appearance and A omission race may not be serialized for the omitted Player.
- **Further verification:** Real concurrent Team A/Team B service test required.

### PT-L3 — No Provider snapshot freshness identity

- **Finding ID:** PT-L3
- **Category:** IMPLEMENTATION LOGIC GAP
- **Severity:** P1
- **Exact file:** `app/services/player_sync_service.py`
- **Function:** `sync_team_squad()`
- **Line numbers:** 676-679
- **Actual code behavior:** Ordering is local `successful_generation`; no Provider timestamp or provider snapshot sequence is retained.
- **Expected approved behavior:** Newer snapshots must cancel stale candidates and stale responses must not override newer data.
- **Evidence:** Snapshot model and state model contain no snapshot identity.
- **Impact:** Only processing order can be inferred; no independent Provider freshness proof exists.
- **Further verification:** Provider snapshot metadata or controlled stale/new snapshot test.

### PT-L4 — No automatic transfer evidence startup/recovery pass

- **Finding ID:** PT-L4
- **Category:** IMPLEMENTATION LOGIC GAP
- **Severity:** P2
- **Exact file:** `app/services/scheduler.py`, `worker.py`, `app/services/player_team_membership_service.py`
- **Actual code behavior:** PENDING evidence is durable, but no startup job or evidence reconciliation job was found.
- **Expected approved behavior:** Unfinished evidence should survive and recover after interruption, with later relevant snapshots able to continue.
- **Evidence:** No transfer-specific startup call; only interval Squad Auto Sync job.
- **Impact:** Recovery depends on subsequent snapshots, not a dedicated transfer recovery mechanism.
- **Further verification:** Real Worker restart and pending-evidence reconciliation test.

## 13. Test Coverage Gaps

- No duplicate Team A snapshot test.
- No A → B → C end-to-end test.
- No A → B → A end-to-end test.
- No complete stale/new snapshot race test.
- No expiry boundary test over complete snapshot processing.
- No real Worker stop/start test.
- No concurrent Team A omission/Team B appearance test.
- The full-service PostgreSQL test creates PENDING directly and does not execute `PlayerSyncService.sync_team_squad()`, `record_complete_squad()`, or complete snapshot sequences.
- Several unit tests use fake sessions/repositories and do not prove PostgreSQL transaction behavior.

## 14. Runtime Verification Gaps

- The isolated test containers are not running in the current session.
- Required test environment variables and credentials are absent.
- No tests were executed by this audit.
- Prior reports provide repository and concurrency evidence, but they do not close the duplicate-snapshot or real omitted-Player race gaps.
- Production real-transfer activity was not used.

## 15. Environmental Blockers

### EV-L1 — Isolated test environment not activated

- **Finding ID:** EV-L1
- **Category:** ENVIRONMENTAL BLOCKER
- **Severity:** P1
- **Exact configuration:** `docker-compose.match-test.yml`, `isolated_test_guard.py`, `pytest.ini`
- **Actual state:** Test PostgreSQL/Redis containers are not running; required environment variables and credentials are unset.
- **Impact:** Synthetic and regression transfer scenarios cannot be executed safely.
- **Further verification needed:** Existing isolated Compose environment must be explicitly activated and positively identified with `fover_transfer_audit_test`, test Redis DB 15, and explicit test settings.

## 16. Overall Verdict

**CONFIRMED IMPLEMENTATION DEFECTS FOUND**

The source confirms that repeated successful snapshots advance the Team A generation counter without snapshot identity. That directly violates the approved distinct-generation rule. The omission-lock gap is also demonstrated in source, although its exact runtime impact requires concurrency verification.

This is not a finding of corrupted production data. There is no evidence of real production transfer activity available. The implementation should remain under review rather than be described as fully logic-verified.

## 17. Recommended Next Step

Wait for project-owner review and explicit approval before any fix or verification implementation begins.

The next authorized phase, if approved, should be:

1. Add a snapshot identity/deduplication design.
2. Cover the omitted-Player lock boundary.
3. Add isolated end-to-end A → B → C, A → B → A, duplicate snapshot, expiry, restart, and concurrency tests.
4. Execute tests only under the positive isolated environment guard.
