# Fixture-Specific Injury and Suspension Data Structure & Lifecycle Design

**Status: DESIGN FINALIZED WITH RESTRICTIONS — ADDITIONAL EVIDENCE REQUIRED**

This is the pre-implementation lifecycle design record. The subsequently
approved implementation is intentionally narrower: it refreshes fixture
observations without marking omitted records inactive or recovered. Provider
omission is still not treated as proof of recovery. See
[`INJURY_SYSTEM_IMPLEMENTATION_PLAN.md`](./INJURY_SYSTEM_IMPLEMENTATION_PLAN.md)
for the current implementation scope and migration status.

## 1. Verified API Contract

### Evidence classification

Official API-Football documentation could not be read because the official
documentation URLs returned HTTP 403. The following endpoint facts are therefore
separated from authoritative provider behavior:

| Finding | Evidence status | Design consequence |
|---|---|---|
| `GET /injuries` exists and supports `fixture` | THIRD-PARTY EVIDENCE: a public OpenAPI v3.9.3 mirror and public integrations match the official endpoint path. | The Injury provider may call `/injuries` with `params={"fixture": provider_fixture_id}`. |
| Filters include `league`, `season`, `fixture`, `team`, `player`, `date`, `ids`, and `timezone` | THIRD-PARTY EVIDENCE: public API-Sports/OpenAPI-derived contracts list these parameters. | The implementation for this feature uses only `fixture`; other filters are out of scope. |
| `ids` is a fixture batch filter with a maximum of 20 | USER-PROVIDED / THIRD-PARTY evidence; official live verification unavailable. | Fover does not use batch injury retrieval initially. |
| At least one filter is required | THIRD-PARTY EVIDENCE. | `/injuries` is never called without a fixture or other supported filter. |
| Provider data is available from April 2021 | USER-PROVIDED, UNVERIFIED by official live documentation. | Pre-April fixtures are not eligible based on provider coverage assumptions. |
| Update frequency is every 4 hours and daily calls are recommended | USER-PROVIDED / THIRD-PARTY OpenAPI evidence. | The application policy below is independent and more conservative. It must not depend on this cadence for correctness. |
| Response record fields include `player.id`, `player.name`, `player.type`, `player.reason`, `team.id`, `fixture.id`, `fixture.date`, `league.id`, and `league.season` | THIRD-PARTY EVIDENCE; field access is consistent across a public provider schema/crawl and public integrations. Player name/photo are not required for the minimum table. | Persist player ID, team ID, fixture ID, type, reason, and raw record; retain name only if explicitly present and validated. |
| The third-party static example includes `player.photo`, `team.name/logo`, fixture `timezone/timestamp`, and league `name/country/logo/flag` | THIRD-PARTY EVIDENCE ONLY. | These are not normalized Fover identity fields and are retained in `raw_payload` only. |
| `player.type` uses availability states including `Missing Fixture` and `Questionable` | THIRD-PARTY EVIDENCE. Official live verification unavailable. | Store the provider value separately and normalize only to documented, tested Fover states. |
| `Missing Fixture` means the player will not play; `Questionable` means uncertainty | THIRD-PARTY EVIDENCE. | Candidate normalization: `MISSING_FIXTURE -> CONFIRMED_UNAVAILABLE`, `QUESTIONABLE -> QUESTIONABLE`, unknown -> `UNKNOWN`. No inference is made from other fields. |
| Injury, suspension, illness, red-card, and coach/fitness reasons may appear in `player.reason` | THIRD-PARTY EVIDENCE; not an exhaustive official enumeration. | `provider_reason_raw` remains exact text. No reason word is treated as a guaranteed provider category. |
| A player can have multiple provider records for one fixture | UNKNOWN. Public third-party code reports multiple-source duplicates, but no official cardinality guarantee was found. | No database unique constraint is finalized on player identity. A provisional non-unique reconciliation index is allowed, but duplicate handling must not merge different records without provider verification. |
| Multiple different players can appear for one fixture | THIRD-PARTY EVIDENCE: a static third-party response example contains separate player IDs for one fixture. | The row model is fixture/player/team scoped and supports multiple distinct players. |
| Empty response means a complete snapshot | UNKNOWN. A provider-contract transcription lists 204, but no `/injuries` live/official example establishes 200-empty versus 204 semantics. | Empty success is recorded only as successful and empty. Existing records are preserved and are not marked resolved/recovered. |
| Endpoint response proves that a prior absence ended | UNKNOWN. | A disappeared record is never classified as recovery or absence resolution. |
| `204 No Content` is a valid result | THIRD-PARTY CONTRACT TRANSCRIPTION: `/injuries` lists 204 among response codes, but exact trigger and payload semantics are not live-verified. | HTTP 204 is not treated as a successful empty `/injuries` response until explicitly validated. |
| `timezone` changes absence identity | UNKNOWN; the parameter is listed by a third-party contract. | It is not sent by the fixture-specific request in the initial design. |

One public provider response model lists:

```text
response[]:
  player:
    id
    name
    photo
    type
    reason
  team:
    id
    name
    logo
  fixture:
    id
    timezone
    date
    timestamp
  league:
    id
    season
    name
    country
    logo
    flag
```

This structure is **THIRD-PARTY EVIDENCE**, not official confirmation of
nullability or an exhaustive schema. The provider envelope is normally
`get`, `parameters`, `errors`, `results`, `paging`, and `response`, but the
specific `/injuries` envelope must be validated against an actual successful
provider response before implementation.

## 2. Evidence and Unresolved Questions

### Verified Fover facts

- [`Match`](/D:/fover_backend/app/models/match.py) separates `local_match_id`,
  `provider_fixture_id`, and `provider`.
