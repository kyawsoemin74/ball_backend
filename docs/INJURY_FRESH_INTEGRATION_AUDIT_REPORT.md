# Fresh Injury Integration Audit Report

**Audit date:** 2026-11-18 (local environment, UTC+06:30)  
**Audit mode:** Read-only verification; no provider calls, endpoint calls, migrations, or database writes.  
**Overall verdict:** **FAIL — REMEDIATION REQUIRED**

## 1. Scope and environment

Inspected the current Injury models, provider, repository, services, schemas, API routes, Alembic environment and migration, Match/Player/Team identity paths, resource lock, related tests, Docker configuration, live PostgreSQL schema/data, and worktree state.

Docker inspection identified:

- PostgreSQL container: `fover_postgres`, PostgreSQL 15.19.
- API and worker database target: `postgres:5432/fover_db`.
- API, worker, and PostgreSQL share Docker network `fover_backend_default`.
- Database connection verified from the PostgreSQL container: database `fover_db`, role `user`.
- Database Alembic revision: `20261118_create_injury_tables`.
- Repository Alembic head: `20261118_create_injury_tables` (single head).

Database connection details were inspected without printing credentials. All database statements in this audit were read-only.

## 2. AUD-01 — database foundation

### Schema verification

Both Injury tables exist in the actual Docker application database. The live PostgreSQL columns, types, nullability, defaults, constraints, and indexes were compared with the SQLAlchemy models and [20261118_create_injury_tables.py](../alembic/versions/20261118_create_injury_tables.py). They match.

| Table | Verified columns and types |
|---|---|
| `match_injuries` | `injury_id` integer PK; `local_match_id` integer; `provider` varchar(50); `provider_fixture_id` integer; `record_fingerprint` varchar(64) nullable; `identity_state` varchar(20); provider Player/Team IDs varchar(100) nullable; local Player/Team IDs integer nullable; provider type varchar(255) and reason text nullable; availability/category/status varchar; `raw_payload` JSONB; four timezone-aware timestamps |
| `match_injury_sync_states` | `sync_state_id` integer PK; `local_match_id` integer; `provider` varchar(50); `provider_fixture_id` integer; `sync_status` varchar(30); nullable attempt/success timestamps, count, error metadata, and eligibility timestamp; created/updated timezone-aware timestamps |

Verified constraints:

- `match_injuries`: primary key on `injury_id`; foreign keys to Match (`ON DELETE CASCADE`), Player (`ON DELETE RESTRICT`), and Team (`ON DELETE RESTRICT`); checks for identity, availability, absence category, and status.
- `match_injury_sync_states`: primary key on `sync_state_id`; Match foreign key (`ON DELETE CASCADE`); sync-status check; unique `(local_match_id, provider)`.
- No unique constraint or unique index exists on Injury fingerprints, provider fixture/player identity, or provider identity. The only Injury unique index is its primary key. The sync-state uniqueness is intentional.
- Indexes match the model and migration: five non-unique Injury indexes and the sync-state `(sync_status, next_eligible_at)` index.

The migration is imported by `alembic/env.py` and is the database revision and repository head. No migration command was run.

### Current persisted data

Read-only queries returned:

- `match_injuries`: **0 rows**.
- `match_injury_sync_states`: **2 rows**.
- Injury rows without a sync state: **0**.
- The two states are `SUCCESS_EMPTY`, each with count 0, for local Match IDs 1423/1424 and provider fixture IDs 1528993/1528998. Both correspond to existing API-Football Match identities.
- No record/state count mismatch exists for those rows.

These are current-state observations, not transaction-history evidence. The two historical `SUCCESS_EMPTY` rows do not prove that the provider returned complete snapshots.

**AUD-01: PASS.** Live database, migration head, ORM/migration definitions, constraints, indexes, and current rows were directly inspected.

## 3. AUD-02 — transaction and concurrency

### Current ownership and flow

| Step | Current owner and evidence |
|---|---|
| Request session | `get_db()` yields an `AsyncSession`; it does not commit. |
| Preflight and Match lookup | `InjurySyncService` reads sync state; `InjuryService` reads Match/provider identity. Read transactions are rolled back before provider HTTP. |
| Provider HTTP | `InjuryProvider` requests `/injuries` with `params={"fixture": provider_fixture_id}`. It runs before the resource lock and after the Match-read transaction is rolled back. |
| Identity preparation | `InjuryService` reads existing Player and Team identities only. It does not create master records. |
| Persistence | `InjurySyncService` acquires a transaction-scoped per-local-Match advisory lock, rechecks sync state and Match/provider fixture identity, then calls the repository to insert records and upsert sync state. |
| Transaction completion | Repository methods flush but do not commit. The API route owns commit/rollback; its exception path rolls back. PostgreSQL releases the advisory lock when that transaction ends. |

The source structure is consistent with atomic record/state persistence and same-Match serialization. However, **the PostgreSQL AUD-02 tests were not run in this audit**. The existing [test_injury_postgresql_aud02.py](../tests/test_injury_postgresql_aud02.py) creates triggers, inserts rows, deletes rows, and drops triggers. Executing it would violate this audit’s explicit prohibition on modifying database schemas or records. Previous Phase 12 results are historical only and are not treated as fresh evidence.

