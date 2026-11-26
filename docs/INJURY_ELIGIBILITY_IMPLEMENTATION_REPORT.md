# Injury Eligibility Implementation Report

## 1. Executive Summary

The shared Injury Sync eligibility policy was implemented for both Automatic
Sync and Manual Sync. Existing sync states now require a stored,
non-NULL `next_eligible_at` to be due before provider work can begin.

The implementation also blocks invalid sync states before claim acquisition,
provider preparation, identity recovery, and historical reconciliation.

No database migration or database record repair was performed.

## 2. Exact Files Changed

- `app/services/injury_sync_service.py`
- `app/repositories/injury_repository.py`
- `tests/test_injury_sync_service.py`
- `tests/test_injury_repository.py`

No API, scheduler, provider, model, migration, or Frozen Module implementation
files were changed.

## 3. Defects Fixed

### Defect A: Manual Sync bypasses invalid-state restrictions

Fixed in `InjurySyncService._is_attempt_due()` and
`InjurySyncService.sync_initial_ingestion()`.

The shared service now blocks:

- `UNSUPPORTED`
- `IDENTITY_ERROR`
- `FAILED` with NULL `next_eligible_at`
- `SUCCESS` with NULL `next_eligible_at`
- `SUCCESS_EMPTY` with NULL `next_eligible_at`
- Future stored eligibility timestamps
- Active claims

Blocked decisions return `retry_scheduled` and do not acquire a claim or call
provider-related, identity-recovery, or reconciliation logic.

### Defect B: `next_eligible_at` was not authoritative

Fixed in `_is_attempt_due()` and
`InjuryRepository.get_due_refresh_match_ids()`.

The successful-state refresh fallback based on
`last_success_at + refresh_interval` was removed. Existing states use only:

```text
next_eligible_at IS NOT NULL
AND next_eligible_at <= now
```

`next_refresh_at()` remains used after successful provider persistence to
calculate and store the next eligibility timestamp.

### Defect C: Eligibility checking mutated state

Fixed in `sync_initial_ingestion()`.

The former blocked-SUCCESS branch recalculated and optionally updated
`next_eligible_at` and recovered unresolved player identities. Eligibility
checks no longer update scheduling fields or perform identity recovery.

## 4. Shared Eligibility Policy and State Matrix

| Existing state | Claim | Stored timestamp | Result |
|---|---|---|---|
| No state | None | NULL | Initial ingestion eligible |
| `SUCCESS` | None | Future | Block |
| `SUCCESS` | None | Due | Eligible |
| `SUCCESS` | None | NULL | Block |
| `SUCCESS_EMPTY` | None | Future | Block |
| `SUCCESS_EMPTY` | None | Due | Eligible |
| `SUCCESS_EMPTY` | None | NULL | Block |
| `FAILED` | None | Future | Block |
| `FAILED` | None | Due | Eligible |
| `FAILED` | None | NULL | Block |
| `UNSUPPORTED` | None/Any | Any | Block |
| `IDENTITY_ERROR` | None/Any | Any | Block |
| `PENDING` | Active/future | Future | Block |
| `PENDING` | Active | NULL | Stale reclaim allowed |
| `PENDING` | Expired | Due/NULL | Reclaim allowed |
| Any valid state | Active | Future | Block |
| Fixture changed | Old active claim | Any | Block |
| Fixture changed | No active claim | Valid due timestamp | Eligible |

Fixture identity changes remain protected by the existing claim and persistence
fencing. They cannot bypass invalid statuses or future/NULL eligibility.

## 5. Authoritative `next_eligible_at` Behavior

The repository candidate query no longer contains:

- `scheduled_refresh`
- `next_window_boundary`
- `least(...)`
- A success due override based on `last_success_at`

SUCCESS and SUCCESS_EMPTY candidates now require a non-NULL stored timestamp
that is less than or equal to the execution time.

FAILED records require the same due-time guard. FAILED/NULL remains excluded.

## 6. Atomic Claim Protection

`InjuryRepository.claim_sync_attempt()` was strengthened so the PostgreSQL
`ON CONFLICT` upsert rechecks:

- Valid status
- No active claim
- Stored due timestamp
- Expired or NULL PENDING lease
- Fixture identity change conditions

The existing behavior is preserved:

- 2-minute claim lease
- UUID `claim_token`
- Fixture identity fencing
- Claim-token-fenced success/failure persistence
- Atomic one-owner claim acquisition

For an active non-expired claim, no claim update is returned.

## 7. Test Commands and Exact Results

Focused suite:

```text
python -m pytest tests/test_injury_sync_service.py \
  tests/test_injury_repository.py \
  tests/test_injury_sync_api.py \
  tests/test_scheduler_runtime.py -q
```

Result:

```text
91 passed, 4 warnings
```

Complete relevant Injury and scheduler suite:

```text
python -m pytest tests/test_injury*.py \
  tests/test_scheduler_runtime.py -q
```

Result:

```text
208 passed, 11 skipped, 4 warnings
```

The 11 skips are the PostgreSQL AUD02 scenarios. `compileall` also passed for
all changed Python modules.

## 8. PostgreSQL AUD02 Test Status

**NOT RUN**

`INJURY_AUD02_TEST_DATABASE_URL` is not configured and no isolated
`fover_aud02_test` database was available. The existing development database
was not used for tests.

## 9. Regression Results

The relevant unit and regression suite passed. Added coverage includes:

- Future and due SUCCESS
- Future and due SUCCESS_EMPTY
- FAILED future, due, and NULL
- UNSUPPORTED
- IDENTITY_ERROR
- Active PENDING claims
- Fixture-change invalid-state protection
- Blocked attempts do not call claim or provider preparation
- Blocked decisions do not mutate timestamps or sync fields
- Existing retry, claim lease, and stale claim tests

## 10. Remaining Limitations or Unresolved Risks

- PostgreSQL-specific claim-race behavior was not executed against an isolated
  PostgreSQL test database.
- Historical FAILED/NULL, SUCCESS/NULL, and SUCCESS_EMPTY/NULL records are
  intentionally unchanged.
- No runtime container restart or deployment was performed.

## 11. Safety Confirmation

- No migration was created or executed.
- No database record was inserted, updated, deleted, or truncated.
- No provider API request was made.
- No manual sync or scheduler job was triggered.
- No container restart, rebuild, deployment, or environment change occurred.

## 12. Acceptance Criteria

| Criterion | Status |
|---|---|
| Automatic and Manual Sync share one eligibility policy | PASS |
| `next_eligible_at` is authoritative | PASS |
| Future timestamps cannot bypass refresh interval logic | PASS |
| NULL SUCCESS/SUCCESS_EMPTY/FAILED timestamps remain blocked | PASS |
| UNSUPPORTED and IDENTITY_ERROR remain blocked | PASS |
| Blocked attempts do not claim or prepare provider work | PASS |
| Blocked decisions do not mutate scheduling state | PASS |
| Fixture changes cannot bypass invalid state restrictions | PASS |
| Atomic claim acquisition respects eligibility | PASS at source/test level; PostgreSQL race execution NOT VERIFIED |
| Lease, fencing, retry, cache, and snapshot behavior preserved | PASS at source/regression level |
| Relevant focused and regression tests pass | PASS |
| No migration or unrelated architecture change introduced | PASS |
