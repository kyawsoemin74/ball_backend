# Fover Backend — Player Master Implementation Audit

## 1. Executive Summary

**Overall assessment: PARTIAL; operational status UNVERIFIED.**

The repository contains a real Player Master foundation: a provider-scoped canonical identity, conflict-safe upserts, current/historical team membership rows, complete-squad snapshot validation, persistent transfer evidence, a dynamic Squad Auto Sync state machine, and Player/Squad API routes. The main weaknesses are that profile enrichment is not implemented as a refresh lifecycle, membership history is not season-keyed, the transfer workflow has a cross-team locking gap, and Auto Sync retry/capacity semantics do not match the documented operational design.

This was a source-and-documentation audit only. No tests, migrations, live API calls, database queries, worker jobs, or application services were run. Therefore, database contents, deployed revisions, current Redis state, API runtime JSON, and current production scheduler behavior are **UNKNOWN**. Historical runtime reports are identified as historical, not treated as proof of the current runtime.

## 2. Overall Player Master Completion Assessment

| Capability | Status | Assessment |
|---|---|---|
| Canonical provider identity and duplicate prevention | **COMPLETE** (source contract); deployed constraint **UNVERIFIED** | `(provider, provider_id)` is unique in the model and PostgreSQL upserts target that constraint. |
| Provider-backed Player creation | **PARTIAL** | Squad, lineup, event, and injury paths can create/update Player rows, but they supply different subsets of profile data. |
| Full Player profile refresh | **NOT IMPLEMENTED** | The `/players?id=...` provider method has no caller; no scheduled refresh or profile freshness state was found. |
| Current Squad membership | **PARTIAL** | Complete/empty snapshots update membership and generation state, but failure isolation and concurrency have gaps. |
| Historical membership | **PARTIAL** | Closed memberships and timestamps are retained, but membership is not associated with a season or immutable season snapshot. |
| Transfer evidence lifecycle | **PARTIAL** | PENDING/CONFIRMED/CANCELLED/REJECTED logic exists and has historical isolated runtime evidence; current repository tests do not exercise the complete reconciliation path, and omission reconciliation is not protected by the same Player lock. |
| Dynamic Squad Auto Sync | **PARTIAL** | Candidate discovery, claims, leases, global locking, and retries exist; daily capacity is enforced per invocation, retry classification is too broad, and the feature is disabled by default. |
| Player and Squad APIs | **PARTIAL** | Local/provider IDs are exposed on v2 routes, but profile fields are omitted, v1 Squad IDs retain legacy provider-ID semantics, and transfer/history APIs are absent. |
| Operational verification | **UNVERIFIED** | No current database, Redis, worker, scheduler, Provider, or test run was performed. |

### Evidence conventions

- **VERIFIED FACT** means the current source or migration explicitly implements the stated behavior.
- **OBSERVATION** means a source-derived behavior or structural limitation.
- **RISK** means a plausible reliability or data-integrity consequence of that behavior.
- **UNKNOWN** means this audit did not establish current runtime/database behavior.

## 3. Feature-by-Feature Implementation Status

### 3.1 Player identity and profile

**Status: PARTIAL**

