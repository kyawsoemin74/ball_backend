# Player Transfer Handling - PT-L1 Root Cause and Technical Fix Plan

## 1. Executive Summary

This document prepares a fix plan only for PT-L1:
**Repeated Snapshots Create Artificial Team A Generations**.

The confirmed source defect is that `PlayerSyncService.sync_team_squad()` creates a new
`successful_generation` value for every complete or empty snapshot and
`TeamSquadSyncStateRepository.record_success()` increments the counter for every successful
complete result. The current code stores no identity representing the accepted Squad membership
snapshot.

Recommended approach:

- Canonicalize Squad identity from sorted, unique Provider Player IDs.
- Store the canonical identity digest in `team_squad_sync_state` with a digest-version field.
- Treat repeated payloads with the same digest as the same accepted snapshot observation.
- Increment `successful_generation` only for an accepted distinct Squad membership snapshot.
- Keep complete-snapshot membership reconciliation and 7-day transfer evidence behavior intact.
- Use the existing Team-level lock and Team Squad state row lock for concurrent processing.
- Do not use HTTP response timestamps or `provider_attempt_count` as snapshot identity.

No code, migration, test, database, Docker, Worker, Scheduler, Provider, or production change is
made by this plan.

## 2. Confirmed Root Cause

### 2.1 Confirmed source facts

The complete-snapshot path is:

1. `PlayerSyncService.sync_team_squad()` validates Team and snapshot identity.
2. It rejects partial, failed, malformed, and identity-error outcomes.
3. It accepts only `SUCCESS_COMPLETE` or `SUCCESS_EMPTY`.
4. It derives `generation = successful_generation + 1` every time:
   `app/services/player_sync_service.py:676-679`.
5. It reconciles memberships and evidence using that generation:
   `app/services/player_team_membership_service.py:500-625`.
6. `TeamSquadSyncStateRepository.record_success()` unconditionally increments
   `successful_generation`:
   `app/repositories/team_squad_sync_state_repository.py:82-109`.

No snapshot ID, canonical payload digest, Provider timestamp, or Provider sequence is passed to
`record_success()` or persisted in `TeamSquadSyncState`.

The state model contains only:

- `successful_generation`
- `last_attempted_at`
- `last_attempt_outcome`
- `last_complete_at`
- `last_complete_player_count`

See `app/models/team_squad_sync_state.py:37-45`.

Consequently, every repeated complete snapshot is transformed into a different integer
generation. For Team A omission reconciliation,
`update_team_a_omission()` interprets `first + 1` as a second distinct omission generation:
`app/repositories/player_team_transfer_evidence_repository.py:112-132`.

This direct source path explains why replaying or repeatedly processing the same Team A Squad
omission can satisfy the transfer confirmation condition.

### 2.2 Existing callers

Generation advancement is centralized in `sync_team_squad()` and therefore can be reached through:

- Manual admin Squad synchronization:
  `app/api/admin_player_sync.py:59-100`.
- Squad Auto Sync:
  `app/services/squad_auto_sync_service.py:600-635`.
- Any direct caller of `PlayerSyncService.sync_team_squad()`, including tests and rebuild-related
  orchestration.

The `PlayerMasterRebuildService` primarily collects Player/Squad Provider data and does not call
`record_success()` directly:
`app/services/player_master_rebuild_service.py:59-90,272-290`.

The only production source call found for `record_success()` is
`sync_team_squad()` at `app/services/player_sync_service.py:736-738`.

### 2.3 Why identical payloads advance incorrectly

The current code determines newness from the transaction-processing sequence:

```text
Provider snapshot result
  -> successful complete outcome
  -> generation = current successful_generation + 1
  -> membership/evidence reconciliation
  -> successful_generation += 1
```

It does not inspect whether the Provider Player membership set differs from the previously accepted
membership set. Worker retries, application restart, manual refresh, and periodic refresh can all
repeat the same membership set and receive a new integer.

## 3. Current Execution Flow

### 3.1 Snapshot collection

`PlayerProvider.collect_team_squad()`:

- Calls `/players/squads`.
- Validates exact Team identity.
- Validates pagination completeness.
- Rejects malformed entries.
- Rejects duplicate Provider Player identities only in a limited conflict rule.
- Produces a normalized result containing Provider request diagnostics and `players`.

Relevant source:

- `app/providers/player_provider.py:24-220`
- `app/providers/player_provider.py:220-262`
- `app/providers/player_provider.py:272-306`

### 3.2 Snapshot acceptance

`sync_team_squad()`:

- Rejects unknown outcomes.
- Requires exact `team_provider_id`.
- Requires a list in `players`.
- Rejects `SUCCESS_EMPTY` with non-empty players.
- Rejects `SUCCESS_COMPLETE` with no players.
- Rejects missing/duplicate/invalid Provider Player identities.

Relevant source:

- `app/services/player_sync_service.py:519-674`

### 3.3 Transaction ownership

The manual API commits after `sync_team_squad()`:
`app/api/admin_player_sync.py:59-100`.

Squad Auto Sync validates the Team claim, calls `sync_team_squad()`, and owns the commit:
`app/services/squad_auto_sync_service.py:600-635`.

Membership reconciliation uses nested savepoint scope:
`app/services/player_team_membership_service.py:141-489`.

Failed membership reconciliation is caught inside `sync_team_squad()` and no success result is
recorded:
`app/services/player_sync_service.py:736-770`.

### 3.4 Existing locking

- Manual sync holds a Team resource lock:
  `app/api/admin_player_sync.py:59-100`.
- Squad Auto Sync holds a Team resource lock around persistence:
  `app/services/squad_auto_sync_service.py:600-635`.
- Squad state claim and validation use `SELECT FOR UPDATE`:
  `app/repositories/team_squad_sync_state_repository.py:26-38,188-205`.
- Player transfer reconciliation also acquires Player advisory locks for present Player IDs:
  `app/services/player_team_membership_service.py:530-539`.

The existing Team resource lock is sufficient to serialize normal manual/auto sync persistence
at Team scope. The fix should not add a second locking subsystem.

## 4. Provider Snapshot Capability Findings

### 4.1 Provider ID

The code does not expose or persist a stable API-Football Squad snapshot ID.

The collected result contains:

- `provider`
- `team_provider_id`
- `players`
- outcome
- request attempt count
- page count
- HTTP status
- retry-after
- pagination requests

See `app/providers/player_provider.py:272-306`.

Provider snapshot ID: **not found**.

### 4.2 Provider timestamp or sequence

The collected result has no Provider-supplied snapshot timestamp or monotonic sequence.

`http_status`, `retry_after`, `provider_attempt_count`, and `page_count` describe transport
processing or retry behavior, not snapshot creation semantics.

`FootballAPIResponse` also contains only payload and HTTP diagnostics:
`app/services/base\\football_client.py:120-134`.

Provider timestamp/sequence: **not found**.

### 4.3 Canonical membership payload

A stable digest can be derived from the complete membership set:

```text
SHA-256(
  "PT1-SQUAD-MEMBERSHIP-V1"
  + sorted(unique Provider Player IDs)
)
```

The same digest should be used for empty Squads. Empty membership canonicalizes to an empty sorted
list with the version prefix.

Profile fields such as name, age, nationality, position, number, and photo are excluded from
identity. This prevents a photo/name/profile update from creating a different Team Squad
generation.

### 4.4 Out-of-order Provider responses

With canonical membership only, the system cannot prove that a membership set arrived older or
newer than a previous Provider snapshot. Provider metadata provides no such ordering guarantee.
The system can prove identity and equality, but not Provider chronology.

This plan therefore does not claim that payload digest alone solves stale-response ordering. It
limits PT-L1 to duplicate-identity/generation correctness.

## 5. Snapshot Identity Options

| Criterion | Provider ID | Provider Timestamp/Sequence | Payload Digest | Hybrid |
|---|---|---|---|---|
| Stable across retries | Unknown/not present | Unknown/not present | Yes | Only if Provider metadata exists |
| Detects identical payload | Yes if present | No | Yes | Yes |
| Detects membership change | Depends | Possibly via sequence | Yes | Yes |
| Handles missing metadata | Not applicable | No | Yes | Degrades to digest |
| Handles out-of-order responses | Maybe if monotonic | Yes if trustworthy | No | Provider-dependent |
| Implementation complexity | Low if present | Low or medium | Medium | Medium/high |
| Migration impact | Possible | Possible | Low/medium | Medium |

### 5.1 Provider ID

