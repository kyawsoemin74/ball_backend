# FOVER Phase 2 — Approval Gate Review

**Review date:** 2026-12-18  
**Mode:** Read-only design review; no implementation authorized or performed  
**Overall verdict:** **NOT READY FOR APPROVAL**

## 1. Executive Summary

The Phase 2 design has a sound core: provider identities remain namespaced,
Event Team membership is validated against Match participants, repair
classification is intended to include every Event, SQL comparisons are
NULL-safe, and repair is fail-closed and transactional. The transaction
proposal also correctly distinguishes EventSync's savepoint from the
caller's root transaction.

Approval is not ready for two reasons:

1. **Gate 3 — duplicate Event rejection needs more evidence.** The proposed
   fingerprint omits persisted name fields and there is no provider Event
   identifier in the inspected model/payload path that can distinguish a
   duplicated record from two legitimate, otherwise-identical Events. No
   existing test or provider contract evidence establishes that this
   fingerprint is safe to reject.
2. **Gate 7 — isolation requirements need a concrete configuration correction.**
   The existing Compose file fixes the project, volume, and network names and
   persists PostgreSQL data in a named volume. The guard also accepts the
   primary test role as database owner without applying its restricted-role
   checks. The proposed disposable-per-run setup must explicitly override
   these names and use a constrained app/repair role before it can be
   accepted.

The migration is committed in repository history and has later migrations
that descend from it, but actual deployment state remains unverified. The
safe design condition is to treat it as immutable and use a follow-up
revision; do not infer deployment from Git history.

## 2. Review Scope and Safety Confirmation

Reviewed the complete Phase 2 design and the relevant Phase 1 audit,
Event/Team services and repositories, models, repair script, migration,
resource-lock and final-match/scheduler paths, tests, Git history, and
isolated test configuration. The repository and history were primary
evidence; statements in prior reports were not treated as independently
verified deployment or database evidence.

This review did **not** connect to any database, access Production, execute
tests, run repair or migration commands, or run Docker/Compose. It did not
modify source code, tests, migrations, database records, environment
configuration, or Docker resources. Only this review report was created.

The Phase 1 report records an earlier read-only inspection of
`fover_match_test` with no application tables. That observation was not
repeated here because this task prohibits database access; it is reported as
prior evidence, not a fresh finding.

## 3. Repository Evidence Inventory

| Evidence | Inspected source and relevant location | What it establishes |
|---|---|---|
| Current Event validation and mapping | `app/services/event_sync_service.py:93-244`, `_validate_event_response`, `_get_match_team_ids`, `refresh_match_events` | Team IDs must be integer/non-bool but may be zero or negative. Match participants are read without a row lock. Team resolution is exact by provider and ID, then participant-checked; Player resolution occurs inside the same per-Event loop. |
| Persistence boundary | `app/repositories/event_repository.py:20-55`, `replace_match_events` | Requires an explicit positive integer `canonical_team_id` before deleting the old snapshot, but does not load the Match or validate participation. |
| Provider identity | `app/repositories/team_repository.py:91-111`, `find_by_provider_identity`; `app/models/team.py:8-17` | Lookup scopes by exact provider and stringified provider ID and raises on multiple rows. Model declares `(provider, provider_id)` uniqueness; `provider_id` is nullable. Deployed constraint state is not established by source. |
| Match/Event relations | `app/models/match.py:10-19,41-49`; `app/models/match_event.py:5-29` | Match provider identity and nullable home/away Team FKs; Event has non-null Match and Team FKs plus Team/player/assist names and IDs. FKs do not encode Match-participant membership. |
| Repair discovery/execution | `ops/repair_match_event_team_ids.py:37-111,120-203,219-342,352-434` | Candidate query uses inner Match join and nullable `<>`; categories combine ambiguous/unresolved; execution receives an eligible subset and does not rediscover/revalidate Team mappings under lock. |
| Migration | `alembic/versions/20261211_match_event_team_fk.py:10-13,24-108,111-123` | Revision/down-revision are declared; orphan Team check exists; missing Match is not separately checked; mismatch predicate uses nullable `<>`; creates a restrictive Team FK and index. |
| Event advisory lock | `app/services/resource_lock.py:10-48,87-100` | Canonical lock identity is `fover:sync:<type>:<identity>` and advisory locks are transaction-scoped. |
| Final-match transaction path | `app/services/final_match_sync_service.py:201-231,283-287`; `app/services/scheduler.py:748-920` | Final Match state is written before Event Sync; failed Event outcome is recorded and committed by the scheduler. No EventSync-owned savepoint currently exists. |
| Event identity tests | `tests/test_event_team_identity.py:113-290` | Covers canonical home/away mapping, unresolved/mismatched Team rejection before repository replacement, and canonical persistence. No negative/zero ID or duplicate-payload test was found in this file. |
| Repair/migration tests | `tests/test_match_event_team_id_repair.py:33-104`; `tests/test_match_event_team_id_repair_migration.py:5-28` | Repair tests cover home/away classification, ambiguous/name mismatch, and confirmation-count refusal. Migration tests inspect metadata/source text; they do not execute migration behavior against PostgreSQL. |
| Finalization/transaction tests | `tests/test_final_match_sync_phase3.py:330-370,996-1035`; `tests/test_transaction_ownership.py:18-20,127-176` | Tests cover retryable finalization failure and a generic fake savepoint example, not real Player/Event rollback within an AsyncSession transaction. |
| Test guard/configuration | `isolated_test_guard.py:16-28,87-162,192-245`; `docker-compose.match-test.yml:1-43` | Guard checks APP_ENV and exact database target and database-reported identity; primary role is not privilege-restricted. Compose uses fixed names and a persistent named database volume. |
| Migration Git history | Commit `690a3d4e856ff9c4b5bfe4c60fabd465fe51194f` adds the migration; `20261213_pt_l1_snapshot_identity.py:12` descends from it | The migration is committed and part of a later revision chain. This is not proof that any database applied it. |
| Phase 1 evidence | `docs/PHASE_1_CURRENT_STATE_AUDIT_REPORT.md:39-70,434-488,583-594` | Records prior isolated DB inspection and its limitations, and explicitly treats Production migration/count reports as unverified. |

