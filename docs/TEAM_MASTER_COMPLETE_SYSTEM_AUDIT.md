# Fover Team Master Complete System Audit

**Audit date:** 2026-12-10
**Audit mode:** Read-only
**Scope:** Team Master models, identity resolution, synchronization, league/season relationships, APIs, cache, tests, migrations, scheduler, monitoring, and deployment evidence

## 1. Executive Summary

The Team Master implementation is substantially beyond a basic team table. It has a stable local integer identity, provider identity fields, a provider-identity resolver, idempotent provider upserts, country integration, transaction-aware cache invalidation, squad snapshot projection, and a growing set of team-specific tests.

The main architecture gap is that the team master is not fully separated from current participation context. `teams.current_league_id` and `teams.current_season` are mutable single-valued columns, while historical participation is mainly inferred from matches and standings snapshots. A dedicated team-league-season participation model is not present. This is adequate for a single current context but not sufficient for reliable multi-league, promoted/relegated, or historical team participation.

The strongest implementation evidence is in identity resolution and squad synchronization. The weakest areas are comprehensive team master data, historical participation, team-wide stale-data/recovery operations, and operational admin visibility.

**Overall maturity:** PARTIALLY COMPLETE

## 2. Existing Architecture

### Actual data flow

The implemented flow is:

1. External API-Football provider
2. `TeamProvider` transport methods
3. `TeamSyncService` identity resolution and write orchestration
4. `TeamRepository` PostgreSQL upserts and identity queries
5. `Team` SQLAlchemy master record
6. `TeamService`, `MatchService`, `StandingService`, or squad repositories for reads
7. `/api/teams/*` FastAPI endpoints
8. Redis caching and Flutter-facing JSON responses

### Primary classes and components

- Master model: `app/models/team.py` — `Team`
- Provider transport: `app/providers/team_provider.py` — `TeamProvider`
- Sync orchestration: `app/services/team_sync_service.py` — `TeamSyncService`
- Read orchestration: `app/services/team_service.py` — `TeamService`
- Repository: `app/repositories/team_repository.py` — `TeamRepository`
- League synchronization: `app/services/league_sync_service.py` — `LeagueSyncService`
- Fixture synchronization: `app/services/fixture_sync_service.py`
- Squad synchronization: `app/services/squad_auto_sync_service.py`
- Public API: `app/api/teams.py`
- Pydantic schemas: `app/schemas/team.py`
- Scheduler: `app/services/scheduler.py`
- Cache: `app/cache.py`, `app/services/cache_service.py`
- Squad state: `app/models/team_squad_sync_state.py`

### Architectural assessment

**FACT:** The repository and service boundaries are identifiable and consistently used.

**FACT:** Team writes are mostly provider-driven and repository-owned rather than directly calling `db.add`.

**FACT:** The API uses both database reads and cache-backed service reads.

**INFERENCE:** The architecture is service-oriented but has several compatibility bridges and local-context mutations that increase coupling.

## 3. Complete Data Flow

### Team discovery

- League sync obtains teams through `TeamProvider.get_league_teams(...)`.
- `LeagueSyncService.sync_league_teams(...)` calls `TeamSyncService.ensure_teams_exist(...)`.
- Fixture sync also ensures teams exist from fixture payloads.
- Existing provider identities are resolved first; missing identities are fetched or upserted.

Evidence:
- `app/services/league_sync_service.py`
- `app/services/fixture_sync_service.py`
- `app/services/team_sync_service.py`
- `app/providers/team_provider.py`

### Team write path

- `upsert_team(...)` validates the provider payload and requested identity.
- Existing provider identity reuse preserves the local `team_id`.
- Missing identity rows are inserted with `upsert_by_provider_identity(...)`.
- Country synchronization separately resolves `country_id`.
- Team cache invalidation is queued until transaction commit.

