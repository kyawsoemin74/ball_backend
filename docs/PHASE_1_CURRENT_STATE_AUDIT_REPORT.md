# Phase 1 — Current State Audit

**Subject:** Event Team identity mapping and historical Event data repair  
**Audit date:** 2026-12-17  
**Mode:** Read-only source, Git-history, isolated database, and configuration review  
**Final verdict:** **FAIL — significant repair-validation defects and current database evidence gaps**

## 1. Executive Summary

The current Event Sync path resolves API-Football Team IDs to Fover Team IDs,
checks the resolved Team against the Match participants, and sends only the
local Team ID to Event persistence. Historical Git evidence confirms that an
earlier implementation wrote `event.team.id` directly to
`match_events.team_id`; a later commit replaced that behavior with canonical
resolution.

The live sync path therefore has the central identity correction. However,
the historical repair tool and the migration's participant-mismatch check
share a SQL NULL-semantics defect: a mismatch can be omitted from their
candidate/count queries when either Match participant ID is NULL. The repair
tool also merges ambiguous and unresolved classifications, does not verify
the provider namespace of participant Team rows, and does not lock/revalidate
the Team identity rows used by its dry-run mapping.

The isolated test database accepted a read-only connection but contains no
application tables, so the requested local Event integrity counts could not
be calculated. The default `fover_db` target was not queried because its
environment/production identity could not be independently established.

The final-match caller has a separate transaction gap: a failed Event sync
can leave Player writes from earlier Events pending, then commit them with the
failure record. The ordinary Event scheduler and historical backfill do roll
back unsuccessful Event syncs.

Documentation currently contains incompatible historical counts and
Production-execution claims. These are treated as documentary assertions, not
as independently verified current database state.

## 2. Scope, Method, and Limits

Reviewed:

- current Team, Match, and MatchEvent models;
- Team, Event, and Match repositories/services and Event API/scheduler entry
  paths;
- Event and identity tests;
- repair tool and Team/Event FK migration;
- the two historical Git commits cited by prior audit documents;
- existing repair and root-cause reports;
- local/test database target configuration.

The commits `2ad58644a2dd3c4624ad60e70e0292eefaae3c61` and
`48dbc748ce2542b3cf070f529bccbb4f7f9e0b5f` exist in the local Git object
database. The first commit's Event Repository diff writes the provider event
team ID; the second introduces canonical resolution and canonical persistence.

The read-only database inspection connected to the repository-guarded
isolated target from `.env.test` (`fover_match_test` on
`127.0.0.1:55432`, role `fover_match_test`). A repeatable-read, read-only
transaction confirmed the database identity and enumerated all non-system
tables. The `public` schema contained no user tables; `teams`, `matches`,
`match_events`, and `alembic_version` were absent. Therefore, the requested
integrity counts and applied schema revision could not be queried. No query
was issued against the default `fover_db` target because its environment and
production identity could not be independently established.

No source, test, migration, database record, service, or environment setting
was modified. The requested report path already existed as an untracked
workspace file before this audit; it was reviewed and updated in place. No
other workspace file was edited. The repair CLI and Alembic migrations were
not run, and the tests were inspected but not executed.

## 3. Current Architecture and Execution Flow

### Event Sync path

The current path is:

```text
Scheduler / authorized API route / final-match orchestration
  -> shared "events" resource lock
  -> football_service.sync_match_events
  -> EventService.sync_match_events
  -> EventSyncService.refresh_match_events
  -> EventProvider.get_match_events
  -> TeamRepository.find_by_provider_identity
  -> Match participant validation
  -> EventRepository.replace_match_events
  -> match_events
```

Evidence:

- `app/main.py` includes the matches router.
- `app/services/scheduler.py` event refresh runs under
  `run_with_resource_lock(db, "events", match_id, ...)`.
- `app/api/matches.py` historical Event backfill also uses the shared `events`
  lock and refuses to replace an existing snapshot.
- `app/services/final_match_sync_service.py` also locks the `events` resource
  before calling Event sync.
