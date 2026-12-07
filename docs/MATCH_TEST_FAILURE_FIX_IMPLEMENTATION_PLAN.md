# STEP 1 - Match Test Failure Fix Implementation Plan

**Planning status: evidence-based planning only; implementation not authorized.**

## 1. Executive Summary

The 24 previously reported Match failures consist of an unverified historical
run summary plus the current ignored local `tests/test_api.py`. The current
source proves that 22 H2H/availability test cases patch `_has_h2h_available`
with an obsolete four-argument callback while production invokes a
two-argument `(match, db)` helper.

The two remaining cases are not safely reproduced. They are probable test-fixture
failures:

1. The stored-data H2H assertion gives the fake match no provider-backed identity
   and does not supply normalized H2H data.
2. The cross-season standings assertion uses a fixed call number and obsolete
   `Standings.season` SQL text, while the production resolver performs a
   league-season join.

No direct Match source change or direct League Current Season dependency is
verified as the cause. The League implementation must remain out of scope
unless a safe isolated reproduction proves otherwise.

**Planning verdict: READY FOR IMPLEMENTATION PLAN APPROVAL.**

This document authorizes no implementation.

## 2. Scope and Authorization Boundary

This is a planning-only investigation. It is permitted to inspect source,
tests, Git state, configuration, reports, and safe read-only state. It does
not authorize source/test edits, migrations, database writes, Redis changes,
Docker operations, dependency changes, or test execution against an
unverified database.

No application source or test file was modified while preparing this plan.

## 3. Initial Worktree and Environment Safety Findings

### VERIFIED FACT

- Branch: `old-working`.
- Current HEAD: `767774d0081eefd4432f8cecdcf97aff8d384765`.
- `tests/test_api.py` is ignored/untracked (`!! tests/test_api.py`) and is
  absent from `HEAD`.
- `pytest.ini` contains only `asyncio_mode = auto`.
- No `conftest.py`, test database configuration, or test Redis configuration
  was found.