Rejected as the primary fix because no Provider snapshot ID exists in the inspected response
schema.

### 5.2 Provider timestamp/sequence

Rejected as the primary fix because no trustworthy snapshot creation metadata exists. HTTP
timestamps or per-request collection timestamps would invent new identity and would violate the
requirement.

### 5.3 Canonical payload digest

Recommended. It is locally reproducible across retry and restart, detects identical membership,
detects actual membership changes, supports empty Squads, and excludes unrelated profile metadata.

### 5.4 Hybrid

Not justified by current evidence. It could be revisited if a future Provider contract supplies
an explicitly documented snapshot ID or monotonic sequence. It must not combine digest with
per-request response timestamps.

## 6. Recommended Snapshot Identity Design

### 6.1 Canonical identity

Define canonicalization for successful complete snapshots only.

The canonicalization input is:

```text
Team Provider ID
Snapshot digest version
Sorted unique Provider Player IDs
```

Include the Team Provider ID in the digest even though the digest is stored per Team. Including it
prevents accidental cross-Team identity reuse.

Canonical rules:

- Provider Player IDs must be decimal, positive, and unique.
- Sort Provider IDs numerically or as canonical strings after validation.
- Encode IDs using length-prefixed or JSON array canonicalization.
- Use lowercase hexadecimal SHA-256.
- Exclude player names, profile fields, shirts, photos, and ordering.
- Use a fixed digest version prefix.
- Require the existing completeness validation to pass before canonicalization.

Example:

```text
PT1-SQUAD-MEMBERSHIP-V1
team=700
players=["71","72"]
```

An equivalent representation must produce the same digest:

- if Player entries arrive in different order,
- if equivalent page ordering differs,
- if profile fields change without a membership change.

### 6.2 Accepted snapshot state

Add this state to `team_squad_sync_state`:

- `last_accepted_snapshot_digest` - nullable `String(64)`
- `snapshot_digest_version` - nullable positive `Integer`

Potentially also:

- `last_accepted_snapshot_at` - not required for identity and could confuse processing time with
  Provider snapshot time.

No Provider snapshot ID or timestamp should be invented.

The existing `successful_generation` remains the generation counter for distinct accepted
membership snapshots.

### 6.3 Snapshot observation versus distinct generation

Separate two concepts:

**Snapshot observation**

- A valid complete snapshot was received.
- It may refresh membership `last_observed_at`.
- It may refresh relevant PENDING evidence if the evidence rules permit observation.
- It does not advance `successful_generation` by itself.

**Distinct accepted Squad generation**

- The complete snapshot passed validation.
- Its canonical membership digest differs from the last accepted digest.
- It is committed with the Team state and membership reconciliation.
- `successful_generation` increments exactly once.
- Membership/evidence reconciliation receives the new generation.

Retry and replay with the same digest are observations, not generations.

## 7. Generation Semantics

| Case | Snapshot accepted | Increment generation | Membership reconciliation | Evidence update | Accepted digest |
|---|---|---:|---|---|---|
| First complete snapshot | Yes | Yes, or bootstrap baseline for existing row | Yes | Yes according to existing rules | Set |
| Identical repeated complete snapshot | Yes | No | Idempotently refresh | Reappearance/expiry rules only; no artificial omission | Unchanged |
| Identical snapshot after Worker retry | Yes | No | Idempotent | No new omission generation | Unchanged |
| Identical snapshot after restart | Yes | No | Idempotent | No new omission generation | Unchanged |
| Different complete membership | Yes | Yes | Yes | Yes | Change |
| Empty complete Squad | Yes | Yes if different from non-empty/previous membership | Yes | Team A omission reconciliation | Set empty digest |
| Repeated empty Squad | Yes | No | Idempotent | No repeated omission | Unchanged |
| Partial snapshot | No | No | No | No | Unchanged |
| Failed Provider request | No | No | No | No | Unchanged |
| Invalid snapshot/identity | No | No | No | No | Unchanged |
| Older response with no Provider ordering | Not reliably detectable | No decision based only on arrival | Processed by current digest semantics | No stale timestamp assertion | Only a genuinely different accepted membership becomes new |
| Concurrent identical snapshots | Yes once logically | Once | One transition | Idempotent | Set once |
| Concurrent different snapshots | Serially accepted | One for each accepted distinct digest | One transition per Team lock | State/evidence serially updated | Last accepted digest |

