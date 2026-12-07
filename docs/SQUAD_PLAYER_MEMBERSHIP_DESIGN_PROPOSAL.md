# Squad and Player Membership — Final Architecture Proposal

**Status:** Approved design; implementation is in the working tree. The source re-verification below records the pre-implementation baseline. See “Implementation Status” for the implemented behavior and verification limits.

## Implementation Status

- Squad GET paths now read PostgreSQL-backed membership data; Redis caches only that projection, and public reads do not call API-Football.
- The existing admin Squad-photo sync trigger now runs complete Squad synchronization. It retains its existing transaction-scoped Team resource lock, rather than the session-level lock recommended below, to preserve the established lock strategy. This means the database transaction remains open during provider collection.
- Complete/empty outcomes advance per-Team successful generations; partial, failed, and identity-error outcomes do not reconcile memberships. A membership is hidden from the latest Squad projection after one complete omission and may be closed after the second consecutive complete omission.
- The migration adds the required membership observation fields and per-Team sync-state table. It has not been applied to a live database. No scheduler was added.
- Cache invalidation occurs after the sync transaction commits.
- Verification: 114 tracked Player/Team/Squad tests passed; Python compilation and diff checks passed; Alembic reports one head, and offline upgrade/downgrade SQL generated successfully. An ignored, untracked legacy test module (`tests/test_player_master_rebuild_service.py`) was excluded from that suite; when run separately, 8 tests fail against obsolete sync/transfer expectations. No live PostgreSQL migration, integration test, provider request, or production access was performed.

This implementation status supersedes conflicting “current source” statements and recommendations elsewhere in this proposal. The detailed sections below remain the approved design rationale and reference.

## 1. Final Recommendation

Make PostgreSQL the authoritative Squad read source and retain one validated, per-Team synchronization path:

```text
API-Football -> PlayerProvider -> PlayerSyncService
             -> Player Master + Player-Team Membership
             -> PostgreSQL -> TeamService -> optional Redis -> Backend API
```

Public Squad GET requests must never call API-Football, including when Redis is empty or unavailable. The active admin and scheduled refresh paths should use the same complete-snapshot orchestration. Do not activate the broad Player Master rebuild as the production Squad path.

Reuse `players`, `teams`, and `player_team_memberships`. A small amount of additional persistence is necessary:

- Add nullable membership fields for `shirt_number`, `last_observed_at`, `last_seen_generation`, and a membership `end_reason`.
- Add one small `team_squad_sync_state` row per local Team, holding the latest successful complete generation and latest attempt outcome. This is **sync metadata only**, not a second copy of Squad rows or a row-per-snapshot history table.
- Do not add a Player Master table, duplicate Player identity fields on Membership, or a full Squad Snapshot table.

Do not treat one Team's omission or another Team's inclusion as an official transfer. Close a provider-reported roster membership only after two consecutive complete snapshots for its existing Team omit the Player, or after an explicit reviewed admin confirmation. A new Team observation that conflicts with an existing current membership is an identity conflict until the old membership is safely resolved.

## 2. Current-Source Re-verification

The following source was re-opened for this refinement. It supersedes any conflicting recommendation in the preceding proposal:

