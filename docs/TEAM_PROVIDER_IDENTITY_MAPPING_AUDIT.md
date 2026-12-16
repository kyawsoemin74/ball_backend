# Fover Provider Identity Mapping — Complete Technical Audit

**Audit date:** 2026-12-11
**Audit mode:** Read-only
**Scope:** Team provider identity storage, resolution, conflicts, reconciliation, precedence, dependencies, synchronization, tests, and security

## 1. Executive Summary

Fover has a basic provider-identity system embedded directly in `teams`, not a dedicated provider identity mapping subsystem.

The current system provides:

- A stable internal `team_id`
- A provider namespace in `teams.provider`
- A provider team ID in `teams.provider_id`
- A unique constraint on `(provider, provider_id)`
- Reuse of existing provider identities
- Name/country matching for attaching a provider ID to an unresolved row
- Explicit handling of duplicate identity rows
- A special conflict remediation path that can release one identity and attach it to a canonical row

The current system does **not** provide:

- Multiple provider identities for one local team
- A provider identity table
- Identity activation/deactivation lifecycle
- Identity verification history
- Safe identity reassignment audit history
- Duplicate team merge workflow
- Field-level provider metadata precedence
- Concurrency locking for identity conflict remediation
- A general identity recovery queue

**Final Verdict:** **PARTIALLY IMPLEMENTED**

## 2. Existing Identity Architecture

### Master identity

`Team.team_id` is the local primary key.

Evidence:
- `app/models/team.py`
- `Team.team_id = Column(Integer, primary_key=True)`

### Provider identity

The provider identity is stored directly on the Team row:

- `provider`
- `provider_id`

Evidence:
- `app/models/team.py`
- `alembic/versions/a7b8c9d0e1f2_add_team_master_fields.py`

The database constraint is:

- `uq_teams_provider_provider_id` on `(provider, provider_id)`

There is no separate provider mapping entity.

### Complete flow

External provider payload
→ `TeamProvider`
→ `TeamSyncService.resolve_provider_team_identity(...)` or `ensure_teams_exist(...)`
→ `TeamRepository.find_by_provider_identity(...)`
→ PostgreSQL `teams`
→ local `Team.team_id`

The provider classes and services also resolve provider IDs directly in analytics, events, standings, lineup, injury, H2H, statistics, squad, and player membership code.

Evidence:
- `app/providers/team_provider.py`
- `app/services/team_sync_service.py`
- `app/repositories/team_repository.py`
- `app/services/analytics_projection_service.py`
- `app/services/event_sync_service.py`
- `app/services/standing_sync_service.py`
- `app/services/lineup_sync_service.py`
- `app/services/player_team_membership_service.py`

## 3. Current Database Schema

### Identity columns

`teams.provider`:

- `String(50)`
- Not nullable
- Default `api-football`

`teams.provider_id`:

- `String(100)`
- Nullable
- Indexed

Evidence:
- `app/models/team.py`
- `alembic/versions/a7b8c9d0e1f2_add_team_master_fields.py`

### Constraints

**FACT:**

- `team_id` is the primary key.
- `(provider, provider_id)` is unique.
- `provider_id` is indexed.
- `country_id` is a foreign key to `countries`.
- `coach_id` is a foreign key to `coaches`.

### What the database protects

- It prevents duplicate provider identity pairs under normal PostgreSQL enforcement.
- It prevents one provider identity from being inserted onto two Team rows.
- PostgreSQL conflict upserts can resolve concurrent inserts for the same `(provider, provider_id)`.

### What the database does not protect

- It cannot represent two identities for one Team.
- It cannot map a second provider to the same Team without replacing the first provider identity or corrupting the existing one.
- It cannot detect a real-world team represented by two unrelated local rows.
- It cannot track provider identity reassignment.
- It cannot verify whether name/country fallback is correct.
- It cannot prevent provider-ID reassignment by application `UPDATE`.
- It has no lifecycle, verification, or primary-provider fields.

## 4. Identity Resolution Flow

### Existing identity reuse

`resolve_provider_team_identity(...)`:

1. Normalizes provider name and provider ID.
2. Calls `find_by_provider_identity(...)`.
3. If found, returns the existing Team.
4. If `canonical_team_id` is supplied and differs, enters conflict remediation.