- **VERIFIED FACT:** [`Player`](../app/models/player.py#L6) stores a local integer key and provider identity. `provider_id` is non-null, and `(provider, provider_id)` has the named unique constraint at [player.py](../app/models/player.py#L54).
- **VERIFIED FACT:** [`PlayerRepository.upsert_one`](../app/repositories/player_repository.py#L68) uses PostgreSQL `ON CONFLICT` on that constraint and `COALESCE` to preserve existing non-null profile attributes when an incoming source omits them. The repository also offers a photo-only upsert.
- **OBSERVATION:** The Player model contains name, nationality, birth details, height, weight, position, preferred foot, and photo ([player.py](../app/models/player.py#L27)). It has no provider-profile refresh timestamp, source/freshness metadata, alias table, or nationality/country foreign key. `updated_at` is set by any upsert, including partial squad/event updates, so it is not a reliable “full profile last refreshed” timestamp.
- **VERIFIED FACT:** [`normalize_squad_player`](../app/services/player_sync_service.py#L82) persists provider ID, name, nationality, position, and photo, while explicitly setting first/last name, birth details, height, weight, and preferred foot to null. Existing values survive the nulls through repository upsert, but newly created squad-only Players remain sparse.
- **VERIFIED FACT:** [`PlayerProvider.get_player`](../app/providers/player_provider.py#L16) calls `GET /players` with an ID. A repository search found no caller of this provider method. The method is a transport capability, not a profile-refresh workflow.
- **OBSERVATION:** Other writers are partial-data paths: fixture lineup syncing ([`sync_fixture_lineups`](../app/services/player_sync_service.py#L788)), event syncing ([`EventSyncService`](../app/services/event_sync_service.py#L21)), injury syncing ([`injury_service.py`](../app/services/injury_service.py#L246)), and event identity reconciliation ([`PlayerEventReconciliationService`](../app/services/player_event_reconciliation_service.py#L16)). These may create or update a Player when the provider identity is absent locally, but are not a canonical full-profile refresh schedule.
- **RISK:** Provider data corrections, missing attributes, and profile staleness cannot be systematically detected or recovered without a separate refresh policy and freshness state.

### 3.2 Provider discovery and snapshot validation

**Status: PARTIAL**

- **VERIFIED FACT:** The implemented Player provider is API-Football. [`PlayerProvider`](../app/providers/player_provider.py#L10) exposes `GET /players?id=...`, `GET /players/squads?team=...`, fixture lineups, fixture events, and top scorers (methods at lines 16–22 and 312–322).
- **VERIFIED FACT:** [`collect_team_squad`](../app/providers/player_provider.py#L24) collects all advertised pages, validates the requested Team identity, response structure, pagination metadata, and stable page totals, then deduplicates identical player identities and rejects conflicting duplicates. A non-complete response is returned as a typed outcome rather than treated as an empty Squad.
- **VERIFIED FACT:** In the metadata-enabled path, provider requests are made with `retries=0` ([player_provider.py](../app/providers/player_provider.py#L48)); HTTP status and `Retry-After` are returned as metadata. Exceptions become failed snapshots; malformed or incomplete data becomes PARTIAL; Team identity mismatch becomes IDENTITY_ERROR.
- **OBSERVATION:** Squad Auto Sync eligibility is not “all provider Teams.” [`TeamRepository.list_squad_auto_sync_candidates`](../app/repositories/team_repository.py#L53) requires an allowed League, API-Football provider identities, a matching `Team.current_season`, and a `LeagueSeason.current=True` row. Population is recalculated from those database joins.
- **UNKNOWN:** No current provider request, API quota, current eligible-Team count, or live provider error behavior was checked.

### 3.3 Identity resolution and duplicate handling

**Status: PARTIAL**

- **VERIFIED FACT:** [`resolve_provider_player_identity`](../app/services/player_identity_resolution_service.py#L90) looks up the exact normalized provider tuple first. It returns explicit statuses for invalid, existing, ambiguous, or create-new identity results; approximate name-only identity matching is not used for ordinary Player identity.
- **VERIFIED FACT:** The resolver can optionally reuse a uniquely matching Player with an empty provider ID based on name and nationality ([player_identity_resolution_service.py](../app/services/player_identity_resolution_service.py#L116)). However, the declared Player model requires `provider_id NOT NULL` ([player.py](../app/models/player.py#L24)), so that legacy-candidate route appears unreachable under the declared schema unless the deployed schema differs.
- **VERIFIED FACT:** [`resolve_lineup`](../app/services/player_identity_resolution_service.py#L284) does more than read/resolve: it invokes `PlayerSyncService.upsert_player` for eligible new or updated identities (lines 337 and 398).
- **RISK:** The resolver’s legacy null-ID recovery capability and the schema’s NOT NULL requirement disagree. **UNKNOWN:** Whether any deployed legacy rows/schema make that path relevant.

### 3.4 Team Squad membership and snapshots

**Status: PARTIAL**

- **VERIFIED FACT:** [`PlayerTeamMembership`](../app/models/player_team_membership.py#L7) links a Player to a local Team and stores provider Team identity, `valid_from`, `valid_to`, current status, source, shirt number, observation time, successful generation, and end reason. A partial unique index allows at most one current membership per provider/Player (lines 17–22); Player and Team are foreign-key references (lines 30–31).
- **VERIFIED FACT:** [`PlayerSyncService.sync_team_squad`](../app/services/player_sync_service.py#L519) validates Team identity and snapshot outcome, rejects invalid/duplicate provider Player IDs, upserts Players, reconciles the complete Squad, and records successful generation inside a nested transaction (lines 650–736). Only SUCCESS_COMPLETE and SUCCESS_EMPTY advance generation.
- **VERIFIED FACT:** Membership snapshot handling is in [`record_complete_squad`](../app/services/player_team_membership_service.py#L491); it updates present Players and reconciles missing members across successful generations. The repository closes ordinary omissions after two generations.
- **OBSERVATION:** Membership rows contain no season ID, season string, or snapshot table. Historical employment periods exist as timestamps, not season-scoped roster versions.
- **RISK:** Historical queries cannot authoritatively answer “Squad at season X” from an explicit season relation; a later Team season transition continues the same membership timeline.

### 3.5 Transfer handling

**Status: PARTIAL**

- **VERIFIED FACT:** [`PlayerTeamTransferEvidence`](../app/models/player_team_transfer_evidence.py#L16) stores provider/Player identity, old/new Teams, generation/time evidence, expiry, terminal timestamps/reasons, and old/new membership IDs. Model and migration constraints cover status vocabulary, differing Teams, and required fields for CONFIRMED/CANCELLED/REJECTED states. Partial unique indexes prevent duplicate PENDING and duplicate confirmed evidence.
- **VERIFIED FACT:** [`PlayerTeamMembershipService`](../app/services/player_team_membership_service.py#L159) implements confirmation, Team B appearance, Team A omission, cancellation on reappearance, expiry handling, and membership transition. The behavior aligns in substantial part with the approved policy in [`PLAYER_TRANSFER_HANDLING_IMPLEMENTATION_PLAN.md`](./PLAYER_TRANSFER_HANDLING_IMPLEMENTATION_PLAN.md#L32): complete evidence, two distinct Team A omission generations, lazy seven-day expiry, preservation of old membership, and exact Player identity.
- **VERIFIED FACT:** The approved policy requires no wall-clock expiry job; expiry is evaluated during later valid reconciliation. A missing scheduled expiry job is therefore not a gap.
- **RISK — concurrency boundary:** `record_complete_squad` acquires blocking Player locks only for IDs in the incoming Squad ([player_team_membership_service.py](../app/services/player_team_membership_service.py#L533)). It then reconciles omitted current members in a separate loop ([same file](../app/services/player_team_membership_service.py#L593)) without acquiring those omitted Players’ locks. A Team A omission and a different Team B appearance for the same Player can therefore enter transfer reconciliation under different Team locks without sharing the intended Player lock.
- **RISK — schema validation:** The model/migration do not enforce that a PENDING evidence row has non-null `expires_at`, although expiry is part of the transfer contract. Repository logic sets expiry, but direct or faulty writes are not prevented by a database check.
- **TEST EVIDENCE LIMITATION:** `test_player_team_transfer_full_service_postgresql.py` is named as a full-service test, but [`test_full_service_team_b_first_then_team_a_omissions`](../tests/test_player_team_transfer_full_service_postgresql.py#L56) inserts a PENDING row with `PlayerTeamTransferEvidenceRepository.create_pending` directly; it does not call `PlayerSyncService.sync_team_squad` or `PlayerTeamMembershipService.record_complete_squad`.
- **TEST EVIDENCE LIMITATION:** The PostgreSQL concurrency test [`test_concurrent_duplicate_pending_evidence_is_one_row`](../tests/test_player_team_transfer_concurrency_postgresql.py#L149) concurrently creates duplicate PENDING evidence under the Player advisory lock. It does not concurrently reconcile Team A omission and Team B appearance.
- **HISTORICAL EVIDENCE:** The prior [transfer PostgreSQL runtime report](./PLAYER_TRANSFER_HANDLING_POSTGRESQL_RUNTIME_VERIFICATION_REPORT.md#L1) claims an isolated manual service-transition probe succeeded and separately says real concurrent Team A/Team B sync was not tested. This is historical documentation, not a current runtime check. The checked-in test named “full service” does not reproduce that manual end-to-end probe.
- **UNKNOWN:** No current A→B→C, A→B→A, opposing-sync, worker-restart, or real concurrent service run was performed.

### 3.6 Squad Auto Sync

**Status: PARTIAL; operationally UNVERIFIED**

- **VERIFIED FACT:** [`SquadAutoSyncService.get_capacity_and_backlog`](../app/services/squad_auto_sync_service.py#L75) recalculates eligible Teams and derives steady/catch-up targets from eligible population and refresh windows. It tracks never-synced, overdue, due, retry, running, failed, and fresh groups.
- **VERIFIED FACT:** [`TeamSquadSyncState`](../app/models/team_squad_sync_state.py#L7) persists per-Team successful generation, last result, retry state, lease, claim token, provider-attempt/page metadata, and timestamps. [`claim_team`](../app/repositories/team_squad_sync_state_repository.py#L100) uses a row lock and only claims PENDING/RETRY_WAIT states; expired claims can be recovered.
- **VERIFIED FACT:** The scheduler registers `sync_squad_auto` at the configurable interval with `max_instances=1` ([`scheduler.py`](../app/services/scheduler.py#L554), [registration](../app/services/scheduler.py#L662)). The job takes a PostgreSQL session advisory lock before starting a batch ([scheduler.py](../app/services/scheduler.py#L525)).
- **OBSERVATION — feature flag:** Auto Sync is disabled by the default `SQUAD_AUTO_SYNC_ENABLED=False` ([`config.py`](../app/core/config.py#L43)). Source presence does not establish that it is enabled in any deployed Worker.
- **RISK — capacity is per invocation, not daily:** `run_batch` caps each invocation by `operational_daily_capacity` ([`squad_auto_sync_service.py`](../app/services/squad_auto_sync_service.py#L397)). There is no daily usage counter in the state model/repository. With the default one-hour interval and default capacity of 50 ([config.py](../app/core/config.py#L46)), persistent backlog could be processed in multiple 50-Team runs per day; 50 is not enforced as a 24-hour total.
- **RISK — retry classification:** `_record_provider_failure` treats every PARTIAL or FAILED result as retryable ([squad_auto_sync_service.py](../app/services/squad_auto_sync_service.py#L267)). Thus malformed provider data represented as PARTIAL and permanent client/authentication failures represented as FAILED can be retried. Only HTTP 429 gets explicit handling; 4xx/5xx/network errors are not classified according to their permanence. Provider collection’s `retries=0` avoids nested per-page retries, but service-level retry classification remains broad.
- **RISK — failure-state selection:** FAILED/EXHAUSTED rows with no successful generation or an overdue last completion can be classified as never-synced/overdue, while `claim_team` only accepts PENDING/RETRY_WAIT. Such rows can remain selected/backlogged but unclaimable.
- **RISK — misleading aggregate result/metrics:** `run_batch` returns top-level `success: True` even when individual results report failures ([squad_auto_sync_service.py](../app/services/squad_auto_sync_service.py#L583)). Provider attempt and HTTP-429 metrics are incremented before failure dispatch (lines 500–502) and again inside `_record_provider_failure` (lines 282 and 286), so those failure counts can be double-counted.
- **RISK — DB transaction across network I/O:** The provider collection call occurs inside `sync_and_commit`, which is invoked by `run_with_resource_lock` on an open DB session/transaction ([squad_auto_sync_service.py](../app/services/squad_auto_sync_service.py#L451), [provider call](../app/services/squad_auto_sync_service.py#L481), [lock wrapper](../app/services/squad_auto_sync_service.py#L551)). This differs from the approved design’s fetch-outside-transaction sequence ([Auto Sync plan](./PLAYER_SQUAD_AUTO_SYNC_IMPLEMENTATION_PLAN.md#L560)).
- **OBSERVATION — outcome semantics:** A Team made ineligible during the callback returns `INELIGIBLE` with `success: False` and resets its claim; a Team rejected by `_get_team` is reported as `IDENTITY_ERROR`. These are not a consistent explicit skip outcome. No retry is scheduled by the ineligible branch, but the early `_get_team` branch leaves the lease for later recovery.
- **CURRENT SOURCE VS HISTORICAL REPORT:** The older [existing-Docker end-to-end report](./PLAYER_SQUAD_AUTO_SYNC_EXISTING_DOCKER_END_TO_END_VERIFICATION_REPORT.md#L1) says the callback still takes a required `db` parameter and fails with TypeError. In the current audited source, `sync_and_commit` is zero-argument and matches [`run_with_resource_lock`](../app/services/resource_lock.py#L87), which invokes `operation()` with no arguments. The documented signature defect is stale relative to this source snapshot. No fresh runtime execution was performed to confirm the full path.
- **UNKNOWN:** Current Worker flag values, database eligibility, actual schedule registration, provider request volume, and current deployed source are not verified.

### 3.7 Player profile refresh

**Status: NOT IMPLEMENTED**

- **VERIFIED FACT:** The provider has a single-Player `/players?id=...` method, but no caller exists in the source search. No profile-refresh Scheduler job or profile-refresh state was found.
- **OBSERVATION:** `updated_at` tracks any Player upsert rather than successful full profile refresh. There is no `last_profile_refresh_at`, refresh status, per-Player retry state, or profile completeness signal.
- **RISK:** New Players discovered by Squad/lineup/event/injury data can remain incomplete indefinitely. Existing profile fields may be retained when later payloads omit them, but no mechanism requests the omitted fields.

### 3.8 Season and historical roster behavior

**Status: PARTIAL**

- **VERIFIED FACT:** Membership rows preserve closed periods, observation generations, and end reasons. The Squad Auto Sync candidate query is scoped to the Team’s current LeagueSeason.
- **OBSERVATION:** Neither the membership model nor its base migration contains a season foreign key or season label ([membership model](../app/models/player_team_membership.py#L30), [membership migration](../alembic/versions/9a1b2c3d4e5f_add_player_event_identity_and_membership.py#L18)). A current Team-season change affects candidate eligibility, not the membership identity/history schema.
- **RISK:** Historical roster reconstruction by season depends on dates and external assumptions; there is no explicit season snapshot or season-scoped uniqueness.
- **UNKNOWN:** No live data was queried to verify membership/season consistency, duplicate historical rows, or orphan counts.

## 4. Database and Data Integrity Audit

This section audits declared models/migrations only. No live PostgreSQL query was run, so current records, installed constraints, indexes, and Alembic revision are **UNKNOWN**.

| Table | Declared purpose and key integrity | Gaps / evidence |
|---|---|---|
| `players` | Canonical profile; integer `player_id` PK; provider ID non-null; unique `(provider, provider_id)`; optional profile columns. [Model](../app/models/player.py#L6), [initial migration](../alembic/versions/5d5d1902d0d5_add_player_master_table.py#L1). | No current row/duplicate audit; no profile freshness/alias structure; `birth_date` is nullable `DateTime`; nationality is plain text. |
| `player_team_memberships` | Integer PK; FKs to Player and Team; provider Team identity; effective timestamps/current flag; unique identity constraint plus partial one-current-per-provider/Player index. [Model](../app/models/player_team_membership.py#L7), [membership migration](../alembic/versions/9a1b2c3d4e5f_add_player_event_identity_and_membership.py#L18). | No season FK; nullable `valid_from` weakens ordinary SQL unique protection for duplicate rows with NULL; no DB check tying `is_current` to `valid_to`. |
| `player_team_transfer_evidence` | Integer PK; FKs to Player/Teams/memberships; lifecycle checks and partial unique pending/confirmed indexes. [Model](../app/models/player_team_transfer_evidence.py#L16), [migration](../alembic/versions/20261127_add_player_team_transfer_evidence.py#L1). | No DB invariant requiring PENDING `expires_at`; no live constraint/data verification. |
| `team_squad_sync_state` | Team PK/FK; successful generation, outcomes, status, retries, lease, token, last provider attempts/pages. [Model](../app/models/team_squad_sync_state.py#L7), [base migration](../alembic/versions/20261127_team_squad_membership.py#L1), [state extension](../alembic/versions/20261202_squad_auto_sync_state.py#L1). | Per-Team state only; no persisted daily capacity counter or profile refresh state. Actual deployed revision unknown. |
| `match_events` | Player and assist local IDs/provider IDs are integrated with event identity paths; see [event identity migration](../alembic/versions/9a1b2c3d4e5f_add_player_event_identity_and_membership.py#L14) and `PlayerEventReconciliationService`. | No live FK/orphan/data-quality query was run. |

**Not audited as Player Master-owned tables:** `teams`, `league_seasons`, injury records, and cached match data are dependencies or consumers. Their live rows were not queried. The Player Master stores a local Team FK and provider Team identity in each membership; candidate discovery also depends on AllowedLeague/League/LeagueSeason state.

## 5. Transfer Handling Audit

**Status: PARTIAL**

The implementation has the main approved lifecycle states and records exact Player/Team evidence. The policy clauses for pending evidence, confirmation, cancellation, expiry, and repeated transfers are in the approved [transfer plan](./PLAYER_TRANSFER_HANDLING_IMPLEMENTATION_PLAN.md#L32). Current implementation paths are `record_complete_squad`, `_reconcile_team_b_appearance`, `_reconcile_team_a_omission`, and `_try_confirm_transfer` in [player_team_membership_service.py](../app/services/player_team_membership_service.py#L159).

| Scenario/policy | Source finding | Status |
|---|---|---|
| Team B appearance and Team A omission can create PENDING | Reconciliation helpers persist evidence in PostgreSQL. | Implemented in source; not fully covered by checked-in end-to-end test. |
| Two distinct Team A omission generations | Generation fields and reconciliation logic gate confirmation. | Implemented in source; concurrency/runtime unverified. |
| Partial/failed/identity-invalid snapshot cannot advance generation | `PlayerSyncService` only records success for complete/empty outcomes. | Implemented in source. |
| Team A reappearance cancels pending evidence | Reconciliation cancels on valid old-Team appearance. | Implemented in source; scenario test coverage incomplete. |
| Seven-day lazy expiry | Evidence stores expiry and service/repository evaluates due evidence on reconciliation. | Implemented in source and historical repository runtime report; current runtime unverified. |
| Preserve old membership and create new one on confirmation | Membership IDs are stored on confirmed evidence; historical membership is retained. | Implemented in source; no current complete flow execution. |
| A→B→C and A→B→A | State representation allows successive evidence rows and historical memberships. | **UNVERIFIED**; current checked-in full-service test does not execute these paths. |
| Opposing concurrent Team syncs | Present-player locks exist, but omitted-player reconciliation does not take that lock. | **PARTIAL / RISK**; approved serialization boundary is incomplete. |

No backend transfer endpoint, response contract, transfer event feed, or external transfer endpoint was found. Frontend behavior cannot be established from this backend source.

## 6. Squad Auto Sync Audit

**Status: PARTIAL**

### Dynamic discovery and scheduling

- Candidate population is recalculated dynamically from allowed Leagues, current LeagueSeason, and provider identities in [TeamRepository](../app/repositories/team_repository.py#L17).
- The target formula is population/refresh-window based; catch-up debt is factored in by [SquadAutoSyncService](../app/services/squad_auto_sync_service.py#L75).
- The APScheduler job is registered at a configurable interval, default 3,600 seconds, with `max_instances=1`; the job also uses a global advisory lock ([scheduler.py](../app/services/scheduler.py#L525)).
- Settings default to disabled, 7-day refresh, hourly interval, batch size 50, capacity 50, five retries, 900-second base delay, 86,400-second maximum delay, and 900-second lease ([config.py](../app/core/config.py#L43)).

### State, retry, and reliability

- Durable per-Team claims, lease recovery, retry due times, and token validation exist in [TeamSquadSyncStateRepository](../app/repositories/team_squad_sync_state_repository.py#L25).
- Retry delay is exponential and bounded. HTTP 429 may use `Retry-After`; however, retryability is decided from the coarse snapshot outcome rather than a complete network/HTTP/data classification.
- FAILED/EXHAUSTED state selection, per-invocation capacity, broad PARTIAL/FAILED retrying, double metrics, in-transaction Provider calls, and top-level success masking per-Team failures are detailed in section 3.6.
- The auto-sync config flag is off by default; operational execution is therefore **UNVERIFIED**, not established by code registration.

## 7. Player Profile Refresh Audit

**Status: NOT IMPLEMENTED**

There is no scheduled full-profile retrieval path. The `/players` provider method is unused; current player discovery/upsert mainly comes from Squad snapshots and match lineup/event/injury sources. These writes are partial and have no refresh timestamp or completeness target. No rate-limit budget, missing-profile queue, retry state, or stale-profile recovery was found.

## 8. Season and Historical Squad Audit

**Status: PARTIAL**

The membership table retains temporal membership and omission generation history but does not store a LeagueSeason/season identifier. Auto Sync selects Teams based on their current season and a current LeagueSeason record; this does not create historical season roster snapshots. The system can represent a succession of memberships over time, but the API exposes only current Squad projection. No actual historical roster query or season transition was run.

## 9. API and Frontend Integration Audit

All JSON shapes below are derived from current handler serialization and Pydantic response models. No HTTP request was made, so actual runtime serialization and frontend consumption are **UNVERIFIED**.

| Method and route | Handler and source | Response behavior |
|---|---|---|
| `GET /api/v2/players/{player_id}` | [`get_player_by_local_id`](../app/api/v2/player_contracts.py#L50), registered by [main.py](../app/main.py#L164) | 404 if missing; returns `player_id` (local), `provider`, `provider_player_id`, name, first/last name, nationality, position, photo, created/updated timestamps. It omits stored birth, physical, and preferred-foot fields. |
| `GET /api/v2/players/provider/{provider}/{provider_player_id}` | [`get_player_by_provider_identity`](../app/api/v2/player_contracts.py#L38) | Same source-derived shape as local detail; exact provider tuple lookup; 404 if missing. |
| `GET /api/teams/{team_id}/squad` | [`get_team_squad`](../app/api/teams.py#L28), registered with `/api/teams` in [main.py](../app/main.py#L160) | Reads current cached/database projection. 503 when not synchronized; 404 on missing/error. `TeamSquadPlayer` exposes `player_id`, name, age, nationality, position, photo ([schema](../app/schemas/team.py#L46)). |
| `GET /api/v2/teams/{team_id}/squad` | [`get_team_squad_v2`](../app/api/v2/player_contracts.py#L61) | Maps legacy provider ID to `provider_player_id` and local ID to `player_id`; v2 schema includes both IDs ([player_v2.py](../app/schemas/player_v2.py#L23)). 503 if unsynchronized; 404 on missing/error. |
| `GET /api/v2/leagues/{league_id}/topscorers/{season}` | [`get_top_scorers_v2`](../app/api/v2/player_contracts.py#L85) | Resolves each provider Player ID to local master ID; `player_id` may be null if no Player Master record exists. |
| `GET /api/v2/matches/{match_id}/events` and `/lineup` | Handlers at [player_contracts.py](../app/api/v2/player_contracts.py#L112) | Events expose local and provider Player/assist IDs through `EventResponseV2`; lineup returns cached payload with an open-ended schema. |
| `POST /api/admin/players/squad-photos/sync/{team_id}` | [`sync_team_squad_photos`](../app/api/admin_player_sync.py#L59) | Admin-only manual full Squad sync; response reports success/outcome/generation, Player/photo counts, membership counts, and error. Uses a Team resource lock, commits, then invalidates Squad cache. |

**Important API observations**

- v1 Squad projection constructs `player_id` from the provider ID and separately carries `local_player_id`/`provider_player_id` ([`TeamService.get_cached_team_squad`](../app/services/team_service.py#L189)). The v1 schema has no fields for the latter IDs, so response-model serialization exposes the legacy `player_id` shape and drops the extras.
- v2 Squad intentionally normalizes `player_id` to the local Player Master ID and preserves the provider ID.
- The v2 Player detail serializer does not expose all model profile attributes.
- No historical Squad/membership API, Player list/search API, transfer API, or profile refresh API was found.
- Squad cache invalidation is performed after successful manual/Auto Sync commits. Cache read/write errors fall back to the database in the Squad read service.

## 10. Scheduler and Operational Reliability Audit

**Status: PARTIAL; runtime UNVERIFIED**

- The API lifespan in [main.py](../app/main.py#L46) suppresses the notification worker when `APP_ENV=test`; the dedicated background scheduler is launched by root [`worker.py`](../worker.py#L20) through [`scheduler_service.start_scheduler`](../scheduler_service.py#L13), not by the API lifespan.
- **OBSERVATION:** `worker.py` calls `start_scheduler()` unconditionally. `SCHEDULER_ENABLED` is defined in Settings, but no application startup path was found consuming it to gate that Worker call. Therefore the setting alone does not demonstrate scheduler suppression if a Worker process is launched in a test environment.
- Scheduler jobs are registered centrally; Squad Auto Sync has its own feature flag. No Player profile refresh job is registered.
- Manual admin sync holds a transaction-scoped Team resource lock while calling `sync_team_squad`; if no snapshot is supplied, `PlayerSyncService` calls the Provider from inside that operation ([admin_player_sync.py](../app/api/admin_player_sync.py#L67), [player_sync_service.py](../app/services/player_sync_service.py#L557)). Auto Sync also fetches the Provider inside the resource-lock callback.
- Successful manual/Auto Squad sync commits before invalidating the Squad cache. Cache invalidation failure is logged; it does not roll back committed database state.
- PostgreSQL advisory locks and row claims provide meaningful idempotency/concurrency protection, but the missing lock around omitted Players limits the transfer guarantee.
- **UNKNOWN:** Current Worker count, environment flags, database/Redis targets, job logs, lease state, cache contents, and actual service health.

## 11. Test Coverage and Verification Gaps

**No tests were run for this audit.** Existing test files and historical reports are not evidence of a current passing run.

### Tests found

- Identity resolution: [test_player_identity_resolution_service.py](../tests/test_player_identity_resolution_service.py) covers exact tuple lookup, missing/ambiguous identity, and lineup behavior.
- Membership: [test_player_team_membership_service.py](../tests/test_player_team_membership_service.py) covers Player lock/savepoint behavior; [test_squad_membership_sync.py](../tests/test_squad_membership_sync.py) covers omission generations, return, identity conflicts, and non-complete snapshots.
- Provider collection: [test_player_provider_squad_snapshot.py](../tests/test_player_provider_squad_snapshot.py) covers pagination, Team identity, provider errors, 429 metadata, and duplicate/conflicting Players.
- Auto Sync: [test_squad_auto_sync_service.py](../tests/test_squad_auto_sync_service.py) covers backlog grouping, retry-share selection, and bounded exponential delay. It does not cover HTTP permanence classification, true daily capacity, transaction/network boundary, or top-level success semantics.
- Transfer repository and PostgreSQL files cover evidence persistence/constraints. The concurrency test only tests concurrent duplicate PENDING creation, not the concurrent transfer flow.

### Tracking and ignore risk

`.gitignore` ignores `tests/*` at line 13 and explicitly unignores only selected Squad tests at lines 39–42. During this audit, Git reported the following Player Master tests as present on disk but not tracked and ignored by that rule: `test_player_identity_integration.py`, `test_player_master_rebuild_service.py`, `test_player_team_transfer_evidence_repository.py`, `test_player_team_transfer_evidence_migration.py`, `test_player_team_transfer_postgresql_runtime.py`, `test_player_team_transfer_full_service_postgresql.py`, `test_player_team_transfer_concurrency_postgresql.py`, `test_squad_auto_sync_service.py`, and `test_squad_auto_sync_migration.py`. The `test_player_provider_squad_snapshot.py`, `test_squad_membership_sync.py`, `test_team_squad_membership_migration.py`, and `test_team_squad_postgres_reads.py` files are untracked but explicitly unignored.

This is a repository-tracking observation, not an instruction to stage or modify files. The working tree was already extensively dirty before this audit; those modifications were preserved.

### Verification limits

- No pytest command was run; current pass/fail counts are **UNKNOWN**.
- No live PostgreSQL revision, schema, row, orphan, duplicate, or consistency query was run.
- No live Redis/cache read, API request, Worker startup, scheduler execution, or provider request was performed.
- Historical transfer report claims an isolated runtime probe and 29 targeted tests passed; the setup/runtime reports describe earlier environments and cannot establish the current code/database state.

## 12. Architecture Violations and Responsibility Boundaries

The broad intended layering—Provider → read/service orchestration → sync orchestration → Repository → Database—is present in the core Squad path, but not consistently enforced:

1. **API read bypass:** v2 Player detail routes use `PlayerRepository` directly instead of `PlayerService` ([player_contracts.py](../app/api/v2/player_contracts.py#L38)); this is a layering inconsistency, not itself a persistence violation.
2. **Resolver performs writes:** `PlayerIdentityResolutionService.resolve_lineup` creates/updates Players through `PlayerSyncService` ([player_identity_resolution_service.py](../app/services/player_identity_resolution_service.py#L284)), combining identity resolution and write orchestration.
3. **Multiple Player writers:** Squad, lineup, event, injury, event-reconciliation, and rebuild services can call `upsert_player`. Repository upsert provides shared identity protection, but profile-field ownership and freshness are not centralized.
4. **Rebuild path is not application-wired:** `PlayerMasterRebuildService` implements scope resolution and rebuild methods ([player_master_rebuild_service.py](../app/services/player_master_rebuild_service.py#L133), [rebuild](../app/services/player_master_rebuild_service.py#L242)), but no API, Scheduler, or Worker caller was found. It also uses `record_current_squad`, not the complete-snapshot/evidence reconciliation path. It should not be treated as operational or as a safe substitute for current Squad sync.
5. **Transaction/Provider boundary:** Auto Sync and manual sync hold database resource locks/transactions while collecting Provider data, contrary to the approved Auto Sync fetch-outside-transaction design.
6. **Persistence boundary:** Repository methods generally flush rather than commit; callers own final transaction commits. This is consistent as a unit-of-work pattern, but transaction ownership is split between API handlers, scheduler callbacks, and services and should be tested as an integration contract.

## 13. Missing Features and Technical Risks

1. No scheduled full Player profile refresh using the existing `/players?id=...` provider method.
2. No profile freshness/completeness state or recovery queue.
3. Membership history is not explicitly season-scoped and there is no historical Squad API.
4. Transfer omission reconciliation does not lock the omitted Player before updating evidence/closing membership.
5. Transfer PENDING expiry is repository-enforced but not database-enforced.
6. Auto Sync retry classification retries malformed/incomplete data and permanent HTTP client/auth failures; unknown transient errors are not deliberately separated.
7. Configured daily capacity is a per-run bound, not a daily total.
8. FAILED/EXHAUSTED backlog rows can be unclaimable while continuing to appear overdue/backlogged.
9. Provider calls occur while DB transactions/resource locks are held.
10. Auto Sync aggregate success and provider attempt/429 metrics can misrepresent per-Team outcomes.
11. `SCHEDULER_ENABLED` does not gate the dedicated Worker startup path; current runtime suppression cannot be inferred from that setting.
12. Several Player Master integration/Auto Sync/transfer tests are ignored by Git and therefore absent from normal tracked test coverage unless explicitly restored to tracking.
13. No current live database or runtime audit was performed; deployed schema and actual rows may differ from the source declarations.

## 14. Prioritized Remaining Work

These are audit findings, not implementation authorization.

### Critical — before reliable production operation

1. **Close the transfer locking gap and prove cross-Team reconciliation concurrency.** Omitted Players need the same serialization boundary as observed Players; otherwise Team A and B syncs can race. Dependency: membership reconciliation and PostgreSQL concurrency tests.
2. **Establish and verify the actual operational state before enabling Auto Sync.** The feature defaults disabled and source does not establish current Worker flag/eligibility/schema state. Dependency: isolated, read-only environment verification and an end-to-end run using the dedicated test targets.
3. **Align retry decisions with error permanence.** Current broad PARTIAL/FAILED retrying can repeat permanent bad-data/auth/client failures and fail to classify unknown errors deliberately. Dependency: provider metadata/error contract and focused retry tests.

### High — important missing functionality

1. **Implement a dedicated Player profile refresh lifecycle.** Existing `/players` support is unused and profile completeness/freshness is not tracked. Dependency: approved provider selection, update-field ownership, frequency/quotas, and retry policy.
2. **Enforce capacity over the intended time window.** The setting called daily capacity is applied per hourly invocation. Dependency: persisted daily accounting or an equivalent rate-limiting policy and clock-boundary tests.
3. **Represent historical rosters by season.** Existing membership timestamps do not provide season identity or a season snapshot. Dependency: season ownership rules and migration/data backfill plan.
4. **Add API support for historical membership and transfer state if required by consumers.** There is no history or transfer endpoint, and Player detail omits stored profile fields. Dependency: frontend contract and authorization requirements.
5. **Validate transfer invariants in PostgreSQL.** In particular, prevent PENDING evidence without expiry. Dependency: migration and compatibility review.

### Medium — reliability and maintainability

1. **Separate Provider collection from locked DB commit.** Reduce transaction/connection/lock duration and follow the approved Auto Sync sequence. Dependency: claim/token revalidation and stale-worker tests.
2. **Make Auto Sync result and metrics semantics truthful.** Fix aggregate-success interpretation, double-counted provider/429 metrics, and unclaimable backlog categories. Dependency: outcome contract and regression tests.
3. **Standardize explicit skip/ineligible outcomes.** `_get_team` and callback eligibility paths currently report different failure-shaped results. Dependency: agreed SKIPPED result contract and scheduler metrics/tests.
4. **Restore tracking/visibility for the ignored Player Master tests.** The audit found relevant tests on disk but ignored by Git. Dependency: repository ownership approval; no files were staged or changed during this audit.
5. **Exercise Player/Squad API serialization and cache behavior against a verified isolated database/Redis target.** Dependency: current isolated test target verification and non-destructive tests.

### Low — optional improvements

1. Add profile completeness indicators and source provenance for operational observability.
2. Add Player aliases only if provider/name changes require a supported alias-search contract.
3. Add a list/search endpoint only when a consumer contract requires it.

## 15. Final Verdict

**PARTIAL — implementation exists, but reliable operational completion is not established.**

The canonical Player identity and core Squad/transfer data structures are real and substantially integrated. The highest-risk gaps are the unlocked omitted-Player transfer path, lack of full-profile refresh, missing season-scoped roster history, and Auto Sync retry/capacity/transaction semantics. Current production readiness, deployed migrations, live data integrity, frontend runtime payloads, and test health remain **UNVERIFIED** because this audit did not connect to runtime services or run tests.

No application code, tests, schemas, database records, Docker configuration, or services were changed or executed during this audit. The only requested deliverable created is this report.