| Scenario | Fresh PostgreSQL evidence |
|---|---|
| Successful initial ingestion and commit | NOT VERIFIED |
| Injury insertion rollback | NOT VERIFIED |
| Sync-state persistence rollback | NOT VERIFIED |
| Commit failure rollback | NOT VERIFIED |
| Concurrent same-Match initial sync | NOT VERIFIED |
| Lock recovery after failure/cancellation | NOT VERIFIED |
| Provider HTTP outside transaction and lock | Source inspected; PostgreSQL behavior NOT VERIFIED |

**AUD-02: BLOCKED** for fresh dynamic PostgreSQL verification. There is also a separate confirmed malformed-response defect described below.

## 4. Provider and lifecycle safety

### Verified safe behavior

- Provider path is `/injuries`; the query parameter is the validated positive `provider_fixture_id` read from the Match, not the local Match ID.
- Response fixture IDs are checked for a mismatch when present.
- No `/sidelined` request or Injury scheduler/polling job was found.
- Player and Team identity resolution uses lookup-only repository methods. Unknown IDs can remain unresolved; Injury ingestion does not call Player/Team creation paths.
- Duplicate response rows are appended individually. Fingerprints are non-unique and are used to flag collisions; there is no fingerprint upsert or silent merge.
- Initial records are forced to `ACTIVE`. Injury repository code has no delete/update-to-INACTIVE path.
- Provider results keep `complete_snapshot="unknown"`. HTTP 204 and empty HTTP 200 are distinct from a complete snapshot; the sync service does not persist them as successful initial ingestion, and the API returns 502/rolls back.
- Provider failures and explicitly invalid responses do not insert Injury records. Their failure sync-state writes are transactionally grouped with the request.

### HIGH finding FRESH-01 — malformed records can be recorded as successful completion