Evidence:
- `app/services/team_sync_service.py`, `resolve_provider_team_identity`

### New identity creation

If no existing provider identity is found:

1. Search null-provider Team candidates by exact name and optional exact country.
2. Attach the provider identity if exactly one candidate exists.
3. Reject ambiguity if more than one candidate exists.
4. Otherwise upsert a new Team using `(provider, provider_id)`.

Evidence:
- `app/repositories/team_repository.py`, `find_candidate_null_provider_teams`, `attach_provider_identity`
- `app/services/team_sync_service.py`, `resolve_provider_team_identity`

### `ensure_teams_exist`

This method only resolves existing `(api-football, provider_id)` identities, or fetches and upserts missing Team payloads.

Evidence:
- `app/services/team_sync_service.py`, `ensure_teams_exist`

It does not search aliases or use metadata from a second provider.

### `upsert_team`

This method:

- Validates exactly one Team in provider response
- Validates provider ID presence and match
- Requires a valid Team name
- Reuses or creates the Team
- Updates name/country/logo/stadium/founded
- Synchronizes `country_id`
- Queues cache invalidation

Evidence:
- `app/services/team_sync_service.py`, `upsert_team`

## 5. Duplicate Prevention

### Database duplicate prevention

`uq_teams_provider_provider_id` prevents duplicate `(provider, provider_id)` rows.

### Application duplicate prevention

`find_by_provider_identity(...)`:

- Executes a provider/provider-ID query
- Raises `AmbiguousProviderIdentityError` if more than one row is returned

Evidence:
- `app/repositories/team_repository.py`

### Upsert behavior

`upsert_by_provider_identity(...)`:

- Uses PostgreSQL `ON CONFLICT ON CONSTRAINT uq_teams_provider_provider_id`
- Updates name/country/logo/stadium/founded
- Re-queries the provider identity to verify the resolved row

Evidence:
- `app/repositories/team_repository.py`

### Same real-world Team with multiple local rows

The system does not have a merge mechanism or duplicate-name/canonical-team detector.

Two Teams can remain duplicated if:

- They have different provider identities
- Their names and countries differ
- Provider identities arrive before reconciliation
- Two provider-specific IDs point to the same real-world club

There is no database constraint preventing this.

## 6. Multi-Provider Capability Assessment

### Can one Team support multiple provider IDs?

**FACT:** No, not through the current Team schema.

Each Team has one `provider` and one `provider_id`.

A second provider ID cannot coexist in `teams` on the same row.

### What happens if a second provider supplies the same Team?

**Current behavior is not implemented.**

Without an external matching key or pre-existing provider mapping:

- The second provider ID is not recognized as the same Team.
- If exact name/country fallback finds a single null-provider row, that row can receive the second ID.
- This would replace the current provider identity only if the row is null-provider.
- If the row already belongs to Provider A, no dedicated mapping exists to add Provider B.

The current resolver may create another Team row if no safe candidate exists.

**INFERENCE:** The second provider could work only if Fover manually pre-remaps or hardcodes the canonical row; it is not a reusable identity architecture.

## 7. Identity Conflict & Reconciliation

### Scenario A — Existing provider identity

**Current behavior:** Reuses the Team row and local `team_id`.

**Database protection:** Unique `(provider, provider_id)`.

**Test coverage:** PASS for static/unit evidence:
- `tests/test_team_architecture.py`
- `tests/test_team_identity_resolver_regression.py`
- `tests/test_team_upsert_on_conflict.py`

**Risk:** LOW for API-Football one-provider operation.

**Required improvement:** None for reuse itself, but add mapping-table support for multiple providers.

### Scenario B — New provider identity

**Current behavior:** Searches exact name/country candidates among null-provider rows, then creates or attaches.

**Database protection:** Unique provider pair after creation.

**Test coverage:** MISSING for adding a genuinely distinct provider to an existing canonical Team.

**Risk:** HIGH — no real-world identity evidence or alias key.

**Required improvement:** Candidate verification and dedicated mapping records.

### Scenario C — Same name, different teams

**Current behavior:** Exact name/country matching can attach a provider identity to the only matching null-provider row.

**Database protection:** None beyond uniqueness of the provider pair.