- [`MatchRepository.get_by_provider_fixture_id`](/D:/fover_backend/app/repositories/match_repository.py)
  is the provider-scoped reverse lookup.
- [`PlayerRepository.get_by_provider_id`](/D:/fover_backend/app/repositories/player_repository.py)
  resolves `(provider, provider_id)`.
- [`TeamRepository.find_by_provider_identity`](/D:/fover_backend/app/repositories/team_repository.py)
  resolves `(provider, provider_id)`.
- Existing scheduler/API callers own commits and rollback.
- No Injury provider, model, repository, service, sync service, cache, API route,
  or scheduler exists today.

### Remaining provider questions

1. Exact `/injuries` field list, nullability, and player name/photo fields.
2. Whether `player.type` is always availability or can be an injury/suspension
   category in some payload versions.
3. Whether a stable provider absence-record ID exists.
4. Whether multiple rows for the same player/fixture are legitimate.
5. Whether the `response[]` list is a complete current snapshot for a fixture.
6. Whether a missing player row proves resolution/recovery.
7. Whether an empty `response` always means a successful, complete empty
   report or can mean unsupported/partial coverage.
8. Whether 204 is valid for `/injuries` and whether it has special semantics.
9. Real provider update schedule and HTTP result behavior.

Until these are answered, the design uses only the provider-neutral fields
and never infers deletion or recovery.

## 3. Final Data Model

### 3.1 `match_injuries`

Purpose: latest fixture-specific absence observations accepted from a
successful provider response. It is not a player career-history table.

| Column | SQL type | Nullable | Purpose and source |
|---|---|---|---|
| `injury_id` | Integer | No | Fover surrogate primary key. |
| `local_match_id` | Integer | No | FK to `matches.local_match_id`. |
| `provider` | String(50) | No | Provider namespace; initial value `api-football`. |
| `provider_fixture_id` | Integer | No | Provider fixture ID retained for traceability. |
| `record_fingerprint` | String(64) | Yes | Latest deterministic application fingerprint; null for an identity that cannot be fingerprinted safely. |
| `identity_state` | String(20) | No | `RESOLVED`, `UNRESOLVED`, or `COLLISION`. It indicates fingerprint matching confidence, not provider identity correctness. |
| `provider_player_id` | String(100) | Yes | Exact provider Player ID; may be null if a malformed/legacy provider payload lacks it. |
| `local_player_id` | Integer | Yes | FK to `players.player_id`, only when exact resolution succeeds. |
| `provider_team_id` | String(100) | Yes | Provider Team ID; separate from local Team identity. |
| `local_team_id` | Integer | Yes | FK to `teams.team_id`, only when exact resolution succeeds. |
| `provider_type_raw` | String(255) | Yes | Exact `player.type` text. |
| `provider_reason_raw` | Text | Yes | Exact `player.reason` text. |
| `availability_status` | String(30) | No | Fover normalized current availability: `CONFIRMED_UNAVAILABLE`, `QUESTIONABLE`, or `UNKNOWN`. |
| `absence_category` | String(30) | No | Fover normalization: `INJURY`, `SUSPENSION`, `OTHER`, or `UNKNOWN`. |
| `raw_payload` | JSONB | No | Exact latest provider record object; no synthetic provider-envelope or inferred-recovery fields. |
| `status` | String(10) | No | `ACTIVE` or `INACTIVE`. It means presence in the latest verified fixture snapshot only; it does not mean medically recovered or clinically resolved. |
| `first_seen_at` | DateTime(TZ) | No | First successful observation. |
| `last_seen_at` | DateTime(TZ) | No | Latest successful snapshot that contained the record. |
| `inactive_at` | DateTime(TZ) | Yes | Set when a verified complete snapshot omits the record. Cleared when the record becomes ACTIVE again. |
| `consecutive_missing_count` | Integer | No | Number of distinct consecutive verified complete snapshots in which this record was absent. Default 0. |
| `last_missing_observation_at` | DateTime(TZ) | Yes | Time of the latest distinct complete snapshot that omitted this record. |
| `created_at` | DateTime(TZ) | No | Local creation time. |
| `updated_at` | DateTime(TZ) | No | Local update time. |

No `provider_record_id` is included because no stable provider record ID was
verified. `provider_player_id` is string-backed to preserve provider identity
format independently of the local integer Player PK.

The explicit `status` field replaces `PRESENT`/`NOT_RETURNED` as the lifecycle
surface. Historical rows are never physically deleted:

- `ACTIVE` means the record was present in the latest successful, complete,
  fixture-specific snapshot accepted by Fover.
- `INACTIVE` means the record was previously stored and was omitted from a
  later successful snapshot that Fover verified as complete.
- `INACTIVE` is not recovery, medical clearance, or absence resolution.
- `inactive_at` records when Fover accepted the transition. It is cleared by
  reactivation.

Foreign keys:

- `local_match_id -> matches.local_match_id`
- `local_player_id -> players.player_id`, `ON DELETE` behavior chosen during
  migration design, but not in this audit
- `local_team_id -> teams.team_id`, with nullable FK

### 3.2 `match_injury_sync_states`

Purpose: distinguish never checked, successful record result, successful empty
result, provider failure, invalid response, unsupported coverage, and identity
failure.

