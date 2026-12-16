# Match Events Team ID Root Cause Investigation

**Audit date:** 2026-12-11
**Audit mode:** Read-only forensic database and source audit
**Scope:** `match_events.team_id` invalid references

## 1. Executive Summary

Independent live-database verification reproduced the previous figures exactly:

- Total `match_events` rows: 979
- Invalid event Team ID rows: 463
- Distinct invalid Team IDs: 49
- Affected matches: 33
- Invalid rows created before 2026-10-07: 463
- Invalid rows created on or after 2026-10-07: 0

**Final Verdict: ROOT CAUSE CONFIRMED**

The 463 invalid rows are not random deleted IDs. Each of the 463 `team_id` values can be resolved uniquely as the API-Football provider Team ID of the corresponding match's home or away Team. The event `team_name` value matches the resolved local Team name in all 463 rows.

The historical root cause is confirmed as a provider-ID/local-ID persistence mistake:

- Before 2026-10-07, event synchronization persisted `event["team"]["id"]` directly into `match_events.team_id`.
- API-Football event payload `team.id` is a provider Team ID.
- `match_events.team_id` was intended to contain a local `teams.team_id`.
- Commit `48dbc74` on 2026-10-07 introduced provider-to-local resolution and canonical local persistence.
- No invalid event row has a creation timestamp after the canonical fix.

## 2. Invalid ID Inventory

For every invalid event row, the invalid numeric value is a provider Team ID for that row's match side.

There are 49 distinct provider-ID values:

| Invalid `team_id` | Events | Matches | Resolved local `team_id` | Resolved Team |
|---:|---:|---:|---:|---|
| 1 | 8 | 1312 | 102 | Belgium |
| 2 | 5 | 1312 | 106 | France |
| 3 | 16 | 1319,1346 | 122 | Croatia |
| 5 | 1 | 1366 | 97 | Sweden |
| 9 | 9 | 1319 | 120 | Spain |
| 10 | 20 | 1320,1346 | 119 | England |
| 14 | 8 | 1329 | 77 | Serbia |
| 15 | 7 | 1325 | 128 | Switzerland |
| 18 | 21 | 1323,1347 | 111 | Iceland |
| 21 | 7 | 1328 | 84 | Denmark |
| 25 | 7 | 1329 | 90 | Germany |
| 27 | 23 | 1328,1356 | 79 | Portugal |
| 767 | 9 | 1330 | 80 | Wales |
| 769 | 7 | 1314 | 103 | Hungary |
| 770 | 8 | 1320 | 121 | Czechia |
| 771 | 8 | 1314 | 96 | Northern Ireland |
| 772 | 10 | 1311,1365 | 104 | Ukraine |
| 773 | 9 | 1321 | 123 | Slovakia |
| 774 | 1 | 1366 | 98 | Romania |
| 775 | 8 | 1331 | 81 | Austria |
| 776 | 9 | 1331 | 88 | Rep. Of Ireland |
| 778 | 9 | 1326 | 125 | Albania |
| 1090 | 12 | 1330,1356 | 83 | Norway |
| 1091 | 8 | 1322 | 109 | Slovenia |
| 1092 | 16 | 1336,1361 | 94 | Latvia |
| 1093 | 3 | 1332 | 130 | Gibraltar |
| 1094 | 7 | 1337 | 93 | Armenia |
| 1095 | 8 | 1321 | 114 | Kazakhstan |
| 1096 | 7 | 1327 | 129 | Azerbaijan |
| 1098 | 7 | 1318 | 113 | Faroe Islands |
| 1099 | 7 | 1317 | 118 | Finland |
| 1100 | 19 | 1317,1348 | 126 | Belarus |
| 1101 | 13 | 1324,1349 | 112 | Estonia |
| 1102 | 17 | 1323,1349 | 116 | Luxembourg |
| 1103 | 16 | 1324,1347 | 115 | Bulgaria |
| 1104 | 7 | 1311,1364 | 95 | Georgia |
| 1105 | 7 | 1322 | 127 | FYR Macedonia |
| 1106 | 15 | 1337,1361 | 108 | Cyprus |
| 1107 | 8 | 1327 | 85 | Liechtenstein |
| 1108 | 8 | 1325 | 110 | Scotland |
| 1109 | 8 | 1336 | 107 | Montenegro |
| 1111 | 5 | 1333 | 87 | Kosovo |
| 1112 | 9 | 1332 | 92 | Malta |
| 1114 | 6 | 1318 | 124 | Moldova |
| 1115 | 16 | 1326,1348 | 117 | San Marino |
| 1116 | 5 | 1333 | 82 | Israel |
| 1117 | 9 | 1334 | 78 | Greece |
| 1118 | 8 | 1334 | 89 | Netherlands |
| 14441 | 2 | 1831 | 151 | Yarud Mariupol |

