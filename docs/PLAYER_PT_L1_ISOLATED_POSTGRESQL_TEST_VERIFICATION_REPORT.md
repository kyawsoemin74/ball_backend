# PT-L1 Isolated PostgreSQL Test Verification Report

**Report date:** 2026-12-14
**Mode:** Read-only environment verification
**Final verdict:** **ISOLATED TEST VERIFICATION BLOCKED**

## 1. Objective and Scope

This report verifies whether the approved PT-L1 regression tests can be run
against a genuinely isolated PostgreSQL test environment.

The task was limited to:

- inspecting the existing test architecture;
- verifying the isolated test container, databases, owners, roles, and Redis;
- checking the current process environment without printing secrets;
- inspecting test fixture cleanup behavior;
- creating this report.

No test was executed. No credential was rotated. No database, container,
volume, source file, migration, or Git state was modified.

## 2. Documents and Configuration Inspected

Reviewed:

- `docs/PLAYER_PT_L1_MIGRATION_GIT_INTEGRATION_RESOLUTION_DESIGN.md`
- `docs/PLAYER_PT_L1_MIGRATION_GIT_INTEGRATION_IMPLEMENTATION_PLAN.md`
- `docs/PLAYER_PT_L1_MIGRATION_GIT_INTEGRATION_IMPLEMENTATION_REPORT.md`
- `docs/PLAYER_DUPLICATE_BOOTSTRAP_BYPASS_MIGRATION_ROOT_CAUSE_AUDIT.md`
- `isolated_test_guard.py`
- `docker-compose.match-test.yml`
- `pytest.ini`
- the five approved PT-L1 test modules listed in this task.

The test guard is enabled by `pytest.ini` with:

```text
addopts = -p isolated_test_guard
```

## 3. PostgreSQL Container and Database Identity

### Isolated test container

Verified from Docker labels and port mappings:

| Property | Verified value |
|---|---|
| Compose project | `fover_match_test` |
| PostgreSQL service | `postgres` |
| PostgreSQL container | `fover_match_test-postgres-1` |
| Image | `postgres:15-alpine` |
| Host binding | `127.0.0.1:55432` |
| Server port | `5432` |
| Volume | `fover_match_test_postgres_data` |
| Network | `fover_match_test_network` |
| State | running and healthy |

The test Redis container is:

| Property | Verified value |
|---|---|
| Compose project | `fover_match_test` |
| Redis service | `redis` |
| Redis container | `fover_match_test-redis-1` |
| Host binding | `127.0.0.1:56379` |
| Server port | `6379` |
| State | running and healthy |

Production containers were visible in the Docker process list:

- `fover_postgres`
- `fover_api`
- `fover_worker`
- `fover_redis`

They were not connected to or modified.

### Database identity

Read-only PostgreSQL queries verified:

| Database | Owner | Current query role | Server port |
|---|---|---|---|
| `fover_match_test` | `fover_match_test` | `fover_match_test` | `5432` |
| `fover_transfer_audit_test` | `fover_transfer_audit_test` | `fover_match_test` for catalog inspection | `5432` |
| `fover_injury_audit_test` | `fover_injury_audit_test` | catalog inspection only | `5432` |

The test database is separate from the Production container/project and is
bound only to the loopback host port `55432`.

## 4. Test Role and Permission Verification

Read-only role checks verified:

| Role | Superuser | CREATEDB | CREATEROLE | Replication | BYPASSRLS |
|---|---:|---:|---:|---:|---:|
| `fover_match_test` | true | true | true | true | true |
| `fover_transfer_audit_test` | false | false | false | false | false |
| `fover_injury_audit_test` | false | false | false | false | false |

`fover_match_test` is the dedicated test container's bootstrap role and is
appropriately privileged for the test container.

`fover_transfer_audit_test` is:

- the database owner;
- non-superuser;
- non-createdb;
- non-createrole;
- non-replication;
- non-bypass-RLS;
- able to CONNECT, CREATE, and TEMPORARY on its database;
- able to USAGE and CREATE on the `public` schema.

The audit-role password hash exists in PostgreSQL, but the approved plaintext
password is not available in the current process or retained credential source.
No password was printed or recovered.

## 5. Environment Variable Availability

Current process values were checked without printing values:

| Variable | State |
|---|---|
| `APP_ENV` | UNSET |
| `DATABASE_URL` | UNSET |
| `TRANSFER_AUDIT_TEST_DATABASE_URL` | UNSET |
| `INJURY_AUD02_TEST_DATABASE_URL` | UNSET |
| `REDIS_URL` | UNSET |
| `TEST_POSTGRES_PASSWORD` | UNSET |
| `TEST_DATABASE_URL` | UNSET |
| `SCHEDULER_ENABLED` | UNSET |
| `SQUAD_AUTO_SYNC_ENABLED` | UNSET |