**Test coverage:** MISSING.

**Risk:** HIGH, especially for clubs with duplicate names or incomplete country data.

**Required improvement:** Require multi-factor evidence or manual verification.

### Scenario D — Same team, different names

**Current behavior:** Exact name/country matching fails if names differ, potentially creating duplicate Teams.

**Database protection:** None.

**Test coverage:** MISSING.

**Risk:** HIGH.

**Required improvement:** Aliases, external stable keys, or manual canonical mapping.

### Scenario E — Same name, different countries

**Current behavior:** Country is included when exact and non-empty.

**Database protection:** None.

**Test coverage:** MISSING.

**Risk:** MEDIUM/HIGH if country is absent or provider spelling differs.

**Required improvement:** Normalized country codes and confidence rules.

### Scenario F — Provider ID already owned

**Current behavior:**

- Normal resolution returns the existing owner.
- With `canonical_team_id`, the existing owner can be released and the ID attached to a canonical row.
- This happens only if the canonical row has no provider ID.
- If canonical checks fail or an exception occurs, it raises `CONFLICT`.

Evidence:
- `app/services/team_sync_service.py`
- `app/repositories/team_repository.py`

**Database protection:** There is no history or row-lock around the release/attach sequence.

**Test coverage:** PASS static/unit for the controlled canonical conflict test:
- `tests/test_team_identity_resolver_regression.py`

**Risk:** HIGH — reassignment can sever existing identity relationships and has no audit trail.

**Required improvement:** Durable, authorized conflict workflow with row locks and history.

### Scenario G — Missing provider ID

**Current behavior:** `find_by_provider_identity` returns `None`; unresolved items are reported. `collect_provider_evidence_for_null_provider_teams(...)` creates read-only evidence for null-provider rows.

Evidence:
- `app/repositories/team_repository.py`
- `app/services/team_sync_service.py`

**Database protection:** Provider ID is nullable.

**Test coverage:** Static/unit evidence exists for missing IDs in `ensure_teams_exist`, but no reconciliation durability test exists.

**Risk:** MEDIUM/HIGH; unresolved rows can remain indefinitely.

**Required improvement:** Identity resolution state and retry queue.

### Scenario H — Provider ID changes

**Current behavior:** The old ID is not found, so the system treats the replacement as a new or unresolved identity.

**Database protection:** Old and new identities are independent unless application reconciliation moves ownership.

**Test coverage:** MISSING.

**Risk:** HIGH — duplicate team or lost historical identity mapping.

**Required improvement:** Identity deactivation and replacement/successor mapping.

### Scenario I — Concurrent identity resolution

**Current behavior:**

- Same `(provider, provider_id)` insert uses PostgreSQL conflict upsert.
- The name/country candidate attach path uses two sequential updates and no explicit row-lock contract.
- No deterministic transaction lock covers lookup, release, attach, and verification.

**Database protection:** Unique constraint protects against duplicate provider pair rows.

**Test coverage:** MISSING for real PostgreSQL concurrent resolution.

**Risk:** MEDIUM/HIGH for identity reassignment and ambiguous candidate races.

**Required improvement:** Transactional lock/update and real PostgreSQL concurrency tests.

## 8. Provider Data Precedence

### Current authoritative provider

**FACT:** API-Football is effectively authoritative in the code.

Evidence:

- `TeamProvider`
- Hard-coded `"api-football"` lookups
- API-Football squad eligibility checks
- API-Football H2H/statistics/event resolution

### Metadata overwrite

`upsert_team(...)` updates:

- name
- country
- logo
- stadium
- founded

For a second provider, if it could resolve to the same Team, no provider-priority or field-source ownership prevents it from overwriting these fields.

Evidence:
- `app/services/team_sync_service.py`
- `app/repositories/team_repository.py`, `update_provider_metadata`

### Missing metadata architecture

The system does not maintain:

- A field-level source
- Provider priority
- Metadata verification status
- Canonical versus provider-specific metadata
- A provider update timestamp
- Metadata conflict history

**Recommendation:** Separate identity matching from metadata ownership. Identity precedence and metadata precedence are distinct concerns.

## 9. Existing System Dependencies

### Local Team ID can remain unchanged