| Column | SQL type | Nullable | Purpose |
|---|---|---|---|
| `sync_state_id` | Integer | No | Local surrogate primary key. |
| `local_match_id` | Integer | No | FK to `matches.local_match_id`. |
| `provider` | String(50) | No | Provider namespace. |
| `provider_fixture_id` | Integer | No | Fixture ID used for the attempt. |
| `sync_status` | String(30) | No | `PENDING`, `SUCCESS`, `SUCCESS_EMPTY`, `FAILED`, `UNSUPPORTED`, or `IDENTITY_ERROR`. |
| `last_attempt_at` | DateTime(TZ) | Yes | Most recent provider or identity attempt. |
| `last_success_at` | DateTime(TZ) | Yes | Most recent validated successful provider response. |
| `last_record_count` | Integer | Yes | Count of valid provider records in the latest successful response. |
| `last_error_category` | String(50) | Yes | Transport, HTTP, malformed envelope, invalid fixture, rate limit, or identity category. |
| `last_error` | Text | Yes | Sanitized last error detail. |
| `complete_snapshot_confirmed` | Boolean | No | Whether a successful response has been verified as a complete fixture snapshot. Default false. |
| `attempt_status` | String(30) | Yes | `IDLE`, `IN_PROGRESS`, `SUCCEEDED`, `FAILED`, or `TIMED_OUT`. Supports interrupted-worker detection. |
| `attempt_started_at` | DateTime(TZ) | Yes | Start time of the current or last persistent attempt. |
| `last_successful_snapshot_id` | String(64) | Yes | Fingerprint of the latest accepted complete-snapshot payload. |
| `last_successful_snapshot_at` | DateTime(TZ) | Yes | Observation time for the latest distinct accepted complete snapshot. |
| `cache_invalidation_pending` | Boolean | No | Whether post-commit local-Match Injury cache invalidation must be retried. Default false. |
| `next_eligible_at` | DateTime(TZ) | Yes | Cooldown/backoff boundary. |
| `created_at` | DateTime(TZ) | No | Local creation time. |
| `updated_at` | DateTime(TZ) | No | Local update time. |

The table is operational state, not response history. No append-only snapshot
table is proposed because the provider omission and revision semantics have not
been verified.

## 4. Constraints and Indexes

Primary keys:

- `match_injuries.injury_id`
- `match_injury_sync_states.sync_state_id`

Foreign keys:

- Both tables reference `matches.local_match_id`.
- `match_injuries.local_player_id` and `local_team_id` reference their local
  Master tables; both are nullable.

Required uniqueness:

- `match_injury_sync_states`: unique `(local_match_id, provider)`.
- Provider uniqueness for the match FK: provider identity must match the
  loaded Match. It is enforced by application validation and repository logic,
  not by an additional cross-table constraint.

Provisional matching index:

- Non-unique index on
  `(provider, provider_fixture_id, provider_player_id, provider_team_id)`.
- Non-unique index on `(local_match_id, record_fingerprint)`.

This index is not sufficient to claim a logical unique key. Until stable
provider record identity and one-record-per-player cardinality are verified,
there is:

- no unique constraint on `(provider, provider_fixture_id, provider_player_id)`;
- no unique constraint on any `(provider_fixture_id, provider_player_id, reason)`
  tuple;
- no merge by player name;
- no merge by mutable reason/type.
- no database uniqueness on `record_fingerprint`;
- no database uniqueness on player/provider fixture identity alone.

If an official provider response confirms at most one absence row per
`(fixture, player)`, a future implementation may add the unique constraint.
If duplicates are legitimate, it must instead add a verified provider record
identity or retain raw variants separately.

Indexes:

- `match_injuries(local_match_id, status)`
- `match_injuries(local_match_id, status, provider_player_id)`
- `match_injuries(provider, provider_fixture_id, provider_player_id)`
- `match_injuries(local_player_id)` and `match_injuries(local_team_id)`
- `match_injury_sync_states(local_match_id, provider)`
- `match_injury_sync_states(sync_status, next_eligible_at)`

Constraints:

- `match_injuries.status IN ('ACTIVE', 'INACTIVE')`
- `match_injuries.identity_state IN ('RESOLVED', 'UNRESOLVED', 'COLLISION')`
- `match_injuries.consecutive_missing_count >= 0`
- `match_injuries.status = 'INACTIVE'` requires
  `consecutive_missing_count >= 2` and `inactive_at IS NOT NULL`
- `match_injuries.status = 'ACTIVE'` requires `inactive_at IS NULL`
- `match_injuries.inactive_at IS NULL` while `status = 'ACTIVE'`
- `match_injuries.inactive_at IS NOT NULL` while `status = 'INACTIVE'`
- `match_injury_sync_states.complete_snapshot_confirmed` is a non-null Boolean,
  default false.
- `match_injury_sync_states.attempt_status` is constrained to
  `IDLE`, `IN_PROGRESS`, `SUCCEEDED`, `FAILED`, or `TIMED_OUT`.
- `match_injury_sync_states` has a unique `(local_match_id, provider)` key.

### 4.1 Record Identity Strategy

The provider does not expose a stable Injury record ID in the evidence
available for this design. Fover therefore uses an application-level
`record_fingerprint` as a conservative matching hint, not as proof of provider
identity.

Canonical fingerprint inputs:

1. `provider`, normalized by trim plus ASCII case-folding.
2. `provider_fixture_id`, normalized as a canonical positive decimal string.
3. `provider_player_id`, normalized as a canonical decimal string; null if
   absent or invalid.
4. `provider_team_id`, normalized as a canonical decimal string; null if absent
   or invalid.
5. `provider_type_raw`, normalized with Unicode NFKC, trim, whitespace
   collapse, and Unicode case-fold.
6. `provider_reason_raw`, normalized with Unicode NFKC, trim, whitespace
   collapse, and Unicode case-fold.

The SHA-256 input is an unambiguous delimiter-framed serialization of those six
values. Null and empty values are distinct from each other. Provider IDs are
not names or display strings. The raw payload and original raw type/reason remain
unchanged; normalization exists only for matching.

