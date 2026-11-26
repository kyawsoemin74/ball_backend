# Injury System Implementation Plan and Status

**Status:** IMPLEMENTED IN WORKING TREE — DATABASE MIGRATION NOT APPLIED
**Approved design reference:** `docs/INJURY_SYSTEM_DESIGN_FREEZE.md`
**Implementation status:** APPROVED AND IMPLEMENTED

The original plan below is retained as a historical record. The implementation
is present in the working tree, including an unapplied Alembic migration. No
database migration, live provider request, production database write, service
restart, or deployment was performed.

## Current Implementation Summary

- The existing Provider → Service → SyncService → Repository boundaries are
  preserved.
- An APScheduler job scans eligible `NS` matches every 15 minutes and processes
  at most 20 candidates per run.
- Successful snapshots refresh at 12-, 3-, or 1-hour intervals based on time to
  kickoff; retry delays are 30 minutes, 1 hour, 2 hours, then 6 hours.
- Provider calls run after the claim transaction and resource lock are
  released. Claim-token checks protect final persistence.
- `SUCCESS_EMPTY` is recorded for valid empty responses. Existing observations
  are preserved; provider omission is not treated as recovery, and 204 remains
  an invalid/retryable response.
- Exact fixture-scoped fingerprints are updated; differing fingerprints and
  fixture identities remain separate. The API filters observations and sync
  metadata to the Match's current provider fixture and exposes freshness and
  snapshot-completeness metadata.
- The new migration adds `consecutive_failure_count` and `claim_token`; it must
  be applied before deploying this implementation.

The sections below describe the pre-implementation baseline and proposed work.
They are historical context, not an inventory of the current working tree.

Evidence labels:

- **VERIFIED EXISTING BEHAVIOR** - confirmed from current source, migrations, tests, or audit evidence;
- **PLANNED CHANGE** - work required to implement the freeze;
- **DECISION REQUIRED** - unresolved information that must be resolved separately before implementation;
- **FUTURE SCOPE** - outside this implementation plan.

## 1. Pre-Implementation Baseline (Historical)

### VERIFIED EXISTING BEHAVIOR

The existing Injury implementation is an initial-ingestion system:

```text
InjuryProvider
  -> InjuryService
  -> InjurySyncService
  -> InjuryRepository
  -> match_injuries / match_injury_sync_states
```

The boundaries are:

- `app/providers/injury_provider.py`: `/injuries?fixture=<fixture ID>` transport and provider response classification.
- `app/services/injury_service.py`: Match/provider identity validation, Player/Team lookup, snapshot mapping, and initial-ingestion preparation.
- `app/services/injury_sync_service.py`: initial write orchestration, resource lock, initial insert, sync-state update, and the permanent `SUCCESS` completion check.
- `app/repositories/injury_repository.py`: SQL reads, initial inserts, and sync-state upsert.
- `app/models/injury.py`: `MatchInjury` and `MatchInjurySyncState` SQLAlchemy models.
- `app/schemas/injury.py`: technical Injury read/sync Pydantic schemas.
- `app/api/matches.py`: manual-sync and read API routes.
- `app/services/scheduler.py`: existing worker jobs, but no Injury refresh job.

The database already contains:

- `match_injuries`;
- `match_injury_sync_states`;
- sync-state unique `(local_match_id, provider)`;
- sync-state `next_eligible_at`;
- no Injury fingerprint/fixture-player unique constraint;
- Match/Injury `ON DELETE SET NULL`;
- Player/Team/Injury restrictive foreign keys;
- sync-state Match `ON DELETE CASCADE`.

Existing behavior relevant to implementation:

- Provider HTTP is outside the caller-owned DB transaction and resource lock.
- Initial persistence and sync state are caller-transaction scoped.
- Existing `SUCCESS` blocks another initial request.
- Initial sync inserts records but does not reconcile existing records.
- Provider omission, empty responses, and provider failures do not delete existing records.
- The read API currently exposes technical record fields and bypasses `InjuryService`.
- The public read route has no resolved Player name/photo or Team name/logo fields.
- The scheduler has no Injury refresh eligibility or refresh job.
- The existing fingerprint includes mutable type/reason text and is not a stable reconciliation key.

