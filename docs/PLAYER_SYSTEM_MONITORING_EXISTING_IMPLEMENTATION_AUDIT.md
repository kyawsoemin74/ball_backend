# Phase 4 — Player System Existing Monitoring Implementation Audit

**Audit date:** 2026-12-09
**Mode:** Read-only source, test, configuration, Docker runtime, and log audit
**Final verdict:** **PASS WITH GAPS**

## 1. Executive Summary

The existing Fover monitoring implementation provides meaningful operational visibility, but it is not complete for the entire Player System.

### Verified existing capabilities

- FastAPI HTTP request IDs and request outcome/duration logging exist.
- Worker metrics expose:
  - PostgreSQL/Redis dependency health;
  - Scheduler health;
  - Scheduler job runs/errors;
  - Provider request counts, durations, failures, and retries;
  - sync outcome/duration/failure-category counters;
  - finalization outcomes;
  - Squad Auto Sync gauges/counters (closed workflow).
- APScheduler emits submitted/executed/missed/error events with structured logs.
- Worker and domain jobs log candidate, processed, success, partial, skipped, and failed counts.
- Injury exposes durable sync status, timestamps, retry eligibility, claim token, and last error fields.
- Final lineup records expose status, attempt count, failure category/reason/diagnostics.
- Transfer evidence persists PENDING/CONFIRMED/CANCELLED/REJECTED and timestamps.
- Grafana and Prometheus configuration exists for request, dependency, Scheduler, sync, Provider, and cache panels.

### Most important gaps

- API metrics are disabled in the Docker Compose production configuration; runtime `/metrics` returned 404 and the API container logs repeated Prometheus 404 scrapes.
- Worker metrics were externally observed in Prometheus and showed Scheduler `1`, provider failures/successes, and Fixture sync failures.
- Sync metrics deliberately omit entity IDs, so they cannot identify the affected Player/Team/Match.
- No Prometheus alert rules or Alertmanager configuration were found.
- No last-success/next-run/oldest-pending metrics exist for Player jobs.
- No unified historical execution ledger exists for Player sync attempts.
- No database-integrity monitoring job or metric exists for duplicates, orphaned memberships, invalid Player IDs, stale evidence, or incomplete lineup/event records.
- HTTP request IDs exist only for API requests and are not propagated into Scheduler/Worker Provider/repository operation logs.
- The notification subsystem is for Match user notifications, not infrastructure/Player monitoring alerts.
- Current live database and Redis contents were not queried; runtime observations are limited to Prometheus samples and container logs.

The system has a usable operational foundation, but operators cannot fully trace, alert on, or reconcile many Player failures.

## 2. Audit Scope

Inspected:

- FastAPI application startup and router registration;
- monitoring middleware and metrics declarations;
- `/metrics` registration;
- Worker and Scheduler entrypoints;
- APScheduler event listener;
- Player identity/profile, membership, transfer, injury, lineup, event, and Squad state models;
- Provider HTTP client logging/metrics;
- Scheduler job implementations;
- Grafana dashboard and Prometheus configuration;
- Docker Compose deployment configuration;
- notification subsystem;
- existing observability tests;
- read-only running Prometheus samples and container logs.

No tests were executed as a mutating suite. No database, Redis, migration, Scheduler, Worker, Docker, or Provider state was changed.

## 3. Project Boundary Confirmation

### Transfer Handling

The audit did not modify, redesign, or activate Transfer handling.

Existing Transfer evidence state is monitoring-relevant business state, not a new ledger or alert subsystem.

### Squad Auto Sync

The audit inspected existing metrics and source only. It did not enable, modify, deploy, or call Squad Auto Sync.

No `SQUAD_AUTO_SYNC_ENABLED=true` state was introduced.

### Retry / Recovery

The paused Phase 3 implementation was not expanded.

The only additional source added before this audit is the shared `player_retry_contract.py` contract and unit test, neither of which is integrated with monitoring or a ledger.

No Retry / Recovery behavior was modified by this audit.

## 4. Existing Monitoring Architecture

