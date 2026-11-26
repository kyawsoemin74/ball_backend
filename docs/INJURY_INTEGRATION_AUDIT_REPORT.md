# Fover Injury Integration Audit Report

**Audit scope:** Injury Phases 1-7 and Phase 11 AUD-02 PostgreSQL transaction verification.  
**Final verdict:** `AUD-02 READY FOR FINAL AUDIT — transaction and required regression gates pass`

No live provider request, migration, `fover_db` write, cache deletion, or service restart was performed. Phase 11 used only the verified disposable database `fover_aud02_test`, removed its test-owned rows and triggers, and left the database in place.

## 1. Executive summary

Phases 1-7 provide a structurally coherent initial-ingestion implementation:

- Injury models and migration;
- repository read/insert and sync-state persistence;
- provider transport and response classification;
- read/preparation Service;
- initial-ingestion SyncService;
- read and manual-sync API routes.

Docker runtime verification confirms the migration is now applied:

- Alembic revision: `20261118_create_injury_tables`
- `match_injuries`: present
- `match_injury_sync_states`: present

The transaction audit found and fixed one concrete boundary defect:

1. Match lookup opened a SQLAlchemy transaction that remained open during the provider request. InjuryService now rolls back that read-only transaction before HTTP; final persistence still uses the API-owned transaction and SyncService resource lock.
2. PostgreSQL tests verify record-write rollback, sync-state-write rollback, provider-failure state, commit failure, same-Match contention, independent Match locks, lock recovery, cancellation recovery, and the provider/transaction/lock boundary.

Provider snapshot semantics, stable provider record identity, and same-player duplicate cardinality remain unverified. Phase 12 corrected the incomplete fake provider response in the transaction-ownership regression test; no Match production code changed. Three unrelated standings tests still fail in the broader allowed-leagues test module and are documented below.

## 2. Audit scope and verification level

### Static/source verification

Verified from source:

- models and migration;
- Repository read/persistence methods;
- Provider result classification;
- Injury Service read/preparation boundary;
- Injury SyncService initial-ingestion flow;
- manual sync and read API routes;
- existing resource lock;
- existing Admin dependency.

### Unit verification

Injury suite:

```text
100 passed
```

Initial focused authorization/lock suite:

```text
27 passed
```

Phase 11 PostgreSQL suite:

```text
9 passed
```

Phase 11 pre-fix regression results: transaction/Admin/lock 34 passed; Player/Team identity 24 passed; selected Match regressions 19 passed, 1 failed. Phase 12 results are recorded below.

OpenAPI verification confirmed:

- `/api/matches/{match_id}/injuries`
- `/api/matches/{match_id}/sync/injuries`

### Docker database verification

Verified against the Docker `fover_postgres` database:

- Alembic revision: `20261118_create_injury_tables`
- `match_injuries`: present
- `match_injury_sync_states`: present

`fover_db` was queried read-only. Controlled test rows and triggers were created and removed only in `fover_aud02_test`. No real provider request was made.

## 3. Pre-audit Git state

The branch is `old-working`.

Existing worktree changes include:

- player/team model, repository, and service changes;
- Player/Team migration;
- Injury models, migration, provider, repository, Service, SyncService, schemas, APIs, tests, and reports.

Phase 11 modified [app/services/injury_service.py](../app/services/injury_service.py), [tests/test_injury_postgresql_aud02.py](../tests/test_injury_postgresql_aud02.py), [.gitignore](../.gitignore), and this report. Phase 12 corrected the fixture in [tests/test_match_transaction_improvement.py](../tests/test_match_transaction_improvement.py) and added its `.gitignore` exception so the updated test is visible to Git. All earlier uncommitted changes were preserved.

## 4. Phase verification matrix

