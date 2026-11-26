# Injury System Design Freeze

**Status:** FROZEN APPROVED TARGET DESIGN  
**Implementation status:** NOT IMPLEMENTED  
**Document scope:** Architecture, API direction, reconciliation policy, scheduling policy, and known gaps

This document freezes the approved Injury System target design only. It does not
authorize or describe implementation as complete. No provider request, database
write, migration, scheduler change, API change, or source-code change is made by
this document.

## 1. Design Freeze Status

The Injury System design is frozen for the following approved target:

- Provider -> InjuryService read/preparation -> InjurySyncService write orchestration -> InjuryRepository -> PostgreSQL;
- frontend-ready Injury API data;
- recurring refresh by match timing/status;
- reconciliation of successful provider snapshots without destructive inference;
- existing `match_injuries` as the current-state source;
- existing `match_injury_sync_states` as refresh control state;
- failure-preserving, retryable behavior.

This freeze does not mean the target behavior is currently implemented.

Evidence labels used in this document:

- **VERIFIED CURRENT BEHAVIOR** - confirmed from the existing source, migrations, tests, or database audit;
- **APPROVED DESIGN** - frozen target behavior required for later implementation;
- **UNRESOLVED QUESTIONS** - technical decisions that require separate evidence or approval;
- **FUTURE SCOPE** - explicitly outside the current implementation phase.

## 2. Purpose and Scope

The Injury System provides fixture-specific Player/Team absence information from
API-Football.

The freeze covers:

- existing architecture and implementation gaps;
- the frontend response contract;
- initial synchronization;
- periodic refresh;
- snapshot reconciliation;
- sync-state and retry scheduling;
- data safety;
- database impact boundaries;
- scheduler integration requirements.

The freeze does not authorize:

- source-code changes;
- migrations;
- manual or automatic provider calls;
- database operations;
- new scheduling tables;
- historical-table implementation;
- provider-contract assumptions.

## 3. Existing Architecture

### VERIFIED CURRENT BEHAVIOR

The implemented module has these boundaries:

- `InjuryProvider` is transport-only and calls `/injuries` with fixture-specific provider identity.
- `InjuryService` owns read access and initial-ingestion preparation.
- `InjurySyncService` owns initial write orchestration and resource locking.
- `InjuryRepository` owns SQL reads, initial inserts, and sync-state upserts.
- `MatchInjury` is the current/persisted Injury record model.
- `MatchInjurySyncState` stores per-Match/per-provider sync state.
- `GET /api/matches/{match_id}/injuries` exposes stored Injury records.
- `POST /api/matches/{match_id}/sync/injuries` is an active-admin Manual Sync route.
- Provider HTTP occurs outside the database transaction and resource lock.
- Initial record insertion and sync-state persistence are caller-transaction scoped.

The current database structure includes:

- `match_injuries`;
- `match_injury_sync_states`;
- unique `(local_match_id, provider)` sync-state identity;
- non-unique local Match/provider-player/fingerprint indexes;
- no unique fingerprint or provider fixture/player/team uniqueness on Injury rows;
- Match/Injury `ON DELETE SET NULL`;
- Player/Injury and Team/Injury `ON DELETE RESTRICT`;
- sync-state Match FK `ON DELETE CASCADE`.

The migration history protection was implemented in
`20261119_protect_injury_history_match_fk`: deleting a Match detaches retained
Injury history rather than deleting it.

The current response schema exposes local/provider IDs and provider raw mapping
fields. It does not currently provide a frontend-ready resolved Player name/photo
or Team name/logo by joining canonical Player/Team models.

### Current One-Shot Limitation

The existing `InjurySyncService.sync_initial_ingestion()`:

- returns `already_completed` without provider preparation when sync status is `SUCCESS`;
- describes itself and is implemented as one-shot initial ingestion;
- does not reconcile or update existing records;
- does not refresh after a successful sync;
- does not currently implement scheduler eligibility.

No Injury periodic refresh job was found in the existing scheduler.
`match_injury_sync_states.next_eligible_at` exists and is indexed, but no current
Injury scheduler reads or writes it as refresh scheduling control.

### Existing Reconciliation Limitations

The repository's `create_initial_records()` inserts rows; it does not update or
reconcile existing rows. Identical fingerprints are not merged and no database
fingerprint uniqueness exists. Provider omission does not deactivate or delete
existing records. Those conservative behaviors must be preserved until a later
implementation is explicitly approved.

### Existing Identity Behavior