## 2. Original Implementation Gaps (Historical)

### PLANNED CHANGE

1. Remove permanent `SUCCESS` short-circuit and add refresh eligibility.
2. Add a reconciliation phase for initial and refresh snapshots.
3. Update existing matching rows instead of unrestricted inserts.
4. Preserve existing records on provider failures and unverified empty responses.
5. Read and update `next_eligible_at` for refresh and retry scheduling.
6. Add Match timing/status eligibility calculation.
7. Add an Injury refresh job to the existing APScheduler worker.
8. Route read requests through `InjuryService`.
9. Add a frontend-ready response contract while excluding raw payload and mapping fields.
10. Extend tests to cover refresh, reconciliation, scheduler eligibility, duplicates, and data preservation.

### DECISION REQUIRED

Before implementation:

- Exact status set for started and finished Matches.
- Empty/204 completeness semantics.
- Reconciliation identity strategy and duplicate/cardinality handling.
- Retry/backoff policy and `Retry-After` handling.
- Public sync/read schema compatibility behavior.
- Whether public unresolved Player/Team identities return null or omit nested identity fields.

These remain unresolved by the freeze and must not be inferred by this plan.

## 3. Exact Files to Modify/Create

### Core implementation files

| File | Responsibility | Planned change |
|---|---|---|
| `app/providers/injury_provider.py` | Provider HTTP and response classification | Preserve transport boundary; tighten whole-snapshot validation if not already sufficient; expose structured provider success/error/empty outcomes. No raw payloads in public API. |
| `app/services/injury_service.py` | Read and snapshot preparation | Add frontend read assembly/resolution and refresh preparation/reconciliation input; preserve Match/Player/Team identity validation and whole-snapshot checks. |
| `app/services/injury_sync_service.py` | Write orchestration | Split or add refresh orchestration while preserving initial sync behavior. Reconciliation must occur inside caller-owned transactions and existing resource locks. Remove permanent-success behavior. |
| `app/repositories/injury_repository.py` | SQL-only persistence | Add matching lookup and reconciliation SQL methods; update fields, timestamps, and sync state; no provider HTTP or commits. |
| `app/models/injury.py` | Injury data and sync state | Verify existing fields remain sufficient. Planned implementation should not alter fields unless an approved migration decision requires it. |
| `app/schemas/injury.py` | Pydantic contracts | Replace or extend read models with frontend-ready Match/Player/Team/availability shapes and sanitized sync metadata. |
| `app/api/matches.py` | Injury read/manual API | Delegate reads to `InjuryService`, sanitize sync responses, and preserve the existing Admin Manual Sync authorization. |
| `app/services/scheduler.py` | APScheduler worker | Add an Injury refresh interval job, eligibility calculation, due-Match selection, resource-lock use, state updates, and cache behavior. |
| `app/cache.py` or `app/services/cache_service.py` | Cache support | Only if cache keys/recovery behavior are required; avoid new cache behavior outside the existing CacheService pattern. |

### Database files

No additional scheduling table or history table is approved.

| File | Planned status |
|---|---|
| `app/models/injury.py` | Review only unless a separate approved migration requires fields; do not add reconciliation identity silently. |
| `alembic/versions/20261118_create_injury_tables.py` | Existing migration only; do not modify historical migration. |
| `alembic/versions/20261119_protect_injury_history_match_fk.py` | Existing migration only; preserve Match/Injury retention behavior. |
| New Alembic migration | Only if implementation cannot preserve reconciliation identity or resolved read requirements within existing columns; separate approval required. |

### Test files

