# Squad Auto Sync — Runtime Verification Report

**Final verdict:** `RUNTIME VERIFICATION INCOMPLETE`  
**Audit mode:** Read-only runtime inspection; no application, test, migration, database, Redis, or production configuration changes.

## A. Runtime Environment

Runtime observations were collected on 2026-12-04 from the active Docker Compose project `fover_backend`. Database credentials are intentionally redacted.

| Component | Runtime evidence | Result |
|---|---|---|
| API | Container `fover_api` is running and Docker reports `healthy`. Compose command runs Uvicorn with four workers. Effective settings report `APP_ENV=production`, `SCHEDULER_ENABLED=False`, and `ENABLE_API_METRICS=False`. | Runtime verified |
| Worker | One `fover_worker` container is running and `healthy`. Its startup log reports PostgreSQL and Redis health as true, then starts the dedicated scheduler. Effective settings report `APP_ENV=production`, `SCHEDULER_ENABLED=True`. | Runtime verified |
| APScheduler | Worker metric `fover_scheduler_up 1.0`; its startup log lists `sync_squad_auto` among registered jobs. Other jobs have execution log entries and nonzero run counters. | Runtime verified |
| Squad Auto Sync flag | Effective Worker setting is `SQUAD_AUTO_SYNC_ENABLED=False`; configured interval is 3,600 seconds. No `sync_squad_auto` execution or Squad lifecycle log was observed. | Runtime verified: disabled |
| PostgreSQL | Container `fover_postgres` is `healthy`. Runtime URL identity is `postgresql://<redacted>@postgres:5432/fover_db`. Compose attaches persistent volume `postgres_data`. | Health verified; data/isolation not verified |
| Redis | Container `fover_redis` is `healthy`. Runtime URL is `redis://redis:6379/0`; Compose attaches persistent volume `redis_data`. | Health verified; key/cache state not verified |
| Isolation | Both application containers report `APP_ENV=production`; the database is named `fover_db` and uses persistent storage. The active stack is not established as an isolated staging/test environment. | **Not verified; treated as unsafe for tests** |
| Prometheus | Runtime target status: `worker:8001` up; `api:8000` down with HTTP 404; Postgres exporter, Redis exporter, and cAdvisor targets up. | Runtime verified; API scrape finding below |

No SQL was issued, no database records/schema were inspected, and no Redis keys were read or changed. The host `.env` and container environment were not printed with secrets; only non-secret settings and parsed service/database identities were recorded.

## B. Verification Results

“Code verified” means source-path inspection only and is not runtime evidence of successful Squad processing.

