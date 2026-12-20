# FOVER Phase 2 — Root Cause Resolution & Minimal Corrective Design

**Status:** Design revision only; pending focused re-review  
**Design date:** 2026-12-18  
**Evidence basis:** Current source, targeted tests, Git history, Phase 1 audit,
and the Phase 2 approval-gate review  
**Production access or database changes:** None

## 1. Executive Summary

The original write-path defect is fixed in current source: Event Sync resolves
API-Football Team IDs through `(provider, provider_id)`, validates the resulting
Fover Team against the Match participants, and passes `canonical_team_id` to
the Event repository. The correction was introduced in
`48dbc748ce2542b3cf070f529bccbb4f7f9e0b5f`; the older direct assignment was
introduced in `2ad58644a2dd3c4624ad60e70e0292eefaae3c61`.

The proposed design preserves that flow and adds narrow safeguards:

1. Validate the complete Event response and all Team identities before any
   Player identity writes or snapshot replacement. Reject non-positive Team
   IDs. Do not infer duplicate Events from matching fingerprints.
2. Keep provider-to-local resolution in `EventSyncService`, and add a
   defensive Match-participant check at `EventRepository`'s write boundary.
   The database Team FK continues to enforce Team existence; it cannot by
   itself enforce Match participation.
3. Replace repair discovery with an all-Event, mutually exclusive
   classification. Use NULL-safe predicates, verify provider namespace,
   revalidate under locks, and refuse execution if any Event is ineligible.

For the final-match transaction issue, use a nested transaction/savepoint
around Event-related Player writes and Event replacement. The caller retains
the root transaction: on Event failure it can still persist the terminal Match
state and retryable finalization failure without committing partial Player or
Event writes.

Phase 1 reports that the isolated database `fover_match_test` had no
application tables; that observation was not repeated for this revision. No
historical counts, deployed schema, or Production repair state can be
independently established from that report.
The existing Production repair reports also conflict. The duplicate-Event
contract remains unverified; the interim policy preserves repeated payload
entries and does not reject or deduplicate by fingerprint alone. The design
remains pending focused review and requires a populated, guarded isolated
environment before implementation can be accepted.

## 2. Phase 1 Findings Traceability Matrix

| Phase 1 finding | Verified evidence | Target design | Acceptance evidence |
|---|---|---|---|
| Historical Event code persisted provider `event.team.id` directly. | Git commits `2ad58644...` and `48dbc748...`; old and changed repository assignments. | Preserve explicit `(provider, provider_id) -> Team.team_id` resolution; repository accepts only canonical IDs. | Provider-ID/local-ID home and away tests; DB rows contain participant local IDs. |
| Current Event Sync already resolves and participant-checks Teams. | `EventSyncService.refresh_match_events`; `TeamRepository.find_by_provider_identity`; `tests/test_event_team_identity.py`. | Keep resolution in SyncService; validate all Teams before Player writes. | Missing, duplicate, non-positive, and nonparticipant identities fail before snapshot replacement. |
| Event payload accepts integer zero/negative Team IDs; duplicate semantics are unverified. | `EventSyncService._validate_event_response`; Event table has no Provider event key; no verified provider contract. | Require positive non-bool integer IDs; preserve repeated Events unless a reliable uniqueness signal is verified. | Invalid payload leaves the pre-existing snapshot unchanged; duplicate equality alone does not reject or remove rows. |
| Repository validates canonical integer but not Match participation. | `EventRepository.replace_match_events` validates before deleting, but does not load Match. | Add a defensive participant check under a Match row lock before snapshot deletion. | Direct repository-call tests reject an existing but nonparticipant Team. |
| Repair/migration comparisons can miss mismatches with NULL participants. | `CANDIDATE_QUERY`, `INVALID_COUNT_QUERY`, migration mismatch query use `<>`. | Use `IS DISTINCT FROM`; classify incomplete Match context separately; report all Events. | One-null, both-null, and nonparticipant SQL integration cases. |
| Repair categories conflate ambiguous and unresolved; counts do not reconcile to total. | `classify_rows`, `build_report`; candidates are filtered before classification. | Classify every Event exactly once using the required eight categories; assert counts sum to total. | Partition/reconciliation tests, including no-match and incomplete-context rows. |
| Repair ignores Provider namespace, has stale Team mapping risk, and no explicit zero-ineligible gate. | Candidate SQL omits Team `provider`; execution locks Match/Event but not Team rows; CLI passes only eligible subset. | Exact namespace checks, row locks/revalidation, fresh digest comparison, and global no-ineligible gate. | Namespace mismatch, concurrent identity change, stale report, and gate tests. |
| Name corroboration accepts two blank strings. | `_same_team_name` compares stripped/case-folded strings but accepts empty results. | Require both normalized names to be non-empty; mismatch is conflicting evidence, not a repair. | `None`, empty, whitespace, and disagreeing names tested. |
| Migration FK proves Team existence, not participant membership; missing Match is not counted. | `20261211_match_event_team_fk.py`; model has separate Match and Team FKs. | Validate missing Match, orphan Team, and NULL-safe participant relation; verify exact constraint/index. | Migration failure leaves schema unchanged; valid migration verifies FK/index metadata. |
| Final-match caller can commit Player writes from earlier Events after later Event failure. | Event Sync interleaves player resolution with Team resolution; final-match failure is recorded and committed by scheduler. | Prevalidate all Teams first; savepoint all Event-related Player writes and snapshot replacement. | Integration test commits finalization failure while proving no partial Player/Event writes remain. |
| The approved isolated DB has no application schema; Production reports conflict. | Phase 1 read-only DB query found no application tables; prior reports assert different counts and completion states. | Build a dedicated, positively identified disposable DB and apply schema there only. | Guard rejects all non-test endpoints; migration and repair scenarios pass only on isolated target. |

## 3. Verified Root Causes

### Confirmed facts

- `Team.team_id` is the Fover local key. `Team.provider` and
  `Team.provider_id` carry provider identity. `uq_teams_provider_provider_id`
  is declared in `app/models/team.py` and created by
  `alembic/versions/a7b8c9d0e1f2_add_team_master_fields.py`.
- The legacy Event repository used `event.get("team", {}).get("id")` as
  `match_events.team_id`. That value came from the provider namespace.
- The later correction resolves the Event Team via
  `TeamRepository.find_by_provider_identity("api-football", provider_team_id)`
  and persists `event["canonical_team_id"]`.
- The current response validator checks structure and primitive types, but
  does not reject non-positive Team IDs. It does not inspect a top-level
  Provider Event `id` or identify duplicate Events.
- `EventProvider.get_match_events` returns the `/fixtures/events` response
  without a schema transformation. `MatchEvent.id` is a local autoincrement
  key; no Provider Event ID is stored in `match_events`. The EventSync path
  does not validate, map, or persist a Provider Event ID. Notification code
  optionally reads an unvalidated `event["id"]` and otherwise synthesizes a
  key; this does not establish Provider stability or uniqueness.
- Reviewed Event tests and fixtures do not demonstrate duplicate payloads or
  a Provider Event identifier. A separate post-repair audit document reports
  duplicate-shaped rows but also says the Provider payload was not retrieved
  and the cause/duplicate contract was not proven. Those database assertions
  are documentary and were not independently verified in this design review.
