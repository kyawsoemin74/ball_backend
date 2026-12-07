# Match API Regression Failure Root-Cause Audit

## Verdict: PASS WITH GAPS

The recorded `tests/test_api.py` run had **24 failures and 45 passes**. The
failures separate into 22 stale H2H mocks and two assertion failures caused by
incomplete or order-sensitive test fixtures. The inspected Match API and
standings-resolution paths do not call the League Current Season response
resolver. No evidence ties these failures to the League Current Season fix.

The full suite was not rerun during this read-only audit. The isolated test
database could not be verified, and the two assertion tests call the real event
cache service. A targeted fake-only pytest attempt stopped at collection with
`ModuleNotFoundError: app`; no test body ran.

## Scope and limitations

- The previous implementation-validation record is the source for the 24/45
  run count; it was not independently reproduced here.
- The current local [test_api.py](../tests/test_api.py#L927) is ignored by Git
  (`!! tests/test_api.py`) and is not present at `HEAD`. It is not part of the
  committed test suite on the current branch.
- The prior tracked file history ends with its deletion in commit
  `2ef4540` (2026-09-10). The production H2H contract changed later, in
  `20487e23` (2026-10-29). The ignored local copy cannot be used to establish a
  current-branch historical test baseline.
- No source, test, ignore-rule, database, Redis, or runtime changes were made
  for this audit.

## Failure inventory

| Failures | Test(s) | Root cause | Classification |
|---:|---|---|---|
| 1 | `test_has_events_db_row_exists_sets_true_without_fallback_call` | Its fake H2H callback accepts `(home_team_id, away_team_id, match_id, db)`, but production calls it with `(match, db)`. | Stale mock signature |
| 1 | `test_has_events_db_empty_and_fallback_payload_sets_true` | Same callback signature mismatch. | Stale mock signature |
| 1 | `test_has_events_db_empty_and_api_events_sets_true` | Same callback signature mismatch. | Stale mock signature |
| 1 | `test_has_events_db_empty_and_no_events_sets_false` | Same callback signature mismatch. | Stale mock signature |
| 9 | `test_has_events_uses_event_service_fallback_for_all_statuses`, for `NS`, `1H`, `HT`, `2H`, `ET`, `LIVE`, `FT`, `AET`, `PEN` | Same callback signature mismatch in each parameterized case. | Stale mock signature |
| 9 | `test_has_events_returns_false_when_event_service_fallback_is_empty_for_all_statuses`, for `NS`, `1H`, `HT`, `2H`, `ET`, `LIVE`, `FT`, `AET`, `PEN` | Same callback signature mismatch in each parameterized case. | Stale mock signature |
| 1 | `test_finished_match_availability_flags_persist_with_stored_data` | The test expects H2H to be available but does not mock normalized H2H or provide a provider-backed match/team identity. | Incomplete test fixture |
| 1 | `test_finished_match_has_standings_does_not_cross_seasons` | Its call-count-based fake DB checks for an obsolete `standings.season` SQL predicate; the resolver filters on joined `LeagueSeason.season`. Its event fallback also reads/writes Redis, so the fake DB call count changes with cache state. | Non-isolated, order-sensitive test fixture |

The 22 stale mock cases are at
[test_api.py:1152](../tests/test_api.py#L1152),
[test_api.py:1204](../tests/test_api.py#L1204),
[test_api.py:1256](../tests/test_api.py#L1256),
[test_api.py:1308](../tests/test_api.py#L1308),
[test_api.py:1360](../tests/test_api.py#L1360), and
[test_api.py:1413](../tests/test_api.py#L1413). Each defines
`fake_has_h2h(home_team_id, away_team_id, match_id, db)` and replaces
`_has_h2h_available`. Production calls `_has_h2h_available(match, db)` in
[matches.py:150](../app/api/matches.py#L150), with that two-argument signature
defined at [matches.py:180](../app/api/matches.py#L180). The resulting
`TypeError` occurs before the mocked helper can return a value.

## Assertion failure details

### `test_finished_match_availability_flags_persist_with_stored_data`

The test's fake match at
[test_api.py:950](../tests/test_api.py#L950) has team IDs but no `provider`.
The real `_has_h2h_available` delegates to normalized H2H retrieval at
[matches.py:180](../app/api/matches.py#L180). That retrieval rejects a match
unless it has a positive local ID, `provider == "api-football"`, and valid
distinct team IDs; it then requires both local teams to have provider identity
([h2h_service.py:174](../app/services/h2h_service.py#L174)). The test does not
mock that helper or provide the required identity and normalized stored H2H
data. Returning `has_h2h: false` is consistent with the implemented guard.

### `test_finished_match_has_standings_does_not_cross_seasons`

The production resolver uses `match.season` when present and queries standings
through a join to `LeagueSeason`, filtering both league ID and season
([league_structure_resolver.py:59](../app/services/league_structure_resolver.py#L59),
[league_structure_resolver.py:86](../app/services/league_structure_resolver.py#L86)).
The test fake instead looks for the literal text `standings.season = '2026'`
and returns a sentinel row based on a fixed fifth call
([test_api.py:1031](../tests/test_api.py#L1031)). The current query predicate is
`LeagueSeason.season`, not `Standings.season`.

The test also does not replace `get_cached_match_events`. The real
`EventService.get_cached_match_events` reads Redis before querying the fake
database and can populate Redis after a database hit
([event_service.py:116](../app/services/event_service.py#L116),
[event_service.py:118](../app/services/event_service.py#L118),
[event_service.py:133](../app/services/event_service.py#L133)). A cache hit or
miss changes the number of fake DB calls, so the fake may return its generic
sentinel row to the standings resolver. The observed `has_standings: true`
therefore does not establish a production cross-season leak.

## Historical and change-scope comparison

- The H2H helper changed from four arguments to `(match, db)` in
  `20487e23` on 2026-10-29. The current production call and helper signature
  are in [matches.py:150](../app/api/matches.py#L150) and
  [matches.py:180](../app/api/matches.py#L180).
- The test fake signature appears in tracked test history before that change.
  The current ignored copy is not in `HEAD`, so its exact provenance cannot be
  established.
- The standings resolver scopes by a `LeagueSeason` join and season value at
  [league_structure_resolver.py:91](../app/services/league_structure_resolver.py#L91).
  The test's `standings.season` string does not match that query.
- The League Current Season fix uses `LeagueReadService` on League response
  paths; the Match availability code and `LeagueStructureResolver` are separate
  call paths. No Match source file is modified in the worktree. The
  `app/main.py` integrity-error handler concerns League Current Season domain
  errors and does not change successful Match availability computation.

## Test-safety and verification record

- The full Match test run was not repeated because no isolated test database
  was configured or verified. The app database module has a localhost fallback.
- The two assertion tests invoke the real event service, which accesses Redis
  and may write an event cache entry; they were not rerun in a read-only audit.
- A selected fake-only pytest command failed during collection with
  `ModuleNotFoundError: app`; no test body executed. The subsequent attempt
  could not invoke a configured Python interpreter.
- Source inspection confirms the 22 callback signatures are incompatible with
  the current call. It does not substitute for an isolated runtime reproduction
  of the two assertion failures.

## Conclusion

There are **no confirmed regressions caused by the League Current Season fix**.
The 22 reported failures are stale mocked call signatures. The two assertion
failures are explained by a missing H2H fixture and a Redis-sensitive,
call-count-based FakeDB that does not match the current season-scoped query.
Because the full suite was not safely rerun and its current test file is ignored
and absent from `HEAD`, the verdict remains **PASS WITH GAPS**.