| Area | Status | Evidence / limitation |
|---|---|---|
| API and Worker availability | **PASS — RUNTIME VERIFIED** | Docker reports both containers healthy. Worker startup log reports `postgres=True redis=True`. |
| Worker-owned scheduler | **PASS — RUNTIME VERIFIED** | Worker scheduler-up metric is 1; startup log lists registered job IDs, including `sync_squad_auto`; periodic existing jobs execute. API has `SCHEDULER_ENABLED=False`. |
| Squad job registration | **PASS — RUNTIME VERIFIED** | Worker startup log explicitly includes `sync_squad_auto`. |
| Squad job activation/execution | **FAIL — RUNTIME VERIFIED DISABLED** | Effective Worker flag is false. No Squad job execution was observed. `SQUAD_AUTO_SYNC_ENABLED` also defaults to false in `app/core/config.py:44`. |
| Intended interval | **CODE/CONFIG VERIFIED; EXECUTION NOT VERIFIED** | Effective interval is 3,600 seconds; source registers the job at `app/services/scheduler.py:662-667`. The job did not execute during this observation window because the feature is disabled. |
| Dynamic eligibility and population | **BLOCKED** | Requires reading database state; the active persistent `fover_db` is not verified isolated. |
| Dynamic capacity and backlog | **BLOCKED** | No database-backed population or batch calculation was performed. Zero gauges are initial/current metric values, not evidence that the eligible Team population is zero. |
| Provider pagination | **CODE VERIFIED ONLY** | `PlayerProvider.collect_team_squad()` checks response pagination metadata and advances pages in `app/providers/player_provider.py:24-271`; no Squad Provider request was made to verify runtime behavior. |
| End-to-end Team sync and snapshot commit | **BLOCKED** | Feature is disabled; no provider request, claim, database transaction, membership write, generation advance, or cache invalidation was triggered or inspected. |
| Claims, leases, duplicate processing, stale tokens | **BLOCKED** | No isolated database and no second Worker process were used. One Worker container was running; this does not verify multi-Worker exclusion. |
| Worker restart/lease recovery | **BLOCKED** | No restart, crash simulation, database inspection, or recovery run was performed. |
| Retry, timeout, 429/Retry-After, database failure | **BLOCKED** | No controlled Provider endpoint or isolated test fixture was used; no failure was induced. |
| Manual Sync coordination | **BLOCKED** | No Admin endpoint was called. Source inspection shows Manual Sync uses the `player_squad_photo` resource lock (`app/api/admin_player_sync.py:59-100`), but runtime conflict handling was not exercised. |
| Transfer Handling Phase 1 compatibility | **BLOCKED** | No squad snapshots or membership/evidence records were read or changed; no Phase 1 scenario was exercised. |
| PostgreSQL/Redis consistency and data integrity | **BLOCKED** | Service health only was observed. No records, cache values, duplicate memberships, or transaction outcomes were inspected. |
| Squad GET/read-only behavior | **CODE VERIFIED ONLY** | Route calls the cached Squad service (`app/api/teams.py:29-36`; `app/services/team_service.py:189-252`). It reads Redis/DB and may write a cache entry on a miss, so it was not invoked under the no-Redis-change boundary. |
| Worker metrics | **PASS — RUNTIME VERIFIED, NO SQUAD ACTIVITY** | Worker `/metrics` was read. `fover_scheduler_up=1`; since this Worker process started, counters showed `finalize_due_matches=26`, `sync_live_matches=5`, `refresh_events=1`, and `refresh_statistics=1`. Squad provider attempts, 429s, completed snapshots, and stale claims were zero at observation. The zero gauges do not establish population state. |
| API Prometheus scrape | **FAIL — RUNTIME VERIFIED** | Prometheus target `fastapi` is down with HTTP 404. Compose sets `ENABLE_API_METRICS=false` while `prometheus.yml` scrapes `api:8000/metrics`; `app/main.py:96-97` conditionally omits that route. Worker metrics remain scrapeable. |

## C. End-to-End Workflow

**No end-to-end Squad Auto Sync workflow occurred during this audit.** The active Worker’s effective feature flag is false. Source code short-circuits the scheduler job before acquiring a lock or opening a batch session (`app/services/scheduler.py:525-530`), and `SquadAutoSyncService.run_batch()` also returns immediately when disabled (`app/services/squad_auto_sync_service.py:367-374`).

Runtime facts:

- The Worker scheduler registered `sync_squad_auto`.
- No execution of that job or Squad lifecycle event was present in the observed Worker logs.
- Squad provider-attempt and completed-snapshot counters were zero.
- No Team eligibility query, claim, lease, Provider squad request, persistence, generation update, or cache invalidation was executed by this audit.

The Worker was already running its unrelated scheduled work. Its logs include failed live-fixture Provider requests during the observation window. Those events were not caused by this audit, are not Squad requests, and were not investigated by generating additional Provider traffic.

## D. Concurrency and Recovery

**Concurrency, lease expiry, stale-token rejection, Worker restart recovery, and interrupted-operation recovery are NOT VERIFIED.**

No second Worker was started, no lock contention was induced, and no Team state was read or written. The source contains claim/lease validation and expiry recovery methods (`app/repositories/team_squad_sync_state_repository.py:111-212`), but source presence is not runtime evidence. Starting additional Workers or inducing failures against the persistent production-labeled database would be unsafe.