- `app/services/football.py` delegates to EventService;
  `app/services/event_service.py` delegates write orchestration to
  EventSyncService.
- `app/providers/event_provider.py:12-13` fetches `/fixtures/events` through
  `FootballAPIClient`.

**Finding — VERIFIED CORRECT:** Provider transport, sync orchestration,
identity lookup, repository persistence, and caller-owned transaction/lock
responsibilities are separated across the normal application path.

**Finding — PARTIALLY IMPLEMENTED:** `EventSyncService._get_match_team_ids`
executes a SQLAlchemy `select(Match)` directly (`app/services/event_sync_service.py:154-166`),
and `EventService.sync_match_events` separately queries Match to obtain the
provider fixture ID (`app/services/event_service.py:101-114`). This is a
service-to-database access that bypasses a Match repository. It is read-only
and does not bypass the Team identity repository or cause the observed Team
ID defect; avoid broad refactoring as part of this issue.

The standalone repair tool uses direct `asyncpg` SQL rather than application
repositories. That is an operational-data-repair boundary, not the normal
application execution path.

## 4. Team Identity Mapping Audit

### Model and key

`app/models/team.py:7-20` defines:

- `Team.team_id`: Fover local integer primary key;
- `Team.provider`: non-null provider namespace, defaulting to
  `"api-football"`;
- `Team.provider_id`: nullable provider identity stored as a string;
- `Team.name`: descriptive Team name.

The model declares `uq_teams_provider_provider_id` over `(provider,
provider_id)` at `app/models/team.py:9-11`. The corresponding schema migration
is `alembic/versions/a7b8c9d0e1f2_add_team_master_fields.py:20-32`.
PostgreSQL permits multiple NULL values under an ordinary unique constraint,
so only non-NULL identity pairs are made unique.

The lookup in `app/repositories/team_repository.py:91-112` uses both
`provider` and `str(provider_id)`. It returns one Team or `None` and raises
`AmbiguousProviderIdentityError` if multiple rows are returned. The database
unique constraint is the primary duplicate guard; the exception is defensive.

`TeamSyncService.resolve_provider_team_identity` uses this same repository
identity key and can attach or upsert Team provider identity
(`app/services/team_sync_service.py:91-180`). Event Sync does not need to
create Teams: it uses the repository lookup directly. The separate Team
onboarding path may attach an identity to exactly one null-provider Team
candidate selected using name/country; it rejects multiple candidates and
creates/upserts when none match. That onboarding heuristic is not used to
resolve individual Event Team IDs.

**Finding — VERIFIED CORRECT:** Mapping authority is `(provider,
provider_id) -> team_id`; names are not used by current Event Sync as identity
keys.

The relevant regression coverage is `tests/test_event_team_identity.py`
(provider-ID-to-local-ID mapping, unresolved IDs, participant mismatch, and
canonical repository persistence) and
`tests/test_team_upsert_on_conflict.py` (different local ID resolution and
duplicate-identity fail-closed behavior). The repository test fake exercises
the ambiguity path; the production unique constraint itself is declared in
the model and migration, but the live database schema could not be inspected.

**Finding — PARTIALLY IMPLEMENTED:** The model allows `provider_id` to be
NULL and places no positive-numeric check on it. The Event response validator
requires an integer Team ID and excludes booleans, but does not require the
provider ID to be positive (`app/services/event_sync_service.py:107-130`).
Normal Team synchronization is the data source for provider IDs, but the
Event boundary itself does not validate positivity. Resolution and Match
membership still prevent an unresolved or non-participant value from being
persisted.

### Shared pattern in other modules

- Fixture sync resolves provider Team IDs before assigning
  `Match.home_team_id` / `Match.away_team_id`
  (`app/services/fixture_sync_service.py:552-628`).
- Lineup sync calls `TeamRepository.find_by_provider_identity`, checks local
  participant membership, and separates local/provider fields
  (`app/services/lineup_sync_service.py:252-287, 376-392`).
