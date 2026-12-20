# Match Event Team ID Mapping Root Cause Audit

**Audit date:** 2026-12-16
**Mode:** Read-only source, Git, and database-state audit
**Verdict:** **CONFIRMED ROOT CAUSE**

## 1. Executive Summary

The root cause is confirmed:

The historical Event synchronization implementation persisted
`event["team"]["id"]`, the API-Football Provider Team ID, directly into
`match_events.team_id`. It did not resolve that provider identity to
`teams.team_id`, the Fover local Team ID, before persistence.

The current implementation has corrected this write path. It now:

1. extracts the Provider Team ID;
2. calls `TeamRepository.find_by_provider_identity(...)`;
3. obtains `Team.team_id`;
4. validates that the local Team is a Match participant;
5. passes `canonical_team_id` to `EventRepository`;
6. persists `canonical_team_id` to `match_events.team_id`.

The Production orphan rows are legacy records written by the earlier
provider-ID-direct implementation. They remained after the canonical identity
path was introduced and were repaired separately on 2026-12-11.

## 2. Verified Production Evidence

The prior verified production evidence is consistent with provider-ID legacy
rows:

| Match | Team name | Stored team_id | Local Team ID |
|---|---|---:|---:|
| 1311 | Ukraine | 772 | 104 |
| 1311 | Georgia | 1104 | 95 |
| 1312 | Belgium | 1 | 102 |
| 1312 | France | 2 | 106 |

The repaired snapshot evidence also reported:

- 210 orphan Event records;
- 28 distinct missing IDs;
- 14 affected matches;
- all were finalized `FT` matches;
- historical provider IDs and local IDs differed.

The local read-only database recheck confirmed the current Team mappings:

| Local team_id | Name | Provider | provider_id |
|---:|---|---|---:|
| 95 | Georgia | api-football | 1104 |
| 102 | Belgium | api-football | 1 |
| 104 | Ukraine | api-football | 772 |
| 106 | France | api-football | 2 |

Read-only current local database state also showed:

- `match_events.team_id` orphan references: 0;
- Match-side mismatches: 0;
- examples for local Matches 1311 and 1312 now use local Team IDs.

These local values corroborate the repaired mappings. They do not prove the
exact historical row timestamps because production was not accessed directly
in this audit.

## 3. Actual Event Sync Execution Flow

| Evidence | Exact location |
|---|---|
| Provider `/fixtures/events` extraction | `app/providers/event_provider.py:12-13` |
| Event facade delegates to sync service | `app/services/football.py:269-272` |
| Event provider team ID extraction | `app/services/event_sync_service.py:198` |
| Provider Team lookup | `app/services/event_sync_service.py:199-203` |
| Canonical local Team ID assignment | `app/services/event_sync_service.py:211-233` |
| Match participant validation | `app/services/event_sync_service.py:212-223` |
| Repository canonical-ID validation | `app/repositories/event_repository.py:20-28` |
| Repository persists canonical Team ID | `app/repositories/event_repository.py:35-38` |
| Local Team provider identity key | `app/models/team.py:14-16` |
| Provider identity lookup | `app/repositories/team_repository.py:91-112` |

The active provider/sync chain is:

```text
_refresh_events_job
  -> football_service.sync_match_events
  -> EventService.sync_match_events
  -> EventSyncService.refresh_match_events
  -> EventProvider.get_match_events("/fixtures/events")
  -> provider team.id
  -> TeamRepository.find_by_provider_identity
  -> Team.team_id
  -> Match participant validation
  -> canonical normalized Event
  -> EventRepository.replace_match_events
  -> match_events.team_id
```

Relevant current locations:

- Scheduler entry: `app/services/scheduler.py:2040`
- Service facade: `app/services/football.py:269-272`
- Event orchestration: `app/services/event_service.py:101-114`
- Provider fetch: `app/providers/event_provider.py:12-13`
- Canonical resolution: `app/services/event_sync_service.py:197-233`
- Persistence validation: `app/repositories/event_repository.py:20-38`

## 4. Provider Team ID Extraction

The provider Team ID is extracted at:

```text
app/services/event_sync_service.py:198
provider_team_id = event["team"]["id"]
```

The Provider is:

- `app/providers/event_provider.py:12-13`
- endpoint: `/fixtures/events`
- fixture parameter: provider fixture ID.

The provider payload remains `event.team.id` as a provider identity. It is
not stored directly after the canonical fix.

## 5. Existing Provider-to-Local Mapping