- `Match.home_team_id` and `Match.away_team_id` are nullable Team foreign keys.
  `MatchEvent.team_id` is non-null and has a Team FK in model metadata.
  Neither FK expresses the rule that an Event Team belongs to its Match.
- Current repair SQL uses NULL-unsafe `<>` participant tests. Its classifier
  combines `AMBIGUOUS` and `UNRESOLVED`; its CLI does not explicitly reject a
  non-zero ineligible count before calling `execute_repair`.
- The repair tool locks Match and Event rows and takes the existing
  transaction-scoped Event advisory lock, but does not lock/revalidate Team
  identity rows.
- The final-match operation updates final Match state before calling Event
  Sync. The finalization scheduler records and commits a failed attempt.
  Event Sync can create Player rows during its event loop before a later
  Team-identity failure.
- Phase 1 connected to the dedicated test database, but found no application
  tables or `alembic_version`. Production repair state is not independently
  verified. Existing reports include inconsistent 195/210/463 counts and
  contradictory statements about Production completion.

### Assumptions and evidence gaps

- The design treats `api-football` as the expected provider for the current
  Event Provider. A populated production schema and all deployed provider
  values were not inspected.
- The unique Team identity constraint is present in model/migration source;
  its presence in any deployed database is not verified.
- No historical Production backup was accessed. The design does not assert
  that any prior repair report reflects current Production data.
- Existing tests and fixtures were inspected but not run for this design
  revision. No Provider contract establishing Event uniqueness was found in
  the inspected repository.

## 4. Proposed Target Design

Retain the established flow:

```text
EventProvider
  -> EventService (facade/read coordination)
  -> EventSyncService (payload and identity orchestration)
  -> TeamRepository / EventRepository
  -> Database
```

`EventSyncService` remains authoritative for provider identity resolution and
whole-response validation. `EventRepository` gains a narrow defensive
participant invariant because it is the snapshot write boundary and can be
called without the normal SyncService path. It must not duplicate provider
identity mapping.

The repair remains an operational, standalone database tool. It may use
direct SQL, but must classify all Event records with one shared, NULL-safe
rule set and use a fully guarded transaction. The schema migration remains
separate from data repair.

No new subsystem is proposed. A small isolated-test preflight/fixture helper
may be needed because the current dedicated test database is empty.

## 5. Event Sync Integrity Design

### Validation and write ordering

Use three ordered stages:

1. **Validate provider response without writes.** Validate response shape,
   event time/type fields, and all Player/Assist identity field shapes. For
   each `event.team.id`, require an integer greater than zero and explicitly
   reject booleans. Reject an empty/malformed response according to the
   existing contract; do not replace the prior snapshot on validation error.
2. **Resolve and validate every Team without Player writes.** After the
   provider response, lock/read the Match row before Team rows; confirm the
   current `provider_fixture_id` still matches the fixture used for the
   request. Resolve each distinct Provider ID using the exact key
   `("api-football", str(provider_team_id))`. First obtain the mapping set,
   lock all resolved Team rows in ascending local `team_id` order, then
   re-resolve under lock. If any mapping changed, abort and retry from a fresh
   provider request. Missing identity returns a failed sync. Multiple
   matching rows raise/fail closed. Require the resolved local ID to be
   positive and equal to the Match's actual `home_team_id` or
   `away_team_id`. No name-only fallback or Team creation is permitted in
   Event Sync.
3. **Normalize, then persist repeated Events as received.** Replace each
   normalized Event's Team ID with the local ID and set
   `canonical_team_id`. Do not reject, merge, or remove Events solely because
   their payload fields or a computed fingerprint match. Resolve
   Player/Assist identities only after all Events pass Team validation. Run
   Player upserts and `EventRepository.replace_match_events` inside an Event
   savepoint, flush there, and release the savepoint only on complete success.
   The root transaction remains caller-owned.

This prevents a late malformed/unknown Team from triggering earlier
Player-upsert side effects. The savepoint covers failures during Player
resolution or Event replacement after validation.

### Duplicate Event evidence and interim policy

**Evidence status: EXTERNAL EVIDENCE REQUIRED.** Do not assume that equal
payloads represent the same occurrence.

The current `MatchEvent` model persists these fields:

- Local database identity: `id` (autoincrement) and `match_id`.
- Time: `time_elapsed`, `time_extra`.
- Team: canonical `team_id`, `team_name`.
- Player: local `player_id`, `provider_player_id`, `player_name`.
- Assist: local `assist_id`, `provider_assist_id`, `assist_name`.
- Event description: `type`, `detail`, `comments`.
- Local timestamps: `created_at`, `updated_at`.

The Provider-shaped fields consumed by EventSync are `time.elapsed`,
`time.extra`, `team.id`, `team.name`, `player.id`, `player.name`,
`assist.id`, `assist.name`, `type`, `detail`, and `comments`. The
`EventProvider` is transport-only and returns `/fixtures/events` without
establishing a schema. `MatchEvent.id` is generated locally. EventSync does
not validate or persist a Provider Event-level `id`. A notification path
optionally reads `event.get("id")`, but does not establish that it is stable
or unique. No Provider Event ID or uniqueness contract was verified in the
repository.

Existing Event test fixtures do not establish duplicate semantics or show a
stable Provider Event ID. `docs/EVENT_SYSTEM_POST_REPAIR_PRODUCTION_AUDIT.md`
reports duplicate-shaped rows, but also states that the Provider snapshot
was not retrieved and the cause was unproven. Treat that report as an
unverified documentary claim, not as provider evidence. The actual Provider
contract and payloads for those rows remain unavailable.

| Alternative | Data-loss / false-positive risk | False-negative / sync risk | Assessment |
|---|---|---|---|
| A. Reject every repeated fingerprint | Does not delete rows already stored, but can reject an otherwise valid new snapshot and leave stale Events. High false-positive risk if two legitimate Events share the fields. | Incomplete fingerprints can miss duplicates. Every repeated shape causes a sync failure. | Not approved without a Provider uniqueness guarantee. |
| B. Deduplicate repeated fingerprints | Can silently drop legitimate Event occurrences; highest direct data-loss risk. | An incomplete fingerprint can still retain duplicates; deduplication semantics remain unknown. | Not approved. Never deduplicate from fingerprint equality alone. |
| C. Preserve repeated Events; fingerprint equality is not proof | No automatic loss or rejection of legitimate repeated events. If the Provider actually duplicated a row, that duplicate may persist. | Does not prevent payload duplicates; synchronization proceeds with the received list. | **Selected interim behavior** until a reliable uniqueness signal is verified. |
| D. Use a verified stable Provider Event identity | Can safely identify repeated representations only if the Provider documents identity scope and uniqueness; a bad assumption can still drop an event. | A missing/unstable identifier or incomplete validation can leave duplicates. | Reconsider only after Provider documentation or controlled fixtures verify the ID and its semantics; requires separate design approval. |