No tests or static-analysis commands were run during this design review.

## 4. Detailed Review of Gates 1–8

### Gate 1 — Repair Classification Policy

**Decision: APPROVE WITH CONDITIONS**  
**Evidence status: PARTIALLY VERIFIED**

The design defines all eight required outcomes and an intentional order in
`docs/PHASE_2_CORRECTIVE_DESIGN.md:205-267`. Its proposed all-Event base
relation uses `match_events LEFT JOIN matches`, requires both the sum of
category counts and the count of distinct classified Event IDs to equal the
total, and gives the NULL-safe complete-Match predicate:

```sql
event.team_id IS DISTINCT FROM match.home_team_id
AND event.team_id IS DISTINCT FROM match.away_team_id
```

The predicate correctly treats a value as distinct from NULL. The design
separately marks missing Match/participant context ineligible rather than
using NULL to infer a repair. It also distinguishes a presently valid local
Team outside the Match from a legacy Provider ID, which is an important
false-positive prevention rule.

The proposed categories can form an exhaustive partition if implemented
strictly in the stated precedence order. However, the document does not yet
provide a complete decision table for every intersection—for example,
namespace conflict plus duplicate identity, or incomplete participant data
plus conflicting name evidence. The two reconciliation assertions are
necessary but do not alone prove that the classification predicates cannot
overlap.

Blocking the whole run when any row is ineligible is technically justified
for the stated no-partial-repair policy: the migration's eventual global
integrity requirement and a run-wide repair claim should not silently ignore
unresolved rows. It is conservative and may block safe candidates due to an
unrelated row; the design correctly acknowledges that trade-off.

**Condition:** Define the classifier as an ordered, exhaustive decision
function (including tie precedence), then test every category and
representative overlapping conditions. Preserve the all-or-nothing gate
unless a separately approved partial policy is introduced.

### Gate 2 — Provider Team Name Corroboration Policy

**Decision: APPROVE WITH CONDITIONS**  
**Evidence status: PARTIALLY VERIFIED**

Current Event Sync resolves with `TeamRepository.find_by_provider_identity`
using provider `"api-football"` and the provider ID; the repository stringifies
the ID, scopes by both columns, and fails closed if multiple rows are found
(`app/services/event_sync_service.py:197-207`;
`app/repositories/team_repository.py:91-108`). The Team model declares the
provider/ID unique constraint, though deployed enforcement is not verified
(`app/models/team.py:8-17`).