- Match Team statistics resolve the same identity and retain both
  `team_id` and `provider_team_id`
  (`app/services/analytics_projection_service.py:211-224`).
- The analytics models define local Team foreign keys and distinct
  `provider_team_id` fields (`app/models/analytics.py:1-35, 122-150`).

**Finding — VERIFIED CORRECT:** Current Event Sync follows the same Team
identity key and local-ID persistence convention. Event records do not have a
separate provider Team ID column, unlike analytics facts.

## 5. Event Sync Process Audit

### Provider extraction and local resolution

`EventProvider.get_match_events` makes the provider request
(`app/providers/event_provider.py:12-13`). The response shape and required
fields are validated by `EventSyncService._validate_event_response`
(`app/services/event_sync_service.py:92-152`). Provider `event["team"]["id"]`
is read at line 198.

For each event, Event Sync calls:

```text
TeamRepository.find_by_provider_identity(db, "api-football", provider_team_id)
```

at `app/services/event_sync_service.py:198-203`. A missing identity logs
`TEAM_IDENTITY_MISSING` and returns failure before snapshot replacement
(`204-209`). A duplicate identity raises from the repository; Event Sync does
not catch it or persist an unresolved Provider ID.

The service obtains `int(team.team_id)` and requires it to equal the Match's
home or away local Team ID (`app/services/event_sync_service.py:211-223`).
It sets `canonical_team_id` (`228-239`), then calls the repository only after
all events have resolved (`241-242`).

### Persistence and replacement

`EventRepository.replace_match_events` validates every event's
`canonical_team_id` as a positive integer before deleting any existing
snapshot (`app/repositories/event_repository.py:20-30`). It persists
`team_id=event["canonical_team_id"]` (`34-39`). Provider `team.id` is not
persisted as `match_events.team_id`.

The Event repository does not commit; callers own the transaction. The
authorized historical backfill endpoint rolls back on unsuccessful sync or
exception and commits on success (`app/api/matches.py:1065-1125`). Scheduler
event refresh rolls back unsuccessful results (`app/services/scheduler.py:
2111-2137`). The final-match path differs: `EventSyncService` resolves player
identities while iterating Events, and a later Team-resolution failure can
return before Event replacement; the final-match scheduler then records the
failure and commits without first rolling back
(`app/services/final_match_sync_service.py:213-276`;
`app/services/scheduler.py:820-875`). Because player resolution can call
`upsert_player` (`app/services/event_sync_service.py:34-71`), this failure
path can commit earlier pending Player writes even though the Event snapshot
was not replaced.

**Finding — VERIFIED CORRECT:** Unresolved provider identities and Teams
outside the Match participants fail before the Event repository is called.
There is no success-shaped fallback that persists the provider ID.

**Finding — VERIFIED CORRECT:** Invalid `canonical_team_id` input is rejected
before the repository deletes the prior Event snapshot.

**Finding — PARTIALLY IMPLEMENTED (duplicate payload risk):** The response
validator checks event structure and primitive types but does not detect
duplicate event entries (`event_sync_service.py:107-152`). The Event table
has only its generated `id` primary key and no business uniqueness constraint
(`app/models/match_event.py:5-33`); the repository inserts every supplied
event after replacing the snapshot. Therefore, duplicate entries in a
provider response can produce duplicate Event rows. Repeated syncs do not
append because the repository deletes the match snapshot first, but that is
not payload deduplication. No evidence here establishes that the provider
currently returns duplicates.

**Finding — VERIFIED DEFECT (final-match transaction side effect):** A
provider Team identity failure after an earlier Event's player identity was
resolved can leave pending Player writes in the final-match caller's
transaction. The normal Event scheduler and historical backfill explicitly
roll back unsuccessful Event syncs; the final-match failure path can commit
the failure record without rollback. This does not persist the failed Event
snapshot, but it means the failed operation is not side-effect-free.

## 6. Match Participant Validation Audit