| File | Planned coverage |
|---|---|
| `tests/test_injury_provider.py` | Whole-snapshot validation, HTTP errors, malformed payloads, empty/204, retry metadata. |
| `tests/test_injury_service.py` | Refresh preparation, identity mapping, resolved read assembly, invalid snapshots, and no partial ingestion. |
| `tests/test_injury_repository.py` | Insert/update reconciliation, duplicate handling, sync-state upserts, row preservation, timestamp updates. |
| `tests/test_injury_sync_service.py` | Initial and refresh success/failure, retry eligibility, lock behavior, permanent-SUCCESS removal, no-delete behavior. |
| `tests/test_injury_sync_api.py` | Manual refresh outcomes, authorization, sanitized responses, HTTP mapping. |
| `tests/test_injury_api.py` | Frontend read shape, resolved identities, sync metadata, and absence of technical/raw fields. |
| `tests/test_injury_migration.py` | Preserve existing tables/FKs/indexes/constraints and reject forbidden fingerprint/history uniques. |
| `tests/test_injury_postgresql_aud02.py` | Real PostgreSQL transaction/lock/reconciliation/failure regressions against an isolated test database only. |
| Scheduler test file to add, such as `tests/test_injury_scheduler.py` | Timing windows, started/finished stop behavior, `next_eligible_at`, due selection, lock contention, cache recovery. |

No test or source file may use a production database or live provider.

## 4. Dependency Order

Implementation must proceed in this order:

1. Resolve prerequisite Decision Required items.
2. Lock reconciliation and duplicate identity behavior into test cases.
3. Strengthen Provider/Service validation.
4. Add Repository reconciliation operations.
5. Refactor SyncService to support initial and refresh orchestration.
6. Extend sync-state calculation and retry eligibility.
7. Add Scheduler eligibility and refresh worker integration.
8. Change read and sync API schemas/routes.
9. Run unit, isolated-PostgreSQL, scheduler, and regression tests.
10. Roll out as code only after separate implementation approval.

Dependencies:

- Repository reconciliation depends on a defined stable-match identity.
- SyncService refresh depends on Repository reconciliation and sync-state updates.
- Scheduler depends on SyncService refresh and Match status/time fields.
- API read assembly depends on resolved Player/Team masters.
- Cache behavior depends on successful transaction commit.
- PostgreSQL tests depend on an isolated test database and revision verification.

## 5. Implementation Phases

### Phase 0 — Decision and Test Lock

**Objective:** Close implementation prerequisites without changing the frozen design.

**Files involved:**

- `docs/INJURY_SYSTEM_DESIGN_FREEZE.md` reference only;
- `docs/INJURY_SYSTEM_IMPLEMENTATION_PLAN.md` reference only;
- test files listed above.

**Changes required:**

- Record exact Match started/finished statuses.
- Verify empty/204 provider completeness behavior.
- Approve stable reconciliation identity and duplicate handling.
- Define retry/backoff mapping for existing backend behavior.
- Approve public read/sync schema shape.

**Dependencies:** Separate approval; no source changes.

**Tests required:** Decision-specific tests written before implementation.

**Completion criteria:**

- No implementation assumption remains for status, retry, identity, or empty snapshots.
- Existing data-safety rules remain intact.
- Every unresolved item has an explicit owner/decision or is deferred without implementation.

### Phase 1 — Provider and Snapshot Validation

**Objective:** Fail closed for incomplete or malformed Injury snapshots.

**Files involved:**

- `app/providers/injury_provider.py`;
- `app/services/injury_service.py`;
- `tests/test_injury_provider.py`;
- `tests/test_injury_service.py`.

**Changes required:**

- Preserve fixture-specific provider request behavior.
- Reject any malformed item before partial record preparation.
- Keep provider errors distinct from empty/no-content/invalid-response states.
- Do not infer that empty provider responses prove no injuries.
- Preserve existing raw payload only as internal data.

**Dependencies:** Provider completeness semantics and identity decisions.

**Tests required:**

- Missing fixture identity;
- mixed valid/invalid snapshot;
- malformed nested Player/Team;
- mismatch fixture;
- empty HTTP 200;
- HTTP 204;
- HTTP/transport errors;
- no partial success.

**Completion criteria:**

- No partial or false `SUCCESS` can be persisted from a malformed snapshot.
- Empty and no-content outcomes remain unverified current-state snapshots.
- Existing valid snapshot behavior remains covered.

### Phase 2 — Repository Reconciliation

**Objective:** Add SQL-only reconciliation without deletes or silent merges.

**Files involved:**

- `app/repositories/injury_repository.py`;
- possibly `app/models/injury.py`;
- `tests/test_injury_repository.py`;
- `tests/test_injury_migration.py`.