| Phase | Result | Evidence |
|---|---|---|
| 1 - Database foundation | PASS | Migration applied; both Injury tables exist in Docker |
| 2 - Repository | PASS WITH RESTRICTIONS | Caller-owned transaction; no fingerprint/fixture-player upsert |
| 3 - Provider | PASS WITH RESTRICTIONS | Transport/response states exist; provider snapshot semantics unknown |
| 4 - Service | PASS WITH RESTRICTIONS | Read/preparation separated from writes; no Master creation |
| 5 - SyncService | PASS WITH POSTGRESQL EVIDENCE | Atomic persistence and transaction-scoped lock verified |
| 6 - Read API | PASS | Read-only route and Pydantic schema |
| 7 - Manual sync API | NOT ENABLED BY THIS PHASE | Existing route was not called or modified |

## 5. Architecture boundary audit

### Provider

[`InjuryProvider`](../app/providers/injury_provider.py) is transport-only.

Verified:

- `/injuries`;
- `fixture` parameter;
- 200 non-empty, 200 empty, 204, malformed, and provider-error classification;
- raw payload preservation;
- duplicate rows are not merged.

No complete-snapshot or stable-record-ID guarantee is exposed.

### Service

[`InjuryService`](../app/services/injury_service.py) owns read/preparation:

- local Match lookup;
- provider fixture validation;
- exact Player/Team lookup;
- unknown identity preservation;
- no Master record creation;
- no direct write in `prepare_initial_ingestion`.

The `ingest_initial` compatibility method returns or raises instead of persisting; persistence is not owned there.

### SyncService

[`InjurySyncService`](../app/services/injury_sync_service.py) owns initial write orchestration:

- already-completed check;
- provider preparation outside lock;
- lock inside persistence phase;
- Match identity recheck;
- record and sync-state persistence;
- no repeated reconciliation or INACTIVE behavior.

Critical issue:

- `prepare_initial_ingestion` provider failure/invalid/success-empty outcomes are returned after `upsert_sync_state` attempts;
- `sync_initial_ingestion` performs such sync-state writes before or outside the persistence lock;
- the API route rolls back every non-success outcome.

Therefore failed sync states are not durably persisted, and `SUCCESS_EMPTY` is currently committed.

### Repository

[`InjuryRepository`](../app/repositories/injury_repository.py) is caller-owned:

- no commit;
- no fingerprint upsert;
- no duplicate merge;
- sync-state upsert by `(local_match_id, provider)`;
- initial insert creates separate records.

### API

[`Injury read route`](../app/api/matches.py) is read-only.

[`Injury manual sync route`](../app/api/matches.py) is Admin-only and delegates to SyncService.

The route:

- commits `already_completed`, `success`, and `success_empty`;
- rolls back `provider_error`, `invalid_response`, `identity_error`, `match_not_found`, `lock_conflict`, and `persistence_error`;
- performs cache invalidation after success/empty/already-completed.

Provider snapshot completeness is not known, so committing `SUCCESS_EMPTY` is unsafe.

## 6. End-to-end data flow

```text
Admin request
→ Admin dependency
→ Match allowed lookup
→ InjurySyncService
→ existing sync-state check
→ InjuryService.prepare_initial_ingestion
→ Provider HTTP outside lock
→ Player/Team exact lookup
→ prepared rows
→ injury_initial resource lock
→ latest sync-state and Match recheck
→ InjuryRepository insert/upsert
→ caller transaction commit or rollback
→ cache invalidation after successful outcome
→ structured API response
```

The provider call is outside the transaction lock, satisfying the principal lock-safety requirement.

## 7. Database integrity

### MatchInjury

Verified migration/model agreement:

- local Match FK;
- provider Fixture/Player/Team IDs;
- nullable local Player/Team FKs;
- fingerprint and identity state;
- raw payload JSONB;
- type/reason/availability/category;
- status, timestamps;
- no fingerprint or fixture/player unique constraint.

### MatchInjurySyncState

Verified migration/model agreement:

- local Match FK;
- provider/provider fixture ID;
- sync status, attempt/success timestamps, record count, error fields;
- unique `(local_match_id, provider)`.

### Runtime database

Read-only Docker verification:

- Alembic: `20261118_create_injury_tables`
- `match_injuries`: present
- `match_injury_sync_states`: present

No database mutation was performed by this audit.

## 8. Failure-scenario matrix

| Scenario | Result |
|---|---|
| Match missing | PASS source/test |
| Missing/invalid fixture ID | PASS source/test |
| Unknown Player/Team | PASS source/test |
| Ambiguous identity | PASS source/test |
| HTTP 200 non-empty | UNIT VERIFIED |
| HTTP 200 empty | UNIT VERIFIED; completeness UNKNOWN |
| HTTP 204 | UNIT VERIFIED; semantics UNKNOWN |
| Invalid JSON/structure | UNIT VERIFIED |
| HTTP 401/403/429/5xx | UNIT/PARTIAL |
| Timeout/connection | UNIT/PARTIAL |
| Initial insertion | UNIT VERIFIED |
| Partial persistence failure | NOT FULLY VERIFIED |
| Commit failure | NOT FULLY VERIFIED |
| Concurrent initial sync | UNIT/PARTIAL |
| Already-completed repeat | PASS unit |
| Failed initial retry | INCOMPLETE |
| Unauthorized sync request | PASS unit |
| Read no records | PASS unit |

## 9. Critical findings

### AUD-01 — CRITICAL

**Failure sync-state persistence transaction consistency**

Evidence:

- [`InjurySyncService`](../app/services/injury_sync_service.py) now writes provider and invalid-response `FAILED` sync states inside the transaction-scoped resource lock.
- Identity/match-not-found outcomes are not persisted as successful sync state.
- [`sync_match_injuries`](../app/api/matches.py) commits only already-completed, successful, provider-failure, invalid-response, and identity outcomes; it rolls back empty/lock/persistence outcomes.
- The API remains one transaction owner for commit/rollback.

Impact:

- provider failures and invalid responses can now be durable if the caller transaction commits;
- successful record writes and successful sync-state writes remain in the same transaction;
- provider HTTP requests remain outside the transaction lock.

Required remediation:

- retain one caller-owned transaction;
- add disposable PostgreSQL rollback/concurrency tests for final independent verification.

Remediation status:

- `AUD-01: PASS for implementation structure`
- `AUD-01: PASS for migration/deployment verification`

### Provider snapshot completeness — unresolved restriction

**Unknown-empty and no-content cannot become successful initial ingestion**

Evidence:

- Provider 200-empty and 204 remain unknown-completeness states;
- SyncService no longer writes `SUCCESS_EMPTY`;
- API returns 502 and rolls back for `success_empty`;
- no INACTIVE reconciliation is implemented, but false initial success is still durable.

Impact:

- a valid empty or 204 response cannot be recorded as initial ingestion success;
- future logic cannot distinguish confirmed empty from unsupported/unknown data;
- already-completed eligibility is not triggered by an empty response.

Required remediation:

- keep 200-empty and 204 mapped to a non-success state;
- do not set successful initial sync state until real non-empty provider evidence or verified complete-empty evidence exists;
- only provider sample/official evidence may enable `SUCCESS_EMPTY`.

Current restriction:

- The application does not treat an unknown-completeness empty/204 response as successful initial ingestion.
- Two historical `SUCCESS_EMPTY` rows remain in `fover_db` for local Matches 1423 and 1424, each with `last_record_count=0` and no Injury rows. They were not changed during Phase 11.
- Provider completeness semantics remain unverified; this finding is separate from transaction consistency.

### AUD-03 — MEDIUM

**Cache invalidation lacks durable recovery**

Evidence:

- route deletes Injury cache after commit but no pending state exists;
- cache deletion failure is logged only.

Impact:

- stale read cache can survive a cache outage.

Required remediation:

- add pending cache invalidation state or documented retry mechanism.

### AUD-04 — RESOLVED

**Real transaction/concurrency tests**

Evidence:

- Nine Phase 11 integration scenarios ran against isolated PostgreSQL `fover_aud02_test`.
- Tests used separate sessions to verify persisted rollback outcomes.
- Test-owned rows and test triggers were removed after the run.