The design makes names corroboration only, prohibits name-only mapping,
requires both names to be non-empty, classifies disagreement as ambiguous,
and does not propose fuzzy matching
(`docs/PHASE_2_CORRECTIVE_DESIGN.md:205-267`). Trim, internal-whitespace
collapse, and case-fold are deterministic and appropriately conservative for
this purpose. They can produce false negatives for aliases, localization,
accents, or spelling changes; that is safer than silently resolving by name.

Existing repair code only strips and case-folds and considers two whitespace
strings equal (`ops/repair_match_event_team_ids.py:114-117`); existing tests
do not test blank/whitespace values. Exact Provider identity uniqueness also
needs a deployed-constraint precondition or explicit duplicate check.

**Condition:** Keep Provider identity as the sole lookup key; validate
non-empty normalized names only as corroboration; add tests for whitespace,
case, empty values, mismatch, duplicate identities, and non-API namespace.
Treat name mismatches/normalization failures as ineligible, never as a
fallback mapping.

### Gate 3 — Duplicate Event Payload Rejection

**Decision: NEEDS MORE EVIDENCE**  
**Evidence status: NOT VERIFIED**

The proposed fingerprint includes elapsed/extra time, canonical Team ID,
event type/detail/comments, and Provider Player/Assist IDs, and rejection
would occur before Player writes and snapshot replacement
(`docs/PHASE_2_CORRECTIVE_DESIGN.md:157-180`). This ordering protects the
existing snapshot from a rejected response.

The inspected `MatchEvent` model also persists `team_name`, `player_name`,
and `assist_name` (`app/models/match_event.py:21-29`); those fields are not
included in the fingerprint. The source path does not expose a stable
Provider Event identifier that could disambiguate otherwise identical rows.
Two legitimate events can therefore share the proposed fingerprint, while
name differences in persisted payloads could be collapsed into the same
fingerprint. The repository has no event business-key uniqueness constraint.

No test currently verifies duplicate detection, and the inspected source,
tests, and documents provide no Provider contract or production-safe sample
proving that repeated fingerprints are invalid duplicates rather than
distinct events. Rejection is safer than deduplication only if the fingerprint
is a valid uniqueness signal; that premise is unverified.

**Required evidence/action:** Before approving rejection, establish the
Provider's event identity/duplicate contract or review representative
non-Production payload fixtures. Decide whether all persisted fields belong
in the fingerprint and whether legitimate identical events are possible.
Until then, do not silently deduplicate; preserve the existing snapshot on
any chosen validation failure and make the policy's sync-failure risk
explicit for approval.

### Gate 4 — EventRepository Participant Validation

**Decision: APPROVE WITH CONDITIONS**  
**Evidence status: PARTIALLY VERIFIED**

`EventRepository.replace_match_events` receives a local Match ID and
canonical local Team IDs, so it can independently load the Match and check
that each Team is one of its non-NULL participants. Today it only verifies
that every explicit canonical ID is a positive integer before deleting the
snapshot; it does not check Match existence or participation
(`app/repositories/event_repository.py:20-55`). A repository-side check
before deletion is a narrow defense against callers bypassing the normal
SyncService path and preserves the existing architecture.

The proposed `FOR SHARE` Match check can prevent participant changes while
the repository operation runs, provided it uses the caller's same transaction.
It does not prove that the provider ID resolved to that local Team; that
identity remains EventSyncService's responsibility. The design's proposed
lock order—Match before Team rows—avoids an inversion with repair, which
locks Match before Teams. A direct ORM or SQL write that bypasses
`replace_match_events` can still evade the repository check; a Team FK only
checks existence. The design appropriately treats a trigger as a separate
scope decision.

**Condition:** Validate the complete payload and Match membership before
snapshot deletion, acquire the Match lock before EventSync Team identity
locks, and retain the same root transaction through replace/flush. Clearly
limit the guarantee to repository-mediated writes unless arbitrary ORM/SQL
writers are brought into scope. Add direct repository and concurrency tests.

### Gate 5 — EventSync Transaction and Savepoint

**Decision: APPROVE WITH CONDITIONS**  
**Evidence status: PARTIALLY VERIFIED**