**Evidence source:** Live read-only PostgreSQL joins:

```sql
WITH invalid AS (
    SELECT
        e.team_id,
        e.match_id,
        m.home_team_id,
        m.away_team_id
    FROM match_events e
    JOIN matches m ON m.local_match_id = e.match_id
    LEFT JOIN teams t ON t.team_id = e.team_id
    WHERE t.team_id IS NULL
       OR (e.team_id <> m.home_team_id AND e.team_id <> m.away_team_id)
)
SELECT
    i.team_id,
    count(*) AS events,
    count(DISTINCT i.match_id) AS matches,
    string_agg(DISTINCT i.match_id::text, ',' ORDER BY i.match_id::text) AS affected_matches
FROM invalid i
GROUP BY i.team_id
ORDER BY i.team_id;
```

**Resolution proof:** The invalid value equals `teams.provider_id` for the corresponding match's home or away Team. The 49-row table above is the result of resolving each provider ID through the live `teams` table.

**Confidence:** HIGH

## 3. Match-Level Evidence

The 463 invalid event rows span 33 matches.

| Match ID | Provider fixture ID | Invalid event rows | Invalid Team IDs |
|---:|---:|---:|---|
| 1311 | 1528902 | 15 | 1104, 772 |
| 1312 | 1528904 | 13 | 1, 2 |
| 1314 | 1528906 | 15 | 769, 771 |
| 1317 | 1528912 | 14 | 1099, 1100 |
| 1318 | 1528914 | 13 | 1098, 1114 |
| 1319 | 1528909 | 19 | 3, 9 |
| 1320 | 1528910 | 16 | 10, 770 |
| 1321 | 1528913 | 17 | 1095, 773 |
| 1322 | 1545661 | 15 | 1091, 1105 |
| 1323 | 1545606 | 16 | 1102, 18 |
| 1324 | 1528915 | 12 | 1101, 1103 |
| 1325 | 1545651 | 15 | 1108, 15 |
| 1326 | 1528911 | 15 | 1115, 778 |
| 1327 | 1528916 | 15 | 1096, 1107 |
| 1328 | 1528919 | 18 | 21, 27 |
| 1329 | 1528917 | 15 | 14, 25 |
| 1330 | 1528920 | 17 | 1090, 767 |
| 1331 | 1528921 | 17 | 775, 776 |
| 1332 | 1545607 | 12 | 1093, 1112 |
| 1333 | 1528922 | 10 | 1111, 1116 |
| 1334 | 1528918 | 17 | 1117, 1118 |
| 1336 | 1545608 | 15 | 1092, 1109 |
| 1337 | 1528930 | 16 | 1094, 1106 |
| 1346 | 1528933 | 18 | 10, 3 |
| 1347 | 1528935 | 20 | 1103, 18 |
| 1348 | 1528934 | 22 | 1100, 1115 |
| 1349 | 1545609 | 19 | 1101, 1102 |
| 1356 | 1528941 | 16 | 1090, 27 |
| 1361 | 1545611 | 15 | 1092, 1106 |
| 1364 | 1528947 | 1 | 1104 |
| 1365 | 1528946 | 1 | 772 |
| 1366 | 1528949 | 2 | 5, 774 |
| 1831 | 1581922 | 2 | 14441 |