The current fingerprint combines:

- provider;
- provider fixture ID;
- normalized provider Player ID;
- normalized provider Team ID;
- provider type text;
- provider reason text.

The fingerprint is application-generated, nullable, non-unique, and changes when
provider type or reason text changes. It can support duplicate detection and
diagnostics, but it is not sufficient by itself to serve as a stable reconciliation
identity.

The canonical local identity is resolved independently:

- Player `(provider, provider_id)` to `local_player_id`;
- Team `(provider, provider_id)` to `local_team_id`.

Injury ingestion uses the shared Player identity resolver for exact Provider
identity. When a valid Player identity is not yet in Player Master and the Injury
payload contains sufficient Player data, `PlayerSyncService` creates the Player;
Injury code does not insert Player rows directly or match by name alone. Failed,
invalid, or insufficient identity evidence remains unresolved and retains the
Provider ID when available. Team Master creation remains outside Injury ingestion.
An explicit sync of a previously successful Match also retries unresolved Player
identity mappings without requesting another Provider snapshot.

## 4. Approved Target Architecture

### APPROVED DESIGN

The target remains within the frozen backend architecture:

```text
InjuryProvider
  -> InjuryService (read/preparation)
  -> InjurySyncService (write orchestration)
  -> InjuryRepository
  -> Database
```

Responsibilities:

- `InjuryProvider`: provider transport and response classification only.
- `InjuryService`: validation, provider/local identity mapping, read use, and snapshot preparation.
- `InjurySyncService`: eligibility, reconciliation orchestration, write transaction, sync-state updates, and next-refresh calculation.
- `InjuryRepository`: SQL-only persistence and no provider HTTP.
- API: frontend contract and transaction/HTTP response handling.

The existing resource-lock pattern remains the concurrency boundary. Every
refresh must use the existing caller-owned transaction model.

## 5. Frontend API Contract

### APPROVED DESIGN

The public read API should provide frontend-ready current Injury information.
The concept is one Match response containing sync metadata and resolved Player,
Team, and absence data:

```json
{
  "match_id": 501,
  "sync_status": "SUCCESS",
  "last_successful_sync_at": "2026-11-20T10:30:00+06:30",
  "players": [
    {
      "player": {
        "id": 77,
        "name": "Example Player",
        "photo": "https://example.invalid/player/photo.jpg"
      },
      "team": {
        "id": 33,
        "name": "Example Team",
        "logo": "https://example.invalid/team/logo.png"
      },
      "availability": {
        "status": "CONFIRMED_UNAVAILABLE",
        "provider_type": "Missing Fixture",
        "reason": "Knee Injury",
        "absence_category": "INJURY"
      }
    }
  ]
}
```

Contract rules:

- `match_id` is the canonical local Match ID.
- Sync status and `last_successful_sync_at` describe the local refresh state.
- Player and Team names/photos/logos must be resolved by backend reads.
- `provider_type` is the provider-facing normalized/technical value only when useful
  to the frontend; it must remain clearly separated from availability status.
- `reason` is provider text or its approved normalized presentation.
- `absence_category` is `INJURY`, `SUSPENSION`, `OTHER`, or `UNKNOWN`.
- Availability status is `CONFIRMED_UNAVAILABLE`, `QUESTIONABLE`, or `UNKNOWN`.

The public response must not expose:

- `raw_payload`;
- provider fixture/player/team technical IDs unless a separate approved contract explicitly requires them;
- `record_fingerprint`;
- `identity_state`;
- local database/Injury record IDs;
- provider payload diagnostics;
- mapping/debugging details;
- request exception metadata;
- internal retry/error implementation fields.

The exact Pydantic field names and HTTP envelope remain an implementation decision,
but must implement this concept without requiring frontend identity resolution.

The existing current schema remains current behavior only and must not be
presented as the frozen frontend contract.

### UNRESOLVED QUESTIONS

- Whether sync metadata belongs inside the Match Injury response or as separate read fields.
- Whether unresolved canonical Player/Team identities should omit names/photos or use explicit null fields.
- Whether provider type and provider reason remain public technical strings or use normalized labels.
- Whether the public collection should include only `ACTIVE` records or also explicitly report refresh-preserved inactive state.

## 6. Initial Sync Flow

### APPROVED DESIGN

```text
Manual/automatic trigger
  -> validate local Match/provider fixture identity
  -> InjuryProvider provider request
  -> payload and whole-snapshot validation
  -> Player/Team identity mapping
  -> reconciliation against current local injury records
  -> database persistence
  -> sync-state update
  -> API response
```