| Area | Current source evidence | Design consequence |
|---|---|---|
| Provider collection | `app/providers/player_provider.py::PlayerProvider.collect_team_squad` follows advertised pages but currently treats missing/malformed paging metadata permissively, accepts empty results, does not validate provider `errors` or response Team identity, and can report partial page failures. | Tighten completeness rules; missing paging is not proof of completeness unless the endpoint's single-page contract is confirmed. |
| Active admin path | `app/api/admin_player_sync.py` calls the photo sync in `app/services/player_master_rebuild_service.py`; collection is paginated, but persistence updates Player profile/photo fields only. It does not record Membership or invalidate the Squad cache. | It is not a complete Squad sync and must not be presented as one. Keep it explicitly legacy/photo-only or migrate it deliberately to the common sync. |
| Existing synchronization method | `app/services/player_sync_service.py::PlayerSyncService.sync_team_squad` makes a single provider request, upserts Players, and calls Membership recording. No active API route or scheduler caller was found. | Reuse/refactor this orchestration rather than invent a second service, but use the complete collector and make callers explicit about local versus provider Team IDs. |
| Broad rebuild | `app/services/player_master_rebuild_service.py::PlayerMasterRebuildService.rebuild` uses the collector and can record Membership, but no production caller was found. It traverses League scope, has no internal commit/rollback boundary, and also updates Team context. | Do not activate it for routine Squad refresh. Its broad scope is unnecessary for per-Team Squad sync. |
| Membership recording | `app/services/player_team_membership_service.py::record_current_squad` resolves local IDs, takes transaction-scoped per-Player advisory locks, uses a savepoint, and closes another current membership when it observes a different Team. | The earlier concern that this method never closes another Team is outdated. The actual risk is that a single observation can trigger that change, and the active photo/scheduler paths do not call it. |
| Membership persistence | `app/repositories/player_team_membership_repository.py` flushes and does not commit. The membership model has valid-time fields, `is_current`, source, Player/Team foreign keys, and a partial unique current-row index. | The outer sync boundary must own the single commit/rollback. Keep the existing unique-current invariant. |
| Player identity | `app/models/player.py` and the Player Master migration enforce unique `(provider, provider_id)`. Player Master owns name/photo/birth date/nationality/general position. `/players/squads` age is not a birth date and is not currently stored as a durable age. | Continue using canonical Player IDs; do not make team-scoped Player copies or store age as if it were DOB. |
| Reads | `app/services/team_service.py` serves legacy and v2 Squad routes using Redis and then API-Football on cache miss. The v2 route makes per-player Player lookups; its `player_id` is local while the legacy response uses a provider ID. Neither currently reads Membership. Player Master GET routes are database reads. | Replace both Squad read paths with one PostgreSQL projection and preserve the versioned ID semantics. |
| Cache | Squad cache key is `team:{id}:squad` in `app/services/team_service.py`. `app/services/team_sync_service.py` queues invalidation for the separate `team:{id}` key after commit. | Add post-commit invalidation for the actual Squad key; do not assume the existing Team detail invalidation clears it. |
| Locks and transactions | `app/services/resource_lock.py` uses transaction-scoped advisory locks; `release_resource_lock` only logs and the transaction releases the lock. | A Team lock held across network pagination cannot use the current transaction-scoped helper without a long transaction. Add a dedicated-connection session-level Team lock, and retain short transaction-scoped Player locks for membership writes. |
| Scheduling and call sites | No Squad/Player Master/Membership scheduler job was found in `app/services/scheduler.py` or worker registration. Search found no active caller of `record_current_squad`, `sync_team_squad`, or `rebuild` other than internal calls/tests. | There is no current automated Membership refresh. Add at most one scheduled path, only after the data freshness and provider-credit budget are approved. |
| Tests | Existing tests cover provider pagination/rebuild mocks, membership idempotency/Team change, the admin photo-sync transaction boundary, and the partial unique index migration preflight. They do not prove active production wiring or PostgreSQL/provider runtime behavior. | Add focused completeness, absence, locking, DB-read, and route-wiring tests before rollout. |

This is source evidence, not proof of production or local runtime behavior. No database rows, provider response, deployed scheduler, or Flutter consumer was inspected in this refinement. The preceding `SQUAD_PLAYER_MEMBERSHIP_AUDIT.md` remains the source audit; this proposal corrects the earlier design's unsafe recommendation to close all prior memberships immediately after one successful empty snapshot.

## 3. Ownership Boundaries

| Data or responsibility | Owner |
|---|---|
| External API-Football HTTP and pagination | `PlayerProvider` |
| Canonical Player identity and Player Master upserts | `PlayerSyncService` + `PlayerRepository` |
| Canonical Team identity and Team creation/update | `TeamSyncService` + `TeamRepository` |
| Player-Team association, current/historical intervals, roster attributes | `PlayerTeamMembershipService` + `PlayerTeamMembershipRepository` |
| Per-Team Squad attempt/success generation | Squad sync orchestration + a narrow state repository |
| Squad read projection and legacy/v2 response mapping | Existing read-side `TeamService` and a batched repository query |
| Commit/rollback and post-commit effects | The outer admin/job transaction boundary |
| Redis | Optional cache of PostgreSQL-derived response data; never source of truth |

Do not add a `PlayerReadService` merely to make a new layer. `TeamService` already is the read service for the Squad routes and can orchestrate one repository projection. Keep Player Master GET routes on their existing read-only repository path unless a later, separate architecture change justifies consolidating them.

Squad sync must resolve the requested provider Team identity to an existing local Team first. It must not create or update Team Master directly. Missing or ambiguous Team identity yields `IDENTITY_ERROR`; Team Master repair belongs to `TeamSyncService`.

## 4. End-to-End Data Flow

### Write path

1. A scheduler or protected admin trigger identifies one local Team and acquires the shared per-Team lock **before** making provider requests.
2. `PlayerSyncService` resolves the local Team's provider and provider Team ID through `TeamRepository`.
3. `PlayerProvider.collect_team_squad` fetches all expected pages and returns a typed outcome. It performs no database writes.
4. The sync orchestration validates the complete provider snapshot, requested Team identity, Player IDs, duplicate entries, and all required Player identity fields.
5. In one short PostgreSQL transaction, resolve/upsert canonical Players; acquire all necessary Player locks in ascending local Player ID order; reconcile memberships; persist the new Team generation/state; then commit once.
6. Only after commit, invalidate the Squad Redis key. A cache invalidation failure is logged and bounded by TTL; it does not roll back committed database data.
7. Release the Team lock in `finally`. Any persistence error rolls back Player, Membership, and success-state writes together.