**FACT:** All major relationships use `teams.team_id`.

Preserving `team_id` is feasible and critical.

Examples:

- `matches.home_team_id`
- `matches.away_team_id`
- `standings.team_id`
- `player_team_memberships.team_id`
- `match_events.team_id`
- `analytics_*_team_id`
- `injuries.local_team_id`
- squad state `team_id`

Evidence:
- `app/models/match.py`
- `app/models/standing.py`
- `app/models/player_team_membership.py`
- `app/models/analytics.py`
- `app/models/injury.py`

### Services affected by a mapping table

The following must use mapping-aware lookup for provider IDs:

- `TeamRepository`
- `TeamSyncService`
- `TeamService`
- `FixtureSyncService`
- `LeagueSyncService`
- `AnalyticsProjectionService`
- `EventSyncService`
- `LineupSyncService`
- `StandingSyncService`
- `StatisticsService`
- `H2HSyncService`
- `InjuryService`
- `PlayerTeamMembershipService`
- `SquadAutoSyncService`

### Services that should remain unchanged

The following can continue using local `team_id` after resolution:

- Match persistence
- Standing storage
- Squad membership storage
- Player membership
- H2H/local analytics
- Match event persistence
- Redis cache keys based on local Team ID

### Cache impact

The mapping table can preserve existing cache keys as long as provider-to-local resolution remains stable.

Changing or merging a local Team ID would require cache invalidation and relationship migration. The target design should avoid changing existing `team_id` values.

## 10. Sync & Operational Reliability

### Initial and league synchronization

League sync and fixture sync resolve Team IDs before creating matches or standings.

Evidence:
- `app/services/league_sync_service.py`
- `app/services/fixture_sync_service.py`

### Identity resolution safety

- Idempotent for existing `(provider, provider_id)`
- Uses PostgreSQL conflict upsert
- Uses savepoints or resource locks in surrounding match synchronization
- Returns unresolved identities rather than silently treating provider ID as local ID

### Missing safety

- No team identity retry state separate from Squad
- No mapping conflict history
- No manual reconciliation queue
- No deactivation state
- No primary identity state
- No provider-ID replacement state
- No identity-specific Prometheus metrics

### Squad separation

Squad Auto Sync is a separate recovery subsystem.

It uses:

- `team_squad_sync_state`
- leases
- generations
- retries
- stale claim recovery

Evidence:
- `app/models/team_squad_sync_state.py`
- `app/services/squad_auto_sync_service.py`

**FACT:** It must not be confused with provider identity reconciliation.

## 11. Test Coverage

### Verified static test evidence

The following test files exist:

- `tests/test_team_architecture.py`
- `tests/test_team_foundation.py`
- `tests/test_team_upsert_on_conflict.py`
- `tests/test_team_identity_resolver_regression.py`
- `tests/test_team_scheduler_hardening.py`

### Test classification

| Behavior | Classification | Evidence |
|---|---|---|
| Existing identity reuse | PASS — static/unit evidence | `test_team_identity_resolver_regression.py`, `test_team_upsert_on_conflict.py` |
| New identity creation | PASS — static/unit evidence | `test_team_architecture.py` |
| Duplicate provider identity | PASS — static/unit evidence | `test_team_upsert_on_conflict.py` |
| Multiple providers for one Team | MISSING | No mapping table/test |
| Provider ownership conflict | PASS — static/unit evidence | `test_team_identity_resolver_regression.py` |
| Provider ID reassignment | MISSING | No history or authorization test |
| Name/country ambiguity | MISSING | No test |
| Missing provider ID | PARTIAL static evidence | `ensure_teams_exist` includes null ID, but no reconciliation test |
| Concurrent upsert | MISSING | No real PostgreSQL concurrency test |
| Transaction rollback | MISSING | No Team identity rollback integration test |
| Identity history | MISSING | No table or test |
| Incorrect mapping recovery | MISSING | No merge/reassignment workflow test |
| Real test execution | NOT RUN | Isolated guard environment unavailable |

### Test execution limitation

The audit did not execute the test suite.

The repository isolated test guard requires approved test database and Redis environment variables. This audit did not configure or weaken those guards.

Therefore test classes marked PASS mean static and unit evidence only, not a successful executed verification.