The test container's `POSTGRES_PASSWORD` variable exists, but it is not an
approved process credential source for the audit-role URLs. The temporary
audit-role passwords documented by prior setup reports are not retained.

The test guard requires:

- `APP_ENV=test`;
- explicit `DATABASE_URL`;
- explicit `TRANSFER_AUDIT_TEST_DATABASE_URL`;
- explicit `INJURY_AUD02_TEST_DATABASE_URL`;
- explicit `REDIS_URL`;
- `SCHEDULER_ENABLED=false` or `0`;
- `SQUAD_AUTO_SYNC_ENABLED=false` or `0`;
- `TEST_DATABASE_URL` unset.

The current process cannot satisfy these requirements.

## 6. Redis Isolation Verification

Read-only Redis checks against the test container returned:

```text
PING => PONG
DB 15 INFO keyspace => no populated keyspace
```

The test Redis container uses the loopback host mapping
`127.0.0.1:56379` and the test Compose project/network.

The current process does not have `REDIS_URL`, so the test guard cannot
verify the effective application Redis clients or run its temporary-key
round-trip check.

## 7. `isolated_test_guard.py` Result

**NOT RUN — isolated test environment is not configured.**

Source inspection confirms the guard would fail before test collection:

1. `APP_ENV` is not explicitly `test`.
2. Audit database URLs are missing.
3. `DATABASE_URL` is missing.
4. Scheduler flags are missing.
5. `REDIS_URL` is missing.

No guard bypass or weakening was attempted.

## 8. Test Fixture and Cleanup Inspection

The requested test modules were inspected for database targeting and cleanup.

### Unit/static modules

- `tests/test_squad_membership_sync.py`
- `tests/test_squad_auto_sync_service.py`
- `tests/test_squad_auto_sync_migration.py`

These use fakes or importlib migration loading and do not create a database
connection in the test body.

### PostgreSQL modules

- `tests/test_player_team_transfer_full_service_postgresql.py`
- `tests/test_player_team_transfer_concurrency_postgresql.py`

Both:

- read `TRANSFER_AUDIT_TEST_DATABASE_URL`;
- raise if the URL is missing at module-level setup;
- validate the database path is `fover_transfer_audit_test`;
- assert `SELECT current_database()` is
  `fover_transfer_audit_test`;
- create fixture rows with unique provider IDs or UUID-derived suffixes;
- perform cleanup in `finally` blocks.

Cleanup deletes fixture-owned:

- transfer evidence;
- memberships;
- sync-state rows;
- Players;
- Teams.

The PostgreSQL tests did not run, so cleanup behavior was source-inspected only.

## 9. Exact Tests Executed

No test was executed.

| Test module | Tests executed | Passed | Failed | Skipped |
|---|---:|---:|---:|---:|
| `test_squad_membership_sync.py` | 0 | 0 | 0 | 0 |
| `test_squad_auto_sync_service.py` | 0 | 0 | 0 | 0 |
| `test_squad_auto_sync_migration.py` | 0 | 0 | 0 | 0 |
| `test_player_team_transfer_full_service_postgresql.py` | 0 | 0 | 0 | 0 |
| `test_player_team_transfer_concurrency_postgresql.py` | 0 | 0 | 0 | 0 |

The test guard was not invoked.

## 10. Read-Only Database Integrity Verification

The following read-only SQL was executed against
`fover_transfer_audit_test` using the dedicated test container.