Evidence:
- `app/services/team_sync_service.py`, methods `upsert_team`, `_queue_team_cache_invalidation`
- `app/repositories/team_repository.py`, methods `upsert_by_provider_identity`, `update_provider_metadata`
- `app/services/country_sync_service.py`

### Team read path

- Team profile reads `teams` directly and caches `team:<id>`.
- Fixtures are read from `matches` using local home/away team foreign keys.
- Squads are read from PostgreSQL squad membership projections, not provider APIs.
- Statistics can call API-Football unless cached.
- Standings use team context plus `league_seasons` and `standings`.

Evidence:
- `app/api/teams.py`
- `app/services/team_service.py`
- `app/services/match_service.py`
- `app/services/standing_service.py`
- `app/repositories/team_repository.py`

## 4. Database Audit

### `teams` table

The model has:

- `team_id`: integer primary key
- `provider`: provider namespace, default `api-football`
- `provider_id`: external provider identity
- `coach_id`: optional FK to coaches with `RESTRICT`
- `country_id`: optional FK to countries
- `name`
- `country`
- `logo`
- `stadium`
- `founded`
- `current_league_id`
- `current_season`
- `created_at`
- `updated_at`

Evidence:
- `app/models/team.py`
- `alembic/versions/a7b8c9d0e1f2_add_team_master_fields.py`
- `alembic/versions/3ea176ae5a64_add_team_context_columns.py`
- `alembic/versions/20260824_add_team_coach_relationship.py`

### Constraints

**FACT:**

- `(provider, provider_id)` is unique.
- `provider_id` is indexed.
- `country_id` is indexed and foreign-key constrained.
- `coach_id` is foreign-key constrained and unique.
- The legacy unique constraint on team name was removed.

### Missing or weak constraints

- `provider_id` is nullable, with no conditional unique constraint for non-null identities.
- `provider` is only a free string with no provider registry/foreign table.
- `current_league_id` is not foreign-key constrained to `leagues.league_id`.
- No team active/deleted/archive column exists.
- No team alias table exists.
- No team localization table exists.
- No dedicated logo/venue/address/website/description table or columns exist.
- No provider freshness or last successful team sync timestamp exists on `teams`.

**DATABASE CORRECTNESS:** provider identity uniqueness is enforced, but historical participation and some master fields have no database structure or constraints.

### Migration evidence

- Initial team table: `alembic/versions/0001_initial.py`
- Team name uniqueness removed: `alembic/versions/d8a7f6e5d4c3_remove_unique_constraint_from_teams_name.py`
- Provider/master fields: `alembic/versions/a7b8c9d0e1f2_add_team_master_fields.py`
- Updated-at normalization: `alembic/versions/20260901_team_identity_timestamps.py`
- Current league/season: `alembic/versions/3ea176ae5a64_add_team_context_columns.py`
- Coach relationship: `alembic/versions/20260824_add_team_coach_relationship.py`

**FACT:** Alembic reports `20261202_squad_auto_sync` as the migration head.

**UNKNOWN:** Migration chain suitability against an actual production backup was not verified because no live database query or migration execution was performed.

## 5. Team Identity Audit

### Internal identity

**FACT:** `team_id` is the stable local integer primary key.

**FACT:** Provider identity is represented by `(provider, provider_id)`, with a unique constraint.

**FACT:** `find_by_provider_identity(...)` detects duplicate rows and raises `AmbiguousProviderIdentityError`.

**FACT:** `resolve_provider_team_identity(...)` reuses existing provider ownership or attaches a provider ID to a matching null-provider row.

**FACT:** Name matching is only a fallback for null-provider rows and requires both name/country candidate matching; it is not the primary identity key.

### Duplicate prevention

The primary database protection is `uq_teams_provider_provider_id`.

The service also:

- validates duplicate provider identities and fails closed;
- verifies upserts after write;
- uses PostgreSQL `ON CONFLICT` constraints;
- preserves local `team_id` when provider identity already exists.

