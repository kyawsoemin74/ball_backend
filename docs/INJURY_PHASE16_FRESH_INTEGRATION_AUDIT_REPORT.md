# Injury Phase 16 Fresh Integration Audit Report

## 1. Executive Summary

Status: **READY**

The Injury module is technically consistent with its intended one-shot initial-ingestion design. The Phase 15 provider validation and Match-deletion protections were independently verified. The live Docker PostgreSQL database is on the Phase 15 migration head, there are no Injury rows currently, and no data-integrity violations were found.

Manual Sync is ready only for a controlled, single-match verification. It must not be used for automatic polling, repeated provider sync, or broad league/team synchronization.

## 2. Phase 15 Remediation Verification

### AUDIT-01 — Strict provider payload validation

Severity: HIGH

Evidence:

- `app/providers/injury_provider.py`
  - `_classify_payload()` validates that `response` is a list.
  - Each item must contain valid fixture identity.
  - `player` and `team` must be dictionaries.
  - Nested IDs reject booleans, containers, arbitrary objects, empty strings, and nonpositive integers.
  - Provider ID strings are preserved as nonempty strings.
  - The provider appends records only after fixture and nested-object validation passes.
- `app/services/injury_service.py`
  - Performs fixture validation before nested identity validation.
  - Performs a second complete snapshot pass for nested player/team structure.
  - Rows are prepared only after all records pass.
- `app/services/injury_sync_service.py`
  - Invalid preparation returns `FAILED` and persists sync failure under the existing resource lock.
- Tests:
  - `tests/test_injury_provider.py`
  - `tests/test_injury_service.py`
  - `tests/test_injury_sync_service.py`
  - PostgreSQL integration suite

Result: PASS

Nonempty nonnumeric string IDs remain valid. Null IDs and missing nested objects remain unresolved/invalid according to the exact existing contract. `None` nested IDs are not used as identity values.

### AUDIT-02 — Injury history protection

Severity: HIGH

Evidence:

- `app/models/injury.py`
  - `MatchInjury.local_match_id` is nullable.
  - Foreign key target is `matches.local_match_id`.
  - Foreign key action is `ON DELETE SET NULL`.
- `alembic/versions/20261119_protect_injury_history_match_fk.py`
  - Parent is `20261118_create_injury_tables`.
  - Upgrade drops the CASCADE constraint, makes the column nullable, and recreates `SET NULL`.
  - Downgrade blocks restoration if historical rows have a null Match ID.
- Actual Docker PostgreSQL `fover_db` constraint:
  - `ON DELETE SET NULL`
- Disposable PostgreSQL test suite:
  - 11 scenarios passed, including Match deletion preserving the Injury row.

Result: PASS

## 3. Full Injury Architecture Audit

### Provider

`app/providers/injury_provider.py` is a transport and response classifier.

It:

- Requests `/injuries` with `fixture=<provider_fixture_id>`.
- Handles metadata, HTTP errors, malformed JSON, empty responses, missing response fields, and fixture mismatches.
- Does not persist anything.

Finding I16-01, Severity: LOW

- Empty HTTP 200 responses become `success_empty`, not `SUCCESS`.
- The completeness flag remains `unknown`.
- The API currently reports this as `UNSUPPORTED`/HTTP 502.
- Risk: A caller may interpret an HTTP 502 as provider failure, although this is a conservative empty-response outcome.
- Recommendation: Keep current behavior for controlled verification; do not broaden it until provider semantics are confirmed.

### Service

`app/services/injury_service.py` owns validation, fixture/provider identity, snapshot preparation, and Player/Team resolution.

It:

- Rejects unsupported or invalid local/provider Match identities.
- Calls the provider after database transaction rollback, keeping HTTP work outside the lock.
- Does not create Player or Team masters.
- Preserves unknown identities as `UNRESOLVED` and nullable.
- Produces immutable row dictionaries for persistence.

Finding I16-02, Severity: LOW

- `_provider_record_error()` remains available alongside the split fixture/nested validators.
- It is more complete, but the split validators are the actual preparation path.
- Risk: Future changes could use the older combined method and alter validation precedence.
- Recommendation: No change is required before Manual Sync.

### SyncService

`app/services/injury_sync_service.py` is a write orchestrator.

It:

- Checks for existing `SUCCESS` and prevents re-ingestion.
- Uses PostgreSQL advisory locking for initial ingestion.
- Persists failed/invalid preparation states inside the lock.
- Inserts records and sync state together within the caller-owned transaction.
- Rollback is owned by the API route or transaction caller.

Finding I16-03, Severity: INFORMATIONAL

- Lock release occurs through transaction scope and callback exit logging.
- The API commits or rolls back after the synchronization result.
- This matches the current transaction ownership design.

### Repository

`app/repositories/injury_repository.py`:

- Validates initial rows.
- Inserts and flushes records with `db.add_all`.
- Uses PostgreSQL `ON CONFLICT` for sync state upsert.
- Does not perform provider HTTP calls.
- Does not create Player or Team records.

Finding I16-04, Severity: MEDIUM

