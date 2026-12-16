# API Usage Migration History Forensic Report

**Investigation target:** `20261215_api_usage_tracking`  
**Database:** `fover_db`  
**Investigation mode:** Read-only database, Docker, Git, log, history, and source inspection  
**Report date:** 2026-12-15

## A. Executive Summary

The target migration is **confirmed present in the current project database**:

- `fover_db` is at Alembic revision `20261215_api_usage_tracking`.
- `public.provider_request_events` exists.
- The live table has 31 columns and the migration/model constraints and indexes
  match.
- The table owner is database role `user`.

The historical execution record is **not established**:

- No exact migration execution timestamp was recovered.
- No direct evidence identifies the process that executed Alembic.
- No direct evidence identifies the historical PostgreSQL session role or human
  operator.
- No evidence establishes repeated execution or a failed/interrupted attempt.
- API/Worker startup does not invoke Alembic.
- Docker Compose does not invoke Alembic.
- The CI workflow contains an Alembic upgrade command, but available workflow
  history has no run on 2026-12-15 and no run proving this migration.
- Shell history contains repeated `alembic upgrade head` commands, but no
  target revision, timestamp, target database, exit code, or result.

The earliest application evidence that the table existed is the first
`provider_request_events.created_at` value:

`2026-12-14 18:52:42.152693 UTC`

That timestamp proves the table existed by then; it does **not** prove the
exact migration DDL execution timestamp.

The current database container was created later, at
`2026-12-15T06:12:40.154865225Z`, and started at
`2026-12-15T06:12:41.111332873Z`. The database volume was reused. Therefore,
the current container's logs cannot contain the migration execution that
created the table.

## B. Database Identity

### Confirmed current identity

| Item | Evidence |
|---|---|
| Database | `fover_db` |
| Current database role | `user` |
| Database owner | `user` |
| PostgreSQL version | 15.19 |
| PostgreSQL container | `fover_postgres` |
| Container image | `postgres:15-alpine` |
| Compose database host | `postgres` |
| Compose database port | `5432` |
| Alembic revision | `20261215_api_usage_tracking` |
| Target table | `public.provider_request_events` |
| Table owner | `user` |
| Table columns | 31 |
| Row count at inspection | 90, mutable during the investigation |

The database was queried through the running `fover_postgres` container using
read-only `SELECT` statements. No mutation, Alembic command, or database
administration command was executed.

The current database role and table owner are both `user`. This is direct
evidence for the current database identity, but it is not direct evidence of
the historical session role that executed the migration.

### Table schema

The live table has the 31 fields defined by the migration and SQLAlchemy model.
The live constraints are:

- `ck_provider_request_events_attempt_number`
- `ck_provider_request_events_method`
- `ck_provider_request_events_outcome`
- `ck_provider_request_events_quota_status`
- `ck_provider_request_events_tracking_status`
- `ck_provider_request_events_trigger_type`
- `fk_provider_request_events_retry_of`
- `provider_request_events_pkey`

The live indexes are:

- `ix_provider_request_events_logical_operation`
- `ix_provider_request_events_provider_started`
- `ix_provider_request_events_started_endpoint`
- `ix_provider_request_events_started_origin`
- `ix_provider_request_events_started_outcome`
- `provider_request_events_pkey`

The live schema matches the target migration and model. This strongly supports
that the migration's DDL was applied, rather than merely stamped.

## C. Evidence Inventory

### C.1 Direct database evidence

**CONFIRMED**

- Current database name and role.
- Current Alembic revision.
- Table existence, owner, columns, constraints, and indexes.
- Current row count and event field values.
- Current PostgreSQL logging settings.

**Limitation:** PostgreSQL catalogs do not retain a table creation timestamp or
historical migration session identity.

### C.2 Existing project reports

**STRONGLY SUPPORTED**

- `docs/API_USAGE_MIGRATION_REVISION_VERIFICATION_REPORT.md` recorded the
  project database at `20261213_pt_l1_snapshot` before the target migration.
- `docs/API_USAGE_PHASE_3_DATABASE_INTEGRATION_VERIFICATION_REPORT.md`
  recorded `fover_db` at `20261215_api_usage_tracking` with 9 rows.