Do not hold a write transaction open while waiting for provider pages. The Team session-level lock serializes syncs without holding a transaction; short transaction-scoped Player locks serialize competing Team membership writes.

### Read path

1. `GET /api/teams/{team_id}/squad` and `GET /api/v2/teams/{team_id}/squad` check the optional cache.
2. On cache miss or Redis error, `TeamService` queries PostgreSQL using one batched Membership → Player → Team projection and the Team's latest successful generation.
3. The projection includes only Membership rows observed in that generation. It returns canonical local Player identity, membership-specific shirt number, and Player Master profile fields.
4. The route maps the projection into the existing API version's response contract. It never calls API-Football.

```mermaid
flowchart LR
    Trigger[Admin or scheduler] --> Lock[Per-Team session lock]
    Lock --> Provider[PlayerProvider: collect all pages]
    Provider --> Validate[Validate complete snapshot and identities]
    Validate --> Sync[PlayerSyncService]
    Sync --> Master[Player Master]
    Sync --> Membership[Player-Team Membership]
    Sync --> State[Team Squad sync state]
    Master --> DB[(PostgreSQL)]
    Membership --> DB
    State --> DB
    DB --> Read[TeamService read projection]
    Read --> Cache[Optional Redis cache]
    Cache --> API[Backend Squad API]
    DB --> API
```

## 5. Completeness Rules and Outcomes

Use explicit outcomes: `SUCCESS_COMPLETE`, `SUCCESS_EMPTY`, `PARTIAL`, `FAILED`, and `IDENTITY_ERROR`.

| Outcome | Meaning | Persist roster or advance successful generation? |
|---|---|---|
| `SUCCESS_COMPLETE` | Provider request succeeded; all expected pages and valid structures were collected; no provider errors; requested Team matches; all Player identities and membership conflicts are resolvable; at least one valid Player exists. | Yes, atomically. |
| `SUCCESS_EMPTY` | Same completeness guarantees as above, but the provider explicitly returned a valid empty Squad. | Yes; record a new generation with count zero. Do not immediately close historical/current Membership rows. |
| `PARTIAL` | Some pages/data were received but completeness cannot be proven: a page failed, paging is missing or inconsistent without a documented one-page contract, totals changed, or a required response list is malformed. | No roster reconciliation and no successful generation advance. Record attempt outcome only. |
| `FAILED` | Transport/server failure or provider-level error. A successful HTTP status with a non-empty provider `errors` field is not an empty Squad. | No roster reconciliation and no successful generation advance. |
| `IDENTITY_ERROR` | Requested Team mismatch, invalid/missing identity-critical Player fields, ambiguous local identity, or a Player already has an unresolved current Membership for another Team. | No roster reconciliation and no successful generation advance. |

Rules:

- Missing/malformed paging metadata is not silently interpreted as one complete page. Confirm the provider's documented `/players/squads` contract offline; until it is known, return `PARTIAL`.
- A legitimate new Player with a valid provider ID and sufficient identity data may be upserted into Player Master within the transaction. An unresolved identity cannot be used to create a Membership.
- Duplicate provider Player IDs with identical identity-critical data may be deduplicated deterministically. Conflicting duplicates are `IDENTITY_ERROR`.
- Validate every page before marking the collection complete. Do not persist a partial roster as a successful response.
- A confirmed empty response is a successful observation of an empty roster for that generation, but it is not immediate evidence that all historical memberships ended or that a transfer occurred.
- Missing optional profile fields must not erase valid Player Master data. Provider field semantics for explicit nulls should be confirmed; preserve a valid existing field when the provider simply omits it.
- Do not issue one `/players` detail request per Squad member to fill fields. It multiplies API credits and can mix observations from different times.

## 6. Player Master and Field Ownership

| Field | Owner and handling |
|---|---|
| Provider Player ID | `Player.provider` + `Player.provider_id`, unique together. Membership references local `player_id`; it must not become a second Player identity store. |
| Name, photo, nationality | Player Master. Upsert from valid provider fields; missing optional fields do not overwrite known values with null. |
| Birth date | Player Master `birth_date`; only persist a genuine date, not a provider-calculated age. |
| Age | Derive from `birth_date` where available; otherwise nullable. The Squad API's age is not a stable date of birth. Do not add an age column absent an explicit requirement for a timestamped age observation. |
| General position | Existing `Player.position`. The current model owns this field. Do not add a Membership position until provider documentation/product confirms that Squad position is a Team-specific role rather than a general Player position. |
| Shirt number | Membership. It varies by Team and period and must not be stored on the canonical Player. |
| Local Player and Team IDs | Membership foreign keys. |
| Validity interval/current flag | Membership `valid_from`, `valid_to`, and `is_current`; preserve history. |
| Observation source and time | Existing Membership `source`; add explicit `last_observed_at` because generic `updated_at` is not a source-observation timestamp. |
| Snapshot generation | Add `last_seen_generation` on Membership, scoped to the associated Team's successful complete generation. |
| Provider Team ID already on Membership | Retain existing field for compatibility/provenance; do not add another provider Player ID to Membership. New joins use local `team_id`. |

