# Injury Centralized Schema and Migration Audit

**Status:** READ-ONLY AUDIT AND DESIGN  
**Implementation status:** NOT IMPLEMENTED  
**Approved identity policy:** One canonical Player ID = one current Injury record

This document audits the existing Match-based Injury implementation and
recommends a safe transition to centralized Player-based data. It does not
modify the schema, records, migrations, models, repositories, Provider,
SyncService, API, tests, or configuration.

Evidence labels:

- **VERIFIED FACT** - confirmed by source, migration, tests, or read-only database inspection;
- **DESIGN RECOMMENDATION** - proposed design based on verified facts;
- **UNVERIFIED ASSUMPTION** - no project evidence establishes the statement;
- **BLOCKER** - prevents the proposed transition or Repository implementation from proceeding safely.

## 1. Executive Summary

**VERIFIED FACT**

The current implementation is Match-owned rather than centralized:

- The table is `match_injuries`.
- Every Injury row is associated with `local_match_id`.
- Provider retrieval is fixture-specific.
- Sync state is keyed by `(local_match_id, provider)`.
- The Repository reads by local Match ID and inserts initial records.
- The read API is `/api/matches/{match_id}/injuries`.
- The SyncService is explicitly one-shot initial ingestion.

The live database is at Alembic revision
`20261119_protect_injury_history_match_fk`. Read-only inspection found:

- 1 existing Injury row;
- 4 existing sync-state rows;
- 1 current `SUCCESS` sync state;
- 1 current `SUCCESS_EMPTY` sync state;
- 2 current `FAILED` sync states;
- no duplicate existing Player key patterns;
- no existing orphaned Match, Player, or Team foreign keys;
- 1 unresolved existing Injury row where `local_player_id` is NULL;
- provider Player ID `19281` has no corresponding `api-football` Player master;
- provider Team ID `50` resolves to local Team `143`;
- 1590 Player rows exist and none have a missing `provider_id`.

**DESIGN RECOMMENDATION**

The safest transition is:

1. Introduce a new centralized Injury table rather than repurposing
   `match_injuries` in place.
2. Make canonical `local_player_id` non-null and unique.
3. Retain provider identity, Team, Type, Reason, availability/category, payload,
   and timestamps as data fields.
4. Preserve the old Match-based table temporarily for rollback and historical
   compatibility.
5. Migrate only rows that can deterministically resolve to exactly one canonical
   local Player.
6. Quarantine unresolved, missing-Player-ID, and ambiguous duplicate cases.
7. Add the centralized uniqueness constraint only after data migration and
   deduplication are complete.
8. Transition the application and tests only after schema compatibility is proven.

**BLOCKER**

Repository and application implementation cannot safely begin before the
centralized table exists and unresolved existing rows are handled. The current
schema permits multiple rows per Player and no uniqueness protects
`local_player_id`.

## 2. Current Injury Architecture

**VERIFIED FACT**

The source architecture is:

```text
InjuryProvider (/injuries fixture=<provider_fixture_id>)
  -> InjuryService initial snapshot preparation
  -> InjurySyncService initial write orchestration
  -> InjuryRepository
  -> match_injuries
```

Provider, Match, and fixture identities currently control data retrieval.

The current read API does not pass through `InjuryService`; it directly creates
`InjuryRepository` in `app/api/matches.py`.

The current SyncService:

- blocks repeated initial sync when sync status is `SUCCESS`;
- inserts initial records;
- does not reconcile updates;
- does not periodically refresh;
- does not delete provider-omitted records;
- does not currently support centralized Player operations.

## 3. Current Database Schema

**VERIFIED FACT**

### `match_injuries`

The table has:

- primary key `injury_id`;
- `local_match_id` nullable with `ON DELETE SET NULL`;
- `provider`;
- `provider_fixture_id`;
- nullable `record_fingerprint`;
- `identity_state`;
- nullable `provider_player_id`;
- nullable `local_player_id`;
- nullable `provider_team_id`;
- nullable `local_team_id`;
- `provider_type_raw`;
- `provider_reason_raw`;
- normalized `availability_status`;
- normalized `absence_category`;
- JSONB `raw_payload`;
- `status`;
- `first_seen_at`;
- `last_seen_at`;
- `created_at`;
- `updated_at`.

Foreign keys:

- `match_injuries.local_match_id -> matches.local_match_id`, `ON DELETE SET NULL`;
- `local_player_id -> players.player_id`, `ON DELETE RESTRICT`;
- `local_team_id -> teams.team_id`, `ON DELETE RESTRICT`.

Indexes are Match-oriented or Player/Team lookup-oriented:

- `(local_match_id, status)`;
- `(local_match_id, provider_player_id)`;
- `(local_match_id, record_fingerprint)`;
- `local_player_id`;
- `local_team_id`.

There is no unique constraint on:

- `local_player_id`;
- `provider_player_id`;
- `(provider, provider_player_id)`;
- `record_fingerprint`;
- fixture plus Player.

### `match_injury_sync_states`

The sync table is keyed by `(local_match_id, provider)`:

- unique `(local_match_id, provider)`;
- `provider_fixture_id`;
- sync status;
- attempt/success timestamps;
- record count;
- error fields;
- `next_eligible_at`;
- Match FK with `ON DELETE CASCADE`.

This table is operational scheduling state. It is not an Injury identity table.

## 4. Existing Data Risk Analysis

**VERIFIED FACT**

The live Injury table currently contains one row:

| Field | Observed value |
|---|---|
| Injury ID | 1 |
| Local Match ID | 1551 |
| Provider fixture ID | 1557474 |
| Provider Player ID | 19281 |
| Local Player ID | NULL |
| Provider Team ID | 50 |
| Local Team ID | 143 |
| Type | Missing Fixture |
| Reason | Jumpers Knee |
| Status | CONFIRMED_UNAVAILABLE |
| Category | INJURY |
| Activity status | ACTIVE |
| First/last/created/updated | 2026-11-19 |

There are no duplicate live grouping results for a repeated
`local_player_id` or `provider_player_id`.

**DATA RISK**

The live row has a valid provider Player ID but no local Player mapping. It must
not be blindly assigned to a local Player. It is currently an unresolved migration
candidate.

The Provider Team mapping is resolvable:

- provider Team `50` maps to local Team `143`;
- provider Player `19281` has no local Player master row.

**DESIGN RECOMMENDATION**

Unresolved rows should not be deleted or guessed. They require manual
investigation or evidence-backed future Player identity resolution.

### Migration safety categories

**SAFE AUTOMATIC MIGRATION**

- Rows with exactly one non-null canonical `local_player_id`;
- No conflicting duplicate for that Player;
- Data fields and timestamps are complete enough to preserve;
- Match and fixture references are treated as provenance only.

**MANUAL / UNRESOLVED**

- `local_player_id IS NULL`;
- valid Provider Player ID cannot resolve to one local Player;
- missing Provider Player ID;
- duplicate rows for one resolved Player with conflicting content;
- timestamps missing or ambiguous;
- any record whose latest state cannot be determined safely.

No automatic newest-record rule is supported because the current row timestamps
only show observation/record timestamps. Existing values do not prove Provider
replacement or latest content semantics.

## 5. Provider ID vs Local Player ID Analysis

**VERIFIED FACT**

The Player master has:

- integer primary key `player_id`;
- provider namespace;
- string `provider_id`;
- unique constraint `(provider, provider_id)`.

`PlayerRepository.get_by_provider_id(db, provider_id, provider)` is the existing
mapping mechanism. The repository performs exact `(provider, provider_id)`
lookup.

The Injury Service separately resolves Provider Player IDs to
`local_player_id`. It does not create a Player master during Injury ingestion.