Verified coverage:

- record insertion failure rollback;
- sync-state failure rollback;
- commit failure through the API route;
- concurrent same-Match sync and independent-Match locking;
- exception and cancellation recovery;
- provider request outside the transaction and resource lock.

## 16. Provider evidence remaining

Still unknown:

- stable provider record ID;
- same-player duplicate cardinality;
- complete snapshot guarantee;
- 200-empty semantics;
- 204 semantics;
- missing-record/recovery semantics;
- real field nullability.

No repeated sync or INACTIVE reconciliation should be enabled.

## 17. Remaining restrictions

- Three unrelated standings tests fail in the broader `test_allowed_leagues.py` module; see Phase 12. They do not exercise Injury transaction behavior.
- Provider snapshot/duplicate/204 semantics remain unknown.
- Cache invalidation still has no durable recovery mechanism.
- Do not enable repeated sync or INACTIVE reconciliation.

## 18. Final verdict

**AUD-01: PASS — migration is applied and verified in the Docker application database**

**AUD-02: READY FOR FINAL AUDIT — transaction and required regression criteria pass**

The isolated PostgreSQL tests prove the required transaction, commit-failure, lock, and provider-boundary behaviors. Phase 12 confirmed that the Match transaction regression was caused by missing pagination metadata in its test client; the test fixture now supplies the required one-page metadata, and the unchanged transaction assertions pass. No Match production code changed. This makes AUD-02 ready for an independent final integration audit; this report does not mark AUD-02 PASS.

## 19. Test evidence

Injury suites:

- 100 passed

PostgreSQL AUD-02 integration suite:

- 9 passed

Lock/Admin/transaction-ownership regressions:

- 34 passed

Player/Team identity regressions:

- 24 passed

Selected Match regressions (Phase 11, before the fixture fix):

- 20 passed after Phase 12 fixture correction.

FixtureProvider date-pagination tests:

- 10 passed.

Additional exploratory `tests/test_allowed_leagues.py` run:

- 32 passed, 3 failed in unrelated `StandingService` cases:
  - `test_standing_service_sync_standings_skips_unallowed_league` expects success where current service returns `success=False` for an unallowed league.
  - `test_standing_service_sync_standings_multi_group_flattened_rows` and `test_standing_service_persists_standing_metadata_fields` use a fake DB without the local League/LeagueSeason identity rows now required by `StandingSyncService`.
- These failures are outside the required Match transaction suite and do not touch Injury transaction behavior. No standing code or tests were changed.

Docker migration/schema verification:

- Alembic: `20261118_create_injury_tables`
- both Injury tables present;
- foreign keys, indexes, and sync-state unique constraint verified.

No live provider request was made. `fover_db` remained unchanged; its Injury rows remain 0 and sync-state rows remain 2.

## 20. Phase 11 — AUD-02 PostgreSQL transaction verification

### Test environment

- PostgreSQL container: `fover_postgres` (PostgreSQL 15).
- Test database: `fover_aud02_test`, separate from `fover_db`.
- Owner and connecting user: existing `user` role; no role/password changes.
- Connection confirmation from the API container: database `fover_aud02_test`, server `172.18.0.3:5432`.
- API and worker `DATABASE_URL` targets were both verified as `postgres:5432/fover_db`.
- Database owner, connect privilege, test connection, Alembic revision, and current application-service usage were checked before the tests.
- Test DB revision: `20261118_create_injury_tables`.
- No API/worker service used the test database.

The host `127.0.0.1:5432` probe failed authentication before any query or test operation; it was not used for testing. All PostgreSQL tests ran inside the Docker network against `fover_aud02_test`.

### Transaction ownership and operation trace