A computed fingerprint may be used for diagnostics or evidence collection only;
it must not reject the response, deduplicate rows, or otherwise decide
uniqueness. If later evidence establishes a stable Provider Event ID, define
its scope and handling in a separately approved revision. Any genuine
validation or identity failure continues to return before snapshot replacement,
preserving the existing Event snapshot.

### Repository safeguard

Keep the service-level check: it has provider identity context and can return
the established failure result. In addition, `EventRepository` should:

- load the Match by local ID under a share lock;
- reject a missing Match;
- verify every `canonical_team_id` is a positive integer and equals a
  non-NULL home or away local Team ID;
- validate all entries before the first delete or insert;
- complete all validation before deleting the old snapshot;
- persist only the explicit `canonical_team_id`.

An existing Team FK then proves the persisted ID references a Team row. The
repository check prevents direct repository callers from bypassing Match
membership validation. A database FK cannot distinguish a provider number
from a local number if the number happens to reference a local Team; the
application must never write the raw provider ID.

### Identity-row stability and transaction boundary

The caller-owned root transaction must contain all validation, row locks,
Player upserts, Event replacement, and flushes. EventSync acquires the
existing per-Match `events` advisory lock at its established caller boundary;
repair acquires `match_result` advisory locks before `events` locks. After
those advisory locks, the row-lock order is always:

1. Match row first, under `FOR SHARE`; revalidate `local_match_id`,
   `provider_fixture_id`, `provider`, and both participant IDs after locking.
2. Resolve the distinct Provider identities, then lock the resolved Team
   rows under `FOR SHARE`, sorted by local `team_id`. Re-read the exact
   `(provider, provider_id)` mappings while locked. If any identity or
   mapping changed, abort the whole sync and retry from a fresh Provider
   request.
3. Event rows, in ascending Event primary-key order, as needed by replacement
   or repair.

Use `FOR SHARE`, not merely `FOR KEY SHARE`, for Team rows whose non-key
identity fields or names must remain stable: a weaker key-share lock need not
block updates to those fields. Row locks remain until the caller's root
transaction ends, even if the Event savepoint is rolled back.

The declared unique constraint `uq_teams_provider_provider_id` must be
enabled in the deployed schema before Event Sync is considered safe. The
repository's duplicate-row detection fails closed for duplicates already
visible to a query, but row locks alone cannot prevent a concurrent duplicate
insert when the unique constraint is absent. If the constraint is not
verified, fail the deployment/readiness gate; do not rely on lookup-time
duplicate detection as a concurrency guarantee.

`EventRepository` repeats Match-existence and participant-membership
validation under the Match share lock before deleting the old snapshot. This
protects calls that use `replace_match_events`; it does not protect arbitrary
direct SQL or ORM writes that bypass that repository method. The FK still
enforces only Team existence. Repository-mediated writers must also use the
same per-Match `events` advisory lock and caller-owned transaction; the
participant check alone does not serialize two concurrent snapshot
replacements.

## 6. Historical Data Classification Rules

Classify every `match_events` row exactly once. No classification may be
dropped because a join fails or a nullable comparison evaluates to UNKNOWN.
The table gives the evidence rules. The ordered decision function following
it is authoritative whenever more than one condition could apply.

| Classification | Evidence and rule | Auto-repair |
|---|---|---|
| `ALREADY_VALID` | Match row exists; `event.team_id` is positive, references an existing Team, and equals either non-NULL Match participant ID. This is true even if the other participant is NULL; no Team ID change is required. | No update; not ineligible. |
| `MATCH_CONTEXT_INCOMPLETE` | Match is missing; both participant IDs are NULL; a non-NULL participant ID has no Team row; or, for a non-`ALREADY_VALID` Event, either participant ID is NULL. Insufficient Match context must not be guessed. | No. |
| `MATCH_PARTICIPANT_MISMATCH` | Match context is complete, but `event.team_id` already references a local Team that is neither participant; or an otherwise unique provider identity resolves to a local Team outside the Match. This includes a possible numeric collision between a provider ID and an unrelated local ID. | No. |
| `PROVIDER_NAMESPACE_MISMATCH` | Match provider is not `api-football`, or a participant carrying the candidate provider ID is in a different provider namespace. A numeric ID from another provider is not an API-Football identity. | No. |
| `AMBIGUOUS` | More than one Team row has the exact expected `(provider, provider_id)`; both sides/conflicting evidence match; or non-empty Event and resolved participant names disagree. | No. |
| `UNRESOLVED` | Stored Event Team ID is non-positive; no exact provider identity exists; provider identity is NULL, noncanonical, or unusable; the candidate name is missing/empty; or the Event name is missing/empty so corroboration cannot be established. | No. |
| `REPAIRABLE_HOME` | Event ID is orphaned from `teams`; Match context is complete; exactly one Team globally has provider `api-football` and exact `provider_id == str(event.team_id)`; it is exactly `home_team_id`; no ambiguity/namespace conflict exists; and both normalized names are non-empty and equal. | Yes, to `home_team_id`. |
| `REPAIRABLE_AWAY` | Same requirements as `REPAIRABLE_HOME`, with the unique candidate exactly `away_team_id`. | Yes, to `away_team_id`. |

### Exhaustive classification precedence

Build exactly one input record for every `match_events.id`. Start from
`match_events`, `LEFT JOIN matches`, and left-join the stored Team and each
participant Team. Compute exact Provider-identity candidate counts in a
separate aggregate keyed by `(provider, provider_id)` so joins cannot
multiply the Event row. The classifier returns the first matching outcome:

```text
for each source Event e, exactly once:
  if Match row is absent:
      MATCH_CONTEXT_INCOMPLETE
  else if e.team_id <= 0:
      UNRESOLVED
  else if stored event.team_id exists as a Team and equals a non-NULL
          Match.home_team_id or Match.away_team_id:
      ALREADY_VALID
  else if both participant IDs are NULL
          or exactly one participant ID is NULL
          or any non-NULL participant ID has no Team row:
      MATCH_CONTEXT_INCOMPLETE
  else if stored event.team_id exists as a Team but is neither participant:
      MATCH_PARTICIPANT_MISMATCH
  else if Match.provider != "api-football":
      PROVIDER_NAMESPACE_MISMATCH
  else if a participant has the exact candidate provider_id under a
          provider other than "api-football":
      PROVIDER_NAMESPACE_MISMATCH
  else:
      candidates = Teams whose provider == "api-football"
                   and provider_id == canonical_decimal_string(e.team_id)
      if candidates.count > 1:
          AMBIGUOUS
      else if candidates.count == 0:
          if a Team has the same exact provider_id under another provider:
              PROVIDER_NAMESPACE_MISMATCH
          else:
              UNRESOLVED
      else:
          candidate = the single candidate
          if candidate.team_id is neither home_team_id nor away_team_id:
              MATCH_PARTICIPANT_MISMATCH
          else if candidate.team_id equals both participant IDs:
              AMBIGUOUS
          else if either Event or candidate Team name is NULL/empty
                  after trim and whitespace collapse:
              UNRESOLVED
          else if normalized Event and candidate Team names differ:
              AMBIGUOUS
          else if candidate.team_id == home_team_id:
              REPAIRABLE_HOME
          else:
              REPAIRABLE_AWAY
```

This precedence intentionally means:

- A stored local Team that is already a participant is `ALREADY_VALID`,
  including when the other participant ID is NULL.
- A non-already-valid Event with incomplete participants is
  `MATCH_CONTEXT_INCOMPLETE`, even if other evidence conflicts. No mapping is
  inferred from an incomplete Match.
- A currently valid local Team outside the Match is always
  `MATCH_PARTICIPANT_MISMATCH`; never reinterpret its numeric ID as a legacy
  Provider ID.
- A duplicate exact `(api-football, provider_id)` identity is `AMBIGUOUS`
  before checking which duplicate is a participant.
- A non-positive stored Event Team ID is `UNRESOLVED`; it is never
  interpreted as a Provider identity or accepted as a canonical Team ID.
- A same-number identity only in another provider namespace is
  `PROVIDER_NAMESPACE_MISMATCH`, never a candidate mapping. A NULL
  `provider_id` is not an identity match; if no exact mapping exists the row
  is `UNRESOLVED`.
- A participant's exact candidate `provider_id` under a different provider
  is classified as `PROVIDER_NAMESPACE_MISMATCH` before testing a
  nonparticipant Provider candidate. This avoids treating a cross-namespace
  collision as a valid mapping.
- A NULL `provider_id` on the opposite participant does not make an exact,
  unique mapping on the other side ambiguous. A missing participant Team row
  is instead `MATCH_CONTEXT_INCOMPLETE`.
- Missing/whitespace-only names are `UNRESOLVED`; conflicting non-empty
  names are `AMBIGUOUS`. Names are consulted only after exact identity has
  resolved a participant.

The function must return one and only one label for every Event row. Fail
report certification and execution if any Event has zero or multiple labels,
if any duplicate `event.id` appears in the classified set, or if:

```text
sum(counts for all eight labels) != total match_events rows
count(distinct classified event.id) != total match_events rows
```

Any non-zero count in `UNRESOLVED`, `AMBIGUOUS`,
`MATCH_PARTICIPANT_MISMATCH`, `MATCH_CONTEXT_INCOMPLETE`, or
`PROVIDER_NAMESPACE_MISMATCH` blocks the complete repair run. There is no
partial-repair exception in this design.

Important details:

- A currently valid local Team ID that is not a Match participant is always
  `MATCH_PARTICIPANT_MISMATCH`; do not reinterpret it as a legacy Provider ID.
- A missing Match or incomplete participant context is never repaired.
  `ALREADY_VALID` takes precedence only when the stored local Team is already
  an actual known participant.
- A NULL `provider_id` on the candidate Team is `UNRESOLVED`. A NULL
  `provider_id` on the *opposite* participant does not by itself make a
  non-NULL exact identity ambiguous; NULL is not an identity match. All other
  requirements, including complete Match context and name corroboration, still
  apply.
- Provider IDs are compared textually and exactly to the canonical decimal
  representation of a positive integer (`str(event.team_id)`). Do not cast
  arbitrary `provider_id` strings to integers or accept `"003"` as `"3"`.
- Normalize names only for corroboration: trim, collapse internal whitespace,
  and case-fold; require both values to remain non-empty. Do not use names to
  find a Team, perform alias/fuzzy matching, or repair a mismatch.
- Examples: `"  North   United "` and `"north united"` corroborate after
  normalization; `"North United"` versus `"North City"` is `AMBIGUOUS`;
  `NULL`, `""`, or whitespace-only on either side is `UNRESOLVED`; an exact
  provider ID under a different provider is
  `PROVIDER_NAMESPACE_MISMATCH`, regardless of matching names.
- A participant Team provider namespace is checked independently of its
  `provider_id`. A same-number ID in another namespace cannot resolve an
  Event.
- Duplicate provider identities are detected even if the normal unique
  constraint should prevent them. More than one exact identity is
  `AMBIGUOUS`.

Example NULL-safe participant predicate for a complete Match:

```sql
event.team_id IS DISTINCT FROM match.home_team_id
AND event.team_id IS DISTINCT FROM match.away_team_id
```

This is true for a nonparticipant even if a participant column is NULL. For
the repair classifier, missing Match/participant context is categorized first
as `MATCH_CONTEXT_INCOMPLETE`; the predicate is not used to turn incomplete
context into a repair candidate.

The report must include all Events, including those with no Match row. Build
the base set from `match_events LEFT JOIN matches`; join participant and
current Team rows without multiplying Event rows. If joins or identity
duplicates could fan out, aggregate identity counts separately. Enforce:

```text
sum(all eight classification counts) == total_event_records
unique classified event_id count == total_event_records
```

Failure of either invariant aborts both report certification and execution.

## 7. Repair Transaction and Locking Design

### Dry-run and target gate

- Dry-run is the default and performs SELECTs only. It reports the target
  identity, code revision, generated time, total rows, eight mutually
  exclusive class counts, affected Matches, exact proposed old/new IDs, and a
  stable digest of all classified row evidence.
- The execution path requires an explicit target URL and explicit approval
  arguments. It must not read `DATABASE_URL` as a fallback and must not load
  Production `.env` values.
- Verify both parsed connection target and database-reported identity before
  any repair query: exact allowed host/port/database/role, server port/owner,
  and an isolated-instance sentinel. A mismatch fails closed.
- A prior dry-run is approval evidence, not an update manifest. Execution
  performs fresh classification and compares the new stable digest and
  counts with the approved report. Any change requires a new dry-run and
  approval.
- There is no partial-repair policy in this design. If any Event is
  `UNRESOLVED`, `AMBIGUOUS`, `MATCH_PARTICIPANT_MISMATCH`,
  `MATCH_CONTEXT_INCOMPLETE`, or `PROVIDER_NAMESPACE_MISMATCH`, execute
  nothing. `ALREADY_VALID` rows are permitted. Every repairable row must be
  included.

### Lock order and revalidation

Use transaction-scoped locks and fail immediately on contention. For an
execution spanning multiple Matches, use this order:

1. Acquire `match_result` advisory locks for all affected Match IDs in
   ascending order. This coordinates with `FinalMatchSyncService`, which
   takes `MATCH_RESULT_LOCK_RESOURCE = "match_result"` before updating Match
   state.
2. Acquire the existing `events` advisory locks for all affected Match IDs
   in ascending order, using the exact canonical identity
   `fover:sync:events:<local_match_id>`. Use the same hash/transaction lock
   semantics as `resource_lock.py`.
3. Lock Match rows by `local_match_id` ascending.
4. Lock all participant Team identity rows by `team_id` ascending.
5. Lock all Event rows for affected Matches by `event.id` ascending.

The Event scheduler takes only the Event advisory lock before reading/writing
that Match, then locks Match before Team and Event rows. It either completes
first or is refused while repair holds the lock. Final-match takes the
Match-result lock first, so repair's first lock serializes with it and avoids
an Event-lock/Match-row inversion. EventSync must lock Match before Team
identity rows as well. Sorted IDs avoid cross-Match row-lock inversions. If
any lock cannot be acquired within the configured nonblocking policy, roll
back and require a fresh execution attempt.