`Match.home_team_id` and `Match.away_team_id` are nullable foreign keys to
`teams.team_id` (`app/models/match.py:41-49`). `MatchEvent.team_id` is a
non-null Team foreign key in the model (`app/models/match_event.py:15-20`).
The Event service resolves the Provider identity first, then compares the
resolved local ID with both Match participant IDs (`event_sync_service.py:211-223`).

If both Match participant IDs are absent, or the resolved Team ID is not the
one present participant when exactly one ID is absent, current Event Sync
returns `EVENT_TEAM_IDENTITY_MISMATCH` rather than persisting the Event. If
exactly one participant ID is absent, a resolved ID equal to the other,
present participant is accepted.

**Finding — VERIFIED CORRECT:** The current Event Sync validates against
actual local Match participants, not Team names.

**Finding — NOT VERIFIED:** The database does not declare a composite
constraint tying `match_events.team_id` to a participant of its `match_id`.
The migration performs a one-time pre-check; the FK it adds only guarantees
that the Team exists. Ongoing participant membership therefore depends on
writers following the service-level validation.

`EventRepository.replace_match_events` itself checks only that
`canonical_team_id` is a positive integer; it does not load the Match or
verify participant membership. The current EventSync caller performs that
check, but a future direct repository caller could persist an existing,
non-participant Team while satisfying the simple Team foreign key.

## 7. Historical Root Cause Verification

The legacy and correction commits were verified locally:

- `2ad58644a2dd3c4624ad60e70e0292eefaae3c61` (2026-07-15) added the Event
  repository persistence assignment `team_id=event.get("team", {}).get("id")`.
  This is the provider's Team ID stored directly in the local-ID column.
- `48dbc748ce2542b3cf070f529bccbb4f7f9e0b5f` (2026-10-07) introduced
  provider Team resolution, local Match participant validation, and
  persistence through `event["canonical_team_id"]`.

**Finding — VERIFIED DEFECT (historical):** The older active write
implementation conflated Provider Team ID and Fover local Team ID.

**Finding — VERIFIED CORRECT (current source):** The present Event Sync path
uses the canonical local Team ID.

**Finding — NOT VERIFIED (current production state):** Current source does
not establish what code or database revision is deployed in Production, nor
whether historical Production data currently contains invalid values.

Existing documentation is inconsistent:

- the root-cause/design materials cite 195/210 orphan rows, 28 distinct IDs,
  and 14 affected Matches in one investigation;
- `docs/MATCH_EVENTS_TEAM_ID_REPAIR_IMPLEMENTATION_REPORT.md` and
  `docs/MATCH_EVENTS_TEAM_ID_REPAIR_EXECUTION_REPORT.md` claim a separate
  Production snapshot had 463 invalid rows, 49 IDs, 33 Matches, and that
  repair plus migration completed;
- the implementation report's header says “Production database modified:
  YES” and “Production migration executed: YES,” while its executive summary
  says “Production data remains unchanged”; the separate execution report
  asserts that 463 Production rows were updated.
- the isolated local database connection succeeded but its schema contained
  no application tables, so it cannot corroborate any of these states.

These may describe different snapshots, but the discrepancy is not resolved
by the inspected code. The reports are treated as documentary claims, not
proof of present Production state.

## 8. Existing Repair Tool Audit

`ops/repair_match_event_team_ids.py` is a standalone candidate-report and
repair program.

### Correct safeguards

- Candidate mapping compares the current integer ID with the home/away
  participant Team `provider_id` (`CANDIDATE_QUERY`, lines 37-97).
- Team name is only corroboration; `_same_team_name` compares stripped,
  case-folded names (`114-117`).
- Updates are conditioned on Event primary key, Match ID, and original Team
  ID (`300-317`).
- The execution path obtains the same per-Match advisory lock identity as
  application Event Sync (`fover:sync:events:<match_id>`; lines 243-253,
  matching `app/services/resource_lock.py:15-28`).
- It locks Matches and candidate Events and re-reads Event Team IDs
  (`255-299`).
- Unexpected update counts, remaining invalid rows, or changed Event counts
  raise inside a transaction (`300-329`), which rolls back.