| Operation | Layer | Transaction state |
|---|---|---|
| Create request session | API `get_db()` | `AsyncSession`; transaction begins on first SQL |
| Read initial sync state | SyncService / Repository | Read transaction |
| End preflight read transaction | SyncService | Rollback before preparation |
| Read Match identity | InjuryService / MatchRepository | Read transaction |
| Provider HTTP request | InjuryService → Provider | Read transaction is now rolled back; no resource lock held |
| Resolve existing Player/Team IDs | InjuryService / repositories | Read transaction may begin after provider response |
| Acquire per-Match lock | SyncService / `run_with_resource_lock()` | PostgreSQL transaction-scoped advisory lock |
| Insert Injury rows and upsert successful sync state | SyncService / Repository | Same transaction; repository does not commit |
| Finalize writes | API route/session | Sole final commit or rollback owner |
| Release advisory lock | PostgreSQL | On transaction commit/rollback; callback scope also exits in `finally` |

Phase 11 found that the Match read had left a transaction open during provider HTTP. The focused fix in [injury_service.py](../app/services/injury_service.py) rolls back that read transaction immediately before the provider request. Final write transaction ownership remains in the API route.

### PostgreSQL scenarios and acceptance

| Requirement | Status | Persisted PostgreSQL evidence |
|---|---|---|
| Injury insertion failure rollback | PASS | Test-only PostgreSQL trigger rejected insert; separate session saw zero Injury and sync-state rows; same session recovered after rollback |
| Sync-state persistence failure rollback | PASS | Trigger rejected sync-state upsert after Injury flush; separate session saw zero rows in both tables |
| Provider failure state | PASS | Controlled provider failure persisted `FAILED`, zero Injury rows, and no success status |
| Commit failure | PASS | Deferred constraint trigger failed API route commit; route propagated the error and rolled back; separate session saw zero rows; no success response was returned |
| Concurrent same-Match sync | PASS | Two overlapping sessions returned one `success` and one `lock_conflict`; exactly one Injury and one `SUCCESS` state persisted |
| Independent Match sync | PASS | Two distinct Match IDs reached persistence concurrently and both committed |
| Resource-lock exception recovery | PASS | Persistence exception rolled back; lock was immediately acquirable; same session then completed a successful retry |
| Resource-lock cancellation recovery | PASS | Cancellation propagated; rollback restored session; lock was immediately acquirable; no partial Injury persisted |
| Provider HTTP boundary | PASS | Controlled Provider observed `db.in_transaction() == False`; advisory-lock query occurred later; unknown Player/Team IDs created no master records |
| Final commit/rollback owner | PASS | API route performs final commit/rollback; repository has no commit/rollback; persistence errors propagate to API rollback |
| Required regression gate | BLOCKED | One selected Match transaction regression failed; see below |

### Test command and results

The container image does not include pytest. The PostgreSQL test class was therefore run with Python’s built-in unittest inside `fover_api`, with the test URL built in memory by changing only the database path to `fover_aud02_test`. The updated InjuryService source and test module were staged temporarily under `/tmp` in the API container for execution and removed afterward.

PostgreSQL AUD-02 suite:

```text
Ran 9 tests
OK
```

Regression commands and results:

```text
.\.venv\Scripts\python.exe -m pytest tests/test_injury_migration.py tests/test_injury_repository.py tests/test_injury_provider.py tests/test_injury_service.py tests/test_injury_sync_service.py tests/test_injury_api.py tests/test_injury_sync_api.py -q
100 passed

.\.venv\Scripts\python.exe -m pytest tests/test_resource_lock.py tests/test_admin_allowed_league_authorization.py tests/test_admin_league_registration.py tests/test_transaction_ownership.py -q
34 passed

.\.venv\Scripts\python.exe -m pytest tests/test_player_identity_resolution_service.py tests/test_player_identity_integration.py tests/test_team_identity_resolver_regression.py -q
24 passed

.\.venv\Scripts\python.exe -m pytest tests/test_match_transaction_improvement.py tests/test_match_hybrid_transactions.py tests/test_match_repository_ordering.py tests/test_match_upsert_on_conflict.py -q
19 passed, 1 failed

.\.venv\Scripts\python.exe -m compileall -q app tests
git diff --check
passed
```