Evidence:
- `app/repositories/team_repository.py`
- `app/services/team_sync_service.py`
- `tests/test_team_upsert_on_conflict.py`
- `tests/test_team_identity_resolver_regression.py`

### Gaps

- Multiple providers can map to the same local team, but only through application row ownership in `teams`; there is no independent provider mapping table.
- No explicit merge/audit history for remapping provider IDs or canonical team assignments.
- Conflict remediation can release and reassign provider ownership in application code.
- No database constraint prevents a one-team-to-many-provider relationship if future providers are added; the current schema represents at most one provider identity per team row.
- Name changes are updatable, but no alias or original-name history is stored.

**Identity verdict:** Strong for API-Football one-provider operation, insufficient for first-class multi-provider canonical identity management.

## 6. Data Completeness Audit

| Field/category | Database | Provider | Persisted | API | Validation/refresh |
|---|---|---|---|---|---|
| Team name | Yes | Yes | Yes | Yes | Name required on upsert |
| Local/international aliases | No | No | No | No | No |
| Short name | No | No | No | No | No |
| Original name | No | No | No | No | No |
| Country text | Yes | Yes | Yes | Yes | Country sync |
| Country ID | Yes | Via country payload | Yes | Not in team schema | FK |
| Team type | No | Not modeled | No | No | No |
| Logo URL | Yes | Yes | Yes | Yes | No format or availability validation |
| Logo refresh | No dedicated state | Squad is separate | Partial provider metadata refresh | No logo-only endpoint | Cache invalidation after team upsert |
| Founded year | Yes | Yes | Yes | Yes | No year range validation |
| Stadium | Yes | Yes | Yes | Yes | No dedicated venue relationship |
| Venue ID/address/city/capacity/website/description | No | Some provider payload may contain venue fields | Venue sync exists separately | Not team profile | Unknown as team master fields |
| Active/deleted/archive | No | No | No | No | No |
| Provider availability | No | Implicit ID presence | No status | No | No |
| Last successful team sync | No | No | No | No | Squad state exists separately |

Evidence:
- `app/models/team.py`
- `app/schemas/team.py`
- `app/services/team_sync_service.py`
- `app/providers/team_provider.py`
- `app/services/venue_sync_service.py`
- `app/providers/venue_provider.py`

**FACT:** The implemented profile exposes only `team_id`, name, country, logo, stadium, founded, coach ID, and timestamps.

**RECOMMENDATION:** Add only fields with a concrete product or operations use; do not copy every provider payload field without demand.

## 7. League & Season Relationship Audit

The database has:

- `standings.league_season_id -> league_seasons.id -> teams.team_id`
- matches with local `home_team_id` and `away_team_id`
- a mutable `teams.current_league_id`
- a mutable `teams.current_season`

It does not have a dedicated team-league-season participation table.

Evidence:
- `app/models/team.py`
- `app/models/league_season.py`
- `app/models/standing.py`
- `app/models/match.py`
- `app/services/fixture_sync_service.py`
- `app/services/team_sync_service.py`

### Audit questions

- One team can appear in multiple matches and standings across seasons.
- Historical participation can be reconstructed through matches and standings.
- The model does not explicitly preserve discovered participation or promotion/relegation state.
- `current_league_id/current_season` can hold only one league and one season per team.
- The context is overwritten when fixtures from any current season are synchronized.
- Historical API reads are not blocked, because matches and standings retain historical records.
- No explicit participation table protects or reports which teams belonged to each league-season.

**Relationship verdict:** Historical facts exist in downstream tables, but Team Master participation is not a modeled first-class concept.

## 8. Provider & Sync Audit

### Implemented

- League team discovery with paging
- Initial/league/fixture-driven team creation
- Existing team metadata update
- Provider identity mapping
- Country synchronization
- Coach synchronization with freshness TTL
- Squad auto-sync with states, leases, retries, claims, and metrics
- Post-commit Redis invalidation
- Fail closed behavior for duplicate provider identity