If a provider row lacks a positive provider Player ID or Team ID, it is valid
only for raw storage and `identity_state = UNRESOLVED`; it must not participate
in automatic reactivation or missing-record reconciliation. It may be exposed
as unresolved provider data.

Matching order:

1. Find existing rows by exact `record_fingerprint`.
2. If exactly one exact match exists, update that row and preserve `injury_id`,
   `first_seen_at`, and historical identity.
3. If no exact match exists and exactly one existing row has the same fixture,
   provider Player ID, and provider Team ID, update that row only. Recalculate
   its fingerprint because `type` or `reason` changed. This fallback is disabled
   if any provider ID is missing or if more than one row matches.
4. If no reliable match exists, insert a new valid record. If the new row
   collides with an existing identical fingerprint or ambiguous candidate set,
   set `identity_state = COLLISION`.
5. Never merge rows merely because they have the same Player ID or reason.

Changing `type` or `reason` updates exactly one unambiguous record rather than
creating a duplicate. It does not prove that the provider reassigned or replaced
a separate provider record. If provider semantics are later verified to require
distinct records, the matching algorithm must be revisited.

### 4.2 Duplicate Fingerprint Collision Handling

A fingerprint collision means multiple provider or Fover records may share the
same SHA-256 input. It is not evidence that the provider records are duplicates.

For an incoming response with an exact fingerprint shared by multiple existing
rows:

- preserve every existing row;
- do not merge or discard rows;
- set the incoming matching ambiguity to `COLLISION`;
- update no provider fields by ambiguous matching;
- do not decrement or increment missing counters for collided rows in that sync;
- store or expose the provider record as a distinct conflict candidate.

For two or more legitimate incoming rows producing the same fingerprint:

- store each valid provider row as a separate row;
- mark the set `COLLISION`;
- do not apply missing reconciliation to collided rows;
- require future provider record identity or disambiguating fields before any
  merge or unique key can be introduced.

No database uniqueness constraint is allowed on `record_fingerprint` or
fixture/player identity alone. The SHA-256 value is non-unique in storage and
may collide with provider records due to null/identical normalized inputs.

## 5. Identity Resolution Rules

The only public synchronization input is a local Match ID.

```mermaid
flowchart TD
  A[Local Match ID] --> B[Load MatchRepository by local Match ID]
  B --> C{provider api-football and fixture ID positive?}
  C -->|No| I[IDENTITY_ERROR; no provider request]
  C -->|Yes| D[GET /injuries with provider_fixture_id]
  D --> E{Transport and envelope valid?}
  E -->|No| F[FAILED; preserve existing state]
  E -->|Yes| G[Validate each response player and team identity]
  G --> H[PlayerRepository exact provider lookup]
  G --> J[TeamRepository exact provider lookup]
  H --> K[Set local_player_id or leave null]
  J --> L[Set local_team_id or leave null]
  K --> M[Atomic fixture reconciliation]
  L --> M
```

Rules:

- Load Match before provider lookup.
- Require `provider == "api-football"` and positive `provider_fixture_id`.
- Call `/injuries?fixture={provider_fixture_id}`; never use local Match ID.
- Resolve Player by `(provider, provider_player_id)`.
- Resolve Team by `(provider, provider_team_id)`.
- Exact lookup only. No Player or Team creation during Injury ingestion.
- Never attach identity by name or by lineup absence.
- Unknown identities remain traceable through provider ID and `NULL` local FK.
- A provider record with a missing Player ID is not silently discarded:
  preserve provider Team/type/reason/raw payload and mark an unresolved
  observation if the response contract allows such a record.
- A provider record with a mismatched fixture ID is excluded and reported as
  invalid fixture data; it is not persisted as part of the requested Match.

## 6. Injury Lifecycle State Rules

### First successful sync with records

- Fetch and validate the HTTP result and provider envelope before beginning
  the database reconciliation transaction.
- Update sync-state attempt fields to `IN_PROGRESS` only inside the persistence
  transaction or by a separately durable attempt-lock mechanism.
- Resolve identities without mutating Master tables.
- Preserve `raw_payload`.
- Create each valid provider record with `status = ACTIVE`,
  `inactive_at = NULL`, `first_seen_at = now`, and `last_seen_at = now`.
- Set sync status `SUCCESS` and `last_record_count` to the accepted record count.
- Set `complete_snapshot_confirmed = true` only after complete-snapshot
  semantics are verified; otherwise leave it false.
- Commit only after all fixture rows and sync state are valid.

### Successful empty response

- Set sync status `SUCCESS_EMPTY`.
- Set `last_success_at`, `last_record_count = 0`, and clear a prior
  transient error.
- Do not delete existing Injury rows.
- If `complete_snapshot_confirmed = true`, treat the distinct snapshot as an
  empty complete response. Increment each ACTIVE record's
  `consecutive_missing_count` once. At count 2, set INACTIVE and
  `inactive_at`.
- If complete-snapshot semantics are not verified, do not mark any existing
  record INACTIVE.
- The response is not sufficient evidence that a player is recovered.

### Provider failure

- Set sync status `FAILED`, category, and sanitized error.
- Advance `last_attempt_at` and apply cooldown.
- Leave `last_success_at` and all absence rows unchanged.
- Set `attempt_status = FAILED` or `TIMED_OUT` and leave all Injury `status`
  values unchanged.
- Never write `SUCCESS_EMPTY`.

### Invalid provider fixture ID

- Set sync status `IDENTITY_ERROR`.
- No HTTP request is made.
- Existing records remain unchanged.
- The public API must return stale/identity-error metadata if applicable.

### Unknown identities

- Preserve provider IDs and raw data.
- Set nullable local FKs to null.
- Do not create Player or Team Master records.
- Mark unresolved state in service output; the exact public field names are not
  part of this design freeze.

