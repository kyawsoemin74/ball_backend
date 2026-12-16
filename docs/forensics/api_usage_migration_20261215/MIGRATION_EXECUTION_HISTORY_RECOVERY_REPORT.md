# Migration Execution History Recovery Report

**Target database:** `fover_db`  
**Target migration:** `20261215_api_usage_tracking`  
**Evidence mode:** Read-only preservation and recovery  
**Report timestamp:** `2026-12-15 UTC`

## A. Executive Summary

Historical evidence was recovered and preserved, but the original migration execution remains unproven:

- No migration command containing the exact target revision was found.
- `alembic upgrade head` and `docker compose exec api alembic upgrade head` appear in retained PowerShell/Agent-adjacent history, but they have no timestamp, database target, command output, or exit code.
- No CI workflow run dated 2026-12-15 was found.
- Current `fover_db` confirms revision `20261215_api_usage_tracking` and table `public.provider_request_events`.
- The earliest confirmed application evidence is the first event `created_at` value, `2026-12-14 18:52:42.152693 UTC`; this proves the table existed then, not when migration DDL ran.
- PostgreSQL DDL logging was disabled and no historical PostgreSQL log archive is available.
- The current container recreated on 2026-12-15; its PostgreSQL log cannot contain pre-recreation migration DDL.

## B. Evidence Inventory

The complete artifact manifest is [EVIDENCE_MANIFEST.md](./EVIDENCE_MANIFEST.md).

Preserved evidence includes:

- Previous forensic and implementation reports.
- Migration source and migration helper scripts.
- Redacted Docker container/image metadata.
- Exported current Docker logs.
- Read-only PostgreSQL metadata.
- Targeted PowerShell history.
- Targeted VS Code Agent terminal-output excerpts.
- GitHub Actions workflow definition and available run-history output.
- This recovery request attachment.

The evidence set is partial for all historical migration-execution fields.

## C. Docker Findings

### Container state

Redacted Docker metadata establishes:

| Container | Created | Started | User | Container ID |
|---|---|---|---|---|
| `fover_postgres` | `2026-12-15T06:12:40.154865225Z` | `2026-12-15T06:12:41.111332873Z` | PostgreSQL server process; container default | `5e0ae19e...` |
| `fover_api` | `2026-12-15T06:12:40.372048582Z` | `2026-12-15T06:12:52.306142417Z` | `app` | `263e0051...` |
| `fover_worker` | `2026-12-15T06:12:40.382056Z` | `2026-12-15T06:12:52.547252206Z` | `app` | `80df486d...` |

The PostgreSQL container reused `fover_backend_postgres_data`, whose Docker volume metadata dates to `2026-09-20T08:29:35Z`.

### Container commands

- API command: `uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 4`
- Worker command: `python worker.py`
- PostgreSQL entrypoint: `docker-entrypoint.sh`

No API, worker, or PostgreSQL startup command invokes Alembic.

### Docker logs

The exported PostgreSQL log contains only current-container startup/shutdown evidence. It contains:

- Database system shutdown: `2026-12-14 19:03:12 UTC`
- Database system ready: `2026-12-15 06:12:41 UTC`

No migration revision, Alembic DDL, target table creation, or rollback/commit record is present.

Docker container logs are partial because the relevant container was recreated and old container logs were not retained as evidence.

## D. PostgreSQL Findings

Read-only database evidence establishes:

- Database: `fover_db`
- Current role: `user`
- Database owner: `user`
- PostgreSQL: 15.19
- Alembic revision: `20261215_api_usage_tracking`
- Table: `public.provider_request_events`
- Current row count at preservation: mutable and now above the earlier 9-row report

Logging settings:

- `log_statement=none`
- `log_connections=off`
- `log_disconnections=off`
- `log_duration=off`
- `log_min_duration_statement=-1`
- `logging_collector=off`

This configuration did not capture historical DDL or Alembic session activity.

No PostgreSQL log archive covering the migration period is available. The absence of a DDL record is consistent with logging configuration and container recreation, not proof that migration DDL never occurred.

## E. CI/CD Findings

The repository workflow definition contains `python -m alembic upgrade head` in the migration-check job.

Available GitHub Actions run history was preserved. No run dated `2026-12-15` is present in the available 51-run result page.

Therefore:

- A CI/CD workflow **could** execute Alembic, but no target migration execution is proven.
- No workflow run actor can be connected to the migration.
- No workflow job log identifies `fover_db` or the target revision.

The workflow actor and GitHub commit author remain separate from the database migration executor.

## F. Shell History Findings

Preserved targeted PowerShell history contains:

- Multiple `alembic upgrade head` entries.
- Multiple `python -m alembic upgrade head` entries.
- `docker exec fover_api alembic upgrade head`.
- `docker compose exec api alembic upgrade head`.
- PostgreSQL `alembic current/heads` and `fover_db` inspection commands.

No retained command explicitly names `20261215_api_usage_tracking`.

The history:

- has no guaranteed command timestamp;
- has no associated exit code;
- has no command output;
- does not identify the database URL used by the command;
- cannot prove whether a command succeeded;
- cannot prove which pending revisions, if any, were included.

Thus general upgrade commands are **POSSIBLE** migration-capability evidence, not confirmed execution evidence for the target revision.

## G. VS Code Agent Findings

Targeted Agent terminal-output extraction found:

- Alembic graph inspections that display `20261215_api_usage_tracking (head)`.
- Database read-only verification output.
- Migration report creation output.
- No Agent terminal record that executes `alembic upgrade` with the target revision.

The relevant session includes a read-only database verification turn near `2026-12-14 18:58 UTC`, but it did not demonstrate migration DDL execution.

Preserved session evidence is partial and limited to terminal outputs matching the target terms.

## H. Unified Timeline

All timestamps are UTC.

| Timestamp | Source | Event | Database | Process | Identity | Result | Confidence |
|---|---|---|---|---|---|---|---|
| `2026-09-20 08:29:35Z` | Docker volume metadata | PostgreSQL volume created | `fover_db` data volume | Docker | Unknown | Confirmed volume creation | CONFIRMED |
| `2026-12-14 18:37:48Z` | Migration file metadata | Migration file last-modified timestamp | Not executed | Filesystem | Git human unknown | File exists | Weak historical clue |
| `2026-12-14 18:52:26.996743Z` | Event row | First scheduled `/fixtures` attempt started | `fover_db` | Worker/scheduler | Database role `user` only for current insertion | Confirmed application event | CONFIRMED |
| `2026-12-14 18:52:42.152693Z` | Event row | First event row created; table already existed | `fover_db` | Worker/scheduler | Database role `user` | Table existence confirmed | CONFIRMED |
| `2026-12-14 18:58:23Z` | Agent session metadata | Read-only database verification turn | `fover_db` | VS Code Agent | Human unknown | No migration command executed | CONFIRMED |
| `2026-12-15 06:12:40Z` | Docker metadata | Current containers created | `fover_db` | Docker | Unknown | Container recreation | CONFIRMED |
| `2026-12-15 06:12:41Z` | Docker/PostgreSQL log | PostgreSQL container started | `fover_db` | Docker/PostgreSQL | PostgreSQL OS user | Database ready | CONFIRMED |
| `2026-12-15 06:12:52Z` | Docker metadata | API/Worker started | `fover_db` | Docker | Container `app` | No migration startup | CONFIRMED |
| Inspection `2026-12-15` | Read-only `psql` | Target revision and table observed | `fover_db` | `psql` inspection | Database role `user` | Present | CONFIRMED |

The migration DDL execution and Alembic revision update have no separate evidence record.

## I. Execution Identity

| Identity | Finding | Classification |
|---|---|---|
| Git author | No target migration commit exists | UNKNOWN |
| CI/CD actor | No 2026-12-15 workflow run | UNKNOWN |
| Operating-system user | Historical migration OS identity unavailable | UNKNOWN |
| Docker execution user | Current API/Worker run as `app`; PostgreSQL server runs as `postgres` | CONFIRMED only for current containers |
| PostgreSQL database role | Current role is `user`; historical migration role unavailable | UNKNOWN for migration |
| Human migration executor | No command with timestamp/output/target/exit code identifies a human | UNKNOWN |

**HUMAN EXECUTOR NOT IDENTIFIABLE FROM AVAILABLE EVIDENCE**

## J. Missing Evidence

Unavailable or expired evidence includes:

1. Historical PostgreSQL DDL log or CSV log archive.
2. Pre-recreation PostgreSQL container log.
3. Exact migration command and target database.
4. Alembic command output and exit code.
5. Migration execution timestamp.
6. PostgreSQL historical session/application name and client address.
7. CI run for the target date or target migration.
8. Timestamped PowerShell command history.
9. Human shell operator identity.
10. Git commit for the target migration file.
11. Evidence of repeated or failed migration attempts.

## K. Final Verdict

**INCONCLUSIVE — HISTORICAL EVIDENCE UNAVAILABLE**

The recovered evidence establishes the migration file, current revision, live table, general upgrade commands in shell history, and a first application row, but it does not establish an original target migration command, success, timestamp, process, database role, or human executor.

## L. Recommended Next Step

The smallest safe next step is to request the pre-recreation Docker container log/archive and any deployment or terminal audit record for `2026-12-14/2026-12-15`.

Do not rerun, stamp, downgrade, or upgrade the migration.
