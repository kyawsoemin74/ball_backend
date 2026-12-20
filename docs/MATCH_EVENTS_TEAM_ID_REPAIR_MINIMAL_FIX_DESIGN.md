# Match Event Team ID Historical Repair — Minimal Fix Design

**Audit date:** 2026-12-16
**Scope:** Historical `match_events.team_id` repair design only
**Implementation:** Not authorized

## 1. Executive Summary

The historical repair should reuse the existing
`ops/repair_match_event_team_ids.py` mapping and execution model. It must
perform a fresh read-only dry run, classify every candidate Event, require
zero ambiguous or unresolved rows, lock Match and Event rows in one
transaction, update only exact Event primary-key/original-Team-ID pairs, verify
row counts and postconditions, and commit only if every validation passes.

No data should be changed before a fresh dry-run report is reviewed.

The existing migration `20261211_match_event_team_fk.py` must remain
unchanged and should be rerun only after the repair leaves zero orphan and
match-participant mismatch rows.

## 2. Verified Root Cause

The current source and Git history confirm that the legacy Event
synchronization/repository path directly persisted provider
`event.team.id` values into `match_events.team_id`.

Commit `2ad58644a2dd3c4624ad60e70e0292eefaae3c61` created the repository
assignment:

```text
team_id=event.get("team", {}).get("id")
```

Commit `48dbc748ce2542b3cf070f529bccbb4f7f9e0b5f` later added:

- Team Master lookup;
- Match participant validation;
- canonical `normalized_event["team"]["id"]`;
- `canonical_team_id`;
- repository persistence through `team_id=event["canonical_team_id"]`.

Therefore the historical mismatch is a legacy write-path identity error.

## 3. Existing Architecture and Mapping Flow

The existing canonical flow is:

```text
API-Football event.team.id
  -> TeamRepository.find_by_provider_identity("api-football", provider_id)
  -> Team.team_id
  -> Match participant validation
  -> canonical_team_id
  -> MatchEvent.team_id
```

Authoritative locations:

- Provider team extraction:
  `app/services/event_sync_service.py:198`
- Provider identity lookup:
  `app/services/event_sync_service.py:199-203`
- Local team ID:
  `Team.team_id`
- Match participant validation:
  `app/services/event_sync_service.py:212-223`
- Canonical normalized Event:
  `app/services/event_sync_service.py:229-233`
- Persistence:
  `app/repositories/event_repository.py:20-38`
- Team provider identity model:
  `app/models/team.py:14-16`
- Team lookup:
  `app/repositories/team_repository.py:91-112`

The existing repair tool already implements the deterministic mapping pattern:

- `ops/repair_match_event_team_ids.py`

Its candidate SQL joins:

- `match_events`;
- `matches`;
- home-side `teams`;
- away-side `teams`;
- current Team existence.

It resolves the provider ID through:

```text
home_team.provider_id
away_team.provider_id
```

It never uses Team name as the primary key.

## 4. Historical Data Classification

### ALREADY_VALID

A record is already valid only when:

- `match_events.team_id` exists in `teams.team_id`;
- `match_events.team_id` equals either `matches.home_team_id` or
  `matches.away_team_id`.

It is excluded from the update set.

### SAFE_TO_REPAIR

A record is safe only when all are true:

1. `match_events.team_id` is not a valid local Team ID or does not belong to
   the Match;
2. current Team ID matches exactly one Match participant provider ID;
3. the resolved Team row exists;
4. resolved Team ID equals either the Match home or away local Team ID;
5. Event Team name agrees with the resolved Team name;
6. provider ID comparison uses textually exact provider ID values;
7. no ambiguity exists.

This is the existing script's eligible classification.

### UNRESOLVED

The record remains untouched if:

- neither Match participant provider ID matches;
- no Match-side local Team row exists;
- no Team name corroboration exists;
- provider ID data is missing.

### AMBIGUOUS

The record remains untouched if:

- the current ID matches both home and away provider IDs;
- resolution sides conflict;
- more than one local Team could match;
- unique provider identity lookup is ambiguous.

### MATCH_PARTICIPANT_MISMATCH

The record remains untouched if:

- an otherwise valid local Team is resolved;
- the local Team is not one of the Match home/away local Team IDs.

### ALREADY_VALID

The record remains untouched even if the provider ID is not equal to the local
Team ID.

## 5. Deterministic Repair Mapping Strategy

The authority source is:

```text
matches.home_team_id
matches.away_team_id
teams.provider_id
teams.team_id
match_events.team_name
```

For each candidate record:

```text
current_team_id == home_team.provider_id
AND not equal to away_team.provider_id
```

resolve to `matches.home_team_id`.

```text
current_team_id == away_team.provider_id
AND not equal to home_team.provider_id
```

resolve to `matches.away_team_id`.

All other cases are unresolved or ambiguous.

Team name is a corroborating check only. It is never the primary key:

- provider ID match determines resolution;
- team name mismatch marks the row ineligible;
- name-only matching is never allowed.