**Changes required:**

- Add methods to find matching existing records for one Match/provider snapshot.
- Insert new records.
- Update existing availability/type/reason/raw-payload timestamps as needed.
- Preserve first-seen timestamps for retained records.
- Update `last_seen_at` only from an accepted successful provider snapshot.
- Never delete or deactivate on provider failure or empty/unverified response.
- Do not add a uniqueness constraint or merge duplicate identities until separately approved.

**Dependencies:** Stable reconciliation identity decision and test cases.

**Tests required:**

- New record insert;
- existing record update;
- availability/type/reason changes;
- equal snapshots produce no uncontrolled duplicate;
- provider duplicate handling;
- unresolved identities;
- no delete/update on failure or empty snapshot;
- Match FK protection retained.

**Completion criteria:**

- One valid snapshot reconciles deterministically.
- Duplicate records are prevented or handled according to the approved identity strategy.
- Provider failures and empty responses leave existing records unchanged.
- Repository remains SQL-only and no commits occur inside it.

### Phase 3 — SyncService Initial and Refresh Orchestration

**Objective:** Replace permanent completion with initial/refresh orchestration.

**Files involved:**

- `app/services/injury_service.py`;
- `app/services/injury_sync_service.py`;
- `app/repositories/injury_repository.py`;
- `tests/test_injury_sync_service.py`.

**Changes required:**

- Keep initial and refresh flows on the existing Provider -> Service -> SyncService -> Repository boundary.
- Recheck sync state and Match/provider fixture identity inside the existing resource lock.
- Permit a refresh after `SUCCESS` when `next_eligible_at` is due or the approved manual trigger is eligible.
- Prepare provider data outside the lock and persistence transaction.
- Reconcile inside the lock/caller-owned transaction.
- Update `last_attempt_at`, `last_success_at`, count, error category/error, and `next_eligible_at`.
- Preserve `last_success_at` on failure.
- Map empty/204 outcomes separately from provider/validation failures.

**Dependencies:** Repository reconciliation and sync-state policy.

**Tests required:**

- `SUCCESS` is no longer permanent;
- due refresh updates existing records;
- provider failure preserves data and sets retry eligibility;
- invalid response preserves data;
- empty response preserves data;
- Match identity change aborts reconciliation;
- same-Match lock serialization;
- independent-Match locks;
- commit/rollback behavior.

**Completion criteria:**

- A successful refresh reconciles atomically with sync-state update.
- A failed refresh never deletes or modifies Injury data.
- `SUCCESS` can be refreshed when the freeze policy permits.
- Existing initial-sync behavior is preserved outside the refresh policy.

### Phase 4 — Sync-State Scheduling Values

**Objective:** Use existing sync state to control retry and refresh timing.

**Files involved:**

- `app/repositories/injury_repository.py`;
- `app/services/injury_sync_service.py`;
- `tests/test_injury_repository.py`;
- `tests/test_injury_sync_service.py`.

**Changes required:**

- Calculate refresh `next_eligible_at` from Match timing/status and the frozen intervals.
- Calculate retry eligibility after failures according to the approved retry mechanism.
- Use the existing `(sync_status, next_eligible_at)` index for eligible work.
- Do not add a new scheduling table.
- Keep state updates atomic with reconciliation.

**Dependencies:** Exact retry policy and Match status definitions.

**Tests required:**

- 12-hour interval for more than 24 hours before kickoff;
- 3-hour interval for within 24 hours;
- 1-hour interval for within 6 hours;
- stop for started/finished statuses;
- retry `next_eligible_at` values;
- stale sync-state and Match identity changes.

**Completion criteria:**

- `next_eligible_at` is never earlier than the approved attempt or retry boundary.
- Success and failure transitions are persisted predictably.
- No additional scheduling table is introduced.

### Phase 5 — APScheduler Integration

**Objective:** Periodically refresh eligible Injury data.

**Files involved:**

- `app/services/scheduler.py`;
- `app/services/injury_sync_service.py`;
- `app/repositories/injury_repository.py`;
- `app/models/match.py` read-only dependency;
- `app/services/resource_lock.py` existing dependency;
- new scheduler test file.