### Repeated sync and provider revisions

- Successful repeat observations update raw/type/reason, normalized
  availability/category, `last_seen_at`, and `updated_at`.
- `first_seen_at` is preserved.
- If a matching existing record was INACTIVE, set it ACTIVE and clear
  `inactive_at`.
- Reset `consecutive_missing_count = 0` and
  `last_missing_observation_at = NULL` for every record matched in the snapshot.
- A reappearing record keeps its existing `injury_id`, first-seen timestamp,
  and historical identity. It must not create a duplicate.
- Revisions do not change local Match, Player, or Team ownership.
- Matching follows the application fingerprint strategy in Section 4.1.
- Multiple records for the same player are preserved as separate records. Fover
  must not merge them by mutable type, reason, or player name.
- If identity is uncertain, insert the new record safely and quarantine or
  retain it for reconciliation without updating/deactivating existing records.

### Missing record from a later successful response

- It is not automatically deletion or recovery.
- Missing reconciliation runs only when `complete_snapshot_confirmed = true`.
- A `snapshot_id` is generated from the canonical ordered set of accepted
  provider record fingerprints and fixture ID. Repeating the same snapshot ID
  does not create a new observation.
- If the snapshot is distinct, a record absent from that snapshot:
  - remains ACTIVE after count 1;
  - becomes INACTIVE after count 2;
  - increments no more than necessary without a provider-stable record identity
    or without a disambiguated fingerprint match.
- A record matched in the snapshot has count reset to zero.
- `last_missing_observation_at` changes only on the first and second distinct
  missing observations.
- If `complete_snapshot_confirmed = false`, leave every existing record status
  unchanged, retain `last_seen_at`, and record the missing snapshot certainty.
- If `complete_snapshot_confirmed = true`, reconcile each omitted existing
  record against its consecutive-missing threshold. Only rows with count 2
  become INACTIVE and receive `inactive_at`.
- A failed, timed-out, malformed, partial, or unknown-completeness sync does
  not increment or decrement missing counts. It does not change ACTIVE or
  INACTIVE status.
- A postponed fixture or fixture identity change resets all missing counts for
  that fixture, leaves status unchanged, and requires a new complete snapshot
  after the fixture is no longer in a postponed identity state.
- INACTIVE means no longer present in the accepted snapshot. It never means
  medically recovered, resolved, or cleared.
- Historical rows are never physically deleted.

This conservative default avoids false recovery and accidental data deletion.

### Lifecycle examples

**Example 1 — Initial sync**

The API returns Player A, Player B, and Player C. Fover creates one historical
record for each valid provider row and sets all three to `ACTIVE`.

**Example 2 — First missing observation**

The next distinct accepted complete response contains Player A and Player C only.

- Player A and C remain ACTIVE.
- Player B remains ACTIVE.
- Player B's `consecutive_missing_count` becomes 1.
- `last_missing_observation_at` is set.

**Example 3 — Second consecutive missing observation**

Another distinct accepted complete response also contains only A and C.

- Player B becomes INACTIVE.
- `inactive_at` is set.
- `consecutive_missing_count` remains 2.
- Player B's historical row and raw payload remain stored.

**Example 4 — Reappearance before the second observation**

If B reappears in the next distinct accepted complete snapshot after only one
missing observation:

- B remains ACTIVE.
- Its missing count resets to 0.
- `inactive_at` remains null.
- `last_missing_observation_at` is cleared.
- The existing record is updated and no duplicate is created.

**Example 5 — Provider failure**

The request fails or times out.

- No existing record status changes.
- No historical record is deleted.
- Sync state records `FAILED` or `TIMED_OUT`.

**Example 6 — Empty response**

- If complete-snapshot semantics are verified, distinct empty snapshots count
  as missing observations for previous ACTIVE records.
- The first verified empty snapshot leaves records ACTIVE with count 1.
- The second distinct verified empty snapshot makes records INACTIVE.
- If complete-snapshot semantics are not verified, existing records remain
  unchanged and the sync state records the uncertainty.

### Lifecycle diagram

```mermaid
stateDiagram-v2
  [*] --> ACTIVE: initial valid provider record
  ACTIVE --> ACTIVE: matching record in later snapshot
  ACTIVE --> ACTIVE: omitted once in a verified complete snapshot
  ACTIVE --> INACTIVE: omitted in a second distinct verified complete snapshot
  INACTIVE --> INACTIVE: omitted again
  INACTIVE --> ACTIVE: matching record reappears
  ACTIVE --> ACTIVE: provider failure or incomplete response
  INACTIVE --> INACTIVE: provider failure or incomplete response
```

No `RECOVERED` state is defined. Recovery is an external clinical/lineup fact,
not an inferred provider omission.

## 7. Synchronization Strategy

### Application policy

Create a separate Injury scheduler job. Do not attach it to the existing
60-second LIVE Match poll or reuse Match sync as the Injury sync process.

Initial eligibility:

- local Match provider is `api-football`;
- `provider_fixture_id > 0`;
- Match status is `NS`, `TBD`, or a scheduled future state;
- Match kickoff is within an initial proposed 72-hour pre-kickoff window;
- Match season/league data are resolved;
- the Match is in an allowed league.

The 72-hour horizon is an application-policy proposal, not a provider
guarantee. It should be implemented as a configurable bounded window and
approved against API-credit limits before rollout.

Stop routine requests for `FT`, `AET`, `PEN`, `CANC`, `ABD`, `AWD`, `WO`,
and completed/postponed states unless product requirements explicitly require
post-match checking. `PST` and `SUSP`/`INT` are not normal eligibility states;
do not infer recovery or match cancellation.

### Cadence