Initial Sync must not treat an existing `SUCCESS` as permanent completion. `SUCCESS`
is a successful snapshot outcome, not a one-time lockout.

Manual triggers may remain Admin-only, but later implementation must also support
the approved scheduler trigger without changing the SyncService boundary.

Provider errors, invalid snapshots, and identity failures must not be represented
as successful initial ingestion.

## 7. Periodic Refresh Policy

### APPROVED DESIGN

Refresh eligibility is determined from the Match's canonical kickoff time and
current status:

| Match condition | Refresh interval |
|---|---:|
| More than 24 hours before kickoff | 12 hours |
| Within 24 hours before kickoff | 3 hours |
| Within 6 hours before kickoff | 1 hour |
| Match started or finished | Stop refreshing |

These intervals are frozen and must not be changed by implementation.

`next_eligible_at` is authoritative for scheduler eligibility. A refresh is not
eligible before that timestamp; provider retry rules may move it forward but must
not bypass it.

The scheduler should calculate a fresh next eligibility time after every handled
attempt, based on the current Match timing/status and the retry outcome.

Once a Match is started or finished under the approved policy, refresh stops.
The scheduler must not repeatedly call the provider for that Match.

### UNRESOLVED QUESTIONS

- The exact status set that means “started” and “finished,” including `PST`, `ET`, `BT`, `P`, and suspended states.
- Whether the stop decision is based strictly on status or on status plus kickoff time.
- Where kickoff-time timezone normalization is guaranteed.
- How soon a newly started/finished Match must remove pending work.
- Whether a finished Match can refresh one terminal time or remains permanently stopped.

These are implementation decisions, not reasons to change the approved interval
boundaries.

## 8. Reconciliation Rules

### APPROVED DESIGN

Successful provider snapshots must reconcile against existing `match_injuries`
records for the same local Match/provider fixture.

The reconciliation outcomes are:

- a new provider record -> INSERT;
- a matching existing injury -> UPDATE as needed;
- changed availability -> UPDATE;
- changed provider type or reason -> UPDATE;
- provider request failure -> preserve existing records and sync state as appropriate;
- empty provider response -> preserve existing records;
- provider no longer returning an injury -> do not immediately DELETE or deactivate;
- duplicate provider records -> prevent or deterministically handle them.

A provider omission is not recovery evidence. A disappeared row is not proof that
the injury, suspension, or unavailability ended.

An empty provider response is distinct from a provider failure and must not be
interpreted as a complete snapshot until the provider completeness contract is
verified. Both paths remain conservative and do not delete existing records.

### Reconciliation Identity Strategy

**UNRESOLVED QUESTIONS / NO IMPLEMENTATION APPROVED**

The current fingerprint must not be silently used as a rewritten primary identity
rule.

The current 64-character fingerprint is mutable because it includes
`provider_type_raw` and `provider_reason_raw`. This can cause an availability or
reason change to appear as a different record rather than an update.

A later reconciliation implementation may evaluate a stable composite identity
based on provider namespace, provider fixture ID, provider Player ID, and provider
Team ID. That is only a proposed direction. It must not silently merge:

- different player identities;
- different team identities;
- duplicate legitimate provider rows;
- records without verified provider Player/Team identity.

A stable provider record ID must not be assumed because no such identity is verified.
No database unique constraint or merge rule is approved by this freeze.

The reconciliation implementation must also define:

- which fields identify a match;
- whether duplicate provider rows are legitimate;
- how two colliding rows for the same identity are retained or rejected;
- whether unresolved identity is matchable locally;
- whether an update changes the existing row or creates a new row;
- how `identity_state=COLLISION` is handled.

Only existing `record_fingerprint` values may be reused for compatibility. A new
identity model requires separate approval and migration design.

## 9. Current State vs History

### APPROVED DESIGN

`match_injuries` remains the primary current injury state source.

The freeze does not introduce a history table in this implementation phase.
Historical changes may be considered in a future phase.

Existing historical preservation behavior must not be deleted or redesigned:

- current Match/Injury FK behavior uses `ON DELETE SET NULL`;
- Match deletion detaches Injury history rather than physically cascading it;
- no future refresh reconciliation may bulk-delete historical rows;
- the existing `status` model must retain its meaning and not be silently redefined.

Provider omission must not be implemented as a generic status change or recovery
history transition in this phase.

### FUTURE SCOPE

