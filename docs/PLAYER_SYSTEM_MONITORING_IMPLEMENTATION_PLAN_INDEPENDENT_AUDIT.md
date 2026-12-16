# Player System Monitoring Implementation Plan — Independent Audit

**Audit date:** 2026-12-09
**Audit mode:** Read-only
**Audited plan:** [PLAYER_SYSTEM_MONITORING_IMPLEMENTATION_PLAN.md](./PLAYER_SYSTEM_MONITORING_IMPLEMENTATION_PLAN.md)
**Primary design:** [PLAYER_SYSTEM_MONITORING_FINAL_TECHNICAL_DESIGN.md](./PLAYER_SYSTEM_MONITORING_FINAL_TECHNICAL_DESIGN.md)
**Final verdict:** **NEEDS REVISION**

## 1. Executive Summary

The Monitoring Implementation Plan is structurally consistent with the approved Monitoring Final Technical Design. It reuses Prometheus, Grafana, Worker metrics, the existing HTTP client, APScheduler, and domain state. It also preserves Transfer Phase 1, Squad Auto Sync Phase 2, and paused Phase 3 boundaries.

The plan is not yet sufficiently implementable without undocumented decisions or missing implementation details:

1. Read-only integrity checks are identified at a workstream level, but no exact SQL, ownership, schedule, severity mapping, batching, or rollback behavior is specified.
2. Correlation/operation propagation is named, but no exact API-to-Service-to-Provider-to-Repository propagation contract or context variable is defined.
3. Actual Provider HTTP attempts are discussed, but the plan does not specify exact counting behavior across each HTTP attempt, nested client retry attempts, pagination, response exceptions, and 429/5xx status responses.
4. Sync outcome and record counters are proposed, but the plan does not define exact source result fields for each Player module or the exact conversion from existing domain results to metrics.
5. Scheduler last/next-run/Worker heartbeat details are not tied to concrete update lifecycle points or existing APScheduler APIs.
6. Alert activation is appropriately blocked, but Grafana/Prometheus alert rule ownership and delivery-failure observation are not implementation-ready.

No CRITICAL implementation safety violation was found. Several HIGH and MEDIUM gaps prevent a developer from implementing integrity monitoring and end-to-end tracing without making undocumented decisions.

**NO IMPLEMENTATION WAS PERFORMED.**

## 2. Audit Scope and Safety Boundaries

Inspected:

- the Implementation Plan;
- the Monitoring Final Technical Design;
- the existing Monitoring Implementation Audit;
- the Phase 3 design, plan, readiness audit, and implementation report;
- `app/monitoring.py`;
- `app/main.py`;
- `worker.py`;
- `scheduler_service.py`;
- `app/services/scheduler.py`;
- `app/services/base/football_client.py`;
- `app/services/player_sync_service.py`;
- `app/models/player.py`;
- `app/models/player_team_membership.py`;
- `app/models/player_team_transfer_evidence.py`;
- `app/models/injury.py`;
- `app/models/match_lineup_finalization.py`;
- `prometheus.yml`;
- `docker-compose.yml`;
- Grafana dashboard/provisioning;
- notification service;
- migration graph source.

Read-only runtime checks were limited to:

- API `/metrics`;
- Prometheus Scheduler gauge;
- Git/Prometheus source/configuration.

No test suite was executed.

No source, migration, database, Redis, Docker, Worker, Scheduler, Prometheus, Grafana, alert, or Provider state was changed.

## 3. Git Baseline

- Branch: `old-working`
- HEAD: `4a4af0375b16775e2c605142800a439cb5a4afa8`
- Staged changes: none
- Modified tracked file: `docs/PLAYER_SYSTEM_RETRY_RECOVERY_EXISTING_IMPLEMENTATION_AUDIT.md`
- Untracked work includes the monitoring audit/design/plan and Phase 3 implementation/report files.

The Implementation Plan states the same HEAD at its baseline:

- [`PLAYER_SYSTEM_MONITORING_IMPLEMENTATION_PLAN.md`](./PLAYER_SYSTEM_MONITORING_IMPLEMENTATION_PLAN.md#L1)

No pre-existing work was modified.

## 4. Documents and Source Files Inspected

### Required documents

All primary and reference documents were present:

- Monitoring Implementation Plan;
- Monitoring Final Technical Design;
- Monitoring Existing Implementation Audit;
- Phase 3 Final Technical Design;
- Phase 3 Implementation Plan;
- Phase 3 Readiness Audit;
- Phase 3 Implementation Report.

No required document was missing.

### Key source references

- [`app/monitoring.py`](../app/monitoring.py#L13) — metric definitions.
- [`app/monitoring.py`](../app/monitoring.py#L199) — `/metrics` router.
- [`app/monitoring.py`](../app/monitoring.py#L210) — API request ID middleware.
- [`app/monitoring.py`](../app/monitoring.py#L294) — sync observer.
- [`app/main.py`](../app/main.py#L146) — `/metrics` feature gate.
- [`docker-compose.yml`](../docker-compose.yml#L19) — API metrics disabled.
- [`worker.py`](../worker.py#L16) — Worker metrics and Scheduler startup.
- [`scheduler_service.py`](../scheduler_service.py#L10) — Scheduler up gauge.
- [`app/services/scheduler.py`](../app/services/scheduler.py#L456) — Scheduler listener and jobs.
- [`app/services/base/football_client.py`](../app/services/base/football_client.py#L145) — physical HTTP request/retry loop.
- [`app/services/base/football_client.py`](../app/services/base/football_client.py#L184) — metadata request behavior.
- [`app/providers/player_provider.py`](../app/providers/player_provider.py#L24) — Squad pagination and attempt count.
- [`app/services/player_sync_service.py`](../app/services/player_sync_service.py#L519) — complete-Squad result and record paths.

## 5. Design-to-Plan Consistency Matrix

| Design requirement | Implementation plan coverage | Audit assessment |
|---|---|---|
| Reuse existing Prometheus/Grafana/Worker | Explicit | CONSISTENT |
| Separate API and Worker targets | Explicit | CONSISTENT |
| Separate sync/Provider/record counts | Explicit | PARTIAL; update details missing |
| Structured logging/correlation | Explicit | PARTIAL; propagation implementation missing |
| Scheduler/Worker health | Explicit | PARTIAL; update lifecycle missing |
| Read-only integrity checks | Explicit | INSUFFICIENT; no SQL/check contract |
| No high-cardinality labels | Explicit | CONSISTENT |
| No ledger/migration | Explicit | CONSISTENT |
| API `/metrics` decision | Explicitly blocked | CONSISTENT |
| Alert thresholds/destination | Explicitly unresolved | CONSISTENT |
| Historical metrics/log/domain state | Explicit | CONSISTENT |
| Preserve Transfer/Squad/Phase 3 | Explicit exclusions | CONSISTENT |

## 6. Workstream-by-Workstream Findings

### A. Monitoring Foundation

**Finding ID:** P4-F01

**Severity:** MEDIUM

**Evidence:**

- [`app/monitoring.py`](../app/monitoring.py#L187) provides a multiprocess-aware metrics registry helper.
- [`app/monitoring.py`](../app/monitoring.py#L294) defines the current sync decorator.
- [`worker.py`](../worker.py#L16) starts the Worker metrics server.
- [`app/main.py`](../app/main.py#L146) conditionally registers `/metrics`.

**Assessment:**

The plan correctly identifies metric registration, multiprocess verification, API/Worker boundaries, and failure isolation.

**Missing detail:**

- exact metric process/registry ownership;
- duplicate registration behavior in module reload/API workers;
- whether existing counters/gauges can be instantiated once without process-specific collectors;
- exact middleware startup failure handling.

**Required action:**

Specify metric initialization order and duplicate-registration test procedure. Keep existing metric names and avoid registering closed-Squad metrics on API processes unless required.

**Owner approval:** No.

### B. Sync Monitoring

**Finding ID:** P4-F02

**Severity:** HIGH

**Evidence:**

- [`observe_sync()`](../app/monitoring.py#L294) currently recognizes only `status == "SUCCESS"` and `status == "CANDIDATE_READY"`.
- Player, lineup, Injury, event, and Squad services return different dictionary/result shapes.
- The plan proposes uniform `SUCCESS`, `PARTIAL`, `FAILED`, `SKIPPED`, `NEVER_EXECUTED` outcomes:
  [`PLAYER_SYSTEM_MONITORING_IMPLEMENTATION_PLAN.md`](./PLAYER_SYSTEM_MONITORING_IMPLEMENTATION_PLAN.md#L197).

**Why it matters:**

A developer cannot implement uniform outcome mapping until the exact source result fields are mapped by module. Otherwise the implementation could report a partial sync as success or a skipped sync as failure.

**Required action:**

Add a module-level mapping table:

| module | existing success field | existing partial field | existing skipped field | existing failed field | metric source |

At minimum include:

- Player identity;
- Player Master;
- membership;
- Transfer evidence;
- Injury;
- lineup;
- events;
- manual Squad sync.

The plan should explicitly say whether existing decorator outcomes remain backward compatible.

**Owner approval:** No for mapping, unless business semantics are redefined.

### C. Provider Monitoring

**Finding ID:** P4-F03

**Severity:** HIGH

**Evidence:**

- [`FootballAPIClient.request()`](../app/services/base/football_client.py#L145) loops `retries + 1` times and can make up to three attempts per logical call.
- It retries timeouts, transport exceptions, 429, 4xx, 5xx, and JSON exceptions in the generic loop.
- It records only terminal request status and retry scheduling counters.
- [`request_with_metadata()`](../app/services/base/football_client.py#L184) has separate 5xx and malformed-response behavior.
- [`collect_team_squad()`](../app/providers/player_provider.py#L24) returns logical page count and `provider_attempt_count`.

**Why it matters:**

The proposed `fover_provider_requests_actual_total` is not sufficient unless the implementation defines the exact increment point for:

- initial HTTP attempt;
- each nested retry;
- 429;
- 4xx;
- 5xx;
- timeout/transport exception;
- malformed JSON;
- pagination;
- Provider response after stale claim;
- successful response.

**Required action:**

Specify one actual-HTTP-attempt implementation contract:

```text
increment once immediately before/after httpx.AsyncClient.request()
record status/exception only after response or exception
attach operation context only from caller-provided context
do not increment from snapshot or retry counters
```

The plan should say whether actual attempt and terminal status are separate Prometheus samples or one HTTP transaction record.

**Owner approval:** Not for implementation; G2 is only for quota/billing conversion.

### D. Data Integrity Monitoring

**Finding ID:** P4-F04

**Severity:** HIGH

**Evidence:**

The plan proposes read-only integrity checks at [`PLAYER_SYSTEM_MONITORING_IMPLEMENTATION_PLAN.md`](./PLAYER_SYSTEM_MONITORING_IMPLEMENTATION_PLAN.md#L301) and Phase 5 at [`PLAYER_SYSTEM_MONITORING_IMPLEMENTATION_PLAN.md`](./PLAYER_SYSTEM_MONITORING_IMPLEMENTATION_PLAN.md#L1042), but it gives no exact:

- SQL queries;
- source table joins;
- batch limits;
- schedule;
- execution owner;
- locking/transaction mode;
- query timeout;
- severity mapping;
- result record shape;
- pagination.

Existing constraints are source-verifiable:

- [`Player` unique identity](../app/models/player.py#L52);
- [`PlayerTeamMembership` unique current index](../app/models/player_team_membership.py#L7);
- [`PlayerTeamTransferEvidence` partial indexes](../app/models/player_team_transfer_evidence.py#L44).

**Why it matters:**

The implementation could perform expensive full-table scans or make a read-only check non-reproducible. It also cannot determine whether a current membership or orphaned row should be Critical/High/Medium.

**Required action:**

Add an exact integrity check table:

| check ID | SQL/repository method | exact tables | isolation | batch | timeout | severity | metric | action |

At minimum specify:

- duplicate `(provider, provider_id)`;
- more than one current membership;
- membership missing Player/Team;
- unresolved Injury Player;
- lineup missing canonical Player;
- Event Team outside Match participants;
- stale PENDING evidence.

No new migration is justified unless a check requires an index.

**Owner approval:** Schedule and severity owner may require approval.

### E. Structured Logging

**Finding ID:** P4-F05

**Severity:** MEDIUM

**Evidence:**

- API middleware creates `X-Request-ID` at [`app/monitoring.py`](../app/monitoring.py#L210).
- Injury jobs create an execution ID at [`app/services/scheduler.py`](../app/services/scheduler.py#L2499).
- The plan proposes operation/correlation propagation at [`PLAYER_SYSTEM_MONITORING_IMPLEMENTATION_PLAN.md`](./PLAYER_SYSTEM_MONITORING_IMPLEMENTATION_PLAN.md#L337).

**Why it matters:**

The plan does not define whether operation context is:

- Python `contextvars`;
- explicit service arguments;
- HTTP header propagation;
- Scheduler execution ID;
- Provider call context;
- log extra fields.

**Required action:**

Specify a context propagation contract:

- API: use inbound `X-Request-ID`;
- Scheduler: create execution ID at job entry;
- Provider: receive operation context but never log secrets;
- SyncService/Repository: include the same operation ID;
- Worker: include Worker instance ID only in logs, not metric labels.

Include failure log field names and bounded value types.

**Owner approval:** No.

### F. Worker and Scheduler Monitoring

**Finding ID:** P4-F06

**Severity:** HIGH

**Evidence:**

- [`scheduler_service.py`](../scheduler_service.py#L10) exposes one Scheduler up gauge.
- [`app/services/scheduler.py`](../app/services/scheduler.py#L456) has submitted/executed/missed/error listener events.
- `LiveUpdateScheduler.start()` registers jobs and `max_instances=1` at [`app/services/scheduler.py`](../app/services/scheduler.py#L620).
- The plan proposes last-success, last-failure, next-run, duration, and heartbeat gauges.

**Why it matters:**

The plan does not specify:

- when last-success is updated if a job completes with partial counts;
- when next-run is updated;
- whether next-run is read by a listener or periodic poll;
- whether heartbeat gauge persists across Worker restarts;
- which Worker instance name is bounded.

**Required action:**

For each Scheduler gauge specify update point and zero/value semantics:

- `SCHEDULED=1` at registration;
- `LAST_SUCCESS` at callback completion when result is success;
- `LAST_FAILURE` only on APScheduler error or domain critical failure;
- `NEXT_RUN` after listener/APScheduler event or `get_jobs()`;
- `HEARTBEAT` on Worker loop/timer.

Add stale/missing-scrape behavior.

**Owner approval:** Worker instance naming and heartbeat interval.

### G. Prometheus Metrics

**Finding ID:** P4-F07

**Severity:** MEDIUM

**Evidence:**

The plan specifies 30+ existing/proposed metrics at [`PLAYER_SYSTEM_MONITORING_IMPLEMENTATION_PLAN.md`](./PLAYER_SYSTEM_MONITORING_IMPLEMENTATION_PLAN.md#L471).

**Why it matters:**

Metric names and types are clear. Missing details:

- histograms do not specify buckets;
- gauge staleness/reset semantics are not defined;
- no exact duplication or compatibility policy for `fover_sync_total` vs proposed completed/started metrics;
- no exact update for `fover_sync_records_*`.

**Required action:**

Add for every proposed metric:

- initial value;
- reset behavior;
- staleness behavior;
- bucket values;
- update point;
- whether counters must be process/job-specific or global.

Keep `fover_sync_total` backward compatible and consider it the compatibility alias, not duplicate source of truth.

**Owner approval:** No unless retention or cardinality policy changes.

### H. Grafana Dashboards

**Finding ID:** P4-F08

**Severity:** MEDIUM

**Evidence:**

The plan proposes six dashboard areas and panels.

**Why it matters:**

The plan does not define:

- zero vs missing/unknown panel semantics;
- stale metric thresholds;
- dashboard variable values;
- panel refresh/time range;
- expected query/recording rules;
- JSON/provisioning path for a new dashboard.

**Required action:**

Add for every dashboard:

- exact Prometheus query;
- expected no-data result;
- stale vs healthy zero behavior;
- refresh/time range;
- filters.

Do not add a duplicate dashboard when existing panels can be extended.

**Owner approval:** No, but Grafana access requires operations review.

### I. Alerting

**Finding ID:** P4-F09

**Severity:** MEDIUM

**Evidence:**

- no Prometheus rules or Alertmanager source exists;
- no Grafana alert rule was found;
- the plan explicitly blocks thresholds/destination.
- [`app/services/notification.py`](../app/services/notification.py#L17) is Match notification functionality.

**Why it matters:**

The plan safely avoids inventing thresholds. However, it does not define alert delivery-failure visibility or ownership for a future Alertmanager/Grafana rule implementation.

**Required action:**

Before implementation, specify:

- alert-rule repository/ownership;
- delivery test and recovery test;
- alert delivery-failure metric/check;
- destination secret ownership;
- dedup grouping keys;
- no Firebase Match queue reuse.

**Owner approval:** Required.

### J. Monitoring Isolation and Reliability

**Finding ID:** P4-F10

**Severity:** MEDIUM

**Evidence:**

- [`app/monitoring.py`](../app/monitoring.py#L294) updates metrics in `finally` after sync decoration.
- Domain sync functions may execute in transactions.
- The plan calls for monitoring failure isolation.

**Why it matters:**

The plan does not specify exception handling around metric registration/update failures. Prometheus client operations can raise on invalid labels or duplicate definitions.

**Required action:**

Specify:

- best-effort metric wrapper;
- label validation before update;
- no metrics exception reaching business code;
- no logging transport call inside transaction;
- monitoring initialization startup policy.

**Owner approval:** No.

### K. API `/metrics`

**Finding ID:** P4-F11

**Severity:** HIGH

**Evidence:**

- [`app/main.py`](../app/main.py#L147) conditionally includes metrics router.
- [`docker-compose.yml`](../docker-compose.yml#L19) sets API metrics off.
- [`prometheus.yml`](../prometheus.yml) still has the API scrape target.
- Read-only runtime check returned API `/metrics` 404.

**Why it matters:**

The plan leaves an unresolved contradiction: Prometheus retains an API scrape target while Docker disables `/metrics`.

**Required action:**

Before implementation, owner/security decision must cover:

- remove the API target if metrics stay disabled;
- add auth/network control if metrics are enabled;
- verify 4-worker multiprocess output;
- verify no duplicate/missing series.

The plan already blocks activation, but it should specify the immediate configuration cleanup path if metrics remain disabled.

**Owner approval:** Required.

### L. Historical Visibility and Retention

**Finding ID:** P4-F12

**Severity:** MEDIUM

**Evidence:**

- Prometheus configuration has no retention or remote storage setting in this repository.
- Docker does not define a Prometheus volume.
- No centralized log configuration or retention setting was found.
- No alert history configuration was found.

**Why it matters:**

The plan lists unresolved retention but does not state whether implementation can proceed for metrics/logging and when retention becomes a deployment blocker.

**Required action:**

Define:

- Prometheus container storage/retention owner;
- log collection/retention owner;
- alert history owner;
- evidence required before long-term dashboards;
- no data cleanup in implementation.

**Owner approval:** Required.

## 7. Phase Boundary Compliance

### Phase 1 — Transfer Handling

**Result:** COMPLIANT

The plan explicitly says no transfer evidence changes and includes no Transfer migration.

### Phase 2 — Squad Auto Sync

**Result:** COMPLIANT

The plan lists Squad metrics as existing only and excludes activation/repair.

One weakness:

- [`app/monitoring.py`](../app/monitoring.py#L133) registers closed-Squad gauges.
- The plan proposes dashboard exclusion but does not provide an exact dashboard filter to prevent operators from interpreting them as active.

This is a documentation/UX correction, not a Phase 2 scope violation.

### Phase 3 — Retry / Recovery

**Result:** COMPLIANT WITH DOCUMENTATION WEAKNESS

The plan excludes Phase 3 ledger/backlog/attempt changes and G1–G5.

It also proposes generic sync/retry metrics that could be interpreted as continuing Phase 3. The plan should explicitly state that existing `fover_sync_retries_total` is observation only and will not alter retry state or limits.

## 8. Implementation Readiness Findings

### Ready areas

- existing metric reuse;
- bounded label policy;
- API/Worker separation concept;
- Grafana dashboard reuse;
- rollback structure;
- regression scope;
- no migration.

### Not ready areas

1. exact integrity SQL/check ownership;
2. exact sync-result mapping;
3. actual HTTP-attempt counting;
4. correlation propagation;
5. Scheduler gauge lifecycle;
6. alert delivery/delivery-failure verification;
7. metric staleness/zero semantics;
8. live database query-plan evidence;
9. API `/metrics` security/activation decision.

The plan is safe for a future implementation review, but a developer should not start integrity or end-to-end tracing work before these corrections.

## 9. Test and Verification Coverage

### Static code inspection

**Coverage:** VERIFIED

Source metrics, middleware, Docker, Worker, and notifications were inspected.

### Unit tests

**Coverage:** ADEQUATE at category level

Missing exact test cases:

- duplicate metric names;
- invalid label values;
- sync partial mapping;
- HTTP attempt count across retries;
- stale gauges;
- integrity no-write guarantee.

### Integration tests

**Coverage:** PARTIAL

No exact isolated target, fixture, or expected dashboard query is listed.

### Database verification

**Coverage:** NOT VERIFIED

No live/isolated database query was executed. All integrity SQL remains blocked.

### Concurrency tests

**Coverage:** INSUFFICIENT

The plan mentions monitoring isolation but not concurrent metric updates or integrity check overlap.

### Docker Worker/API runtime

**Coverage:** PARTIAL

Runtime is planned but API activation and expected 4-worker behavior remain owner decisions.

### Prometheus verification

**Coverage:** PARTIAL

Metric names and runtime Worker samples can be checked, but no exact acceptance query set is given.

### Grafana verification

**Coverage:** PARTIAL

Dashboard plan exists, but no exact query result or no-data assertion is listed.

### Alert verification

**Coverage:** BLOCKED

No thresholds/destination/platform.

### Production verification

**Coverage:** NOT PERFORMED

No Production state was changed or verified.

## 10. Unresolved Decision Register

| Decision ID | Question | Available options | Technical impact | Operational/security impact | Evidence available | Evidence missing | Implementation without it |
|---|---|---|---|---|---|---|---|
| D1 | Enable API `/metrics`? | remain disabled; enable internally; enable with auth | dead scrape target or API metric series | endpoint exposure | Docker false; runtime 404 | security policy; 4-worker verification | Yes, keep disabled and remove target; alert activation no |
| D2 | Alert platform? | Prometheus/Alertmanager; Grafana alerting | rule ownership/delivery | on-call integration | no existing platform found | approved platform | No for alert activation |
| D3 | Alert thresholds? | domain-specific approved values | noise/late detection | operator load | audit no thresholds | baseline volumes | No for alert activation |
| D4 | Alert destination? | approved external/incident channel | recipient and credentials | notification security | Firebase unsuitable | destination owner/credentials | No |
| D5 | Metrics retention? | existing/local/remote | dashboard history/storage | storage cost/privacy | Prometheus container exists | retention/volume | Yes for basic metrics; no for history SLA |
| D6 | Log retention? | centralized log platform or container retention | investigation history | privacy/storage | no config found | log backend policy | Yes for source logging; no for history SLA |
| D7 | Integrity schedule/batch? | approved low-frequency window; manual-only | DB load/freshness | maintenance risk | read-only design | live query plan/cadence | No for integrity phase |
| D8 | Worker instance identity? | bounded role/instance label | heartbeat aggregation | cardinality | Worker process exists | naming policy | Yes only as `worker` constant |
| D9 | Provider quota/billing? | exact plan evidence or no quota alert | credit accounting | cost risk | HTTP attempt model | Provider plan/billing | Yes for request metrics, no for quota alert |
| D10 | Profile completeness? | approved field set or omit | integrity metric scope | false positives | Player fields source | G4 decision | Yes if profile check omitted |
| D11 | Retry backlog semantics? | existing domain-only or Phase 3 state | gauge meaning | operational confusion | Phase 3 paused | G1/G3/G5 | Yes if retry metrics omitted |
| D12 | Live database integrity? | isolated read-only inventory; no live check | implementation query correctness | data risk | source constraints | live/isolated database evidence | No for integrity phase |
| D13 | Alert delivery failure visibility | delivery metric/external monitor | hidden alert failure | operational risk | no platform | approved platform | No for alert activation |

## 11. Risks and Missing Evidence

| ID | Severity | Evidence | Why it matters | Required action | Owner approval |
|---|---|---|---|---|---|
| R1 | HIGH | Plan Workstreams D/F05 | integrity SQL and query load are unspecified | add exact check contracts and query plan | Schedule/severity owner |
| R2 | HIGH | API middleware and Scheduler/Provider paths | correlation may stop at API or job boundary | define propagation mechanism and fields | No |
| R3 | HIGH | Generic HTTP retry loop | actual attempt count can be miscounted | increment on every HTTP attempt | No |
| R4 | MEDIUM | different domain result shapes | uniform metrics may mislabel business results | add result mapping table | No unless semantics change |
| R5 | MEDIUM | no live integrity DB evidence | proposed checks may be invalid or expensive | isolated DB/schema/query-plan verification | DB owner |
| R6 | MEDIUM | APScheduler has internal next-run state | gauge update semantics unclear | add exact listener/update implementation | No |
| R7 | MEDIUM | no Alertmanager/rules | alert work cannot start safely | owner platform/threshold/destination decision | Yes |
| R8 | MEDIUM | no Prometheus retention or Docker volume | history SLA unavailable | owner retention/storage | Yes |
| R9 | MEDIUM | no centralized log config | traceability retention unknown | owner log backend | Yes |
| R10 | LOW | dashboard JSON is existing and complex | panel duplication/high-cardinality risk | panel/query review | No |

## 12. Required Plan Corrections

The Implementation Plan should be corrected before implementation approval:

1. Add exact sync outcome mapping for every Player module.
2. Add exact Provider actual-attempt counting pseudocode and update point.
3. Add exact correlation propagation design:
   - API;
   - Scheduler;
   - Worker;
   - Provider;
   - Service/Repository.
4. Add exact read-only integrity check SQL/repository methods, schedule, batching, timeout, severity, and metric mapping.
5. Add exact Scheduler gauge update lifecycle:
   - last success;
   - last failure;
   - next run;
   - heartbeat;
   - stale state.
6. Add exact Grafana stale-vs-zero and no-data semantics.
7. Add metric bucket/staleness/reset semantics.
8. Add concurrent integrity-check overlap protection.
9. Add alert delivery-failure verification and no-activation gate.
10. State explicitly that API target is removed or metrics remains disabled until D1 is approved.
11. State that live database query-plan verification is required before integrity implementation.
12. Add exact isolated test targets and expected assertions for:
   - no duplicate metric series;
   - no entity labels;
   - actual HTTP attempt count;
   - no Provider call by monitoring;
   - no database write;
   - no Transfer/Squad/Phase 3 behavior change.

## 13. Final Verdict

# NEEDS REVISION

The Implementation Plan is safe in scope and preserves Phase 1, Phase 2, and Phase 3 boundaries. It also provides useful implementation sequencing and correctly blocks unresolved alert, API, retention, and quota decisions.

It is not ready for developer implementation approval because:

- integrity checks lack exact SQL and database-load controls;
- Provider actual-attempt accounting is incomplete;
- correlation propagation is undefined;
- sync outcome mapping is module-agnostic;
- Scheduler gauge lifecycle is unspecified;
- Grafana stale/zero behavior and concurrency verification are incomplete.

The plan should be corrected and independently re-audited before implementation approval.