Current `EventSyncService.refresh_match_events` validates response shape,
then processes Events one at a time: it resolves a Team and then Player and
Assist identities before moving to the next Event
(`app/services/event_sync_service.py:93-151,169-244`). Thus an earlier
Player upsert can occur before a later Event's Team identity fails. The
service and repositories do not own root commits. Final-match orchestration
persists final Match state before calling Event Sync, and the scheduler marks
the failed attempt retryable and commits it
(`app/services/final_match_sync_service.py:201-231`;
`app/services/scheduler.py:748-920`). This creates the side-effect risk
identified in the Phase 1 audit.

Prevalidating all Team identities before Player writes addresses that
specific late-Team failure. A savepoint around all Event-related Player
upserts and Event replacement also protects against later Player/flush
failures while leaving the caller's finalization state in the root
transaction.

SQLAlchemy-specific caveat: `AsyncSession.begin_nested()` flushes pending ORM
state before issuing the SAVEPOINT. Pending final Match state will therefore
be flushed into the still-uncommitted root transaction before the savepoint;
that is consistent with the design's intention to preserve it on savepoint
rollback. Any Event/Player write pending before the savepoint would also be
outside it. The design's requirement that no Event/Player writes happen
before entering the savepoint is essential.

Existing finalization tests verify failure/retry reporting using test doubles;
the generic savepoint example in `test_transaction_ownership.py` also uses a
fake context manager. Neither proves real AsyncSession/PostgreSQL rollback of
Player and Event rows while retaining final Match state.

**Condition:** Keep root commit/rollback caller-owned; enter the savepoint
before any Event-related Player mutation; allow exceptions inside it to
propagate through rollback before recording finalization failure. Verify with
isolated PostgreSQL tests for a late Team failure, Player insert followed by
Event flush failure, and commit of failure status with no partial Player or
Event rows. Include a test showing intended final Match state remains in the
root transaction.

### Gate 6 — Alembic Migration Versioning

**Decision: APPROVE WITH CONDITIONS**  
**Evidence status: PARTIALLY VERIFIED**

The migration declares revision
`20261211_match_event_team_fk` with down-revision
`20261202_squad_auto_sync` (`alembic/versions/20261211_match_event_team_fk.py:10-13`).
Git commit `690a3d4e856ff9c4b5bfe4c60fabd465fe51194f` added it, and the
committed `20261213_pt_l1_snapshot_identity` revision descends from it.
This proves repository history and a downstream migration chain, not that
any database applied the migration.

Current upgrade checks orphan Team references and fails with bounded examples
(`:35-61`), then attempts a participant check with an inner join and
`<>` comparisons (`:63-93`). The comparison is not NULL-safe; missing Match
rows are not counted by that inner join. The Team FK and its
`ON DELETE RESTRICT` behavior enforce Team existence, not participation.
The migration creates the index and FK, but does not verify existing index
definitions; downgrade drops objects by expected name when found
(`:95-123`). Current migration tests check metadata/source text rather than
executing these cases (`tests/test_match_event_team_id_repair_migration.py:5-28`).

The proposed preflight checks correctly separate orphan Team, missing Match,
and participant mismatch conditions and use `IS DISTINCT FROM` for the
nullable relation (`docs/PHASE_2_CORRECTIVE_DESIGN.md:405-465`). Deployment
state remains unknown because this review did not access a database and the
Phase 1 test target lacked `alembic_version`.

**Condition:** Treat the committed migration as immutable and use a new
follow-up validation revision unless deployment/change-control evidence
proves that editing it is safe across every environment and downstream
revision. Verify exact FK/index definitions and transactional DDL behavior in
the isolated database. Do not equate the migration's presence in Git with
deployment.

### Gate 7 — Isolated Test Environment and Safety Guard

**Decision: APPROVE WITH CONDITIONS**  
**Evidence status: PARTIALLY VERIFIED**

The current guard requires `APP_ENV=test`, requires an explicit
`DATABASE_URL`, rejects `TEST_DATABASE_URL`, checks exact loopback host,
port, database, role, and password presence, and compares database-reported
database/role/port/owner (`isolated_test_guard.py:87-162,192-245`). It does
not check a per-run sentinel, application schema, or Alembic head. It applies
restricted-role flag checks to the two audit databases, but not to the
primary `fover_match_test` connection (`:128-162,225-245`).

