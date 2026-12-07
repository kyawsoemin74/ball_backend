# League Season Validation Rule Audit

**Audit date:** 2026-12-05
**Scope:** Read-only verification of `normalize_season`, League/LeagueSeason usage, tests, and current Docker PostgreSQL values
**Final verdict:** **PASS WITH GAPS**

This audit created this report only; it did not edit application source or existing documentation, database records/schema, migrations, Redis data, or Docker services. The pre-existing worktree modification in `app/services/league_season_sync_service.py` was left untouched. Database evidence below came from `SELECT` queries against the running `fover_postgres` container.

Existing tests were inspected but not executed; no test command or synchronization job was run for this read-only audit.

## 1. Executive Finding

`normalize_season` enforces a positive integer-like Season identity, not a calendar-year range. It accepts Python integers (except booleans) and strings containing ASCII digits after trimming surrounding whitespace; it rejects values at or below zero and returns a canonical decimal string. Consequently, leading zeros and surrounding whitespace are accepted and removed. There is no finite maximum year and no check against the current date.

The current Implementation Plan correctly avoids inventing a maximum and requires fail-fast behavior for non-canonical stored data. It is intentionally stricter than the existing normalizer for stored values that the normalizer would canonicalize (for example `"02026"` or `" 2026 "`). The plan should describe that as a new read-time integrity rule, not as the exact set of inputs `normalize_season` currently accepts.

The live Docker database contains 70 `league_seasons` rows spanning 17 Season values, 2010–2026. All stored Season strings are positive canonical ASCII-digit values; no duplicate current rows or inverted date intervals were found. Five rows are marked current, all for Season 2026. Three current rows have both optional dates null; the other two have valid date intervals. Existing tests do not directly cover the edge cases of `normalize_season` such as signs, leading zeros, whitespace, booleans, future years, or upper bounds.

## 2. Source Definition and Exact Behavior