```text
FastAPI
  -> MonitoringMiddleware
  -> HTTP request/exception metrics
  -> optional /metrics router
  -> request ID logging

Worker
  -> worker.py
  -> metrics server on port 8001
  -> APScheduler
  -> Scheduler event listener
  -> domain job logs and counters

Provider client
  -> HTTP success/failure metrics
  -> duration metric
  -> retry counter
  -> sanitized failure logs

Prometheus
  -> API and Worker scrape targets
  -> PostgreSQL/Redis/cAdvisor exporters

Grafana
  -> dashboard panels
  -> no verified alert rules

Domain PostgreSQL state
  -> sync status, timestamps, claims, failure fields
  -> business state, not a unified audit ledger

Redis
  -> active-Match hints
  -> notification queue/dead letter
  -> cache
```

The architecture has real metrics and logs, but it lacks a unified execution history and a connected operational incident workflow.

## 5. Sync Monitoring Findings

### 5.1 General sync observer

[`observe_sync()`](../app/monitoring.py#L294) records:

- operation name;
- success/failure/pending status;
- failure category;
- duration;
- structured log event.

The status is derived only from whether a result dictionary has `status == "SUCCESS"`; other result shapes can become generic failure/provider failure outcomes.

Evidence:

- [`observe_sync()`](../app/monitoring.py#L294)
- [`SYNC_TOTAL/SYNC_DURATION`](../app/monitoring.py#L97)
- Fixture, lineup, event, H2H, odds, standing, and statistics decorators.

Coverage: **PARTIAL**

Limitations:

- no Team/Player/Match ID in metric labels or observer log;
- no attempt number;
- no Started/Completed timestamps in metric data;
- no exact business entity identifier;
- no `SKIPPED`/`PARTIAL` status without domain-specific interpretation;
- no persistent history.

The test [`test_sync_observer_records_success_and_failure_without_resource_labels`](../tests/test_phase7_observability.py) intentionally verifies that entity IDs are not resource labels. That is useful for metric cardinality but prevents operator attribution in Prometheus.

### 5.2 Final lineup monitoring

[`MatchLineupFinalization`](../app/models/match_lineup_finalization.py#L6) records:

- REQUIRED/RUNNING/RETRYABLE/TERMINAL/SUCCESS;
- attempt count;
- required/attempt/completed timestamps;
- failure category/reason/diagnostics.

The repository exposes candidate selection and state transitions.

Evidence:

- [`FinalLineupFinalizationRepository`](../app/repositories/final_lineup_finalization_repository.py#L14)
- [`FixtureSyncService.finalize_pending_lineups()`](../app/services/fixture_sync_service.py#L870)
- [`FixtureSyncService._run_final_lineup_attempt()`](../app/services/fixture_sync_service.py#L938)

Coverage: **PARTIAL**

The state table supports post-failure investigation, but no finalization backlog gauge or oldest-pending age metric was found.

### 5.3 Injury monitoring

[`MatchInjurySyncState`](../app/models/injury.py#L110) records:

- sync status;
- last attempt/success/record count;
- last error category/text;
- next eligibility;
- consecutive failure count;
- claim token;
- timestamps.

The Injury Scheduler job emits:

- execution ID;
- started/completed timestamp;
- candidate/attempt/provider/success/empty/skipped/failed count;
- cache invalidation result;
- duration.

Evidence:

- [`InjurySyncState`](../app/models/injury.py#L110)
- [`InjuryRepository`](../app/repositories/injury_repository.py#L352)
- [`_refresh_injuries_job`](../app/services/scheduler.py#L2499)

Coverage: **PARTIAL**

The API can return sync status and next eligibility for some operations, but its normal GET contract omits `last_error` and repeated-failure detail.

### 5.4 Squad monitoring

`TeamSquadSyncState` contains outcome, status, retry count/deadline, lease, claim token, last provider attempts/pages, and timestamps.

Evidence:

- [`TeamSquadSyncState`](../app/models/team_squad_sync_state.py#L7)
- [`SquadAutoSyncService`](../app/services/squad_auto_sync_service.py#L434)

Metrics include eligibility/backlog/retry/running/stale-claim/daily-remaining/provider-attempt/429 counters.

Coverage: **PARTIAL**

This workflow is closed and must not be used as production Player monitoring. Direct/manual Squad sync records latest attempt outcome but has no detailed Operator history and is not instrumented with `observe_sync`.

### 5.5 Transfer monitoring

Transfer evidence has status, timestamps, Team generations, expiry, and membership links.

Evidence:

- [`PlayerTeamTransferEvidence`](../app/models/player_team_transfer_evidence.py#L12)
- [`PlayerTeamTransferEvidenceRepository.expire_due()`](../app/repositories/player_team_transfer_evidence_repository.py#L214)

Coverage: **PARTIAL**

It provides business history, but no transfer failure counters, pending-age gauge, expiry metric, or operator alert API were found.

### 5.6 Player identity/profile monitoring

Identity resolution returns readiness and `retryable/terminal` flags.

Evidence:

- [`PlayerIdentityResolutionService`](../app/services/player_identity_resolution_service.py)
- [`MissingLineupIdentity`](../app/models/missing_lineup_identity.py)

Coverage: **MISSING**

Missing-lineup identity observations persist slot and retry eligibility, but no Worker query or dedicated identity dashboard was found.

The Player model has `created_at`/`updated_at` but no profile-freshness or refresh-status field.

## 6. Provider Monitoring Findings

### 6.1 Existing HTTP metrics

The HTTP client increments:

- `fover_provider_requests_total` with method/path/status;
- `fover_provider_request_duration_seconds`;
- `fover_provider_retries_total`.

Evidence:

- [`FootballAPIClient.request()`](../app/services/base/football_client.py#L145)
- [`FootballAPIClient.request_with_metadata()`](../app/services/base/football_client.py#L184)
- [`app/monitoring.py`](../app/monitoring.py#L117)

Runtime evidence:

- Worker Prometheus sample showed successful and failed `/fixtures` and `/injuries` requests;
- failures included timeout/provider-error status values;
- `/fixtures` and `/injuries` had real counters.

Coverage: **PARTIAL**

### 6.2 Physical request attribution

Existing metrics distinguish:

- method;
- path;
- terminal status;
- retry scheduling.

They do not distinguish:

- Team/Match/Player operation key;
- page number;
- logical sync attempt;
- business execution ID;
- manual vs scheduled origin;
- real API-Football credit consumption.

Player Squad collection reports `provider_attempt_count` and `page_count` in its in-memory snapshot result, but it does not persist an append-only ledger.

The HTTP client itself retries without a common domain execution ID.

### 6.3 Provider logs

The HTTP client logs:

- attempt number;
- exception category;
- sanitized endpoint;
- status;
- duration;
- exception type.

Evidence:

- [`_log_request_failure()`](../app/services/base/football_client.py#L78)
- [`request()`](../app/services/base/football_client.py#L145)

Coverage: **PARTIAL**

Logs are sanitized and credential-safe, but Provider request and Scheduler execution logs do not share a correlation ID.

## 7. Database and Data Integrity Monitoring

### 7.1 Constraints

Database constraints provide preventive integrity checks:

- unique `(provider, provider_id)` on Player;
- unique current Membership partial index;
- Transfer PENDING/CONFIRMED partial indexes;
- Match/Injury constraints;
- final lineup status/attempt constraints.

Evidence:

- [`Player` table args](../app/models/player.py#L52)
- [`PlayerTeamMembership` table args](../app/models/player_team_membership.py#L7)
- [`PlayerTeamTransferEvidence` indexes](../app/models/player_team_transfer_evidence.py#L44)

Coverage: **PREVENTIVE / NOT MONITORED**

Constraints detect writes at transaction time but do not create integrity metrics or operator incidents.

### 7.2 Duplicate identity monitoring

Player upsert uses PostgreSQL conflict on `(provider, provider_id)`.

Evidence:

- [`PlayerRepository.upsert_one()`](../app/repositories/player_repository.py#L68)

Coverage:

- duplicate prevention: **VERIFIED IN SOURCE**
- duplicate detection after external/manual data changes: **NOT IMPLEMENTED**
- integrity dashboard: **NOT IMPLEMENTED**

### 7.3 Membership monitoring

The Membership repository enforces unique current membership and Team/Player identities.

Coverage:

- write-time uniqueness: **VERIFIED IN SOURCE**
- inconsistent relationship detection: **NOT IMPLEMENTED**
- orphan detection: **NOT IMPLEMENTED**
- invalid Team/Player relationship alert: **NOT IMPLEMENTED**

### 7.4 Injury integrity

Injury reconciliation and sync-state writes are domain-specific.

Coverage:

- invalid payload classification: **VERIFIED IN SOURCE**
- invalid/unresolved identity diagnostic: **VERIFIED IN SOURCE**
- invalid Injury reference metrics: **NOT IMPLEMENTED**
- periodic orphan/incomplete check: **NOT IMPLEMENTED**

### 7.5 Lineup integrity

Lineup finalization stores missing identity diagnostics and retry/terminal categories.

Coverage:

- retryable/terminal state: **VERIFIED IN SOURCE**
- missing identity observation: **VERIFIED IN SOURCE**
- analytics projection gap metric: **NOT IMPLEMENTED**
- historical orphan check: manual source/test only

### 7.6 Event integrity

Event sync validates canonical Team IDs and Match identity before replacement.

Evidence:

- [`EventSyncService.refresh_match_events()`](../app/services/event_sync_service.py#L168)

Coverage:

- failed identity result logging: **VERIFIED IN SOURCE**
- ongoing duplicate/orphan Player Event dashboard: **NOT IMPLEMENTED**

## 8. Logging and Error Visibility

### 8.1 Application configuration

`app/main.py` configures:

- log level from `LOG_LEVEL`;
- APScheduler log level to WARNING;
- HTTPX to WARNING;
- basic logging;
- Health/ready dependency checks.

Evidence:

- [`app/main.py`](../app/main.py#L37)

### 8.2 Correlation IDs

API middleware creates or accepts `X-Request-ID`, adds it to response, and logs API completion/failure.

Evidence:

- [`MonitoringMiddleware`](../app/monitoring.py#L210)

Missing:

- Worker/Scheduler execution ID is only available in some jobs;
- HTTP request ID is not propagated to Provider, repository, and Scheduler operations;
- no single trace/correlation ID across the full path.

### 8.3 Exception visibility

The system has substantial exception logging:

- `logger.exception`;
- structured match/team IDs;
- Scheduler submitted/executed/missed/error events;
- Worker health/start/stop logs.

Examples:

- [`SCHEDULER_JOB_*`](../app/services/scheduler.py#L456)
- [`INJURY_REFRESH_*`](../app/services/scheduler.py#L2499)
- [`LINEUP_REFRESH_*`](../app/services/scheduler.py#L1891)
- [`EVENT_REFRESH_*`](../app/services/scheduler.py#L2030)
- [`PlayerSyncService.sync_team_squad()`](../app/services/player_sync_service.py#L519)

### 8.4 Silent/partial failure risks

Potential monitoring gaps:

- cache invalidation failures are logged but do not roll back committed data;
- a job can return a result dictionary with partial counts while APScheduler sees executed successfully;
- some follow-through code can be unreachable after a `continue` in the lineup job;
- failed dependency checks set metrics but do not create operational alerts;
- direct sync exceptions may be translated to HTTP 4xx/5xx without an entity-specific trace.

Coverage: **PARTIAL**

## 9. Scheduler and Worker Monitoring

### 9.1 Scheduler jobs

Relevant Player jobs:

- `refresh_lineups` every 15 minutes;
- `refresh_events` every 600 seconds;
- `refresh_injuries` every 15 minutes;
- `sync_squad_auto` registered but disabled by default;
- finalization discovery through the 30-second `finalize_due_matches` job.

Evidence:

- [`LiveUpdateScheduler.start()`](../app/services/scheduler.py#L620)

### 9.2 Last/next execution

APScheduler tracks next run internally and logs execution submissions/results.

Missing:

- no Prometheus gauge for last successful job timestamp;
- no Prometheus gauge for next scheduled run;
- no API endpoint exposing job status;
- no persisted job history outside logs.

Coverage:

- current run start/result: **VERIFIED IN SOURCE**
- last execution metric: **NOT IMPLEMENTED**
- next execution metric: **NOT IMPLEMENTED**

### 9.3 Overlap and skipped executions

- `max_instances=1` prevents overlap for registered jobs;
- Scheduler listener logs submitted/missed/error/executed;
- jobs expose lock conflict/skipped/cooldown counts where implemented.

No overlapping-process metric exists across separate Worker processes.

### 9.4 Runtime evidence

Read-only container log evidence showed:

- `SCHEDULER_JOB_STARTED`;
- APScheduler next run timestamps;
- job completion;
- live Match Provider success;
- Match state skipped counts;
- `sync_failed` for fixture processing when records were not found locally.

This was observed, but no live database state was queried to determine whether the failure was resolved.

### 9.5 Worker

The Worker:

- starts a metrics server on port 8001;
- checks PostgreSQL/Redis health;
- starts/stops Scheduler;
- sets Scheduler gauge to 1/0.

Evidence:

- [`worker.py`](../worker.py#L16)
- [`scheduler_service.py`](../scheduler_service.py#L10)

Runtime Prometheus evidence showed `fover_scheduler_up=1`.

No:

- Worker start timestamp;
- Worker process ID metric;
- Worker heartbeat rate;
- Worker stop/crash alert;
- Worker execution correlation for every domain.

Coverage: **PARTIAL**

## 10. Metrics and Operational Visibility

### 10.1 Registered metrics

Existing metrics:

- HTTP request count/latency/exceptions/in-progress;
- PostgreSQL/Redis health;
- Scheduler up/runs/errors;
- sync count/duration/retries;
- finalization outcomes;
- Provider requests/duration/retries;
- Squad closed-workflow gauges/counters.

Evidence:

- [`app/monitoring.py`](../app/monitoring.py#L13)

### 10.2 Metrics endpoints

Worker:

- starts HTTP metrics server on port 8001;
- Prometheus scrapes it;
- runtime `fover_scheduler_up=1` was observed.

API:

- `/metrics` is registered only when `ENABLE_API_METRICS=true`;
- Docker Compose sets `ENABLE_API_METRICS=false`;
- runtime `/metrics` returned 404;
- Docker logs showed repeated Prometheus/API `/metrics` 404 responses.

Evidence:

- [`app/main.py`](../app/main.py#L126)
- [`docker-compose.yml`](../docker-compose.yml#L15)
- [`prometheus.yml`](../prometheus.yml)

Therefore API HTTP/sync metrics expected on API are not exposed in the running production-oriented Docker configuration.

### 10.3 Grafana

The dashboard includes:

- container CPU/memory;
- HTTP request volume/error rate;
- Redis cache hit ratio;
- Scheduler status/job runs/errors;
- sync failures/retries/finalization;
- PostgreSQL/Redis health;
- Provider failures.

Evidence:

- [`fover-backend-monitoring.json`](../grafana/dashboards/fover-backend-monitoring.json)

Coverage: **PARTIAL**

The dashboard does not include:

- retry-pending/exhausted counts;
- oldest pending age;
- stale claims;
- identity/membership/injury/lineup integrity counts;
- next/last job execution;
- per-Player/Team/Match outcome.

### 10.4 Runtime metrics observed

Read-only Prometheus queries observed:

- `fover_scheduler_up=1`;
- `/fixtures` success/timeout/provider-error samples;
- `/injuries` success/timeout/provider-error samples;
- Fixture sync failure metric `operation="fixture", status="failure", failure_category="provider_failure"`.

These verify some current Worker/Provider metrics are registered and scrapeable.

No live database or Redis values were read for this audit.

## 11. Alerting and Incident Visibility

### 11.1 Existing alert integrations

No:

- Prometheus alert rules;
- Alertmanager service;
- Grafana alert rules;
- PagerDuty/Slack/email integration;
- operational alert API;
- incident severity classification.

Evidence:

- `prometheus.yml` contains only scrape configuration;
- Docker Compose contains no Alertmanager;
- Grafana dashboard JSON contains panels/annotations but no alert rules;
- notification service sends Firebase Match events, not infrastructure incidents.

Coverage: **MISSING**

### 11.2 Existing notifications

Firebase notification queue/dead-letter storage exists for match events.

Evidence:

- [`notification.py`](../app/services/notification.py#L17)
- [`NotificationWorker`](../app/services/notification.py#L123)

It can repeat a notification and move it to a Redis dead-letter key, but it is not used for Player sync, Provider, database, Scheduler, or security incidents.

### 11.3 Alert consequence

Without alerts:

- repeated Provider failures can remain visible only in dashboards/logs;
- Scheduler crash may be visible in container health but not necessarily on-call notification;
- database health can change without alert dispatch;
- 429/repeated sync failures require manual dashboard review.

## 12. Audit Trail and Historical Visibility

### 12.1 Durable business history

Available:

- Player/Membership history;
- Transfer evidence;
- Injury sync state;
- lineup finalization;
- Squad state;
- Match Event rows;
- logs.

These are mostly business state or latest-state records, not append-only execution histories.

### 12.2 Operational history

Available:

- container logs;
- APScheduler completion logs;
- Provider metrics (aggregate counters);
- Scheduler counters (aggregate counters);
- domain state latest timestamps/status.

Missing:

- append-only Player execution attempts;
- append-only Provider request ledger;
- claim recovery history;
- stale Worker history;
- operator action audit;
- retention/archival policy.

Coverage: **PARTIAL**

The Phase 3 ledger work remains intentionally paused and was not implemented.

## 13. Monitoring Coverage Matrix

| Monitoring Area | Existing Implementation | Evidence | Coverage | Gap |
|---|---|---|---|---|
| Sync Monitoring | General decorator, domain result dictionaries, Scheduler summaries | `observe_sync`, Scheduler/Injury/lineup/event logs | PARTIAL | Entity IDs, uniform SKIPPED/PARTIAL semantics, persistent history |
| Provider Monitoring | HTTP status/duration/retry metrics and sanitized logs | Football client, Prometheus runtime samples | PARTIAL | logical operation attribution, per-page/Team/Match, billing/quota |
| Database/Data Integrity | PostgreSQL constraints and domain diagnostic state | Player/Membership/Transfer/Injury/lineup models | PARTIAL | no integrity metrics/jobs/orphan scan/ongoing alerts |
| Error Logging | structured logs, request IDs, exception logs | middleware, Worker/Scheduler/domain modules | PARTIAL | request IDs not propagated end-to-end |
| Scheduler Monitoring | lifecycle gauge, job run/error counters, APScheduler listener | scheduler, scheduler_service, runtime logs | PARTIAL | no last/next run gauge, no job-specific duration/zero-result metric |
| Worker Monitoring | metrics port, health checks, Scheduler gauge, start/stop logs | worker.py, scheduler_service | PARTIAL | no worker ID/heartbeat/stop alert/crash history |
| Metrics | Prometheus metrics and Grafana dashboard | monitoring.py, Prometheus, Grafana | PARTIAL | API metrics disabled; no backlog/identity/integrity metrics |
| Alerting | Docker healthchecks and match FCM notifications | Docker Compose, notification.py | MISSING | no operational alert rules or Alertmanager |
| Historical Visibility | logs and business/latest-state tables | models/repositories/runtime logs | PARTIAL | no append-only execution/Provider ledger |
| Retry/Recovery | durable state in Squad/Injury/lineup, paused Phase 3 contract | domain models/source | PARTIAL | no exhausted/oldest pending/stale claim metrics or ledger |

## 14. Failure Scenario Audit

| Scenario | Detectable now? | Evidence/where | Operator can identify affected operation? | Root-cause investigation | Missing |
|---|---|---|---|---|---|
| Player sync never executes | **Partially** | Scheduler last/next/execution logs, job run counters | No entity if no job result, perhaps job name | Container/log/metric check | last-success/next-run/heartbeats |
| Sync executes but processes zero records | **Yes for some jobs** | Scheduler job result or domain metrics | Match/Team only where result includes IDs; often aggregate | logs plus result counts | uniform zero-processing/why-skipped metric |
| Provider HTTP error | **Yes** | Provider counter/log; Scheduler result | No exact Team/Match/Player in aggregate metrics | logs/status/path/exception | correlation ID/entity ID |
| Provider timeout | **Yes** | timeout status, duration, logs | No exact operation | logs and Provider metrics | operation correlation/ledger |
| Invalid Provider data | **Some** | domain logs/result/failure category | Often Match/Team ID in domain logs | domain exception/result | uniform invalid payload metric/history |
| Database transaction fails | **Some** | HTTP/Scheduler exception logs | Entity may appear in logs | stack trace/database category | commit/repository correlation and metric |
| Commit outcome uncertain | **Partial** | lineup has `COMMIT_FAILURE` and `commit_unknown` logic | Match ID in finalization | finalization state/log | shared commit-verifier and alert |
| Identity mapping fails | **Yes for many paths** | identity failure logs/readiness/finalization | Match/Player/Team when code logs it | diagnostics/state | centralized unresolved identity metrics |
| Membership inconsistent | **No** | constraints prevent some writes | No | manual DB query | integrity scan/alert |
| Injury sync fails | **Yes** | sync state, Scheduler execution ID/log, metric | Match ID | state plus Provider result/log | exhausted/oldest retry dashboard |
| Lineup sync fails | **Yes** | finalization status, attempt/failure diagnostics | Match ID | finalization state/diagnostic logs | next-eligible/backlog gauge |
| Event sync fails | **Yes** | event sync logs and sync observer | Match/Team ID | domain log/result | no operation replay/history |
| Scheduler job crashes | **Yes** | Scheduler listener, job-error counter | Job ID | logs/stack trace | last-success/alert |
| Worker stops unexpectedly | **Partially** | container restart/health/Scheduler gauge | No operation in flight | container/log | crash alert, in-flight claim history |
| Repeated failures no operator awareness | **No** | counters/logs exist | Limited aggregate/Entity ID | manual dashboard/log review | alert rules, exhausted/pending metrics |
| SUCCESS despite incomplete processing | **Potential risk** | partial result may be success/result status, but domain counters exist | Match/Team in domain logs if included | inspect partial counts/result | uniform success vs partial contract |

## 15. Critical Gaps

### HIGH

1. API metrics disabled in Docker while Prometheus scrapes `/metrics`.
2. No operational alerts or Alertmanager.
3. No Player execution/Provider request append-only audit history.
4. No end-to-end correlation ID across API/Scheduler/Provider/Repository/Database.
5. No data-integrity monitoring for duplicates, orphans, stale evidence, or unresolved identities.

### MEDIUM

1. No last-success/next-run metrics.
2. No retry-pending/exhausted/stale-claim/oldest-pending gauges.
3. No uniform SUCCESS/PARTIAL/FAILED/SKIPPED contract.
4. No live database data-integrity verification in this audit.
5. Notification/dead-letter storage is not an operational alert channel.

### LOW

1. Grafana has limited Player/Entity views.
2. APScheduler internal next-run time is not exported.
3. Application logs are mostly unstructured text plus some `extra` fields.

## 16. Operational Risks

1. A recurring Provider or database failure can remain visible only to someone manually querying Prometheus/logs.
2. Worker crash detection is not linked to a claim, operation, or recovery outcome.
3. API metrics 404 means API HTTP and uninstrumented API sync activity are not measured despite a dashboard target.
4. Fixture sync logs showed match states processed as skipped/not found, while the observer marked fixture sync failure; operators must correlate multiple result shapes.
5. `SCHEDULER_UP=1` proves Scheduler startup, not successful completion of every Player job.
6. Aggregate counters can mask affected entity volume and cannot prove whether a specific Player/Team/Match recovered.
7. Redis loss can remove active-Match candidate hints while logs/metrics do not identify the resulting event gap.
8. Historical investigation depends on log retention outside source configuration.

## 17. Evidence and Verification Limitations

### Verified in source

- metrics definitions;
- `/metrics` route registration;
- middleware request IDs;
- Scheduler listener and job metrics;
- Provider client metrics/logging;
- domain state fields;
- Docker scrape configuration;
- absence of alert rules in inspected Prometheus/Grafana/Docker files.

### Verified in test

- `test_phase7_observability.py` inspects HTTP request ID, sync observer, Provider metric labels, Worker/Scheduler metric presence, and dependency health behavior.
- No test was executed during this audit.

### Verified in runtime

- Prometheus returned `fover_scheduler_up=1`;
- Prometheus returned `/fixtures` and `/injuries` success/failure samples;
- Prometheus returned Fixture sync failure metric;
- API `GET /metrics` returned 404;
- Worker logs showed Scheduler start/completion and fixture/Provider processing.

### Not verified

- actual live database duplicate/orphan state;
- Redis key contents;
- Grafana runtime panels/alert rules;
- Prometheus scrape freshness beyond returned samples;
- container log retention;
- production alert contact configuration outside repository;
- API metrics in any environment where `ENABLE_API_METRICS=true`;
- full test suite result.

## 18. Recommended Next Steps

No implementation should start from this audit automatically.

The recommended next phase is:

**Monitoring Design**

Before implementation:

1. Enable API metrics only with an explicit deployment decision.
2. Define a unified operation correlation ID contract.
3. Specify domain backlog/last-success/oldest-pending metrics.
4. Define append-only attempt/Provider ledgers after G5 and G2 decisions.
5. Define PostgreSQL data-integrity checks and alert severity.
6. Define alert rules and contact channels.
7. Preserve Transfer and Squad boundaries.
8. Keep Phase 3 Retry/Recovery paused until separate approval.

## 19. Final Audit Verdict

**PASS WITH GAPS**

The repository has a real monitoring foundation: HTTP request IDs, Worker/Provider/Scheduler metrics, structured job logs, domain state, a Prometheus/Grafana stack, and runtime samples proving some metrics are active.

It is not sufficient for complete Player operational visibility. API metrics are disabled, entity correlation is weak, no alerts exist, database integrity monitoring is absent, and historical execution tracing is incomplete.