- `create_initial_records()` validates and adds all rows, but duplicate protection is process fingerprint state rather than a database uniqueness constraint.
- Concurrent Sync requests are advisory-lock serialized, and the existing `SUCCESS` check prevents re-ingestion.
- Risk: Direct repository callers could insert duplicates without the sync-state or resource-lock guard.
- Recommendation: No change is needed for the controlled Manual Sync path; repository use should remain through InjurySyncService.

## 4. Database State Audit

Production target:

- `fover_db`
- Current Alembic revision: `20261119_protect_injury_history_match_fk`

Current live Injury counts:

- `match_injuries`: 0
- `match_injury_sync_states`: 2
- Sync states:
  - `FAILED`: 1
  - `SUCCESS_EMPTY`: 1
- Historical Injury rows: none
- Duplicate fingerprints: 0
- Duplicate sync states: 0
- Sync states missing Matches: 0
- Injury records missing Matches: 0
- Success states with zero records: 0
- Invalid provider fixture IDs: 0
- Orphaned/invalid identity values: not applicable because no Injury rows exist

Finding I16-05, Severity: LOW

- One live sync state is `FAILED` and one is `SUCCESS_EMPTY`.
- Neither state has an associated Injury row.
- Risk: These states indicate previous attempts but do not represent an integrity failure.
- Recommendation: Inspect individual Match IDs before the first Manual Sync to confirm they are the intended test Match(s).

## 5. Data Integrity Findings

Live constraints and indexes agree with the model:

- Match/Injury FK: `ON DELETE SET NULL`
- Player/Injury FK: `ON DELETE RESTRICT`
- Team/Injury FK: `ON DELETE RESTRICT`
- Sync-state Match FK: `ON DELETE CASCADE`
- Unique constraint: `(local_match_id, provider)` on sync states
- Injury records have no duplicate fingerprint unique constraint
- Match/Injury historical index coverage exists

Finding I16-06, Severity: MEDIUM

- Historical Injury rows with `local_match_id = NULL` are retained but cannot be retrieved through the existing local-Match GET route.
- The Match deletion protection is preserved, but historical lookup is not exposed separately.
- Risk: History remains physically preserved but may be inaccessible by future user-facing history APIs.
- Recommendation: This is outside the controlled Manual Sync scope; do not alter it during this verification.

Finding I16-07, Severity: INFORMATIONAL

- `match_injuries.local_match_id` is nullable in PostgreSQL.
- `InjuryRecordResponse.local_match_id` is declared nonnullable.
- The current GET route filters on a non-null local Match ID, so it will not serialize orphaned history rows.
- Risk: No public response inconsistency for attached records; orphaned rows are intentionally historical and detached.

## 6. API Audit

### GET

Endpoint:

- `GET /api/matches/{match_id}/injuries`

Evidence:

- Uses `match_id` as the local canonical Match ID.
- `_assert_match_allowed()` resolves the allowed local Match.
- Calls `InjuryRepository.get_by_local_match_id`.
- Returns an empty `records` list for no stored records.
- Missing Match returns 404.
- Response excludes raw provider payload.

Result: PASS

Finding I16-08, Severity: LOW

- The GET route does not expose detached historical records whose `local_match_id` is NULL.
- This is consistent with the route's attached-Match contract.
- Risk: Only future history navigation could be affected.

### Manual Sync

Endpoint:

- `POST /api/matches/{match_id}/sync/injuries`
- Protected by `current_active_admin`.

Evidence:

- `match_id` is used as local ID.
- Stored `provider_fixture_id` is used for `/injuries`.
- Provider request is made outside the persisted-lock callback transaction in `prepare_initial_ingestion`.
- Existing `SUCCESS` prevents re-ingestion.
- Invalid and provider failures return retryable/explicit outcomes.
- No scheduler or automatic sync is activated.

Result: PASS for controlled single-Match Manual Sync

Finding I16-09, Severity: MEDIUM

- The route returns 502 for provider or malformed response outcomes.
- Invalid snapshots persist `FAILED` and remain retryable.
- Risk: External caller automation could repeatedly retry quickly.
- Recommendation: For the controlled test, invoke once, inspect the response/state, and do not run polling or repeated bulk sync.

## 7. Transaction and Concurrency Audit

Evidence:

- Provider HTTP request occurs during `prepare_initial_ingestion` after an initial `db.rollback()`.
- `run_with_resource_lock()` acquires a PostgreSQL transaction-scoped advisory lock.
- Record insertion and sync-state upsert occur in the caller-owned transaction.
- API route commits success and failed ingestion states as designed.
- API route rolls back `success_empty` and lock/persistence outcomes according to current code.
- Duplicate initial Sync is prevented by existing `SUCCESS` state.

Finding I16-10, Severity: LOW

- The `success_empty` branch does not persist a sync state because the route rolls back and the service returns `UNSUPPORTED`.
- Risk: Retry behavior is not blocked by a persisted empty state.
- Recommendation: Correct for the current conservative initial-ingestion design.

Finding I16-11, Severity: INFORMATIONAL