**Changes required:**

- Add a bounded Injury refresh job following existing scheduler job conventions.
- Select only eligible pre-kickoff Matches with provider `api-football`.
- Check Match status/time and sync-state `next_eligible_at`.
- Stop started/finished Matches.
- Acquire the existing per-Match resource lock before persistence.
- Delegate provider and reconciliation work to `InjurySyncService`.
- Commit/rollback according to caller-owned transaction rules.
- Add cache invalidation/recovery only after a successful committed refresh.
- Instrument existing scheduler run/error metrics if consistent with the repository.

**Dependencies:** SyncService refresh completion and exact status set.

**Tests required:**

- Due/not-due classification;
- each timing interval;
- started/finished skip;
- lock contention;
- same-Match serialization;
- provider failure/no-row deletion;
- cache invalidation after commit;
- job metrics and exception handling.

**Completion criteria:**

- Job has max-one-instance protection.
- `SUCCESS` does not block due refresh work.
- Due refreshes only target pre-kickoff eligible Matches.
- Provider/transaction failures do not remove existing Injury data.

### Phase 6 — Frontend API Contract

**Objective:** Expose resolved, frontend-ready Injury data.

**Files involved:**

- `app/schemas/injury.py`;
- `app/services/injury_service.py`;
- `app/api/matches.py`;
- `app/repositories/injury_repository.py`;
- `app/repositories/player_repository.py` existing read dependency;
- `app/repositories/team_repository.py` existing read dependency;
- `tests/test_injury_api.py`;
- `tests/test_injury_sync_api.py`.

**Changes required:**

- Add resolved Player and Team fields through existing repositories or service lookups.
- Include Match ID, sync status, and last successful sync timestamp in the approved conceptual contract.
- Include availability status, provider injury type, injury reason, and absence category.
- Exclude raw payload, fingerprint, identity state, technical IDs, and diagnostics from public read/sync JSON.
- Route `GET /api/matches/{match_id}/injuries` through `InjuryService.get_injuries()`.
- Preserve the existing Admin authorization on Manual Sync.
- Decide add-versus-replace compatibility for existing technical fields before code changes.

**Dependencies:** Public envelope decision and resolved Player/Team data quality.

**Tests required:**

- Match/Player/Team resolved values;
- unresolved Player/Team null/omit behavior;
- no raw payload;
- no fingerprint or identity state;
- no technical provider IDs where prohibited;
- sync status/last-success mapping;
- Manual Sync response sanitization;
- OpenAPI route/schema updates.

**Completion criteria:**

- Frontend requires no independent Player/Team identity resolution.
- Public JSON contains only approved conceptual fields.
- The read path follows Provider -> Service -> SyncService -> Repository architecture where applicable.
- Existing authorization behavior remains enforced.

### Phase 7 — Isolated PostgreSQL and Rollout Verification

**Objective:** Verify transaction, reconciliation, and rollback behavior safely.

**Files involved:**

- `tests/test_injury_postgresql_aud02.py`;
- any new scheduler integration test;
- source files changed in earlier phases;
- Alembic/configuration files only if a migration is separately approved.

**Changes required:**

- Expand the isolated test database suite for reconciliation and refresh.
- Verify no migration or database operation targets `fover_db`.
- Run only disposable-test/stubbed-provider commands.
- Record worktree diff and document outcomes.

**Dependencies:** All earlier phases and isolated PostgreSQL availability.

**Tests required:**

- Record insert/update/rollback;
- sync-state update/rollback;
- same-Match lock;
- independent-Match lock;
- commit failure;
- refresh failure preservation;
- duplicate handling;
- Match deletion preservation;
- no live provider request.

**Completion criteria:**

- Focused unit and isolated PostgreSQL suites pass.
- No code path calls production provider/database outside test stubs.
- Existing Injuries remain unchanged on all failure cases.
- Git diff contains only separately approved implementation files.

## 6. Database/Migration Plan

### VERIFIED EXISTING BEHAVIOR

The existing models/migrations already include every sync field named by the
freeze: last attempt, last success, record count, error fields, and
`next_eligible_at`. They also preserve historical records through `SET NULL`.

