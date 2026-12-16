# Phase 3.3 — Player System Retry / Recovery Implementation Readiness Audit

**Audit date:** 2026-12-09
**Mode:** Read-only gap closure and implementation review
**Current Git HEAD:** `4a4af0375b16775e2c605142800a439cb5a4afa8`
**Branch:** `old-working`
**Final verdict:** **READY WITH EXPLICIT DECISIONS REQUIRED**

## 1. Executive Summary

This audit closes the implementation-plan documentation gaps that can be resolved from source and existing evidence, and identifies decisions or runtime evidence that remain mandatory before implementation.

| Area | Current determination |
|---|---|
| Alembic source graph | **VERIFIED:** one source head, `20261202_squad_auto_sync` |
| Live database migration state | **NOT VERIFIED:** no isolated test container was available for a live read-only check; production containers were not queried |
| Historical isolated migration state | **HISTORICAL:** two isolated audit databases were previously upgraded to `20261202_squad_auto_sync` |
| Provider HTTP behavior | **VERIFIED:** physical attempt, retry, timeout, 429, and pagination behavior is visible in source |
| Provider billing/quota | **UNVERIFIED:** no source/Provider-account evidence establishes credits or quota conversion |
| Injury attempt semantics | **VERIFIED current source:** batch limit is confused with a per-entity attempt limit; no lifetime budget exists |
| Profile refresh scope | **PROPOSED, NOT APPROVED:** exact identity, field set, completeness/staleness triggers, and retry lifecycle defined below |
| Alert thresholds | **RECOMMENDATIONS ONLY:** no operational threshold is approved |
| Ledger retention | **RECOMMENDATIONS ONLY:** no retention/partition policy is approved |
| Phase 3.2 architecture | **COMPATIBLE:** all proposed implementation phases preserve domain-owned state and no universal queue |
| Transfer/Phase 1 | **OUT OF SCOPE:** no implementation change proposed |
| Squad/Phase 2 | **OUT OF SCOPE:** no implementation or activation change proposed |

Implementation may enter review after explicit decisions in Section 11 are recorded. Migration data and schema verification in an isolated database remain a pre-implementation gate.

## 2. Baseline and Git State

### 2.1 Git baseline

Before this audit:

- Branch: `old-working`
- HEAD: `4a4af0375b16775e2c605142800a439cb5a4afa8`
- Modified tracked file:
  - `docs/PLAYER_SYSTEM_RETRY_RECOVERY_EXISTING_IMPLEMENTATION_AUDIT.md`
- Untracked files:
  - `docs/PLAYER_SYSTEM_RETRY_RECOVERY_FINAL_TECHNICAL_DESIGN.md`
  - `docs/PLAYER_SYSTEM_RETRY_RECOVERY_IMPLEMENTATION_PLAN.md`

No staged diff was present.

The deliverable from this audit is to be:

- `docs/PLAYER_SYSTEM_RETRY_RECOVERY_IMPLEMENTATION_READINESS_AUDIT.md`

No existing code or report was modified for this baseline check.

### 2.2 Repository migration source

The source migration graph was verified with:

```text
py -3 -m alembic heads
```

Result:

```text
20261202_squad_auto_sync (head)
```

The result was confirmed with a source AST graph of all 76 migration files:

- one source head;
- 76 migration revisions;
- no extra unresolved source head.

The source ancestry is:

```text
20261117_player_team_membership_current_index
  -> 20261118_create_injury_tables
  -> 20261119_protect_injury_history_match_fk
  -> 20261120_add_injury_refresh_claim_state
  -> 20261127_team_squad_membership
  -> 20261127_transfer_evidence
  -> 20261202_squad_auto_sync
```

The source graph does not prove that a deployed database is at this head.

### 2.3 Runtime database state

The environment at audit time had production-named containers:

- `fover_postgres`
- `fover_api`
- `fover_worker`
- `fover_redis`

No `DATABASE_URL` or `TEST_POSTGRES_PASSWORD` was set in the audit shell.

A container check found no running isolated Player audit database container. The historical [`AUDIT_TEST_DATABASES_SETUP_REPORT.md`](./AUDIT_TEST_DATABASES_SETUP_REPORT.md) records that two isolated databases previously existed and were independently upgraded to `20261202_squad_auto_sync`, but this is historical evidence:

- `fover_injury_audit_test`
- `fover_transfer_audit_test`

It does not prove the current database revision or schema.

**NOT VERIFIED:** live `alembic_version`, live constraint list, and live data/backfill compatibility.

**Why not queried:** the active container names and fallback database configuration are production-oriented. The task restricts database mutation and direct Provider/Service state, and no isolated database was available at the time of this audit.

### 2.4 Migration environment gap

[`alembic/env.py`](../alembic/env.py#L61) prioritizes `DATABASE_URL`, otherwise it uses `alembic.ini`.

[`alembic.ini`](../alembic.ini) contains a local fallback URL for `fover_db`. It must not be used for implementation or migration rehearsal without an explicit isolated database URL.

Additional source gap:

- [`alembic/env.py`](../alembic/env.py#L24) imports `PlayerTeamMembership` and `TeamSquadSyncState`, but does not directly import `PlayerTeamTransferEvidence` or `MissingLineupIdentity`.
- [`app/models/__init__.py`](../app/models/__init__.py#L8) and [`app/models/__init__.py`](../app/models/__init__.py#L23) register those classes as module imports, but migration autogeneration is safer when explicitly included in `env.py`.

This must be reviewed in the implementation migration task. It is not evidence of a broken current migration; it is an autogeneration completeness risk.

## 3. Documents Reviewed

| Document | Review result |
|---|---|
| [`PLAYER_SYSTEM_RETRY_RECOVERY_EXISTING_IMPLEMENTATION_AUDIT.md`](./PLAYER_SYSTEM_RETRY_RECOVERY_EXISTING_IMPLEMENTATION_AUDIT.md) | Used as the Phase 3.1 evidence baseline |
| [`PLAYER_SYSTEM_RETRY_RECOVERY_FINAL_TECHNICAL_DESIGN.md`](./PLAYER_SYSTEM_RETRY_RECOVERY_FINAL_TECHNICAL_DESIGN.md) | Used as the approved Phase 3.2 architecture |
| [`PLAYER_SYSTEM_RETRY_RECOVERY_IMPLEMENTATION_PLAN.md`](./PLAYER_SYSTEM_RETRY_RECOVERY_IMPLEMENTATION_PLAN.md) | Used as the implementation scope and phase baseline |
| [`PLAYER_SQUAD_PROVIDER_REQUEST_COST_AUDIT.md`](./PLAYER_SQUAD_PROVIDER_REQUEST_COST_AUDIT.md) | Used for verified/assumed HTTP attempt behavior |
| [`AUDIT_TEST_DATABASES_SETUP_REPORT.md`](./AUDIT_TEST_DATABASES_SETUP_REPORT.md) | Used for historical isolated database evidence |
| [`INJURY_AUTOMATIC_SYNC_DESIGN.md`](./INJURY_AUTOMATIC_SYNC_DESIGN.md) | Used for current Injury scheduler and retry semantics |
| [`INJURY_SYSTEM_DESIGN_FREEZE.md`](./INJURY_SYSTEM_DESIGN_FREEZE.md) | Used to preserve Injury snapshot behavior |
| [`PLAYER_MASTER_COMPLETE_IMPLEMENTATION_AUDIT.md`](./PLAYER_MASTER_COMPLETE_IMPLEMENTATION_AUDIT.md) | Used for profile-refresh and partial-upsert evidence |

## 4. Gap Closure Matrix

| Gap | Evidence | Impact | Decision/action | Implementation block? |
|---|---|---|---|---|
| Source migration head | `alembic heads` reports one head | Provides a migration parent candidate | Future migration must descend from `20261202_squad_auto_sync` and recheck at implementation start | No, with recheck |
| Live migration revision | No isolated DB available; production containers untouched | Unknown deployed schema/state | Establish isolated DB before migration work; record `current_database()`, `current_user`, port, owner, `alembic_version`, constraints | **Yes** |
| Historical migration evidence | Two audit databases previously reached head | Supports graph/test compatibility only | Do not claim current production state | No |
| Provider quota/plan | No quota or credit conversion in source/reports | Cannot set exact capacity or 429 budget | Obtain Provider plan/dashboard/account quota before production defaults | **Yes for production defaults** |
| Injury attempt limit | `INJURY_REFRESH_MAX_ATTEMPTS=20` is batch limit and not a per-record limit | Injury failures can retry indefinitely | Decide total attempt vs retry semantics and migrate state | **Yes** |
| Profile refresh scope | No caller/scheduler/profile freshness state | Profile retries cannot be safely activated | Approve proposed scope/triggers/field ownership | **Yes only for profile phase** |
| Alert thresholds | Existing metrics exist, no approved thresholds | Operational alerts can be noisy or too broad | Approve values or use no alerting in first implementation | No for core implementation; yes for alert activation |
| Ledger retention | No retention policy exists | Ledger growth/storage risk | Approve retention/partition policy before production | Yes for production ledger policy |
| Ambiguous commit | Existing lineup path has partial verification, no shared protocol | A blind retry may duplicate or lose work | Implement and verify domain-specific protocol | **Yes** |
| Worker/lease runtime | Squad crash evidence historical; Injury concurrency only partially verified | Recovery behavior may differ across domains | Isolated runtime verification before claim rollout | **Yes for claim changes** |
| Redis event recovery | Event Scheduler candidate discovery uses Redis | Redis loss can suppress event refresh | PostgreSQL fallback and Redis-loss test | Yes for event recovery scope |

## 5. Actual Alembic Migration State

### 5.1 Verified source facts

- `py -3 -m alembic heads`: one head.
- Source head: `20261202_squad_auto_sync`.
- Source history: one main Player/Injury/Transfer/Squad chain after the migration merge graph.
- Migration files create:
  - Injury tables and claim state;
  - Player-Team membership;
  - Transfer evidence;
  - Squad Auto Sync state.

### 5.2 Historical database facts

The historical isolated audit setup reported:

- `fover_injury_audit_test` at head;
- `fover_transfer_audit_test` at head;
- separate owners/roles;
- test fixture cleanup.

These facts are evidence that the migrations source can build isolated databases, not that the production database is currently at head.

### 5.3 Pre-implementation database gate

Before any implementation migration:

1. run read-only database identity and revision checks in an isolated database;
2. verify `alembic_version`;
3. verify model-required tables/columns/constraints;
4. inventory violations of proposed new constraints;
5. verify migration parent can be reached from source head;
6. test upgrade and downgrade/compatibility in the isolated database;
7. record the exact container/database/role identity;
8. do not connect to production by fallback URL.

Until completed, a live migration implementation plan is **BLOCKED**, not because migration code is uncertain, but because deployed state is unknown.

## 6. Provider Quota and Billing Investigation

### 6.1 Verified physical HTTP behavior

Evidence in [`app/services/base/football_client.py`](../app/services/base/football_client.py#L145):

- normal `request()` defaults to two retries plus the initial attempt;
- the maximum page-level attempt count is three;
- it retries timeout, transport, HTTP status, and JSON exceptions;
- it does not sleep or apply exponential backoff;
- normal Squad collection uses `get()` and does not consume `Retry-After`;
- metadata `get_with_metadata()` can return 429 and 5xx metadata.

Evidence in [`app/providers/player_provider.py`](../app/providers/player_provider.py#L24):

- paginated `/players/squads` is sequential;
- `paging.total` is Provider-controlled;
- no application maximum page count exists;
- one successful page = one successful HTTP attempt;
- no physical-attempt field is currently persisted.

Evidence in [`PLAYER_SQUAD_PROVIDER_REQUEST_COST_AUDIT.md`](./PLAYER_SQUAD_PROVIDER_REQUEST_COST_AUDIT.md):

- one-page no-retry cost = one physical HTTP attempt;
- a 3-attempt exhausted page costs three HTTP attempts;
- an N-page success can cost N HTTP attempts;
- 133 one-page Teams cost 133 physical attempts for one pass;
- 133 three-attempt-exhausted one-page Teams cost a theoretical 399 attempts;
- 931 daily 7-day cost is not verified from actual runtime;
- one HTTP attempt is not proven to equal one Provider credit.

### 6.2 Failed-request billing behavior

**VERIFIED source:** failed HTTP attempts can occur and consume the HTTP client attempt count, but the application only exposes aggregate retry/failure counters.

**UNVERIFIED Provider billing:** HTTP 429, 4xx, 5xx, timeout, malformed JSON, and transport failures may or may not be billable based on the Provider plan or endpoint contract.

There is no source evidence, dashboard sample, or billing response that establishes:

- whether 429/4xx consume credits;
- whether 5xx consume credits;
- whether timeout/transport failures consume credits;
- exact daily quota;
- exact concurrent request limit;
- exact credit value of a successful Player/Squad call;
- exact plan rollover or overage behavior;
- exact dashboard metric meaning.

Official Provider dashboard/doc endpoints could not be safely/fully verified in this audit: API-Football returned 403 from direct documentation access, and the RapidAPI pricing page did not expose a documented plan quota in the fetched response.

### 6.3 Required accounting implementation

The implementation must distinguish:

| Metric | Meaning |
|---|---|
| Logical domain operation | One Team/Match/Player retry job |
| Provider HTTP attempt | One `httpx.AsyncClient.request()` |
| Successful Provider response | HTTP 2xx/expected payload |
| Failed HTTP response | 429/4xx/5xx/timeout/malformed |
| Billing uncertainty | Not asserted until Provider plan evidence exists |

The ledger must count actual HTTP attempts regardless of success. It must not infer quota from `PROVIDER_REQUESTS` or `PROVIDER_RETRIES` alone.

Before production defaults, record:

- Provider plan and daily quota;
- billing rule for failed requests;
- quota reset timezone/window;
- 429 window and header behavior;
- concurrent request allowance;
- manual requeue allowance;
- retry budget share.

**Blocking:** production quota defaults and Provider-billing conversion.

**Not blocking:** ledger implementation as an attempt-counting mechanism, if quota values remain explicit configuration/unknown.

## 7. Injury Retry Attempt Semantics

### 7.1 Current verified semantics

[`INJURY_REFRESH_MAX_ATTEMPTS`](../app/services/injury_sync_service.py#L17) currently equals `20`.

In [`app/services/scheduler.py`](../app/services/scheduler.py#L2550), this constant is passed as a candidate limit:

```text
limit=INJURY_REFRESH_MAX_ATTEMPTS
```

Therefore:

- it limits due Match IDs selected per Scheduler run;
- it does not persist a per-Match attempt count;
- it does not terminate a record after 20 Provider failures;
- it does not create an EXHAUSTED Injury state.

The only per-record count is [`consecutive_failure_count`](../app/models/injury.py#L159). It increments on failure and resets on success, and is also reset by some claim lifecycle behavior.

Existing backoff:

```text
30 minutes
1 hour
2 hours
6 hours maximum
```

Evidence: [`InjurySyncService._retry_at()`](../app/services/injury_sync_service.py#L226).

Existing claim:

- PENDING;
- UUID `claim_token`;
- 2-minute lease;
- no claim_owner field;
- replay via due/expired claim.

Evidence: [`InjurySyncService.sync_initial_ingestion()`](../app/services/injury_sync_service.py#L589) and [`InjuryRepository.claim_sync_attempt()`](../app/repositories/injury_repository.py#L411).

### 7.2 Required semantic decision

Choose one explicit meaning for the new per-record setting:

**Recommended:** total Provider/domain attempts = 20.

After each actual Provider attempt:

```text
domain_attempt_count += 1
provider_request_count += actual_http_attempts
```

At the 20th failed Provider attempt:

- transition to EXHAUSTED;
- set no automatic next-eligible time;
- retain last error/category;
- require manual requeue or configuration correction.

**Alternative not recommended:** 20 retries plus the initial attempt would allow 21 Provider logical attempts and must not be represented by the existing batch constant.

Permanent HTTP 400/401/403:

- no automatic retry;
- terminal/FAILED immediately;
- 401/403 require credential/configuration repair;
- 400 requires request/data/identity correction;
- manual requeue resets a new approved budget, not the old budget.

### 7.3 Required implementation state

Add or establish for Injury:

- `retry_count` or `attempt_count`;
- `provider_request_count`;
- `failure_category`;
- `claim_owner`;
- `exhausted_at`;
- allowed EXHAUSTED status;
- index `(sync_status, next_eligible_at)`;
- index `(lease_expires_at)`;
- status constraint/backfill safety.

The batch limit and record-attempt budget must be separate names/settings.

**Blocking:** decision that 20 is batch selection, record retry, or total attempt; the first is already source fact and cannot serve as record lifetime budget.

## 8. Player Profile Refresh Scope

### 8.1 Verified current scope

Verified facts:

- `Player` stores:
  - canonical `(provider, provider_id)`;
  - name;
  - nationality;
  - birth date/place/country;
  - height;
  - weight;
  - position;
  - preferred foot;
  - photo.
- `/players?id=...` is implemented by [`PlayerProvider.get_player()`](../app/providers/player_provider.py#L16).
- No caller/scheduler/Worker/profile lifecycle was found.
- `updated_at` changes for partial upserts and is not a full-profile refresh timestamp.
- Squad writes populate a partial subset; lineup, event, injury, and rebuild writers do not guarantee full profile completeness.

### 8.2 Proposed exact profile-refresh scope

The following is a **recommendation for owner approval**, not a current implemented feature.

### Canonical entity

- Provider: `api-football`;
- exact Provider Player ID;
- local `Player` row resolved only through `(provider, provider_id)`;
- no name-only resolution.

### Fields fetched

Full profile payload fields that map to existing Player columns:

- `name`;
- `first_name`;
- `last_name`;
- `nationality`;
- `birth_date`;
- `birth_place`;
- `birth_country`;
- `height`;
- `weight`;
- `position`;
- `preferred_foot`;
- `photo`.

Canonical identity fields (`provider`, `provider_id`) are immutable from profile refresh.

### Trigger conditions

Profile refresh should be eligible under one of these triggers:

1. explicit authorized manual refresh for one exact Provider/local Player;
2. successful canonical discovery of a new Player that is missing a required profile field;
3. existing profile is stale by an owner-approved freshness window;
4. a profile is incomplete and completeness confidence is below the approved target.

The first implementation phase should not enable a broad scheduled poll merely because `/players?id=...` exists.

### Trigger frequency recommendation

- Manual: any approved operator request, still rate-limited and deduplicated.
- Missing-field: at discovery, then retry on shared backoff.
- New Player: one initial full-profile attempt.
- Stale profile: recommended default every 30 days.
- No same Player refresh more than once while a valid claim is active.

The 30-day value is a recommendation, not an approved production setting.

### Eligibility boundary

Include:

- existing canonical `Player`;
- exact Provider identity;
- no conflicting canonical row;
- no active claim;
- Provider quota remaining.

Exclude:

- unresolved Provider-only names;
- ambiguous identity candidates;
- identity conflicts;
- Teams/Leagues merely as profile scope;
- players without exact Provider ID.

### Profile write rules

- preserve existing non-null fields when incoming profile omits them;
- overwrite only fields with explicit Provider evidence;
- reject malformed or conflicting identity;
- never create a Player by name only;
- preserve photo URL validation;
- append full profile refresh outcome to Provider/attempt ledgers.

### Proposed lifecycle

```text
PENDING
  -> CLAIMED
  -> RUNNING
  -> SUCCESS
  -> RETRY_WAIT
  -> FAILED
  -> EXHAUSTED
  -> manual requeue
```

No profile table or migration is approved by this audit. It is a future implementation phase decision.

**Blocking:** whether the project accepts a scheduled stale-profile refresh and whether 30 days is the desired freshness window.

**Not blocking core retry implementation:** no profile lifecycle is required to implement shared contracts, ledgers, Injury, and lineup claim recovery.

## 9. Monitoring Alert Threshold Recommendations

The following values are recommendations. They are not approved thresholds.

| Alert | Recommended starting threshold | Rationale |
|---|---|---|
| Oldest retry-pending age | Greater than 4 times the domain interval | Avoid alerting for normal retry delays |
| Retry backlog | Greater than 25% of eligible work for 15 minutes | Queue growth indicates recovery throughput issue |
| HTTP 429 rate | Greater than 5% of actual HTTP attempts over 15 minutes | Detects Provider throttling before quota exhaustion |
| HTTP 5xx rate | Greater than 10% over 15 minutes | Detects sustained Provider/transport degradation |
| Permanent auth 401/403 | Any first failure | Likely credential/configuration issue |
| Permanent 400 | More than 10/minute or any identity-wide pattern | Detect bad request/config/contract drift |
| Exhausted work | Any new exhausted record; page after 1 hour | Requires operational review |
| Stale claim | Any claim older than 2 claim-lease periods | Indicates Worker/recovery failure |
| Ambiguous commit | Any occurrence | Must be manually reviewed |
| Ledger write failure | Any occurrence | Provider accounting may be incomplete |
| Recovery success failure | >10% of recovery attempts over 30 minutes | Detects repeated stale lease/Worker issue |
| Worker/Scheduler health | No healthy heartbeat or missed 2 intervals | Existing runtime health issue |

Recommended initial action:

- page on ambiguous commit, repeated 401/403, or ledger write failure;
- warn on 429/5xx/backlog/exhaustion;
- no alert until backlog and timing baselines exist.

Thresholds should be converted to Prometheus rules only after operator approval.

## 10. Retry Ledger Retention Recommendations

### 10.1 Execution attempt ledger

Recommended retention:

- 180 days online;
- 2-year archive if operational compliance requires audit;
- no normal delete by retry processing.

### 10.2 Provider request ledger

Recommended retention:

- 365 days online;
- longer archive if billing reconciliation is required;
- retain enough history to reconstruct monthly and rolling quotas.

Actual billing evidence may require longer retention. This is a recommendation.

### 10.3 Partitioning

Before operational volume:

- index on operation and timestamp;
- partition by month only after volume evidence supports it;
- do not delete request records as a normal retry cleanup;
- preserve a Provider request invoice-reconciliation export.

### 10.4 Data minimization

Never store:

- Provider API key;
- Authorization header;
- raw response payload;
- cookies/session tokens;
- personal payload fields not needed for correlation.

Store:

- operation/entity key hash;
- HTTP status;
- failure category;
- timestamps;
- request correlation ID;
- Retry-After;
- outcome and attempt number.

## 11. Cross-Check Against Hybrid Architecture

| Phase in implementation plan | Hybrid architecture compliance |
|---|---|
| Migration/schema | **PASS:** domain additions and ledgers, no universal queue |
| Shared contracts | **PASS:** contract is failure-policy infrastructure only |
| Ledger implementation | **PASS:** append-only audit infrastructure |
| Injury integration | **PASS:** Injury sync-state remains authoritative |
| Final lineup | **PASS:** finalization table remains authoritative |
| Identity/profile | **PASS:** exact domain/Player state remains authoritative |
| Membership/Transfer | **PASS:** no generic retry overrides evidence |
| Event | **PASS:** PostgreSQL fallback; Redis remains hint |
| Manual recovery | **PASS:** domain validation and ledger remain required |
| Monitoring | **PASS:** infrastructure visibility, no business ownership |
| Squad Auto Sync | **OUT OF SCOPE:** no change |

No proposed phase introduces:

- a universal `player_retry_queue`;
- a generic state machine that replaces Transfer evidence;
- a generic retry overwrite of business data;
- automatic Squad reactivation;
- Redis as authoritative retry state;
- nested Provider retry loops.

## 12. Profile, Injury, and Ledger Decision Table

| Decision | Recommendation | Status | Required before implementation |
|---|---|---|---|
| Injury 20 | Separate batch candidate limit from 20 total domain attempts | Proposed | Yes |
| Injury 400/401/403 | Permanent by default | Proposed | Yes |
| Profile refresh schedule | On-demand/manual, discovery incomplete, and 30-day stale | Proposed | Yes for profile phase |
| Profile scope | Existing canonical API-Football Player fields | Proposed | Yes for profile phase |
| Ledger retention | 180d attempt, 365d Provider | Proposed | Yes for production |
| Alert thresholds | Table in Section 9 | Proposed | Yes for alert activation |
| Provider quota | Unknown; no fixed production value | Blocked | Yes for production dispatch |
| Jitter | ±10% optional | Proposed | Yes for rollout |
| Lineup claim lease | Must exceed p95 Provider latency; exact duration unknown | Proposed | Yes |
| Manual requeue budget | Explicitly consume/reset budget; exact policy unknown | Proposed | Yes |

## 13. Dependencies

### 13.1 Implementation dependencies

```text
isolated Alembic baseline
  -> migration compatibility
  -> ledger models/repositories
  -> shared classification/retry contracts
  -> domain repositories
  -> domain services
  -> Worker/Scheduler integration
  -> monitoring/manual recovery
  -> isolated verification
```

Profile refresh depends on:

- profile field ownership decision;
- stale/freshness policy;
- Provider quota;
- profile claim state;
- manual/automatic trigger approval.

Event recovery depends on:

- PostgreSQL candidate query;
- Redis-loss test;
- Match freshness data.

Injury integration depends on:

- final attempt-count semantics;
- migration;
- claim owner;
- EXHAUSTED state;
- Provider ledger.

Lineup integration depends on:

- lease duration;
- candidate eligibility timestamp;
- claim token;
- commit ambiguity verifier.

### 13.2 Phase dependencies

The implementation-plan phase order remains valid with one required insertion:

```text
Phase 0: isolated migration and runtime baseline
Phase 1: schema/ledgers
Phase 2: shared classification
Phase 3: provider/execution ledger
Phase 4: Injury
Phase 5: lineup
Phase 6: identity/profile
Phase 7: event fallback
Phase 8: monitoring/operator
Phase 9: isolated verification
```

Profile scope does not need to block the core ledger/Injury/lineup implementation if explicitly separated and phased.

## 14. Risks and Blockers

| Risk | Evidence | Impact | Mitigation | Blocks implementation? |
|---|---|---|---|---|
| Live migration revision unknown | No read-only isolated DB check | Migration may conflict with deployed constraints/data | isolated preflight and inventory | **YES** |
| Production fallback URL | `alembic.ini` contains `fover_db` fallback | Rehearsal could accidentally target production | explicit test URL guard | **YES** |
| Provider billing unknown | source and reports do not expose credits/quota | retry protection could be incorrect | account quota evidence or conservative feature gate | **YES for dispatch defaults** |
| Injury batch limit misused | source constant passed to candidate limit | record can be retried indefinitely | separate constants and add EXHAUSTED | **YES** |
| Profile lifecycle absent | source and audit verified | proposed refresh is not operational | approval plus isolated phase | No for core |
| 400/401/403 retry | Injury currently retries provider failure state | quota/auth issues may repeatedly consume requests | permanent classification | **YES** |
| Ambiguous commit | only partial lineup implementation | blind retry can duplicate | domain verifier | **YES** |
| Redis event loss | source candidate path | event refresh can stall | PostgreSQL candidate fallback | **YES only event phase** |
| Ledger volume | no retention/production volume evidence | storage growth | 365d recommended, partition later | No, but policy required before production |
| Worker rollout | deployment overlap unknown | old/new lease incompatibility | nullable fields, compatibility test | **YES for claim migration** |

## 15. Acceptance Criteria and Readiness Gates

### 15.1 Gate A — migration ready

- isolated database identity verified;
- source migration parent verified;
- current schema and constraints inventoried;
- historical violations/backfill tested;
- upgrade/downgrade compatibility verified.

### 15.2 Gate B — Provider accounting ready

- actual HTTP attempt counted;
- Provider plan/quota evidence obtained or conservative unknown mode approved;
- 429/Retry-After behavior approved;
- manual requeue budget policy approved.

### 15.3 Gate C — domain lifecycle ready

- Injury 20 semantics finalized;
- 400/401/403 permanent behavior finalized;
- lineup claim lease duration approved;
- profile scope explicitly in/out;
- Squad remains disabled.

### 15.4 Gate D — verification ready

- unit tests for classification/backoff;
- PostgreSQL integration for claims/rollback/ambiguous commit;
- Worker runtime fake-Provider tests;
- Redis-loss test for event fallback;
- Transfer and Squad closed-path regressions.

## 16. Explicitly Excluded Scope

No implementation, migration, database write, Redis write, Provider call, Docker start/stop, Scheduler edit, Worker edit, or production configuration change was performed.

Not in scope:

- reopening Transfer Handling Phase 1;
- reactivating Squad Auto Sync Phase 2;
- changing existing Squad eligibility or capacity;
- changing League/Match scope;
- destructive cleanup;
- production migration;
- real Provider API verification.

## 17. Final Verdict

# READY WITH EXPLICIT DECISIONS REQUIRED

The approved Hybrid Architecture is preserved and the implementation plan is cross-checked. The source migration graph has one verified head. However, implementation must not begin until the owner resolves Provider quota/billing, Injury 20-attempt semantics, profile-refresh scope, alert thresholds/ledger retention, and isolated migration/runtime evidence.

The implementation-plan core can be reviewed now. Production defaults and claim/ledger migrations require the explicit decisions and gates above.