In [injury_provider.py](../app/providers/injury_provider.py#L248), fixture validation runs only when `item["fixture"]` is a dictionary containing an `id`. A dictionary response item with no `fixture`, a non-dictionary `fixture`, or a fixture object without `id` bypasses this validation and is appended as a successful provider record.

In [injury_service.py](../app/services/injury_service.py#L289), the same item is then silently skipped because it cannot be associated with the requested fixture. If all records are shaped this way, preparation returns `state="success"` with no rows. [InjurySyncService](../app/services/injury_sync_service.py#L213) then inserts zero Injury rows and upserts `sync_status="SUCCESS"` with count 0. The API commits that state, and future initial requests return `already_completed`.

This is not a partial-transaction defect; it is a false-completion/data-loss path for a malformed non-empty response. Existing provider tests cover missing top-level `response`, invalid response types, and mismatched fixture IDs, but not a response item missing its fixture identity.

**Proposed minimal correction (not applied):** Fail closed when any response item lacks a valid fixture object/ID, classify it as `invalid_response`, and ensure no successful sync state is persisted. Add a focused provider/service regression case in a separately authorized remediation phase.

### MEDIUM finding FRESH-02 — Match deletion can cascade-delete Injury history

Both the ORM model and migration define `match_injuries.local_match_id` with `ON DELETE CASCADE` ([injury.py](../app/models/injury.py#L52), [migration](../alembic/versions/20261118_create_injury_tables.py#L57)). No Injury code explicitly deletes historical records, and no Match deletion path was found in the inspected Match repository/services. Nevertheless, deleting a parent Match at the database level would physically delete its Injury history, contrary to a literal no-physical-deletion policy.

**Proposed action (not applied):** Confirm whether Match deletion is allowed to erase Injury history. If not, use a retention-compatible relationship or Match soft-deletion policy; any schema change requires separate approval.

Other lifecycle restrictions—no automatic `INACTIVE`, missing-record counters, snapshot-completeness inference, or record deletion during provider refresh—remain intact.

## 5. API and architecture

Read-only route introspection confirmed:

- `GET /api/matches/{match_id}/injuries` is registered, uses the local Match ID, performs no provider request or synchronization, and returns a schema that excludes `raw_payload`.
- `POST /api/matches/{match_id}/sync/injuries` is registered and depends on `get_current_active_admin`; that dependency verifies active status and `role == "admin"`. It delegates to `InjurySyncService`, passes the local Match ID, and maps provider, invalid-response, lock, persistence, and identity outcomes to non-success HTTP statuses.
- `MatchResponse` has no Injury field and was not changed.
- The POST route is currently callable by an active admin; it is not feature-flagged or disabled. It was not invoked during this audit.

**MEDIUM architecture deviation:** the GET handler directly constructs `InjuryRepository` and reads records instead of using the existing `InjuryService.get_injuries()` read path. It remains read-only and does not expose raw payload, but bypasses the approved Service boundary. **Proposed minimal correction (not applied):** delegate the GET read to InjuryService.

The POST tests in [test_injury_sync_api.py](../tests/test_injury_sync_api.py) use stubs but issue an HTTP POST to the sync route. They were not executed to honor the prohibition against triggering manual Injury sync.

## 6. Regression verification

| Exact command | Result |
|---|---:|
| `.\.venv\Scripts\python.exe -m pytest tests/test_injury_migration.py tests/test_injury_repository.py tests/test_injury_provider.py tests/test_injury_service.py tests/test_injury_sync_service.py tests/test_injury_api.py -q` | 89 passed, 4 deprecation warnings |
| `.\.venv\Scripts\python.exe -m pytest tests/test_resource_lock.py tests/test_admin_allowed_league_authorization.py tests/test_admin_league_registration.py tests/test_transaction_ownership.py -q` | 34 passed, 12 deprecation warnings |
| `.\.venv\Scripts\python.exe -m pytest tests/test_player_identity_resolution_service.py tests/test_player_identity_integration.py tests/test_team_identity_resolver_regression.py -q` | 24 passed, 3 deprecation warnings |
| `.\.venv\Scripts\python.exe -m pytest tests/test_match_transaction_improvement.py tests/test_match_hybrid_transactions.py tests/test_match_repository_ordering.py tests/test_match_upsert_on_conflict.py tests/test_fixture_provider_pagination.py -q` | 30 passed, 3 deprecation warnings |
| `.\.venv\Scripts\python.exe -m compileall -q app tests` | Passed |
| `git diff --check` | Passed |
| `.\.venv\Scripts\python.exe -m alembic heads` | `20261118_create_injury_tables` (head) |

No tests in the executed commands failed or were skipped. The PostgreSQL AUD-02 suite and POST route tests were not executed for the read-only reasons above; they are **NOT VERIFIED**, not passing.

Phase 12 previously recorded three failures in `tests/test_allowed_leagues.py`, all in unrelated StandingService expectations/fakes. That suite was not rerun in this audit and those prior results are not used to determine Injury transaction behavior.

## 7. Worktree and audit integrity

No application source, test, database schema, database record, migration, or production configuration was modified during this audit. The only audit deliverable is this new report.

`git diff --check` is clean. The current worktree contains existing modifications to `.gitignore`, Alembic/model/API files, and Player/Team membership modules, plus untracked Injury implementation/migration/report files and Player/Team work. These were preserved. `git diff --stat` reports 9 tracked files changed, 242 insertions and 24 deletions; it excludes untracked files.

The `tests/*` ignore rule still hides these Injury unit-test files as ignored/untracked: `test_injury_migration.py`, `test_injury_repository.py`, `test_injury_provider.py`, `test_injury_service.py`, `test_injury_sync_service.py`, `test_injury_api.py`, and `test_injury_sync_api.py`. The PostgreSQL integration test is visible due to an explicit ignore exception. No ignore rules were changed in this audit.

**Worktree Integrity: PASS** — pre-existing work was preserved and the audit added only its requested report.

## 8. Verdicts and findings

| Category | Verdict | Basis |
|---|---|---|
| AUD-01 Database Foundation | **PASS** | Live schema, migration head, constraints, indexes, and current data verified read-only. |
| AUD-02 Transaction Integrity | **BLOCKED** | Current PostgreSQL integration tests would alter test schema/data and therefore could not be run under this audit’s rules. |
| Provider Boundary | **FAIL** | Missing per-record fixture identity can pass as provider success and lead to a committed false `SUCCESS` state. |
| Data Lifecycle Safety | **FAIL** | False-success path can suppress future initial ingestion; Match FK cascade can delete Injury history if a parent Match is deleted. |
| API Security and Contract | **PASS** | Routes are registered as expected; sync is active-admin protected; read route is read-only and excludes raw payload; MatchResponse unchanged. GET’s Service-boundary deviation is separately documented. |
| Regression Tests | **BLOCKED** | 177 relevant unit/regression tests passed, but PostgreSQL transaction tests and sync-POST route tests were not run due explicit read-only/no-trigger rules. |
| Worktree Integrity | **PASS** | No source/test/database changes made; existing changes preserved; diff check clean. |

### Severity summary

- **High:** FRESH-01 — malformed fixture-less records can produce committed `SUCCESS` with zero records.
- **Medium:** FRESH-02 — Match FK cascade can physically remove Injury history.
- **Medium:** GET API bypasses InjuryService read boundary.
- **Medium:** Fresh PostgreSQL rollback/concurrency behavior is not verified in this read-only audit.
- **Low:** The Admin-only POST route is registered and callable; it is not disabled by a feature flag. Do not invoke it until remediation and a later approval.
- **Low:** Provider snapshot completeness remains unknown; current code appropriately avoids `INACTIVE` reconciliation.

## 9. Final verdict and next action

# **FAIL — REMEDIATION REQUIRED**

Do not invoke or enable manual synchronization. First obtain approval for a remediation phase to fail closed on missing response fixture identity, add focused regression coverage, and resolve the Injury-history retention policy. Then obtain separate authorization for write-enabled tests against an isolated PostgreSQL test database and rerun the existing AUD-02 scenarios. A fresh audit is required after those actions. This verdict does not authorize scheduling, repeated sync, missing-record deactivation, or any lifecycle change.