Append-only historical transitions, recovery/absence resolution, and historical
API views require separate provider semantics and approval.

## 10. Sync State Management

### APPROVED DESIGN

`match_injury_sync_states` remains the refresh control mechanism. It represents
state for one `(local_match_id, provider)` pair.

Target fields and semantics:

- `sync_status`: current durable result/status;
- `last_attempt_at`: latest refresh attempt;
- `last_success_at`: latest validated successful provider snapshot;
- `next_eligible_at`: earliest eligible future refresh time;
- `last_record_count`: valid record count from the latest accepted successful snapshot;
- `last_error_category`: provider or validation failure class;
- `last_error`: sanitized error detail.

The scheduler must read sync state and check:

1. local Match exists and provider identity is unchanged;
2. Match status/timing remains refresh eligible;
3. `next_eligible_at` is absent or due;
4. no existing resource-lock/worker conflict exists;
5. retry eligibility permits the attempt.

The target status model must distinguish at least provider success, provider
failure, invalid snapshot, unsupported/empty response, and identity failure.
Empty and no-content results must remain separate from provider errors.

## 11. Retry and Failure Handling

### APPROVED DESIGN

Temporary provider failures must:

- preserve existing Injury records;
- record a failed or retryable sync outcome;
- update `last_attempt_at`;
- preserve `last_success_at` when a prior success exists;
- classify the error through `last_error_category`;
- set `next_eligible_at` according to the approved retry mechanism;
- remain eligible for retry.

Provider failures include transport failure, HTTP 4xx/5xx, malformed transport
responses, and retryable provider-classified errors. Authentication/quota
responses require classification and approved retry/backoff handling.

The existing backend retry mechanism must remain the source of retry policy.
The Injury implementation must not invent an independent permanent retry table
or override backend conventions.

Invalid payload/snapshot responses must not be treated as success.

Empty/no-content results are not provider failures and must not be treated as
verified complete snapshots. Existing data remains unchanged.

### UNRESOLVED QUESTIONS

- Exact retry backoff sequence and retry limits for Injury failures;
- whether HTTP `Retry-After` participates in `next_eligible_at`;
- whether empty/no-content responses consume normal refresh intervals or enter a special eligibility path;
- whether unsupported/empty states count against an accepted success or remain separate.

## 12. Data Safety Rules

### APPROVED DESIGN

The following rules are frozen:

1. A provider failure must never delete or update existing Injury records.
2. A temporary API failure must not make available Injury information disappear.
3. Existing successful data remains readable during failed refresh attempts.
4. Empty provider responses are separate from provider errors and do not delete existing records.
5. Provider omission does not immediately delete or deactivate existing records.
6. Successful refreshes must use reconciliation, not unrestricted insert.
7. Duplicate prevention or deterministic handling is required before write.
8. Invalid/incomplete snapshots must be rejected whole-snapshot, not partially ingested.
9. Persistence and sync-state changes should remain atomic from the caller-owned transaction.
10. Match, Player, Team, and provider identity must be revalidated before persistence.
11. Raw provider payloads and technical diagnostics are not public API fields.

## 13. Database Impact — Design Only

### VERIFIED CURRENT BEHAVIOR

The existing `match_injuries` and `match_injury_sync_states` tables are sufficient
as a starting point. They currently include the provider/fixture/player/team,
normalized availability/category fields, raw payload, timestamps, sync status,
last attempt/success, record count, error fields, and `next_eligible_at`.

No database migration or schema change is approved by this freeze.

### APPROVED DESIGN

Later implementation may update records only through reconciliation. No migration
is required merely to change refresh behavior.

Any future database change must be separately approved and may include only
changes justified by the reconciliation/scheduler gaps. It must not:

- add a fingerprint unique constraint;
- add a provider fixture/player unique constraint without verified record-cardinality evidence;
- add a history table in this phase;
- change existing Match/Injury history protection;
- introduce another scheduler state table.

### UNRESOLVED QUESTIONS

- Whether additional non-unique reconciliation indexes are needed;
- whether reconciliation fields or attempt identity are needed;
- whether `status=INACTIVE` will become part of a future controlled snapshot-completeness policy;
- whether existing fingerprint/index coverage is sufficient for scale.

## 14. Scheduler Integration — Design Only

### VERIFIED CURRENT BEHAVIOR

The APScheduler worker has existing interval and cron jobs for live matches,
Odds, lineups, events, statistics, H2H, standings, and fixtures, but no Injury
refresh job. The scheduler is implemented in `app/services/scheduler.py`.