### 7.1 First snapshot

For a row with no historical digest, the first validated complete snapshot establishes the accepted
membership baseline.

For a fresh row (`successful_generation = 0`), its baseline snapshot must be the first accepted
generation and increments to 1.

For an existing row whose counter is already above zero but digest is null after migration, the
first complete snapshot establishes the baseline and must not create a second omission
generation solely due to migration:

- preserve `successful_generation`,
- set the digest,
- run membership reconciliation using the existing counter or skip transfer-evidence omission
  processing until the next distinct digest,
- never interpret the bootstrap snapshot as a second Team A omission against PENDING evidence.

The exact implementation choice for existing PENDING evidence must be a test acceptance criterion:
no migration/bootstrap replay may confirm or falsely reset evidence.

### 7.2 Identical repeated snapshot

The service must compare the canonical digest before selecting a new generation.

For duplicate processing:

- do not increment `successful_generation`,
- do not send an incremented Team generation to Team A omission reconciliation,
- refresh observation timestamps only where the existing business rules permit,
- retain the last accepted digest and digest version,
- perform no duplicate generation transition.

A valid complete snapshot in which the Player reappears in Team A should still execute the
reappearance cancellation branch. Repeated processing must not be allowed to become a second
omission.

### 7.3 Different membership

A different canonical digest is an accepted distinct Squad generation. Increment once and reconcile
memberships/evidence using the incremented generation.

Profile-only changes do not produce a digest change because membership identity alone determines
Team generation.

### 7.4 Partial, failed, and invalid snapshots

Partial/failed/invalid snapshots must not calculate or set the accepted digest and must not call
`record_success()` or membership reconciliation.

## 8. Empty Squad Handling

An empty Squad canonical identity is valid only after all existing completeness checks pass:

- exact requested Team,
- valid pagination,
- complete page collection,
- valid response shape,
- empty `players`.

The Provider collector's `SUCCESS_EMPTY` classification must not be weakened. A missing response
list or malformed pagination remains `PARTIAL`/`IDENTITY_ERROR`, not empty:
`app/providers/player_provider.py:83-220`.

### 8.1 Empty digest

Use the same membership digest algorithm with a canonical empty list:

```text
PT1-SQUAD-MEMBERSHIP-V1
team=<Team Provider ID>
players=[]
```

A repeated empty snapshot is duplicate and does not advance the counter.

An empty snapshot is a genuinely distinct membership snapshot when the previous accepted digest
contains Players. It advances the generation once and reconciles omissions.

An empty snapshot followed by the same empty snapshot does not supply two Team A omission
generations.

## 9. Transaction and Concurrency Design

### 9.1 Existing lock scope

Keep the existing Team resource lock:

- manual Squad sync,
- Squad Auto Sync.

In `sync_team_squad()`, after snapshot completeness/identity validation, acquire or obtain the
Team Squad state row with `SELECT FOR UPDATE`. `TeamSquadSyncStateRepository`
already provides `get_or_create_for_update()`:
`app/repositories/team_squad_sync_state_repository.py:26-38`.

Hold the row lock through:

1. canonical digest comparison,
2. generation selection,
3. membership reconciliation,
4. accepted digest update,
5. success-state update.

The row lock must be scoped to the same outer transaction and nested savepoint flow.

### 9.2 Identical concurrent snapshots

The first transaction accepts digest D and increments or establishes the state. The second
transaction sees D after waiting for the Team row lock and becomes an idempotent duplicate:

- no second increment,
- no second omission evidence update,
- no duplicate PENDING/CONFIRMED state.

### 9.3 Different concurrent snapshots

Serialize by Team lock and state-row lock.

The first accepted digest increments once. The second accepted different digest increments once
after the first commit or in the serial transaction.

No additional Player locks are proposed for PT-L1. The existing omission-lock concern is outside
this plan.

### 9.4 Out-of-order snapshots

Without trustworthy Provider ordering metadata:

- do not label a different membership older or newer;
- process different complete snapshots serially according to accepted state;
- do not invent an ordering sequence from HTTP time or request time;
- document this unresolved limitation separately from PT-L1.

If Provider ordering metadata is introduced later, it must be a separate design gate and must
prove monotonic snapshot semantics.

### 9.5 Worker retry and uncertain commit