The local Team model stores both identities:

- `teams.team_id`: local Fover primary key;
- `teams.provider`: provider name;
- `teams.provider_id`: provider Team ID.

Relevant locations:

- `app/models/team.py:14-16`
- `app/repositories/team_repository.py:91-112`

The lookup is:

```text
Team.provider == "api-football"
Team.provider_id == str(provider_team_id)
```

If no row exists, it returns `None`.

If multiple rows match, it raises
`AmbiguousProviderIdentityError`.

Team synchronization provides a higher-level service wrapper:

- `app/services/team_sync_service.py:91-180`

The Event path reuses `TeamRepository` directly for individual event Teams:

- `app/services/event_sync_service.py:199-203`

## 6. Current Canonical Resolution

At `app/services/event_sync_service.py:211-233`:

1. resolve the Team;
2. fail if unresolved;
3. get `team.team_id`;
4. verify it equals `matches.home_team_id` or `matches.away_team_id`;
5. replace `normalized_event["team"]["id"]` with the local ID;
6. set `normalized_event["canonical_team_id"]`;
7. pass the normalized event to the repository.

At `app/repositories/event_repository.py:20-38`:

- validate `canonical_team_id`;
- delete existing snapshot;
- persist `team_id=event["canonical_team_id"]`.

Therefore the current implementation does not persist the Provider Team ID.

## 7. Comparison With Other Sync Modules

### Fixture sync

Fixture sync resolves provider-side team IDs into local Match fields:

- provider team extraction: `app/services/fixture_sync_service.py:258-259`
- resolved Match assignment: `app/services/fixture_sync_service.py:623-628`

### Lineup sync

Lineup sync resolves each provider team ID before projection:

- provider team extraction: `app/services/lineup_sync_service.py:252`
- Team lookup: `app/services/lineup_sync_service.py:253`
- local Team validation: `app/services/lineup_sync_service.py:262-287`

### Statistics sync

Statistics analytics resolves provider Team IDs:

- `app/services/analytics_projection_service.py:211-224`
- stores local `team_id` and provider `provider_team_id` separately.

### H2H/analytics

H2H and other analytics also use
`TeamRepository.find_by_provider_identity` and preserve provider identities
alongside local team IDs.

### Event sync difference

Before canonical correction, Event sync was the exception:

- it used provider `event.team.id` directly;
- it did not resolve through Team Master;
- it did not validate Match-side membership;
- it did not add a canonical team field;
- the repository persisted provider ID directly.

The other modules resolve through Team Master or have local Team fields
already derived through fixture sync.

## 8. Historical Git Evidence

| Commit | Date | Evidence |
|---|---|---|
| `2ad58644a2dd3c4624ad60e70e0292eefaae3c61` | 2026-07-15 | Added the original Event sync/repository path. The repository diff persisted `team_id=event.get("team", {}).get("id")`. |
| `48dbc748ce2542b3cf070f529bccbb4f7f9e0b5f` | 2026-10-07 | Added provider-to-local resolution, Match participant validation, and canonical `team_id=event["canonical_team_id"]` persistence. |
| `690a3d4e856ff9c4b5bfe4c60fabd465fe51194f` | 2026-12-14 | Tracks the later migration chain and PT-L1 snapshot, not a Team-ID repair change. |

The first direct Event snapshot implementation is in commit:

```text
2ad58644a2dd3c4624ad60e70e0292eefaae3c61
match_detail update,team_profile
Date: 2026-07-15
```

Its repository diff added:

```python
team_id=event.get("team", {}).get("id")
```

The later canonical correction is commit:

```text
48dbc748ce2542b3cf070f529bccbb4f7f9e0b5f
event_update_10
Date: 2026-10-07
```

That commit changed the sync service and repository to:

- resolve provider Team identity;
- validate Match membership;
- set `canonical_team_id`;
- persist `team_id=event["canonical_team_id"]`.

The historical evidence is therefore:

- legacy direct assignment existed;
- it remained until the canonical fix;
- canonical behavior is introduced and tested later;
- rows created before the fix were not automatically corrected.

## 9. Historical Repair Evidence

The production repair report documents:

- 979 Event rows;
- 463 invalid Team references;
- 49 distinct invalid IDs;
- 463 eligible mappings;
- 33 affected matches;
- 233 home-side mappings;
- 230 away-side mappings;
- 463 Team name matches;
- migration `20261211_match_event_team_fk`;
- foreign key `match_events.team_id -> teams.team_id`;
- no unresolved or ambiguous rows in the tested mapping set.