No new migration is needed solely to add refresh scheduling or reconciliation
methods. No additional scheduling table is approved.

### PLANNED CHANGE

Prefer no migration in the initial implementation:

- use existing `match_injuries`;
- use existing `match_injury_sync_states`;
- use repository reconciliation methods;
- preserve existing constraints and indexes;
- preserve existing Match/Player/Team foreign keys.

### DECISION REQUIRED

A migration becomes necessary only if a separately approved stable reconciliation
identity or duplicate-prevention field cannot be represented by existing columns.

Before any migration:

- verify provider record cardinality;
- verify stable provider identity;
- list exact columns/index/constraints;
- verify upgrade and downgrade behavior;
- verify no unique constraint is based solely on mutable fingerprint/type/reason;
- verify historical-row downgrade safety.

The implementation must not modify either existing Injury migration.

## 7. Scheduler/Refresh Plan

### VERIFIED EXISTING BEHAVIOR

The scheduler already runs APScheduler interval jobs and has existing
per-Match resource locking and `next_eligible_at` patterns in other modules.
There is no Injury refresh job.

### PLANNED CHANGE

The future job will:

1. read Match time/status and eligible sync state;
2. exclude started/finished Matches;
3. compare current UTC time with kickoff;
4. apply 12/3/1-hour windows;
5. check sync-state `next_eligible_at`;
6. acquire existing per-Match lock;
7. call the same SyncService refresh path used by Manual Sync;
8. reconcile and persist atomically;
9. update sync state and next eligibility;
10. invalidate cache only after commit.

Suggested implementation cadence:

- APScheduler job interval may poll broadly but must not call provider work before a Match-specific `next_eligible_at`.
- The polling interval must not replace the frozen Match-specific refresh intervals.
- Batch size/worker concurrency should be bounded to avoid provider throttling.

### DECISION REQUIRED

- Exact status sets;
- refresh job polling frequency;
- batch limits;
- retry/backoff integration;
- cache invalidation/recovery behavior.

These do not change the approved 12/3/1-hour refresh intervals.

## 8. Reconciliation Plan

### Recommended Identity Direction — NOT APPROVED

The implementation plan uses the freeze's unresolved boundary:

- preserve existing provider Player/Team IDs;
- match candidates within the same local Match/provider fixture;
- prefer canonical resolved Player/Team identity only when unambiguous;
- use the existing fingerprint only for compatibility/diagnostics unless a separate stable rule is approved;
- never merge unresolved identities by name or mutable reason/type.

This is a planning constraint, not an identity decision.

### Planned Reconciliation Algorithm

For a validated successful snapshot:

1. Load existing records for `(local_match_id, provider)`.
2. Build a deterministic set of provider snapshot records.
3. Reject duplicate/unresolved collisions under the separately approved strategy.
4. For each provider record:
   - find an existing matching record by the frozen/approved identity strategy;
   - insert if no approved match exists;
   - update availability/type/reason/raw payload and timestamps if it matches;
5. Never delete or deactivate records for snapshot omissions.
6. Perform all writes in the caller-owned transaction.
7. Update sync state and `next_eligible_at` only after reconciliation succeeds.

Provider failure or unverified empty/no-content response bypasses reconciliation.

### Duplicate Prevention

Until provider record cardinality is verified:

- no database unique constraint is added;
- no merge is performed solely by provider Player ID if multiple legitimate rows are possible;
- no merge is performed by fingerprint, name, reason, or type;
- duplicate collision state must remain explicit or cause the snapshot to be rejected;
- each accepted row must remain independently traceable.

The exact behavior must be approved before implementation.

## 9. API Contract Changes

### APPROVED DIRECTION

The read API should return:

- Match ID;
- sync status;
- last successful synchronization timestamp;
- resolved Player ID/name/photo;
- resolved Team ID/name/logo;
- availability status;
- provider injury type;
- injury reason;
- absence category.

### Planned Schema Changes

`app/schemas/injury.py` should contain separate public and sync response models.
The public read model should not expose raw payload or technical mapping fields.

The public sync response may remain a result envelope, but must not expose
diagnostics or raw provider data.