Every invalid event row is assigned to exactly one of:

- The home-side provider Team ID: 233 rows
- The away-side provider Team ID: 230 rows

### Side and name verification

The full set was checked using both provider-ID matching and Team names:

```sql
WITH invalid AS (
    SELECT
        e.*,
        m.home_team_id,
        m.away_team_id
    FROM match_events e
    JOIN matches m ON m.local_match_id = e.match_id
    LEFT JOIN teams t ON t.team_id = e.team_id
    WHERE t.team_id IS NULL
       OR (e.team_id <> m.home_team_id AND e.team_id <> m.away_team_id)
),
classified AS (
    SELECT
        i.*,
        CASE
            WHEN i.team_id::text = ht.provider_id THEN ht.team_id
            WHEN i.team_id::text = at.provider_id THEN at.team_id
        END AS resolved_team_id,
        CASE
            WHEN i.team_id::text = ht.provider_id THEN ht.name
            WHEN i.team_id::text = at.provider_id THEN at.name
        END AS resolved_team_name
    FROM invalid i
    LEFT JOIN teams ht ON ht.team_id = i.home_team_id
    LEFT JOIN teams at ON at.team_id = i.away_team_id
)
SELECT
    count(*) AS invalid_events,
    count(*) FILTER (WHERE resolved_team_id IS NOT NULL) AS resolved,
    count(*) FILTER (WHERE resolved_team_id IS NULL) AS unresolved,
    count(*) FILTER (
        WHERE team_name IS NOT NULL
          AND lower(btrim(team_name)) = lower(btrim(resolved_team_name))
    ) AS name_matches,
    count(*) FILTER (
        WHERE team_name IS NOT NULL
          AND lower(btrim(team_name)) <> lower(btrim(resolved_team_name))
    ) AS name_mismatches
FROM classified;
```

Actual result:

- Invalid events: 463
- Provider-side resolved: 463
- Unresolved: 0
- Event Team name matches: 463
- Event Team name mismatches: 0

Therefore all 463 rows are confidently identifiable to a local Team ID.

**Confidence:** HIGH

To reproduce individual event-level evidence, the following read-only query lists every affected event:

```sql
WITH invalid AS (
    SELECT
        e.*,
        m.provider_fixture_id,
        m.home_team_id,
        m.away_team_id
    FROM match_events e
    JOIN matches m ON m.local_match_id = e.match_id
    LEFT JOIN teams t ON t.team_id = e.team_id
    WHERE t.team_id IS NULL
       OR (e.team_id <> m.home_team_id AND e.team_id <> m.away_team_id)
)
SELECT
    i.id,
    i.match_id,
    i.provider_fixture_id,
    i.team_id AS invalid_team_id,
    i.team_name,
    i.type,
    i.detail,
    i.comments,
    i.time_elapsed,
    i.time_extra,
    i.created_at,
    i.updated_at,
    i.home_team_id,
    i.away_team_id,
    ht.provider_id AS home_provider_id,
    at.provider_id AS away_provider_id,
    CASE
        WHEN i.team_id::text = ht.provider_id THEN ht.team_id
        WHEN i.team_id::text = at.provider_id THEN at.team_id
    END AS resolved_local_team_id,
    CASE
        WHEN i.team_id::text = ht.provider_id THEN ht.name
        WHEN i.team_id::text = at.provider_id THEN at.name
    END AS resolved_team_name
FROM invalid i
LEFT JOIN teams ht ON ht.team_id = i.home_team_id
LEFT JOIN teams at ON at.team_id = i.away_team_id
ORDER BY i.match_id, i.id;
```

## 4. Historical Code Path

### API-Football incoming team ID

`app/providers/event_provider.py` sends the provider fixture ID to `/fixtures/events`:

- `EventProvider.get_match_events(match_id)` calls the API-Football client.
- `app/services/base/football_client.py` is the HTTP transport.
- API-Football event payload includes `event["team"]["id"]`.

Evidence:

- `app/providers/event_provider.py:12-14`
- `app/services/event_sync_service.py:110-166`

The incoming event Team ID is a provider Team ID; it is not originally a local `team_id`.

### Historical raw-ID implementation

Commit `d0ca3b0` (`event`, 2026-06-24) introduced `EventService` replacement logic.

The historical `_replace_events_from_api(...)` implementation persisted:

```python
team_id=event.get("team", {}).get("id")
```

This is the confirmed provider-ID/local-ID confusion.

Evidence:

- Git commit `d0ca3b0`
- Historical diff in `app/services/event_service.py`
- Historical write path:
  - API payload received
  - delete existing match events
  - insert `MatchEvent.team_id` directly from `event.team.id`
  - flush/commit

Commit `763ac30` (`event`, 2026-07-24) also showed `EventSyncService.refresh_match_events(...)` passing provider payload events to the repository without canonical Team resolution.

Evidence:

- Git commit `763ac30`
- Historical diff at `app/services/event_sync_service.py`

Commit `5f9860e` (`event_update`, 2026-10-01) added provider fixture-ID handling and stronger response validation but still did not resolve event Team provider IDs to local Team IDs.

Evidence:

- Git commit `5f9860e`
- Diff at `app/services/event_sync_service.py`

### Canonical-ID fix

Commit `48dbc74` (`event_update_10`, 2026-10-07) added the canonical implementation.

The current flow is:

1. Validate provider event response.
2. Find the match by local `match_id`.
3. Read home and away local Team IDs.
4. Read `event["team"]["id"]` as provider Team ID.
5. Call `TeamRepository.find_by_provider_identity("api-football", provider_team_id)`.
6. Require the resolved Team to be the match home or away Team.
7. Add `canonical_team_id` to the normalized event.
8. Persist `MatchEvent.team_id = event["canonical_team_id"]`.

Evidence:

- `app/services/event_sync_service.py:184-242`
- `app/repositories/event_repository.py:20-38`
- Git commit `48dbc74`

### Repository safety

The repository now refuses event payloads without an explicit canonical Team ID:

```python
canonical_team_id = event.get("canonical_team_id")
if ...:
    raise ValueError("Event persistence requires a canonical team ID")
```

Evidence:

- `app/repositories/event_repository.py:20-28`

### Historical import/migration scripts

No event migration or separate import script was found that writes `MatchEvent.team_id` as provider ID.

The source evidence indicates the historical `EventService`/`EventSyncService` write paths were responsible.

The exact first data-import execution and API snapshot for each row are not preserved in the available database/log evidence, so the exact first sync invocation cannot be reconstructed.

**Confidence:** HIGH for the provider-ID persistence behavior; MEDIUM for the exact first execution because logs/API payload snapshots are unavailable.

## 5. Root Cause Determination

### CONFIRMED ROOT CAUSE

**Historical provider-ID/local-ID confusion**

Historical event synchronization persisted API-Football `event.team.id` directly in `match_events.team_id`.

Evidence:

- Historical Git implementation in commit `d0ca3b0`
- All invalid values resolve as provider IDs for the same match side
- All corresponding event Team names match the resolved Team names
- No invalid rows were created after canonical-ID code in commit `48dbc74`

### CONTRIBUTING FACTOR

**Missing database foreign key**

`match_events.team_id` had no FK to `teams.team_id`, so PostgreSQL could not prevent provider IDs or deleted IDs from being stored.

Evidence:

- `app/models/match_event.py:12-13`
- Live `pg_constraint` inspection showed no Team FK on `match_events.team_id`

### CONTRIBUTING FACTOR

**Current match event model and old event service used the same column for two identity types**

The column name alone did not distinguish:

- provider Team ID
- local Team ID

### POSSIBLE CAUSE — NOT PROVEN

**Automatic read-time recovery or scheduler backfill**

Historical code in June 2026 included recovery behavior that could persist API payloads.

It is not possible to prove which of the live 463 rows was written by which scheduler, endpoint, or manual invocation.

### UNKNOWN — INSUFFICIENT EVIDENCE

**Exact write timestamp and API response for every row**

Database timestamps show creation dates, but application logs/API snapshots for each historical replacement are unavailable.

## 6. Current Production Risk

### Current event synchronization

Current `EventSyncService.refresh_match_events(...)` resolves provider IDs to local IDs before persistence.

Evidence:

- `app/services/event_sync_service.py:184-242`
- `app/repositories/event_repository.py:20-38`

The current system:

- Rejects missing provider identities
- Rejects canonical IDs outside the match sides
- Normalizes event Team IDs to canonical local IDs
- Refuses repository writes without `canonical_team_id`

### Active write paths

Source search found one active repository write path:

- `EventRepository.replace_match_events(...)`
- It is called by `EventSyncService.refresh_match_events(...)`

Evidence:

- `app/repositories/event_repository.py:20-50`
- `app/services/event_sync_service.py:241-242`

No other active `db.add(MatchEvent(...))` or direct `match_events.team_id` write path was found in the source tree.

### Historical backfill endpoint

The current historical Event backfill endpoint:

- Requires an allowed finished match
- Refuses non-finished matches
- Refuses existing event snapshots
- Delegates to the canonical resolver
- Explicitly states that historical repair/replacement is unsupported

Evidence:

- `app/api/matches.py:1026-1075`

### Database integrity gap

The database still has no FK from `match_events.team_id` to `teams.team_id`.

This remains a defense-in-depth gap, but current application code prevents a normal canonical write from bypassing the resolution logic.

### Recurrence risk

- New invalid provider-ID references from the current Event synchronization path: LOW
- New invalid references through an unlisted historical/manual SQL path: UNKNOWN
- New invalid references if repository callers bypass `canonical_team_id`: BLOCKED by repository validation
- New invalid references through a direct SQL insertion: NOT PREVENTED by database constraints

**No invalid record was created after 2026-10-07.** This is strong evidence that the canonical fix stopped recurrence in this dataset.

**Confidence:** HIGH for current source behavior; MEDIUM for every possible external/manual write path because no database audit trigger or FK exists.

## 7. Repair Feasibility (Plan Only)

No repair was executed.

### Category A — All 463 invalid rows

Evidence of repairability:

- 49 provider IDs
- 463 provider-side match associations
- 463 exact Team name matches
- 463 unique local Team resolutions
- 33 affected matches

The correct local Team ID can be identified for every invalid row using the match's home/away provider identity and the live `teams.provider_id` mapping.

**Repair feasibility:** HIGH

**Safety condition:** Update only after evidence review confirms that no match/provider mapping changed and no event row represents a provider identity that was reassigned.

### Category B — Records sharing an ID across two matches

Some IDs occur on more than one match, such as 3, 10, 18, 27, 1090, 1103, and 1104.

Their resolution is still the same local Team ID and provider Team ID for every affected row.

**Repair feasibility:** HIGH

### Category C — 14441 on match 1831

`14441` is the provider ID for Yarud Mariupol; it resolves to local `team_id=151`.

**Repair feasibility:** HIGH

### Records not safe to infer as repair targets

No ambiguous records were found in the 463-row set.

No historical or deleted Team case was found among the invalid values: every invalid value resolves to a current live match-side provider identity and Team name.

**Repair confidence:** HIGH for all 463 records.

Even with high confidence, a repair should remain approval-gated because this audit is read-only and does not authorize data mutation.

## 8. Recommended Next Step

Present this report for review and approve a separate remediation plan.

The proposed sequence for a future approved phase should be:

1. Preserve a read-only export of the 463 affected event rows.
2. Revalidate the 49 provider-ID mappings against match sides.
3. Prepare a single-match-safe mapping table for review.
4. Update only `match_events.team_id`, never `matches` or `teams`.
5. Verify each affected row's event Team name against the resolved Team name.
6. Use transaction/savepoint rollback and a post-update orphan check.
7. Add database integrity coverage only after the legacy data is clean.

No repair, migration, constraint creation, data update, or code modification has been started.

## 9. Reproducible Read-Only SQL Appendix

### Recount totals

```sql
SELECT count(*) AS total_events
FROM match_events;

WITH invalid AS (
    SELECT e.*
    FROM match_events e
    JOIN matches m ON m.local_match_id = e.match_id
    LEFT JOIN teams t ON t.team_id = e.team_id
    WHERE t.team_id IS NULL
       OR (e.team_id <> m.home_team_id AND e.team_id <> m.away_team_id)
)
SELECT count(*) AS invalid_events
FROM invalid;
```

### Inventory distinct IDs

```sql
WITH invalid AS (
    SELECT e.*, m.home_team_id, m.away_team_id
    FROM match_events e
    JOIN matches m ON m.local_match_id = e.match_id
    LEFT JOIN teams t ON t.team_id = e.team_id
    WHERE t.team_id IS NULL
       OR (e.team_id <> m.home_team_id AND e.team_id <> m.away_team_id)
)
SELECT
    team_id,
    count(*) AS events,
    count(DISTINCT match_id) AS matches,
    string_agg(DISTINCT match_id::text, ',' ORDER BY match_id::text) AS affected_matches
FROM invalid
GROUP BY team_id
ORDER BY team_id;
```

### Timestamp boundary

```sql
WITH invalid AS (
    SELECT e.*, m.home_team_id, m.away_team_id
    FROM match_events e
    JOIN matches m ON m.local_match_id = e.match_id
    LEFT JOIN teams t ON t.team_id = e.team_id
    WHERE t.team_id IS NULL
       OR (e.team_id <> m.home_team_id AND e.team_id <> m.away_team_id)
)
SELECT
    min(created_at) AS first_invalid,
    max(created_at) AS last_invalid,
    count(*) FILTER (WHERE created_at >= '2026-10-07') AS after_canonical_fix
FROM invalid;
```

### Check no invalid rows after the fix

```sql
SELECT count(*) AS post_fix_invalid_rows
FROM match_events e
JOIN matches m ON m.local_match_id = e.match_id
LEFT JOIN teams t ON t.team_id = e.team_id
WHERE e.created_at >= '2026-10-07 00:00:00+00'
  AND (
    t.team_id IS NULL
    OR (e.team_id <> m.home_team_id AND e.team_id <> m.away_team_id)
  );
```

## 10. Evidence Appendix

### Database evidence

- Live PostgreSQL: PostgreSQL 15.19
- Live database: `fover_db`
- Live Alembic head: `20261202_squad_auto_sync`
- Total event rows: 979
- Invalid event rows: 463
- Distinct invalid IDs: 49
- Affected matches: 33
- Invalid after canonical fix: 0

### Source evidence

- `app/models/match_event.py`
- `app/providers/event_provider.py`
- `app/services/event_sync_service.py`
- `app/services/event_service.py`
- `app/repositories/event_repository.py`
- `app/api/matches.py`
- `app/repositories/team_repository.py`

### Git evidence

- `d0ca3b0` — historical raw event Team ID persistence
- `763ac30` — event sync implementation without provider-to-local Team resolution
- `5f9860e` — response validation/provider fixture changes; still no canonical event Team resolution in that diff
- `48dbc74` — provider-to-local canonical Team resolution and match-side validation

### Test evidence

Relevant source tests:

- `tests/test_event_team_identity.py`
- `tests/test_event_service_freshness.py`

These tests cover canonical resolution and repository canonical-only persistence. They were not executed in this forensic pass.