### Idempotency

**FACT:** Provider upserts use PostgreSQL conflict constraints and preserve existing local IDs.

**FACT:** `ensure_teams_exist(...)` counts existing versus newly created team identities.

**FACT:** Identity resolution is designed to be reusable.

### Weaknesses

- No dedicated team profile stale-state or team sync retry table.
- League sync raises on unresolved teams and does not persist a detailed recoverable queue for teams.
- Fixture sync mutates `current_league_id/current_season` and can be influenced by whichever fixture context is processed last.
- No provider-specific winner/precedence rule when multiple providers provide team metadata.
- API-Football is hard-coded in major identity and upsert paths.
- A null provider ID can remain unresolved with no long-lived recovery scheduler for Team Master itself.
- Logo refresh is not an independent, stale-aware synchronization mechanism.
- Team provider HTTP retry behavior is not comprehensively modeled in the Team sync service.

Evidence:
- `app/providers/team_provider.py`
- `app/services/team_sync_service.py`
- `app/services/league_sync_service.py`
- `app/services/fixture_sync_service.py`
- `app/services/squad_auto_sync_service.py`
- `tests/test_team_scheduler_hardening.py`

### Scalability

The squad scheduler explicitly discovers candidate teams dynamically and includes capacity metrics, but general Team Master refresh is not an automatically expanding stale-team workload.

**UNKNOWN:** Production provider credit consumption and response volume were not measured.

## 9. API & Frontend Audit

Registered prefix: `/api/teams`

| Method | URL | Response | Source | Caching |
|---|---|---|---|---|
| GET | `/api/teams/{team_id}/fixtures` | `TeamFixturesResponse` | DB-backed fixtures | Redis by team fixture key |
| GET | `/api/teams/{team_id}/squad` | `TeamSquadResponse` | PostgreSQL squad projection | Redis 24h, tagged by DB source |
| GET | `/api/teams/{team_id}/matches` | `list[MatchResponse]` | `matches` | Redis team matches key |
| GET | `/api/teams/{team_id}/finished-matches` | `list[FinishedMatchResponse]` | `matches` | Redis finished-matches key |
| GET | `/api/teams/{team_id}/statistics/{league_id}/{season}` | `TeamStatisticsResponse` | Provider/cache | Redis 24h |
| GET | `/api/teams/{team_id}/standings` | `list[StandingResponse]` | Team context + standings | Redis standings key |
| GET | `/api/teams/{team_id}` | `Team` profile | `teams` | Redis 1h |

Evidence:
- `app/api/teams.py`
- `app/schemas/team.py`
- `app/services/team_service.py`
- `app/services/match_service.py`
- `app/services/standing_service.py`

### Audit findings

- Public team routes do not have explicit authentication dependencies in `app/api/teams.py`.
- Profile, fixtures, squad, statistics, and standings all resolve a local team ID; provider IDs are hidden.
- The profile does not expose `provider`, `provider_id`, `country_id`, `current_league_id`, or `current_season`.
- No team-list or filtering/pagination endpoint exists.
- No historical league-season participation endpoint exists.
- No dedicated logo, venue, deactivation, or provider-mapping endpoint exists.
- Route behavior is largely covered by tests.

**Frontend verdict:** Existing Flutter-facing team capabilities are usable, but Team Master profile completeness and historical participation are limited.

## 10. Cache & Performance Audit

Configured TTLs:

- Team profile: 3600 seconds
- Team fixtures: 21600 seconds
- Team squad: 86400 seconds
- Team statistics: 86400 seconds
- Standings: 21600 seconds

Evidence:
- `app/core/config.py`
- `app/cache.py`
- `app/services/team_service.py`
- `app/api/teams.py`

### Positive evidence

- Squad cache entries are tagged with `_cache_source=postgres_squad_v1`.
- Redis read failures fall back to PostgreSQL for squads.
- Team metadata invalidation is queued and runs after commit.
- Match and standing paths use explicit cache keys.