## 7. Membership Lifecycle and Transfer/Absence Policy

### Lifecycle rules

1. **First observed membership:** For a valid complete snapshot and a Player with no current membership, create a new interval with local Player/Team IDs, `valid_from`, source, `last_observed_at`, current generation, shirt number, and `is_current = true`.
2. **Repeated same-Team observation:** Update the existing current row's last-observed metadata and current shirt number. Do not create another interval.
3. **Player absent from an incomplete/failed/identity-error snapshot:** Do nothing to membership state; do not advance generation or close the row.
4. **Player absent from one complete snapshot:** The new generation makes the Player absent from the latest Squad read projection, but the membership remains current pending confirmation. Do not call it a transfer.
5. **Player absent from two consecutive complete snapshots for that Team:** Close the membership (`is_current = false`, set `valid_to`, `end_reason = confirmed_squad_absence`). This means no longer listed in the provider's complete Team roster snapshots; it does **not** assert an official transfer.
6. **Player appears at Team B while Team A Membership is still current:** Return `IDENTITY_ERROR` for Team B's snapshot. Do not close A or create B based on a single positive observation. Resolve through two complete A absences or a reviewed, protected admin confirmation. Keep the conflicting Team B snapshot from advancing its successful generation.
7. **Confirmed Team change:** Close A and create a fresh B interval in one transaction. `valid_from` for B is new; preserve A as history. This records observed roster affiliation, not a legal/official transfer.
8. **Rejoin a historical Team:** Create a new Membership interval. Never reactivate an ended historical interval.
9. **Unknown Player or Team identity:** Fail closed with `IDENTITY_ERROR`; do not fabricate local IDs, create Team Master from the Player path, or reconcile absences.
10. **Concurrent Team syncs:** Serialize Team syncs and acquire Player locks in stable ascending local Player ID order. Keep the partial unique index as the final invariant; a conflict rolls back the full Team transaction.

No evidence available in current `/players/squads` integration proves an official transfer. Even repeated Squad observations only confirm the provider's roster representation. The initial automatic policy therefore confirms roster association changes conservatively and records the reason precisely. If legal transfer semantics are needed, they require a separate authoritative data source or explicit operator confirmation.

`end_reason` should be constrained to documented values (at minimum `confirmed_squad_absence` and `admin_confirmed_change`) and must not use a value named `transfer` for Squad-only evidence.

```mermaid
stateDiagram-v2
    [*] --> NoMembership
    NoMembership --> CurrentA: Valid complete observation at A
    CurrentA --> CurrentA: Same-Team complete observation
    CurrentA --> CurrentA: One complete A omission\n(hidden from latest roster read)
    CurrentA --> HistoricalA: Two consecutive complete A omissions\n(end_reason=confirmed_squad_absence)
    CurrentA --> Conflict: Positive observation at B
    Conflict --> CurrentA: B is partial/failed or conflict unresolved
    Conflict --> CurrentB: A safely closed or admin confirms\n(close A + create B atomically)
    HistoricalA --> CurrentA: Later valid observation at A\n(create a new interval)
    HistoricalA --> CurrentB: Later valid observation at B\n(create a new interval)
```

## 8. Stale Data and Concurrency Protection

### Minimum durable metadata

Add a one-row-per-local-Team `team_squad_sync_state` table with:

- `team_id` primary key/foreign key;
- `successful_generation` (monotonically increasing; increment only for `SUCCESS_COMPLETE` or `SUCCESS_EMPTY`);
- `last_attempted_at` and `last_attempt_outcome`;
- `last_complete_at` and `last_complete_player_count`;
- optional concise `last_error_code` for operations, without raw provider payloads.

Add `last_seen_generation` and `last_observed_at` to Membership. Do not use `updated_at` as evidence that the provider observed a Player or that a Team snapshot is fresh.

The state table is necessary because a successful empty snapshot has no Membership row on which to store generation/time, and a Team with no prior successful sync must be distinguishable from a known-empty Team. It is metadata, not a snapshot/roster table.

### Freshness algorithm

