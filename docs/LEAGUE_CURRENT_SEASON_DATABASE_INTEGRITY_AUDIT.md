# League Current-Season Database Integrity Audit

## Verdict: PASS WITH GAPS

The local Docker PostgreSQL snapshot has no duplicate or invalid current-season
records. However, the schema does **not** enforce one current season per league.
The read service detects duplicates and fails requests, but writes can still
create ambiguous state. A partial unique index on `league_id` for rows where
`current IS TRUE` is warranted after the same preflight is run against the
target production database. Production data was not available or queried, so
the migration is not yet proven safe to apply.

## Scope and evidence limits

- Database evidence below is from the active local Docker container
  `fover_postgres` and database `fover_db`, not production.
- Queries ran inside `BEGIN TRANSACTION READ ONLY` and ended with `ROLLBACK`.
- No migration, synchronization, data write, cache operation, or service restart
  was performed.
- Current DB revision is `20261202_squad_auto_sync`; read-only Alembic graph
  inspection reports the same single head.
- The current-season source changes are present as pre-existing worktree
  changes; this audit did not modify them.

## Schema and constraints

The ORM model is
[LeagueSeason](../app/models/league_season.py#L8); the original table migration
is [f7a8b9c0d1e2](../alembic/versions/f7a8b9c0d1e2_create_league_seasons_table.py#L18).

| Column | PostgreSQL type | Nullability / definition |
|---|---|---|
| `id` | integer | Primary key, not null |
| `league_id` | integer | Not null; FK to `leagues(league_id)` |
| `season` | varchar(20) | Not null |
| `provider` | varchar(50) | Nullable |
| `provider_id` | varchar(100) | Nullable |
| `start_date` | timestamptz | Nullable |
| `end_date` | timestamptz | Nullable |
| `current` | boolean | Nullable |
| `created_at` | timestamptz | Not null, default `now()` |
| `updated_at` | timestamptz | Not null, default `now()` |

The table has a primary key on `id`, FK `fk_league_seasons_league_id`, and
unique constraint `uq_league_seasons_league_id_season` on
`(league_id, season)`. Existing indexes cover `id`, `league_id`, and `season`,
plus the primary-key and composite unique indexes. There is no unique constraint
or partial unique index on current rows, and no check constraint limiting
`current` to one true row per league. The `(league_id, season)` uniqueness
allows multiple different season rows for the same league to be current.

Because `start_date` and `end_date` are PostgreSQL timestamp columns, malformed
date text cannot persist in these columns; PostgreSQL rejects it on write.
`season` is unconstrained text, so invalid season strings can persist unless
application validation rejects them.

## Local database snapshot

Read-only query results:

| Check | Result |
|---|---:|
| `league_seasons` rows | 70 |
| `current IS TRUE` | 5 |
| `current IS FALSE` | 65 |
| `current IS NULL` | 0 |
| Leagues with at least one current row | 5 |
| Leagues with multiple current rows | 0 |
| Noncanonical/nonpositive season values | 0 |
| Current rows with `start_date > end_date` | 0 |
| Orphaned `league_id` rows | 0 |

All five current records have season `2026`:

| Record ID | League ID | League | Season | Start | End |
|---:|---:|---|---:|---|---|
| 11115 | 1293 | Premier League | 2026 | 2026-08-21 | 2027-05-30 |
| 12569 | 1295 | Serie A | 2026 | 2026-08-22 | 2027-05-30 |
| 11495 | 1338 | Persha Liga | 2026 | 2026-07-24 | 2027-06-03 |
| 13144 | 1421 | J2 League | 2026 | 2026-08-08 | 2027-05-23 |
| 1908 | 1689 | UEFA Nations League | 2026 | 2026-09-24 | 2027-03-30 |

These are local-development facts only. They do not establish production
cleanliness.

## Current-season read integrity

The approved API path uses
[LeagueSeasonRepository.list_current_by_league_ids](../app/repositories/league_season_repository.py#L12),
which returns every row marked true for the requested leagues. The shared
[LeagueReadService.get_current_seasons](../app/services/league_read_service.py#L55)
groups them, raises `MULTIPLE_CURRENT_SEASONS` before selecting a row when
count > 1, and validates the single row's season and dates. The common handler
logs diagnostics and returns HTTP 500 with a stable error code
([main.py:85](../app/main.py#L85)).

This read-time behavior is a detection and containment measure; it does not
prevent a duplicate from being written. A separate legacy resolver remains:
[LeagueSeasonRepository.get_current_season](../app/repositories/league_season_repository.py#L42)
orders current rows by `updated_at` and limits to one, and
[LeagueSeasonService.resolve_current_season](../app/services/league_season_service.py#L21)
falls back to the first season when none is current. No in-repository call site
for this legacy resolver was found, but it would hide duplicates or return a
historical season if used.

## Season write paths

### Manual League Master sync — active route

`POST /api/leagues/sync` enters
[api/leagues.py:141](../app/api/leagues.py#L141), acquires the transaction-scoped
`league:all` advisory lock, commits on success, and rolls back on failure
([api/leagues.py:148](../app/api/leagues.py#L148),
[resource_lock.py:42](../app/services/resource_lock.py#L42)).
`LeagueSyncService.sync_all_leagues` calls
`LeagueSeasonSyncService.sync_league_seasons` for each included league
([league_sync_service.py:258](../app/services/league_sync_service.py#L258),
[league_sync_service.py:332](../app/services/league_sync_service.py#L332)).

`sync_league_seasons` validates the provider list before issuing its upserts
and rejects more than one `current: true` in that single payload
([league_season_sync_service.py:42](../app/services/league_season_sync_service.py#L42),
[league_season_sync_service.py:91](../app/services/league_season_sync_service.py#L91)).
It does not deactivate database rows omitted from the payload. Missing/empty
`seasons` becomes an empty list and causes no season upserts. Therefore, a
previously-current row can remain true if a later incomplete provider payload
omits it while another row is marked current.

The route lock serializes this one global manual-sync entry point. It is not a
database uniqueness rule and is not shared by every caller capable of writing
season rows.

### Fixture sync — active, non-authoritative season upsert

At [fixture_sync_service.py:587](../app/services/fixture_sync_service.py#L587),
fixture sync calls `upsert_season` without a `current` argument, so the default
is `None` ([league_season_sync_service.py:144](../app/services/league_season_sync_service.py#L144)).
For a new row this can store `current = NULL`; on conflict, the repository
omits `current` from the update when the incoming value is not a Boolean
([league_season_repository.py:57](../app/repositories/league_season_repository.py#L57)).
That preserves an existing current flag and does not itself activate or
deactivate a season.

Fixture processing uses per-fixture savepoints
([fixture_sync_service.py:81](../app/services/fixture_sync_service.py#L81),
[fixture_sync_service.py:550](../app/services/fixture_sync_service.py#L550))
and has outer commit/rollback paths at
[fixture_sync_service.py:979](../app/services/fixture_sync_service.py#L979)
and [fixture_sync_service.py:988](../app/services/fixture_sync_service.py#L988).
Its fixture/resource locks are not the `league:all` lock.

### Player Master rebuild — callable service, no in-repository trigger found

`PlayerMasterRebuildService.resolve_scope(persist=True)` calls the same season
sync service when persisting provider details
([player_master_rebuild_service.py:133](../app/services/player_master_rebuild_service.py#L133),
[player_master_rebuild_service.py:176](../app/services/player_master_rebuild_service.py#L176)).
Repository-wide search found no API or scheduler call site for this class. If
invoked by an external caller, it does not acquire the manual `league:all`
lock; its caller controls the transaction.

### Upsert semantics and transaction boundary

`LeagueSeasonRepository.upsert_one` uses PostgreSQL `ON CONFLICT` on
`(league_id, season)` and updates `current` only when the incoming value is a
Boolean ([league_season_repository.py:52](../app/repositories/league_season_repository.py#L52)).
This prevents duplicate season identities, but it does not serialize or
constrain two different season rows that are both marked true.

The normal manual route's transaction is atomic across its work and rolls back
on exceptions. That does not protect against partial provider coverage across
successful syncs, nor against writers that do not share its lock. Under the
observed PostgreSQL `READ COMMITTED` isolation, separate row upserts do not
provide a cross-row “exactly one current season” invariant.

## Database guard assessment

**The database currently does not protect against duplicate current seasons.**
The local snapshot contains none, but the schema permits them. The service-level
incoming-payload check is not sufficient because it does not examine omitted
existing rows and does not enforce the invariant across independent
transactions. The read service correctly turns detected ambiguity into HTTP
500, but that is after bad state exists.

### Recommendation

Add a partial unique index on `league_id` with predicate
`current IS TRUE`, after running a duplicate preflight against the actual target
database. This would allow any number of false or null rows while enforcing at
most one true row per league. Keep read-service duplicate detection as defense
in depth.

The repository already has a precedent for this pattern:
[20261117_player_team_membership_current_index.py:18](../alembic/versions/20261117_player_team_membership_current_index.py#L18)
checks for duplicates and aborts before creating a partial unique index.
Alembic currently reports one head, matching the local DB revision; no graph
blocker was found. This audit did not create or execute a migration.

Run this read-only preflight against production before proposing the migration:

```sql
SELECT league_id,
       COUNT(*) AS current_count,
       array_agg(id ORDER BY id) AS record_ids,
       array_agg(season ORDER BY season) AS seasons
FROM league_seasons
WHERE current IS TRUE
GROUP BY league_id
HAVING COUNT(*) > 1;
```

If it returns any rows, stop deployment and obtain separate authorization for
reviewed data repair; do not make index creation silently choose or delete a
season. Production row count, duplicate state, lock impact, and migration
execution strategy remain unverified.

## Final assessment

- Local database state: **clean in the inspected snapshot**.
- Schema-level uniqueness of current season: **absent**.
- Application read-time duplicate detection: **present in the approved API
  paths**.
- Write-time cross-row protection: **absent**.
- Partial unique index: **warranted, conditional on production preflight and
  separately approved migration**.
- Production database integrity: **unknown**.

Overall verdict: **PASS WITH GAPS**.