After locks, repeat complete classification and revalidate every repair row:
Match ID and both participant IDs, Match/provider namespace, Team IDs and
provider fields, exact unique provider identity, names, original Event
`team_id`, and the approved digest. Verify that the deployed
`uq_teams_provider_provider_id` constraint is enabled before execution; if
not, abort rather than risk a concurrent duplicate identity. Lock/re-read
Teams because a Provider identity or corroborating name may have changed
since dry-run.

### Transaction pseudocode

```text
verify_explicit_target()
begin READ COMMITTED transaction
  verify_database_identity_again()
  fresh_plan = classify_every_event()
  require fresh_plan.digest == approved_digest
  require fresh_plan.ineligible_count == 0
  acquire match_result advisory locks, sorted
  acquire events advisory locks, sorted
  lock Matches, Teams, Events in the order above
  locked_plan = classify_every_event_again()  # new statement snapshot
  require locked_plan.digest == approved_digest
  require locked_plan.ineligible_count == 0

  for each REPAIRABLE_HOME/AWAY Event:
    UPDATE match_events
       SET team_id = :resolved_local_team_id
     WHERE id = :event_id
       AND match_id = :expected_match_id
       AND team_id = :expected_old_team_id
    require exactly one affected row

  after_plan = classify_every_event()
  require every row is ALREADY_VALID
  require no orphan Team refs, missing Matches, or participant mismatches
  require each affected Match's Event row count is unchanged
  persist the prepared audit manifest
commit
finalize the audit report as COMMITTED
```

Any failed comparison, row count, postcondition, timeout, cancellation, or
database error rolls back the complete data transaction. Do not retry a
deadlock or lock-timeout failure using the same stale plan; repeat dry-run
and target confirmation.

### Idempotency, interruption, and audit evidence

- A fresh run after success sees no repairable IDs and makes no updates.
- The update predicate includes Event primary key, Match ID, and old Team ID;
  it never updates by Team ID alone.
- If the client loses its connection during COMMIT, report `COMMIT_UNKNOWN`;
  do not automatically retry. Reconcile exact Event IDs and the expected
  before/after values using read-only queries before any new approval.
- Require a durable report path before execution. Record run ID, database
  identity (no credentials), code revision, approved/fresh digests, counts,
  per-Event before/after values, evidence fields, lock outcomes, update row
  counts, postcondition counts, and final commit state. Write a prepared
  manifest before commit; if final report persistence fails after commit,
  mark the outcome unknown and reconcile. Do not claim a committed repair
  without verification.
- Record unrelated concurrent Event writes in the run summary, but validate
  unchanged row counts for the affected Matches and exact update counts. Do
  not use a changing global Event count as the only proof of this
  transaction's write set.

## 8. Migration Safety Design

### Versioning policy

`20261211_match_event_team_fk.py` is committed in Git, and the committed
`20261213_pt_l1_snapshot_identity.py` revision descends from it. These facts
prove repository history, not database deployment. Actual deployment state
is unknown. Treat the existing revision as immutable; do not edit it merely
because the current local test database has no schema or because deployment
evidence is unavailable. Use a new follow-up validation revision if further
migration checks are required.

Before any future migration operation, independently verify the target
database's `alembic_version` state against the expected migration graph and
the exact approved head(s). Refuse to proceed on an unknown, unexpected, or
branched state. Do not infer the applied revision from the file's presence in
Git or from an earlier report.

### Required preflight checks

Run all checks before DDL and produce counts plus a bounded set of examples:

Use separate count queries and bounded examples. Never hide a missing Match
through an inner join, and never place an unbounded result set in a diagnostic:

```sql
-- Orphan Team references: count and up to 10 examples
SELECT count(*)
FROM match_events e
LEFT JOIN teams t ON t.team_id = e.team_id
WHERE t.team_id IS NULL;
SELECT e.id, e.match_id, e.team_id
FROM match_events e
LEFT JOIN teams t ON t.team_id = e.team_id
WHERE t.team_id IS NULL
ORDER BY e.id
LIMIT 10;

-- Missing Match references: count and up to 10 examples
SELECT count(*)
FROM match_events e
LEFT JOIN matches m ON m.local_match_id = e.match_id
WHERE m.local_match_id IS NULL;
SELECT e.id, e.match_id, e.team_id
FROM match_events e
LEFT JOIN matches m ON m.local_match_id = e.match_id
WHERE m.local_match_id IS NULL
ORDER BY e.id
LIMIT 10;

-- Existing Match, but Event Team belongs to neither participant (NULL-safe)
SELECT count(*)
FROM match_events e
JOIN matches m ON m.local_match_id = e.match_id
WHERE e.team_id IS DISTINCT FROM m.home_team_id
  AND e.team_id IS DISTINCT FROM m.away_team_id;
SELECT e.id, e.match_id, e.team_id, m.home_team_id, m.away_team_id
FROM match_events e
JOIN matches m ON m.local_match_id = e.match_id
WHERE e.team_id IS DISTINCT FROM m.home_team_id
  AND e.team_id IS DISTINCT FROM m.away_team_id
ORDER BY e.id
LIMIT 10;

-- Report participant NULL context separately; it is not itself a mismatch
-- when the Event belongs to the other known participant.
SELECT count(*) FILTER (WHERE m.home_team_id IS NULL) AS null_home_events,
       count(*) FILTER (WHERE m.away_team_id IS NULL) AS null_away_events,
       count(*) FILTER (
           WHERE m.home_team_id IS NULL AND m.away_team_id IS NULL
       ) AS both_null_events
FROM match_events e
JOIN matches m ON m.local_match_id = e.match_id;

-- Verify the actual applied Alembic revision state before a follow-up.
SELECT version_num FROM alembic_version ORDER BY version_num;
```

Report the three integrity counts independently and participant-NULL counts
separately. Do not infer that a Team FK proves the participant relation. With
one participant NULL, an Event matching the other participant is
relationally valid for the database invariant; an Event matching neither is
a mismatch. With both participants NULL, every Event is a mismatch. The
repair classifier is more conservative and marks any non-already-valid Event
with incomplete context as ineligible. An absent `alembic_version` table,
unexpected revision set, or unexpected graph head is a hard preflight failure.

Fail before schema changes if any orphan Team reference, missing Match, or
participant mismatch exists. Diagnostics should include exact counts and at
most ten ordered row examples; do not place a potentially huge result set in
an exception.

### FK/index compatibility and transaction

- Verify `fk_match_events_team_id_teams` has the exact constrained/referred
  columns and `ON DELETE RESTRICT` behavior.
- Verify `ix_match_events_team_id` is the expected non-unique index on
  `match_events.team_id`.
- If an object with the expected name has a different definition, or an
  unexpected FK already constrains `team_id`, stop with a precise diagnostic;
  do not silently accept or drop it.
- Before a follow-up revision, verify the expected current Alembic revision
  state and exact existing FK/index definitions from database catalogs; fail
  closed if either is absent, invalid, or conflicts with the expected schema.
- The Team FK protects local Team existence and delete restriction. The
  `match_id` FK protects Match existence. Neither enforces that the Team is a
  participant.
