# Fover Player System — Monitoring Final Technical Design

**Status:** Design only; not implemented
**Source baseline:** branch `old-working`, HEAD `4a4af0375b16775e2c605142800a439cb5a4afa8`
**Scope:** Player System monitoring, observability, alerts, and dashboards
**Exclusions:** Transfer Phase 1, Squad Auto Sync Phase 2, Retry/Recovery Phase 3

## 1. Executive Summary

The recommended design extends the existing Prometheus, Grafana, Worker metrics, APScheduler listener, and structured application logging. It does not introduce a second monitoring stack or a universal retry ledger.

The design has five principles:

1. Metrics identify aggregate health and trends.
2. Logs identify one failed operation and its affected entities.
3. PostgreSQL domain state identifies outstanding or historical business work.
4. Read-only integrity checks verify relationships without changing data.
5. Alerts notify operators; they do not execute business recovery.

The existing architecture is sufficient for the first monitoring release:

- API metrics remain optional and isolated;
- Worker metrics remain the authoritative process/scheduler/Provider scrape;
- Prometheus remains the metric store;
- Grafana remains the operator dashboard;
- Alertmanager or Grafana alerting is a separate deployment decision;
- Redis remains cache/notification infrastructure, not the monitoring source of truth;
- entity-level investigation uses logs and domain tables, not high-cardinality metric labels.

The Phase 4 monitoring design does not add Retry/Recovery behavior. It observes existing domain states and does not change:

- the Transfer Phase 1 evidence lifecycle;
- the closed Squad Auto Sync workflow;
- existing Injury retry semantics;
- lineup retry semantics;
- Player profile refresh scope;
- Provider retry or quota policy.

## 2. Existing Architecture and Evidence

### Verified existing implementation

**Metrics**

