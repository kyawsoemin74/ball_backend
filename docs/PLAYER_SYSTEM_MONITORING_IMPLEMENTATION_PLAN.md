# Fover Player System — Phase 4 Monitoring Implementation Plan

**Status:** Planning only; no implementation authorized
**Baseline:** branch `old-working`, HEAD `4a4af0375b16775e2c605142800a439cb5a4afa8`
**Primary authority:** `docs/PLAYER_SYSTEM_MONITORING_FINAL_TECHNICAL_DESIGN.md`

## 1. Executive Summary

This plan converts the approved Monitoring Final Technical Design into an ordered implementation plan for the existing Fover monitoring stack.

The implementation should reuse:

- FastAPI monitoring middleware;
- `app/monitoring.py`;
- Worker port 8001 metrics;
- Prometheus;
- Grafana;
- APScheduler listener events;
- existing domain state;
- existing structured log fields.

The implementation should not:

- introduce a new monitoring platform;
- create an operational database ledger;
- activate or modify Squad Auto Sync;
- reopen or modify Transfer Handling;
- resume Retry/Recovery implementation;
- change Provider retry behavior;
- add Provider monitoring calls;
- add destructive or automatic data integrity repair;
- create or apply database migrations.

The plan separates implementation work from unresolved decisions:

- API `/metrics` remains a deployment decision.
- Alert thresholds and notification destination are unresolved.
- Retention periods are unresolved.
- Provider quota/billing conversion is unresolved.
- Profile completeness and retry backlog semantics remain out of scope.

The proposed implementation order is:

1. monitoring foundation verification;
2. bounded correlation and result contracts;
3. Worker/Scheduler metrics;
4. sync outcome instrumentation;
5. Provider error/operation attribution;
6. data-integrity read-only checks;
7. Grafana dashboard extension;
8. alert evaluation preparation;
9. runtime and regression verification.

The plan intentionally does not enable API metrics or activate alerts in the implementation phase until deployment decisions are approved.

## 2. Current Project Baseline

### 2.1 Git baseline

Captured before planning:

- Branch: `old-working`
- HEAD: `4a4af0375b16775e2c605142800a439cb5a4afa8`
- Staged changes: none found
- Modified tracked file:
  - `docs/PLAYER_SYSTEM_RETRY_RECOVERY_EXISTING_IMPLEMENTATION_AUDIT.md`
- Untracked files found:
  - `app/services/player_retry_contract.py`
  - `docs/PLAYER_SYSTEM_MONITORING_EXISTING_IMPLEMENTATION_AUDIT.md`
  - `docs/PLAYER_SYSTEM_MONITORING_FINAL_TECHNICAL_DESIGN.md`
  - `docs/PLAYER_SYSTEM_RETRY_RECOVERY_FINAL_TECHNICAL_DESIGN.md`
  - `docs/PLAYER_SYSTEM_RETRY_RECOVERY_IMPLEMENTATION_PLAN.md`
  - `docs/PLAYER_SYSTEM_RETRY_RECOVERY_IMPLEMENTATION_READINESS_AUDIT.md`
  - `docs/PLAYER_SYSTEM_RETRY_RECOVERY_IMPLEMENTATION_REPORT.md`

The documented baseline should be rechecked before implementation because worktree contents may change.

### 2.2 Existing Monitoring baseline

**Source-verified:**