- A PostgreSQL `CHECK` constraint cannot safely inspect another table. A
  composite FK cannot express “home OR away” without a schema redesign.
  Therefore participant membership remains an application invariant checked
  by both EventSyncService and EventRepository. A trigger would be required to
  enforce it for arbitrary direct SQL writers; that is not recommended in
  this minimal scope.
- Run validation and DDL in one migration transaction after Event writes are
  quiesced. Lock tables in Match, Team, Event order if needed to close the
  precheck/DDL race, set a bounded lock timeout, and fail/rollback on
  contention. Test this only in the isolated database.
- Downgrade must remove only objects owned by the migration revision, must
  not modify Event data, and must not imply that it reverses any historical
  Team-ID repair. Exercise downgrade/re-upgrade only in isolated tests.

## 9. Final Match Transaction Design

### Selected solution: prevalidation plus Event savepoint

The caller owns the root transaction; EventSync owns only a nested savepoint;
repositories flush but never commit or roll back the root transaction.
Complete payload validation and resolution of every Event Team identity occur
before the first Player mutation. The savepoint then encloses every
Event-related Player/Assist upsert and the full Event snapshot replacement.
Any exception or explicit write failure within that boundary rolls back all
Event-related rows before the error reaches the caller.

```text
fetch provider Event response
validate the complete Event response and all Provider/Player/Assist shapes
resolve and validate all Team identities and Match membership without writes
preserve repeated Events; fingerprint equality is not a uniqueness decision

try:
    begin nested transaction / SAVEPOINT
        # First Event-related mutation happens only after SAVEPOINT exists.
        resolve Player and Assist identities
        perform any Event-related Player upserts
        replace Event snapshot
        flush
    release savepoint
except any Event-related failure:
    roll back SAVEPOINT, including all Event-related Player and Event writes
    propagate the failure after nested rollback
```

The EventSyncService owns this savepoint, not the root commit. A malformed
payload, Provider Team resolution failure, or Match-membership failure returns
before the savepoint and before Player writes. A database or Player write
failure inside the savepoint rolls back the complete Event-related write set.

`AsyncSession.begin_nested()` flushes all currently pending ORM state before
creating the SAVEPOINT. Therefore, before entry, no Event-related Player or
Event write may be pending. The intended final Match state may already be
pending in the root transaction; the pre-savepoint flush writes it only into
that still-uncommitted root transaction. Rolling back the nested savepoint
does not undo that parent work, so the final-match caller may record and
commit the retryable failure and intended terminal Match state without
committing partial Event-related writes. No unrelated pending changes may be
present unless the caller explicitly intends to commit them with that
failure.

### Caller ownership

| Caller | Lock/transaction behavior after design |
|---|---|
| Scheduled Event refresh | Existing `events` transaction advisory lock; caller owns root commit/rollback. EventSync owns a savepoint for Event-related writes. Caller rolls back on an unsuccessful sync; cache invalidation only after successful root commit. |
| Historical Event backfill API | Existing `events` lock and no-existing-snapshot precondition; route owns root commit/rollback. EventSync savepoint isolates Event-related writes; cache invalidation only after successful commit. |
| Final-match orchestration | `match_result` then `events` advisory locks; final Match update is root work. On Event failure the savepoint first rolls back, then scheduler writes retryable failure state and commits only intended root work. |
| Direct SyncService caller/test | Must provide a root transaction. EventSync releases/rolls back only its savepoint and never commits or rolls back the root transaction. |

Required real PostgreSQL integration tests (future acceptance criteria; not
run):

A. A late Team identity failure in a multi-Event response occurs before any
   Player write.
B. A Player upsert followed by Event repository/flush failure rolls back to
   the savepoint.
C. No partial Player or Event rows remain after savepoint rollback.
D. Final Match state and retryable failure status can still be committed by
   the caller after savepoint rollback.
E. Rolling back the root transaction after a successful Event savepoint still
   rolls back the entire operation, including Match/finalization changes.

## 10. Isolated Test Environment Design

### Current verified baseline

- `docker-compose.match-test.yml` binds PostgreSQL to loopback
  `127.0.0.1:55432`, database/user `fover_match_test`, and uses fixed project,
  network, and persistent volume names.
- `isolated_test_guard.py` checks `APP_ENV=test`, exact host/port/database/
  user, scheduler settings, and database-reported identity. Its primary test
  role is the database owner; the guard does not apply the restricted-role
  checks it applies to two other audit databases.
- The guard currently requires `DATABASE_URL` and rejects `TEST_DATABASE_URL`.
  Separately, `app/db/__init__.py` falls back to
  `postgresql://fover_user:...@localhost:5432/fover_db` if `DATABASE_URL` is
  absent. The future test path must not use that fallback.
- Phase 1 reports that the connected `fover_match_test` had no application
  tables. This review did not connect to a database, so its current schema
  remains NOT VERIFIED.
- The current primary test role's actual superuser and role flags are NOT
  VERIFIED here. The guard checks those flags for two other audit roles, not
  for its primary test role.

### Future safe setup

1. Generate an unpredictable run ID. Create a dedicated disposable PostgreSQL
   container and database for that run; use a unique Compose project,
   container identity, volume, network, database name, and run sentinel.
2. Do not run `docker-compose.match-test.yml` unchanged for per-run disposal:
   its top-level project, network name, and named volume are fixed. Generate
   an isolated Compose override/configuration that replaces those fixed names
   with run-scoped names, or use a separate disposable configuration with
   Compose-generated resource names. A `-p` project override alone is not
   sufficient while `volume.name` and `network.name` remain fixed. Use a
   unique loopback host port for concurrent runs, or no published database
   port when the test runner can use the isolated network.
3. Before importing application database modules or opening a connection,
   require an explicit dedicated variable such as
   `FOVER_EVENT_TEST_DATABASE_URL`. Never fall back to `DATABASE_URL`, the
   `.env` file, or the `fover_db` default. Since `app/db/__init__.py` currently
   consumes `DATABASE_URL` and has a `fover_db` default, the future bootstrap
   must either inject the already-verified dedicated URL into an isolated
   application configuration/session factory or remove that fallback for the
   test path. If it bridges the value into `DATABASE_URL` for application
   compatibility, it must first require and verify the dedicated test URL;
   the generic variable must never be its source of truth.
4. Run the test process with a sanitized environment allowlist. Do not load
   Production `.env` files or credentials; `app/core/config.py` currently
   configures `.env` loading, so the test bootstrap must disable that default
   or use a dedicated test-only settings source. Verify `APP_ENV=test`, parsed
   host, port, database, role, and driver before connecting; after connecting
   verify `current_database()`, `current_user`, server address/port/identity,
   role privilege flags, database owner, and the per-run sentinel. Reject any
   mismatch before schema or data operations. Provide only non-production
   placeholder values for required settings; mock Provider clients so this
   suite does not require API credentials or external calls.
5. Use separate database roles:
   - **Migration owner:** may create/modify schema and is available only to
     the controlled migration/bootstrap step. It must not be a cluster
     superuser and must not have unrelated `CREATEDB`/`CREATEROLE` privileges.
   - **Application/repair test role:** does not own the database, is not a
     superuser, has no unnecessary `CREATEDB`, `CREATEROLE`, replication, or
     bypass-RLS privileges, and receives only the table/sequence permissions
     required by its tests.
   Do not assume either role's current privileges without verifying them.