**PROVIDER/LOCAL DIFFERENCE**

The live row proves these systems are different:

- provider Player ID: `19281`;
- local Player ID: NULL/unresolved;
- provider Team ID: `50`;
- local Team ID: `143`.

**DESIGN RECOMMENDATION**

The canonical identity must be `local_player_id` in the centralized database
after successful resolution. The Provider Player ID should remain as mapping
provenance.

If canonical resolution is unavailable, the record must be skipped or quarantined.
Player Name must not be used as a fallback.

## 6. Match Ownership Conflict Analysis

| Existing Component | Current Purpose | Centralized Impact | Recommended Action |
|---|---|---|---|
| `match_injuries.local_match_id` | Match ownership and old read scope | Conflicts with Player-only identity | Remove from centralized injury identity; retain temporarily in legacy table |
| `provider_fixture_id` | Identifies source fixture/provider request | Is provenance, not current identity | Retain only as legacy provenance or optional metadata |
| Match/Injury FK | Historical Match relationship | Pulls centralized identity toward Matches | Remove Match FK from new centralized table |
| Match Injury indexes | Match-specific lookup | Do not enforce centralized identity | Replace with canonical Player unique key/index |
| Repository Match reads | Reads records for a Match | Does not return centralized Player records safely | Replace/extend with Player-keyed methods after migration |
| Match Injury API route | Match detail retrieval | Architectural exposure mismatch | Future centralized read can retrieve relevant Injuries by Player/Team relationships |
| Match Sync route | Fixture-oriented initial sync | Not centralized reconciliation | Future sync can collect/submit Provider snapshots centrally, after Player resolution |
| Match sync state | Tracks fixture attempt/scheduling | Operational state only | Not Injury identity; future schema decision may remain Match/snapshot scoped separately |
| Match cache key | Invalidation for Match Injury response | Legacy read-model cache | Remove or replace only in future API transition |

No Match-based component is removed or changed by this audit.

## 7. Approved Centralized Architecture

**VERIFIED POLICY**

The approved architecture requires:

- canonical Player ID as Injury record identity;
- at most one current Injury record per Player;
- no Match-owned current Injury row;
- no Match-to-Injury relationship table;
- INSERT for new canonical Player;
- UPDATE for changed current data;
- NO-OP for identical data;
- DELETE by Player only after verified complete snapshot;
- SKIP for missing/invalid Player ID;
- provider failures preserve existing data.

The Provider and fixture can still originate and scope retrieval, but they must
not define centralized record identity.

## 8. Proposed Target Schema

**DESIGN RECOMMENDATION**

Propose a separate centralized table, for example `player_injuries`.
This table name is a design suggestion only and is not authorized implementation.

| Field | Purpose | Recommendation |
|---|---|---|
| `player_injury_id` | Central surrogate primary key | Retain, although canonical Player should be the unique identity |
| `local_player_id` | Canonical local Player identity | Retain; required; unique; FK to `players.player_id` |
| `provider` | Provider namespace | Retain |
| `provider_player_id` | Provider-to-local mapping provenance | Retain if stable provider identity is available |
| `local_team_id` | Current associated Team | Retain as data, nullable only under canonical Team resolution policy |
| `provider_team_id` | Provider Team provenance | Retain |
| `availability_status` | Normalized availability | Retain |
| `provider_type_raw` | Provider Type | Retain |
| `provider_reason_raw` | Provider Reason | Retain |
| `absence_category` | Normalized category | Retain |
| `raw_payload` | Provider record evidence | Retain |
| `status` | Current/active state | Define only with approved lifecycle policy |
| `first_seen_at` | Initial accepted observation | Retain |
| `last_seen_at` | Latest accepted observation | Retain |
| `created_at` | Local creation | Retain |
| `updated_at` | Local modification | Retain |

Remove from centralized identity, not necessarily from legacy provenance:

- `local_match_id`;
- `provider_fixture_id`;
- mutable `record_fingerprint`;
- Match-specific sync relationship;
- `identity_state` if it cannot represent centralized Player resolution.

The `record_fingerprint` should not be used as primary identity or uniqueness.
It may remain temporarily for migration diagnostics or be removed after its role
is explicitly replaced.

## 9. Existing Data Deduplication Strategy

**SAFE AUTOMATIC MIGRATION**

A record can be migrated automatically only if:

- `local_player_id` is non-null;
- it resolves to exactly one existing local Player;
- no conflicting duplicate row exists for that Player;
- required current data fields are valid;
- the source row does not contain unresolved fingerprint/identity state.

The one live unresolved row cannot be considered safe even though its Provider
Team is resolved. It has no local Player mapping.

**MANUAL / UNRESOLVED**

Unresolved cases require:

- separate review;
- evidence-backed Provider-to-local Player resolution;
- no name-only matching;
- no automatic assignment;
- no deletion.

**UNVERIFIED ASSUMPTION**

For future duplicate candidates, no current timestamp proves which record is the
latest Provider state. `first_seen_at`, `last_seen_at`, `created_at`, and
`updated_at` have similar observation meanings unless provider snapshot semantics
are specified. They must not be used alone to merge conflicting data.

## 10. Migration Options Comparison

### Option A — Modify existing `match_injuries`

**Risks**

- Cannot cleanly remove Match identity;
- existing Match dependencies remain;
- uniqueness migration can reject unresolved duplicates;
- rollback may expose legacy/application mismatch.

**Verdict:** Not recommended for the central model.

### Option B — Rebuild existing table

**Risks**

- data-loss window;
- difficult rollback;
- historical Match data can be destroyed;
- unresolved row handling is harder.

**Verdict:** Not recommended.

### Option C — Create centralized table and transition

**Advantages**

- old table and application compatibility remain temporarily;
- unresolved rows can be quarantined rather than deleted;
- centralized uniqueness can be applied only after safe migration;
- rollback can preserve legacy data.

**Risks**

- dual-write or dual-read ordering must be carefully controlled;
- migration must be idempotent;
- application cutoff/deployment ordering is required.

**Verdict:** Recommended.

### Option D — Archive/discard Match-based rows

**Verdict:** Not recommended. It would discard existing data and conflict with
preservation history unless an explicitly approved retention policy is adopted.

## 11. Recommended Migration Strategy

**DESIGN RECOMMENDATION**

Use a staged new-table migration:

1. Create the centralized table with canonical Player FK and nullable migration
   staging fields if needed.
2. Add a unique index/constraint only after migration deduplication.
3. Map existing rows by existing verified `local_player_id` only.
4. Leave unresolved Player rows in a separate migration/quarantine record or
   leave them in the legacy table without migrating.
5. For one Player with no conflict, copy current information once.
6. For duplicate/conflicting rows, do not guess. Mark/manual-review.
7. Preserve the old table and historical rows until application cutover is
   verified.
8. Add centralized Repository reads/writes after uniqueness exists.
9. Update Sync/Service/API only after the data transition is stable.
10. Remove legacy tables or foreign-key components only in a separate approved
    migration after a validated rollback period.

The live unresolved Player row can remain in legacy storage. It must not be
invented or assigned a local Player during migration.

## 12. Migration Risks

- data loss or accidental deletion;
- duplicate centralized Player rows;
- unresolved Provider-to-local Player IDs;
- false latest-record selection;
- uniqueness constraint rejection;
- downtime while rebuilding indexes;
- application reads/writes split across old and new tables;
- cache invalidation mismatch;
- Match deletion behavior;
- sync-state mismatch;
- rollback after partial cutover;
- reintroducing fingerprint-based identity;
- provider records with missing Player ID.

The migration must be verified in an isolated PostgreSQL database. No
production migration should run for this audit.

## 13. Unique Constraint Strategy

**DESIGN RECOMMENDATION**