The only Python definition is [`normalize_season` in `app/services/season_identity.py`](../app/services/season_identity.py#L1) (lines 1–17).

| Input | Actual behavior |
|---|---|
| `int` greater than zero | Accepted and returned as a decimal string. |
| `bool` | Rejected explicitly before the integer check, even though `bool` subclasses `int` in Python. |
| `str` containing ASCII digits after `strip()` | Accepted if its numeric value is greater than zero; returned in canonical form. |
| Surrounding whitespace | Accepted for strings because `.strip()` runs first; returned without that whitespace. |
| Leading zeros | Accepted and removed in the returned string; e.g. `"02026"` becomes `"2026"`. |
| Internal whitespace, signs, separators, decimal points, non-ASCII digits | Rejected by the ASCII/digit checks; e.g. `"20 26"`, `"-2026"`, `"+2026"`, `"2026.0"`, and full-width digits are invalid. |
| Zero / zero-only string | Rejected because the parsed integer is not positive. |
| Negative integer/string | Rejected. |
| `None`, floats, and other non-string/non-integer objects | Rejected by `normalize_season`. |
| Future positive year | Accepted; the function has no current-year comparison. |
| Finite minimum or maximum | No numeric year ceiling is implemented in the helper. The numeric lower bound is greater than zero (minimum accepted integer: 1); there is no domain-specific upper bound. Storage is separately limited to 20 characters by the actual PostgreSQL `VARCHAR(20)` column. |

`str.strip()` is Python's general whitespace trimming, not just ASCII-space trimming. The subsequent `isascii()`/`isdigit()` checks apply to the trimmed string.

### Wrapper behavior in LeagueSeason sync

[`LeagueSeasonSyncService.normalize_season_value`](../app/services/league_season_sync_service.py#L14) (lines 14–19) adds a wrapper rule: `None` and a string whose `.strip()` is empty return `None`; all other values are passed to `normalize_season`.

- [`sync_league_seasons`](../app/services/league_season_sync_service.py#L42) calls the wrapper at line 61, rejects a missing year, and stores the normalized string. It rejects multiple provider entries marked `current=True` at lines 56–81.
- Provider dates are parsed by [`_parse_provider_date`](../app/services/league_season_sync_service.py#L22) (lines 22–31). It accepts missing dates, requires supplied values to be strings, parses them with `datetime.fromisoformat`, and treats naive timestamps as UTC. The sync path calls it for `start` and `end` at lines 67–68. It does **not** check that start precedes end.
- [`upsert_season`](../app/services/league_season_sync_service.py#L144) uses the wrapper at line 145 and therefore also stores normalized values. It rejects a missing Season value.

## 3. All Python Definitions and Usages

Repository-wide Python search found one definition and these call sites:

| File and line | Function/context | Role |
|---|---|---|
| [`app/services/season_identity.py:1`](../app/services/season_identity.py#L1) | `normalize_season` | Sole definition. |
| [`app/services/league_season_sync_service.py:7,14,19,61,145`](../app/services/league_season_sync_service.py#L14) | `normalize_season_value`, `sync_league_seasons`, `upsert_season` | Normalizes provider and fixture/discovered LeagueSeason identities before persistence. |
| [`app/services/scheduler.py:61,1682,1691`](../app/services/scheduler.py#L1682) | `_get_allowed_standings_pairs` | Normalizes stored LeagueSeason values before producing standings refresh pairs; invalid values are logged and skipped. |
| [`app/services/standing_service.py:16,113,115`](../app/services/standing_service.py#L113) | `get_cached_standings` | Normalizes a requested Season; invalid input returns `None`. |
| [`app/services/standing_service.py:139,151`](../app/services/standing_service.py#L139) | `get_team_profile_standings` | Normalizes a Team’s `current_season`; invalid input returns `None`. |
| [`app/services/standing_sync_service.py:15,148,156`](../app/services/standing_sync_service.py#L148) | `upsert_standings` | Normalizes the Season identity before resolving/persisting standings. |
| [`app/services/standing_sync_service.py:237,239`](../app/services/standing_sync_service.py#L237) | `sync_standings` | Normalizes requested Season; invalid values produce a failed result. |

No League API read serializer currently calls `normalize_season`; that is consistent with the audited root cause. The proposed `LeagueReadService` validation would be a new read-time call/use.

## 4. Existing Tests and Coverage Gaps

No test file directly imports or calls `normalize_season`. Existing indirect LeagueSeason coverage is in [`tests/test_league_season_foundation.py`](../tests/test_league_season_foundation.py#L57):

- `test_season_sync_maps_provider_fields_and_inserts` at line 57 verifies integer `2026` and valid provider date mapping.
- `test_season_sync_updates_changed_metadata_and_reconciles_bad_provider_id` at line 79 exercises string `"2026"`.
- `test_season_sync_rejects_multiple_current_seasons_without_writing` at line 124 verifies two provider rows marked current are rejected.
- `test_season_sync_rejects_invalid_season_without_writing` at line 140 verifies a missing (`None`) year is rejected.
- The fixture tests beginning at lines 154 and 179 cover `current=None` behavior, not Season string normalization.

No existing test verifies:

- boolean rejection despite `bool` being an `int` subclass;
- zero, negative, signed, decimal, or non-ASCII-digit inputs;
- trimming whitespace or canonicalizing leading zeros;
- the acceptance of future years or absence of a maximum;
- floats/other object types;
- reversed dates or read-time malformed date validation;
- any API read-time `MULTIPLE_CURRENT_SEASONS` / `INVALID_CURRENT_SEASON_DATA` behavior.

## 5. Actual Docker PostgreSQL Evidence

The running `fover_postgres` container was healthy when inspected. Compose identifies database user `user` at [`docker-compose.yml:66`](../docker-compose.yml#L66) and database `fover_db` at [`docker-compose.yml:68`](../docker-compose.yml#L68). The query itself confirmed `current_database() = fover_db` and `current_user = user`. No password or secret is included in this report.

### 5.1 Read-only SQL used

```sql
SELECT current_database() AS database_name, current_user AS database_user;

SELECT COUNT(*) AS league_season_rows,
       COUNT(DISTINCT season) AS distinct_season_values
FROM league_seasons;

SELECT season, COUNT(*) AS row_count
FROM league_seasons
GROUP BY season
ORDER BY season;

SELECT id, league_id, season, current, start_date, end_date
FROM league_seasons
WHERE current IS TRUE
ORDER BY league_id, season, id;

SELECT current, COUNT(*) AS row_count
FROM league_seasons
GROUP BY current
ORDER BY current NULLS FIRST;

SELECT league_id, COUNT(*) AS current_count
FROM league_seasons
WHERE current IS TRUE
GROUP BY league_id
HAVING COUNT(*) > 1;

SELECT id, league_id, season
FROM league_seasons
WHERE season !~ '^[0-9]+$'
   OR season ~ '^0+$'
   OR season <> btrim(season)
ORDER BY league_id, season;

SELECT COUNT(*) FILTER (
         WHERE season ~ '^[0-9]+$' AND season !~ '^0'
       ) AS canonical_positive_digits,
       COUNT(*) FILTER (
         WHERE season ~ '^0[0-9]+$'
       ) AS leading_zero_values
FROM league_seasons;

SELECT id, league_id, season, start_date, end_date
FROM league_seasons
WHERE start_date IS NOT NULL
  AND end_date IS NOT NULL
  AND start_date > end_date
ORDER BY league_id, season;

SELECT column_name, data_type, character_maximum_length, is_nullable
FROM information_schema.columns
WHERE table_schema = 'public'
  AND table_name = 'league_seasons'
  AND column_name IN ('season', 'start_date', 'end_date', 'current')
ORDER BY ordinal_position;

SELECT conname, pg_get_constraintdef(oid) AS definition
FROM pg_constraint
WHERE conrelid = 'public.league_seasons'::regclass
ORDER BY conname;
```

### 5.2 Results

- Total `league_seasons` rows: **70**; distinct Season values: **17**.
- Stored Season values: **2010–2026**, specifically `2010` through `2026` with no gaps in that range. Row counts by year were 2 (2010), 3 (2011), 4 each (2012–2017), 5 (2018), 4 (2019), 5 (2020), 4 (2021), 5 (2022), 4 (2023), 5 (2024), 4 (2025), and 5 (2026).
- Current flag distribution: **5 true, 65 false, 0 null**.
- Duplicate-current query: **0 rows**.
- Non-ASCII/non-digit, all-zero, or whitespace-padded stored values: **0 rows**. All 70 values are canonical positive digit strings.
- Reversed non-null date intervals: **0 rows**.
- The five current records all have `season = '2026'`:

| `league_seasons.id` | `league_id` | Season | Dates |
|---:|---:|---:|---|
| 11115 | 1293 | 2026 | Both null |
| 12569 | 1295 | 2026 | Both null |
| 11495 | 1338 | 2026 | 2026-07-24 through 2027-06-03 |
| 13144 | 1421 | 2026 | Both null |
| 1908 | 1689 | 2026 | 2026-09-24 through 2027-03-30 |

The actual columns are `season character varying(20) NOT NULL`, `start_date` and `end_date timestamp with time zone NULL`, and `current boolean NULL`. Actual table constraints are the primary key, League foreign key, and unique `(league_id, season)`; there is no Season-format/range check constraint. This was verified from `information_schema.columns` (including `character_maximum_length = 20`) and `pg_constraint`, not inferred only from the model. The corresponding model declarations are at [`app/models/league_season.py:16`](../app/models/league_season.py#L16) and lines 19–21.

The database contains Season value `2026` with some intervals ending in 2027, but no Season value `2027`. This shows that a Season identity is not currently constrained to equal either date’s calendar year. Three current rows with missing optional dates also confirm that missing dates are present in real current data and must not be rejected by the proposed API validation.

## 6. Comparison with the Implementation Plan

The current plan’s validation logic is at [`Step 2`](LEAGUE_API_CURRENT_SEASON_FIX_IMPLEMENTATION_PLAN.md#L120) and its edge-case matrix at [§8](LEAGUE_API_CURRENT_SEASON_FIX_IMPLEMENTATION_PLAN.md#L270).

| Plan rule | Match to existing backend |
|---|---|
| Positive ASCII-digit year, no invented finite maximum | **Mostly matches.** `normalize_season` accepts positive integers and positive ASCII-digit strings and imposes no numeric year ceiling. The persisted database field adds a 20-character storage limit, not a calendar/business range. The helper itself is not a full “supported season range” specification. |
| Reject stored values if normalization would change them | **Intentionally stricter than existing normalization.** The helper accepts surrounding whitespace and leading zeros, returning a canonical string. The plan’s exact-equality check rejects those non-canonical stored forms rather than silently rewriting them during a read. |
| Validate `start_date` and `end_date` and reject start after end | **New rule, not existing enforcement.** Provider input dates are parsed; sync does not compare the two. The actual DB values had no reversed intervals. Nullable dates are valid in the model/schema and occur on three current rows. |
| Invalid read data causes HTTP 500 with stable integrity code | **New read-path behavior.** Existing normalization callers generally return `None`, skip invalid values, or return a failed sync result; no shared read service or these API error codes currently exist. |
| No current row gives HTTP 200 with `season: null` | **Consistent with the approved response contract**, but it is not implemented through `normalize_season`; current-season resolution is the planned new read behavior. |
| Cache hits cannot hide newly invalid data | **Additional requirement in the updated plan.** It requires reading/validating current-season rows on cache hits and overlaying the current Season, so v2 cache contents alone cannot bypass fail-fast checks. |

## 7. Recommendation

1. Keep the approved fail-fast service design. For a database-backed `season` string, explicitly define the read invariant as a **canonical positive ASCII-digit representation**: validate positivity and ASCII digits, and reject rather than return a transformed value if normalization would strip whitespace or leading zeros.
2. Do not describe the existing helper as enforcing a finite “supported year range.” It enforces positivity and syntax only; PostgreSQL separately limits stored values to 20 characters. The audited database shows values through 2026, but that is observed data, not a business maximum. If a finite calendar-year range is required, obtain a separate product/domain decision before implementation.
3. Keep the start/end ordering check as an explicit new read-integrity rule. Accept both dates missing; validate any present value and reject only malformed values or a reversed pair.
4. Add direct unit cases for the normalizer’s accepted/rejected forms and service read-validation behavior. Add endpoint tests for both stable errors and null-with-no-current. Existing sync tests do not provide this coverage.

## 8. Verdict

**PASS WITH GAPS**

The function and actual database support a positive, canonical numeric Season identity without a finite calendar-year ceiling; PostgreSQL storage is limited to 20 characters. The live data has no observed format/date/current-row anomalies. The Implementation Plan’s fail-fast rule is sound, but its strict read validation is a deliberate tightening compared with the current helper’s normalization of whitespace and leading zeros. Existing tests do not establish the full boundary behavior. Keep the no-business-range caveat, state the canonical stored-value rule explicitly, and add the listed tests before implementation.
