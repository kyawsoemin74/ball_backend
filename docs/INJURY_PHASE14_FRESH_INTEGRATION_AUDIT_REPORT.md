# Phase 14 — Fresh Injury Integration Audit

## Final Decision

**FAIL — Remediation Required**

The Phase 13 fix rejects fixture-less, fixture-mismatched, and top-level malformed items, and the active sync route does not persist success for empty HTTP 200/204 responses. However, a malformed nested provider record can still be accepted and persisted as a successful snapshot. Separately, the live Match deletion path can cascade-delete Injury history, contrary to the approved retention policy. The manual-sync POST route is already registered and callable by admins; it should not be approved for operational use until these high-severity findings are resolved.

## 1. Executive Summary

The Phase 13 false-success fix is present and mostly integrated. Validation runs before any Injury rows are built, invalid fixture identities reject the whole snapshot, failed attempts are retryable, and provider HTTP runs before the transaction-scoped per-Match lock used for persistence. The active API rolls back on empty/unverified responses and returns HTTP 502 with `sync_status=UNSUPPORTED`.

Two high-severity findings prevent approval:

1. `InjuryProvider._classify_payload` and `InjuryService._provider_record_error` validate the top-level record and fixture identity, but not nested `player` or `team` object types. `prepare_initial_ingestion` silently replaces a malformed nested value with `{}`, builds an unresolved row, and can proceed to durable `SUCCESS`.
2. Both Injury tables reference Match with `ON DELETE CASCADE`. The registered SQLAdmin `MatchAdmin` inherits `can_delete=True`; deleting a Match there can physically delete its Injury history and sync state.

The GET route has a medium architecture deviation: it reads `InjuryRepository` directly instead of using the available `InjuryService.get_injuries`. A completed sync also is not checked against the Match's current provider fixture ID, so a fixture-ID reassignment can leave stale Injury data and be reported as already completed.

## 2. Audit Environment and Database Target

- The API process connection was queried directly using `SELECT current_database(), current_user, inet_server_addr(), inet_server_port()`: `fover_db`, role `user`, host `172.18.0.3`, port `5432`.
- Sanitized API and Worker configuration both point to `postgres:5432/fover_db`.
- The production schema inspection used the `fover_postgres` Docker container and a `BEGIN READ ONLY` transaction, followed by `ROLLBACK`. No production writes or migrations were executed.
- Production Alembic revision: `20261118_create_injury_tables`; repository head: the same revision.
- Production row counts: `match_injuries=0`; `match_injury_sync_states=2`, both `SUCCESS_EMPTY`. These are pre-existing rows and were not modified. The current initial-sync duplicate guard blocks only `SUCCESS`, so these legacy rows do not prevent retry.
- The disposable `fover_aud02_test` database was also inspected read-only: revision `20261118_create_injury_tables`, zero Injury rows, zero sync-state rows, and no other sessions.
- No live API-Football request, Manual Sync request, Match deletion, or scheduler job was executed.

## 3. Phase 13 False-Success Fix Verification

### Verified behavior

- `InjuryProvider._classify_payload` rejects non-dictionary top-level items, missing/invalid fixture identity, and fixture mismatches. It returns no partial `records` list for these cases.
- `InjuryService.prepare_initial_ingestion` rechecks every record's fixture identity before Player/Team lookup or row construction. A response with no records is invalid rather than a complete empty snapshot.
- `InjurySyncService.sync_initial_ingestion` sends invalid provider responses through the existing per-Match lock, revalidates the Match identity, and upserts `FAILED`. The API commits that failure marker; the `SUCCESS` guard allows a later retry.
- Successful record creation and the successful sync-state upsert occur in the same persistence callback and caller-owned transaction. A second `SUCCESS` check occurs inside the lock. The database unique constraint on `(local_match_id, provider)` protects the sync-state key.
- The Service rolls back its Match lookup transaction before making the provider request. The SyncService's resource lock is acquired only after the provider result is available. The route owns commit/rollback; it rolls back on exceptions and non-committing outcomes.
- For HTTP 200 with an empty `response` and HTTP 204, Provider returns `empty`/`no_content`; SyncService maps these to `state=success_empty`, `sync_status=UNSUPPORTED`; the API returns HTTP 502 and rolls back. No Injury row or durable success state is created through the active route.
- A genuine successful initial ingestion persists `SUCCESS`; subsequent calls return `already_completed` without another provider request.