- Dry-run is the default; execution requires explicit flags and a matching
  database name (`352-434`). The dry-run path performs database SELECTs only;
  `--json-report`, if supplied, writes a local report file.

### Verified repair-tool gaps

1. **NULL participant check is not safe.** Candidate selection at lines 60-64
   and `INVALID_COUNT_QUERY` at lines 101-111 use
   `event.team_id <> home_team_id AND event.team_id <> away_team_id`. If a
   participant column is NULL, SQL three-valued logic can make the predicate
   NULL and exclude a genuine mismatch. A row whose Team exists but is not
   either participant can therefore be omitted.
2. **Migration check has the same defect.** The mismatch query in
   `20261211_match_event_team_fk.py:63-73` and its example query at `75-88`
   use the same nullable comparisons. The migration can pass this
   participant-mismatch pre-check for a row when a Match participant is NULL.
   The Team foreign key itself does not enforce participant membership.
3. **Classifications are merged.** `classify_rows` labels both ambiguous and
   unresolved identities `AMBIGUOUS_OR_UNRESOLVED` (`120-164`). The report
   then counts that same reason as both `ambiguous_records` and
   `unresolved_records` (`192-199`), so the categories are not independently
   meaningful. There is no `MATCH_PARTICIPANT_MISMATCH` classification or
   count.
4. **No provider namespace assertion.** Candidate SQL reads the participant
   Team `provider_id` and name but not its `provider` value; it does not
   confirm that the Team identity is from `api-football` or that it matches
   the Match's provider (`37-59`). Current Fover data may all be
   API-Football, but this is not guaranteed by the query.
5. **Team mapping can change after dry-run.** The execution transaction locks
   Matches and Events, but not the Teams whose provider IDs/names justified
   the mapping, and it does not re-resolve the provider identity inside the
   transaction (`243-299`). A concurrent Team identity change could make the
   precomputed mapping stale. The Event resource lock prevents Event Sync
   overlap, not unrelated Team identity edits.
6. **Summary omissions.** The report counts total rows, candidate rows, and
   distinct candidate IDs, but does not report an independent already-valid
   count or a reliable split of unresolved/ambiguous/participant mismatch
   rows (`167-203`). Its counts inherit the NULL-comparison omission above.
7. **Nullable provider-ID comparison blocks safe candidates.** The `CASE`
   resolution at lines 65-95 also compares the matched side's Provider ID
   using `<>` against the opposite side. Because `Team.provider_id` is
   nullable, a known home-side match paired with a NULL away Provider ID (or
   vice versa) evaluates to NULL and is classified as ambiguous rather than
   safely resolved.
8. **Execution does not explicitly require zero ineligible rows.** The
   command builds `eligible` from the classifications and passes that subset
   to `execute_repair` without an explicit `ineligible_records == 0` gate
   (`352-434`). The transaction's global invalid-count postcondition normally
   rolls back if any detected invalid row remains, but inherits the same
   NULL-safe-count defect and is not a substitute for an explicit
   classification gate.
9. **Blank names count as corroboration.** `_same_team_name` returns true
   when both non-NULL names normalize to the empty string (`114-117`).
   `MatchEvent.team_name` permits NULL and `Team.name` is only non-NULL, not
   constrained non-empty (`app/models/match_event.py:21-22`;
   `app/models/team.py:18`). Thus two blank names can pass the nominal name
   corroboration check.
10. **Missing Match parents are not counted by repair queries.** Both the
    candidate and invalid-count queries use an inner join to `matches`
    (`37-111`). The model declares a Match foreign key, so a valid deployed
    constraint should prevent this state; the local database has no schema
    from which to verify that constraint.

The repair tests in `tests/test_match_event_team_id_repair.py` cover a
home/away mapping, an ambiguous/name-mismatch case, and confirmation-count
refusal. They do not cover NULL participants or NULL opposite-side Provider
IDs, provider namespaces, empty-name corroboration, classification gating,
or concurrent Team identity changes. The migration test file checks model
metadata and migration text; it does not execute the NULL-participant case.