The final centralized uniqueness rule should be:

```text
UNIQUE(local_player_id)
```

The exact provider Player-ID uniqueness may optionally enforce provider mapping:

```text
UNIQUE(provider, provider_player_id)
```

The provider uniqueness should be added only if provider Player IDs are guaranteed
non-null and every canonical Player mapping is one-to-one.

The constraint order is:

1. create centralized table;
2. migrate only resolved canonical Players;
3. quarantine unresolved/ambiguous rows;
4. verify zero duplicate `local_player_id` values;
5. apply `UNIQUE(local_player_id)`;
6. verify foreign keys;
7. add application upsert/update methods;
8. cut reads over to centralized storage;
9. verify rollback and legacy fallback.

Do not apply uniqueness to fingerprint, Player Name, Reason, Type, Match, or
fixture.

## 14. Repository Readiness

**VERIFIED FACT**

Existing `InjuryRepository`:

- reads by `local_match_id`;
- inserts initial records;
- upserts sync state;
- flushes data but does not commit;
- has no `get_by_player_id`;
- has no centralized update;
- has no centralized unchanged NO-OP;
- has no centralized delete-by-Player;
- has no reconciliation query independent of Match.

**DESIGN RECOMMENDATION**

After the centralized schema transition, conceptual Repository responsibilities
are:

- `get_by_player_id(canonical_local_player_id)`;
- insert only after Player identity resolution;
- update existing row only on actual data difference;
- return unchanged status without writing;
- delete only by Player after complete-snapshot verification;
- retrieve reconciliations by canonical Player sets.

Repository implementation must not begin until:

- centralized table exists;
- canonical Player is non-null;
- uniqueness is enforced;
- existing duplicates are migrated or quarantined;
- complete-snapshot behavior is separately verified.

**BLOCKER**

The current schema can safely support neither centralized lookup nor centralized
uniqueness. Repository implementation is blocked on schema transition.

## 15. Implementation Dependency Order

The safe dependency order is:

```text
Centralized schema and migration design approval
  -> isolated PostgreSQL migration rehearsal
  -> centralized model/table
  -> data migration/deduplication/quarantine
  -> Player uniqueness enforcement
  -> Repository centralized operations
  -> Provider/Service mapping contract
  -> SyncService reconciliation orchestration
  -> API read transition
  -> cache/sync-state integration
  -> focused migration/unit/PostgreSQL tests
  -> application cutover
```

This differs from the original generic dependency list. Repository work must not
precede schema and migration readiness.

## 16. Unresolved Decisions

1. Exact centralized table name and target revision.
2. Whether `local_team_id` may change independently while identity remains
   Player-based.
3. Whether provider Player ID plus local Player ID can be uniquely mapped.
4. How unresolved legacy Players should be represented during migration.
5. Whether duplicate/conflicting existing records can ever occur in live data.
6. How to select one current value if conflicting rows are found in a future
   migration.
7. Whether `status`, timestamps, and raw payload remain in the centralized table.
8. How `match_injury_sync_states` should relate to centralized snapshot sync
   without becoming Injury identity.
9. Whether the old table is retained permanently for migration history or
   removed after cutover.
10. Rollback deployment boundary and legacy fallback behavior.
11. Provider complete-snapshot semantics and 200-empty/204 behavior.
12. Whether Player master coverage is guaranteed before centralized ingestion.

## 17. Recommended Next Phase

**DESIGN RECOMMENDATION**

The exact next phase should be:

**Centralized Schema Migration Approval and Rehearsal**

Before any Repository implementation:

- approve the centralized table fields and uniqueness rule;
- add no constraints or migrations during the audit;
- define unresolved-row quarantine behavior;
- rehearse migration against an isolated PostgreSQL copy;
- verify duplicate and missing-Player handling;
- verify rollback and legacy table preservation;
- then proceed to Repository implementation.

The next step must not begin automatically.
