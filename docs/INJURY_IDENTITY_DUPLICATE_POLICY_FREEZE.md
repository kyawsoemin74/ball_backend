# Injury Identity and Duplicate Policy Freeze

**Status:** APPROVED POLICY FREEZE  
**Scope:** Documentation and read-only repository readiness assessment  
**Implementation status:** NOT IMPLEMENTED

This document freezes the approved centralized Injury identity and data-handling
policy. It does not implement repository code, database constraints, migrations,
synchronization logic, or provider behavior.

## 1. Objective

This policy defines how centralized Injury records are identified and reconciled:

- one injury record per Player;
- Player ID is the sole Injury identity;
- Match ID is never Injury identity;
- current Injury data is updated in place;
- duplicate records for the same Player are prohibited.

This document is the authoritative policy reference for the future Repository
implementation phase.

## 2. Approved Injury Identity

The approved Injury identity is:

```text
Injury Identity = Player ID
One Player = One Current Injury Record
```

Identity rules:

- The incoming provider Player ID must be valid.
- The provider Player ID must resolve to the canonical local Player identity before
  centralized matching where local resolution is available.
- Player Name is never identity.
- Team ID is never identity.
- Match ID is never identity.
- Injury Type is never identity.
- Injury Reason is never identity.
- Fingerprints, raw payload fields, fixture IDs, and status/type/reason text are
  not replacements for Player identity.

If the same Player ID already exists in the database, the existing Injury record
must be updated. It must not receive an additional record.

## 3. One Player — One Current Injury Record

There must be at most one current Injury record for one Player.

Multiple incoming records for the same valid Player ID in the same provider
snapshot must be consolidated by Player identity. The repository must not create
multiple active records for that Player.

A second local record for the same Player is a duplicate policy violation.

## 4. Data Comparison Policy

Provider data must be compared against the existing centralized record for the
same Player ID.

Comparison fields include the approved injury/availability data, such as:

- availability status;
- provider Injury Type;
- Injury Reason;
- absence category;
- raw/provider payload information retained for audit or mapping;
- Team association when relevant to the approved centralized model.

The exact incoming-versus-stored data comparison is implementation detail, but
Reason or Type changes must not create another Injury record.

## 5. NO-OP Policy

If the incoming data is identical to the existing Player record:

```text
Action = NO-OP
```

The repository must not insert a row. It must not update timestamps or other
mutable fields merely to simulate a change. The existing record remains current.

## 6. UPDATE Policy

If incoming Injury information differs from the existing record:

```text
Action = UPDATE
```

The existing record must be updated in place:

- availability/status changes -> UPDATE;
- Injury Type changes -> UPDATE;
- Reason changes -> UPDATE;
- absence category changes -> UPDATE;
- provider payload changes -> update only the approved stored representation;
- Team association changes -> update according to future centralized schema rules,
  but it does not create a second record.

Old Injury information must not remain as a separate active record.

## 7. DELETE Policy

When a successful and complete provider response no longer contains a Player who
previously had a centralized Injury record:

```text
Action = DELETE
```

The existing record for that Player must be removed from the current Injury
dataset.

Deletion is limited to player absence proven by a complete provider snapshot.
It must not interpret HTTP, transport, parsing, or identity failures as evidence
of removal.

## 8. Provider Response Completeness Safeguard

DELETE is allowed only when all of the following are true:

- the provider request succeeded;
- the payload passed whole-snapshot validation;
- the response is confirmed complete for the provider retrieval scope;
- every retained/omitted Player record is represented safely;
- no malformed or mismatched record exists;
- no valid Player ID was lost due to parsing or identity resolution failure.

Provider/API failures must preserve existing data.

Incomplete or unverified responses must preserve existing data:

- transport failure;
- HTTP error;
- malformed JSON;
- missing `response`;
- invalid response shape;
- fixture mismatch;
- malformed injury item;
- missing or invalid Player ID;
- empty response with unknown completeness;
- HTTP 204 with unknown completeness.

An empty response is not deletion evidence unless completeness is separately
verified.

## 9. Missing Player ID Policy