- Acquire a shared, per-Team PostgreSQL **session-level advisory lock** on a dedicated connection before provider fetch, and hold it through the short persistence transaction and commit. This prevents a second local sync from fetching and later overwriting the first one.
- Current `resource_lock.py` exposes transaction-scoped locks only; add a safe session-lock lifecycle that pins a connection and always unlocks/closes in `finally`. Do not keep a write transaction open during network calls.
- In the persistence transaction, lock all affected Players in ascending local ID order. The existing per-Player transaction-scoped advisory lock plus the partial unique index protects one-current-membership across different Team jobs.
- Increment the generation only after all identities and writes succeed in the same transaction. A failure updates attempt status only; it leaves the last successful generation/count/time and memberships unchanged.
- For read consistency, return only memberships whose `last_seen_generation` equals that Team's latest successful generation. Thus a successful empty snapshot returns an empty list immediately, while old Membership history is retained and closure waits for two complete omissions.
- Do not advance generation for `PARTIAL`, `FAILED`, or `IDENTITY_ERROR`. Public reads continue serving the last successful complete snapshot.

The current provider integration does not consume a provider observation timestamp. A local `last_complete_at` and generation prove only when this backend completed a snapshot, not when API-Football's underlying data was last updated. A session lock prevents local out-of-order writes but cannot detect a stale response served by the provider. Two complete omissions, strict validation, and explicit status make the fallback conservative; they do not prove upstream freshness. Never claim stronger freshness than that.

## 9. Database Schema Decision

| Option | Assessment |
|---|---|
| **A. Existing tables/fields only** | Insufficient. No Membership field stores shirt number or per-Team observation generation/time. No row exists for a successful empty snapshot, and no existing field distinguishes never-synced from known-empty or failed. |
| **B. Minimal metadata on existing Membership plus one per-Team sync-state table** | **Recommended.** Add only `shirt_number`, `last_observed_at`, `last_seen_generation`, and `end_reason` to Membership, plus the narrow `team_squad_sync_state` metadata row. Reuse existing Player, Team, Membership, and uniqueness constraints. |
| **C. Full Squad Snapshot and Snapshot Player tables** | Not recommended. This duplicates Membership and Player/Team references, adds another roster ownership path, and makes reconciliation/read semantics more complex. It is not needed for current-membership history or last-known-good reads. |

### Migration impact and rollback

- Existing Membership rows receive nullable new metadata; do not backfill a fabricated provider observation time or generation. Existing rows become “not observed in the new generation” until a complete sync observes them.
- New Team state rows are created lazily by the sync path. Generation begins at zero; only successful complete/empty snapshots advance it.
- Existing Player records and foreign keys remain untouched. No new Player Master uniqueness scheme is needed.
- A downgrade that drops populated shirt numbers, observations, end reasons, or Team state loses sync metadata. Make rollback explicit and guard against accidental destructive downgrade after rollout; operational rollback should first disable sync/read dependencies and export/retain required metadata.
- No migration is needed for age or membership-specific position under the recommended semantics.

## 10. PostgreSQL-First API and Redis

### Read projection and compatibility

Add one batched repository query joining `player_team_memberships`, `players`, `teams`, and the latest successful Team generation. Do not issue one Player query per roster member.

- Legacy `GET /api/teams/{team_id}/squad` continues using provider identity in its legacy `player_id` field for compatibility; it must now obtain that identity from the joined DB projection.
- V2 `GET /api/v2/teams/{team_id}/squad` continues returning canonical local `player_id` and separate `provider_player_id`. Membership foreign keys ensure a returned current roster row has a canonical Player ID.
- Keep existing response shapes and optional fields. Add `shirt_number` only as an additive optional field after confirming consumers tolerate it. Keep age nullable/derived.
- Both endpoints return only the latest successfully observed complete roster. Historical Membership remains available to internal/admin queries, not the current Squad projection.
- If no successful snapshot exists, do not call the provider or return a fabricated success-shaped roster. Prefer a documented `503 squad_not_synced` response; a successful complete-empty snapshot returns the existing successful empty response. If backward compatibility requires another first-sync response, that is an explicit approval decision, not an implicit provider fallback.
- A later failed attempt does not erase the last successful roster. If a last-known-good generation exists, continue serving it from PostgreSQL/cache.

### Redis

- Cache only the PostgreSQL-derived response. A miss or Redis outage falls back to PostgreSQL.
- Invalidate `team:{team_id}:squad` only after a successful database commit. Use the existing post-commit invalidation pattern where practical, but target the exact Squad key.
- If invalidation fails, log it and rely on the bounded existing TTL; optionally include the committed generation in the cache key if reliable invalidation cannot be guaranteed.
- Do not cache an unknown/not-synced response as an authoritative empty Squad.
- Redis never decides sync freshness or membership currentness.

## 11. Scheduler and Provider Credit Strategy

There is no current Squad/Membership scheduled job. The smallest practical automatic refresh is one job in the existing worker scheduler, iterating eligible local Team Master rows from PostgreSQL and deduplicating by `(provider, provider_team_id)`. Do not rediscover Leagues/Teams from API-Football during every Squad refresh.

Recommended starting policy, subject to API-Football plan/budget approval:

- One off-peak refresh per Team every 24 hours, matching the current Squad cache's general freshness scale; allow a longer interval if credit budget requires it.
- One scheduler job with `max_instances = 1`, bounded global concurrency, and the per-Team DB lock. Avoid parallel page collection beyond provider limits.
- No provider call from user GETs. Admin full refresh uses exactly the same `PlayerSyncService` path and lock.
- Bounded retry only for transient transport/5xx failures, with backoff/jitter and provider `Retry-After` where available. Do not retry permanent 4xx or empty results. Defer rate-limited Teams to a later run.
- A failed Team does not block other Teams, but reports its own failure. Never report global success while silently skipping a Team identity error.
- Cache invalidation occurs only after that Team transaction commits.

The current admin photo route is a separate provider-consuming path that does not persist Membership. Either keep it explicitly photo-only/deprecated during a transition or deliberately adapt it to invoke the shared full-sync method. Do not leave two admin operations both presented as authoritative Squad refresh. Approval is required before changing its side effects.

## 12. Transaction and Failure Safety

For each Team:

1. Fetch and validate all provider pages outside the write transaction while holding the Team lock.
2. Start a transaction; resolve/upsert Players without swallowing per-player failures.
3. Acquire all membership Player locks in deterministic ascending local ID order.
4. Reconcile all observed Memberships and confirmed absences; do not reconcile if any required identity conflicts.
5. Persist the successful generation/count/time in the same transaction.
6. Commit once; only then invalidate Redis and report success.

Any Player upsert, membership close/create, uniqueness, or state write failure rolls back the complete Team transaction. In particular, closing an old membership and creating its replacement must be atomic. Never close the old row first and allow a failed new insert to leave no current membership.

For `FAILED`, `PARTIAL`, or `IDENTITY_ERROR`, preserve the last successful membership snapshot and generation. Record the attempt outcome/error separately when possible. A database failure must be surfaced, not converted to a successful empty response.

## 13. Implementation Phases (After Approval)

Each phase is independently reviewable and can be rolled back before the next phase. Filenames below are expected scope, not edits made in this design phase.

### Phase 0 — Contract and compatibility decisions

- **Objective:** Confirm provider paging/`errors`/Team identity/position semantics; approve first-sync API status, legacy ID semantics, shirt-number field, refresh interval, and photo-route behavior.
- **Files:** None.
- **Database:** None.
- **Tests:** None; review provider's published contract offline and document approved decisions.
- **Acceptance:** No ambiguous completeness or consumer behavior remains.
- **Rollback:** No code or data to roll back.

### Phase 1 — Strict provider snapshot result

- **Objective:** Make collection report the five explicit outcomes and reject incomplete/ambiguous provider snapshots.
- **Files:** `app/providers/player_provider.py`; focused provider tests, preferably a dedicated `tests/test_player_provider.py` or existing provider/rebuild tests.
- **Database:** None.
- **Tests:** Complete pagination, missing/malformed paging, changing totals, page failure, provider `errors`, malformed response, wrong Team, empty success, duplicate identical/conflicting IDs.
- **Acceptance:** No incomplete response can be mistaken for `SUCCESS_COMPLETE`/`SUCCESS_EMPTY`; no provider request is made by this phase's tests.
- **Rollback:** Revert provider result contract and associated tests; no data migration.

### Phase 2 — Minimal persistence metadata

- **Objective:** Store membership attributes and per-Team last-success generation/outcome.
- **Files:** `app/models/player_team_membership.py`, `app/models/team_squad_sync_state.py` (new), `app/models/__init__.py`, `app/repositories/team_squad_sync_state_repository.py` (new), `app/repositories/player_team_membership_repository.py`, one new Alembic migration, focused model/repository/migration tests.
- **Database:** Add four nullable Membership fields; create one-row-per-Team sync-state table and FK. No full snapshot table.
- **Tests:** Existing rows remain valid/null; successful empty state stores count zero; generation changes only on complete outcome; migration upgrade/downgrade guard.
- **Acceptance:** State represents never-synced, complete-empty, last-successful, and last-failed distinctly without raw payload duplication.
- **Rollback:** Disable code depending on new metadata first. Downgrade only if loss of populated metadata is approved; otherwise restore the previous application version while retaining additive schema.

### Phase 3 — Atomic sync and lifecycle

- **Objective:** Refactor the existing Player sync path to use complete collection, strict identity validation, safe absence handling, transaction boundaries, and shared locking.
- **Files:** `app/services/player_sync_service.py`, `app/services/player_team_membership_service.py`, `app/repositories/player_team_membership_repository.py`, `app/services/resource_lock.py`, `app/repositories/team_squad_sync_state_repository.py`; focused provider/sync/membership/lock tests.
- **Database:** Use Phase 2 fields/table. No additional schema unless test evidence finds a concrete missing invariant.
- **Tests:** Same-Team idempotency; one omission vs two complete omissions; partial/failure never closes; empty snapshot; cross-Team conflict; explicit atomic confirmation; rejoin creates a new interval; rollback on insert failure; two simultaneous Team jobs; lock release on exception; stale generation rejection.
- **Acceptance:** One Team transaction is all-or-nothing; one current membership per Player/provider; provider-only evidence is never labeled an official transfer.
- **Rollback:** Stop new sync triggers and revert orchestration; keep additive data. Do not restore the former single-observation Team change behavior.