- `app/db/__init__.py` reads `DATABASE_URL` and otherwise falls back to
  `postgresql://fover_user:...@localhost:5432/fover_db`
  ([app/db/__init__.py:11](../app/db/__init__.py#L11)).
- The process environment did not expose `DATABASE_URL`,
  `TEST_DATABASE_URL`, or `PYTHONPATH` with isolated test database values.
- `.env` contains the localhost application database URL and Redis URL.
- No project virtual environment directory (`.venv` or `venv`) was found.
- The previously known focused pytest attempt stopped during collection with
  `ModuleNotFoundError: app`; no test body ran.
- No isolated test database was positively verified.
- No test was executed while preparing this plan.

### OBSERVED EVIDENCE

There are numerous pre-existing modified and untracked files. The complete
status was captured during planning and no Git operation that changes state
was used.

Relevant existing modifications include League read/service/API files and
related League tests. The Match and H2H production files are not reported as
modified in the current worktree status.

## 4. Complete 24-Failure Inventory

The available evidence is a prior 24-failure/45-pass summary and the current
`tests/test_api.py`. The original traceback file or pytest XML/JSON is not
available. The exact historical exception text for the two fixture assertions
is therefore unavailable.

| # | Test name / parameter | Failure category | Production path | Mock or fixture | Expected | Reported evidence | Reproduced | Confidence |
|---|---|---|---|---|---|---|---|---|
| 1 | `test_has_events_db_row_exists_sets_true_without_fallback_call` | H2H mock signature | `_build_match_availability_flags` -> `_has_h2h_available` | `fake_has_h2h(home_team_id, away_team_id, match_id, db)` | Event DB hit and no fallback | Signature mismatch is source-confirmed | No, due isolation | Confirmed static |
| 2 | `test_has_events_db_empty_and_fallback_payload_sets_true` | H2H mock signature | Same | Same four-argument fake | Event fallback payload true | Signature mismatch is source-confirmed | No | Confirmed static |
| 3 | `test_has_events_db_empty_and_api_events_sets_true` | H2H mock signature | Same | Same four-argument fake | Event payload true | Signature mismatch is source-confirmed | No | Confirmed static |
| 4 | `test_has_events_db_empty_and_no_events_sets_false` | H2H mock signature | Same | Same four-argument fake | Event payload false | Signature mismatch is source-confirmed | No | Confirmed static |
| 5 | fallback-all-statuses `[NS]` | H2H mock signature | Same | Same four-argument fake | Fallback true for NS | Signature mismatch is source-confirmed | No | Confirmed static |
| 6 | fallback-all-statuses `[1H]` | H2H mock signature | Same | Same four-argument fake | Fallback true for 1H | Signature mismatch is source-confirmed | No | Confirmed static |
| 7 | fallback-all-statuses `[HT]` | H2H mock signature | Same | Same four-argument fake | Fallback true for HT | Signature mismatch is source-confirmed | No | Confirmed static |
| 8 | fallback-all-statuses `[2H]` | H2H mock signature | Same | Same four-argument fake | Fallback true for 2H | Signature mismatch is source-confirmed | No | Confirmed static |
| 9 | fallback-all-statuses `[ET]` | H2H mock signature | Same | Same four-argument fake | Fallback true for ET | Signature mismatch is source-confirmed | No | Confirmed static |
| 10 | fallback-all-statuses `[LIVE]` | H2H mock signature | Same | Same four-argument fake | Fallback true for LIVE | Signature mismatch is source-confirmed | No | Confirmed static |
| 11 | fallback-all-statuses `[FT]` | H2H mock signature | Same | Same four-argument fake | Fallback true for FT | Signature mismatch is source-confirmed | No | Confirmed static |
| 12 | fallback-all-statuses `[AET]` | H2H mock signature | Same | Same four-argument fake | Fallback true for AET | Signature mismatch is source-confirmed | No | Confirmed static |
| 13 | fallback-all-statuses `[PEN]` | H2H mock signature | Same | Same four-argument fake | Fallback true for PEN | Signature mismatch is source-confirmed | No | Confirmed static |
| 14 | empty-fallback-all-statuses `[NS]` | H2H mock signature | Same | Same four-argument fake | Fallback false for NS | Signature mismatch is source-confirmed | No | Confirmed static |
| 15 | empty-fallback-all-statuses `[1H]` | H2H mock signature | Same | Same four-argument fake | Fallback false for 1H | Signature mismatch is source-confirmed | No | Confirmed static |
| 16 | empty-fallback-all-statuses `[HT]` | H2H mock signature | Same | Same four-argument fake | Fallback false for HT | Signature mismatch is source-confirmed | No | Confirmed static |
| 17 | empty-fallback-all-statuses `[2H]` | H2H mock signature | Same | Same four-argument fake | Fallback false for 2H | Signature mismatch is source-confirmed | No | Confirmed static |
| 18 | empty-fallback-all-statuses `[ET]` | H2H mock signature | Same | Same four-argument fake | Fallback false for ET | Signature mismatch is source-confirmed | No | Confirmed static |
| 19 | empty-fallback-all-statuses `[LIVE]` | H2H mock signature | Same | Same four-argument fake | Fallback false for LIVE | Signature mismatch is source-confirmed | No | Confirmed static |
| 20 | empty-fallback-all-statuses `[FT]` | H2H mock signature | Same | Same four-argument fake | Fallback false for FT | Signature mismatch is source-confirmed | No | Confirmed static |
| 21 | empty-fallback-all-statuses `[AET]` | H2H mock signature | Same | Same four-argument fake | Fallback false for AET | Signature mismatch is source-confirmed | No | Confirmed static |
| 22 | empty-fallback-all-statuses `[PEN]` | H2H mock signature | Same | Same four-argument fake | Fallback false for PEN | Signature mismatch is source-confirmed | No | Confirmed static |
| 23 | `test_finished_match_availability_flags_persist_with_stored_data` | Fixture/incomplete H2H setup | `_assert_match_allowed` -> `_build_match_availability_flags` -> normalized H2H | Fake match has team IDs but no `provider`; no normalized H2H provider/team data | `status=200`, `has_h2h=true` | Prior summary reports assertion failure; exact traceback unavailable | No | Probable |
| 24 | `test_finished_match_has_standings_does_not_cross_seasons` | Fixture/SQL and cache isolation | `_assert_match_allowed` -> standings resolver -> Event fallback | Fixed call count; obsolete SQL text; real event Redis path | `status=200`, `has_standings=false` | Prior summary reports assertion failure; exact traceback unavailable | No | Probable |

### Unavailable evidence

The original pytest output, assertion values, traceback, pytest cache, and
isolated execution logs were not located. The historical test file is not in
Git history at `HEAD`; its tracked predecessor was deleted. Therefore, this
plan does not claim all failures are pre-existing.

## 5. H2H 22-Failure Root Cause Analysis

### 5.1 Production signature verification

The Match availability builder calls:

```python
flags["has_h2h"] = await _has_h2h_available(match, db)
```

This call is at [app/api/matches.py:150](../app/api/matches.py#L150).

The current helper signature is:

```python
async def _has_h2h_available(match: Match, db: AsyncSession) -> bool
```

It is defined at [app/api/matches.py:180](../app/api/matches.py#L180). It
requires no positional team, match ID, or repository arguments.

The helper delegates H2H availability to
`football_service.get_normalized_h2h(db, match)`
([app/api/matches.py:185](../app/api/matches.py#L185)).

The normalized H2H contract is
`get_normalized_h2h(db, match) -> dict | None`
([app/services/h2h_service.py:174](../app/services/h2h_service.py#L174)).
It requires:

- positive local match identity,
- `provider == "api-football"`,
- positive distinct local team IDs,
- local teams with `provider == "api-football"` and provider team IDs,
- cached/stored H2H data shaped as a list.

`H2HTeamIdentityUnavailable` is raised for invalid match/team identity
([app/services/h2h_service.py:26](../app/services/h2h_service.py#L26),
[app/services/h2h_service.py:178](../app/services/h2h_service.py#L178)).
The helper catches it and returns `False`
([app/api/matches.py:180](../app/api/matches.py#L180)).

The H2H service is distinct from the League read service. There is no direct
call from `_has_h2h_available` or `H2HService` to `LeagueReadService`.

### 5.2 Test mock verification

All 22 cases define:

```python
async def fake_has_h2h(
    home_team_id,
    away_team_id,
    match_id,
    db,
):
    return False
```

They patch `app.api.matches._has_h2h_available`
([tests/test_api.py:1185](../tests/test_api.py#L1185),
[tests/test_api.py:1237](../tests/test_api.py#L1237),
and equivalent occurrences through
[tests/test_api.py:1456](../tests/test_api.py#L1456)).

The patch target is otherwise correct for the module-level symbol used by
`_build_match_availability_flags`. The mock mismatch is confirmed:

- Actual call: 2 arguments.
- Mock signature: 4 arguments.
- Async behavior: the existing plain `async def` is suitable for monkeypatch
  of an async production function.
- Mock return contract: `False` is a valid boolean contract, but the mock never
  receives the match and is not exercised because argument binding fails.

### 5.3 H2H count and classification

- **Confirmed:** 22/22 stale mock-signature defects based on direct source
  comparison.
- **Probable:** 0.
- **Unknown:** 0.

The categories are `OUTDATED_MOCK_SIGNATURE`, not `PRODUCTION_CODE_REGRESSION`.
This classification is based on the current call and helper signature,
independently of the League implementation.

Runtime reproduction remains pending an isolated environment.

### 5.4 Proposed H2H fix

**Exact file:** `tests/test_api.py`.

For each of 22 cases:

- Replace
  `fake_has_h2h(home_team_id, away_team_id, match_id, db)`
  with
  `fake_has_h2h(match, db)`.
- Preserve the patch location:
  `app.api.matches._has_h2h_available`.
- Preserve an async `def`; `AsyncMock` is unnecessary unless call-count
  assertions or await behavior require it.
- Preserve boolean `False` where event tests deliberately test that H2H is
  unavailable.
- Keep the event/lineups/odds assertions unchanged.

No production H2H code change is proposed.

This change should be repeated at the six relevant test locations:

- [tests/test_api.py:1152](../tests/test_api.py#L1152)
- [tests/test_api.py:1204](../tests/test_api.py#L1204)
- [tests/test_api.py:1256](../tests/test_api.py#L1256)
- [tests/test_api.py:1308](../tests/test_api.py#L1308)
- [tests/test_api.py:1361](../tests/test_api.py#L1361)
- [tests/test_api.py:1414](../tests/test_api.py#L1414)

## 6. Fixture 2-Failure Root Cause Analysis

### 6.1 Stored-data H2H fixture

**Test:** `test_finished_match_availability_flags_persist_with_stored_data`
([tests/test_api.py:927](../tests/test_api.py#L927)).

**Verified fixture evidence**

- The fake match has `match_id`, `league_id`, `season`, team IDs, and status,
  but no `provider` field.
- The normalized H2H method requires `provider == "api-football"`.
- It also requires positive local match/team identities and provider team
  identities.
- The test patches statistics only.
- It does not patch normalized H2H or provide provider-backed teams.

**Observed result classification**

- The test's `has_h2h=true` assertion is probably outdated or incompletely
  fixture-backed.
- The test may not exercise stored H2H because it never supplies the required
  provider/team identity chain.
- Production H2H returning `False` for this fixture is consistent with current
  guards.

**Classification: INCOMPLETE_FIXTURE_SETUP**, probable. It is not enough to
claim a production H2H defect.

**Proposed fixture correction**

Preferred:

- Patch `football_service.get_normalized_h2h` to return a valid
  `{"available": true, ...}` payload only if the test's intended unit boundary
  is `_build_match_availability_flags`/endpoint serialization.
- Alternatively, build a complete provider-backed fake match and team records
  and store H2H data; this validates more integration behavior but requires
  additional repositories and cache isolation.

For a narrow correction, set `provider="api-football"` on the fake match,
provide valid local team data if real normalized H2H is retained, and patch
`get_normalized_h2h` with a contract-compatible result. Do not change production
H2H to infer identity that was deliberately unavailable.

### 6.2 Cross-season standings fixture

**Test:** `test_finished_match_has_standings_does_not_cross_seasons`
([tests/test_api.py:1007](../tests/test_api.py#L1007)).

**Verified fixture evidence**

- The production resolver uses `match.season` first and joins standings to
  `LeagueSeason`:
  [app/services/league_structure_resolver.py:51](../app/services/league_structure_resolver.py#L51),
  [app/services/league_structure_resolver.py:86](../app/services/league_structure_resolver.py#L86),
  [app/services/league_structure_resolver.py:91](../app/services/league_structure_resolver.py#L91).
- The fake DB recognizes
  `standings.season = '2026'` at
  [tests/test_api.py:1031](../tests/test_api.py#L1031).
- The current production query filters `LeagueSeason.season`, not
  `Standings.season`.
- The fake DB uses a fixed fifth `execute()` call.
- Event fallback calls Redis-backed `get_cached_match_events`, so cache hits
  and misses can change database call order
  ([app/services/event_service.py:116](../app/services/event_service.py#L116)).

**Observed result classification**

- The fixture is obsolete and order-sensitive.
- It does not isolate or directly represent the standings SQL contract.
- Redis state can alter the fake DB call sequence.
- The prior report is not enough to prove a cross-season production leak.

**Classification: FIXTURE_OR_DEPENDENCY_SETUP_ERROR**, probable.

**Proposed fixture correction**

- Replace fixed call-count/SQL-string logic with entity-aware FakeDB dispatch.
- Return no standings row for a query that joins
  `LeagueSeason` and filters league ID 39, season `2026`.
- Patch `get_cached_match_events` to a deterministic empty or valid payload.
- Patch or otherwise isolate H2H and odds access.
- Keep the match's `league_obj.season` intentionally different from
  `match.season` so the test validates the no-fallback behavior.
- Assert no standings in a `match_season=2026`,
  `league_season=2010` mismatch case.

No production standings resolver change is proposed unless a real integration
test proves cross-season leakage.

### 6.3 Fixture count

- **Confirmed:** 0 fixture failures.
- **Probable:** 2 fixture failures.
- **Unknown:** 0.

The unknown exact historical tracebacks are evidence gaps rather than
unclassified root causes.

## 7. League Change Regression Relationship Analysis

### 7.1 League implementation files

The League implementation touched:

- [app/services/league_read_service.py](../app/services/league_read_service.py)
- [app/repositories/league_season_repository.py](../app/repositories/league_season_repository.py)
- [app/api/leagues.py](../app/api/leagues.py)
- [app/api/admin_leagues.py](../app/api/admin_leagues.py)
- [app/services/league_grouping_service.py](../app/services/league_grouping_service.py)
- [app/services/home_service.py](../app/services/home_service.py)
- [app/services/league_sync_service.py](../app/services/league_sync_service.py)
- [app/services/league_identity_recovery_service.py](../app/services/league_identity_recovery_service.py)

The League read service calls the season repository only in League response
paths and Home/Admin integrations. It is not called by
`_build_match_availability_flags`, H2H service, or `LeagueStructureResolver`.

### 7.2 Shared dependencies and startup

All Match tests import `app.db`, FastAPI application startup, common
dependency overrides, and Redis-backed services. League changes add a shared
`LeagueReadService` exception path to the application but do not alter the
Match `_build_match_availability_flags` or H2H call contract.

### 7.3 Git evidence

- `app/api/matches.py` is not modified in the worktree and its H2H call
  contract is in current `HEAD`.
- `app/services/h2h_service.py` is not modified in the worktree.
- `app/services/league_structure_resolver.py` is not modified in the worktree.
- The H2H `(match, db)` contract was introduced by commit `20487e23`
  (2026-10-29).
- `tests/test_api.py` is ignored and absent from `HEAD`; its exact historical
  baseline cannot be established by Git.
- The pre-League-implementation test state cannot be compared directly because
  the test file is not tracked.

### 7.4 Relationship conclusion

**League relationship: CANNOT DETERMINE WITH AVAILABLE EVIDENCE** for the
historical full run because it was not safely reproduced. **No direct
evidence** links the 22 H2H failures or the two fixture expectations to
League response changes. The 22 failures are confirmed to be stale
Match-test contracts independently of the League implementation.

## 8. Test Database Isolation Requirements

An isolated environment must be positively verified before any test stage
that could initialize SQLAlchemy or call Redis.

Required evidence before execution:

1. A dedicated PostgreSQL database URL under a `TEST_DATABASE_URL` or a
   repository-standard test fixture variable.
2. Proof that the database name, host, and credentials are dedicated test
   resources and cannot be a production or shared application database.
3. Database login test, schema existence, and migration state read-only.
4. A test setup/teardown policy that only touches isolated databases.
5. A dedicated Redis URL/database number or fake Redis implementation for
   tests that read/write cache keys.
6. A Python interpreter and virtual environment with project dependencies.
7. `PYTHONPATH` or project installation that makes `app` importable.
8. Pytest isolation fixture that overrides `get_db` and Redis for every test
   module, if database-free FakeDB tests are intended.

The current environment does not meet these requirements.

### Stop conditions

Stop execution if:

- `DATABASE_URL` is unset and `.env` application database fallback can be used.
- Any test URL could resolve to `fover_db` or a Docker application database.
- Redis is configured to the application Redis instance.
- Test setup creates/drops tables or migrations.
- Test teardown could delete shared data.
- Any test performs provider, sync, or cache mutation.

Do not use `--reuse-db` against an unverified database.

## 9. Proposed Test Execution Sequence

No stage ran during planning.

| Stage | Selection | Isolation required | Expected result | Stop / inspect condition |
|---|---|---|---|---|
| 1. Collection/import | `tests/test_api.py --collect-only` | No mutation; interpreter/PYTHONPATH only | 60+ tests collect successfully | Stop on import errors or accidental real DB engine creation |
| 2. Individual H2H unit cases | The four direct H2H-named tests | FakeDB and patched services only | Pass after mock signatures are corrected | Stop if real DB/cache access is attempted |
| 3. H2H parameter cases | The two parameterized event groups | Fakes only | 18 parameter cases pass | Inspect any case-specific behavior |
| 4. H2H test module | `_build_match_availability_flags`-focused tests | Fakes only | No stale-signature TypeError | Stop on real service access |
| 5. Fixture test 23 | `test_finished_match_availability_flags_persist_with_stored_data` | Fake DB + patched H2H + isolated Redis or cache fake | 200 and H2H true if identity/H2H payload is complete | Stop if providers or DB writes execute |
| 6. Fixture test 24 | `test_finished_match_has_standings_does_not_cross_seasons` | Fake DB entity-aware + patched Event/Redis/H2H | 200 and standings false | Stop if fake call order or Redis affects result |
| 7. Fixture test modules | Match API availability tests | Isolated FastAPI dependency overrides | Relevant tests pass | Inspect shared dependency overrides |
| 8. Match service tests | H2H, standings, event, and odds unit suites | Dedicated isolated DB/Redis only if needed | Production contracts pass | Stop on external provider calls |
| 9. Match API tests | `tests/test_api.py` | Verified test DB and Redis isolation | Match API regression suite passes | Inspect only test-local failures |
| 10. League focused tests | League read/cache/API tests | Verified isolated DB/Redis | 81 prior focused tests pass independently | Stop on application DB fallback |
| 11. Combined regression suite | Match + League focused suites | Both isolated | No relationship failures | Capture exact test selection |
| 12. Full suite | Repository suite | Verified isolated test DB/Redis | Run after all earlier stages | Stop on any mutation or isolation ambiguity |

## 10. Phased Implementation Plan

### Phase 1 - H2H test corrections

**Files:** `tests/test_api.py`.

**Tasks**

1. Update six mock locations and 22 parameterized cases to `(match, db)`.
2. Retain boolean return contract.
3. Retain the existing async fake function and correct patch target.
4. Do not alter `_has_h2h_available` or `H2HService`.

**Acceptance**

- No `TypeError` from mock argument counts.
- Event availability assertions continue to pass for DB-hit, fallback, and
  empty-fallback cases.
- H2H mock calls receive the actual `match` object.

**Risk:** low. No production code should change.

### Phase 2 - Stored-H2H fixture correction

**File:** `tests/test_api.py`.

**Tasks**

1. Replace the incomplete match identity fixture or patch normalized H2H at
   the smallest correct boundary.
2. If using real normalized H2H, add `provider="api-football"` and provider-backed
   team identities to the fake model/data chain.
3. Supply a contract-compatible normalized H2H payload.
4. Preserve the endpoint `has_h2h=true` assertion.

**Acceptance**

- The test succeeds only with a valid H2H identity and available payload.
- It fails if provider/team identity is missing.

**Risk:** medium if repository/Redis behavior is mocked incompletely.

### Phase 3 - Cross-season fixture correction

**File:** `tests/test_api.py`.

**Tasks**

1. Replace the fifth-call and SQL-string branches with model/entity-aware query
   dispatch.
2. Patch Event fallback deterministically.
3. Patch H2H/odds or return deterministic values.
4. Recreate the mismatch with `match.season=2026` and
   `league_obj.season=2010`.
5. Assert false standings and preserve status 200.

**Acceptance**

- No Redis-dependent call count.
- No query string matching.
- The result remains false when 2026 standings are absent.

**Risk:** medium. The test must exercise the production league-season join,
not merely a superficial false result.

### Phase 4 - Focused verification

Execution is not authorized until the isolated environment is established.

Sequence:

1. Four direct H2H unit cases.
2. 18 parameterized H2H cases.
3. Both fixture tests.
4. Match availability/H2H/standings modules.
5. League current-season focused tests.
6. Combined Match/League suite.
7. Full suite only after isolation and earlier stages pass.

### Phase 5 - Final review

- Review `git diff` and `git status`.
- Confirm only `tests/test_api.py` changed for test fixes and the plan report
  remains documentation-only in this planning stage.
- Verify no assertion was deleted or weakened.
- Confirm no League or H2H production code changed unless a separate runtime
  defect is proven.
- Record exact pass/fail counts and skipped tests.

## 11. Exact Files and Test Functions Expected to Change

### Test file

**[tests/test_api.py](../tests/test_api.py)**

Expected test updates:

- `test_has_events_db_row_exists_sets_true_without_fallback_call`
- `test_has_events_db_empty_and_fallback_payload_sets_true`
- `test_has_events_db_empty_and_api_events_sets_true`
- `test_has_events_db_empty_and_no_events_sets_false`
- `test_has_events_uses_event_service_fallback_for_all_statuses`
- `test_has_events_returns_false_when_event_service_fallback_is_empty_for_all_statuses`
- `test_finished_match_availability_flags_persist_with_stored_data`
- `test_finished_match_has_standings_does_not_cross_seasons`

### Production files

No production file is currently justified for correction.

Potential production files must remain untouched until independent evidence
exists:

- [app/api/matches.py](../app/api/matches.py)
- [app/services/h2h_service.py](../app/services/h2h_service.py)
- [app/services/football.py](../app/services/football.py)
- [app/services/league_structure_resolver.py](../app/services/league_structure_resolver.py)
- [app/services/league_read_service.py](../app/services/league_read_service.py)

## 12. Risk Assessment

| Risk | Severity | Mitigation |
|---|---|---|
| Tests access application PostgreSQL | High | Positive test URL verification; stop if fallback is possible |
| Tests access shared Redis | High | Redis fake/dedicated DB; patch Event cache reads |
| Fixture correction hides H2H integration defects | Medium | Prefer contract-compatible patching, then add an identity integration test |
| SQL fake no longer models join | Medium | Entity-aware fake and assert production SQL in a focused repository test |
| Updating every mock manually misses occurrences | Medium | Search all `_has_h2h_available` patches after edits |
| Production behavior changed for a test-only issue | High | Do not change production code in implementation Phase 1-3 |
| League current-season change is falsely blamed | Medium | Run isolated League and Match suites separately before combined regression |
| Historical test file cannot be compared | Medium | Record unavailable baseline explicitly; do not claim pre-existing |

## 13. Acceptance Criteria

The implementation will be acceptable only if:

- All 22 H2H mock cases call `_has_h2h_available` with the current
  `(match, db)` contract.
- The two fixture assertions have deterministic, isolated setup.
- No test or assertion is deleted or weakened solely to pass.
- No provider, database, migration, Redis, Docker, or sync mutation occurs
  during test verification.
- The stored-H2H test proves valid provider/team identity and available H2H.
- The cross-season test proves the league-season join and no cross-season
  standings fallback.
- League focused tests still pass.
- Match API and relevant service regressions pass.
- Full suite is run only after positive isolation and report exact counts.
- `git diff` and `git status` confirm no unrelated changes.
- Production source remains unchanged unless a genuine reproduction proves a
  production defect.

## 14. Rollback Strategy

Test-only fixes:

- Revert only the changed test hunks in `tests/test_api.py`.
- Do not reset or checkout unrelated work.
- Restore no database or Redis state because the implementation should not
  mutate it.
- Re-run individual tests if needed to verify the rollback reproduces the
  prior evidence.

If a fixture correction exposes a real production defect:

- Stop test modification.
- Record the exact failing test, traceback, and data path.
- Use a separate implementation decision and approval.
- Do not add a production workaround solely for the test.

No migration, cache invalidation, Docker rebuild, or database cleanup is
required for this test-fix plan.

## 15. Unresolved Questions and Evidence Gaps

- The original pytest XML/JSON/tracebacks for the 24 failures are unavailable.
- Exact historical failure dates relative to the League implementation cannot
  be proven.
- The test file is ignored, and `HEAD` does not contain a usable historical
  baseline.
- No isolated test database or Redis instance was verified.
- The previous full-run 24-failure count has not been independently reproduced.
- The exact production test output for each two-argument mock mismatch is not
  recorded.
- The two fixture failures need isolated runtime reproduction before
  classification can be upgraded from probable to confirmed.
- No virtual environment or standard test environment file was found.

## 16. Final Recommendation

Proceed with implementation approval only for test-fixture repairs:

1. Confirm 22 stale H2H mock signatures in `tests/test_api.py`.
2. Build an identity-complete H2H fixture for the stored-data test.
3. Replace the cross-season call-count/SQL-string fixture with entity-aware,
   Redis-isolated setup.
4. Run only after positively verifying isolated PostgreSQL and Redis.

Do not change production League or Match behavior during this fix unless a
separate isolated reproduction establishes a genuine defect.