Provider guidance, user-provided and third-party, says every 4 hours and
recommends one call per day. This is **not official live verification**.
The initial application proposal is:

- at most one provider request per eligible fixture per 24-hour success cycle;
- successful sync cooldown: 24 hours;
- failed-sync cooldown: a separate shorter retry window, initially 30-60
  minutes with bounded exponential backoff;
- retry failed requests at most once within a worker run, then persist the
  failure and wait for the failure cooldown;
- no repeated polling inside the 60-second scheduler or inside every LIVE loop;
- batch-future requests may be considered later, but initial scope is one
  fixture per request.

The interval is a documented application proposal, not provider correctness
guarantee. It must be adjustable after actual rate-limit and update-frequency
validation.

### Failed retries

- HTTP 429: respect `Retry-After` when present and apply error cooldown.
- Timeout/5xx/transport failure: retry within one sync run and use
  `next_eligible_at`.
- No API key or identity error: do not send a provider request.
- Provider envelope with non-empty `errors`: mark failed; never empty.
- Malformed/ambiguous envelope: mark failed/invalid; no destructive reconciliation.

### Completed fixtures

Completed fixtures do not need continuous Injury refreshing. Their latest
observations remain historical fixture-specific context but are not medical
history. Finished matches can be retained for audit/API display without
scheduled refresh.

## 8. Architecture and File Responsibilities

Minimum new files:

- `app/providers/injury_provider.py`
  - external transport only;
  - call `FootballAPIClient.get("/injuries", params={"fixture": provider_fixture_id})`;
  - no database writes.
- `app/services/injury_service.py`
  - read stored Injury state and sync state;
  - cache reads;
  - no refresh-on-read.
- `app/services/injury_sync_service.py`
  - load Match, validate provider ID, provider call, envelope validation,
    exact identity resolution, normalization, reconciliation, and sync-state
    updates;
  - no repository commits.
- `app/repositories/injury_repository.py`
  - SQL read/upsert and sync-state persistence;
  - no commits or cache deletion.
- `app/models/injury.py`
  - proposed SQLAlchemy models for the two tables.

Existing frozen modules reused unchanged:

- `FootballAPIClient`
- `MatchRepository`
- `PlayerRepository`
- `TeamRepository`
- `CacheService`

`MatchService` and `FixtureSyncService` must remain unchanged.

```mermaid
flowchart LR
  Caller[Scheduler or Admin Caller] --> Sync[InjurySyncService]
  Sync --> Provider[InjuryProvider]
  Provider --> Client[FootballAPIClient]
  Sync --> Match[MatchRepository]
  Sync --> Player[PlayerRepository]
  Sync --> Team[TeamRepository]
  Sync --> Repo[InjuryRepository]
  Repo --> DB[(PostgreSQL)]
  Caller -->|commit or rollback| DB
  Caller -->|post-commit invalidation| Cache[(Redis/Cache)]
  API[Future Match Injury Endpoint] --> Read[InjuryService]
  Read --> Repo
  Read --> Cache
```

## 9. API Boundary

Keep existing Match API and `MatchResponse` unchanged.

Recommended separate read route:

`GET /api/matches/{local_match_id}/injuries`

The route receives a local Match ID and calls read-only `InjuryService`.
It must not accept or expose provider fixture ID as a local Match ID.

Recommended response:

- `match_id`: local Match ID
- `sync_status`
- `last_attempt_at`
- `last_success_at`
- `last_record_count`
- `freshness`: `fresh`, `stale`, or `not_checked`
- `records[]`
  - `local_player_id` nullable
  - `provider_player_id`
  - `local_team_id` nullable
  - `provider_team_id` nullable
  - `availability_status`
  - `absence_category`
  - `provider_type_raw`
  - `provider_reason_raw`
  - `first_seen_at`
  - `last_seen_at`
  - `inactive_at`
  - `status`

The API must present `ACTIVE` and `INACTIVE` only as snapshot-presence states.
They are not proof of injury severity or recovery. Failed or stale syncs remain
explicitly labeled.

## 10. Transaction and Cache Rules

Transaction ownership:

- Provider and repositories perform no commits.
- `InjurySyncService` performs no commit.
- Scheduler/admin caller begins or owns the session transaction.
- One fixture's absence rows and sync-state update are reconciled atomically.
- Fetch and validate the provider response outside any transaction-scoped
  advisory lock and outside the reconciliation transaction.
- Start the database transaction only after provider validation.
- Acquire the fixture/resource persistence lock inside that transaction.
- Do not hold a database transaction open across HTTP I/O.
- Any validation or persistence error rolls back the fixture transaction.
- No cache invalidation occurs before commit.

Recommended sequence:

1. Receive the local Match ID.
2. Load Match and validate provider, positive fixture ID, and fixture status.
3. Fetch `/injuries?fixture={provider_fixture_id}` outside every database
   transaction and transaction-scoped advisory lock.
4. Validate HTTP status, JSON/body structure, provider `errors`, fixture ID,
   response array shape, and accepted row fields.
5. Determine `complete_snapshot_confirmed` only from a documented and tested
   complete-snapshot signal. HTTP success plus a non-empty or empty array is
   insufficient until provider semantics are verified.
6. Normalize valid provider records and calculate SHA-256 fingerprints.
7. Generate a canonical snapshot ID from the fixture ID and accepted
   record fingerprints. It is an application observation identity, not a
   provider snapshot ID.
8. Start the database transaction.
9. Acquire the fixture/resource persistence lock.
10. Re-read the latest sync state and existing Injury rows.
11. If `snapshot_id` equals `last_successful_snapshot_id`, this is the same
    snapshot and no missing counter changes. Repeated provider fields may still
    be refreshed safely once, but no second observation is counted.