### APPROVED DESIGN

A future scheduler integration should:

- determine eligible local Matches and `next_eligible_at`;
- check Match kickoff/status;
- stop started/finished Matches;
- apply one of the three approved pre-kickoff intervals;
- invoke `InjurySyncService` through the existing architecture;
- serialize same-Match work with the existing resource lock;
- persist failure/success sync state transactionally;
- invalidate read-cache only after a successful committed refresh;
- preserve existing records on provider failure or cache failure.

No scheduler file or job is changed by this document.

## 15. Known Gaps

The following gaps are unresolved from source/audit evidence:

1. Current SyncService permanently blocks refresh after `SUCCESS`.
2. No Injury periodic scheduler job or eligibility job exists.
3. No refresh reconciliation/upsert implementation exists.
4. The current fingerprint includes mutable type/reason fields and cannot by itself establish stable reconciliation identity.
5. Duplicate identity/cardinality for `(fixture, player, team)` is not provider-verified.
6. Empty/204 provider completeness semantics remain unverified.
7. The public Injury API is technical rather than fully frontend-ready.
8. It does not yet resolve Player name/photo or Team name/logo in its response contract.
9. The exact started/finished status set and suspended/interrupted status handling are unresolved.
10. Retry backoff and `Retry-After` integration for Injury refresh are not defined.
11. Cache invalidation/recovery behavior for a refresh is not frozen at implementation level.
12. The current read API bypasses `InjuryService` and reads directly through `InjuryRepository`; the target architecture requires the approved read boundary.
13. Existing success/empty/failed state semantics need to distinguish validated success, incomplete empty data, and provider failure.

## 16. Future Phases

The following are explicitly outside this freeze's implementation phase:

- history table implementation;
- provider omission/recovery lifecycle inference;
- stable provider record ID discovery;
- historical Injury API;
- frontend UI changes;
- new database history indexes or constraints;
- automatic Match status classification changes;
- extra retry-state tables;
- provider-contract expansion beyond the fixture-specific Injury snapshot;
- a new public technical mapping/debugging contract.

Future phases require separate design/approval before implementation.

## 17. Frozen Decisions

1. The architecture remains Provider -> Read/Preparation Service -> Write SyncService -> Repository -> Database.
2. `SUCCESS` does not permanently prevent refresh.
3. Refresh intervals are 12 hours, 3 hours, and 1 hour for the approved pre-kickoff windows.
4. Refresh stops after Match start/finish under the approved policy.
5. `next_eligible_at` controls refresh eligibility.
6. New rows insert; existing matching rows update; availability/type/reason changes update.
7. Provider failures preserve existing data.
8. Empty responses do not automatically delete existing records.
9. Missing provider rows do not immediately delete existing records.
10. No duplicate unique/fingerprint merge rule is silently added.
11. `match_injuries` remains current state only.
12. No history table is introduced.
13. Existing historical Match deletion protection is preserved.
14. `match_injury_sync_states` remains the only refresh/sync control mechanism.
15. Public API data must be frontend-ready and exclude raw/technical debugging fields.
16. Current source behavior is not misrepresented as implementation of this target.

## 18. Implementation Readiness Checklist

Implementation is not authorized by this freeze and remains blocked until the
following approved decisions are closed or explicitly treated as implementation
preconditions:

- [ ] Add a periodic scheduler eligibility job or equivalent backend mechanism.
- [ ] Replace permanent `SUCCESS` one-shot behavior with refresh eligibility.
- [ ] Implement reconciliation and stable Match/Player/Team identity matching without inventing provider identity.
- [ ] Define/approve exact started/finished status handling.
- [ ] Define/approve empty and no-content snapshot semantics.
- [ ] Define/approve retry/backoff and `Retry-After` behavior.
- [ ] Change the read API to use the frozen frontend-ready contract.
- [ ] Route frontend reads through `InjuryService` instead of directly constructing repository reads.
- [ ] Ensure public schemas exclude raw payloads, fingerprints, provider technical IDs, and diagnostics.
- [ ] Add focused tests for refresh intervals, eligibility, reconciliation, duplicate handling, failure preservation, and no-delete behavior.
- [ ] Verify `next_eligible_at` updates for success and failure.
- [ ] Confirm cache invalidation occurs only after successful committed refresh or has approved recovery behavior.
- [ ] Verify no source, migration, API, database, or provider change occurs outside separately approved implementation work.