The Match failure was `test_sync_daily_fixtures_leaves_commit_and_cache_invalidation_to_outer_owner`, returning `{"success": false, "message": "API error"}`. Its `StaticFixtureClient` stub does not provide the date-query behavior required by the current FixtureProvider. No Match code or test was changed.

### Cleanup and resulting database state

- Test-only triggers and functions: removed.
- Test-owned League, Match, Injury, and sync-state rows: removed by ID.
- Test database after cleanup: 0 test Injury rows, 0 sync-state rows, 0 test Match/League rows; no test triggers remain.
- `fover_aud02_test` was not dropped and remains at the existing migration revision.
- `fover_db` remained unchanged: 0 Injury rows, 2 historical `SUCCESS_EMPTY` sync states, revision `20261118_create_injury_tables`.
- No service restart, schema migration, API-Football request, or role/password change occurred.

### Phase 11 files changed

- [injury_service.py](../app/services/injury_service.py): close the read transaction before provider HTTP.
- [test_injury_postgresql_aud02.py](../tests/test_injury_postgresql_aud02.py): isolated PostgreSQL integration scenarios.
- [.gitignore](../.gitignore): explicitly unignore the new integration test so it is visible to Git.
- This report: Phase 11 evidence and status.

### Phase 11 final status

**Phase 11 snapshot: AUD-02 BLOCKED at that time** because the selected Match regression had not yet been investigated. Phase 12 resolved the test-fixture failure; see the readiness verdict and test results above. The manual Injury sync endpoint was not called over HTTP, configured, or enabled by this phase. Provider snapshot semantics and the historical `SUCCESS_EMPTY` states remain outside this transaction verification.

## 21. Phase 12 — Match regression investigation

### Root cause and minimal correction

The failing assertion was `result["success"] is True` in `test_sync_daily_fixtures_leaves_commit_and_cache_invalidation_to_outer_owner`. The service returned `{"success": false, "message": "API error"}` because the test's `StaticFixtureClient` returned only `response`; the current `FixtureProvider.get_fixtures_by_date()` requires valid `paging.current` and `paging.total` metadata and returns `None` when it is absent. Existing date-provider tests explicitly require this metadata.

This was an incomplete test fixture, not a MatchService regression, provider mapping defect, or transaction ownership defect. Fixture retrieval stopped before database sync processing, so the failing version did not exercise the test's commit/cache assertions. The fixture now supplies a single-page `paging` object and `results` count. The intended assertions were not weakened. No production code, Injury code, or transaction ownership was changed.

### Phase 12 verification

| Command/suite | Result |
|---|---:|
| Exact previously failing Match test | 1 passed |
| `test_match_transaction_improvement.py`, `test_match_hybrid_transactions.py`, `test_match_repository_ordering.py`, `test_match_upsert_on_conflict.py` | 20 passed |
| Injury regression suite | 100 passed |
| Isolated PostgreSQL AUD-02 integration suite on `fover_aud02_test` | 9 passed |
| Resource-lock/Admin/transaction-ownership regressions | 34 passed |
| Player/Team identity regressions | 24 passed |
| FixtureProvider pagination tests | 10 passed |
| `python -m compileall -q app tests` | passed |
| `git diff --check` | passed |

The wider `tests/test_allowed_leagues.py` run had 3 unrelated StandingService failures, described above. It was an exploratory run; no source or test change was made for those failures. The tests failed because one expectation conflicts with current disallowed-league behavior and two test DB fakes do not provide the local League/LeagueSeason identities now required by StandingSyncService.

### Final readiness

**AUD-02: READY FOR FINAL AUDIT.** The AUD-02 PostgreSQL scenarios and required focused regression gates pass. This is not a PASS determination; a separate fresh Injury Integration Audit is still required. Remaining provider snapshot/duplicate semantics, cache recovery limitations, historical empty sync-state interpretation, and the unrelated StandingService test failures must remain visible to that audit.