If an incoming Injury record does not contain a valid Player ID:

```text
Action = SKIP
```

Rules:

- no insert;
- no unresolved record;
- no Player Name fallback;
- no Team-only fallback;
- no Match-ID association;
- no fingerprint-based identity substitution.

Other valid rows in the same response may continue through reconciliation only
after whole-snapshot validation permits the snapshot. Missing identity is handled
as a provider data-safety condition under the approved Phase 1 behavior.

## 10. Duplicate Prevention Policy

Duplicate prevention is based on Player ID only.

No duplicate record may exist for the same Player.

The system must not:

- insert a new record for a different Reason;
- insert a new record for a changed Type or status;
- use fingerprint equality as a substitute for Player identity;
- merge by Player Name;
- merge by Team;
- merge by Match;
- merge by Injury Reason;
- merge by fixture;
- use a database fingerprint unique constraint for identity.

Application-level matching must resolve by Player ID. A database uniqueness rule
is required in the future centralized schema to protect the one-Player/one-record
invariant against concurrent writes.

## 11. Approved Synchronization Behavior

| Scenario | Expected Action |
|---|---|
| New valid Player ID not found in DB | INSERT |
| Existing Player ID, identical incoming data | NO-OP |
| Existing Player ID, changed Injury data | UPDATE |
| Existing Player ID, new Reason | UPDATE |
| Existing Player ID, changed Type/status | UPDATE |
| Player absent from verified complete snapshot | DELETE |
| Provider request fails | Preserve existing data |
| Provider response incomplete/unverified | Preserve existing data |
| Incoming record missing valid Player ID | SKIP |
| Repeated identical provider data | NO-OP |
| Multiple incoming rows for same Player ID | One INSERT or UPDATE; no multiple records |

## 12. Architecture Constraints

The existing architectural boundary remains mandatory:

```text
Provider
  -> Service (Read)
  -> SyncService (Write Orchestration)
  -> Repository (Persistence)
  -> Database
```

Constraints:

- do not introduce Match-based Injury identity;
- do not create Match-specific Injury rows;
- do not create Match-to-Injury relationship tables;
- keep Provider communication in the Provider;
- keep validation and mapping in the Service;
- keep write orchestration in the SyncService;
- keep SQL persistence in the Repository;
- do not alter the approved centralized Player/Team architecture;
- do not modify unrelated modules.

The current Match-based database implementation is legacy/current behavior.
It must not be used as evidence that the approved centralized architecture is
already implemented.

## 13. Database Identity and Uniqueness Implications

### VERIFIED CURRENT SCHEMA

The current `match_injuries` table:

- is named and modeled as Match-owned data;
- contains `local_match_id`;
- contains `provider_fixture_id`;
- contains nullable `local_player_id`;
- contains nullable `provider_player_id`;
- contains `record_fingerprint`;
- has no unique constraint on Player identity;
- has no unique constraint on `(provider, provider_player_id)`;
- has no unique constraint on `local_player_id`;
- has no fingerprint unique constraint;
- has Match, Player, and Team foreign keys.
- has indexes on Match/player and Match/fingerprint, but not a centralized
  one-Player/one-record uniqueness key.

The current schema also permits `local_match_id = NULL` only after the history
protection migration; it does not make Injury data centralized.

The `match_injury_sync_states` table is Match/provider scoped and is scheduling
state, not an Injury record identity mechanism.

### Required future migration implications

The centralized policy requires, in a separate implementation/migration phase:

- canonical Player identity as the stored Injury identity;
- one unique constraint or equivalent centralized uniqueness rule for one Player;
- removal or migration of Match/Fixture ownership from current Injury rows;
- deduplication/migration of existing Player records before enforcing uniqueness;
- preservation of existing historical data unless separately approved to change
  the historical behavior;
- removal of Match ID and fixture ID from the centralized record identity;
- retention of provider and raw payload fields only as data or provenance, not
  identity.

The exact canonical key must be chosen consistently:

- `local_player_id` is the strongest centralized local identity when resolved;
- provider Player identity may be retained for provider mapping;
- database uniqueness should normally protect the canonical local Player key,
  if the centralized schema guarantees non-null canonical identity.

Missing/unknown Player identities must be skipped rather than stored by fallback.

No migration or constraint is created by this freeze.

## 14. Explicitly Out-of-Scope Decisions

The following are excluded from this policy:

- a Match-based Injury identity;
- Match-to-Injury relationship tables;
- Injury history tables;
- automatic expiration or status lifecycle;
- provider omission behavior other than approved verified-snapshot deletion;
- Player/Team master creation;
- stable provider Injury ID assumptions;
- stable fingerprint assumptions;
- provider record cardinality assumptions;
- frontend schema implementation;
- refresh scheduler implementation;
- reconciliation repository implementation;
- database migration implementation;
- test implementation.

## 15. Phase 2 Repository Implementation Prerequisites

Before repository implementation can begin safely, the following must exist:

1. A centralized Injury table or migration that removes Match ownership from
   Injury identity.
2. A canonical non-null or provider-validated Player identity column.
3. A database unique rule protecting one record per Player.
4. Existing Match-based duplicate rows migrated/deduplicated according to the
   approved Player-ID policy.
5. Exact canonical local-versus-provider Player-ID lookup behavior.
6. Verified complete-snapshot semantics for provider removals.
7. Incoming row validation that skips missing/invalid Player IDs.
8. Whole-snapshot validation before any delete operation.
9. Repository operations limited to:

```text
get_by_player_id(player_id)
insert(injury)
update(existing_injury, incoming_data)
delete_by_player_id(player_id)
```

10. Tests covering insert, unchanged NO-OP, changed update, removal only after
    complete snapshot, provider failure preservation, missing Player ID, and
    concurrent duplicate prevention.

No repository method is created or changed by this document.

## 16. Phase 2 Repository Readiness Assessment

### Current schema compatibility

**NOT COMPATIBLE** with the approved centralized Player-ID-only model.

Compatibility gaps:

- Injury identity is currently Match-owned.
- No Player-ID unique constraint exists.
- Fingerprint is mutable and non-unique.
- The table can still contain multiple Injury rows for one Player.
- Player ID can be null.
- Existing indexes do not enforce the centralized invariant.
- Sync state is Match/provider scoped.
- Match-specific data is part of the current record model.

### Required uniqueness constraints

A future centralized migration must establish an approved uniqueness rule that
maps one canonical local or provider Player identity to at most one Injury row.

This freeze does not decide or create a migration-level exact constraint syntax.

### Existing duplicate risks

The current repository and database allow:

- multiple rows for one Provider Player ID;
- identical fingerprint rows;
- distinct fingerprint rows for one Player;
- unresolved/null Player IDs;
- fixture/Match duplication;
- direct repository inserts bypassing synchronization short-circuits.

### Existing Match-based records

Existing `match_injuries` rows are Match-based and must be migrated/deduplicated
before centralized Player-ID uniqueness can be enforced. Match-only or duplicate
Player observations require an explicitly approved migration/deduplication rule.

The existing historical Match FK protection must not be silently altered.

### Repository readiness

The Repository cannot safely implement the approved INSERT / UPDATE / NO-OP /
DELETE policy until the centralized schema and Player-ID uniqueness prerequisite
is delivered.

Conceptually:

- `get_by_player_id(player_id)` cannot guarantee centralized identity in the current schema;
- `insert(injury)` could create duplicate Player records;
- `update(existing_injury, incoming_data)` could update only Match-owned rows;
- `delete_by_player_id(player_id)` could require deleting multiple/ambiguous
  Match-owned rows.

### Remaining blockers

1. Centralized schema/migration is not yet implemented.
2. Canonical local-versus-provider Player identity behavior is not finalized.
3. One-Player uniqueness constraint is absent.
4. Existing Match-based rows require migration/deduplication.
5. Complete provider snapshot semantics remain unverified.
6. Concurrent write protection is not present for the Player-ID invariant.

## 17. Repository Readiness Decision

**REPOSITORY IMPLEMENTATION: NOT READY**