### Finding P14-01 — Nested malformed items can still produce success

- **Severity:** HIGH
- **Status:** FAIL
- **Evidence:** `InjuryProvider._classify_payload` checks that each item is a dictionary and that `fixture.id` is valid, but does not validate the shape of nested `player` or `team`. `InjuryService._provider_record_error` has the same limited validation. In `prepare_initial_ingestion`, a non-dictionary `player` or `team` is replaced with `{}` and a row is still built. For example, an item such as `{"fixture":{"id":9001},"player":"not-an-object","team":{}}` passes fixture validation and can be persisted with unresolved identity and a `SUCCESS` sync state.
- **Test evidence:** Current tests reject a non-dictionary outer item (`[None]`) and fixture errors; they do not test wrong-type nested `player`/`team` values. The Phase 13 PostgreSQL integration test result is historical and does not cover this shape.
- **Exact locations:** `app/providers/injury_provider.py::_classify_payload`; `app/services/injury_service.py::_provider_record_error` and `prepare_initial_ingestion`.
- **Recommended minimal remediation:** Reject the entire snapshot if required nested fields have invalid types before identity lookup or row construction. Continue allowing valid provider objects whose IDs are unknown/unresolved.

### Empty-result contract note

The active API/SyncService path does not persist `SUCCESS` or `SUCCESS_EMPTY` for empty 200/204 responses. The legacy, currently unreferenced `InjuryService.ingest_initial` method does return `sync_status="SUCCESS_EMPTY"` in its in-memory result for `success_empty`; it does not persist that state. Align or remove this result label before adding any caller for that method.

## 4. AUD-03 — Injury History Retention

- **Severity:** HIGH
- **Status:** FAIL
- **Evidence:** The live constraint `match_injuries_local_match_id_fkey` is `FOREIGN KEY (local_match_id) REFERENCES matches(local_match_id) ON DELETE CASCADE`. The ORM model and migration define the same cascade. `match_injury_sync_states_local_match_id_fkey` also cascades. The approved lifecycle design says historical Injury rows are never physically deleted.
- **Operational reachability:** `app/admin.py` registers `MatchAdmin`; runtime inspection confirms inherited `MatchAdmin.can_delete=True` and `MatchAdmin.can_edit=True`. No deletion was performed. Given the database constraint and enabled SQLAdmin delete capability, deleting a Match through the admin UI can physically delete its Injury history and sync state.
- **Schema consistency:** The live database matches the ORM and migration; this is not schema drift. It is an implemented behavior that conflicts with the approved retention policy.
- **Recommended minimal remediation:** Preserve the Match parent (for example, soft-delete/archive it) and prevent physical Match deletion; disable MatchAdmin deletion and change the Injury Match FK to a restrictive policy in a reviewed migration. Preventing only API-level deletes would not protect against database-level deletion.

## 5. AUD-04 — GET API Architecture

- **Severity:** MEDIUM
- **Status:** FAIL
- **Evidence:** `GET /api/matches/{match_id}/injuries` calls `_assert_match_allowed`, then constructs `InjuryRepository` and queries it directly. `InjuryService.get_injuries` exists but is not called by the route. This bypasses the intended Injury API → Service → Repository read boundary. Existing Match APIs use mixed read patterns, but the approved Injury design specifically includes a read Service.
- **Behavior verified:** The route uses the local Match ID, limits results to the requested Match and `api-football`, raises 404 for a missing/disallowed Match through `_assert_match_allowed`, returns an empty `records` list when no Injury rows exist, and performs no provider request or synchronization. `InjuryRecordResponse` does not expose `raw_payload`; it exposes only declared fields.
- **Recommended minimal remediation:** Route the read through `InjuryService.get_injuries` while preserving current Match authorization and response behavior.

## 6. Transaction, Concurrency, and Fixture Identity

### Transaction and concurrency