## 12. Security & Data Integrity

### Dangerous operations

1. Reassigning provider identity to another local Team
2. Releasing an existing provider identity
3. Attaching a provider ID based only on name/country
4. Creating a duplicate local Team
5. Overwriting canonical metadata from another provider
6. Merging unrelated Teams

### Existing safeguards

- Provider pair uniqueness
- Name/country candidate matching
- Conflict exception handling
- Existing identity reuse
- Post-commit cache invalidation
- Fail-closed duplicate provider identity handling

### Missing safeguards

- Authorization-specific reconciliation endpoint
- Identity change history
- Required verification evidence
- Row locking across conflict remediation
- Database-level canonical mapping relationship
- Field-level source/precedence
- Merge audit and rollback

## 13. Maturity Scorecard

| Category | Score | Evidence | Missing capability |
|---|---:|---|---|
| Local Team Identity Stability | 85 | Stable integer `team_id`, relationships continue to use it | Reassignment/merge controls |
| Provider Identity Uniqueness | 80 | Unique `(provider, provider_id)` constraint | Only supports one identity per Team |
| Identity Resolution Accuracy | 45 | Existing identity reuse and exact name/country fallback | Alias, cross-provider match, confidence, verification |
| Duplicate Prevention | 60 | Provider-pair uniqueness and duplicate-row detection | No duplicate local-Team detection or merge |
| Multi-Provider Support | 20 | Provider field exists generically | No multiple identity rows or mapping table |
| Conflict Detection | 55 | Duplicate-row exception and conflict ownership path | No durable conflict record or reconciliation status |
| Conflict Reconciliation | 25 | Limited controlled reassignment test | No merge/replacement/recovery workflow |
| Metadata Source Management | 15 | Direct Team metadata fields | No provider source, priority, or field ownership |
| Transaction & Concurrency Safety | 45 | Postgres upsert uniqueness, surrounding locks | Mapping attach/release has no lock/history/real concurrency test |
| Test Coverage | 40 | Focused unit/API tests | Missing multi-provider, concurrency, rollback, history tests |
| Monitoring & Recovery | 25 | Squad-only metrics | No team identity recovery metrics or queue |
| Production Readiness | 35 | Basic operation implemented | Dangerous cross-provider gaps remain |

## 14. Critical Findings

### P0 — Provider mapping is not multi-provider capable

**Evidence:** `Team.provider/provider_id`
**Problem:** One Team can hold only one provider namespace and ID.
**Risk:** Creating duplicate local Teams or replacing identity when providers are added.

### P0 — Provider reassignment has no history or rollback

**Evidence:** `release_provider_identity` and `attach_provider_identity`
**Problem:** Updates are mutable, with no identity-change table.
**Risk:** Audit loss and incorrect relationship mapping.

### P0 — No duplicate local-Team merge workflow

**Evidence:** No merge model, repository, migration, or API found.
**Problem:** Unrelated duplicates can persist.
**Risk:** Corrupted match, squad, and player relationships.

### P1 — Name/country fallback is unsafe as identity proof

**Evidence:** `find_candidate_null_provider_teams`
**Problem:** Exact text matching can merge identical names or miss changed names.
**Risk:** Incorrect canonical Team resolution.

### P1 — No metadata provenance or provider precedence

**Evidence:** `update_provider_metadata`
**Problem:** Every provider sync can overwrite canonical fields.
**Risk:** Inconsistent name/country/logo/stadium/founded values.

### P1 — Conflict reassignment is not concurrency-safe

**Evidence:** `resolve_provider_team_identity`
**Problem:** Lookup/release/attach sequence lacks explicit row-lock and history.
**Risk:** Race or partial correction in concurrent synchronization.

## 15. Missing Capabilities

### Critical Missing Capabilities

- Dedicated provider identity mapping
- Identity uniqueness per `(provider, provider_id)`
- Many identities to one canonical Team
- Identity lifecycle and verification
- Identity reassignment and replacement audit
- Team merge/canonicalization workflow
- Conflict queue/manual review
- Real-time duplicate identity detection

### Important Improvements

- `team_provider_identity` repository
- Provider namespace registry
- Normalized country/alias matching
- Field-level metadata source and precedence
- Identity-specific metrics and retry state
- PostgreSQL concurrency tests
- Migration backfill with validation