**Finding — PARTIALLY IMPLEMENTED:** The tool has narrow-update, locking,
transaction rollback, and row-count/postcondition safeguards. However,
candidate discovery, mapping and postcondition queries are not NULL-safe;
classification and execution gates are incomplete; and provider identity
namespace plus Team-row stability are not verified. The current repair
process cannot be certified as complete or reliable for a populated database.

## 9. Migration Compatibility Audit

`alembic/versions/20261211_match_event_team_fk.py`:

- refuses an existing Team FK on `match_events.team_id` (`24-33`);
- fails fast for orphan Team references (`35-61`);
- attempts a Match-participant mismatch pre-check (`63-93`);
- creates `ix_match_events_team_id` and
  `fk_match_events_team_id_teams` with `ON DELETE RESTRICT` (`95-108`).

The model agrees with the intended Team FK and index
(`app/models/match_event.py:15-20`). The FK prevents nonexistent Team
references but does not enforce Match participation.

**Finding — VERIFIED CORRECT:** The migration is fail-fast for orphan Team
IDs and creates the intended restrictive FK/index.

**Finding — VERIFIED DEFECT:** Its Match participant pre-check can miss
mismatches when `home_team_id` or `away_team_id` is NULL because SQL `<>`
comparisons are not NULL-safe.

**Finding — NOT VERIFIED:** Whether this migration is currently applied in
any local or Production database could not be established without a database
schema. The isolated database has no `alembic_version` table; the execution
report claims it was applied in Production, but that claim was not
independently checked.

## 10. Local Database Integrity Results

Requested counts:

| Metric | Result |
|---|---|
| Isolated database identity | `fover_match_test`, role `fover_match_test`; connected via `.env.test` loopback target |
| Non-system user tables | 0 |
| `teams`, `matches`, `match_events`, `alembic_version` | Absent |
| Total Event records | NOT QUERYABLE — `match_events` absent |
| Orphan Team references | NOT QUERYABLE — `match_events` absent |
| Match participant mismatches | NOT QUERYABLE — `match_events` absent |
| Distinct invalid Team IDs | NOT QUERYABLE — `match_events` absent |
| Affected Matches | NOT QUERYABLE — `match_events` absent |
| Current Alembic revision / deployed constraints | NOT QUERYABLE — `alembic_version` and application tables absent |

The isolated target was confirmed from `.env.test` and
`isolated_test_guard.py` as the local test database `fover_match_test` on
`127.0.0.1:55432` with the expected isolated role. The successful inspection
used a repeatable-read, read-only transaction; PostgreSQL reported its
internal port as `5432`. This is an empty test database, not evidence that
there are zero invalid Events in an application database. The default
`fover_db` target was not queried because its environment and production
identity could not be independently established.

No prior-context count was substituted for a live result. The historical
Production figures are not local database measurements and are not compared
as though they should match.

## 11. Confirmed Defects

1. **Historical write-path defect (confirmed and fixed in current source):**
   the legacy Event Repository wrote Provider Team ID directly into
   `match_events.team_id`.
2. **Repair/migration NULL participant validation defect (current):**
   non-participant rows may be missed when Match participant IDs are NULL.
3. **Repair classification/reporting defect (current):** ambiguous and
   unresolved rows are conflated and double-counted under both labels.
4. **Duplicate payload handling gap (current):** Event response duplicates
   are not deduplicated and the Event table has no business uniqueness
   constraint. The existence of duplicate rows in any database is not
   verified.
5. **Nullable mapping logic gaps (current):** candidate/mismatch predicates
   and opposite-side Provider ID comparisons in the repair tool use
   NULL-unsafe `<>` conditions.
6. **Repair validation gaps (current):** no explicit zero-ineligible
   execution gate, no provider namespace check, mutable Team mapping rows
   are not revalidated/locked, and blank Team names can pass corroboration.
7. **Final-match transaction side effect (current):** pending Player writes
   from earlier Events can be committed with the finalization failure record
   if a later Event identity fails.