- **Severity:** INFO
- **Status:** PASS
- **Evidence:** Provider HTTP precedes `run_with_resource_lock`. The lock is a PostgreSQL transaction-scoped advisory lock keyed by local Match ID. Persistence rechecks sync state and Match provider/fixture identity under the lock, then creates Injury rows and upserts `SUCCESS` in the same transaction. On provider validation errors, the same lock/revalidation boundary persists `FAILED`. The API commits only the intended persisted outcomes and rolls back other outcomes or exceptions.
- **Concurrency evidence:** The SyncService performs both an early `SUCCESS` check and a locked `SUCCESS` check; the unique `(local_match_id, provider)` sync-state constraint is present. Phase 13's focused lock/transaction tests passed (historical), and the corresponding regression selection was rerun in this phase.
- No destructive concurrency test was run against `fover_db`.

### Finding P14-02 — Completed sync does not verify current fixture ID

- **Severity:** MEDIUM
- **Status:** FAIL
- **Evidence:** The initial `SUCCESS` fast path in `InjurySyncService.sync_initial_ingestion` returns `already_completed` using the stored sync state's fixture ID before it loads the current Match. `MatchAdmin` is editable by default. If a Match's provider fixture ID is reassigned after a successful ingestion, the old Injury rows remain attached to its local Match ID and the endpoint can still report `already_completed`. No current production Injury rows exist, so no affected record was observed.
- **Recommended minimal remediation:** Compare the stored successful fixture ID with the current Match provider fixture ID before returning `already_completed`; define an explicit re-ingestion/archive policy for identity changes.

## 7. Database and Migration Findings

- **Severity:** INFO
- **Status:** PASS (with AUD-03 exception)
- **Evidence:** Both Injury tables exist at the current revision. The live columns, types, nullability, defaults, check constraints, foreign keys, and indexes match `app/models/injury.py` and `20261118_create_injury_tables.py`.
- `match_injuries` has 20 columns, a primary key, four state checks, Match/Player/Team FKs, and the expected non-unique lookup indexes.
- `match_injury_sync_states` has 13 columns, a primary key, a sync-status check, Match FK, unique `(local_match_id, provider)`, and its status/eligibility index.
- Nullable Player/Team references are consistent with unresolved provider identities. Player and Team FKs are `ON DELETE RESTRICT`; the two Match cascade FKs are documented under AUD-03.
- The schema allows `SUCCESS_EMPTY`; two such legacy rows remain in `fover_db`. The current active flow does not create new ones. No schema drift or migration was found.

## 8. API and Admin Security

- **Severity:** INFO
- **Status:** PASS for access control; manual sync not approved
- **Evidence:** `POST /api/matches/{match_id}/sync/injuries` is mounted through `app.main` and declares `Depends(current_active_admin)`. `current_active_admin` aliases `get_current_active_admin`, which requires an active user and `role == "admin"`. The endpoint accepts a local Match ID, obtains the provider fixture ID through the Match/Service path, and maps provider/validation errors to 502, identity and lock conflicts to 409, and persistence errors to 500.
- The POST route is already registered and is not feature-flagged. It was not invoked in this phase. Application startup starts the notification worker and websocket broker; no Injury synchronization call or Injury scheduler job was found. The existing scheduler source contains no Injury job.
- The GET route has no provider or synchronization side effects. `MatchResponse` is not changed by this audit.

## 9. Tests Executed in This Phase

All commands used `PYTHONDONTWRITEBYTECODE=1` and disabled pytest's cache provider.

- Injury migration/repository/provider/service/SyncService/GET API selection: **100 passed**, 0 failed. Four existing Pydantic deprecation warnings.
- Resource-lock/transaction/Match regression selection: **36 passed**, 0 failed. Seven existing Pydantic deprecation warnings.
- `test_injury_sync_api.py` was not run in this phase because it invokes the POST route. `test_injury_postgresql_aud02.py` was not run because it writes test data and performs scoped cleanup; both were inspected.
- Historical Phase 13 results, not rerun here: 111 Injury unit/API tests passed; 36 transaction/lock/Match regression tests passed; 10 PostgreSQL AUD-02 tests passed with 0 skips against `fover_aud02_test`. The prior report documents the explicit disposable-database assertion and scoped cleanup. These historical results do not cover the nested-malformed case identified above.
- No PostgreSQL write test, live API-Football request, Manual Sync request, migration, or compile step was performed in this read-only phase.