### Optional Future Enhancements

- Alias table
- External stable key ingestion
- Identity confidence score
- Automated merge suggestions
- Admin identity review UI
- Identity change rollback API

## 16. Recommended Target Architecture

### Recommended model: dedicated provider identity mapping

Add a `team_provider_identities` table:

- `identity_id`
- `team_id`
- `provider`
- `provider_id`
- `status`
- `is_primary`
- `verified_at`
- `first_seen_at`
- `last_seen_at`
- `created_at`
- `updated_at`

Conceptual rules:

1. `teams.team_id` remains the canonical local identity.
2. `(provider, provider_id)` is unique.
3. One Team can have many identity rows.
4. One provider identity belongs to only one Team.
5. Primary provider is metadata-dependent, not necessarily identity precedence.
6. Identity lifecycle has active/inactive/replaced states.
7. Identity changes are transactionally recorded.
8. Reassignment requires explicit authorized reconciliation.
9. Name/country matching never has authority to merge or reassign without verification.
10. Existing `teams.provider/provider_id` must remain temporarily compatible during migration.

### Transaction boundaries

Identity resolution should:

- Lock the relevant Team and identity rows
- Check for existing identity
- Insert or activate mapping
- Record verification/change history
- Return the canonical `team_id`
- Commit atomically

Provider HTTP calls should remain outside the write transaction.

### Minimum safe architecture improvement

At minimum, if a full mapping table is deferred:

1. Preserve `teams.team_id`.
2. Add a new mapping table.
3. Backfill existing API-Football IDs into it.
4. Make it the lookup source.
5. Keep `teams.provider/provider_id` read-only compatibility fields temporarily.
6. Add provider status and primary fields.
7. Block reassignment by normal sync.
8. Add an explicit reconciliation operation for conflicts.

## 17. Migration & Compatibility Risks

### Backfill

Every existing non-null `teams.provider/provider_id` pair must become a mapping row.

Null provider IDs should remain unmapped and unresolved.

### Constraints

The mapping table must enforce:

- Unique `(provider, provider_id)`
- Foreign key to `teams.team_id`
- Unique primary identity per Team/provider or primary semantics controlled in service/DB
- Valid lifecycle state

### Compatibility

Existing services that read `team.provider_id` must be migrated to mapping lookup gradually.

During the transition:

- Existing API-Football lookup can use the mapping table
- `teams.provider/provider_id` can remain fallback compatibility
- No local `team_id` values should change
- Match, standings, squad, and player foreign keys remain intact

### Rollback

Rollback must:

- Stop new mapping writes
- Preserve existing Team IDs
- Remove only newly introduced tables/columns
- Not alter existing provider ID values or relationships

## 18. Prioritized Recommendations

| Finding ID | Problem | Proposed solution | Benefit | Risk | Dependencies | Priority | Complexity |
|---|---|---|---|---|---|---|---|
| IM-1 | One identity per Team | Add `team_provider_identities` | True multi-provider support | Duplicate mapping or migration mistakes | Migration/backfill verification | P0 | High |
| IM-2 | Unsafe reassignment | Controlled reconciliation with locks/history | Prevent identity corruption | Incorrect reassignment remains possible | Mapping table | P0 | Medium |
| IM-3 | Name/country is weak evidence | Candidate confidence and aliases/manual verification | Fewer false merges | More manual unresolved cases | Product reconciliation policy | P0 | Medium |
| IM-4 | No metadata provenance | Field-level source/precedence | Stable canonical metadata | Provider changes no longer auto-win | Canonical metadata policy | P1 | Medium |
| IM-5 | No identity retry state | Add identity sync/recovery state | Recover unresolved/replaced IDs | Operational complexity | Mapping table | P1 | Medium |
| IM-6 | No concurrency verification | PostgreSQL concurrency tests | Verify duplicate and reassignment safety | Unverified race risk until tested | Isolated PostgreSQL | P1 | Medium |
| IM-7 | No identity metrics | Mapping counts/conflicts/retries | Operational visibility | Monitoring overhead | Mapping state | P1 | Low |
| IM-8 | No alias support | Alias table or canonical-name evidence | Cross-name matching | Overmatching risk | Reconciliation policy | P2 | Medium |