The repair tool uses Match-side provider Team IDs and Team names only as
corroboration:

- `ops/repair_match_event_team_ids.py:69-75`
- it rejects ambiguous/unresolved/name-mismatch rows;
- it updates only exact Event primary-key/old-Team-ID predicates.

This evidence is consistent with provider IDs being copied into Event rows
before canonical Team resolution was implemented.

## 10. Failure Behavior

Current behavior if provider Team cannot resolve:

- log `TEAM_IDENTITY_MISSING`;
- return `success=False`;
- do not call repository replacement.

Current behavior if canonical Team is not a Match participant:

- log `EVENT_TEAM_IDENTITY_MISMATCH`;
- return `success=False`;
- do not call repository replacement.

Repository behavior:

- validates `canonical_team_id` before deleting the snapshot;
- raises if the canonical ID is missing/invalid;
- only after validation deletes the old snapshot and inserts new canonical
  rows.

The current code is fail-fast and all-or-nothing for the snapshot.

## 11. Match-Side Validation

The current service loads:

- `matches.home_team_id`;
- `matches.away_team_id`.

It resolves provider Team ID through Team Master first, then verifies the
canonical local Team ID is in those two participant IDs.

Team names are not the identity authority. They are used only for
non-canonical corroboration in historical repair.

## 12. Local Deployment / Historical Data Explanation

Evidence supports the likely explanation:

- local Event sync before the canonical fix persisted provider IDs;
- current Event sync after the canonical fix persists local IDs;
- isolated/local tests added after the fix verify canonical behavior;
- no source evidence proves every historical environment ran old code.
- the production repair report demonstrates legacy rows existed.

This explains why local tests can pass: they test the new canonical path and
do not automatically discover pre-fix Production rows.

The root-cause report is not relying only on names or test failures. It has
both Git history and explicit historical repair evidence.

## 13. Potential Data Integrity Risks

- provider and local IDs remain different identity namespaces;
- any old snapshot still stores provider IDs;
- the `match_events.team_id` FK fails on such rows;
- migration can refuse orphan or mismatch rows;
- read APIs can display wrong Team associations;
- replacement sync may remove bad rows only after canonical resolution;
- team merge/provider reassignment could require repair review.

The migration in `20261211_match_event_team_fk.py` explicitly refuses:

- orphan Team references;
- Event Team IDs outside both Match participant IDs.

## 14. Recommended Minimal Fix Direction

No fix is implemented in this audit.

Recommended safe direction:

1. Preserve current canonical EventSync behavior.
2. Preserve the all-or-nothing snapshot replacement behavior.
3. Continue using `TeamRepository.find_by_provider_identity`.
4. Continue validating canonical Team IDs against Match participants.
5. Preserve Team FK and repair/migration safeguards.
6. Keep historical repair separate from canonical live sync.
7. Do not infer provider IDs from Team names.

No new resolver architecture is required.

## 15. Required Regression Tests

Relevant existing tests already cover canonical behavior:

- `tests/test_event_team_identity.py`
- `tests/test_match_event_team_id_repair.py`
- `tests/test_match_event_team_id_repair_migration.py`
- `tests/test_events_lock_alignment.py`

Required future audit acceptance:

- current canonical mapping success;
- missing Team resolution failure;
- Match participant mismatch failure;
- repository rejects missing canonical Team ID;
- retry and repeated snapshot behavior;
- historical repair classification;
- FK and RESTRICT behavior;
- no provider-ID persistence.

## 16. Unresolved Questions

1. Exact historical date range of legacy provider-ID persistence is not
   established beyond Git chronology.
2. No historical Production backup was inspected directly in this read-only
   audit.
3. The exact set of affected Match/Team IDs outside repaired reports is
   unknown.
4. The reason specific legacy sync calls used provider IDs cannot be proven
   beyond the original repository implementation and commit diff.
5. Whether all historical rows were repaired in Production is established by
   the repair report, but independent live Production access was not used here.

## Root Cause Verdict

**CONFIRMED ROOT CAUSE**

The confirmed root cause is:

> The legacy Event synchronization/repository path persisted
> `event["team"]["id"]` directly into `match_events.team_id`. It existed before
> the later canonical Team-ID resolution was introduced. The later migration
> repair exposed legacy provider IDs; current EventSync and Repository code
> now resolve and persist canonical local Team IDs instead.