Both reports have a verification date of 2026-12-15 but no exact time.

**Limitation:** The reports are secondary evidence and do not record the
Alembic command, database URL, process, actor, exit code, or exact timestamp.

### C.3 PostgreSQL and container logs

**CONFIRMED LIMITATION**

- `logging_collector` is `off`.
- `log_statement` is `none`.
- `log_connections` is `off`.
- `log_disconnections` is `off`.
- `log_duration` is `off`.
- `log_min_duration_statement` is `-1`.
- No PostgreSQL log directory exists in the current data directory.
- Current `docker logs fover_postgres` contains only the current container's
  database startup/shutdown messages.
- No target migration, `alembic_version`, `CREATE TABLE`, or
  `provider_request_events` DDL appears in current container logs.

The absence of a log entry is not proof that the migration did not occur.
The logging configuration did not retain historical DDL.

### C.4 Docker evidence

**CONFIRMED**

- Current PostgreSQL container created:
  `2026-12-15T06:12:40.154865225Z`
- Current PostgreSQL container started:
  `2026-12-15T06:12:41.111332873Z`
- Current container restart count: 0
- PostgreSQL volume `fover_backend_postgres_data` created:
  `2026-09-20T08:29:35Z`
- API container started:
  `2026-12-15T06:12:52.306142417Z`
- Worker container started:
  `2026-12-15T06:12:52.547252206Z`

The current PostgreSQL container reused the existing volume. It did not
create the database from scratch.

### C.5 Git evidence

**CONFIRMED**

- Current branch: `old-working`.
- The target migration file is untracked.
- No Git commit or Git author is associated with the target migration file.
- No Git history entry exists for the target migration path.
- The target migration file is not staged or modified in a tracked file.

**Limitation:** Git authorship cannot identify the database migration
executor. The target migration file has no Git commit evidence at all.

### C.6 Shell and Agent history

**CONFIRMED LIMITATION**

- PowerShell history contains repeated `alembic upgrade head` commands.
- It does not contain `20261215_api_usage_tracking`.
- It does not contain an exact target revision command.
- It has no command timestamps, target database, exit code, or result.
- The available Agent-session attachment data contains the current forensic
  request, but no historical migration command transcript.

### C.7 CI/CD evidence

**CONFIRMED**

- `.github/workflows/docker-compose-up.yml` contains
  `python -m alembic upgrade head`.
- The workflow is active.
- Available workflow runs have no run on 2026-12-15.
- The latest available runs are from 2026-08-27 or earlier.
- No available run proves that this target migration was executed.

This is evidence of capability, not execution.

## D. Migration Timeline

All timestamps are normalized to UTC.

| Timestamp | Evidence source | Event | Confidence | Limitation |
|---|---|---|---|---|
| 2026-09-20 08:29:35Z | Docker volume metadata | PostgreSQL volume `fover_backend_postgres_data` created | CONFIRMED | Not migration execution |
| 2026-12-14 18:52:26.996743Z | Database event row | First recorded scheduled `/fixtures` request started | CONFIRMED | Application event |
| 2026-12-14 18:52:42.152693Z | Database event row | First event row inserted; table existed by this time | CONFIRMED | Not exact migration timestamp |
| 2026-12-15 06:12:40.154865225Z | Docker inspect | Current PostgreSQL container created | CONFIRMED | Container recreation, not migration |
| 2026-12-15 06:12:41.111332873Z | Docker inspect | Current PostgreSQL container started | CONFIRMED | Container recreation, not migration |
| 2026-12-15 06:12:52Z | Docker inspect | API and Worker containers started | CONFIRMED | Startup did not invoke Alembic |
| 2026-12-15, exact time unknown | Existing revision verification report | Project database recorded at parent `20261213_pt_l1_snapshot` | STRONG | Date only; no exact time |
| 2026-12-15, exact time unknown | Existing Phase 3 database report | Project database recorded at target revision with 9 rows | STRONG | Date only; no command or exact time |
| Inspection time, exact time not used as historical evidence | Current database query | Current database at target revision with target table and 90 rows | CONFIRMED | Row count is mutable |