12. If complete snapshot confirmation passes, reconcile inserted, updated,
    reappearing, and missing records by fingerprint and explicit ambiguity rules.
13. Increment or reset consecutive missing counters only for distinct snapshots.
14. Reconcile and update sync state atomically.
15. Commit once.
16. If commit succeeds, invalidate only the local Match Injury cache key.

No snapshot ID from HTTP response data is assumed. A stale snapshot is rejected
from reconciliation when it is received after a newer distinct accepted
snapshot. If the provider supplies no generation/version identifier, stale
ordering cannot be proven from payload fields; in that case no automatic
missing reconciliation is permitted until stale-response protection is
verified.

A duplicate concurrent sync must be skipped or coalesced with a fixture lock.
The database unique `(local_match_id, provider)` sync-state key prevents
multiple sync-state rows. If a worker is interrupted after setting
`IN_PROGRESS`, a bounded attempt timeout or next-eligible recovery rule must
convert it to a retryable failure state; it must not allow stale data to be
reconciled or statuses to change after an interrupted provider request.

Concurrent workers may fetch the same provider response before any database
lock exists. Inside the transaction, re-read sync state and use the snapshot ID:

- identical snapshot ID: apply no duplicate missing observation;
- newer distinct snapshot: reconcile and update the latest snapshot identity;
- older or stale snapshot: discard reconciliation and retain the newer state;
- lock/contention: skip or requeue without changing status.

Post-commit cache invalidation failure sets `cache_invalidation_pending=true`.
The cache recovery job or next read must retry invalidation. A cache failure
does not roll back already committed Injury data.

## 11. Test Plan

Required tests:

1. Fingerprint deterministic generation and canonical normalization.
2. Unicode/case/whitespace normalization produces the expected normalized input.
3. Missing Player/Team/type/reason identity remains UNRESOLVED or safely stored
   without automatic matching.
4. Two legitimate provider rows with the same player but different
   type/reason/team remain separate.
5. Two provider rows produce the same full fingerprint and remain separate
   without merging or database rejection.
6. Repeated identical snapshot is not counted as a second missing observation.
7. Changed type or reason updates exactly one unambiguous existing record.
8. First distinct verified complete snapshot increments missing count to 1.
9. Second distinct verified complete snapshot makes omitted records INACTIVE.
10. Reappearance before the second snapshot resets the missing count.
11. Local Match ID maps to positive `api-football` provider fixture ID.
12. Wrong/missing provider or nonpositive fixture ID returns
    `IDENTITY_ERROR` and makes no provider call.
13. Existing Provider Player ID resolves to canonical local Player ID.
14. Unknown Provider Player ID preserves provider ID and null local ID.
15. Existing Provider Team ID resolves to canonical local Team ID.
16. Unknown Provider Team ID preserves provider ID and null local ID.
17. Valid non-empty response creates rows and sync status `SUCCESS`.
18. Empty complete response records one missing observation, and a second
    distinct complete empty snapshot activates INACTIVE transitions.
19. Empty response with unknown completeness preserves existing status and does
    not increment missing counters.
20. HTTP 204 with unknown semantics is not treated as empty or complete.
21. HTTP/timeout/provider-envelope error sets `FAILED`, preserves rows.
22. Malformed, partial, or mismatched fixture response does not reconcile or
    delete rows.
23. Repeated sync is idempotent for one provider record.
24. Provider type/reason changes update raw/current values without changing
    first-seen time or local identity.
25. `Missing Fixture` and `Questionable` normalize only after verified mapping.
26. Unknown provider type/reason maps to `UNKNOWN` and preserves raw values.
27. Duplicate provider rows are handled conservatively; tests pending provider
    cardinality verification.
28. Concurrent fixture sync uses one winner and does not produce duplicate
    sync-state rows or partial state.
29. Concurrent workers receive the same snapshot and count it once.
30. A stale snapshot arriving after a newer snapshot is discarded.
31. Worker crash in `IN_PROGRESS` becomes retryable and cannot reconcile status.
32. Transaction rollback leaves old rows, old sync state, and cache intact.
33. Cache invalidation failure is retried without reverting committed data.
34. A missing row in a later response does not set recovered or delete data.
35. Empty response from a failed request is impossible.
36. Sync-state distinguishes never synced, success, success-empty, failure,
    unsupported, and identity error.
37. Initial sync stores multiple rows as ACTIVE.
38. Reappearing Player reactivates the existing row and never inserts duplicate.

Tests marked pending provider verification:

- one player with multiple records per fixture;
- complete snapshot versus partial/empty response;
- provider disappearance semantics;
- official `204` behavior;
- exact injury/suspension value enumeration;
- stable provider record ID.

## 12. Remaining Risks

- Official HTTP documentation cannot be independently confirmed from this
  environment; official and third-party evidence may diverge.
- The player duplicate cardinality is unknown.
- No provider stable absence-record ID is known.
- Empty result and missing-record semantics are unknown.
- Stable provider absence identity and same-player duplicate cardinality are unknown.
- Complete-snapshot semantics and 204 behavior must be verified before ACTIVE
  rows can be changed to INACTIVE by omission or empty response.
- `204` behavior is unknown.
- Provider update/cadence claims are not a substitute for an actual provider
  response sample.
- Reason text can vary and must not be classified by word matching unless a
  verified mapping is introduced.
- Unknown Player/Team identities can remain unresolved indefinitely.
- A Match fixture ID change or reschedule requires explicit future
  reconciliation.
- Raw provider payload storage requires an explicit retention/privacy decision.
- Request volume may exceed budget if the eligibility window is too broad.

## 13. Final Decision Matrix