- [`app/monitoring.py`](../app/monitoring.py#L13) registers HTTP, dependency, Scheduler, sync, Provider, finalization, and closed-Squad metrics.
- [`observe_sync()`](../app/monitoring.py#L294) records sync outcome/duration/failure category and structured logs.
- [`app/main.py`](../app/main.py#L126) includes `/metrics` only when `ENABLE_API_METRICS=true`.
- [`worker.py`](../worker.py#L16) starts metrics on port 8001.
- [`scheduler_service.py`](../scheduler_service.py#L10) sets `SCHEDULER_UP`.
- [`prometheus.yml`](../prometheus.yml) defines fastapi, worker, PostgreSQL, Redis, and cAdvisor targets.
- [`docker-compose.yml`](../docker-compose.yml) sets API metrics off and Worker metrics independent.
- [`grafana/dashboards/fover-backend-monitoring.json`](../grafana/dashboards/fover-backend-monitoring.json) contains the existing dashboard.
- [`app/services/notification.py`](../app/services/notification.py#L17) implements Firebase match notifications, not infrastructure incident alerts.

**Runtime-observed historically:**

- Worker `fover_scheduler_up=1`;
- Worker Provider `/fixtures` and `/injuries` samples;
- Fixture sync failure sample;
- API `/metrics` 404;
- Worker Scheduler/start/completion logs.

These observations are historical and must be reverified in any implementation.

### 2.3 Migration baseline

The Phase 4 implementation does not require a migration by default.

The source migration graph had one Player/Retry graph head:

- `20261202_squad_auto_sync`

No migration or database state change was performed while preparing this plan.

The implementation must recheck the Alembic graph and isolated database if a future implementation phase proposes domain-state storage. The Monitoring Technical Design proposes read-only queries and existing domain state, not a new monitoring table.

## 3. Source Design Traceability

| Design requirement | Implementation plan |
|---|---|
| Reuse existing infrastructure | Extend `app/monitoring.py`, Worker metrics, Prometheus, Grafana |
| Separate sync/Provider/record counts | Add bounded context labels and keep logical counters separate |
| Structured log traceability | Add operation/correlation fields to existing logs |
| Scheduler/Worker health | Add last/next run and heartbeat-style gauges |
| Data-integrity visibility | Add read-only repository/check runner |
| Alerting | Prepare alert specifications only; no activation |
| API `/metrics` | Leave disabled pending explicit security/deployment decision |
| Historical visibility | Use existing domain state/log/Prometheus retention |
| No new ledger | No database table or migration |
| No Phase 1/2/3 changes | Separate regression gates |

## 4. Existing Implementation Reuse Assessment

| Component | Current state | Planned classification |
|---|---|---|
| `app/monitoring.py` | metrics and middleware exist | EXTEND EXISTING |
| `app/main.py` | `/metrics` behind settings | REUSE EXISTING |
| `worker.py` | Worker metrics server exists | EXTEND EXISTING |
| `scheduler_service.py` | Scheduler up gauge exists | EXTEND EXISTING |
| APScheduler listener | run/missed/error events exist | EXTEND EXISTING |
| Football HTTP client | terminal request/duration/retry metrics exist | EXTEND EXISTING |
| Prometheus | deployed and scraping | REUSE EXISTING |
| Grafana | dashboard and datasource exist | EXTEND EXISTING |
| Notification service | Firebase Match notifications | NOT REQUIRED for infrastructure alerts |
| Integrity checks | constraints and some synchronization validation | NEW COMPONENT REQUIRED |
| Operational alert rules | none found | NEW COMPONENT REQUIRED |
| Historical execution ledger | not found | NOT REQUIRED by approved design |
| Retention policy | not found | BLOCKED BY MISSING EVIDENCE |

## 5. Scope and Explicit Exclusions

### In scope

- metrics correctness;
- structured logging fields;
- Scheduler/Worker timing and health;
- sync outcome and processing volume;
- Provider request attribution;
- read-only Player data-integrity checks;
- Grafana panels;
- alert-condition definitions;
- monitoring failure isolation;
- API `/metrics` decision and verification plan.

### Explicit exclusions

- Transfer evidence rule changes;
- Squad Auto Sync activation or repair;
- Retry/Recovery implementation;
- Phase 3 G1–G5 resolution;
- Provider retry behavior;
- Provider API quota or billing implementation;
- Profile refresh implementation;
- automatic database repair;
- database migration unless a future implementation is separately approved;
- real Provider alerts or calls;
- production alert activation.

## 6. Implementation Architecture

### 6.1 Data flow

```text
API or Worker execution
  -> existing operation/service/sync function
  -> bounded outcome context
  -> Prometheus metric update
  -> structured log fields
  -> existing domain state

HTTP Provider call
  -> actual HTTP counter
  -> bounded module/operation/status
  -> duration/timeout/validation metric
  -> no entity label

Scheduler callback
  -> submitted/executed/missed/error listener
  -> job timing/counter gauges
  -> job and entity-level structured logs

PostgreSQL
  -> read-only integrity check queries
  -> count violations
  -> emit metric/log, never repair

Prometheus
  -> scrape existing endpoints
  -> optional recording rules

Grafana
  -> dashboards
  -> approved alert evaluation
```

### 6.2 Monitoring ownership

| Monitoring concern | Owner | Implementation location |
|---|---|---|
| HTTP metrics | API middleware | `app/monitoring.py`, `app/main.py` |
| Provider metrics | HTTP client/Provider wrapper | `app/services/base/football_client.py` |
| Sync metrics | domain SyncService/decorator | `app/monitoring.py`, domain services |
| Scheduler metrics | APScheduler listener | `app/services/scheduler.py`, `scheduler_service.py` |
| Worker metrics | Worker entrypoint | `worker.py`, `app/monitoring.py` |
| Integrity counts | read-only check service | candidate repository/service files |
| Dashboards | Grafana provisioning | existing dashboard JSON |
| Alert definitions | Alertmanager/Grafana | candidate configuration, not activated |

## 7. Workstream Breakdown

### Workstream A — Monitoring Foundation

**Objective:** reuse and stabilize metric registration.

Likely files:

- `app/monitoring.py`
- `app/main.py`
- `worker.py`
- `scheduler_service.py`
- `prometheus.yml`

Tasks:

- verify every metric name is registered once;
- verify multiprocess behavior;
- document API and Worker scrape boundaries;
- preserve existing metric names;
- add `fover_monitoring_*` health metrics only if necessary;
- isolate metric update failures from business operations.

Dependencies:

- API metrics decision;
- Worker instance naming.

### Workstream B — Sync Monitoring

Likely files:

- `app/monitoring.py`
- `app/services/fixture_sync_service.py`
- `app/services/lineup_sync_service.py`
- `app/services/event_sync_service.py`
- `app/services/injury_sync_service.py`
- `app/services/player_sync_service.py`
- `app/services/player_team_membership_service.py`
- Scheduler job methods.

Tasks:

- preserve existing `observe_sync`;
- add bounded outcome mapping;
- distinguish `SUCCESS`, `PARTIAL`, `FAILED`, `SKIPPED`, `NEVER_EXECUTED`;
- add started/completed/duration metrics;
- add record processing counters at domains that return reliable counts;
- add last success/failure gauges;
- use entity IDs in logs, not Prometheus labels.

No business return shape should be altered merely for monitoring.

### Workstream C — Provider Monitoring

Likely files:

- `app/services/base/football_client.py`
- `app/providers/base/football_api_client.py`
- `app/providers/player_provider.py`
- `app/providers/injury_provider.py`
- `app/monitoring.py`.

Tasks:

- count every actual HTTP attempt;
- preserve existing Provider status/duration/retry metrics;
- add bounded HTTP status class and timeout metrics;
- add operation origin in a context object/log field;
- distinguish application sync attempt from physical HTTP request;
- preserve Retry-After metadata without changing retry behavior;
- no automatic billing/quota calculation.

G2 remains blocked for quota/billing alerts.

### Workstream D — Data Integrity Monitoring

Likely files to inspect before implementation:

- `app/models/player.py`
- `app/models/player_team_membership.py`
- `app/models/player_team_transfer_evidence.py`
- `app/models/injury.py`
- `app/models/match_lineup_finalization.py`
- `app/models/match_event.py`
- `app/repositories/*`
- `app/services/*`

Tasks:

- create a read-only check runner;
- add candidate check queries with indexed joins;
- emit violation count and last-success/last-failure metrics;
- log violation identifiers outside metric labels;
- schedule checks only by separately approved configuration;
- no write or repair.

No migration is proposed.

### Workstream E — Structured Logging

Likely files:

- `app/monitoring.py`
- `worker.py`
- `app/services/scheduler.py`
- domain services/repositories;
- Provider client.

Tasks:

- add bounded `operation_id`/`correlation_id`;
- preserve existing `X-Request-ID`;
- add `service`, `module`, `operation`, `outcome`, `duration_ms`;
- add local and Provider entity IDs separately;
- add Provider status/error type;
- sanitize credentials/secrets.

No JSON logging rollout is assumed; preserve text logs unless a centralized logging decision exists.

### Workstream F — Scheduler and Worker Monitoring

Likely files:

- `worker.py`
- `scheduler_service.py`
- `app/services/scheduler.py`
- `app/monitoring.py`
- `docker-compose.yml`.

Tasks:

- preserve `SCHEDULER_UP`;
- add bounded last-success/last-failure/next-run gauges;
- expose Worker heartbeat/start state;
- improve submitted/missed/skipped/error logs;
- keep `max_instances=1` unchanged;
- do not change scheduling intervals or locks.

### Workstream G — Prometheus Metrics

Likely files:

- `app/monitoring.py`
- `app/services/base/football_client.py`
- Worker/Scheduler domain jobs;
- `prometheus.yml`.

Tasks:

- add approved existing-design metrics;
- avoid duplicate names;
- bound label values;
- verify multiprocess output;
- no entity IDs or correlation IDs as labels.

### Workstream H — Grafana Dashboards

Likely files:

- `grafana/dashboards/fover-backend-monitoring.json`
- `grafana/provisioning/dashboards/dashboards.yml`
- `grafana/provisioning/datasources/datasource.yml`
- optionally new dashboard JSON.

Tasks:

- extend existing dashboard first;
- add Player Overview, Sync Health, Provider Health, Scheduler/Worker, Data Integrity, and Error Overview panels only where metrics exist;
- avoid duplicate panels;
- add environment/module filters if metric labels support them;
- no entity high-cardinality variable.

### Workstream I — Alerting and Notifications

Likely files:

- Prometheus rule files if added;
- Grafana provisioning;
- `app/services/notification.py` only for compatibility assessment.

Tasks:

- specify alert conditions in source/configuration after decisions;
- use Prometheus recording/alert rules or approved Grafana alerting;
- do not use Firebase Match notification queue for infrastructure alerts;
- add deduplication/recovery behavior;
- no alert activation in planning.

Alert thresholds and destinations remain blocked.

### Workstream J — Monitoring Reliability

Likely files:

- `app/monitoring.py`
- `worker.py`
- `scheduler_service.py`
- Docker Compose;
- Prometheus config.

Tasks:

- ensure metric update failures are isolated;
- add target/endpoint liveness visibility;
- add stale metric checks;
- ensure monitoring initialization cannot block business startup unless explicitly approved;
- no Provider calls for monitoring health.

### Workstream K — API `/metrics`

Likely files:

- `app/main.py`
- `docker-compose.yml`
- `prometheus.yml`
- `app/monitoring.py`.

Recommended implementation:

- remain disabled for the first implementation;
- keep Worker-only metrics for Worker/Scheduler/Provider operations;
- do not change the fastapi scrape target until API HTTP metrics are approved;
- if later enabled, expose through internal network only and verify 4-worker multiprocess behavior.

The API `/metrics` decision is a **BLOCKED BY MISSING EVIDENCE** deployment policy decision.

### Workstream L — Historical Visibility and Retention

Likely files:

- Grafana/Prometheus configuration;
- logging deployment configuration;
- existing domain repositories.

Tasks:

- use Prometheus for metrics;
- use container/log collector for logs;
- use existing domain state for business history;
- do not add a database ledger;
- no cleanup or retention deletion implementation until policy exists.

Retention periods remain unresolved.

## 8. Prometheus Metrics Specification

### 8.1 Reuse existing metrics

| Metric name | Type | Labels | Purpose | Source | Existing/New | Test |
|---|---|---|---|---|---|---|
| `fover_http_requests_total` | Counter | method, endpoint, http_status | API request count | middleware | EXISTING | label/response test |
| `fover_http_request_latency_seconds` | Histogram | method, endpoint | API latency | middleware | EXISTING | latency test |
| `fover_http_exceptions_total` | Counter | method, endpoint, exception_type | unhandled API errors | middleware | EXISTING | exception test |
| `fover_postgres_up` | Gauge | none | PostgreSQL health | dependency check | EXISTING | health update test |
| `fover_redis_up` | Gauge | none | Redis health | dependency check | EXISTING | health update test |
| `fover_scheduler_up` | Gauge | none | Scheduler process state | scheduler start/stop | EXISTING | start/stop test |
| `fover_scheduler_job_runs_total` | Counter | job | completed job callbacks | Scheduler methods/listener | EXISTING | job event test |
| `fover_scheduler_job_errors_total` | Counter | job | job failures | Scheduler listener/method | EXISTING | error test |
| `fover_sync_total` | Counter | operation, status, failure_category | sync outcome | decorator | EXISTING | success/failure test |
| `fover_sync_duration_seconds` | Histogram | operation | sync duration | decorator | EXISTING | histogram test |
| `fover_sync_retries_total` | Counter | operation | retryable failures | domain/Scheduler | EXISTING | bounded update test |
| `fover_provider_requests_total` | Counter | method, path, status | Provider request status | HTTP client | EXISTING | status/credential test |
| `fover_provider_request_duration_seconds` | Histogram | method, path | Provider latency | HTTP client | EXISTING | duration test |
| `fover_provider_retries_total` | Counter | method, path | client retry attempts | HTTP client | EXISTING | retry test |
| `fover_finalization_total` | Counter | status, failure_category | final lineup outcome | fixture service | EXISTING | state test |

### 8.2 Proposed metric extensions

| Metric name | Type | Labels | Purpose | Source | Existing/New | Test |
|---|---|---|---|---|---|---|
| `fover_worker_up` | Gauge | worker | Worker process alive | Worker entrypoint | NEW | process test |
| `fover_worker_last_heartbeat_timestamp` | Gauge | worker | Worker heartbeat | Worker loop | NEW | heartbeat test |
| `fover_scheduler_job_scheduled` | Gauge | job | job registered | Scheduler start | NEW | registration test |
| `fover_scheduler_job_last_success_timestamp` | Gauge | job | last successful job callback | listener | NEW | success test |
| `fover_scheduler_job_last_failure_timestamp` | Gauge | job | last failed callback | listener | NEW | failure test |
| `fover_scheduler_job_next_run_timestamp` | Gauge | job | current APScheduler next run | listener/start | NEW | scheduler test |
| `fover_scheduler_job_duration_seconds` | Histogram | job | callback duration | listener wrapper | NEW | duration test |
| `fover_sync_started_total` | Counter | module, operation | sync entered | domain decorator | NEW | start test |
| `fover_sync_completed_total` | Counter | module, operation, outcome | bounded completion | domain decorator | NEW | outcome test |
| `fover_sync_records_processed_total` | Counter | module, operation | records evaluated | domain job | NEW | count test |
| `fover_sync_records_created_total` | Counter | module, operation | records created | domain job | NEW | count test |
| `fover_sync_records_updated_total` | Counter | module, operation | records updated | domain job | NEW | count test |
| `fover_sync_records_skipped_total` | Counter | module, operation, reason | records intentionally skipped | domain job | NEW | reason test |
| `fover_sync_records_failed_total` | Counter | module, operation, failure_category | record failures | domain job | NEW | failure test |
| `fover_sync_last_success_timestamp` | Gauge | module, operation | last success | domain job | NEW | timestamp test |
| `fover_sync_last_failure_timestamp` | Gauge | module, operation | last failure | domain job | NEW | timestamp test |
| `fover_provider_requests_actual_total` | Counter | module, operation, endpoint, outcome | actual HTTP attempt | HTTP client | NEW | request test |
| `fover_provider_http_status_total` | Counter | module, operation, endpoint, status_class | bounded status family | HTTP client | NEW | status test |
| `fover_provider_timeout_total` | Counter | module, operation, endpoint | timeout count | HTTP client | NEW | timeout test |
| `fover_provider_validation_failure_total` | Counter | module, operation, failure_category | response validation | Service/SyncService | NEW | invalid-payload test |
| `fover_integrity_check_total` | Counter | check, result | integrity check run | read-only check runner | NEW | check test |
| `fover_integrity_violations` | Gauge | check, severity | current violations | read-only check runner | NEW | count test |
| `fover_integrity_check_last_success_timestamp` | Gauge | check | last successful check | check runner | NEW | timestamp test |
| `fover_integrity_check_last_failure_timestamp` | Gauge | check | check execution failure | check runner | NEW | timestamp test |

### 8.3 Metrics blocked or omitted

The following are not ready:

- profile-refresh metrics: blocked by G4;
- Retry/EXHAUSTED/backlog metrics: blocked by Phase 3 gates;
- Provider quota/credit metrics: blocked by G2;
- ledger metrics: blocked by G5;
- alert history metrics: alert destination/retention unresolved.

### 8.4 Cardinality rules

Forbidden labels:

- `player_id`;
- `team_id`;
- `match_id`;
- `provider_player_id`;
- `provider_team_id`;
- `provider_fixture_id`;
- `request_id`;
- `correlation_id`;
- raw Provider query parameters;
- container UUID.

Only bounded module/job/operation/status/category labels are allowed.

## 9. Grafana Dashboard Plan

### Dashboard 1 — Player System Overview

Purpose:

- operator-wide Player module health.

Existing dashboard: reuse `fover-backend-monitoring.json`.

Panels:

- Worker/Scheduler up;
- API metrics target state;
- PostgreSQL/Redis health;
- sync start/completion/failure;
- Provider status;
- integrity violations;
- last successful module run;
- no closed-Squad module in default overview.

Data dependencies:

- existing `fover_*` metrics;
- proposed health/last-success gauges.

### Dashboard 2 — Sync Health

Purpose:

- synchronize operation status and processing volume.

Panels:

- started/completed;
- success/partial/failed/skipped;
- processing counts;
- duration;
- last success/failure;
- zero-record jobs.

Prometheus query requirements:

- grouped by `module`, `operation`, `outcome`;
- no entity labels.

### Dashboard 3 — Provider Health

Purpose:

- Provider availability and HTTP behavior.

Panels:

- actual HTTP attempt rate;
- status family;
- timeout/429/5xx;
- latency;
- validation failure;
- module attribution.

No quota/billing panel until G2 evidence exists.

### Dashboard 4 — Scheduler/Worker Health

Purpose:

- process and job health.

Panels:

- process up;
- Scheduler up;
- job run/error/missed;
- last/next execution;
- job duration;
- lock/skipped reason;
- restart/heartbeat.

### Dashboard 5 — Data Integrity

Purpose:

- Player relationships and domain integrity.

Panels:

- Player duplicate identity;
- Membership orphans/conflicts;
- unresolved identities;
- Injury/lineup/event reference violations;
- stale Transfer evidence;
- last integrity run.

No repair controls.

### Dashboard 6 — Error and Failure Overview

Purpose:

- operational triage.

Panels:

- HTTP 5xx;
- Provider failures;
- domain failure category;
- commit ambiguous state;
- unresolved identity;
- no-Squad/Transfer change.

Provisioning:

- reuse existing datasource/dashboards provisioning;
- add a new dashboard JSON only if a new dashboard clearly separates views;
- do not duplicate existing dashboard panels.

## 10. Alerting and Notification Plan

### 10.1 Alert condition catalog

Severity categories:

**Critical**

- duplicate canonical Player identity;
- more than one current Membership per Player;
- invalid Event Team outside Match participants;
- repeated ambiguous commit outcome;
- PostgreSQL unavailable.

**High**

- Worker/Scheduler unavailable;
- job no-success window;
- stale claim beyond approved lease policy;
- repeated Injury/lineup/event failure;
- integrity check failure.

**Warning**

- partial synchronization;
- unresolved identity backlog;
- Provider status increase;
- metrics target unavailable;
- Redis unavailable.

**Informational**

- successful recovery;
- Worker restart;
- integrity check completion.

Threshold values are **THRESHOLD DECISION REQUIRED**.

### 10.2 Required alert context

Every alert must include:

- environment;
- service/module/job;
- severity;
- first/last seen;
- aggregate violation or count;
- runbook/search context;
- recovery condition.

No entity IDs or secrets in alert labels.

### 10.3 Destination

Existing Firebase Match notification infrastructure is not suitable for infrastructure incidents.

Candidate implementation:

- Prometheus recording/alert rules;
- Alertmanager or approved Grafana alerting;
- separate incident destination.

Destination is unresolved and must be supplied by operations.

No notification service activation is planned.

### 10.4 Deduplication/recovery

- group by environment/module/job/severity;
- suppress duplicate active alerts;
- send recovery notification;
- no automatic remediation.

## 11. API `/metrics` Decision

### Decision

**BLOCKED BY MISSING EVIDENCE** for immediate activation.

Evidence available:

- `/metrics` is registered behind `ENABLE_API_METRICS`;
- Docker sets it false;
- runtime 404 was observed;
- Worker metrics are separate and already successful;
- Prometheus has an API scrape target.

Missing evidence:

- whether API HTTP metrics are operationally required;
- API exposure/security policy;
- 4-worker Prometheus multiprocess behavior approval;
- expected dashboard use.

### Recommended implementation

- keep API metrics disabled during the first implementation;
- remove or prevent the misleading API scrape target if API metrics remain disabled;
- add API metrics later only after security and multiprocess verification;
- do not change API metrics and Worker metrics in the same first change.

If enabled later:

- expose `/metrics` on internal network only;
- keep Worker metrics separate;
- verify one series set across 4 API workers;
- add no entity labels.

## 12. Database and Migration Assessment

**NO DATABASE MIGRATION REQUIRED**

The approved design uses:

- existing PostgreSQL domain state;
- read-only integrity queries;
- existing Prometheus metrics;
- logs;
- Grafana.

No monitoring ledger or Retention table is required.

Before a read-only integrity check implementation:

- verify isolated database availability;
- verify PostgreSQL indexes and query plans;
- avoid full-table scans;
- page or partition checks where needed;
- do not modify data.

No Alembic migration or upgrade/downgrade is proposed.

## 13. Implementation File Matrix

| File / Component | Current State | Planned Action | Reason | Dependencies | Tests |
|---|---|---|---|---|---|
| `app/monitoring.py` | metrics/middleware exist | EXTEND EXISTING | bounded sync/job/integrity metrics | label policy | unit/integration |
| `app/main.py` | conditional metrics | REUSE EXISTING | API metric decision only | deployment security | startup test |
| `app/services/base/football_client.py` | HTTP metrics exist | EXTEND EXISTING | actual HTTP/context attribution | bounded origin labels | Provider fake tests |
| `app/providers/player_provider.py` | in-memory attempt/page count | EXTEND EXISTING | operation context/logging | HTTP wrapper | pagination tests |
| `app/providers/injury_provider.py` | no monitoring ledger | EXTEND EXISTING | status/validation visibility | classification | provider tests |
| `app/services/scheduler.py` | job listener/results/logging | EXTEND EXISTING | last/next/duration gauges | APScheduler test | Scheduler unit/runtime |
| `scheduler_service.py` | Scheduler up gauge | EXTEND EXISTING | lifecycle state | worker | startup/shutdown test |
| `worker.py` | Worker metrics port/health | EXTEND EXISTING | heartbeat/start/restart visibility | process naming | Docker runtime |
| `app/services/fixture_sync_service.py` | observer/finalization | EXTEND EXISTING | started/completed/record counts | preserve result shape | finalization tests |
| `app/services/lineup_sync_service.py` | decorator and logs | EXTEND EXISTING | uniform outcome mapping | domain semantics | lineup tests |
| `app/services/event_sync_service.py` | decorator and logs | EXTEND EXISTING | event result metrics | canonical identity | event tests |
| `app/services/injury_sync_service.py` | durable state and logs | EXTEND EXISTING | existing state observability | no Phase 3 change | injury tests |
| `app/services/player_sync_service.py` | latest Squad attempt | EXTEND EXISTING | sync/identity/membership outcome | closed Squad exclusion | Squad tests |
| `app/services/player_team_membership_service.py` | membership/evidence state | EXTEND EXISTING | integrity visibility | no Transfer changes | membership tests |
| `app/models/` | domain state exists | NO CHANGE | no migration | none | model/unit |
| `prometheus.yml` | API/Worker/exporters | EXTEND EXISTING | remove dead target or add approved API target | API decision | scrape test |
| `prometheus-rules` | not found | NEW COMPONENT REQUIRED only with alert activation | alert conditions | threshold/destination | rule test |
| `grafana/dashboards/fover-backend-monitoring.json` | existing dashboard | EXTEND EXISTING | add Player/last-run/integrity panels | new metrics | dashboard verify |
| `grafana/provisioning/` | datasource/dashboard config | REUSE EXISTING | dashboard provisioning | dashboard JSON | provisioning test |
| `app/services/notification.py` | Firebase Match notifications | NOT REQUIRED | not infrastructure alerts | none | no change |
| read-only integrity service | not found | NEW COMPONENT REQUIRED | Player/relationship checks | query/index evidence | unit/integration |
| Retry ledger | Phase 3 paused | NOT REQUIRED | excluded | G5 | no change |
| Squad Auto Sync | closed | NOT REQUIRED | excluded | none | regression |

Candidate files not yet verified:

- dedicated integrity repository/service names;
- alert rule path;
- centralized log configuration;
- Prometheus recording-rule file.

No candidate file should be created until implementation review confirms a repository path.

## 14. Dependency-Ordered Implementation Phases

### Phase 0 — Baseline verification

Objective:

- reverify source and runtime assumptions.

Scope:

- Git, metric names, API config, Prometheus targets, Grafana provisioning.

Exact files:

- read-only only.

Steps:

1. recapture HEAD/status/diffs;
2. confirm Docker Compose metric settings;
3. verify Prometheus/Grafana runtime targets;
4. confirm no alert rules exist;
5. confirm API `/metrics` behavior.

Dependencies: none.

Unit tests: existing observability tests.

Integration tests: metrics scrape.

Runtime: Docker read-only.

Acceptance:

- baseline mismatch list is recorded.

Risk: Low.

Rollback: none.

Completion evidence:

- baseline report/update.

### Phase 1 — Monitoring foundation

Objective:

- make metric registration and lifecycle reliable.

Files:

- `app/monitoring.py`
- `worker.py`
- `scheduler_service.py`.

Steps:

- verify duplicate registration;
- preserve names;
- add process/Scheduler health if approved;
- isolate metric failures.

Dependencies:

- baseline.

Tests:

- registration/unit/multiprocess.

Runtime:

- worker metrics scrape.

Acceptance:

- no duplicate metrics;
- no business startup failure due to metric initialization.

Risk: Medium.

Rollback:

- restore monitoring module/entrypoint files.

### Phase 2 — Sync outcome instrumentation

Objective:

- expose uniform bounded sync outcomes.

Files:

- `app/monitoring.py`
- domain SyncServices/Scheduler jobs.

Steps:

- use existing result fields;
- add started/completed/record count;
- add last success/failure;
- keep entity IDs in logs.

Dependencies:

- foundation.

Tests:

- SUCCESS/PARTIAL/FAILED/SKIPPED;
- result shape compatibility;
- no entity labels.

Runtime:

- Prometheus samples and job logs.

Acceptance:

- never-executed distinguished from zero-record execution.

Risk: Medium.

Rollback:

- revert instrumentation; domain logic remains unchanged.

### Phase 3 — Provider attribution

Objective:

- count actual HTTP attempts and retain module context.

Files:

- HTTP client/provider wrappers/monitoring.

Steps:

- add bounded module/operation context;
- preserve terminal status/duration/retry metrics;
- count actual HTTP attempts;
- do not alter retry behavior.

Dependencies:

- foundation.

Tests:

- fake timeout/429/5xx/malformed response;
- one sync/one physical request separation;
- no credentials in metrics/logs.

Runtime:

- fake-Provider isolated Docker.

Acceptance:

- actual HTTP attempts attributable without credit conversion.

Risk: Medium/High due to existing nested retry behavior.

Rollback:

- remove context labels and revert Provider wrapper.

### Phase 4 — Scheduler/Worker health

Objective:

- expose last/next run and Worker health.

Files:

- Worker/Scheduler/listener.

Steps:

- add bounded gauges;
- distinguish schedule/submission/execution/missed/error;
- preserve intervals/jobs.

Dependencies:

- foundation.

Tests:

- submission/missed/error/start/stop.

Runtime:

- isolated Worker and Prometheus.

Acceptance:

- process/Scheduler/job states separated.

Risk: Medium.

Rollback:

- remove gauges/listener additions.

### Phase 5 — Data-integrity visibility

Objective:

- expose read-only integrity violations.

Files:

- candidate repository/service + tests;
- metric declarations.

Steps:

- define index-bounded checks;
- schedule only if approved;
- log entity IDs;
- emit gauges/counters.

Dependencies:

- isolated PostgreSQL evidence;
- integrity query plan.

Tests:

- synthetic isolated duplicates/orphans/inconsistent references;
- no writes.

Runtime:

- read-only isolated database.

Acceptance:

- violation results accurate and no repair occurs.

Risk: High.

Rollback:

- disable check runner and remove metrics/logging.

### Phase 6 — Dashboard extension

Objective:

- provide operator views.

Files:

- Grafana dashboard/provisioning.

Steps:

- extend existing dashboard;
- add Player overview/sync/provider/Worker/data-integrity/error panels;
- verify queries.

Dependencies:

- metrics completed.

Acceptance:

- every panel resolves in isolated/runtime test.

Risk: Low/Medium.

Rollback:

- restore previous dashboard JSON.

### Phase 7 — Alert preparation

Objective:

- prepare alert conditions without activation.

Files:

- candidate alert rules or Grafana config.

Steps:

- add only approved conditions;
- verify evaluation/dedup/recovery;
- no notification activation.

Dependencies:

- thresholds;
- destination;
- monitoring baseline.

Acceptance:

- test alert evaluation; no real notification.

Risk: High if thresholds/destination are guessed.

Rollback:

- remove alert rules; retain dashboards.

### Phase 8 — Runtime and regression verification

Objective:

- verify monitoring without changing Player behavior.

Dependencies:

- prior phases.

Verification:

- unit, integration, isolated Docker, fake Provider, regression.

Acceptance:

- no Provider credits, data writes, Scheduler interval changes, or Phase 1/2/3 changes.

Risk: Medium.

Rollback:

- remove monitoring changes while preserving domain behavior.

## 15. Test and Verification Plan

### A. Unit tests

- metric registration and duplicate prevention;
- label cardinality;
- sync outcome mapping;
- Provider status classification;
- log field shape;
- integrity count aggregation;
- alert condition evaluation;
- monitoring failure isolation.

### B. Integration tests

- API middleware and optional `/metrics`;
- Worker `/metrics`;
- Prometheus scrape compatibility;
- Grafana query compatibility;
- APScheduler listener events;
- provider fake responses;
- read-only integrity check.

### C. Docker runtime verification

If approved:

- API and Worker startup;
- separate Prometheus targets;
- Worker health;
- dashboard loading;
- missing target behavior;
- monitoring component failure isolation;
- restart behavior;
- no real Provider call.

### D. Regression tests

- Transfer Phase 1 unchanged;
- Squad Phase 2 remains disabled;
- Phase 3 retry behavior unchanged;
- existing Provider request behavior unchanged;
- Scheduler intervals unchanged;
- synchronization results unchanged.

No test is reported PASS unless executed and captured.

## 16. Capacity and Performance Assessment

### Metric overhead

- bounded metric updates are low cost;
- Histograms require reasonable bucket configuration;
- no entity labels;
- multiprocess/duplicate registration must be verified.

### Logging volume

- log at INFO for normal completion, WARNING/ERROR for failures;
- avoid one log per record unless the result is actionable;
- aggregate batch counts and retain entity details only for failures.

### Database cost

- no query per API request;
- integrity queries must use indexes and batch windows;
- no full-table scan in normal operations;
- query plan must be measured in isolated PostgreSQL.

### Prometheus/Grafana cost

- avoid unbounded timeseries;
- recording rules only for proven repeated expensive queries;
- use dashboards with bounded module/job labels.

### Provider impact

- zero additional Provider calls for monitoring;
- actual outbound attempts only from existing workflows;
- no quota or billing conversion.

### Benchmark needs

Unknown values that require evidence:

- metric update throughput;
- structured log volume;
- integrity query duration;
- Worker/Scheduler callback overhead;
- 4-worker metric multiprocess cost.

No performance number is invented.

## 17. Security and Operational Safety

- API `/metrics` must remain internal if enabled;
- Grafana admin credentials and anonymous access require separate review;
- alert destinations require secret-safe configuration;
- logs must redact API keys, Authorization, JWT, FCM, cookies, and raw payload;
- entity IDs are safe for logs if tenant/privacy policy allows;
- dashboard access should follow deployment authorization;
- monitoring exceptions must not alter business transactions;
- notification calls must not execute inside critical database transactions;
- no real alert activation during implementation planning or test.

## 18. Risk Register

| Risk | Cause | Impact | Likelihood | Mitigation | Evidence / Decision Needed |
|---|---|---|---|---|---|
| High-cardinality series | entity labels | Prometheus/storage failure | Medium | label allowlist/tests | metric review |
| Misattributed Provider calls | no module context | incorrect operational view | Medium | origin context at HTTP wrapper | source/isolated test |
| Billing assumption | HTTP count treated as credit | false capacity decision | High | no credit/billing metric | G2 evidence |
| Dead `/metrics` target | API metrics disabled | 404 scrape noise | Verified | remove target or enable after decision | API deployment evidence |
| Missing integrity scan | no schedule/query | unseen data defects | High | read-only isolated check | query plan/schema |
| Expensive integrity query | unindexed scan | DB load | Medium/unknown | index check/pagination | benchmark |
| Alert noise | thresholds guessed | operator fatigue | High | threshold approval/dedup | operations approval |
| Alert delivery failure | no destination/bridge | hidden incident | Unknown | delivery health/recovery | destination decision |
| Monitoring startup failure | metric registration/initialization | Worker/API outage | Medium | isolated initialization/best-effort | integration test |
| Monitoring changes sync behavior | instrumentation in critical path | result corruption | Medium | metrics after domain result/no transaction coupling | regression test |
| Closed Squad metrics confused with active job | existing Squad metrics | false operational meaning | Medium | dashboard exclusion/closed label | design boundary |
| Historical retention error | no policy | storage/privacy risk | Unknown | no cleanup implementation | G5/operations approval |
| Log secret exposure | exception/raw payload | credential/data leak | Medium | sanitizer/allowlist | log test |

## 19. Unresolved Decisions and Evidence Gaps

| ID | Decision | Why it matters | Evidence available | Evidence missing | Owner | Blocks |
|---|---|---|---|---|---|---|
| D1 | Enable API `/metrics` | HTTP metrics and dead scrape target | route behind setting, Docker false | security/dashboard need | operations | API target phase |
| D2 | Alert platform | required incident delivery | Prometheus/Grafana exist | Alertmanager/destination | operations | alert activation |
| D3 | Alert thresholds | avoid noisy/late alerts | no baseline | workload/error baselines | operations/SRE | alert activation |
| D4 | Notification destination | who receives alerts | Firebase Match queue unsuitable | on-call channel/credentials | operations | alert activation |
| D5 | Metrics retention | dashboard history/storage | Prometheus configured | retention capacity | operations | alert history |
| D6 | Log retention | investigation depth/privacy | no centralized log config found | retention/log platform | operations | historical visibility |
| D7 | Integrity check schedule | load and freshness | domain constraints/state | approved cadence/query plan | operations/DB | integrity phase |
| D8 | Worker naming/heartbeat | alert aggregation | Worker metrics exist | instance naming | operations | worker metrics |
| D9 | Provider quota/billing | whether quota alert is possible | actual HTTP attempt model | Provider plan/billing | operations/provider owner | G2-related alert |
| D10 | Profile completeness fields | missing profile integrity | Player model fields | G4 scope | product | profile integrity only |
| D11 | Retry backlog semantics | retry gauges/exhaustion | Phase 3 paused | G1/G3/G5 | project owner | retry monitoring only |
| D12 | Live database integrity | current violation risk | source constraints | isolated/live read-only evidence | DB operator | integrity implementation |

Implementation can proceed for metrics foundation, logs, and existing dashboard without D2–D6, but no alert activation or retention cleanup.

## 20. Rollback and Recovery Plan

### Application monitoring changes

- revert modified Python files;
- preserve existing metric names;
- restart only the affected test/service after validation;
- no database rollback.

### Prometheus/Grafana

- restore previous dashboard JSON;
- remove only new rule files;
- keep existing scrape/exporter configuration;
- restore API metrics setting only by approved deployment.

### Scheduler/Worker

- revert listener/gauge additions;
- preserve existing job registration/intervals;
- no Scheduler stop/restart in planning.

### Integrity checks

- disable check scheduling;
- remove read-only query registration;
- no data cleanup.

### Recovery verification

After rollback:

- verify existing Sync/Jobs still execute;
- verify existing Provider behavior unchanged;
- verify existing Transfer/Squad states unchanged;
- verify no migration or database mutation occurred.

## 21. Acceptance Criteria

1. Existing metric names remain compatible.
2. API and Worker metric responsibilities are documented and verified.
3. Sync operations distinguish never-executed, success, partial, skipped, and failed.
4. Actual HTTP requests are separately counted from sync operations.
5. Provider status/timeout/latency/validation errors are visible.
6. Scheduler/Worker health distinguishes process, schedule, execution, missed, and error.
7. Structured logs include bounded operation/entity context and no secrets.
8. Read-only integrity checks detect the approved violations without writes.
9. Grafana panels resolve against existing/approved metrics.
10. Alert conditions are testable but not activated until approval.
11. Monitoring failures do not affect business synchronization.
12. No additional Provider request is introduced.
13. Transfer Phase 1 is unchanged.
14. Squad Phase 2 remains closed.
15. Phase 3 remains paused.
16. No migration or database state change is required.

## 22. Implementation Readiness Assessment

### Ready

- monitoring foundation;
- existing sync/Provider metric extension;
- structured logging;
- Scheduler/Worker metric design;
- Grafana extension;
- unit/integration test planning.

### Ready with gaps

- alerting;
- API `/metrics`;
- data-integrity checks;
- historical retention;
- live database verification.

### Blocked

- alert activation;
- API metrics activation;
- Provider quota/billing alerts;
- Phase 3 retry backlog/ledger metrics;
- profile refresh metrics;
- destructive or corrective integrity automation.

## 23. Final Verdict

# IMPLEMENTATION PLAN READY WITH GAPS

The plan is technically executable for monitoring foundation, sync/Provider/Scheduler instrumentation, structured logs, Grafana, and isolated read-only integrity checks.

Implementation must stop or defer:

- alert activation;
- API `/metrics` enablement;
- retention cleanup;
- Provider quota/billing alerts;
- Phase 3 retry ledger/backlog monitoring;
- profile refresh monitoring;
- Transfer/Squad behavior changes.

The plan itself creates no source, migration, database, Redis, Scheduler, Worker, Docker, Provider, alert, or dashboard state change.