## E. Data Integrity

No data-integrity conclusion can be made. The audit did not inspect or alter TeamSquadSyncState, Player, membership, transfer-evidence, Redis cache, or migration state. No duplicate/missing/stale record claim is made.

Source-only observations:

- Auto Sync calls `PlayerSyncService` only after a complete provider snapshot and validates the claim before commit (`app/services/squad_auto_sync_service.py:508-545`).
- The resource-lock and commit/cache-invalidation path exists in source (`app/services/squad_auto_sync_service.py:545-563`).
- Admin Manual Sync also uses the squad resource lock in source (`app/api/admin_player_sync.py:59-100`).
- These paths were not exercised in this runtime.

## F. Known Issues and Operational Findings

### 1. Squad Auto Sync is disabled in the active runtime

- **Evidence:** Effective Worker settings report `SQUAD_AUTO_SYNC_ENABLED=False`; no Auto Sync execution or attempt metrics were observed. Source default is false (`app/core/config.py:44`).
- **Root cause:** The active production-mode Worker configuration does not enable the feature.
- **Impact:** No eligible-Team calculation, Squad refresh, retry, lease recovery, or Auto Sync cache invalidation occurs in this runtime.
- **Recommendation:** Validate in an isolated non-production environment first. Do not enable or change the current production-mode configuration as part of this audit.

### 2. Prometheus cannot scrape the API metrics endpoint

- **Evidence:** Prometheus reports `api:8000` down with HTTP 404; Worker endpoint is up. Compose sets API metrics false (`docker-compose.yml:18-19`), while Prometheus scrapes `/metrics` (`prometheus.yml:6-9`). The application only includes the metrics router when enabled (`app/main.py:94-97`).
- **Root cause:** API scrape configuration and runtime feature flag disagree.
- **Impact:** API metrics are unavailable in Prometheus. This does not prevent the separately exposed Worker Squad metrics from being scraped.
- **Recommendation:** Align API metrics exposure with the intended monitoring design; no configuration was changed.

### 3. Existing live-fixture Provider failures observed

- **Evidence:** Existing Worker logs contain failed `GET /fixtures` requests followed by `LIVE_SYNC_PROVIDER_RESPONSE_INVALID`.
- **Root cause:** Not established from the available log messages.
- **Impact:** The unrelated live-fixture sync reports invalid Provider responses during this observation period.
- **Recommendation:** Diagnose separately from Squad Auto Sync using existing authorized telemetry; no Provider request was initiated by this audit.

## G. Evidence Gaps

- Whether the production-mode Compose environment is a production deployment, staging, or a local copy; it is not verified as isolated, so it was treated as unsafe.
- No database contents, migrations, Team population, sync state, memberships, or transfer evidence were inspected.
- No Redis keys, cache invalidation, or GET cache-miss behavior was exercised.
- No Squad Provider pages, attempts, retries, or actual per-Team request costs were observed.
- No Auto Sync batch, successful/failed snapshot, or transaction was run.
- No multi-Worker concurrency, stale claim, lease expiry, crash, or restart recovery scenario was exercised.
- No Manual Sync was triggered, and no Manual/Auto overlap was created.
- No controlled timeout, 429, Retry-After, malformed snapshot, or database failure was induced.
- No Transfer Handling Phase 1 data scenario was tested.
- Prometheus API scrape failure is evidenced; remediation was intentionally not attempted.

## H. Final Verdict

`RUNTIME VERIFICATION INCOMPLETE`

The active Worker and its scheduler are healthy, and the Squad job is registered, but the effective Auto Sync flag is false. No end-to-end sync, persistence, cache, concurrency, or recovery behavior was verified. The active stack is production-labeled and uses persistent `fover_db`/Redis volumes without verified isolation, so invasive runtime scenarios were not safe.

No application source, tests, migrations, database records, Redis data, services, containers, or configuration were changed by this audit. No Provider request or synchronization was triggered by the audit; unrelated scheduled Worker activity continued independently.