### Risks

- Squad cache invalidates only the squad key; team profile invalidation is queue-based and only for operations using the sync session's SQLAlchemy internals.
- Team fixture/match cache invalidation is not visibly tied to every match or team synchronization path.
- Team profile cache stores Pydantic payloads but does not include invalidation for team country changes in all scenarios.
- No team profile query indexes beyond `provider_id` and `country_id`.
- `current_league_id` has no index or FK.
- Pagination is absent for team-list-style reads.
- No bulk team master cache refresh or cache stampede protection is evident.
- Provider-backed statistics depend on cache and external HTTP availability.

**Performance verdict:** Sufficient for moderate scale, but no dedicated team-list/high-volume indexing and stale-team workload evidence exists.

## 11. Testing & Reliability Audit

Relevant test files:

- `tests/test_team_architecture.py`
- `tests/test_team_foundation.py`
- `tests/test_team_upsert_on_conflict.py`
- `tests/test_team_identity_resolver_regression.py`
- `tests/test_team_profile_standings.py`
- `tests/test_team_matches.py`
- `tests/test_team_finished_matches.py`
- `tests/test_team_squad_postgres_reads.py`
- `tests/test_team_scheduler_hardening.py`
- `tests/test_team_squad_membership_migration.py`
- `tests/test_squad_auto_sync_service.py`
- `tests/test_squad_auto_sync_migration.py`
- `tests/test_squad_membership_sync.py`

### Covered behaviors

- Team model/migration existence
- League paging
- Existing identity reuse
- Missing identity creation
- Provider identity verification
- Duplicate identity failure
- Team context partial updates
- Post-commit cache invalidation
- Rollback cache invalidation
- Coach assignment/failure paths
- Team matches and standings API behavior
- Squad cache fallback and cache-source validation

### Missing or unknown behaviors

- Multi-provider canonical identity integration
- Team name/alias history
- Team deletion/deactivation
- Historical team participation
- Team profile stale/retry recovery
- Bulk team sync partial failure
- Concurrent team upsert under real PostgreSQL
- Migration upgrade/downgrade verification against representative data
- Team profile API cache invalidation integration
- Invalid logo URL handling
- Production scheduler scaling verification

**TEST EXECUTION:** The targeted team test command could not be run in this environment because the isolated test guard requires explicit approved `APP_ENV`, database, Redis, and audit database environment variables. This is not evidence of test failure; test verification remains UNKNOWN for this audit run.

**STATIC TEST VERDICT:** Multiple focused unit and API contract tests exist, but real PostgreSQL concurrency and production verification are not established.

## 12. Security & Monitoring Audit

### Security

- Team public read routes have no explicit route-level auth dependency.
- Provider credentials are handled through the centralized HTTP client/configuration; no team-specific credential handling was found.
- Pydantic validates route IDs but does not validate team master payload fields beyond service checks.
- No team sync admin endpoints were found in `app/api/teams.py`.

Evidence:
- `app/api/teams.py`
- `app/core/config.py`
- `app/providers/base/football_api_client.py`

### Monitoring

The system has general API, provider, scheduler, PostgreSQL, and Redis metrics and dashboards.

Team/squad-specific metrics include:

- eligible teams
- backlog
- overdue teams
- never-synchronized teams
- retry waiting
- active leases
- throughput shortfall
- successful completions
- provider attempts
- HTTP 429
- stale claims

Evidence:
- `app/monitoring.py`
- `app/services/squad_auto_sync_service.py`
- `grafana/dashboards/fover-backend-monitoring.json`
- `prometheus.yml`

### Operational gaps

- No general team master metrics for total/active/unmapped/missing/stale teams.
- No team sync failure/identity ambiguity dashboard.
- No admin endpoint that lists unresolved or duplicate team identities.
- No team stale-data age metric.
- No team logo health metric.
- Provider credential secrecy and log redaction were not comprehensively verified.