- [`app/monitoring.py`](../app/monitoring.py#L13) defines HTTP, dependency, Scheduler, sync, finalization, Provider, and closed Squad metrics.
- [`observe_sync()`](../app/monitoring.py#L294) records outcome, failure category, duration, and structured logs.
- [`FootballAPIClient.request()`](../app/services/base/football_client.py#L145) records terminal Provider status, duration, and retry counts.
- [`FootballAPIClient.request_with_metadata()`](../app/services/base/football_client.py#L184) returns status and Retry-After diagnostics.

**HTTP/API**

- [`MonitoringMiddleware`](../app/monitoring.py#L210) generates or accepts `X-Request-ID`.
- [`app/main.py`](../app/main.py#L126) includes `/metrics` only when `ENABLE_API_METRICS=true`.
- Docker currently sets `ENABLE_API_METRICS=false` in [`docker-compose.yml`](../docker-compose.yml#L15).
- Runtime `/metrics` from the API returned 404.

**Worker/Scheduler**

- [`worker.py`](../worker.py#L16) starts a metrics server on port 8001.
- [`scheduler_service.py`](../scheduler_service.py#L10) sets `fover_scheduler_up`.
- [`LiveUpdateScheduler`](../app/services/scheduler.py#L456) registers a submitted/executed/missed/error listener.
- Relevant Scheduler jobs include lineup, event, injury, finalization, and a disabled Squad job.

**Prometheus/Grafana**

- [`prometheus.yml`](../prometheus.yml) scrapes API, Worker, PostgreSQL, Redis, and cAdvisor targets.
- [`fover-backend-monitoring.json`](../grafana/dashboards/fover-backend-monitoring.json) contains HTTP, cache, Scheduler, sync, dependency, and Provider panels.

**Notifications**

- [`notification.py`](../app/services/notification.py#L17) implements Firebase Match notifications with Redis queue/dead-letter handling.
- It is a business notification mechanism, not an infrastructure incident alert channel.

**Domain state**

- [`Player`](../app/models/player.py#L6) has canonical identity and profile fields.
- [`PlayerTeamMembership`](../app/models/player_team_membership.py#L7) has unique current membership protection.
- [`PlayerTeamTransferEvidence`](../app/models/player_team_transfer_evidence.py#L12) exposes Transfer business state.
- [`MatchInjurySyncState`](../app/models/injury.py#L110) exposes status, timestamps, last error, next eligibility, failure count, and claim token.
- [`MatchLineupFinalization`](../app/models/match_lineup_finalization.py#L6) exposes status, attempt count, failure category/reason, and timestamps.
- [`TeamSquadSyncState`](../app/models/team_squad_sync_state.py#L7) exposes closed Squad state and metrics.

### Runtime evidence

The previous audit observed:

- Worker `fover_scheduler_up=1`;
- Worker Provider `/fixtures` and `/injuries` success/failure samples;
- Fixture sync failure metric;
- API `/metrics` 404;
- Worker logs showing started/completed jobs and live-Match processing.

These observations do not prove live database integrity or current API metrics configuration in a different environment.

## 3. Monitoring Gap Analysis

| Gap | Existing evidence | Risk | Design response |
|---|---|---|---|
| API metrics disabled | Docker sets metrics off and runtime 404 | Missing API HTTP/sync view | Separate API decision; reuse middleware if enabled |
| No entity correlation | X-Request-ID is API-only | Hard to join logs and failures | Structured operation/correlation IDs in logs |
| No last/next job metrics | APScheduler has internal next-run state | Cannot alert stale jobs from Prometheus | Add bounded job timing gauges |
| No retry backlog metrics | Domain states exist but no gauges | Stuck retry work invisible | Read domain state via repository or add state gauges |
| No integrity metrics | Constraints exist but no ongoing scan | Duplicates/orphans may remain unseen | Read-only scheduled/manual checks |
| No alerts | No rules/Alertmanager | Failures require manual review | Add alert rules and existing notification bridge |
| No entity-level history | Logs and latest business state only | Recurring failures are hard to investigate | Correlation IDs plus log retention; no ledger by default |
| Closed Squad metrics visible | Existing Squad metrics are registered | Could confuse Monitoring with resumed Phase 2 | Dashboard label closed/disabled and exclude from default Player overview |

## 4. Design Goals and Non-Goals

### Goals

- determine whether Player modules execute;
- distinguish success, partial, skipped, failed, and never-executed states;
- measure provider availability and duration;
- detect database/integrity/scheduler/worker problems;
- give operators entity identifiers for investigation;
- minimize application overhead;
- reuse Prometheus, Grafana, logs, and existing metrics;
- preserve no-recovery and no-correction boundaries.

### Non-goals

- automatic data repair;
- Provider retry policy changes;
- business recovery ledgers;
- Phase 1 Transfer redesign;
- Phase 2 Squad activation;
- Phase 3 implementation or gate resolution;
- new Provider polling;
- high-cardinality Prometheus entity labels;
- automatic data deletion or retention cleanup.

## 5. Proposed Monitoring Architecture

### Architecture diagram

```text
API Process
  -> optional /metrics
  -> optional HTTP metrics and request logs
  -> X-Request-ID
  -> manual Player sync operations

Worker Process
  -> /metrics on 8001
  -> Scheduler lifecycle metrics
  -> job listener metrics/logs
  -> Provider metrics/logs
  -> domain sync/decorator metrics

Provider
  -> existing HTTP client
  -> status/duration/retry/validation diagnostics

Domain Services
  -> existing business state/log updates
  -> no automatic monitor writes

PostgreSQL
  -> business/sync/claim/evidence state
  -> read-only integrity queries

Prometheus
  -> API target if enabled
  -> Worker target
  -> PostgreSQL/Redis/cAdvisor exporters
  -> optional recording rules

Grafana
  -> dashboards
  -> operator filters
  -> optional alert rules

Alert delivery
  -> Alertmanager or approved external notification bridge
  -> NOT the existing Firebase Match notification queue

Application logs
  -> correlation IDs and entity IDs
  -> centralized log collection if available
```

### Monitoring ownership

| Layer | Owner | Persistence |
|---|---|---|
| HTTP request metrics/logs | API middleware | Prometheus/log collector |
| Worker/Scheduler metrics | Worker | Prometheus |
| Provider metrics/logs | Provider/HTTP client | Prometheus/log collector |
| Sync outcome/duration | decorators/domain jobs | Prometheus/domain state/log |
| Integrity checks | read-only repository/job | metric result/log |
| Historical entity failure | structured logs/domain state | log retention/business state |
| Alerts | Prometheus/Grafana/Alertmanager | alert system |

No new monitoring database table is required.

## 6. Sync Monitoring Design

### 6.1 Standard outcome contract

Monitoring should use outcome strings without changing domain behavior:

| Outcome | Meaning | Processing count |
|---|---|---|
| `SUCCESS` | operation completed and all required business writes succeeded | created/updated/skipped/failed counts |
| `PARTIAL` | operation completed but some valid work was omitted or unresolved | failed/skipped/unresolved counts |
| `FAILED` | operation did not complete successfully | error category and affected entity |
| `SKIPPED` | operation ran but intentionally did not process work | skip reason |
| `NEVER_EXECUTED` | no job execution record existed in the observed window | no process counts |

Existing modules should map their result dictionaries to these categories in instrumentation only. Instrumentation must not override domain state.

### 6.2 Generic sync signals

Extend existing `observe_sync` usage only with bounded labels:

| Signal | Type | Meaning |
|---|---|---|
| `fover_sync_started_total` | Counter | operation entered |
| `fover_sync_completed_total` | Counter | operation returned a bounded outcome |
| `fover_sync_duration_seconds` | Histogram | operation duration |
| `fover_sync_records_processed_total` | Counter | records selected/processed |
| `fover_sync_records_created_total` | Counter | business records created |
| `fover_sync_records_updated_total` | Counter | business records updated |
| `fover_sync_records_skipped_total` | Counter | records skipped |
| `fover_sync_records_failed_total` | Counter | records failed |
| `fover_sync_last_success_timestamp` | Gauge | last successful completion |
| `fover_sync_last_failure_timestamp` | Gauge | last failure |

Recommended bounded labels:

- `module`;
- `operation`;
- `outcome`;
- `failure_category`.

Do not use Player, Team, Match, request, or correlation IDs as metric labels.

### 6.3 Module-specific design

#### Player identity

Existing signals:

- `PlayerIdentityResolutionService` readiness classification;
- missing lineup identity records.

Required monitoring:

- resolution attempts;
- unresolved count;
- terminal conflict count;
- retryable count;
- last resolution success/failure;
- affected Match/Player/Team in logs, not metrics.

#### Player Master/profile

Current state:

- no full profile refresh lifecycle;
- `updated_at` is not profile-refresh evidence.

Required monitoring:

- Player upsert success/failure;
- conflict count;
- missing profile field count only in read-only integrity checks;
- no assumed scheduled profile refresh.

Do not create a profile refresh metric family until G4 scope is approved.

#### Membership

Required:

- membership reconciliation started/completed;
- created/closed/current row counts;
- identity conflict count;
- omitted/incoming member count;
- transfer evidence interaction outcome.

Business state remains in `player_team_memberships`.

#### Transfer handling

Reuse existing evidence state. Monitor:

- PENDING count;
- CONFIRMED/CANCELLED/REJECTED transitions;
- oldest PENDING age;
- stale evidence expiry result;
- no generic retry failure as transfer proof.

No Phase 1 state semantics change.

#### Injury

Reuse existing sync state and Scheduler execution summary.

Required:

- candidates;
- attempted;
- Provider call count;
- success/empty/failure/skipped;
- cache invalidation failure;
- execution duration;
- last success.

No retry/EXHAUSTED/ledger change is proposed.

#### Lineup

Reuse finalization state.

Required:

- REQUIRED/RETRYABLE/TERMINAL/SUCCESS counts;
- oldest retryable age;
- attempts;
- partial identity count;
- analytics projection failure;
- finalization duration;
- last success.

No lineup retry policy change.

#### Match events/player events

Reuse Event sync observer and Match Event state.

Required:

- active Match candidates;
- processed/skipped/success/failed;
- canonical Team identity failure;
- Player identity resolution failure;
- event replacement count;
- last success.

Redis remains a candidate source hint, but the monitoring design should expose whether PostgreSQL candidate reconstruction is unavailable if Redis loss is detected.

## 7. Provider Monitoring Design

### 7.1 Three separate counters

The design must preserve:

1. **HTTP request count** — actual outbound HTTP attempt;
2. **sync operation count** — logical business sync execution;
3. **business record count** — Player/Match/Team/Injury/Event records written or evaluated.

Example:

```text
1 Squad operation
  -> 2 HTTP page requests
  -> 25 Player records processed
```

### 7.2 Existing metrics

Reuse:

- `fover_provider_requests_total`;
- `fover_provider_request_duration_seconds`;
- `fover_provider_retries_total`.

Extend labels only within a bounded set:

- `module`;
- `operation`;
- `method`;
- `endpoint`;
- `status_class`;
- `failure_category`.

Do not add Provider response payload or entity IDs.

### 7.3 Proposed Provider metrics

| Metric | Type | Labels | Meaning | Collection point |
|---|---|---|---|---|
| `fover_provider_requests_actual_total` | Counter | module, operation, endpoint, outcome | actual HTTP attempts | HTTP client after response/exception |
| `fover_provider_duration_seconds` | Histogram | module, operation, endpoint | response/exception duration | HTTP client |
| `fover_provider_http_status_total` | Counter | module, operation, endpoint, status_class | bounded HTTP status family | HTTP client |
| `fover_provider_timeout_total` | Counter | module, operation, endpoint | timeout count | HTTP client |
| `fover_provider_validation_failure_total` | Counter | module, operation, failure_category | response validation failure | Service/SyncService |
| `fover_provider_origin_module_requests_total` | Counter | module, operation | Provider calls attributable to domain | HTTP client context |

Existing `fover_provider_requests_total` should remain for compatibility. Future code may add origin labels in logs; Prometheus labels should stay bounded.

### 7.4 Provider credit boundary

The design must not calculate billing or remaining quota. It can record actual HTTP attempts.

G2 remains unresolved:

- billing conversion;
- credit cost;
- Provider plan quota;
- failed request billing.

Provider metrics do not imply credit consumption.

## 8. Data Integrity Monitoring Design

### 8.1 Check architecture

Use read-only SQL and existing transactions. Do not automatically correct data.

Checks should run:

- passive: during synchronization validation;
- scheduled: low-frequency approved maintenance checks;
- manual: operator investigation.

No check should execute a full-table scan inside every API request or transaction.

### 8.2 Player checks

| Check | Detection method | Source | Severity | Result |
|---|---|---|---|---|
| Duplicate canonical identity | Group `(provider, provider_id)` and unique constraint verification | `players` | Critical | metric/log/manual action |
| Missing canonical Player | referenced Provider ID with no resolved local row | Membership/lineup/event/Injury references | High | unresolved count |
| Missing required profile data | approved completeness fields only | `players` | Warning | field/category count |
| Invalid provider ID | null/empty/non-numeric where contract requires numeric | `players` | High | invalid count |

Profile completeness fields are not approved until G4.

### 8.3 Membership checks

| Check | Detection method | Severity |
|---|---|---|
| More than one current row per Provider/Player | unique index and read-only query | Critical |
| Current membership references missing Player | FK/read-only join | Critical |
| Current membership references missing Team | FK/read-only join | Critical |
| conflicting provider Team identity | Team Master/provider identity join | High |
| historical overlap with invalid dates | temporal range validation | Medium |

### 8.4 Transfer checks

Read-only only:

- PENDING age;
- PENDING without expiry;
- PENDING generation inconsistency;
- confirmed evidence missing membership IDs;
- stale PENDING beyond policy window.

This is evidence visibility, not Phase 1 behavior changes.

### 8.5 Injury checks

| Check | Severity |
|---|---|
| Injury row missing Match or canonical identities | High |
| sync state missing for eligible Match | Warning |
| stale claim/expired PENDING claim | High |
| repeated failure count/age | Warning/High based on approved policy |
| unresolved Player identity in Injury record | High |

No injury retry policy is changed.

### 8.6 Lineup checks

| Check | Severity |
|---|---|
| lineup reference missing canonical Player | High |
| unresolved slot remains retryable/terminal | Warning/High |
| finalization SUCCESS missing expected projection | High |
| terminal finalization with no reviewable reason | High |
| duplicate lineup business key | Critical |

### 8.7 Event checks

| Check | Severity |
|---|---|
| event Team ID has no canonical Team | High |
| event Player ID unresolved | High |
| event Team outside Match participants | Critical |
| duplicate event business key | Critical |
| active Match candidate missing due Redis loss | Warning |

### 8.8 Integrity result metrics

| Metric | Type | Labels | Meaning |
|---|---|---|---|
| `fover_integrity_check_total` | Counter | check, result | check executions |
| `fover_integrity_violations` | Gauge | check, severity | current violation count |
| `fover_integrity_check_last_success_timestamp` | Gauge | check | last successful check |
| `fover_integrity_check_last_failure_timestamp` | Gauge | check | check execution failure |

Entity values stay in SQL/log output, not labels.

## 9. Structured Logging Design

### 9.1 Required log fields

Common fields:

- `timestamp`;
- `environment`;
- `service`;
- `module`;
- `operation`;
- `operation_id`/`correlation_id`;
- `worker_id` if applicable;
- `outcome`;
- `duration_ms`;
- `error_type`;
- `provider_status`;
- `provider_operation`;

Applicable entity fields:

- `player_id`;
- `provider_player_id`;
- `team_id`;
- `provider_team_id`;
- `match_id`;
- `provider_fixture_id`;
- `league_id`.

Local and Provider IDs must be labeled separately.

### 9.2 Operation flow

Recommended correlation propagation:

```text
API X-Request-ID
  -> request
  -> service
  -> provider call
  -> repository
  -> database

Scheduler execution_id
  -> job start/result
  -> SyncService
  -> Provider call
  -> repository
  -> database
```

Existing Scheduler `execution_id` in the Injury job should become a common pattern for domain jobs. It must not be a Prometheus label.

API request IDs and Scheduler execution IDs are separate if no API/Scheduler link exists.

### 9.3 Safe log format

Prefer structured JSON logging at deployment level while preserving existing Python logger text.

Do not log:

- API keys;
- Authorization headers;
- cookies;
- JWT/FCM tokens;
- raw Provider payload;
- credentials;
- full personal profile payload.

Sanitize exception messages using the existing Provider sanitizer pattern.

### 9.4 Failure log

Every failed domain operation should include:

- operation;
- entity identity;
- outcome;
- error category;
- provider status, if applicable;
- attempt number;
- duration;
- commit outcome;
- correlation/operation ID.

Avoid logging success if business result is partial.

## 10. Scheduler / Worker Monitoring Design

### 10.1 Process, Scheduler, and job are separate signals

| Signal | Meaning |
|---|---|
| process up | container/process health |
| metrics reachable | monitoring endpoint reachable |
| Scheduler up | APScheduler started |
| job scheduled | registered with trigger |
| job submitted | actual execution started |
| job executed | APScheduler callback completed |
| job missed | trigger missed |
| job failed | exception after callback start |

A Worker health check alone does not prove jobs run.

### 10.2 Worker metrics

Reuse existing `fover_scheduler_up`.

Proposed:

| Metric | Type | Labels | Meaning |
|---|---|---|---|
| `fover_worker_up` | Gauge | worker | process health |
| `fover_worker_start_timestamp` | Gauge | worker | process start |
| `fover_worker_last_heartbeat_timestamp` | Gauge | worker | process heartbeat |
| `fover_scheduler_up` | Gauge | -- | existing Scheduler state |
| `fover_scheduler_job_scheduled` | Gauge | job | registered job |
| `fover_scheduler_job_last_submission_timestamp` | Gauge | job | last submitted |
| `fover_scheduler_job_last_success_timestamp` | Gauge | job | last successful result |
| `fover_scheduler_job_last_failure_timestamp` | Gauge | job | last failed result |
| `fover_scheduler_job_next_run_timestamp` | Gauge | job | existing APScheduler next run |
| `fover_scheduler_job_duration_seconds` | Histogram | job | callback duration |
| `fover_scheduler_job_records_processed` | Gauge/Counter | job, outcome | job processing volume |

Existing `SCHEDULER_JOB_RUNS` and `SCHEDULER_JOB_ERRORS` remain.

The `worker` label must use a bounded Worker instance name/role, not container ID or hostname with unbounded cardinality.

### 10.3 Missed/skipped distinction

Metrics/logs must distinguish:

- APScheduler missed trigger;
- lock contention;
- cooldown;
- no eligible candidates;
- provider failure;
- invalid Match status;
- domain failure.

### 10.4 Restart visibility

Worker process up/heartbeat and start timestamp can detect restart. Claim/recovery history remains in existing domain state and logs; no ledger is proposed.

## 11. Prometheus Metrics Specification

### 11.1 Existing metrics to preserve

Reuse the following names:

- `fover_http_requests_total`;
- `fover_http_request_latency_seconds`;
- `fover_http_exceptions_total`;
- `fover_postgres_up`;
- `fover_redis_up`;
- `fover_scheduler_up`;
- `fover_scheduler_job_runs_total`;
- `fover_scheduler_job_errors_total`;
- `fover_sync_total`;
- `fover_sync_duration_seconds`;
- `fover_sync_retries_total`;
- `fover_provider_requests_total`;
- `fover_provider_request_duration_seconds`;
- `fover_provider_retries_total`;
- `fover_finalization_total`.

No existing metric names should be changed for compatibility.

### 11.2 Proposed metric table

| Metric | Type | Labels | Meaning | Collection point |
|---|---|---|---|---|
| `fover_worker_up` | Gauge | worker | Worker process alive | Worker startup/heartbeat |
| `fover_worker_last_heartbeat_timestamp` | Gauge | worker | heartbeat | Worker |
| `fover_scheduler_job_scheduled` | Gauge | job | job registered | Scheduler start |
| `fover_scheduler_job_last_success_timestamp` | Gauge | job | last successful callback | listener |
| `fover_scheduler_job_last_failure_timestamp` | Gauge | job | last failed callback | listener |
| `fover_scheduler_job_next_run_timestamp` | Gauge | job | APScheduler next run | Scheduler refresh |
| `fover_sync_started_total` | Counter | module, operation | sync entered | decorator/service |
| `fover_sync_completed_total` | Counter | module, operation, outcome | sync completed | decorator/service |
| `fover_sync_records_processed_total` | Counter | module, operation | records evaluated | domain job |
| `fover_sync_records_failed_total` | Counter | module, operation, failure_category | records failed | domain job |
| `fover_sync_last_success_timestamp` | Gauge | module, operation | last successful execution | service/job |
| `fover_sync_last_failure_timestamp` | Gauge | module, operation | last failed execution | service/job |
| `fover_integrity_check_total` | Counter | check, result | integrity check execution | check runner |
| `fover_integrity_violations` | Gauge | check, severity | current violations | check runner |
| `fover_integrity_check_last_success_timestamp` | Gauge | check | last successful check | check runner |
| `fover_provider_http_status_total` | Counter | module, operation, endpoint, status_class | Provider status family | HTTP client |
| `fover_provider_timeout_total` | Counter | module, operation, endpoint | timeout count | HTTP client |
| `fover_provider_validation_failure_total` | Counter | module, operation, failure_category | invalid response | domain |

### 11.3 Cardinality constraints

Forbidden metric labels:

- `player_id`;
- `team_id`;
- `match_id`;
- `provider_player_id`;
- `provider_team_id`;
- `provider_fixture_id`;
- `request_id`;
- `correlation_id`;
- container UUID;
- raw endpoint parameters.

Endpoint is bounded to route template or URL path; query parameters are not labels.

## 12. Grafana Dashboard Specification

### 12.1 Player System Overview

Panels:

- Worker and Scheduler up;
- API metrics availability;
- PostgreSQL/Redis health;
- Provider status;
- recent sync failures;
- integrity violation gauges;
- last successful Player job;
- oldest pending domain work.

Time range: 6h/24h/7d.
Filters: environment, service, module.

### 12.2 Sync Operations

Panels:

- starts/completions by module/outcome;
- success/partial/failure rate;
- processing volume;
- duration percentiles;
- last success/failure;
- zero-record executions.

Time range: 15m/6h/24h.

Operator interpretation:

- a run with `NEVER_EXECUTED` is different from a run with `SKIPPED`;
- partial and failed must not be summarized as success.

### 12.3 Provider Health

Panels:

- request rate;
- status family;
- timeout/429/5xx;
- duration;
- validation failures;
- success/failure by module.

No credit/quota count.

### 12.4 Scheduler / Worker Health

Panels:

- process/Scheduler up;
- job runs/errors/missed;
- last/next execution;
- duration;
- lock/skipped counts;
- Worker heartbeat/restart.

### 12.5 Data Integrity

Panels:

- duplicate canonical identity count;
- current membership conflicts;
- unresolved Player references;
- stale/invalid evidence states;
- Injury/lineup/event violation counts;
- last integrity check timestamp.

No data repair controls.

### 12.6 Error and Failure Overview

Panels:

- HTTP 5xx;
- Provider failures;
- domain failure categories;
- commit ambiguity;
- unresolved identity;
- dead-letter notifications;
- repeated Scheduler/Worker failures.

Grafana should link to log search parameters, not embed entity values in metrics.

## 13. Alerting Design

### 13.1 Alert classes

| Severity | Use |
|---|---|
| Critical | service unavailable, integrity violation, repeated commit ambiguity |
| High | Worker/Scheduler loss, repeated Provider failures, stale recovery work |
| Warning | partial sync, low integrity issue, single dependency degradation |
| Informational | successful recovery, Worker restart, scheduled integrity completion |

### 13.2 Alert categories

**Critical**

- PostgreSQL or Redis unavailable;
- duplicate canonical Player or one-current-membership violation;
- event Team outside Match participants;
- ambiguous commit outcome repeated.

**High**

- Scheduler unavailable;
- Worker unavailable;
- job has not executed within a defined policy window;
- repeated injury/lineup/event failures;
- stale claim beyond lease policy;
- integrity scan execution failure.

**Warning**

- partial sync;
- unresolved identity backlog;
- 429/5xx increase;
- metrics endpoint unavailable;
- oldest pending work exceeds a domain-specific age.

**Informational**

- Worker restart;
- successful recovery;
- integrity check completed.

### 13.3 Required alert context

Every alert must include:

- environment;
- service;
- module/job;
- severity;
- first and last seen;
- affected aggregate;
- recommended runbook/link;
- correlation/search parameters.

Alerts must not include raw credentials or Provider secrets.

### 13.4 Deduplication and recovery

- group by environment + alert class + job/module;
- suppress duplicate warnings for one incident window;
- include recovery/clear notification;
- avoid alerting on one partially observed scrape;
- retain alert silence only for approved maintenance.

Threshold values require operational evidence and are marked:

**THRESHOLD DECISION REQUIRED**

No numeric alert threshold is finalized in this design.

### 13.5 Notification delivery

Existing Firebase Match notifications are unsuitable for infrastructure incidents.

Recommended delivery path:

```text
Prometheus/Grafana alert
  -> Alertmanager or existing approved incident bridge
  -> approved destination
```

Alert delivery mechanism is a `NEW COMPONENT REQUIRED` only if Alertmanager/integrations are not already deployed. Grafana managed alerting may be reused if operator-configuration is approved.

## 14. Monitoring Reliability Design

### Failure isolation

Monitoring operations must never block or fail business sync due to:

- missing metrics directory;
- Prometheus registration conflict;
- log transport failure;
- unavailable notification service;
- Grafana/Prometheus unavailable.

Metric/log updates should be best-effort and outside critical commit paths where possible.

### Monitoring component failures

| Failure | Detection | Operator response |
|---|---|---|
| Prometheus unavailable | missing scrape rate/Alertmanager connectivity | external uptime check |
| metrics endpoint unavailable | target down | container/route diagnosis |
| Grafana unavailable | health check/enterprise monitor | restart/redeploy approved |
| Worker metrics unavailable | scrape target down | Worker health and container check |
| Alert delivery failure | delivery status | separate delivery monitor |
| Stale metrics | last scrape timestamp | target/staleness alert |
| missing job submissions | last-run timestamp | Scheduler/Worker diagnosis |

No monitoring failure should trigger a Provider API call.

## 15. Historical Visibility and Retention

### Metrics

Owned by Prometheus.

Use:

- counters for executions/failures;
- gauges for current state;
- histograms for duration;
- recording rules for stable queries.

Final retention remains a deployment decision.

### Application logs

Owned by container log collection or the approved centralized log system.

Logs are the entity-level investigation source.

No log secrets or raw Provider payloads.

### Operational sync history

Use existing domain state:

- lineup finalization;
- Injury state;
- Transfer evidence;
- Squad state;
- Team/Membership state.

Do not introduce a new ledger by default.

If evidence requires recurring attempt history after G5 and G2 decisions, that is a Phase 3 ledger question, not a monitoring design change.

### Data retention

Metrics/log/domain retention are separate decisions:

- retention period;
- storage class;
- partition/rotation;
- log sampling;
- privacy/compliance.

All final retention periods are:

**THRESHOLD DECISION REQUIRED / RETENTION DECISION REQUIRED**

## 16. API `/metrics` Decision

### Design recommendation

Enable API `/metrics` only if an API dashboard/SLA requires HTTP and API-origin sync metrics.

Otherwise, expose no public API metrics in the initial monitoring release.

The API and Worker should use separate Prometheus targets because they serve different process roles.

Recommended:

- Worker: scrape `worker:8001/metrics`;
- API: if enabled, scrape `api:8000/metrics`;
- no duplicate registration inside the same process;
- do not scrape API metrics for Scheduler/Worker state.

Do not enable API metrics in this design task. It remains a future deployment decision.

### Why

- API metrics do not replace Worker Scheduler/Provider metrics;
- enabling API metrics duplicates application decorators only if API sync work executes;
- HTTP metrics are useful for manual/API operations;
- API metrics currently 404 due to explicit Docker configuration;
- enabling it can be backward-compatible and low risk, but must be tested.

## 17. Performance and Capacity Considerations

### Application impact

- metric increment/update is low cost;
- histograms should use bounded labels;
- structured log fields add modest cost;
- integrity checks must run outside request hot paths;
- notifications must be asynchronous and outside sync transactions;
- monitoring failures must be isolated.

### Database impact

- no integrity query on every API request;
- scheduled read-only checks use bounded/credentialed windows;
- no full-table scan in normal sync;
- future integrity jobs should use indexes and pagination.

### Provider impact

- no monitoring call adds HTTP Provider requests;
- Provider metrics are derived from existing calls;
- Grafana/Prometheus do not query API-Football.

### Redis impact

- no extra active-Match keys;
- no monitoring polling loop;
- notification queue remains separate from operational alerts.

## 18. Reuse / Extend / New Component Matrix

| Capability | Classification | Rationale |
|---|---|---|
| Prometheus | REUSE EXISTING | already deployed and scraping |
| Grafana | REUSE EXISTING | existing dashboard and datasource |
| Worker metrics endpoint | REUSE EXISTING | already running |
| `/metrics` route | EXTEND EXISTING | registered behind config; API decision required |
| HTTP middleware | REUSE EXISTING | already provides request IDs/durations |
| Sync observer | EXTEND EXISTING | add bounded outcomes and timestamps |
| Scheduler listener | EXTEND EXISTING | already logs run/missed/error |
| Domain state visibility | REUSE EXISTING | latest state already in PostgreSQL |
| Read-only integrity checks | NEW COMPONENT REQUIRED | no existing scheduled scan |
| Alert delivery | NEW COMPONENT REQUIRED or Grafana/Alertmanager extension | no operational alert path |
| Correlation/log collection | EXTEND EXISTING | log IDs exist partially |
| Provider HTTP metrics | EXTEND EXISTING | origin/module context missing |
| Historical execution ledger | NOT REQUIRED | domain state/logs can be first implementation |
| Firebase notification queue | NOT REQUIRED | business notifications, not infrastructure alerts |
| Universal retry queue | NOT REQUIRED | explicitly outside monitoring design |
| Auto data repair | NOT REQUIRED | prohibited |

## 19. Verification Strategy

### Unit tests

- metric name/label cardinality;
- outcome mapping;
- duration update;
- last-success/failure timestamp;
- structured log field serialization;
- check violation counting;
- alert deduplication input.

### Integration tests

- API middleware request ID;
- Worker metrics endpoint;
- Prometheus scrape target;
- Scheduler listener event mapping;
- Provider status classification;
- domain operation log fields;
- read-only integrity check isolation.

### Docker runtime verification

- separate API/Worker targets;
- Prometheus target health;
- Worker Scheduler gauge;
- Grafana datasource and panels;
- metrics endpoint enabled/disabled behavior;
- no 404 scrape loop;
- no monitoring failure affecting business process.

### Production verification

No production verification is proposed in this design task.

Before approval, require:

- approved alert destinations;
- threshold evidence;
- retention policy;
- API metrics deployment decision.

No verification result can be reported until executed.

## 20. Unresolved Decisions and Evidence Gaps

| Decision/evidence | Status |
|---|---|
| API metrics enablement | Decision required |
| Alert delivery platform | Alertmanager vs Grafana vs existing approved bridge |
| Alert thresholds | THRESHOLD DECISION REQUIRED |
| Leader/heartbeat interval | no approved value |
| Domain integrity check schedule | decision required |
| Integrity check timeout/batch size | decision required |
| Log retention | RETENTION DECISION REQUIRED |
| Metrics retention | RETENTION DECISION REQUIRED |
| Centralized log platform | not documented |
| Alert destination/on-call routing | missing |
| Live database integrity state | not queried |
| Live Redis state | not queried |
| Provider quota/billing | G2 unresolved |
| Profile refresh scope | G4 unresolved |
| Retry ledger/retention | G5 unresolved |

These gaps do not prevent a complete monitoring design. They isolate deployment/threshold decisions.

## 21. Implementation Dependencies

Before implementation:

1. approve API metrics behavior;
2. approve alert delivery platform and severity routing;
3. approve threshold baselines;
4. approve integrity check scope and schedule;
5. establish log retention and central log access;
6. establish allowed metric label set;
7. establish Worker/Scheduler instance naming;
8. preserve Phase 1 and Phase 2 boundaries;
9. keep Phase 3 paused;
10. prepare Grafana/Prometheus changes in a separately approved implementation plan.

Implementation must not:

- activate Squad Auto Sync;
- modify Transfer evidence;
- introduce retry ledgers;
- change Provider retry behavior;
- create production data corrections;
- add Provider calls for monitoring.

## 22. Final Technical Design Verdict

# FINAL DESIGN COMPLETE WITH EVIDENCE GAPS

The design is sufficiently complete to guide a separate implementation plan:

- existing Prometheus/Grafana/Worker infrastructure is reused;
- API and Worker metric boundaries are defined;
- sync, Provider, integrity, Scheduler, Worker, logging, alerting, and historical visibility are specified;
- high-cardinality labels are excluded;
- no new database ledger is proposed;
- Phase 1, Phase 2, and Phase 3 boundaries are preserved.

Remaining evidence gaps are isolated to:

- API metrics deployment decision;
- alert delivery platform;
- threshold values;
- check schedule/batch limits;
- log/metric retention;
- live database/Redis state;
- Provider quota/billing;
- profile scope.

No implementation should start until explicit user approval of this design and a separate implementation plan.