### Phase 4 — PostgreSQL-first Squad reads

- **Objective:** Replace provider-on-cache-miss and per-player lookups with a batched PostgreSQL projection.
- **Files:** `app/services/team_service.py`, `app/repositories/player_team_membership_repository.py`, `app/api/teams.py`, `app/api/v2/player_contracts.py`, relevant response schemas (likely `app/schemas/team.py` and v2 contract schema), Squad read tests.
- **Database:** Reads Phase 2 state and Membership fields; no new schema.
- **Tests:** Both route versions hit PostgreSQL on cache miss/Redis outage; zero provider calls on all read paths; canonical v2 IDs; legacy provider-ID compatibility; known-empty vs never-synced behavior; last-known-good after failed attempt.
- **Acceptance:** No normal GET calls API-Football; current roster is precisely the latest complete generation.
- **Rollback:** Restore previous read routing only if required, but do not reintroduce provider-on-demand without explicit approval; keep additive schema and feature-gate DB read rollout.

### Phase 5 — Shared admin/scheduler trigger and cache lifecycle

- **Objective:** Wire one manual and one optional scheduled trigger to the same sync path and invalidate the correct cache after commit.
- **Files:** `app/api/admin_player_sync.py`, `app/services/scheduler.py`, worker registration module(s), `app/services/team_service.py` or existing cache helper, trigger/scheduler/cache tests.
- **Database:** No new schema beyond Phase 2.
- **Tests:** Team selection/deduplication; max concurrency; per-Team lock shared by admin/job; post-commit-only Squad-key invalidation; cache failure handling; rate-limit/retry behavior; disabled scheduler does not call provider.
- **Acceptance:** No duplicate authoritative sync path; provider credit estimate approved; route/job outcomes surface failures.
- **Rollback:** Disable the scheduled job first; retain the manual path or roll back its route separately. Leave cache TTL as fallback.

### Phase 6 — Controlled rollout and deprecation

- **Objective:** Observe DB-derived behavior and retire or explicitly retain obsolete photo/rebuild paths.
- **Files:** `app/services/player_master_rebuild_service.py` only if deprecating/refactoring; `app/api/admin_player_sync.py` if photo-route compatibility changes; tests and operational configuration.
- **Database:** None.
- **Tests:** Staging integration with mocked provider, disposable PostgreSQL migration/integration tests, API response contract tests, no production sync in automated validation.
- **Acceptance:** Metrics show complete/partial/failed/identity outcomes, latest successful generation, DB read use, and cache invalidation; Flutter compatibility is verified separately before client changes.
- **Rollback:** Disable scheduler and revert route/read feature flags; preserve Membership history and additive metadata.

## 14. Regression Test Requirements

Before any production rollout, include focused automated tests for:

- Provider pagination and completeness outcomes, including explicit empty versus provider error.
- No writes or generation advance for partial, failed, malformed, or identity-conflict snapshots.
- Player identity uniqueness and safe handling of legacy/ambiguous rows.
- Same-Team idempotency and membership shirt-number updates.
- One complete absence hides a player from the latest roster projection but does not close history; two consecutive complete absences close only that Team association.
- Incomplete snapshots never increment absence evidence.
- Positive observation at a second Team does not close the existing current membership on its own.
- Explicit confirmed changes close/open atomically; failed new insert leaves old current row intact.
- Rejoining a historical Team creates a new interval.
- Partial unique index and sorted Player-lock behavior under concurrent Team syncs.
- Team lock acquired before provider fetch, held through commit, and released on every outcome.
- Old provider result cannot overwrite a newer local generation; document inability to detect provider-side stale payloads.
- Both GET endpoints use one DB projection and make zero provider calls, including cache miss/Redis outage.
- Successful empty differs from never-synced; failed refresh serves last-known-good; no unknown condition is cached as an authoritative empty.
- Squad cache invalidates only after commit and uses the exact Squad key.
- Admin and scheduler triggers share the same sync method; no accidental duplicate scheduler registration.
- Migration upgrade and guarded downgrade preserve existing rows and current-membership constraint.

Existing tests are mocked/unit-level evidence only. Add at least one disposable PostgreSQL integration test for transaction rollback, advisory locks, current-membership uniqueness, and generation/absence behavior before enabling scheduled sync.

## 15. Risks and Known Limitations