## 13. Maturity Scorecard

| Category | Score | Implemented evidence | Incomplete/limiting evidence |
|---|---:|---|---|
| Team Identity Management | 72 | Stable `team_id`; provider composite identity; resolver; duplicate fail closed; upsert conflict | No independent provider mapping table; no merge/alias history; limited multi-provider model |
| Master Data Completeness | 48 | Name, country, logo, stadium, founded, coach, timestamps | Missing aliases, short/original/localized name, active state, stale sync, richer valuable venue fields |
| Database Architecture | 58 | PK/FK/unique/index constraints; team relation to matches/standings | `current_league_id` no FK/index; no participation table; missing team operational fields |
| Provider Integration | 62 | Paging; team and league sync; identity payload validation | Mostly API-Football-only; no generic provider abstraction or team stale state |
| Synchronization Reliability | 55 | Idempotent upserts; commit cache invalidation; squad recovery | No general team retry queue; unresolved-team recovery limited; partial team refresh not comprehensive |
| League & Season Relationships | 45 | Matches and standings preserve season facts | Mutable single current league/season; no first-class participation history |
| API Completeness | 68 | Profile, fixtures, matches, squad, stats, standings | No team list/filter, participation, logo/venue dedicated endpoints, admin visibility |
| Cache & Performance | 62 | Redis keys/TTL; squad fallback; post-commit invalidation | Match/team cache invalidation not comprehensive; no team population scaling evidence |
| Testing & Reliability | 66 | Focused team unit/API/sync tests exist | No real-PostgreSQL team execution evidence in audit run; missing major historical/edge tests |
| Monitoring & Operations | 50 | Squad metrics, scheduler metrics, Prometheus/Grafana | No team master identity/staleness/admin metrics |
| Scalability | 52 | Candidate-driven squad sync and pagination | Context overwrite, no team stale queue, no participation model, no population benchmarks |
| Production Readiness | 54 | Mature core synchronization and read APIs | Identity architecture and historical participation limitations prevent full production confidence |

**Overall score:** 57/100

## 14. Critical Findings

1. **P0 — Team Master lacks a provider identity mapping table.** The current table stores at most one provider namespace/ID per team. This is not a first-class multi-provider identity model.
2. **P0 — No team active/deleted/archive lifecycle.** Deleted or unavailable provider teams have no local status or recovery state.
3. **P0 — No historical team-league-season participation table.** `current_league_id/current_season` is single-valued and mutable.
4. **P0 — General Team Master stale/retry state is missing.** The squad subsystem has strong recovery, but Team Master refresh does not.
5. **P1 — Provider conflict ownership remapping is application-mediated.** A provider ID can be moved between local team rows outside a durable identity decision record.
6. **P1 — Team profile API does not cover all operational Master fields.** It is incomplete for venue and lifecycle metadata.
7. **P1 — Cache invalidation is uneven for team fixture/match/schedule updates.**
8. **P1 — Production migrations and real PostgreSQL behavior are not verified in this audit.**

## 15. Missing Features

### Missing Critical Features

- **C1. Canonical provider identity mapping**
  - Problem: a team row has only one provider identity.
  - Proposed: `team_provider_identities(team_id, provider, provider_id, is_primary, status, first_seen_at, last_seen_at, verified_at)`.
  - Benefit: safe multi-provider matching and merge operations.
  - Priority: P0
  - Complexity: High

- **C2. Team lifecycle and stale-state fields**
  - Problem: no active/deleted/availability state or last successful sync.
  - Proposed: controlled lifecycle enum plus last successful sync/last provider attempt fields.
  - Benefit: stale, unavailable, and deleted team visibility.
  - Priority: P0
  - Complexity: Medium

- **C3. Team-league-season participation**
  - Problem: current context overwrites and history is inferred.
  - Proposed: participation rows with team, league, season, source, first/last seen, and status.
  - Benefit: promotion/relegation and multi-league correctness.
  - Priority: P0
  - Complexity: High