## 10. Remaining Risks and Missing Evidence

1. Nested malformed Player/Team objects remain unvalidated and can lead to durable `SUCCESS`; this is the primary false-success residual.
2. Match deletion can cascade-delete Injury history through the registered admin UI.
3. Fixture-ID reassignment after successful ingestion is not reconciled by the duplicate-success fast path.
4. The GET route bypasses its intended read Service.
5. The current database contains two legacy `SUCCESS_EMPTY` states. They do not block retries, but their provider evidence cannot be reconstructed from current state alone.
6. The current-phase POST/API authorization tests and PostgreSQL write integration tests were not rerun by design. Source was inspected; Phase 13 results are identified separately as historical.

## 11. Files and Runtime Objects Inspected

- Prior reports: `docs/INJURY_INTEGRATION_AUDIT_REPORT.md`, `docs/INJURY_FRESH_INTEGRATION_AUDIT_REPORT.md`, `docs/INJURY_POSTGRESQL_INTEGRATION_AUDIT_REPORT.md`, `docs/INJURY_FALSE_SUCCESS_MINIMAL_FIX_REPORT.md`.
- Design: `docs/INJURY_DATA_STRUCTURE_LIFECYCLE_DESIGN.md`.
- Provider/service/persistence: `app/providers/injury_provider.py`, `app/services/injury_service.py`, `app/services/injury_sync_service.py`, `app/repositories/injury_repository.py`, `app/services/resource_lock.py`.
- Match/API/security/runtime: `app/api/matches.py`, `app/schemas/injury.py`, `app/models/match.py`, `app/models/injury.py`, `app/repositories/match_repository.py`, `app/core/security.py`, `app/api/deps.py`, `app/admin.py`, `app/main.py`, `app/services/scheduler.py`.
- Migration: `alembic/versions/20261118_create_injury_tables.py`.
- Tests reviewed: `tests/test_injury_provider.py`, `tests/test_injury_service.py`, `tests/test_injury_sync_service.py`, `tests/test_injury_sync_api.py`, `tests/test_injury_repository.py`, `tests/test_injury_api.py`, `tests/test_injury_postgresql_aud02.py`, `tests/test_injury_migration.py`, `tests/test_resource_lock.py`, `tests/test_transaction_ownership.py`, `tests/test_match_transaction_improvement.py`, `tests/test_match_hybrid_transactions.py`.
- Runtime objects queried read-only: API/Worker database targets; `alembic_version`; `match_injuries`; `match_injury_sync_states`; their columns, constraints, indexes, and row counts; `fover_aud02_test` revision and row counts.

## 12. Change-Control Confirmation

- No application source code, tests, migration, schema, production data, or configuration was modified.
- No Match or Injury records were deleted or changed.
- No Manual Sync endpoint or live provider request was invoked.
- The only file created by this phase is this audit report.
- `git status --short` and `git diff --check` were captured before and after report creation. Final status differs from the baseline only by this requested report; `git diff --check` is clean. The selected source SHA-256 values match their pre-report baselines exactly.

### Pre-report SHA-256 baseline

| File | SHA-256 |
|---|---|
| `app/providers/injury_provider.py` | `05D849F0D287A1CF57410CCDE4E273DE3AF5774DECA9EA3A6F8B0E365FE3FC5F` |
| `app/services/injury_service.py` | `9596AA1899DE26BDC5E4521419DA943BC637A87A56543137742DA455F9684EC5` |
| `app/services/injury_sync_service.py` | `CBA20CCD832786C483B2FCD7502A5416EED3E3B5BEBFA0124EB9C1164A2C4435` |
| `app/models/injury.py` | `A75E8240C0AFB9D4EC881400EB3DA1AA3FE7C3AE6D8F8E6C93001C8581B2122E` |
| `alembic/versions/20261118_create_injury_tables.py` | `64642A5B7AF1A8CB8EBC787A74C332ECE51F86030E83E948CC3F02C097A75CCB` |
| `app/api/matches.py` | `F990AE00F0FA2DB044628EE14E8F1812B00C6E2E9CC878BB283C75F2F0A173F4` |
| `app/admin.py` | `8A1DFBDAA6D7C18AE954E765E2A45FD781297FD4AFF54607103913AB417526EA` |