The state digest, counter, memberships, and evidence transitions must commit atomically with the
outer transaction.

If commit fails:

- no accepted digest change,
- no counter increment,
- no membership/evidence commit.

If the Provider snapshot is replayed after an uncertain commit:

- the same digest is compared against the committed accepted digest,
- duplicate replay does not increment,
- only observation refresh is allowed.

If no commit is known and the state remains old, retry of a genuinely distinct snapshot may appear
as first acceptance and is safely processed once.

## 10. Database and Migration Impact

### 10.1 Migration requirement

A migration is required to persist accepted snapshot identity. It should update
`team_squad_sync_state`, not transfer evidence.

Proposed additions:

```text
last_accepted_snapshot_digest String(64), nullable
snapshot_digest_version Integer, nullable
```

`snapshot_digest_version` should be positive or null and default null for existing rows.

Recommended check constraint:

```text
snapshot_digest_version IS NULL
OR snapshot_digest_version > 0
```

No unique constraint is needed for the digest because there is exactly one state row per Team.
A digest plus version index is not required for generation correctness.

### 10.2 Service/repository changes

Planned files and functions, without implementation:

- `app/providers/player_provider.py`
  - Add a canonicalization helper or expose complete validated membership list only.
  - No change to Provider transport or completeness outcomes.
- `app/services/player_sync_service.py`
  - Canonicalize only accepted complete snapshots.
  - Read accepted state with row lock.
  - Compare digest.
  - Skip increment/reconciliation for duplicate identity.
  - Increment and reconcile only for distinct identity.
- `app/repositories/team_squad_sync_state_repository.py`
  - Extend success state methods to persist accepted digest and version.
  - Keep `get_or_create_for_update()` for state serialization.
  - Enforce that duplicate success does not increment.
- `app/models/team_squad_sync_state.py`
  - Add digest and version columns.
- Alembic migration
  - Add columns and optional version check constraint.

The evidence repository should not be modified to infer duplicate snapshot identity. It should
continue to operate on accepted distinct Team generations.

### 10.3 Rollback

Downgrade should:

1. drop the snapshot digest version constraint,
2. drop digest/version columns,
3. leave `successful_generation` unchanged.

Downgrade must not reset generations or reconstruct evidence.

## 11. Existing Data Compatibility

No existing generation counter is reset or rewritten.

For existing `team_squad_sync_state` rows:

- `last_accepted_snapshot_digest = NULL`
- `snapshot_digest_version = NULL`
- `successful_generation` remains unchanged.

Bootstrap behavior:

1. First complete snapshot after deployment establishes the current digest.
2. Existing counter is preserved.
3. The bootstrap snapshot is not counted as a second Team A omission against existing PENDING
   evidence.
4. The first genuinely distinct post-bootstrap membership snapshot advances the counter once.

For teams with no state row:

- first complete snapshot sets digest and successful generation to 1,
- repeated identical snapshot leaves generation at 1,
- next different membership increments to 2.

For existing PENDING evidence:

- bootstrap must not allow migration state to manufacture a second omission,
- existing evidence timestamps and 7-day expiry remain unchanged,
- only an accepted distinct post-bootstrap Team A snapshot may update Team A omission evidence.

The plan does not backfill historical snapshot digests because historical Provider payload identity
is unavailable.

## 12. Test Matrix

All tests must use the isolated transfer test database and Redis configuration.
No tests are executed for this planning phase.

### 12.1 Identity tests

| Test objective | Initial state | Input | Expected generation | Expected membership/evidence |
|---|---|---|---:|---|
| First complete snapshot | Counter 0, digest null | Players [71,72] | 1 | Accept; set digest |
| Identical repeated snapshot | Counter 1, digest D | Same [71,72] | 1 | No omission increment |
| Different ordering | Counter 1, digest D | [72,71] | 1 | Canonically duplicate |
| Duplicate Player IDs | Valid state | Two entries ID 71 | No change | Identity error, no digest |
| Different membership | Counter 1, digest D | [71,73] | 2 | New distinct generation |
| Empty from population | Counter 1, digest D | [] | 2 | Team omission reconciliation |
| Empty repeated | Counter 2, empty digest E | [] | 2 | No repeated omission |
| Optional metadata change | Counter 1, digest D | Same IDs with new photo/name | 1 | No generation |
| Profile-only number change | Counter 1, digest D | Same IDs, changed shirts | 1 | No generation |