The exact field names and top-level shape require schema approval. Implementation
must follow the frozen concept rather than retaining technical IDs as public fields.

### API Behavior

- `GET /api/matches/{match_id}/injuries`: read only, through `InjuryService`, resolved canonical identity.
- `POST /api/matches/{match_id}/sync/injuries`: preserve authorization and transaction semantics; refresh eligible only by approved logic.
- Both endpoints: sanitize errors and internal diagnostics.
- Cache invalidation: only after successful committed refresh.

## 10. Test Plan

### Unit Tests

Add or update focused cases in the existing Injury test modules:

- refresh after success;
- 12/3/1-hour calculation;
- no refresh after start/finish;
- insert/update reconciliation;
- availability/type/reason changes;
- provider failure preservation;
- empty/no-content preservation;
- whole-snapshot validation;
- duplicate collision handling;
- resolved public read shape;
- technical-field exclusion;
- sync-state next eligibility.

### Scheduler Tests

Use stubs and an isolated fake/real test database:

- due/not-due Match selection;
- Match status/timing;
- lock conflict;
- batch boundaries;
- cache commit behavior;
- failure metrics.

### PostgreSQL Tests

Extend `tests/test_injury_postgresql_aud02.py` for:

- real transaction rollback;
- reconciliation update/insert;
- sync-state atomicity;
- same-Match serialization;
- independent-Match lock independence;
- Match deletion preservation;
- no duplicate insertion under duplicate valid snapshot;
- failure data preservation.

No live provider or production database may be used.

### Regression Tests

Run:

- all existing Injury unit/API/provider/repository/migration tests;
- existing resource-lock tests;
- existing Match transaction tests;
- selected Player/Team identity tests;
- isolated PostgreSQL Injury suite;
- scheduler tests for the existing worker.

## 11. Risks and Rollback Plan

### Risks

1. Reconciliation may silently merge distinct provider records.
2. Mutable fingerprint may appear as duplicate/changed identity.
3. Missing snapshot completeness could cause empty results to alter current state.
4. Incorrect started/finished status mapping could stop or continue refreshes incorrectly.
5. Incorrect retry scheduling could overload the provider or suppress retries.
6. Public schema replacement could break frontend/API consumers.
7. Cache invalidation could fail after database commit.
8. Scheduler/provider overlap could create duplicate work or provider pressure.
9. A migration could alter historical rows or Match deletion behavior.
10. Direct repository access could bypass reconciliation and create duplicates.

### Rollback

- Keep existing migrations unchanged until separately approved.
- Feature-gate scheduler refresh if existing operational patterns support a safe gate.
- Preserve the existing read endpoint fallback unless the frontend contract is separately deployed.
- Disable the scheduler job before database reconciliation rollback if a runtime rollback is required.
- Revert code and tests together; do not manually repair Injury rows.
- Do not alter existing migration downgrade behavior.
- If reconciliation defects appear, stop scheduler refresh and retain existing data.
- Rollback must not invoke the provider or delete/overwrite Injury records.

## 12. Final Implementation Checklist

- [ ] Design freeze remains unchanged.
- [ ] Started/finished status set is approved.
- [ ] Empty/204 semantics are approved.
- [ ] Stable reconciliation identity is approved.
- [ ] Duplicate policy is approved.
- [ ] Retry/backoff policy is approved.
- [ ] Public API shape is approved.
- [ ] Provider validation is strengthened without partial ingestion.
- [ ] Repository reconciliation is SQL-only and data-safe.
- [ ] SyncService supports refresh after `SUCCESS`.
- [ ] `next_eligible_at` controls refresh/retry eligibility.
- [ ] APScheduler has an Injury refresh job.
- [ ] Refresh stops for started/finished Matches.
- [ ] Frontend read contract excludes raw/technical fields.
- [ ] `InjuryService` owns public read assembly.
- [ ] No new scheduling/history table is created.
- [ ] No migration is added unless separately required and approved.
- [ ] Unit, API, scheduler, and isolated-PostgreSQL tests pass.
- [ ] No live provider call or production database operation occurs.
- [ ] Rollback/disable procedure is verified.
- [ ] Git diff contains only approved implementation files.