8. **Current local/Production database state is unknown:** the isolated test
   database is empty, and current application/Production counts or migration
   revision were not obtained.

## 12. Existing Correct Protections

- Provider identity is scoped by provider and provider ID.
- A named unique Team identity constraint protects non-NULL provider identity
  pairs.
- `TeamRepository.find_by_provider_identity` detects and fails closed on an
  ambiguous lookup if duplicate rows are ever returned.
- Event Sync refuses unresolved provider Team IDs.
- Event Sync validates canonical Team membership against home/away local IDs.
- Repository persistence requires an explicit positive canonical local ID
  before deleting the old snapshot.
- Event Sync resolves the entire response before calling snapshot replacement.
- Current Event persistence writes `canonical_team_id`, not provider
  `event.team.id`.
- API, scheduler, and final-match paths use the shared per-Match Event
  resource lock.
- The regular Event scheduler and historical backfill roll back unsuccessful
  syncs; the final-match failure path is the exception described above.
- Repair updates only exact Event IDs with expected Match and old Team ID
  predicates, checks row counts, and uses a database transaction.
- Migration fails fast on detectable orphan Team references and adds a
  restrictive FK.

## 13. Remaining Gaps and Risks

- The connected isolated test database has no application tables; no local
  application-data counts or current schema/revision are available.
- The 195/210/463 historical figures are unreconciled snapshots.
- Repair and migration mismatch checks do not handle NULL participants
  correctly.
- The repair tool does not verify participant Team provider namespace.
- Team identity rows are not locked/revalidated during the repair transaction.
- Repair reporting does not provide the requested independent classification
  counts.
- Provider response duplicate events are not explicitly detected.
- The Event input validator does not require Provider Team IDs to be positive.
- Final-match Event failure does not always roll back earlier pending Player
  writes.
- The database FK does not enforce that Event Team is a Match participant.
- Production repair/migration status is only reported in documents and has
  not been independently queried in this audit.

## 14. Recommended Next Steps

1. Do not execute historical repair or rerun the FK migration based solely on
   the current reports.
2. After explicit user approval for a separate correction phase, make the
   repair candidate/count predicates NULL-safe (for example, test that
   `team_id` is distinct from both nullable participant IDs) and add focused
   tests for one-null and both-null participant cases.
3. Require the repair query to establish the expected provider namespace;
   distinguish unresolved, ambiguous, and participant-mismatch categories
   instead of double-counting them; reject empty-name corroboration and
   require an explicit zero-ineligible execution gate.
4. Revalidate/lock the participant Team identity mapping during execution or
   otherwise prevent concurrent changes to the mapping evidence.
5. Ensure the final-match caller rolls back Event-related pending changes
   before persisting a failed finalization attempt.
6. Obtain an explicitly approved, guard-verified isolated database that
   contains the application schema, then rerun the read-only integrity
   queries. Do not treat the empty test database as zero invalid rows.
7. Before any future Production repair/migration, obtain a fresh Production
   dry-run report and reconcile the documentary 195/210/463 discrepancy and
   contradictory Production execution claims.
   This Phase 1 audit does not authorize implementation, repair, migration,
   or Production access.

## 15. Phase 1 Final Verdict

**FAIL — significant unknowns or defects prevent reliable repair design or
execution.**

Current Event Sync is correctly mapping provider identities to local Team IDs,
and the historical direct-persistence cause is verified. However, the
existing repair and migration participant-mismatch SQL can miss cases with
NULL Match participants; the repair tool also has incomplete classification,
namespace, Team-mapping stability, and execution-gate checks. The final-match
failure path can commit pending Player side effects. The connected isolated
database has no application tables, and Production counts and completion
claims conflict or contradict each other without independent verification.

The precise next gate is to obtain approval for correction of the repair
validation gaps, then establish access to a guard-verified isolated database
for fresh read-only integrity counts. Do not begin Phase 2, data repair, or
migration execution without further explicit approval.