### 12.2 Retry and recovery tests

| Test objective | Initial state | Input | Expected |
|---|---|---|---|
| Retry identical snapshot | Uncertain prior success | Same digest D | No second increment or evidence update |
| Restart with identical snapshot | Committed D | Same snapshot | Reload digest and remain duplicate |
| Transaction rollback | D not committed | Membership reconciliation throws | Counter/digest unchanged |
| Uncertain commit replay | Commit unknown | Same snapshot | At most one committed transition |

### 12.3 Concurrency tests

| Test objective | Initial state | Input | Expected |
|---|---|---|---|
| Two identical snapshots | Counter 0/digest null | D twice concurrently | Counter 1 once; one reconciliation transition |
| Two different snapshots | Counter 0/digest null | D1/D2 concurrently | One increment each in serial accepted order |
| Out-of-order processing | No Provider sequence metadata | D2 then D1 | No claim of Provider freshness; duplicate-only behavior defined |
| Team A omission and Team B appearance | PENDING fixture | Concurrent complete snapshots | Existing transfer rules remain intact; PT-L1 duplicate behavior explicit |

### 12.4 Transfer regression tests

| Test objective | Initial state | Expected evidence/membership |
|---|---|---|
| A -> B two distinct Team A omissions | A membership; B appearance; D1 then D2 | Two distinct generations; confirm once |
| A -> B repeated identical omission | A membership; B appearance; D repeated twice | PENDING remains/no false confirmation |
| A -> B -> A | PENDING from B; Team A reappearance | PENDING CANCELLED |
| A -> B -> C | Separate repeated histories | C evidence separate from B; one historical A and B |
| 7-day boundary | PENDING age < 7, =7, >7 | Age rules unchanged |
| Omission protection | PENDING candidate | Old A membership not ordinarily closed |

## 13. Implementation Breakdown

### 13.1 Provider capability verification

**File:** `app/providers/player_provider.py`

**Required:** Confirm no snapshot ID/timestamp/sequence is present in the repository Provider
contract.

**Acceptance:** Documented verified result; no live Provider call is required.

### 13.2 Canonicalization implementation

**File:** `app/services/player_sync_service.py`

**Required:** Add canonicalization helper for sorted unique Provider Player IDs and fixed version.

**Dependencies:** Existing complete-snapshot validation.

**Risk:** Different canonicalization versions could invalidate future comparisons.

**Acceptance:** Same membership, different Player order/profile data, produces the same digest.

### 13.3 Database migration

**File:** new Alembic revision

**Required:** Add nullable digest and digest-version columns plus version constraint.

**Dependencies:** Snapshot identity design frozen.

**Risk:** Existing PENDING evidence could interact incorrectly during bootstrap.

**Acceptance:** Upgrade/downgrade in isolated PostgreSQL; no existing counter reset.

### 13.4 State repository

**File:** `app/repositories/team_squad_sync_state_repository.py`

**Required:** Compare persisted accepted digest and update it atomically with counter on distinct
success.

**Dependencies:** Row lock and migration.

**Risk:** Increment in a repository method not called by the same outer transaction.

**Acceptance:** Duplicate success never increments; distinct success increments exactly once.

### 13.5 Sync service

**File:** `app/services/player_sync_service.py`

**Required:** Obtain state with lock, canonicalize only accepted results, select duplicate/distinct
generation, and pass the correct generation to membership reconciliation.

**Dependencies:** Canonicalization, migration, state repository.

**Risk:** Duplicate snapshot still changes evidence timestamps or omission state.

**Acceptance:** Repeated complete processing changes no omission counter.

### 13.6 Concurrency changes

**Files:** `app/services/player_sync_service.py`,
`app/repositories/team_squad_sync_state_repository.py`

**Required:** Use Team row lock and keep the digest/counter/membership/evidence updates in the
outer transaction.

**Dependencies:** Existing Team lock and state claim.

**Risk:** Two direct callers without existing Team locks can compete.

**Acceptance:** Concurrent duplicate/different snapshots pass isolated PostgreSQL tests.

### 13.7 Tests

**Files:**

- `tests/test_squad_membership_sync.py`
- `tests/test_squad_auto_sync_service.py`
- relevant isolated transfer PostgreSQL test modules