- **C4. Team Master retry/recovery queue**
  - Problem: unresolved/null identities and stale profiles have no team-level retry contract.
  - Proposed: durable sync state with retry eligibility, attempt count, error class, next retry, and manual verification state.
  - Benefit: bounded retries and operational recovery.
  - Priority: P0
  - Complexity: Medium

## 16. Recommended Improvements

### Important Improvements

- **I1. Add team admin observability**
  - Counts for unmapped, stale, missing, failed, and duplicate-risk teams.
  - Priority P1, Medium complexity.

- **I2. Add database constraints for `current_league_id`**
  - Add an FK and index, or remove/migrate it after participation is modeled.
  - Priority P1, Medium.

- **I3. Add explicit team alias support**
  - Only if product search or reconciliation needs it.
  - Priority P1, Medium.

- **I4. Normalize venue master fields**
  - Existing `venues` and team stadium fields may be inconsistent.
  - Priority P1, Medium.

- **I5. Make cache invalidation uniform**
  - Cover profile, fixture, match, statistics, and standings keys consistently.
  - Priority P1, Low/Medium.

- **I6. Add real PostgreSQL concurrency tests**
  - Test duplicate upserts and identity reassignment transaction behavior.
  - Priority P1, Medium.

### Optional Future Enhancements

- Logo health/asset refresh worker
- Localized team names
- Team metadata change history
- Team merge review workflow
- Team search endpoint
- Team importance/relevance ranking

Priority P2/P3 unless product evidence identifies an immediate need.

## 17. Prioritized Implementation Roadmap

### Phase 1: Critical Data Integrity

1. Add provider identity mapping table.
2. Add team lifecycle and sync state fields.
3. Add team-league-season participation.
4. Migrate/validate existing `current_league_id/current_season` data.

**Dependency:** migration and identity reconciliation evidence must exist before remapping logic changes.

### Phase 2: Core Architecture Improvements

1. Add canonical team merge/release services.
2. Add FKs/indexes for team context.
3. Separate venue and team master responsibilities where duplicated.
4. Add alias table only after reconciliation requirements are established.

**Dependency:** Phase 1 canonical identity model.

### Phase 3: Synchronization & Recovery

1. Implement general Team Master retry state.
2. Schedule stale team profile refresh.
3. Implement logo refresh only if product requires it.
4. Integrate team/provider failure metrics.

**Dependency:** stable team sync state and provider abstraction.

### Phase 4: API & Frontend Improvements

1. Add team participation and historical season endpoints.
2. Complete profile fields deliberately.
3. Add team list/filter only if frontend or admin demand exists.
4. Return explicit lifecycle/provider availability status.

**Dependency:** participation and lifecycle models.

### Phase 5: Performance & Scalability

1. Load test team population growth.
2. Add materialized participation indexes/query patterns.
3. Standardize cache invalidation.
4. Test bulk sync throughput and provider credit limits.

**Dependency:** representative data volume and PostgreSQL baseline.

### Phase 6: Monitoring & Production Hardening

1. Team master dashboards and alerts.
2. Admin recovery/identity ambiguity views.
3. Migration rollback/upgrade verification.
4. Production verification and runbooks.

**Dependency:** all prior phases and operational ownership.

## 18. Risks & Dependencies

- Mapping existing teams to one or more provider identities requires a safe, reviewable reconciliation process.
- Changing `current_league_id/current_season` may affect standing and squad eligibility; migration must preserve behavior.
- Introducing a participation table requires backfill from matches/standings and source precedence rules.
- Squad synchronization eligibility depends on current team context and allowed leagues; participation normalization must preserve it.
- Cache invalidation must remain post-commit and must not expose stale identities.
- Team lifecycle changes must not orphan matches or standings via destructive cascades.
- Multi-provider precedence must be explicit; provider name alone is insufficient.

## 19. Evidence Appendix