1. **Provider freshness:** Current integration has no provider observation timestamp. Local generation and timestamps cannot prove API-Football data recency.
2. **Absence quality:** Two complete omissions reduce false closures but do not prove a legal transfer or eliminate a provider's repeated stale/incorrect Squad response.
3. **Cross-Team conflict:** A Player already current at A blocks B's complete generation until A is safely closed or an operator confirms the change. This intentionally favors integrity over immediate roster freshness.
4. **Schema migration:** Membership metadata and the state table need an additive migration; operational rollback after metadata is populated is not data-loss-free.
5. **Legacy IDs:** Legacy `player_id` remains provider identity while v2 uses local identity. This inconsistency is retained for compatibility and should be deprecated only through an explicit API version decision.
6. **Age/position values:** DB-first responses may have nullable age/photo/position where provider-on-demand responses previously had values. Keep nullable response contracts and verify client expectations.
7. **Admin photo path:** The existing photo-only endpoint consumes provider data without Membership persistence. Keeping it unchanged preserves behavior but leaves a second provider-consuming path; changing its side effects requires approval.
8. **Scheduler credits:** Daily refresh cost scales with eligible Team count and page count. Confirm provider limits/credits before enabling it.
9. **Flutter:** No Flutter source was present in the backend workspace; client compatibility is unverified and no Flutter change is proposed.
10. **Runtime:** Source review does not prove that the local/deployed database, Redis, workers, or API processes are running the expected code/configuration.

## 16. Final Review

### Recommended final architecture

Reuse Player Master, Team Master, Membership history, existing TeamService read orchestration, PlayerSyncService, repositories, and the existing partial unique current-membership constraint. Add only Membership observation/roster attributes and a minimal per-Team sync-state table. Use complete provider snapshots, a session-level Team lock outside network transactions, deterministic per-Player transaction locks, a single atomic DB commit, PostgreSQL-first reads, and optional post-commit Redis caching.

This fits the frozen architecture because each module keeps its existing ownership: provider communication remains in Provider; write orchestration remains in SyncService; Membership rules remain in MembershipService/Repository; Team identity remains owned by TeamSyncService; repositories persist; the existing TeamService handles read projection.

### What should be reused

- `PlayerProvider.collect_team_squad`, after strict validation is added.
- `PlayerSyncService.sync_team_squad`, after changing it to use the collector and strict, atomic lifecycle rules.
- Existing Player Master uniqueness and PlayerRepository upsert.
- Existing Membership foreign keys, validity fields, source, partial unique index, and history rows.
- Existing TeamService as the read service and existing cache infrastructure.
- Existing scheduler framework and admin authentication/transaction conventions.

### What must change

- Provider result completeness/error/identity validation.
- Membership closure semantics: no one-observation Team change; require two complete old-Team omissions or explicit admin confirmation.
- Explicit observation/generation metadata and shirt-number storage.
- Team lock lifecycle so provider network time does not hold a write transaction.
- Public Squad GETs must read PostgreSQL and never use provider fallback.
- Correct post-commit invalidation of the Squad cache key.
- One shared full-sync path for approved admin/scheduled refreshes; clarify/deprecate the active photo-only path.

### Migration decision

**A migration is necessary** for the minimal Membership metadata and per-Team successful-snapshot state. A separate roster/Squad Snapshot table is not necessary. No Player Master table or Flutter change is proposed.

### Recommended implementation order

1. Approve provider/response/transfer semantics and credit budget.
2. Strict provider collection/outcome contract.
3. Additive persistence metadata and migration.
4. Atomic sync, membership lifecycle, and locking.
5. PostgreSQL-first API reads and compatibility tests.
6. Shared admin/scheduler triggers, correct cache invalidation, and staged rollout.
7. Deprecate or deliberately adapt the legacy photo-only path; verify Flutter separately.

### Decisions requiring explicit approval

1. Return `503 squad_not_synced` when a Team has never had a complete snapshot, or preserve a legacy empty response? The proposal recommends the explicit 503 to avoid a success-shaped unknown.
2. Approve the two-consecutive-complete-absence closure rule and `end_reason=confirmed_squad_absence`; confirm that this represents provider roster membership only, not an official transfer.
3. Should an admin confirmation route be included in the first implementation, or should cross-Team conflicts remain blocked until complete old-Team absence resolves them?
4. Approve the minimal migration: four nullable Membership columns and one per-Team sync-state table.
5. Approve adding optional `shirt_number` to the response schema and preserving legacy/v2 ID semantics.
6. Approve daily refresh only after calculating Team/page/API-credit volume; otherwise select a longer interval or manual-only refresh.
7. Keep the photo-only admin endpoint unchanged/deprecated, or make it delegate to full Squad sync with broader side effects?

### Approved implementation decisions

The implementation prompt approved PostgreSQL-first Squad reads, Redis as cache only, no closure on incomplete snapshots, two consecutive complete omissions before membership closure, and the minimum membership migration. It also required preserving the existing Team resource-locking strategy. No additional admin-confirmation endpoint or scheduler was added.