**Required:** Add identity, retry, concurrency, bootstrap, empty, and transfer lifecycle cases.

**Acceptance:** All planned assertions pass under the positive isolated guard.

### 13.8 Deployment and rollback

**Deployment sequence:**

1. positively identify isolated/infrastructure scope,
2. deploy migration,
3. deploy service change,
4. verify bootstrap behavior,
5. monitor duplicate and distinct digest metrics,
6. run isolated regression verification.

**Rollback sequence:**

1. stop rollout,
2. restore previous application binary,
3. downgrade migration only according to isolation/approval,
4. preserve successful generation/evidence data,
5. do not replay historical snapshots.

No production database or Docker action is authorized by this plan.

## 14. Deployment and Rollback Strategy

Deployment must occur only after owner approval and separately authorized implementation.

Before migration:

- confirm migration head,
- confirm no generation counter rewrites,
- confirm existing PENDING evidence count,
- confirm isolated database identity.

During deployment:

- migration adds only nullable identity fields,
- application deploys digest comparison,
- Team state rows with null digest enter baseline mode,
- existing PENDING evidence follows bootstrap-safe rules.

Rollback:

- application rollback disables digest deduplication only if the old binary is compatible,
- migration rollback removes digest fields,
- neither operation rewrites evidence or successful generations.

Production data should not be used to reconstruct historical digests.

## 15. Risks and Open Questions

### 15.1 Risks

- Canonicalization could accidentally exclude a membership identity field.
- Digest version changes could treat all current snapshots as new.
- Bootstrap logic could confirm existing PENDING evidence incorrectly.
- Direct callers that bypass existing Team lock could process concurrent snapshots.
- Profile-only updates could be treated as duplicate if profile changes are excluded.
- Provider order cannot be proven without snapshot metadata.
- Empty snapshot semantics may close memberships if completeness validation is weakened.

### 15.2 Open questions

1. Should the first post-migration snapshot perform transfer omission reconciliation while setting
   a historical digest?
2. Is Team state always reached through a Team-level lock?
3. Does API-Football expose any documented response header or field with snapshot semantics?
4. Is membership-only identity the definitive approved Squad identity?
5. Should profile metadata changes refresh membership observations but never increment?
6. What telemetry identifies duplicate, distinct, bootstrap, and invalid snapshots?

No live Provider call is authorized for this plan.

## 16. Acceptance Criteria

The fix is acceptable only when:

1. Reprocessing an identical complete snapshot does not increment `successful_generation`.
2. Reprocessing an identical snapshot does not add a second Team A omission generation.
3. A Player membership set in different array/page order produces the same digest.
4. A profile-only field change does not create a new Squad generation.
5. A genuinely different membership set creates exactly one new generation.
6. Partial, failed, malformed, and invalid snapshots advance neither digest nor generation.
7. Repeated empty snapshots do not advance Team generation or omission evidence.
8. The first post-deployment snapshot does not falsely confirm existing PENDING evidence.
9. Existing `successful_generation` counters are not reset or rewritten.
10. Concurrent identical snapshots commit only one accepted transition.
11. Concurrent different snapshots serialize by Team and state row lock.
12. Retry after rollback or uncertain commit remains idempotent.
13. Existing PENDING, CANCELLED, CONFIRMED, omission-protection, and 7-day expiry behavior remains
    unchanged.
14. All verification is performed only in an isolated database and Redis environment.

## 17. Final Recommendation

The recommended implementation is a **canonical membership digest**, persisted per Team as an
accepted snapshot identity, with a fixed digest version.

It is the only viable option supported by the current source evidence:

- no Provider snapshot ID is found,
- no Provider snapshot timestamp or sequence is found,
- complete membership identity can be canonicalized from validated Provider Player IDs,
- digest identity survives retry and restart,
- profile-only fields do not become false generations,
- migration can preserve existing counters and bootstrap without historical payload backfill.

The fix should:

- read the Team state row under lock,
- compare a canonical membership digest,
- advance `successful_generation` only for a distinct digest,
- pass the new distinct generation to existing evidence/membership reconciliation,
- keep repeated observations idempotent,
- preserve existing completeness and 7-day rules.

This plan does not implement PT-L2 or PT-L3 and does not change the accepted Phase 1 transfer
architecture.