### Core implementation

- `app/models/team.py`
- `app/repositories/team_repository.py`
- `app/providers/team_provider.py`
- `app/services/team_sync_service.py`
- `app/services/team_service.py`
- `app/services/league_sync_service.py`
- `app/services/fixture_sync_service.py`
- `app/services/squad_auto_sync_service.py`
- `app/api/teams.py`
- `app/schemas/team.py`
- `app/services/football.py`
- `app/services/scheduler.py`

### Database migrations

- `alembic/versions/0001_initial.py`
- `alembic/versions/a7b8c9d0e1f2_add_team_master_fields.py`
- `alembic/versions/d8a7f6e5d4c3_remove_unique_constraint_from_teams_name.py`
- `alembic/versions/20260901_team_identity_timestamps.py`
- `alembic/versions/3ea176ae5a64_add_team_context_columns.py`
- `alembic/versions/20260824_add_team_coach_relationship.py`
- `alembic/versions/20260904_merge_team_identity_and_lineup_finalization.py`
- `alembic/versions/20261202_squad_auto_sync_state.py`

### Tests

- `tests/test_team_architecture.py`
- `tests/test_team_foundation.py`
- `tests/test_team_upsert_on_conflict.py`
- `tests/test_team_identity_resolver_regression.py`
- `tests/test_team_profile_standings.py`
- `tests/test_team_matches.py`
- `tests/test_team_finished_matches.py`
- `tests/test_team_squad_postgres_reads.py`
- `tests/test_team_scheduler_hardening.py`
- `tests/test_squad_auto_sync_service.py`
- `tests/test_squad_auto_sync_migration.py`
- `tests/test_squad_membership_sync.py`

### Operations

- `app/monitoring.py`
- `prometheus.yml`
- `grafana/dashboards/fover-backend-monitoring.json`
- `docker-compose.production.yml`
- `k8s/backend-deployment.yaml`
- `k8s/worker-deployment.yaml`
- `k8s/backend-hpa.yaml`
- `k8s/worker-hpa.yaml`

### Audit limitations

No live PostgreSQL reads, mutations, migration executions, external API calls, Docker restarts, or destructive operations were performed. The targeted test run was blocked by the repository isolated-test guard because approved test environment variables were not configured.

## 20. Final Verdict

**Final Verdict:** PARTIALLY COMPLETE

### A. How complete is the current Team Master System?

Approximately 57/100 at the architecture level. Core API-Football team identity, profile metadata, relationship to matches/standings, caching, and squad synchronization are implemented. Multi-provider identity, historical participation, lifecycle, and team-wide recovery remain incomplete.

### B. Strongest existing capabilities

- Stable local `team_id`
- Composite provider identity with a database unique constraint
- Duplicate provider identity detection
- Idempotent team upserts
- Existing team identity reuse
- League team paging
- Squad PostgreSQL projection and squad recovery metrics
- Post-commit team cache invalidation
- Focused team unit/API tests

### C. Most important missing capabilities

- First-class provider identity mapping
- Team lifecycle and stale sync state
- Team-league-season participation history
- General Team Master retry/recovery
- Admin and team master observability
- Uniform cache invalidation

### D. What should be improved first?

Implement Team Master data-integrity foundations in this order:

1. Provider identity mapping
2. Lifecycle/sync state
3. Participation model
4. Retry/recovery
5. Real PostgreSQL and migration verification

### E. What should NOT be implemented yet?

- A large generic provider framework before a real second provider is configured
- Full alias/localization/metadata copying without product evidence
- Team logo asset infrastructure before logo failure and refresh requirements are measured
- Historical migration that overwrites or deletes existing team records
- Broad API expansion before participation/lifecycle data exists

### F. Recommended next step

After approval, begin a read-only requirements/design pass for the provider identity mapping, team lifecycle, and team-league-season participation models. Do not begin implementation until existing production migration and data reconciliation risks are verified.