Compose binds PostgreSQL to loopback, but sets the same named role as
`POSTGRES_USER`, fixes the Compose project/network names, and mounts the
fixed persistent volume `fover_match_test_postgres_data`
(`docker-compose.match-test.yml:1-15,37-43`). The current primary role is
the database owner by guard assertion; its actual superuser/role flags are
not independently verified here. A unique Compose project alone would not
change the explicit fixed volume name.

The design's dedicated disposable database, target recheck, schema/revision
gate, and migration-owner/app-role separation are directionally sound
(`docs/PHASE_2_CORRECTIVE_DESIGN.md:520-561`). To be effective with the
actual configuration, setup must also use unique volume and network names
or a separately generated disposable configuration, and must not run the
existing fixed-volume Compose target as if it were per-run disposable.

**Condition:** Amend the setup requirements to explicitly override fixed
Compose/volume/network names; verify the exact server/database/role and a
per-run sentinel; check required tables and Alembic head before tests; use a
separate migration owner and a restricted app/repair role; and ensure no
Production credentials are loaded. Do not use the test database's name alone
as a safety proof. No environment or database operation was performed in
this review.

### Gate 8 — Production Safety and Separate Approval

**Decision: APPROVE**  
**Evidence status: VERIFIED IN THE DESIGN**

The design states that no Production operation is included or authorized and
requires fresh evidence, target verification, and separate written approval
for Production access, dry run, repair, migration, or deployment
(`docs/PHASE_2_CORRECTIVE_DESIGN.md:736-763`). The implementation sequence
also stops before any Production decision or operation (`:711-734`).
Approval of the corrective design therefore does not imply implementation
authorization or Production access.

For operational clarity, future approval requests should identify separately
whether they authorize Production read-only inspection, dry-run
classification, repair execution, or migration/deployment. No such approval
was requested or granted in this review.

## 5. Cross-Gate Consistency Review

- **Classification and execution:** The all-Event partition and no-ineligible
  gate are consistent. The classifier still needs explicit intersection
  precedence; count reconciliation alone is not a proof of exclusivity.
- **Provider identity and Repository guard:** Provider namespace/ID
  resolution belongs in EventSyncService; Repository can enforce local
  participant membership but cannot independently establish provider
  identity. The two checks are complementary, not duplicates.
- **Lock ordering:** The proposed `match_result` advisory lock, then `events`
  advisory lock, then Match/Team/Event row locks is compatible with the
  final-match lock path because both repair and final-match first serialize
  on `match_result`. EventSync must lock Match before Team identity rows.
  Ensure lock acquisition occurs in one caller-owned transaction and that
  normal Event writes always use the Event resource lock.
- **Savepoint and finalization:** A savepoint can isolate Event/Player writes
  while preserving the root transaction's final Match state and failure
  record. SQLAlchemy's pre-savepoint flush makes write ordering and real
  transaction tests mandatory.
- **Repair and migration:** Repair must produce rows that satisfy the
  migration's Team FK and participant checks. The migration remains a
  validator/schema step, not a data repair. A Team FK alone is insufficient
  to prove Match membership.
- **Isolation and migration testing:** Historical bad-data fixtures need a
  pre-FK schema or separate database; otherwise the FK prevents seeding an
  orphan. The fixed persistent volume must not be reused as a disposable
  per-run target.
- **Evidence boundaries:** The Phase 1 database result was not repeated here.
  Neither its empty schema nor the migration's Git presence proves current
  deployment or Production state.

## 6. Identified Risks and Missing Evidence

1. No evidence that the proposed Event fingerprint denotes an invalid
   duplicate rather than a legitimate repeated event; the fingerprint also
   omits persisted names.
2. No deployment record or database evidence for whether
   `20261211_match_event_team_fk` has been applied.
3. No real PostgreSQL integration test of savepoint rollback with Player,
   Event, and finalization writes in one AsyncSession root transaction.
4. No populated isolated test schema, schema-head check, or run-specific
   sentinel has been verified during this review.
5. The primary isolated database role's effective privileges are not
   constrained by the current guard; its role flags were not queried here.
6. Existing repair tests are limited to basic classification and confirmation
   refusal; they do not test NULL participants, namespace mismatch, blank
   names, stale reports, Team changes, full count reconciliation, or
   transactional rollback.
7. Phase 1's reported empty test database and historical Production counts
   were not independently rechecked. Conflicting historical Production
   statements remain documentary evidence only.