## 6. Fresh Dry-Run Design

Before execution, run the existing inspection logic from:

```text
ops/repair_match_event_team_ids.py
```

The dry run shall calculate from the live database at execution time:

- total Event rows;
- invalid candidate rows;
- distinct candidate Provider IDs;
- affected Match count;
- eligible row count;
- unresolved row count;
- ambiguous row count;
- participant mismatch count;
- already-valid count;
- old-to-new mapping;
- exact candidate Event primary keys.

The report must remain machine-readable JSON and include all eligibility
reason data.

The dry-run must stop if:

- eligible count is zero;
- unresolved or ambiguous rows exist;
- participant mismatch rows exist;
- Team name corroboration fails;
- candidate count changes after report generation;
- the database is not the explicitly confirmed target.

The approved historical repair should proceed only if every candidate is
ELIGIBLE.

## 7. Transaction and Rollback Strategy

The repair should reuse the existing transaction design in
`ops/repair_match_event_team_ids.py`.

Inside one PostgreSQL transaction:

1. acquire per-Match advisory locks;
2. lock affected Match rows;
3. lock exact candidate Event primary keys;
4. re-read each Event;
5. verify that `match_id` and `team_id` still equal the dry-run values;
6. update only the exact Event primary key and original Team ID;
7. re-check invalid and mismatch counts;
8. re-check total Event row count;
9. commit only if all checks pass.

No broad update should be used.

Any mismatch triggers rollback.

Event Sync remains protected by the existing `fover:sync:events:<match_id>`
advisory-lock namespace. The repair must not run concurrently with Event
replacement.

## 8. Idempotency

Idempotency is provided by:

- exact Event primary key;
- original Team ID predicates;
- already-correct row detection;
- post-update invalid-count verification;
- event-row count verification.

If rerun after a successful repair:

- candidate count should be zero;
- no row should be updated;
- the tool should report already-repaired or no-candidate state.

## 9. Production Safety Guarantees

The repair will guarantee:

- no Event row deletion;
- no unrelated column updates;
- no unresolved row updates;
- no ambiguous row updates;
- no mismatch row updates;
- no already-valid row update;
- no partial commit;
- no Event count change;
- no Team or Match record change;
- no migration execution inside the repair script.

The migration remains separate.

## 10. Migration Execution Sequence

Required order:

1. take and verify backup;
2. run fresh dry-run report;
3. require every candidate eligible;
4. stop Event writes for affected Matches;
5. execute repair transaction;
6. validate zero orphan and mismatch rows;
7. run isolated migration upgrade;
8. verify FK and index;
9. resume Event sync only after validation.

Do not remove the migration pre-check.

The migration in
`alembic/versions/20261211_match_event_team_fk.py` should remain unchanged:

- orphan count pre-check;
- Match participant mismatch pre-check;
- add index;
- add foreign key `ON DELETE RESTRICT`.

## 11. Testing Strategy

Existing tests cover:

- home/away mapping;
- missing Team;
- Match mismatch;
- canonical-only repository persistence;
- migration FK/index behavior;
- repair count mismatch.

Additional future tests should cover:

- `210`-record fresh candidate report;
- 195 vs 210 discrepancy explanation;
- all candidate classifications;
- no unresolved/ambiguous/mismatch rows;
- exact old-to-new mapping;
- primary-key plus match-side update predicates;
- unexpected row disappearance;
- unexpected Team ID change;
- update-count mismatch;
- transaction rollback;
- event count unchanged;
- post-repair orphan/mismatch zero;
- rerun no-op/idempotency;
- concurrent Event Sync lock;
- Team name mismatch rejection;
- already-valid row exclusion.

## 12. Risks and Unresolved Questions

### Verified risks

- provider IDs differ from local Team IDs;
- repair count can change between dry run and execution;
- Match or Event rows can change concurrently;
- ambiguous provider IDs can exist;
- Team names are weak corroboration only;
- migration cannot pass until orphan/mismatch counts are zero.

### Unresolved 195 vs 210 discrepancy

The existing repair report and prior audit evidence do not establish which
candidate count is current. One source reports 195 orphan references, later
evidence reports 210. This design therefore requires a fresh Production
dry-run count as the sole execution authority.

No historical count may be assumed for confirmation arguments.

## 13. Final Recommendation

Use the existing `ops/repair_match_event_team_ids.py` approach, with no
redesign, and require a fresh dry-run report before execution.

The repair should be separate from the Alembic migration:

- repair first;
- validate zero invalid rows;
- then run `20261211_match_event_team_fk`.

Do not weaken migration checks.

Do not execute from Team names alone.

Do not commit a partial transaction.

## 14. Explicit Scope

This design excludes:

- source code implementation;
- migration changes;
- database writes;
- team creation or merge;
- event deletion;
- historical backfill policy changes;
- provider ID extraction redesign;
- cache changes;
- scheduler changes;
- UI changes;
- automatic execution.