```sql
SELECT 'identity',
       current_database(),
       current_user,
       inet_server_port(),
       pg_get_userbyid(d.datdba)
FROM pg_database AS d
WHERE d.datname = current_database();

SELECT 'alembic_version', version_num FROM alembic_version;

SELECT 'digest_column', column_name, data_type, is_nullable
FROM information_schema.columns
WHERE table_schema = 'public'
  AND table_name = 'team_squad_sync_state'
  AND column_name IN (
      'last_accepted_snapshot_digest',
      'snapshot_digest_version'
  )
ORDER BY column_name;

SELECT 'digest_constraint', conname, pg_get_constraintdef(oid)
FROM pg_constraint
WHERE conrelid = 'public.team_squad_sync_state'::regclass
  AND conname = 'ck_team_squad_sync_state_digest_version';

SELECT 'membership_unique_index', indexname, indexdef
FROM pg_indexes
WHERE schemaname = 'public'
  AND indexname = 'uq_player_team_membership_one_current';

SELECT 'counts',
       (SELECT count(*) FROM players),
       (SELECT count(*) FROM teams),
       (SELECT count(*) FROM player_team_memberships),
       (SELECT count(*) FROM player_team_transfer_evidence),
       (SELECT count(*) FROM team_squad_sync_state);

SELECT 'duplicate_current_memberships', count(*)
FROM (
    SELECT provider, player_id
    FROM player_team_memberships
    WHERE is_current IS TRUE
    GROUP BY provider, player_id
    HAVING count(*) > 1
) AS duplicate_groups;

SELECT 'duplicate_pending_evidence', count(*)
FROM (
    SELECT provider, player_id
    FROM player_team_transfer_evidence
    WHERE status = 'PENDING'
    GROUP BY provider, player_id
    HAVING count(*) > 1
) AS duplicate_groups;

SELECT 'dangling_evidence', count(*)
FROM player_team_transfer_evidence AS evidence
LEFT JOIN players AS player
  ON player.player_id = evidence.player_id
LEFT JOIN teams AS old_team
  ON old_team.team_id = evidence.old_team_id
LEFT JOIN teams AS new_team
  ON new_team.team_id = evidence.new_team_id
LEFT JOIN player_team_memberships AS old_membership
  ON old_membership.player_team_membership_id =
     evidence.old_membership_id
LEFT JOIN player_team_memberships AS new_membership
  ON new_membership.player_team_membership_id =
     evidence.new_membership_id
WHERE player.player_id IS NULL
   OR (evidence.old_team_id IS NOT NULL
       AND old_team.team_id IS NULL)
   OR (evidence.new_team_id IS NOT NULL
       AND new_team.team_id IS NULL)
   OR (evidence.old_membership_id IS NOT NULL
       AND old_membership.player_team_membership_id IS NULL)
   OR (evidence.new_membership_id IS NOT NULL
       AND new_membership.player_team_membership_id IS NULL);

SELECT 'invalid_timestamp_generation', count(*)
FROM player_team_transfer_evidence
WHERE first_observed_at > last_observed_at
   OR (expires_at IS NOT NULL
       AND expires_at < last_observed_at)
   OR (confirmed_at IS NOT NULL
       AND confirmed_at < first_observed_at)
   OR (cancelled_at IS NOT NULL
       AND cancelled_at < first_observed_at)
   OR (rejected_at IS NOT NULL
       AND rejected_at < first_observed_at)
   OR (team_b_first_generation IS NOT NULL
       AND team_b_last_generation IS NOT NULL
       AND team_b_first_generation > team_b_last_generation)
   OR (team_a_first_omission_generation IS NOT NULL
       AND team_a_confirmation_generation IS NOT NULL
       AND team_a_first_omission_generation >
           team_a_confirmation_generation);

SELECT 'invalid_digest_pairs', count(*)
FROM team_squad_sync_state
WHERE (last_accepted_snapshot_digest IS NULL) <>
      (snapshot_digest_version IS NULL)
   OR snapshot_digest_version <= 0;
```

Results:

| Check | Result |
|---|---|
| Database identity | `fover_transfer_audit_test` |
| Alembic revision | `20261213_pt_l1_snapshot` |
| Digest columns | Both present, nullable |
| Digest-version check | Present and valid |
| Unique membership index | Present |
| Players/Teams/memberships/evidence/sync-state rows | 0/0/0/0/0 |
| Duplicate current memberships | 0 |
| Duplicate pending evidence | 0 |
| Dangling evidence | 0 |
| Invalid timestamp/generation relationships | 0 |
| Invalid digest/version pairs | 0 |

The database was empty at inspection time. These checks verify the current
schema and empty-data integrity, not test execution or fixture cleanup.

## 11. Failures and Root Causes

No test failure occurred because no test was run.

The verification blocker is environment configuration:

1. Required process variables are unset.
2. The approved audit-role plaintext passwords are unavailable.
3. The test guard cannot establish database identities or Redis connectivity.
4. The current process cannot construct the required test URLs safely.

The test container and database identities are verified, but the guard's
authentication and effective-client checks cannot be performed without the
approved credentials.

## 12. Changes Made to Test Configuration

No test configuration was changed.

No environment variable was set.
No credential was generated or rotated.
No container was restarted or recreated.
No database was modified.
No volume was removed or recreated.

## 13. Changes Explicitly Not Made

- No Production `.env` or credential was read.
- No Production database or Redis target was contacted.
- No shared application database was selected.
- No test guard was disabled or weakened.
- No migration was executed.
- No application source was modified.
- No migration file was modified.
- No new migration was created.
- No Git staging or commit occurred.
- No Docker container or volume was changed.

## 14. Remaining Verification Gaps

1. The test guard was not run.
2. PostgreSQL tests were not executed.
3. Test counts and pass/fail results are unavailable.
4. Runtime transaction rollback/retry behavior remains unverified.
5. Runtime digest persistence and duplicate-generation behavior remain
   unverified.
6. Test fixture cleanup after execution remains unverified.
7. The approved audit-role credentials are unavailable.
8. Current Production migration state remains `NOT VERIFIED`.

## 15. Final Disposition

**ISOLATED TEST VERIFICATION BLOCKED**

The isolated test container, database owners, audit role privilege flags,
database names, Redis container, and current transfer-audit schema/integrity
were independently verified read-only.

The required test process environment and audit-role credentials are absent.
The test guard cannot be satisfied safely. Therefore, pytest was not run and
no test result is claimed.