## 7. Recommended Corrections to the Design

1. **Do not finalize Gate 3 yet.** Obtain provider contract or fixture
   evidence for duplicate semantics. Revisit fingerprint completeness and
   explicitly decide how to handle two valid identical events.
2. **Make the classification algorithm executable on paper.** Add a
   precedence/pseudocode sequence resolving all overlaps, then assert one
   output category for every Event ID and exact reconciliation.
3. **Harden the isolated setup instructions.** State that existing
   `docker-compose.match-test.yml` cannot be used unchanged for per-run
   disposal: its project, network, and volume names are fixed. Require unique
   resources, a run sentinel, required schema/head verification, and
   distinct migration/app roles.
4. **Keep the existing migration immutable by default.** Git proves it is
   committed and has a downstream revision, but not deployed. Prefer a new
   follow-up revision until independent deployment/change-control evidence
   supports another choice.
5. **Add concurrency and transaction acceptance tests** for the selected
   Match→Team→Event lock order, stale provider fixture identity, savepoint
   rollback, and finalization failure commit.
6. **Enumerate Production approval units** as separate requests for
   read-only inspection, dry-run, repair, and migration/deployment. Keep all
   such operations outside design approval.

## 8. Final Approval Matrix

| Gate | Decision | Evidence Status | Main Reason | Required Action |
|---|---|---|---|---|
| 1 — Repair classification | APPROVE WITH CONDITIONS | PARTIALLY VERIFIED | Required categories, left join, `IS DISTINCT FROM`, count reconciliation, and no-partial gate are specified; overlap precedence needs executable detail. | Specify exhaustive precedence and test all categories/intersections. |
| 2 — Provider name corroboration | APPROVE WITH CONDITIONS | PARTIALLY VERIFIED | Provider identity is the key; names are only deterministic corroboration. Normalization/blank/duplicate cases lack coverage. | Add focused tests and retain conservative fail-closed behavior. |
| 3 — Duplicate Event rejection | NEEDS MORE EVIDENCE | NOT VERIFIED | Fingerprint omits persisted names and no stable provider Event identity or contract proves equal fingerprints are invalid duplicates. | Obtain Provider evidence and decide fingerprint/rejection policy before approval. |
| 4 — Repository participant validation | APPROVE WITH CONDITIONS | PARTIALLY VERIFIED | Repository can check canonical local Team membership before delete; provider identity remains SyncService responsibility. | Enforce Match→Team lock order and transaction scope; test direct caller/concurrency cases. |
| 5 — Savepoint transaction | APPROVE WITH CONDITIONS | PARTIALLY VERIFIED | Correct root/savepoint ownership, but no real AsyncSession test demonstrates Player/Event rollback with retained finalization state. | Test SQLAlchemy pre-savepoint flush and rollback behavior against isolated PostgreSQL. |
| 6 — Migration versioning | APPROVE WITH CONDITIONS | PARTIALLY VERIFIED | Revision is committed with descendants; deployed state unknown. Existing SQL misses NULL/missing-Match cases. | Default to immutable migration plus follow-up; verify exact schema and deployment evidence. |
| 7 — Isolated environment | APPROVE WITH CONDITIONS | PARTIALLY VERIFIED | Guard checks endpoint and identity, but primary role is not restricted and Compose reuses fixed persistent resources. | Use per-run unique resources, sentinel/schema checks, and separated restricted roles. |
| 8 — Production approval | APPROVE | VERIFIED IN THE DESIGN | Production access, repair, migration, and deployment are explicitly excluded and separately gated. | Request separate explicit approval for each Production operation. |

## 9. Overall Verdict

**NOT READY FOR APPROVAL**

Six gates are approvable only with conditions, Gate 3 lacks evidence needed
to approve its duplicate-rejection behavior, and Gate 7 requires concrete
isolation changes before tests can be considered safe. This verdict concerns
the corrective design only. It does not authorize implementation or any
Production access.

## 10. Recommended Next Step

Revise the Phase 2 design to address the duplicate-event evidence gap and
make the disposable test-resource/role requirements explicit. Keep the
committed migration immutable by default. Then request a focused re-review of
Gates 3, 6, and 7, with the remaining conditions tied to isolated
PostgreSQL acceptance tests. Do not begin implementation until the design is
approved and the user separately authorizes implementation.