6. With the verified migration-owner URL, apply only the approved schema to
   that run's database. Verify the expected application tables, exact
   `alembic_version` head(s), and sentinel before running tests. Missing
   schema or an unexpected revision is a hard failure, not an empty/clean
   database result.
7. Prepare unique fixtures and run migrations/repair tests only against the
   verified isolated target. Use a pre-Team-FK revision/database for orphan
   fixtures; keep those fixtures separate from a schema where the FK forbids
   insertion. Run application and repair scenarios with the restricted role.
8. Verify rollback and test data cleanup; then destroy only the exact
   run-scoped container, volume, network, and database identified by the run
   ID. Never remove the existing persistent `fover_match_test` volume as
   disposable cleanup. Reverify target identity before cleanup.

The guard, database bootstrap, and Compose configuration need future changes
to implement these controls. No container, schema, or record was changed for
this design revision.

## 11. Test and Acceptance Criteria

Tests below are required before implementation can be considered verified.
They were not run for this design document.

### Event Sync

- Valid home and away Provider IDs resolve to the correct local Team IDs.
- Provider ID zero, negative, bool, malformed, missing, unresolved, and
  duplicate identity cases fail before snapshot replacement.
- All Team IDs in a multi-Event response are validated before any Player
  identity upsert.
- Event Team resolves to a local Team that is not a Match participant:
  reject; do not replace the snapshot.
- Repeated identical Provider Event payload entries are preserved as
  separate received Events. Fingerprint equality alone never rejects,
  deduplicates, or changes the response.
- Any genuine payload, Team identity, or participant validation failure
  leaves the pre-existing Event snapshot intact.
- A direct `EventRepository.replace_match_events` call with a nonparticipant
  canonical Team is rejected before deleting old rows.
- Repository never commits the root transaction and stores only canonical
  local IDs. Direct raw SQL/ORM writes that bypass the repository are not
  covered by this application-level guarantee.

### Classification and repair

- One record per each of the eight classifications; all class counts are
  mutually exclusive and sum exactly to all Event rows.
- Every overlapping-condition fixture is assigned according to the ordered
  precedence; no Event has zero or multiple labels.
- Missing Match, one NULL participant, both NULL participants, missing
  participant Team, NULL home/away `provider_id`, and non-API provider
  namespace cases produce the specified categories.
- Duplicate exact provider identity rows produce `AMBIGUOUS`, even if a DB
  unique constraint normally prevents them.
- Name mismatch produces `AMBIGUOUS`; both-empty, whitespace, or absent
  corroborating names produce `UNRESOLVED`; no name-only mapping occurs.
- A valid local Team outside the Match remains `MATCH_PARTICIPANT_MISMATCH`,
  even if its integer ID could also resemble a provider ID.
- NULL-safe mismatch SQL catches an Event outside the single known
  participant and all Events when both participant IDs are NULL.
- Report digest change between dry-run and execute aborts; stale IDs are never
  executed.
- Any one ineligible Event blocks all repair updates.
- Team identity mutation before lock is detected by reclassification; mutation
  after lock waits or fails; no stale mapping commits.
- Contending Event Sync/final-match locks cause repair to abort without any
  update; concurrent repair attempts serialize or one aborts.
- Inject failure on the Nth update and on each postcondition: all updates
  roll back. Verify exact row counts and before/after JSON manifest.
- Retry after successful repair is a no-op; ambiguous commit is read-only
  reconciled, never blindly retried.

### Migration and final-match transactions

- Migration fails with bounded diagnostics for orphan Team, missing Match,
  and nonparticipant Team cases including NULL participants.
- Valid one-known-side Event membership is accepted by the NULL-safe
  relational test; missing context remains ineligible for automatic repair.
- Correct FK/index definitions are verified; conflicting definitions fail
  before DDL; downgrade/re-upgrade changes only intended schema objects.
- Inject Player creation followed by an Event write/flush failure. After
  final-match failure status commits, no partial Player or Event rows remain,
  while the intended terminal Match state and retry record remain.
- Verify all five real PostgreSQL savepoint cases A-E in Section 9, including
  root rollback after a successful nested savepoint.
- Scheduler and historical backfill retain their existing root commit/
  rollback/cache ordering.

### Isolation acceptance

- Wrong host, port, DB, role, sentinel, Production-shaped DSN, missing
  application schema, or unexpected Alembic head all fail before operation.
- A missing dedicated test URL never falls back to `DATABASE_URL` or the
  application's `fover_db` default.
- Two concurrent test runs have distinct project/container, volume, network,
  database/sentinel, and (if published) loopback port identities.
- The migration owner can perform only the controlled schema setup; the
  application/repair role is neither database owner nor superuser and lacks
  unnecessary role/database privileges.
- Test logs and audit reports contain no credentials.
- All migration/repair tests demonstrate the connected target identity at
  start and end; no Production connection is attempted.

## 12. Minimal File Change List

No files are changed in this phase. For a future approved implementation, the
minimum expected scope is:

### Mandatory source/operations

- `app/services/event_sync_service.py` — positive-ID checks, all-Event
  Team/payload prevalidation, Match-before-Team locking, repeated-Event
  preservation, and savepoint around Player/Event writes.
- `app/repositories/event_repository.py` — defensive Match participant check
  under a Match row lock before snapshot deletion.
- `app/repositories/team_repository.py` — identity-row lock/revalidation
  support if needed by the two-pass sync flow.
- `ops/repair_match_event_team_ids.py` — full mutually exclusive
  classification, NULL-safe discovery, explicit all-eligible gate,
  fresh-plan/digest revalidation, target guard, sorted locking, and audit
  report.
- A new follow-up Alembic revision for NULL-safe integrity validation and
  exact schema verification. Treat `20261211_match_event_team_fk.py` as
  immutable; do not rewrite it.
- `app/db/__init__.py` and the test-only bootstrap/session configuration —
  remove the implicit `fover_db` fallback from the isolated test path and
  construct application sessions only from the already-verified dedicated
  test URL.
- `app/core/config.py` — prevent project `.env` loading in the isolated
  process; use only the explicit, sanitized test settings source.

### Mandatory tests / isolation setup

- `tests/test_event_team_identity.py` and/or
  `tests/test_event_service_freshness.py` — positive IDs, full-payload
  validation, repeated identical Event preservation, and repository
  participant guard.
- `tests/test_match_event_team_id_repair.py` — all categories, reconciliation,
  null-safe predicates, gate, digest, rollback, idempotency, report.
- `tests/test_match_event_team_id_repair_migration.py` — executable isolated
  migration scenarios, not only source-text assertions.
- `tests/test_final_match_sync_phase3.py` — savepoint rollback with preserved
  finalization state and no partial Player/Event writes.
- `tests/test_resource_lock.py` / `tests/test_events_lock_alignment.py` —
  canonical lock identity and contention behavior.
- `isolated_test_guard.py` and `docker-compose.match-test.yml`, plus the
  smallest required test-only bootstrap helper, to require a dedicated
  database URL, identify the database/role/schema revision, use per-run
  resources and sentinel, and avoid persistent shared volumes.