The migration execution occurred before the first event row was inserted,
because the table had to exist before the application could persist that row.
The exact DDL execution timestamp remains unknown.

## E. Execution Mechanism

### E.1 What is not supported

The following mechanisms are **not supported by direct evidence**:

- API startup.
- Worker startup.
- Docker Compose startup.
- Deployment automation.
- CI/CD workflow execution.
- A specific manual command.

### E.2 API and Worker startup

`app.main.lifespan()` configures provider-request persistence only. It does not
invoke Alembic.

`worker.py` configures provider-request persistence only. It does not invoke
Alembic.

The current API and Worker container commands are:

- API: `uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 4`
- Worker: `python worker.py`

Neither startup path can be the migration execution mechanism in the current
source and Compose configuration.

### E.3 Docker Compose

The PostgreSQL, API, and Worker services have no migration command or entrypoint
hook. The PostgreSQL container uses the standard `postgres` entrypoint.

### E.4 CI/CD

The workflow source contains `python -m alembic upgrade head`, but available
workflow runs do not include 2026-12-15 and do not prove execution of the target
revision.

### E.5 Manual execution

The repository contains `migrate.bat` and `migrate.sh` helpers that can run
`alembic upgrade head`. PowerShell history also contains repeated
`alembic upgrade head` commands.

This makes manual/direct Alembic execution a **POSSIBLE** explanation, but
there is no direct evidence that the target revision was part of a successful
command, which database was targeted, or when it ran.

**Final classification:** execution mechanism **UNKNOWN**.

## F. Execution Identity

The identities must remain separate.

| Identity | Finding | Classification |
|---|---|---|
| Git commit author | No Git commit exists for the target migration file | UNKNOWN |
| Current database role | `user` | CONFIRMED |
| Historical migration database role | Not recoverable from PostgreSQL catalogs/logs | UNKNOWN |
| Operating-system user | Not recoverable from the migration command history | UNKNOWN |
| Docker execution user | Current API/Worker containers run as `app`; PostgreSQL server process runs as `postgres` | CONFIRMED CURRENT STATE ONLY |
| CI/CD service account | No target workflow run evidence | UNKNOWN |
| Human operator | No command, timestamp, account, or exit-code evidence identifies a human | UNKNOWN |

The target table and `alembic_version` are owned by database role `user`.
This is **STRONGLY SUPPORTED** evidence that role `user` is the likely database
owner used for the migration, but it does not prove the historical session
identity because ownership could have been changed later.

**HUMAN EXECUTOR NOT IDENTIFIABLE FROM AVAILABLE EVIDENCE**

## G. PostgreSQL Log Findings

The current PostgreSQL settings do not record DDL:

- `log_statement = none`
- `log_connections = off`
- `log_disconnections = off`
- `log_duration = off`
- `log_min_duration_statement = -1`
- `logging_collector = off`

Current `docker logs fover_postgres` contains:

- Database system shutdown at `2026-12-14 19:03:12 UTC`
- Database system ready at `2026-12-15 06:12:41 UTC`

No target migration or DDL statement appears.

The current PostgreSQL container was started after the first event row was
inserted. Historical log coverage from the prior container is unavailable.

## H. Git and Deployment Findings

### Git

The target migration file is untracked. It therefore has no Git commit author,
commit timestamp, or change history.

The parent migration `20261213_pt_l1_snapshot` is present in the source graph
and its parent is `20261211_match_event_team_fk`.

### Deployment

The current Compose configuration uses the project database `fover_db` and
database role `user`. API and Worker startup configure persistence, not
migrations.

The migration helper scripts exist and can run `alembic upgrade head`, but
there is no evidence that the helper was invoked for this revision.

The CI workflow contains an upgrade command, but no available run proves this
migration was executed.

## I. Event Origin Findings

The prior Phase 3 database report recorded 9 rows, all with
`quota_measurement_status='UNKNOWN'`.

The current table was mutable at inspection and contained 90 rows. The earliest
9 current rows are:

- 3 logical operations.
- 3 attempts per logical operation.
- All originated from `scheduler`.
- All used `_sync_live_matches_job`.
- All had `trigger_type='SCHEDULED'`.
- All had `scheduler_job='sync_live_matches'`.
- All used `GET /fixtures`.
- All had `quota_measurement_status='UNKNOWN'`.
- All had `tracking_status='NORMAL'`.
- Outcomes were transport errors or timeouts.
- Attempt numbers were 1, 2, and 3.
- Retry parent IDs form a chain inside each logical operation.

The current table's full origin distribution is:

- `scheduler._sync_live_matches_job`, `sync_live_matches`: 58 rows.
- `scheduler._refresh_injuries_job`, `refresh_injuries`: 32 rows.

The current outcomes are:

- `TIMEOUT`: 60 rows.
- `TRANSPORT_ERROR`: 30 rows.

These rows are application persistence records, not migration DDL. They
confirm that the Worker scheduler persisted request attempts after the table
existed.

The exact 9-row set from the prior report cannot be independently recovered
as a historical snapshot. The earliest 9 current rows are consistent with the
previous snapshot and strongly support the scheduler origin, but exact
prior-row identity is not directly proven.

## J. Integrity Assessment

### J.1 Revision and schema consistency

**CONFIRMED**

- Current Alembic revision is target.
- The target table exists.
- 31 live columns match migration/model.
- Constraints match migration/model.
- Indexes match migration/model.
- Table owner is `user`.

### J.2 Migration transaction behavior

The migration creates the table and indexes in one Alembic upgrade. Alembic
reports PostgreSQL transactional DDL for the environment. The migration has
no explicit transaction or commit control.

This strongly supports transactional execution: a failure should roll back
the migration DDL. No direct historical transaction log is available.

### J.3 Repeated execution

**UNKNOWN**

The current `alembic_version` contains one target revision row. This proves
the current final revision but not the number of historical attempts.

No evidence establishes that the migration ran more than once.

### J.4 Failed or interrupted attempts

**UNKNOWN**

No target migration log, PostgreSQL DDL log, shell exit code, or Alembic
transaction record is available.

The existing `.tmp_alembic_upgrade.log` and
`.tmp_alembic_idempotence.log` contain unrelated migration activity and do
not establish a target migration failure.

### J.5 Manual stamping

**POSSIBLE, NOT CONFIRMED**

The current schema and revision match the migration, but no direct historical
evidence proves that the migration DDL ran. Manual stamping remains a
possible explanation, but it is not supported by evidence.

### J.6 Existing object/data impact

The migration creates a new table and indexes. The current live table is
consistent with that operation.

No evidence shows that existing application tables or records were changed by
the target migration.

## K. Unresolved Questions

The available evidence cannot answer:

1. What is the exact migration execution timestamp?
2. Which process executed `alembic upgrade`?
3. Was the command direct Alembic, a migration helper, CI/CD, or another
   process?
4. Which historical database role executed the migration?
5. Which operating-system user or human operator executed it?
6. Which exact database URL or host was used at execution time?
7. Was the migration executed once or more than once?
8. Was a prior attempt failed or interrupted?
9. Was the migration manually stamped?
10. What were the exact prior 9 event rows in the earlier report snapshot?

## L. Final Verdict

**INCONCLUSIVE — INSUFFICIENT HISTORICAL EVIDENCE**

The migration is confirmed present and schema-consistent in the current
`fover_db` database. The current revision and table state strongly support
that the migration was applied, but the exact execution time, process,
database role, and human actor cannot be established from available evidence.

The current PostgreSQL container was created after the first event row,
historical DDL logging was disabled, and no target migration command or CI run
is retained. The available evidence is insufficient to establish the complete
execution history.

## M. Recommended Next Action

The smallest safe next step is to preserve the current evidence and obtain
the prior execution audit record without rerunning the migration:

1. Retain the current `fover_db` volume and container logs.
2. Request the prior PostgreSQL container log/archive or deployment audit
   record from the operator who recreated the container.
3. Request the exact CI/CD run logs for any workflow that executed
   `python -m alembic upgrade head`.
4. Request the historical shell/terminal transcript with command, timestamp,
   database target, and exit code.

Do not rerun, downgrade, stamp, or modify the migration. No database mutation
is required to resolve the current state; only historical audit evidence can
resolve the execution timestamp and actor.