- Concurrent Sync is serialized by the same local-Match resource identity.
- PostgreSQL integration tests passed concurrency and lock-recovery scenarios.

## 8. Sync State Machine Audit

Current states in model/repository:

- `PENDING`
- `SUCCESS`
- `SUCCESS_EMPTY`
- `FAILED`
- `UNSUPPORTED`
- `IDENTITY_ERROR`

Actual code:

- Initial state is not automatically inserted by the sync path.
- Existing `SUCCESS` blocks re-ingestion.
- `SUCCESS` is written after record insertion and sync-state upsert.
- `FAILED` is written for provider or invalid-response preparation.
- `IDENTITY_ERROR` is used for invalid/changed Match identity.
- `SUCCESS_EMPTY` is a preparation state, not a persisted repository state.
- The repository may also persist `UNSUPPORTED` in API tests; it is an accepted model/repository status.

Finding I16-12, Severity: INFORMATIONAL

- No `RUNNING` state is implemented.
- Existing live states are only `FAILED` and `SUCCESS_EMPTY`.
- Risk: No intermediate runtime state is visible while provider/lock operations run.
- Recommendation: No change before Manual Sync.

## 9. Identity Resolution Audit

Evidence:

- Local Match ID is used for database and API identity.
- Provider fixture ID is used for `/injuries`.
- Existing Player/Team repositories resolve local identities when provider identities match.
- Unknown identities remain provider IDs with nullable local IDs and `UNRESOLVED`.
- Injury ingestion does not call Player or Team master creation.
- Provider IDs are retained on each record.

Finding I16-13, Severity: INFORMATIONAL

- Duplicate provider rows can have the same fingerprint and remain separate records with `COLLISION` identity state.
- Risk: This does not create Master entities or fail unknown identities.

## 10. Migration and Deployment Audit

Repository:

- Alembic head: `20261119_protect_injury_history_match_fk`
- Parent: `20261118_create_injury_tables`

Live Docker app database:

- Alembic revision: `20261119_protect_injury_history_match_fk`
- Container runtime agrees with repository head.

Host fallback nuance:

- `alembic.ini` fallback is only an old local URL; with no `DATABASE_URL`, host Alembic showed `20261009_odds_retry_state`.
- This is not the Docker app database and must not be used for deployment verification.

Finding I16-14, Severity: MEDIUM

- Host Alembic fallback and container-runtime database targets differ.
- Risk: Operators could inspect or migrate the wrong database from the host.
- Recommendation: For deployment checks, use the API/container `DATABASE_URL` target and verify `fover_db` first. No migration is pending for the live Docker database.

## 11. Test Evidence

Freshly executed:

- Safe Injury Provider/Service/Sync/API/Repository/Migration suite: 142 passed.
- Disposable PostgreSQL suite: 11 passed.
- `compileall`: passed.
- `git diff --check`: passed.
- PostgreSQL suite was run only against `fover_aud02_test`.
- Production was not modified.

Not executed:

- Live provider request.
- Live Manual Sync endpoint.
- Scheduler or automatic synchronization.
- Production write tests.

## 12. Remaining Risks

1. Manual Sync will make a real provider request only when explicitly invoked.
2. Empty provider responses are not proven complete and are returned as `UNSUPPORTED`.
3. Historical rows detached by Match deletion are retained but only available outside the attached-Match GET route.
4. Direct repository usage could bypass the sync-state/advisory-lock guard.
5. Host Alembic fallback can point to a stale local URL.

## 13. Severity Classification

- CRITICAL: none
- HIGH: none
- MEDIUM:
  - I16-04 repository uniqueness/guard boundary
  - I16-06 detached history API visibility
  - I16-09 repeated/manual retry automation risk
  - I16-14 host/container Alembic target mismatch
- LOW:
  - I16-01 empty snapshot semantics
  - I16-02 duplicate combined validator
  - I16-05 live failed/empty sync states
  - I16-08 detached history not returned by Match GET
  - I16-10 unsupported empty-state persistence
- INFORMATIONAL:
  - I16-03 lock scope
  - I16-07 orphaned response schema distinction
  - I16-11 concurrency behavior
  - I16-12 missing RUNNING state
  - I16-13 identity collision behavior

## 14. Manual Sync Readiness Verdict

**READY**

No unresolved High or Critical issue prevents a controlled single-Match Manual Sync verification.

The module has:

- Strict provider snapshot validation.
- Atomic persistence under caller-owned transaction and resource lock.
- Retryable failed outcomes.
- Duplicate protection against existing `SUCCESS`.
- Admin authorization.
- Correct local-Match/provider-fixture identity separation.
- Verified `SET NULL` Match deletion behavior.
- Verified live migration revision in Docker.
- Passing unit/API and disposable PostgreSQL suites.

Controlled next step:

- Select one local Match.
- Confirm it belongs to the active allowed-league list.
- Confirm its stored provider fixture ID.
- Invoke Manual Sync once.
- Inspect response, sync state, record count, and database row.
- Do not run broader sync, repeated polling, scheduler activation, or provider automation.