### Not required absent new evidence

- `app/services/event_service.py`, `app/services/final_match_sync_service.py`,
  `app/services/scheduler.py`, and `app/services/resource_lock.py` need no
  broad refactor. Their current root transaction and advisory lock behavior
  can be retained if EventSync owns only a nested savepoint.
- No Team, Player, Squad, League, Odds, API schema, or read-path refactor.
- No DB trigger unless the requirement is expanded to protect arbitrary
  direct SQL writers outside the repository boundary.

## 13. Risks and Trade-offs

- Strict name corroboration can leave correct provider-ID mappings
  unresolved when names changed or are localized. This is intentionally a
  false-negative bias; manual review is safer than a guessed update.
- Preserving repeated payload entries means genuine Provider duplicates can
  continue to produce repeated Event rows. Rejecting or deduplicating by
  fingerprint would risk false positives and remains prohibited until a
  reliable uniqueness signal is verified.
- Any ineligible row blocks the entire repair, which may delay safe rows but
  avoids silent partial acceptance and satisfies the no-partial policy.
- Row locks and multi-statement revalidation under `READ COMMITTED` can
  contend or deadlock under concurrent workloads. Sorted lock order, bounded
  waits, failure/rollback, and fresh reruns are required; never weaken
  consistency to improve throughput.
- A repository participant check plus Team FK protects application
  repository writes, not arbitrary SQL. A trigger would add database
  complexity and must be separately approved.
- A follow-up validation migration does not repair data. It should fail until
  data is valid and must be tested separately from repair.
- The isolated DB has no schema and historical Production counts are
  unresolved. Test results cannot be interpreted as Production evidence.
- If the old migration's deployment state is not established, changing it
  risks divergent Alembic histories. Preserve it until that decision is
  evidenced.
- A report file can fail to finalize after a successful database commit;
  report `COMMIT_UNKNOWN` and read-only reconciliation are mandatory.

## 14. Implementation Sequence

This is a proposed sequence only; no implementation is authorized by this
document.

1. Complete focused re-review of this revision and resolve the remaining
   Gate 3 Provider-evidence decision. Obtain separate explicit user
   authorization before any implementation.
2. Keep the existing migration immutable and independently establish target
   deployment/revision state before designing a follow-up revision.
3. Build and verify the unique per-run isolated database resources, role
   separation, dedicated URL flow, sentinel, schema, and Alembic head.
4. Add focused tests for Event validation and repeat-preservation, repository
   participant checks, all classification overlaps, and transaction rollback.
5. Implement Event Sync validation/order, row locks, repository safeguards,
   and caller-owned root/savepoint behavior.
6. Implement the all-Event classifier and dry-run report. Demonstrate exact
   classification reconciliation on isolated fixtures before enabling the
   isolated execute path.
7. Implement locked repair with fresh digest checks, the no-ineligible gate,
   exact updates, postconditions, rollback, and auditable before/after
   records.
8. Implement only the approved follow-up migration validation; test
   upgrade/fail-fast/downgrade/re-upgrade in the disposable database.
9. Run and record focused unit and isolated PostgreSQL results. Do not claim
   tests passed unless executed.
10. Stop before any Production action. Each Production stage in Section 15
    requires separate explicit written approval.

## 15. Explicit Approval Gates

Before any implementation, the user must approve:

1. **Classification policy:** approve the ordered precedence in Section 6.
   Any ineligible Event blocks the entire repair; there is no partial mode.
2. **Name corroboration:** approve trim, whitespace-collapse, and case-fold
   comparison only after exact `(provider, provider_id)` identity resolution.
   Names are never an independent lookup key; empty names are `UNRESOLVED`
   and conflicting names are `AMBIGUOUS`.
3. **Duplicate Events:** decision remains unresolved pending external or
   Provider-fixture evidence. Until then, preserve repeated Events and do not
   reject or deduplicate by fingerprint equality. This is not a request to
   approve a future duplicate policy.
4. **Repository boundary:** approve a Match-participant guard in
   `EventRepository` for repository-mediated writes. It does not protect
   arbitrary SQL/ORM bypasses; adding database enforcement requires separate
   scope approval.
5. **Transaction ownership:** caller owns the root transaction; EventSync
   owns only the savepoint; repositories never commit the root. The final
   Match state and retry failure are intentionally caller-owned.
6. **Migration versioning:** `20261211_match_event_team_fk` is immutable.
   Any new integrity validation uses a follow-up revision after target
   revision state is independently verified.
7. **Isolated test environment:** approve a future dedicated test URL,
   unique per-run Compose resources, sentinel/schema/head checks, and
   migration-owner/app-role separation. Never use the existing persistent
   test volume as disposable and never fall back to `DATABASE_URL` or the
   `fover_db` default.
8. **Production authorization:** this design authorizes no operation. Obtain
   separate explicit approval for each stage: (a) local code correction,
   (b) isolated test verification, (c) Production read-only inspection,
   (d) Production dry-run classification, (e) Production repair execution,
   (f) Production migration, and (g) Production deployment. Approval of this
   design does not approve any of those stages.

## 16. Design Revision Status

The revision incorporates design-level resolutions for exhaustive
classification precedence, exact-identity/name separation, repository
validation boundaries, savepoint ownership/order, migration immutability,
per-run test isolation, and separate Production approvals. This focused
consistency pass also clarified cross-namespace collision precedence,
repository-writer serialization, bounded migration diagnostics, and
non-production test settings. Their future implementation and isolated
acceptance tests have not been performed.

Gate 3 remains unresolved: no Provider contract or verified fixture establishes
that identical Event fingerprints are invalid duplicates or supplies a
stable unique Event identity. The interim design preserves repeated payload
entries and forbids automatic rejection/deduplication based solely on a
fingerprint. The deployment state of the existing migration, actual database
role privileges, and current isolated database schema also remain
unverified. No approval or implementation authorization is claimed.

## 17. Revision History

| Date | Reference | Gates revised | Changes and remaining gaps |
|---|---|---|---|
| 2026-12-18 | `docs/PHASE_2_APPROVAL_GATE_REVIEW_REPORT.md` — verdict `NOT READY FOR APPROVAL` | 1–8 | Added exhaustive classification precedence; specified exact provider-key-only name corroboration; replaced fingerprint rejection with an evidence-based interim policy preserving repeated Events; clarified repository boundary and row-lock order; specified caller-owned root transaction and EventSync savepoint flush/rollback behavior; made the existing committed migration immutable and designed follow-up preflight; specified per-run unique Compose resources, dedicated URL, role separation, sentinels, and schema/head checks; enumerated separate Production approvals. Gate 3 requires external/provider-fixture evidence; deployment state, role privileges, and populated isolated schema remain unverified. |
| 2026-12-19 | Focused design consistency review | 1, 4, 6, 8 | Made cross-namespace collision precedence explicit, required the existing Event advisory lock for repository-mediated concurrent replacements, bounded migration diagnostics with separate counts/examples and revision-state verification, and specified non-production placeholder settings with mocked Providers. No source or test changes; no database or migration operations. |

DESIGN REVISION COMPLETE — PENDING FOCUSED RE-REVIEW