| Area | STEP 6 design | STEP 7 evidence | Final decision |
|---|---|---|---|
| Fixture identity | Local Match ID resolves to provider fixture ID | `VERIFIED FROM SOURCE CODE` | APPROVED |
| Provider record identity | No provider record ID proposed | `NO VERIFIED PROVIDER-STABLE INJURY RECORD ID` | BLOCKED |
| Fingerprint | SHA-256 from provider, fixture, player, team, type, reason | Provider cardinality and stable identity unknown | APPROVED WITH RESTRICTIONS |
| Duplicate handling | Separate rows, collision quarantine | Same-player duplicates unverified | APPROVED WITH RESTRICTIONS |
| Database schema | Injury and sync-state tables | Fover data model is source-compatible | APPROVED WITH RESTRICTIONS |
| Empty 200 response | Preserve data until completeness is known | Complete empty semantics unknown | APPROVED WITH RESTRICTIONS |
| HTTP 204 | Never treat 204 as successful empty data | `204` semantics unverified | BLOCKED |
| Complete snapshot | Missing counters only after verification | `COMPLETE SNAPSHOT SEMANTICS NOT VERIFIED` | BLOCKED |
| Two-observation lifecycle | First omission increments count; second may deactivate | Application policy, not provider behavior | APPROVED WITH RESTRICTIONS |
| Reappearance | Reactivate a reliably identified record | Provider reappearance/removal behavior unknown | APPROVED WITH RESTRICTIONS |
| Type/reason mapping | Preserve raw values; UNKNOWN fallback | Third-party evidence only | APPROVED WITH RESTRICTIONS |
| Transaction and locking | Fetch outside lock; reconcile atomically | Compatible with existing resource lock architecture | APPROVED |
| Cache invalidation | Post-commit invalidation with pending retry | Existing cache supports deletion and retry patterns | APPROVED WITH RESTRICTIONS |
| Scheduler | Separate Injury scheduler, not live poll | Provider update timing and budget unverified | APPROVED WITH RESTRICTIONS |
| API boundary | Separate local-Match injury endpoint; MatchResponse unchanged | Consistent with existing `/api/matches/{match_id}` routing | APPROVED |

## 14. Fingerprint Classification

The fingerprint is classified as:

**CANDIDATE MATCHING KEY ONLY**

It is not a verified unique provider identity and must not be used in a database
unique constraint. It may be used to reconcile exactly unambiguous rows only
while duplicate/cardinality evidence remains missing.

Required fingerprint restrictions:

- missing Player or Team ID => `identity_state=UNRESOLVED`;
- identical fingerprint with more than one existing row => `COLLISION`;
- no exact match, ambiguous fallback, or type/reason-only evidence => insert or
  retain as a separate record without automatic missing reconciliation;
- provider name-only matching is prohibited;
- `type` or `reason` changes are provider-data revisions, not proof of record
  deletion or replacement.

## 15. HTTP and Error Handling Matrix

| Response | Store records | Update existing data | Retry | Missing counter | ACTIVE/INACTIVE |
|---|---|---|---|---|---|
| HTTP 200, valid non-empty array | Yes, after row validation | Only by reliable identity | No automatic retry | No until snapshot verified | No automatic transition |
| HTTP 200, valid empty array | No | No status changes | Not automatically | No until empty/snapshot semantics verified | No automatic transition |
| HTTP 200, missing/null `response` | No | No | Yes, as malformed/invalid | No | No |
| HTTP 204 | No | No | Revalidate provider semantics; otherwise retry/failed | No | No |
| HTTP 4xx | No | No | No for permanent identity/auth errors; provider-specific retry for 429 | No | No |
| HTTP 5xx | No | No | Yes with cooldown/backoff | No | No |
| Timeout/connection failure | No | No | Yes with cooldown/backoff | No | No |
| Provider `errors` envelope | No | No | Classify and retry if transient | No | No |
| Malformed JSON | No | No | Yes, but malformed response is not provider-empty | No | No |
| Unexpected structure | No | No | Yes only after validation policy | No | No |

## 16. Final Capability Approval

### Capability A — Initial Data Ingestion and Storage

**APPROVED WITH RESTRICTIONS**

Fover may fetch and store raw valid provider records while preserving player,
team, fixture, type, reason, and payload data. Unknown or unresolvable
identities must be quarantined and must not create Player or Team Master rows.

### Capability B — Repeated Synchronization

**BLOCKED**

Repeated matching cannot be safely implemented without a verified provider
record identity or demonstrated duplicate/cardinality rules.

### Capability C — Automatic INACTIVE Reconciliation

**BLOCKED**

Automatic missing-record reconciliation, empty-response reconciliation, and
two-consecutive-snapshot transitions must remain disabled until provider
complete-snapshot and 204/empty semantics are verified.

## 17. Final Implementation Limitations

- Initial ingestion can be isolated into an independent module only.
- Repeated synchronization must remain disabled until record identity evidence
  and same-player cardinality are verified.
- Automatic INACTIVE reconciliation must remain disabled.
- HTTP 204 must never be converted to `SUCCESS_EMPTY`.
- The two-observation lifecycle is a future design rule, not an approved
  provider behavior.
- A provider response with no stable record identity may still create historical
  raw records, but not repeated reconciliation or merging.

**Final status: DESIGN FINALIZED WITH RESTRICTIONS — ADDITIONAL EVIDENCE REQUIRED**

The minimum remaining evidence is:

1. one or more authorized repeated `/injuries?fixture=...` response samples;
2. confirmation of a provider-stable Injury record ID or explicit duplicate/cardinality behavior;
3. complete-snapshot semantics;
4. HTTP 200-empty versus HTTP 204 semantics;
5. record disappearance/reappearance behavior;
6. field nullability and exact enum/value behavior.
