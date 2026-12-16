# Fover Player Master — Complete System Requirements & Gap Audit

**Audit date:** 2026-12-09  
**Mode:** Read-only source, migration, test, and documentation inspection  
**Final verdict:** **MANDATORY GAPS FOUND**

## 1. Executive Summary

The repository has a substantial Player Master foundation: a local Player primary key; provider-scoped identity uniqueness; shared resolution and upsert services; Team membership history; Squad snapshot reconciliation; persistent transfer evidence; Player-aware event and analytics relationships; Player lookup APIs; and scheduled refresh paths for match data.

The foundation is **not complete against the explicit architectural rules in this audit**. Three source-level mismatches are confirmed:

1. The shared identity resolver can reuse an empty-provider-ID Player based on matching name (and optionally nationality). This is not a permitted identity fallback.
2. Lineup resolution calls `upsert_player` for an unknown provider Player. The checked-in test named `test_lineup_creation_is_idempotent_and_preserves_canonical_player_id` encodes that behavior. This conflicts with the explicit rule that Lineup must not create Player Master records.
3. Injury data is stored in `match_injuries`, keyed and synchronized per fixture, contrary to the approved centralized player/team-level Injury master-data direction.

These are source-confirmed compliance gaps, not claims that affected production rows were found. No live database was available, so deployed constraints, duplicate/orphan counts, and production data effects are unknown.

The current Player data profile is sufficient for identity and core roster/event display: local ID, provider namespace, provider ID, and name. Full profile enrichment is not mandatory. The `/players?id=...` Provider method has no caller, and no refresh lifecycle exists; adding one is not recommended by this audit without a demonstrated requirement.

Phase boundaries remain unchanged:

- Phase 1 transfer behavior is treated as complete by user acceptance; it is not reopened.
- Phase 2 Squad Auto Sync is closed; its source is inspected but not enabled or changed.
- Phase 3 Retry / Recovery is partially implemented and paused; G1–G5 remain unresolved, and it is not resumed.
- Phase 4 Monitoring remains a separate workstream.

## 2. Audit Scope and Git Baseline

### Scope

Inspected the Player model and identity resolver; Player repository and Provider; profile normalization/upsert paths; Team membership and transfer evidence models, repositories, and services; Squad Auto Sync; Player retry contract; Lineup, events, statistics, injuries, analytics projections, APIs, scheduler jobs, relevant migrations, focused tests, and existing reports.

### Git baseline captured before inspection

- **Branch:** `old-working`
- **HEAD:** `4a4af0375b16775e2c605142800a439cb5a4afa8`
- **Initial `git status --short`:**

```text
 M docs/PLAYER_SYSTEM_RETRY_RECOVERY_EXISTING_IMPLEMENTATION_AUDIT.md
?? app/services/player_retry_contract.py
?? docs/PLAYER_SYSTEM_MONITORING_EXISTING_IMPLEMENTATION_AUDIT.md
?? docs/PLAYER_SYSTEM_MONITORING_FINAL_TECHNICAL_DESIGN.md
?? docs/PLAYER_SYSTEM_MONITORING_IMPLEMENTATION_PLAN.md
?? docs/PLAYER_SYSTEM_MONITORING_IMPLEMENTATION_PLAN_INDEPENDENT_AUDIT.md
?? docs/PLAYER_SYSTEM_RETRY_RECOVERY_FINAL_TECHNICAL_DESIGN.md
?? docs/PLAYER_SYSTEM_RETRY_RECOVERY_IMPLEMENTATION_PLAN.md
?? docs/PLAYER_SYSTEM_RETRY_RECOVERY_IMPLEMENTATION_READINESS_AUDIT.md
?? docs/PLAYER_SYSTEM_RETRY_RECOVERY_IMPLEMENTATION_REPORT.md
```

These pre-existing changes were preserved. The audit reads the current worktree, including the untracked retry contract and reports, and does not infer that the worktree is identical to HEAD.

### Verification boundary

- The read-only database tool reported **Connection not found**. No SQL query, migration, repair, Redis operation, Provider request, service sync, or deployment action was performed.
- A focused pytest invocation was attempted for the retry contract, identity resolution, Provider snapshot, and membership service tests. Pytest stopped in the repository's `isolated_test_guard` before collection because `APP_ENV=test`, exact isolated PostgreSQL targets, and isolated Redis targets were not configured. The guard verifies database identity and performs a Redis test-key write, so it was not bypassed. **No tests passed or ran in this audit.**
- Existing runtime/test reports below are historical evidence only; they do not prove current production state or current test execution.

## 3. Existing Player Master Architecture

`Player.player_id` is the canonical local integer key. `Player.provider` and `Player.provider_id` form a unique identity tuple. `PlayerRepository` reads by either local ID or that provider tuple and uses PostgreSQL conflict-safe upsert. Profile fields live on `players`; Squad membership and transfer state are separate records.

The major write paths are:

- Squad snapshots: `PlayerProvider.collect_team_squad` → `PlayerSyncService.sync_team_squad` → Player upsert → membership reconciliation.
- Lineups: `LineupSyncService.sync_lineup` → `PlayerIdentityResolutionService.resolve_lineup` → canonical lineup payload and analytics projection.
- Events: `EventSyncService` resolves scorer/assist provider IDs to local IDs and persists `MatchEvent` references.
- Injuries: `InjuryService` resolves provider IDs and writes fixture-keyed `MatchInjury` records.
- Reads: Player detail and provider-identity lookup are in v2 contracts; Team squad reads are projected from current membership; Match lineup/events are separate participation/event reads.

The architectural invariant is only partially observed across all write paths: event, membership, and analytics references use local Player IDs, but Lineup currently has a Player-creation path, the generic resolver has a name-based legacy reuse path, and the v1 Squad response's `player_id` is the numeric provider ID rather than the canonical local ID.

## 4. Complete Capability Inventory

| Capability | Requirement Category | Existing Status | Evidence | Actual Gap | Production Impact | Action Required |
|---|---|---|---|---|---|---|
| Local Player primary key and provider-scoped unique identity | MUST HAVE | IMPLEMENTED — VERIFICATION INCOMPLETE | [player.py](../app/models/player.py#L19), [player_repository.py](../app/repositories/player_repository.py#L20), [Player migration](../alembic/versions/5d5d1902d0d5_add_player_master_table.py#L39) | Source defines the constraint; deployed schema and duplicate data were not read. | Identity may not be protected in a deployment whose schema differs from source. | Verify deployed schema and data read-only before treating runtime integrity as proven. |
| Resolve provider IDs exactly; prohibit name/fuzzy identity fallback; fail conflicts | MUST HAVE | PARTIALLY IMPLEMENTED | [resolver exact lookup and legacy candidate path](../app/services/player_identity_resolution_service.py#L90), [candidate matching](../app/services/player_identity_resolution_service.py#L151) | Resolver can return a local Player based on exact name/nationality when its provider ID is empty. | Wrong local identity can be attached to a provider Player; actual incidence is unknown. | The identity path must conform to exact provider identity only; do not use name or fuzzy matching. |
| Missing identity must not produce a canonical Lineup record | MUST HAVE | IMPLEMENTED — VERIFICATION INCOMPLETE | [lineup sync gate and partial path](../app/services/lineup_sync_service.py#L300), [diagnostics-only tests](../tests/test_player_identity_resolution_service.py#L409) | Missing IDs are persisted as diagnostics and the lineup result can be partial-success; no canonical Lineup write occurs for unresolved entries. Runtime and tests were not verified in this run. | Missing Players are not silently assigned a canonical Player ID on this path. | Preserve the gate; verify the focused tests in the approved isolated test environment. |
| Lineup must not create Player Master rows | MUST HAVE | NOT IMPLEMENTED | [resolve_lineup creation branch](../app/services/player_identity_resolution_service.py#L284), [test expecting Lineup creation](../tests/test_player_identity_resolution_service.py#L212) | `CREATE_NEW` invokes `PlayerSyncService.upsert_player` from Lineup processing. | Unknown lineup participants can become Player Master records, violating ownership and unknown-player handling rules. | Remove/disable creation only through a separately approved implementation decision; this audit makes no source change. |
| Minimum Player identity/profile fields: local ID, provider, provider ID, name | MUST HAVE | IMPLEMENTED — VERIFICATION INCOMPLETE | [Player fields and constraints](../app/models/player.py#L19), [upsert validation](../app/services/player_sync_service.py#L408) | Runtime schema and existing rows not verified. | A missing identity/name would block reliable canonical records. | Verify deployed constraints/data read-only; no additional enrichment fields are needed for the identity minimum. |
| Current and historical Team membership; consistent transfer state | MUST HAVE | IMPLEMENTED — VERIFICATION INCOMPLETE | [membership model](../app/models/player_team_membership.py#L7), [membership reconciliation](../app/services/player_team_membership_service.py#L491), [transfer evidence repository](../app/repositories/player_team_transfer_evidence_repository.py#L14) | Source supports current/history and approved transfer handling; full current end-to-end reconciliation was not run here. | A runtime/schema defect could produce stale or conflicting membership; no live data evidence is available. | Preserve Phase 1 behavior; only verify against approved isolated runtime/test environments. |
| Player references use canonical local IDs across Lineup, Events, Analytics, Injury, and Squad | MUST HAVE | PARTIALLY IMPLEMENTED | [Lineup identity resolution](../app/services/player_identity_resolution_service.py#L284), [event resolution](../app/services/event_sync_service.py#L43), [analytics Player FK](../app/models/analytics.py#L161), [membership FK](../app/models/player_team_membership.py#L30) | Lineup creates Players; `MatchLineup` itself stores JSON; v1 Squad labels provider ID as `player_id`; Injuries have the approved-architecture mismatch below. | Inconsistent identifiers can confuse clients or bypass Player Master ownership. | Keep consuming modules on local IDs and correct only approved architectural violations. |
| Centralized player/team Injury master-data design | MUST HAVE | NOT IMPLEMENTED | [MatchInjury model](../app/models/injury.py#L19), [fixture-specific sync state](../app/models/injury.py#L116), [Match injury route](../app/api/matches.py#L255) | Injury entities and sync state are fixture/match scoped, not centralized player/team-level master records. | Injury state can be represented as separate fixture records rather than one player/team-level fact; exact data duplication is unknown. | Record as an approved-architecture mismatch for a separate decision; no Injury redesign is authorized here. |
| Required Player and current Squad reads | MUST HAVE | IMPLEMENTED — VERIFICATION INCOMPLETE | [v2 Player routes](../app/api/v2/player_contracts.py#L38), [v2 Squad route](../app/api/v2/player_contracts.py#L61), [Team Squad route](../app/api/teams.py#L28) | Routes and not-found/not-synced handling exist; deployed response behavior was not run. | Product clients can read local Player detail and Squad in source; deployment behavior remains unverified. | Verify route contracts in a normal isolated test/runtime environment; no additional endpoint is demonstrated as necessary. |
| Deployed schema and existing database integrity | REQUIRED FOR PRODUCTION | UNKNOWN — INSUFFICIENT EVIDENCE | Source migrations include Player uniqueness and membership/evidence constraints; no live schema/data connection was available. | Actual PK/FK/unique/index state, duplicate provider IDs, orphan references, and invalid memberships are unknown. | An unverified deployed schema/data state cannot establish that writes are protected or existing records are consistent. | Obtain approved read-only database access and verify schema plus integrity counts before claiming production integrity. |
| Operable Player/Squad refresh path and failure visibility | REQUIRED FOR PRODUCTION | IMPLEMENTED — VERIFICATION INCOMPLETE | [admin manual Squad sync](../app/api/admin_player_sync.py#L49), [Scheduler lineup/events/injuries](../app/services/scheduler.py#L618), [Squad Auto Sync gate](../app/services/scheduler.py#L525) | Manual sync exists; Auto Sync is disabled by default and closed by decision; current deployment/operator procedure was not inspected. | Current Squad snapshots may become stale if no approved operator or sync path is run. | Confirm which already-existing approved operational path is used; do not reopen Phase 2 or add monitoring here. |
| Full Player profile refresh via `/players?id=...` | NOT REQUIRED | NOT REQUIRED | [Provider method](../app/providers/player_provider.py#L16); repository search found no caller. | No full-profile refresh lifecycle or freshness timestamp exists. | Optional enrichment may remain sparse; identity, current Squad, and event functionality do not require these fields. | No additional Provider requests absent a demonstrated product need. |
| Season-keyed historical Squad API/snapshot | NICE TO HAVE | NOT IMPLEMENTED | [membership dates](../app/models/player_team_membership.py#L34), [current-only projection](../app/repositories/player_team_membership_repository.py#L239) | Closed membership periods exist, but no season-keyed snapshot or history endpoint exists. | Historical reconstruction depends on valid timestamps and a query; no product requirement for a history API was established. | No action unless a concrete historical-roster use case is approved. |
| Extra profile enrichment fields (birth details, height, weight, foot, photos) | NICE TO HAVE | PARTIALLY IMPLEMENTED | [Player profile fields](../app/models/player.py#L27), [Squad normalization](../app/services/player_sync_service.py#L82) | Some fields can remain null because Squad payloads omit them and full profile refresh is not called. | Display enrichment may be incomplete but canonical identity remains usable. | Retain optionality; do not expand Provider usage to fill fields without requirement. |
| General Player retry/recovery framework | DEFERRED | DEFERRED / PAUSED | [retry contract](../app/services/player_retry_contract.py#L1), [Phase 3 report](./PLAYER_SYSTEM_RETRY_RECOVERY_IMPLEMENTATION_REPORT.md#L1) | Shared policy helpers are not integrated into Player domain lifecycles; G1–G5 remain unresolved. | Existing per-domain retries remain separate; this is not a dependency for basic canonical identity/membership. | Keep paused; no Phase 3 work is authorized by this audit. |
| Squad Auto Sync Phase 2 | DEFERRED | CLOSED BY USER DECISION | [dynamic capacity and backlog](../app/services/squad_auto_sync_service.py#L86), [feature gate](../app/core/config.py#L44), [scheduler registration](../app/services/scheduler.py#L662) | Source exists and is gated; no current execution was performed. | Squad freshness depends on approved existing/manual operation while Auto Sync remains closed. | Do not enable, modify, hard-code a population, or reopen Phase 2. |
| Transfer Phase 1 behavior | DEFERRED | CLOSED BY USER DECISION | [transfer implementation report](./PLAYER_TRANSFER_HANDLING_IMPLEMENTATION_REPORT.md#L1), [accepted service path](../app/services/player_team_membership_service.py#L419) | User acceptance closes the phase; this audit did not re-run the full transfer suite. | Historical reports cannot prove current runtime state, but no reopening is proposed. | Do not reopen Phase 1; retain accepted behavior. |
| Monitoring Phase 4 | DEFERRED | DEFERRED / PAUSED | [monitoring audit](./PLAYER_SYSTEM_MONITORING_EXISTING_IMPLEMENTATION_AUDIT.md#L1), scheduler logs in [scheduler.py](../app/services/scheduler.py#L478) | Monitoring work is separate; this report did not inspect or extend its full implementation. | No new Monitoring conclusion or implementation is needed to decide the Player Master gaps above. | Keep within its separate workstream. |
| Fuzzy matching, aliases, a new generic identity table, or separate Player stats table | NOT REQUIRED | NOT REQUIRED | Exact provider tuple and current Player relations: [Player model](../app/models/player.py#L19), [Analytics lineup relation](../app/models/analytics.py#L161) | No demonstrated product or provider identity requirement for these additions. | Additional identity mechanisms risk ambiguity and unnecessary complexity. | Do not build absent a specific approved requirement. |

## 5. Player Identity Audit

### Source-supported rules

- The local key is `players.player_id`; provider identity is `(provider, provider_id)`.
- `PlayerRepository.get_by_provider_id` queries the exact pair.
- PostgreSQL upsert targets `uq_players_provider_provider_id`.
- The Lineup readiness path uses provider IDs, checks duplicate/ambiguous results, and refuses a missing canonical Player in its `resolve()` path. Lineup sync returns failure for unresolved provider-ID-bearing identities; missing-ID entries are diagnostic-only partial data rather than persisted canonical lineup facts.
- Event and Injury code also resolve provider IDs before writing local Player foreign keys. These paths can create an identity for non-Lineup input, which is not the explicit no-auto-create-from-Lineup rule.

### Confirmed identity-rule violations

1. `resolve_provider_player_identity(..., allow_legacy_reuse=True)` queries Players whose `provider_id` is null or empty. It compares normalized incoming/local names for equality and can also filter by nationality. This is not fuzzy matching, but it is still prohibited name-based identity fallback. The Player model makes `provider_id` non-null, yet does not forbid an empty string, so the empty-string branch cannot be dismissed solely from the model declaration. Whether such a row exists is **not verified**.
2. When no exact provider tuple exists, `resolve_lineup` accepts `CREATE_NEW` and calls `PlayerSyncService.upsert_player`. The tests at [test_player_identity_resolution_service.py](../tests/test_player_identity_resolution_service.py#L212) explicitly expect creation and idempotent subsequent updates. This conflicts with the user's rule not to create missing Player records from Lineup data.
3. A provider ID missing from a lineup is retained as a missing-identity diagnostic and does not result in a canonical Player FK. That is a safe failure for the canonical write boundary. The service returns a partial result rather than treating the entire match refresh as a terminal failure; the partial result is diagnostics-only for the missing slot.
4. Exact tuple uniqueness and explicit identity validations reduce silent conflicts. However, the resolver's result vocabulary includes `CONFLICT` without a single general conflict path that is exercised by current read-only evidence. Duplicate database rows and runtime conflict behavior were not tested here.

**Conclusion:** canonical identity primitives exist, but exact-ID-only resolution and Lineup ownership are not consistently enforced. This is a MUST HAVE gap.

## 6. Player Profile Audit

| Field | Stored | Identity-required | Core use | Classification |
|---|---:|---:|---|---|
| Local `player_id` | Yes | Yes | Canonical joins and foreign keys | Required |
| `provider` + `provider_id` | Yes | Yes | Stable external-to-local identity mapping | Required |
| `name` | Yes, non-null | Display/core record usability | Player and roster display | Required |
| First/last name | Yes, nullable | No | Optional name presentation | Optional enrichment |
| Birth date/place/country | Yes, nullable | No | Age/background display | Optional enrichment |
| Nationality | Yes, nullable | No | Display/filtering | Optional enrichment |
| Height/weight/preferred foot | Yes, nullable | No | No core identity or relationship dependency found | Optional enrichment |
| Position | Yes, nullable | No | Squad/lineup presentation may use it | Optional enrichment |
| Photo | Yes, nullable | No | Profile presentation | Optional enrichment |
| Provider/player IDs | Yes | Yes | Canonical identity | Required |

`PlayerRepository.upsert_one` uses `COALESCE(incoming, stored)` for profile columns, preserving valid existing values when payload fields are null. `PlayerSyncService.upsert_player` converts blank strings in selected fields to null before upsert and validates/normalizes photo URLs. Squad photo updates are separately limited to the exact provider tuple. These behaviors reduce null-overwrite risk.

`updated_at` changes on upsert but is not a full-profile-refresh timestamp: partial Squad, Lineup, Event, or Injury writes can update it. `PlayerProvider.get_player` exists, but source search found no caller, refresh job, profile freshness field, or per-Player profile retry lifecycle. The complete profile is therefore not guaranteed fresh or complete. That is not a MUST HAVE gap for the current core identity and membership functionality.

**Data ownership:** Squad, Lineup, Event, and Injury payloads can supply different subsets of name/profile values. Nulls are protected, but a non-null provider name can replace a stored name. No source evidence establishes that this has caused a bad name. The deployed data effect is **not verified**.

## 7. Team Membership & Squad Relationship Audit

`PlayerTeamMembership` references both `players.player_id` and `teams.team_id`, stores provider identity, `valid_from`, `valid_to`, `is_current`, source, observation time, generation, and end reason. The model defines a provider/Player partial unique index for current memberships. A separate historical uniqueness key uses provider, Player, Team, and `valid_from`.

`record_complete_squad` validates the local Team against provider identity, rejects two provider IDs resolving to one local Player, records complete snapshots by generation, updates present memberships, tracks omissions, and closes ordinary absences after two generations. Failed or partial provider snapshots do not advance the successful generation in `PlayerSyncService`.

Historical memberships are retained as date intervals, and transfer confirmation links old and new membership rows. The repository's public Squad projection is current-generation/current-membership only. No season foreign key or season-keyed history endpoint was found. Date-based reconstruction is possible in principle where timestamps are reliable; live historical records were not inspected.

**Status:** source supports current membership and historical periods. Actual duplicate/current-row integrity and historical data completeness remain unverified. No new history API is mandatory on the available product evidence.

## 8. Transfer Handling Status

**Phase 1 remains complete by user acceptance and is not reopened.**

Source inspection found:

- PENDING evidence and terminal CONFIRMED/CANCELLED/REJECTED states.
- Unique PENDING evidence per provider/Player and confirmed identity protection.
- Team A confirmation uses distinct successful generation numbers: an adjacent generation confirms the second observation; a skipped generation restarts the omission evidence rather than counting a duplicate generation.
- Team A reappearance cancels pending evidence.
- PENDING evidence is checked before membership closure and its Player ID is excluded from omission-based closure.
- Evidence expiry is set to seven days and checked/expired during reconciliation; no separate expiry job is required by the approved lazy-expiry behavior.

Evidence: [membership reconciliation](../app/services/player_team_membership_service.py#L419), [pending suppression and closure exclusion](../app/services/player_team_membership_service.py#L583), and [seven-day evidence repository](../app/repositories/player_team_transfer_evidence_repository.py#L14).

The historical implementation report claims 29 focused tests passed. The 2026-12-09 transfer concurrency/restart report records isolated PostgreSQL checks for duplicate pending evidence and process reload, but explicitly says full concurrent Team A/Team B confirmation was not tested. Those reports are historical evidence, not a fresh test run. This audit does not propose a policy change or re-open Phase 1.

## 9. Squad Auto Sync Status

**Phase 2 is CLOSED. It is not enabled, modified, or reactivated by this audit.**

Current source has dynamic eligibility discovery and calculates steady/catch-up targets from eligible Team count and refresh days; batch limits are also configured. It does not encode a fixed Team population or immutable daily target. The feature default is `SQUAD_AUTO_SYNC_ENABLED=False`; Scheduler registration is gated and the job is also registered in the scheduler. Manual admin Squad sync remains present.

Historical reports include a 2026-12-07 isolated fake-Provider Worker kill/restart test that observed lease recovery, fencing, and one persisted generation. That report used an isolated database, a fake Provider, and test lease/scheduler values; it did not test a live two-Worker race or prove current Production state. Historical production-readiness reports are not current database evidence.

Operational boundary: Auto Sync source existence does not prove that the production flag, schedule, eligible-Team set, or runtime is active. No current operational configuration was queried. No Phase 2 action is recommended here.

## 10. Retry / Recovery Status

**Phase 3 is PARTIALLY IMPLEMENTED — PAUSED. G1–G5 remain unresolved. This audit does not resume or redesign it.**

Existing capabilities:

- Squad Auto Sync contains durable per-Team claim, retry, and lease state, but the workflow remains closed by user decision.
- Injury sync contains per-match durable state, retry eligibility, a claim token, consecutive failure count, scheduled rediscovery, and backoff. The scheduler's `INJURY_REFRESH_MAX_ATTEMPTS` is a batch candidate limit, not a lifetime per-record retry cap.
- Lineup/Event jobs are revisited by periodic match-refresh logic; this is not a durable Player retry queue.
- Transfer evidence can be advanced by later valid Squad snapshots; it is not a general retry queue.
- `player_retry_contract.py` defines generic classification/backoff/commit result contracts. The file and `test_player_retry_contract.py` were pre-existing untracked work at baseline. Repository search found no domain integration beyond the contract and its test.

The user-specified G1–G5 boundary is controlling. The existing contract is not evidence that Player-wide retries, profile refresh, durable recovery, or operator workflows have been completed. None of the paused work is needed to establish the basic Player key and current membership model; domain recovery remains a deferred reliability workstream.

## 11. Player Profile Refresh Audit

- **Trigger:** Player rows are refreshed as a side effect of Squad/Lineup/Event/Injury writes. No full Player profile refresh trigger was found.
- **Frequency:** No profile-specific cadence or last-full-refresh field exists.
- **Provider use:** `GET /players?id=...` is defined but no call site exists. No extra Provider request was made or is required by this audit.
- **Null handling:** null and normalized blank profile values are coalesced with existing data, reducing destructive null overwrites.
- **Duplicate updates/concurrency:** the exact provider tuple unique constraint and PostgreSQL upsert make same-identity writes idempotent at source level. Database and concurrent runtime behavior were not tested here.
- **Failures:** the direct provider method has no profile lifecycle state or dedicated retry owner.

Minimum necessary refresh behavior for the current scope is the existing exact-identity, null-preserving updates that arrive through existing sync paths. A scheduled full-profile refresh is **NOT REQUIRED** absent a demonstrated product dependency on missing enrichment fields.

## 12. Cross-Module Relationship Audit

| Module | Current relationship and path | Finding |
|---|---|---|
| Lineup | `MatchLineup` stores JSON. Resolver rewrites entries with local Player ID/provider ID; Analytics projection has a required Player FK. | Canonical local identity is represented, but Lineup can create a missing Player and the JSON table itself has no Player FK. |
| Match Events | `MatchEvent.player_id`/`assist_id` are nullable Player FKs, and provider IDs are retained. `EventSyncService` resolves exact provider IDs and can upsert when the event identity is new. | Local identity references are used when resolved; provider evidence remains for unresolved/unknown event facts. |
| Player Statistics | `MatchStatistics` stores match-level JSON; normalized Analytics statistics inspected are team-level. Top scorers are Provider response data and v2 maps to local Player ID when found. | No separate Player statistics master/table requirement was found. Top-scorer response can retain provider ID when no Player Master row exists. |
| Team Squad | Membership records reference local Player IDs; the v2 route returns local `player_id` and provider ID. | Canonical path exists. Legacy v1 projection labels numeric provider ID as `player_id`; `local_player_id` is produced by service but omitted from the v1 response schema. |
| Transfers | Evidence and old/new membership references use local IDs and have Player/Team/membership FKs. | Consistent at source level; live FK/data state not verified. |
| Injuries | Injury stores provider Player ID and nullable local Player FK, but record/sync are per fixture. | Exact local identity mapping exists; master-data granularity violates the approved Injury architecture. |
| Player Profile | v2 detail route reads by local ID; provider identity route uses `(provider, provider_id)`. | Canonical detail lookups exist. |
| Missing Lineup identities | Diagnostic row can hold an optional resolved local Player FK and raw provider evidence. | Diagnostic storage is distinct from Player Master; no Player is created for missing provider identity. |

No separate Player identity table per module was found. Runtime orphan counts and actual client consumption were not available.

## 13. Injury System Audit

The current Injury system is fixture scoped:

- Table name: `match_injuries`.
- Each record carries `local_match_id`/`provider_fixture_id` and the API route reads by local match ID.
- A separate `match_injury_sync_states` row is unique by local match/provider and refreshes fixture injury observations.
- Injury rows may also reference canonical local Player and Team IDs; identity resolution is exact-provider based.
- Injury record fingerprints and duplicate checks exist in the Injury repository, but the record identity is still scoped to the match.

This is not the approved direction of centralized Player/Team-level Injury master data reused by Match Detail. The source does not establish that one centralized injury record is reused across different Matches. This is a confirmed architecture mismatch, not a recommendation to redesign it in this audit. Any correction requires its own approved scope and must retain injury-record-owned identity/duplicate policy.

## 14. Database Integrity Findings

### Source-level constraints observed

- `players.player_id` primary key; provider and provider ID are non-null in the model; unique `(provider, provider_id)` constraint.
- Membership has Player and Team FKs, historical identity uniqueness, and a partial unique current membership index.
- Transfer evidence has Player/Team/membership FKs, state checks, and partial unique pending/confirmed indexes.
- `MatchEvent` player/assist IDs are nullable FKs to `players.player_id`.
- `AnalyticsMatchLineup.player_id` is a non-null Player FK and has match/team/player indexes and business uniqueness.
- Injury Player/Team references are FKs, and its Match reference can be null after the history-preservation migration.
- `MatchLineup.data` is JSON and does not provide per-player relational FK enforcement.

### Findings classification

| Finding | Classification | Evidence/limit |
|---|---|---|
| Provider tuple uniqueness is declared in source model and Player creation migration. | Potential integrity risk until deployed schema is checked | No live schema connection. |
| Empty `provider_id` is not prohibited by a source check constraint and resolver has a blank-ID name-reuse branch. | Potential integrity risk | Actual empty-ID rows unknown. |
| Current membership uniqueness and Player/Team FK constraints are declared in source. | Potential integrity risk until deployed schema is checked | No live schema connection or duplicate count. |
| Historical membership `valid_from` is nullable; ordinary SQL uniqueness does not prevent duplicate keys when that value is null. | Potential integrity risk | Actual rows/need for legacy null values not verified; current-membership partial uniqueness is separate. |
| Analytics/Event/Membership/Transfer foreign keys are declared. | Potential integrity risk until deployed schema is checked | Actual FK installation and orphan counts unknown. |
| Lineup JSON can contain identity fields without relational constraints in `match_lineups`. | Potential integrity risk | Canonical sync and analytics projection perform application validation; stored rows were not queried. |
| Duplicate Player rows, duplicate provider identities, orphan FKs, invalid current/historical memberships, and stale transfer evidence in the database. | UNKNOWN — INSUFFICIENT EVIDENCE | No read-only DB connection was available. |
| Schema revisions currently applied in the production database. | UNKNOWN — INSUFFICIENT EVIDENCE | Historical reports are not a current database read. |

No confirmed live data-integrity problem can be stated from the available evidence.

## 15. API & Read Operations Audit

- V2 provides local Player detail (`/players/{player_id}`), provider-identity lookup, current Squad, top scorers, Match lineup, and Match events.
- Missing Player detail/provider lookups return 404. A Team with no successful Squad sync returns 503; absent Squad data returns 404.
- V2 Player detail exposes local and provider IDs, name, first/last name, nationality, position, photo, and timestamps. Birth/physical fields are not returned by the v2 Player response.
- V2 Squad maps `local_player_id` to response `player_id` and preserves `provider_player_id`.
- The v1 Team Squad schema has `player_id`, but its service sets that value from the numeric provider ID and the schema does not expose its additional `local_player_id`. This is a response consistency/compatibility risk. V2 supplies an unambiguous canonical ID path.
- Top scorer resolution may return `player_id: null` while preserving provider ID. That is safe as long as consumers do not mistake it for a canonical Player.

The currently demonstrated reads are sufficient; no additional endpoint is justified. The v1 identity naming issue and runtime response contract remain not verified by API execution in this audit.

## 16. Scheduler / Worker Operational Audit

- The Scheduler registers Lineup refresh every 15 minutes, active Event/Statistics refresh every 600 seconds, Injury refresh every 15 minutes, and Squad Auto Sync at a configurable interval.
- Lineup candidate selection is restricted to allowed-League upcoming matches in a 90-minute window. Cooldown, resource lock, success/partial/failure counters, rollback, and structured logs are present.
- Event and Statistics jobs rediscover active matches and record operation outcomes; their retries are tied to the next scheduled pass rather than a Player work queue.
- Injury job selects due Match IDs with a per-run batch limit and consumes durable sync state.
- Squad Auto Sync has a disabled feature default, a scheduler lock, dynamic candidate/capacity calculation, durable per-Team state, and Provider outcome handling. It remains closed by user decision.
- Admin manual Squad sync is present and locks the resource, commits on success, returns explicit conflict/provider/database errors, and invalidates cache.
- Basic logs/metrics and durable states exist in domains; there is no verified universal Player operation ledger or Player-profile refresh health state. Phase 4 monitoring is not expanded here.
- Current scheduler process, effective configuration, production Worker/source parity, runtime failure visibility, and operator procedure were not inspected.

There is an existing source mechanism for sync execution, but production operation cannot be asserted without confirming which approved path is used and that its runtime configuration is current. No scheduler or monitoring changes are authorized.

## 17. MUST HAVE Requirements

Nine capabilities are MUST HAVE in the matrix:

1. **Canonical local ID and unique provider identity.** Without these, modules cannot reliably identify one Player. Source provides both; deployment verification is outstanding.
2. **Exact provider identity only, conflict-safe resolution.** Name matching can select the wrong person and is prohibited. The current legacy candidate path violates this.
3. **Missing identity must not be written as canonical participation.** Otherwise the system invents a Player association. The current missing-ID Lineup diagnostic path does not write a canonical lineup row for the missing slot.
4. **No Player creation from Lineup.** Lineup represents participation and must not own master creation. Current source and a test contradict this requirement.
5. **Minimum identity profile (local ID, provider, provider ID, name).** These fields are needed to identify and display a usable Player; all other profile attributes are optional for core identity.
6. **Current/historical Team membership and transfer consistency.** Squad, transfers, and historical relationships depend on it. Source models and transition logic exist; current DB/runtime evidence is outstanding.
7. **Canonical local IDs across modules.** Provider IDs are external keys, not local foreign keys. Source is mixed because of Lineup creation and the v1 Squad response convention.
8. **Centralized Injury master-data architecture.** This is an explicit approved requirement. Current match-specific storage does not satisfy it.
9. **Player detail and current Squad reads used by the product.** Source routes and response handling exist; deployed behavior remains unverified.

## 18. REQUIRED FOR PRODUCTION Requirements

Two requirements remain before production integrity/operations can be asserted:

1. **Verify deployed database schema and existing data read-only.** This is necessary because source declarations do not prove that production has the relevant unique/FK/index constraints or lacks duplicates/orphans. No database access was available in this audit.
2. **Verify an approved current Squad refresh/operations path is actually run.** Manual sync exists and Auto Sync is closed. Without an operating approved path, current membership can become stale; confirming the operational owner/path is necessary, but it does not authorize reopening Phase 2.

These are verification/operations gates, not confirmed missing source capabilities.

## 19. NICE TO HAVE Items

- A season-keyed historical Squad endpoint/snapshot would simplify queries for a product use case, but date-bounded membership history already exists and no consumer requirement was established.
- Better profile enrichment can improve display, but birth/physical details and other enrichment are nullable and not needed for canonical identity or current membership.

Neither item should be promoted to mandatory without a demonstrated product requirement.

## 20. NOT REQUIRED Items

- A scheduled full-profile `/players?id=...` request: no demonstrated dependency exists, and it would increase Provider traffic.
- A separate Player statistics master/table: current match statistics are team/match-oriented, and top-scorer data is exposed without a separate Player-statistics persistence need.
- A second Player identity/alias table, name-based matching, or fuzzy matching: no requirement exists; name/fuzzy matching is specifically disallowed for identity resolution.
- Extra bulk Player APIs or transfer-history APIs: no current product dependency was identified.
- Provider-name enrichment for every null optional profile attribute: optional and not necessary for current core behavior.

## 21. DEFERRED / PAUSED / CLOSED Items

- **Phase 1 — Transfer Handling:** complete by user acceptance. Preserve approved behavior; do not reopen.
- **Phase 2 — Squad Auto Sync:** closed. Source is dynamically population/capacity aware and remains feature-gated. Do not enable, modify, or hard-code population.
- **Phase 3 — Retry / Recovery:** partially implemented and paused; G1–G5 unresolved. Do not resume or redesign.
- **Phase 4 — Monitoring:** separate ongoing workstream. Do not expand this audit into Monitoring implementation.

These boundaries are not implementation approvals.

## 22. Missing Requirements and Evidence Gaps

### Confirmed missing mandatory compliance

1. Name-based legacy reuse is present in the shared identity resolver.
2. Lineup can create Player Master rows for new provider identities.
3. Injury records/sync are fixture-keyed rather than centralized player/team-level master data.

### Evidence gaps, not confirmed missing features

- No live DB structure or rows were accessible; deployed constraints, duplicate IDs, orphan references, invalid memberships, and actual Injury duplication are unknown.
- No tests were executed in this audit because the isolation guard requires dedicated DB/Redis targets and performs runtime connectivity/write checks.
- No current API/Worker/Scheduler runtime, production configuration, or source/image parity was inspected.
- Historical verification reports predate this audit and are not current runtime proof.
- End-to-end transfer service behavior was not rerun; historical transfer evidence explicitly excludes some real concurrent A/B confirmation scenarios.
- The Player profile freshness/completeness status cannot be calculated from the data model because no full-refresh timestamp exists.

## 23. Dependency and Risk Analysis

- **Identity is upstream:** Lineup, Events, Squad, Analytics, and Injuries depend on provider-to-local resolution. A name-based fallback or Lineup-owned creation weakens the master boundary and can propagate an incorrect Player ID.
- **Membership depends on canonical identity:** membership and transfer tables use local Player FKs; provider identity conflicts must remain fail-safe. Their declared constraints do not replace live-data verification.
- **Profile enrichment is not an identity prerequisite:** missing birth/physical data does not block canonical relationships. A refresh lifecycle is therefore not a prerequisite for core operation.
- **Phase 2 closure affects freshness, not identity semantics:** if no approved manual/other sync operation is run, current Squad membership may become stale. This is an operational evidence gate, not permission to reopen Auto Sync.
- **Phase 3 is not a prerequisite for basic Player Master identity:** per-domain retries exist, while global recovery integration remains paused. Do not treat paused G1–G5 as authorization to resume.
- **Injury architecture is separate from master identity correctness:** it references canonical Player IDs but remains fixture-scoped. The discrepancy needs a separate user decision; this audit does not design or implement a replacement.
- **No observed database defect can be asserted:** data-level impact remains unknown until an approved read-only database inspection.

## 24. Final Verdict

# MANDATORY GAPS FOUND

The source contains a usable Player Master foundation, but it does not fully comply with all stated mandatory architectural rules. The three confirmed mandatory gaps are:

1. prohibited name-based identity fallback in the shared resolver;
2. automatic Player creation from Lineup data;
3. fixture-scoped rather than centralized player/team Injury master data.

The deployed database's actual integrity state is unknown, and an approved operational Squad refresh path has not been verified. Full profile enrichment and generalized retry/recovery are not mandatory for the current core scope; Phase 2 remains closed, Phase 3 remains paused, and Phase 4 remains separate.

No source, test, schema, data, Redis, scheduler, Worker, Docker, monitoring, or deployment changes were made. This document records audit findings only.