## 19. Evidence Appendix

### Core source files

- `app/models/team.py`
- `app/repositories/team_repository.py`
- `app/providers/team_provider.py`
- `app/services/team_sync_service.py`
- `app/services/team_service.py`
- `app/services/league_sync_service.py`
- `app/services/fixture_sync_service.py`
- `app/services/squad_auto_sync_service.py`
- `app/services/player_team_membership_service.py`
- `app/services/analytics_projection_service.py`
- `app/services/event_sync_service.py`
- `app/services/standing_sync_service.py`
- `app/services/statistics_service.py`
- `app/services/h2h_sync_service.py`

### Database migrations

- `alembic/versions/a7b8c9d0e1f2_add_team_master_fields.py`
- `alembic/versions/20260901_team_identity_timestamps.py`
- `alembic/versions/20260824_add_team_coach_relationship.py`
- `alembic/versions/20260904_merge_team_identity_and_lineup_finalization.py`

### Tests

- `tests/test_team_architecture.py`
- `tests/test_team_foundation.py`
- `tests/test_team_upsert_on_conflict.py`
- `tests/test_team_identity_resolver_regression.py`
- `tests/test_team_scheduler_hardening.py`
- `tests/test_event_team_identity.py`
- `tests/test_squad_auto_sync_service.py`
- `tests/test_squad_membership_sync.py`
- `tests/test_player_team_membership_service.py`

### Audit limitations

No live database inspection, migrations, provider calls, destructive SQL, record reassignment, record merging, or Docker changes were performed.

The audit test suite was not executed because the repository isolated-test guard requires approved environment configuration.

## 20. Final Verdict

**Final Verdict:** **PARTIALLY IMPLEMENTED**

## 21. Final Questions

### A. How does the current Provider Identity Mapping system work?

It stores one `(provider, provider_id)` pair directly on each `teams` row and resolves local `team_id` through `TeamRepository.find_by_provider_identity(...)`.

### B. Can one local Team currently support multiple external provider IDs?

No. The schema stores only one `provider`/`provider_id` pair on the Team row.

### C. What happens if a second provider supplies the same real-world Team?

It is not safely supported. The system may attach the ID to one null-provider row, fail ambiguously, or create another local Team. No cross-provider matching table exists.

### D. What are the most dangerous identity conflict scenarios?

- Reassigning an existing provider ID to another Team
- Merging or duplicating canonical Teams
- Same-name/different-team false matches
- Concurrent identity resolution
- Provider ID replacement without history

### E. Does Fover need a dedicated team_provider_identities table?

Yes, if multi-provider support is a real requirement. The table is the minimum safe structure for one Team with many external IDs.

### F. What existing files and services would be affected?

- `Team`, `TeamRepository`, `TeamProvider`, `TeamSyncService`, `TeamService`
- Fixture, league, standings, statistics, H2H, event, lineup, injury, squad, and player membership synchronization
- Analytics projection and provider-ID lookup services
- Any cache/API code that assumes `team.provider_id` is the only provider identity

### G. What must be preserved to avoid breaking the existing system?

- Existing `teams.team_id`
- Existing match and standing foreign keys
- Existing squad and player membership relationships
- Existing API-Football lookup behavior during migration
- Existing cache keys
- Existing provider pair uniqueness

### H. What is the minimum safe architecture improvement?

Add a dedicated mapping table, backfill API-Football identities, make provider mapping the lookup source, keep local Team IDs unchanged, and require explicit reconciliation for reassignment or merge operations.

### I. What should be implemented first?

1. Mapping table and migration/backfill
2. Provider identity repository and atomic lookup
3. Reconciliation state/history
4. Provider lookup migration across sync services
5. Real PostgreSQL concurrency tests

### J. What should NOT be implemented yet?

- Automatic name-only merges
- Automatic provider reassignment
- Team ID replacement
- Automatic deletion or merge of existing Teams
- Field-level metadata authority without evidence
- Alias/localization expansion without product or reconciliation need

### K. What is the recommended next step?

Wait for approval, then prepare a design requirements or technical design for the mapping table. No implementation or migration should begin until the backfill, conflict, and primary-provider semantics are approved.
