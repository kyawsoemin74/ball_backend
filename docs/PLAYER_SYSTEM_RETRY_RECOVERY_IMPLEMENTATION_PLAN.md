# Phase 3.3 — Player System Retry / Recovery Implementation Plan

**Planning status:** Planning only; no implementation authorized
**Baseline:** branch `old-working`, HEAD `4a4af0375b16775e2c605142800a439cb5a4afa8`
**Source migration head:** `20261202_squad_auto_sync`
**Recommended verdict:** **READY WITH GAPS**

## 1. Executive Summary

This plan implements the approved Phase 3.2 architecture:

**Hybrid Domain-Owned Retry State + Shared Failure/Retry Contracts + Append-Only Provider/Attempt Ledgers**

The implementation does not add a universal Player retry queue.

It will:

1. preserve each domain's existing lifecycle and authoritative table;
2. introduce a reusable failure classification and retry policy contract;
3. add append-only attempt and Provider-request ledgers;
4. add only the domain fields and constraints needed for durable retries and claims;
5. integrate through existing Provider, Service, SyncService, Repository, Worker, and Scheduler patterns;
6. preserve Transfer Phase 1 and leave Squad Auto Sync closed and disabled.

The highest-priority implementation areas are:

- shared Provider/HTTP failure classification;
- actual Provider request accounting;
- Injury permanent-failure and lifetime-attempt handling;
- lineup retry eligibility and stale/claim handling;
- Redis-independent event candidate recovery;
- ambiguous commit verification;
- manual operator recovery and observability.

Current source evidence is sufficient to prepare implementation. Production quotas, deployed migration revision, live database constraints/data, and some Docker runtime behavior remain evidence gaps.

## 2. Approved Design Reference

The controlling design is [`PLAYER_SYSTEM_RETRY_RECOVERY_FINAL_TECHNICAL_DESIGN.md`](./PLAYER_SYSTEM_RETRY_RECOVERY_FINAL_TECHNICAL_DESIGN.md).

Mandatory design decisions:

- domain-owned retry state;
- shared failure classification and retry policy contracts;
- append-only Provider and execution history;
- no universal Player retry queue;
- no change to the Provider -> Service -> SyncService -> Repository -> Database direction;
- Provider I/O outside database transactions;
- PostgreSQL leases, claims, row/advisory locks, and claim fencing;
- no blind write/Provider retry after ambiguous commit;
- no Squad Auto Sync activation;
- no change to approved Transfer evidence semantics.

The earlier [`PLAYER_SYSTEM_RETRY_RECOVERY_EXISTING_IMPLEMENTATION_AUDIT.md`](./PLAYER_SYSTEM_RETRY_RECOVERY_EXISTING_IMPLEMENTATION_AUDIT.md) is the reliability baseline.

## 3. Baseline and Git State

### 3.1 Git baseline

- Branch: `old-working`
- HEAD: `4a4af0375b16775e2c605142800a439cb5a4afa8`
- No staged changes were present.
- One pre-existing tracked modification remains:
  - `docs/PLAYER_SYSTEM_RETRY_RECOVERY_EXISTING_IMPLEMENTATION_AUDIT.md`
- One pre-existing untracked design remains:
  - `docs/PLAYER_SYSTEM_RETRY_RECOVERY_FINAL_TECHNICAL_DESIGN.md`
- The worktree initially did not contain this implementation plan.

At implementation start, the implementer must recapture:

- branch and HEAD;
- staged and unstaged diffs;
- untracked files;
- Alembic graph and installed revision;
- isolated test database identity;
- test Redis DB;
- enabled Scheduler/Worker configuration.

The repository may change before implementation begins. This plan is valid only against the baseline behavior documented here unless it is reverified.

### 3.2 Migration graph

The migration graph was computed from the 76 migration files; the repository source has one current head:

- `20261202_squad_auto_sync`

The migration parent chain relevant to Player implementation is:

```text
20261117_player_team_membership_current_index
  -> 20261118_create_injury_tables
  -> 20261119_protect_injury_history_match_fk
  -> 20261120_add_injury_refresh_claim_state
  -> 20261127_team_squad_membership
  -> 20261127_transfer_evidence
  -> 20261202_squad_auto_sync
```

This is a source-revision fact. The installed database revision and whether all migration constraints match source are **unverified** and require an isolated/approved migration audit before implementation.

### 3.3 Mandatory source documents

| Document | Status |
|---|---|
| Final technical design | Available |
| Existing implementation audit | Available |
| [`PLAYER_TRANSFER_HANDLING_IMPLEMENTATION_PLAN.md`](./PLAYER_TRANSFER_HANDLING_IMPLEMENTATION_PLAN.md) | Available |
| [`PLAYER_TRANSFER_HANDLING_IMPLEMENTATION_REPORT.md`](./PLAYER_TRANSFER_HANDLING_IMPLEMENTATION_REPORT.md) | Available |
| [`PLAYER_SQUAD_AUTO_SYNC_FINAL_TECHNICAL_DESIGN.md`](./PLAYER_SQUAD_AUTO_SYNC_FINAL_TECHNICAL_DESIGN.md) | Available |
| [`PLAYER_SQUAD_AUTO_SYNC_IMPLEMENTATION_PLAN.md`](./PLAYER_SQUAD_AUTO_SYNC_IMPLEMENTATION_PLAN.md) | Available |
| [`PLAYER_SQUAD_AUTO_SYNC_IMPLEMENTATION_REPORT.md`](./PLAYER_SQUAD_AUTO_SYNC_IMPLEMENTATION_REPORT.md) | Available |
| [`PLAYER_SQUAD_AUTO_SYNC_CRASH_RESTART_RECOVERY_REPORT.md`](./PLAYER_SQUAD_AUTO_SYNC_CRASH_RESTART_RECOVERY_REPORT.md) | Available |
| [`INJURY_POSTGRESQL_RUNTIME_VERIFICATION_REPORT.md`](./INJURY_POSTGRESQL_RUNTIME_VERIFICATION_REPORT.md) | Available |
| [`INJURY_FRESH_INTEGRATION_AUDIT_REPORT.md`](./INJURY_FRESH_INTEGRATION_AUDIT_REPORT.md) | Available |
| [`LIVE_LINEUP_RUNTIME_HEALTH_REPORT.md`](./LIVE_LINEUP_RUNTIME_HEALTH_REPORT.md) | Available |
| [`PHASE_3_EVENT_TEAM_ID_CANONICAL_IDENTITY_IMPLEMENTATION_REPORT.md`](./PHASE_3_EVENT_TEAM_ID_CANONICAL_IDENTITY_IMPLEMENTATION_REPORT.md) | Available |

## 4. Existing Implementation Summary

### 4.1 Shared HTTP Provider

Two related implementations exist:

- [`app/providers/base/football_api_client.py`](../app/providers/base/football_api_client.py) contains metadata/legacy HTTP behavior.
- [`app/services/base/football_client.py`](../app/services/base/football_client.py) contains the actual generic request implementation.

Current behavior:

- `request()` retries exceptions and HTTP statuses up to `retries + 1`, with default retries `2`, and no delay.
- `request_with_metadata()` retries 5xx when retries are enabled.
- Provider-specific Player/Injury paths pass `retries=0`.
- No shared durable Provider ledger exists.

### 4.2 Injury

[`app/services/injury_sync_service.py`](../app/services/injury_sync_service.py) has:

- 2-minute claim lease;
- UUID claim token;
- PENDING claim state;
- 30m/1h/2h/6h backoff;
- `consecutive_failure_count`;
- current state and next eligibility;
- scheduler candidate discovery;
- token/fixture fencing.

Limits:

- no `retry_count`/lifetime provider budget;
- no EXHAUSTED state;
- no claim owner;
- permanent 400/401/403 are not distinguished;
- `INJURY_REFRESH_MAX_ATTEMPTS=20` is batch limit, not a record attempt limit.

### 4.3 Final lineup

[`app/models/match_lineup_finalization.py`](../app/models/match_lineup_finalization.py) has:

- REQUIRED/RUNNING/RETRYABLE/TERMINAL/SUCCESS;
- `attempt_count`;
- failure category/reason/diagnostics;
- required and completed timestamps.

[`app/repositories/final_lineup_finalization_repository.py`](../app/repositories/final_lineup_finalization_repository.py) discovers retry candidates. [`app/services/fixture_sync_service.py`](../app/services/fixture_sync_service.py) has:

- five-attempt terminal handling;
- a partial lineup specialization;
- commit ambiguity handling that records failure metadata in a follow-up transaction;
- Match advisory lock.

Missing:

- claim owner/token/lease;
- next eligibility;
- Provider request count;
- retry policy configuration separate from attempt count.

### 4.4 Player identity and profile

[`app/services/player_identity_resolution_service.py`](../app/services/player_identity_resolution_service.py) returns in-memory retryable/terminal readiness. [`app/models/missing_lineup_identity.py`](../app/models/missing_lineup_identity.py) stores unresolved slots and `retry_eligible`.

No production Scheduler call consistently consumes missing-lineup retry eligibility.

[`app/providers/player_provider.py`](../app/providers/player_provider.py) has `/players?id=` profile fetch and `/players/squads` squad collection, but no profile refresh lifecycle.

### 4.5 Membership and Transfer

[`app/models/player_team_membership.py`](../app/models/player_team_membership.py) has:

- exact membership identity;
- partial unique current membership;
- Player/Team foreign keys.

[`app/models/player_team_transfer_evidence.py`](../app/models/player_team_transfer_evidence.py) and [`app/repositories/player_team_transfer_evidence_repository.py`](../app/repositories/player_team_transfer_evidence_repository.py) preserve PENDING/CONFIRMED/CANCELLED/REJECTED evidence and lazy seven-day expiry.

No retry state or generic recovery job should change these semantics.

### 4.6 Squad

[`app/models/team_squad_sync_state.py`](../app/models/team_squad_sync_state.py) and [`app/services/squad_auto_sync_service.py`](../app/services/squad_auto_sync_service.py) contain the closed Squad claim/retry pattern.

It must remain disabled:

- `SQUAD_AUTO_SYNC_ENABLED=False`;
- scheduler registration remains present but early returns;
- no implementation task starts or activates it.

### 4.7 Events

[`app/services/scheduler.py`](../app/services/scheduler.py) obtains event candidates through [`app/services/active_match_service.py`](../app/services/active_match_service.py), backed by Redis. Event write/replacement is transactionally owned by the Event service/repository.

Redis loss can remove candidate hints. Future recovery must use PostgreSQL Match state for reconstruction.

## 5. Target Implementation Architecture

### 5.1 Shared contracts

Add one lightweight module package for:

```text
app/player_retry/
  failure_classification.py
  retry_policy.py
  provider_request.py
  recovery.py
```

This package must contain contracts and small primitives only. It must not own domain business transitions.

Required result type:

```text
FailureClass
Retryable
Permanent
ErrorCode
HTTPStatus
RetryAfter
ProviderAttemptCount
DomainAttemptCount
NextEligibleAt
ClaimOwner
ClaimToken
TerminalReason
```

### 5.2 Shared ledgers

Create:

- `player_execution_attempts`;
- `player_provider_requests`.

No universal queue table.

The ledgers are append-only. Normal success/failure processing never deletes or overwrites an attempt/request record.

### 5.3 Domain ownership

Domain table/repository/service remains authoritative:

| Domain | State owner |
|---|---|
| Injury | `match_injury_sync_states` |
| Final lineup | `match_lineup_finalization` |
| Missing lineup identity | `missing_lineup_identity` |
| Transfer | `player_team_transfer_evidence` |
| Membership | `player_team_memberships` |
| Squad direct sync | `team_squad_sync_state` latest attempt only |
| Profile, if approved | new profile/domain state |

### 5.4 Execution boundaries

Each domain:

1. validates exact identity;
2. claims or locks;
3. commits the claim if necessary;
4. executes Provider I/O outside the database transaction;
5. revalidates token/lease/generation;
6. starts a transaction;
7. applies idempotent writes;
8. commits;
9. appends attempt/provider records in the same verified result transaction where possible.

Cache invalidation occurs after commit and may fail without rolling back the database.

## 6. Domain-by-Domain Implementation Plan

### 6.1 Player identity

Likely files:

- `app/services/player_identity_resolution_service.py`
- `app/repositories/player_repository.py`
- `app/models/player.py`
- `app/models/missing_lineup_identity.py`
- `app/repositories/missing_lineup_identity_repository.py`
- relevant lineup/Injury calling services.

Tasks:

- keep exact `(provider, provider_id)` resolution authoritative;
- classify missing ID, ambiguous ID, team conflict, and lookup unavailable separately;
- persist only a new recovery state if current diagnostic tables cannot express eligibility and budget;
- preserve terminal identity conflicts;
- add exact-identity claim replay key;
- do not add name-only fallback to canonical identity.

Required migration only if missing identity state lacks next eligibility/attempt/token.

### 6.2 Player Master/profile

Likely files:

- `app/models/player.py`
- `app/repositories/player_repository.py`
- `app/providers/player_provider.py`
- `app/services/player_master_rebuild_service.py`
- `app/services/player_sync_service.py`

Tasks:

- preserve canonical provider tuple upsert;
- use `ON CONFLICT`/constraint-backed upsert;
- preserve existing profile fields on partial payload;
- define field ownership/freshness before automatic profile refresh;
- if profile refresh is in scope, add a profile refresh state keyed by exact Player identity;
- record provider attempts outside successful upsert.

Profile refresh remains a **decision required** until user approves an independent domain lifecycle.

### 6.3 Player membership

Likely files:

- `app/models/player_team_membership.py`
- `app/repositories/player_team_membership_repository.py`
- `app/services/player_team_membership_service.py`
- `app/services/player_sync_service.py`

Tasks:

- preserve unique current membership protection;
- place membership, evidence, and snapshot success writes in one transaction;
- make replayed snapshot writes generation-aware;
- verify existing Player locks cover every affected Player;
- preserve historical membership closure data;
- roll back evidence changes when membership transaction fails.

### 6.4 Transfer evidence

Likely files:

- `app/models/player_team_transfer_evidence.py`
- `app/repositories/player_team_transfer_evidence_repository.py`
- `app/services/player_team_membership_service.py`
- migration `20261127_add_player_team_transfer_evidence.py`

Tasks:

- no generic retry transition is allowed;
- preserve PENDING, seven-day expiry, Team A generations, and PENDING withholding;
- append attempt history around complete-Squad reconciliation, but do not mutate evidence solely due to a failed Provider attempt;
- only a successful, complete snapshot may update evidence;
- retry a complete-Squad operation transactionally.

No change to Phase 1 business behavior is allowed.

### 6.5 Injury

Likely files:

- `app/models/injury.py`
- `app/repositories/injury_repository.py`
- `app/services/injury_sync_service.py`
- `app/services/injury_service.py`
- `app/providers/injury_provider.py`
- `app/services/scheduler.py`

Tasks:

- add domain attempt/provider counters;
- add claim owner and EXHAUSTED/terminal classification;
- preserve existing two-minute claim lease;
- classify permanent 400/401/403 without retry;
- preserve 429 Retry-After;
- retain 30m/1h/2h/6h existing schedule unless separately approved;
- use the existing 20 as a true per-Injury Provider/attempt maximum, while scheduling batch candidate limit remains separate;
- add fencing for claim owner/token/fixture/generation;
- append attempt records.

The 20-attempt default is existing source, but the plan must resolve whether it is retries or total attempts before implementation:

**Decision required:** Injury `INJURY_REFRESH_MAX_ATTEMPTS=20` should likely mean total provider attempts. The implementation must not silently count it as two different meanings.

### 6.6 Lineup

Likely files:

- `app/models/match_lineup_finalization.py`
- `app/repositories/final_lineup_finalization_repository.py`
- `app/services/fixture_sync_service.py`
- `app/services/lineup_service.py`
- `app/services/scheduler.py`

Tasks:

- preserve REQUIRED/RUNNING/RETRYABLE/TERMINAL/SUCCESS;
- add `next_eligible_at`;
- add `claim_owner`, `claim_token`, `lease_expires_at`;
- add `retry_count` and `provider_request_count`;
- integrate existing five-attempt terminal policy;
- keep terminal identity categories terminal;
- add atomic claim for retry candidates;
- reject stale Worker persistence;
- append attempt/provider records;
- make candidate query status/eligibility aware.

Do not remove existing commit ambiguity verification. Extend it instead.

### 6.7 Event/Player reconciliation

Likely files:

- `app/services/scheduler.py`
- `app/services/active_match_service.py`
- `app/services/event_sync_service.py`
- `app/repositories/event_repository.py`
- Match/Team/Player repositories

Tasks:

- validate canonical Team identity;
- retain Redis only as a hint/cache;
- implement PostgreSQL Match candidate reconstruction;
- preserve whole-snapshot event replacement transaction;
- prevent duplicate Player relationships;
- use attempt ledger for failures;
- avoid a generic Player queue unless explicitly approved.

### 6.8 Squad Auto Sync

No implementation. Existing files may be used as a fenced claim reference:

- `app/models/team_squad_sync_state.py`
- `app/repositories/team_squad_sync_state_repository.py`
- `app/services/squad_auto_sync_service.py`

Preserve:

- disabled default;
- scheduler early return;
- no Provider call;
- no configuration activation;
- no new automatic behavior.

## 7. Shared Failure Classification Plan

### 7.1 Provider failures

| Category | Classification | Retry | Owner | Attempt ledger |
|---|---|---|---|---|
| Connection timeout | `TEMPORARY_PROVIDER_TIMEOUT` | Yes | Domain | Yes |
| Read timeout | `TEMPORARY_PROVIDER_TIMEOUT` | Yes | Domain | Yes |
| DNS/network interruption | `TEMPORARY_PROVIDER_NETWORK` | Yes | Domain | Yes |
| HTTP 429 | `TEMPORARY_PROVIDER_RATE_LIMIT` | Conditional | Domain | Yes |
| HTTP 500/502/503/504 | `TEMPORARY_PROVIDER_5XX` | Yes | Domain | Yes |
| HTTP 400 | `PERMANENT_INVALID_REQUEST` | No | Domain | Yes |
| HTTP 401/403 | `PERMANENT_AUTHORIZATION` | No | Domain | Yes |
| HTTP 404 | `CONDITIONAL_NOT_FOUND` | Conditional | Domain | Yes |
| Invalid JSON | `INVALID_PROVIDER_RESPONSE` | Conditional/limited | Domain | Yes |
| Malformed payload | `INVALID_PROVIDER_RESPONSE` | Conditional/limited | Domain | Yes |

HTTP 404 must remain domain-conditioned. It is permanent for an invalid Provider identity or deleted entity, but potentially recoverable if Provider/fixture/Team state is corrected.

### 7.2 Identity/data failures

| Category | Retry | State behavior |
|---|---|---|
| Missing required identity | Conditional | Identity diagnostic or lineage retry |
| Invalid/negative Player ID | No | FAILED/TERMINAL |
| Team identity mismatch | No | FAILED/IDENTITY_CONFLICT |
| Fixture mismatch | No | FAILED/IDENTITY_CONFLICT |
| Ambiguous identity | No automatic retry | Terminal or manual review |
| Duplicate Provider records | No | Reject snapshot |
| Incomplete/unverified snapshot | Limited retry | Preserve prior snapshot |

### 7.3 Database failures

| Category | Retry | Behavior |
|---|---|---|
| Connection failure | Limited | Roll back, reclaim later |
| Deadlock | Limited | Re-run transaction and claim |
| Serialization failure | Limited | Re-run transaction |
| Unique constraint | No by default | Integrity conflict unless replay rules prove commit |
| Integrity conflict | No | Reject/error, preserve prior state |
| Flush failure | Limited | Roll back and classify DB |
| Commit failure definitive | Limited or no | Revalidate commit outcome |
| Ambiguous commit | No blind retry | Verify exact result before recovery |

### 7.4 Worker failures

- Worker crash before Provider I/O: lease recovery.
- Worker crash during Provider I/O: original response lost; lease recovery.
- Worker crash after response: stale response rejected; no automatic duplicate Provider call before commit verification.
- expired claim: atomic reclaim.
- stale claim: persistence rejected.
- Scheduler interruption: durable eligibility discovered after restart.

## 8. Shared Retry Policy Plan

### 8.1 Transport boundary

Remove nested HTTP retry behavior from domain operations:

- domain calls `get_with_metadata(..., retries=0)` or equivalent;
- `request_with_metadata()` is transport-only;
- domain receives status/error/Retry-After;
- domain owns attempt count/backoff/exhaustion.

The legacy `request()` method may remain for unrelated callers, but Player/Injury/Squad domain calls must not permit nested retry loops.

### 8.2 Backoff

Existing domain defaults:

| Domain | Existing policy |
|---|---|
| Injury | 30m, 1h, 2h, 6h; 6h max; 20 existing batch constant |
| Final lineup | five attempts |
| Squad closed | 15m base, 24h max, five retries |
| Transfer | no independent retry budget |
| Event | 600-second refresh cycle |

Proposed implementation reuses these existing values:

- no new production retry constants for Squad;
- Injury and lineup remain independently configured;
- jitter is optional and must remain disabled until capacity/storm testing defines it.

### 8.3 Retry-After

Implementation must support:

- numeric seconds;
- HTTP date;
- timezone-aware UTC comparison;
- invalid header fallback to normal backoff;
- `max(backoff, Retry-After)` unless Provider contract specifies earlier;
- no immediate retry loop.

### 8.4 Permanent failure

Permanent 400/401/403:

- set last error/category;
- set next eligible to `NULL`;
- transition to FAILED or TERMINAL;
- do not increment/reuse retry budget;
- require manual correction/requeue.

### 8.5 Exhaustion

Use domain-specific total budgets:

- Injury: decision required for retry count vs Provider attempt count;
- lineup: existing five attempts;
- Squad: existing five retries, unchanged;
- profile: not implement until scoped.

Exhausted records must expose:

- exhausted timestamp;
- final classification;
- Provider request count;
- last error;
- manual requeue eligibility.

### 8.6 Storm control

- batch discovery uses next eligibility;
- claim after selection;
- `max_instances=1` or equivalent for domain jobs;
- batch limit is configurable;
- retry share/quota must be separate from first attempts;
- first attempts and retries both consume Provider quota.

## 9. Domain State and Ledger Schema Plan

### 9.1 Injury fields

Proposed fields on `match_injury_sync_states`:

| Field | PostgreSQL type | Nullable/default | Purpose |
|---|---|---|---|
| `retry_count` | `Integer` | NOT NULL default 0 | lifetime domain retry count |
| `provider_request_count` | `Integer` | NOT NULL default 0 | actual requests for record |
| `failure_category` | `String(50)` | nullable | shared failure class |
| `claim_owner` | `String(100)` | nullable | Worker identity |
| `exhausted_at` | timestamptz | nullable | terminal exhaustion |

Constraints:

- counts >= 0;
- EXHAUSTED allowed in the status constraint;
- claim owner/token/lease consistency check if owner is added.

`consecutive_failure_count` remains a domain failure streak and must not be silently replaced by total retry count.

### 9.2 Final lineup fields

Proposed fields on `match_lineup_finalization`:

| Field | PostgreSQL type | Nullable/default | Purpose |
|---|---|---|---|
| `next_eligible_at` | timestamptz | nullable | retry scheduling |
| `retry_count` | Integer | NOT NULL default 0 | domain retry count |
| `provider_request_count` | Integer | NOT NULL default 0 | actual HTTP count |
| `claim_owner` | String(100) | nullable | current execution owner |
| `claim_token` | UUID or String(36) | nullable | fencing token |
| `lease_expires_at` | timestamptz | nullable | stale claim expiry |

Proposed constraints:

- counts >= 0;
- RUNNING/REQUIRED claim consistency;
- no successful row with active claim;
- status/terminal constraints remain.

Indexes:

- `(status, next_eligible_at, required_at, match_id)`;
- `(lease_expires_at) WHERE status='RUNNING'`.

### 9.3 Execution attempt ledger

Table: `player_execution_attempts`

| Field | Type | Nullable |
|---|---|---|
| `attempt_id` | UUID/BigInteger PK | no |
| `operation_type` | String(50) | no |
| `operation_key` | String(200) | no |
| `provider` | String(50) | no |
| `entity_type` | String(50) | no |
| `entity_id` | String(100) | no |
| `attempt_number` | Integer | no |
| `worker_identity` | String(100) | nullable |
| `claim_token` | UUID/String | nullable |
| `failure_category` | String(50) | nullable |
| `error_code` | String(100) | nullable |
| `retry_decision` | String(30) | no |
| `next_eligible_at` | timestamptz | nullable |
| `provider_request_count` | Integer | no default 0 |
| `started_at` | timestamptz | no |
| `completed_at` | timestamptz | nullable |

Rules:

- append-only;
- no credentials/Payload;
- no update/delete in normal retry processing;
- index by operation/type/key/time and failure category.

### 9.4 Provider request ledger

Table: `player_provider_requests`

| Field | Type | Nullable |
|---|---|---|
| `provider_request_id` | UUID/BigInteger PK | no |
| `attempt_id` | FK/UUID | nullable? relation to execution |
| `operation_type` | String(50) | no |
| `operation_key` | String(200) | no |
| `provider` | String(50) | no |
| `http_method` | String(10) | no |
| `endpoint` | String(200) | no |
| `entity_key_hash` | String(64) | no |
| `request_correlation_id` | String(100) | nullable |
| `http_status` | Integer | nullable |
| `failure_category` | String(50) | nullable |
| `retry_after` | String(100) | nullable |
| `started_at` | timestamptz | no |
| `completed_at` | timestamptz | nullable |
| `outcome` | String(30) | no |

The attempt link must be explicit. Provider request count is the first level of actual credit accounting.

The `entity_key_hash` prevents storing raw sensitive identity parameters as free text.

### 9.5 Historical and backfill rules

- existing Injury rows default retry counts to 0 and provider counts to 0;
- no existing `FAILED` row is promoted as due solely because `next_eligible_at` is NULL;
- existing lineup REQUIRED/RETRYABLE stays eligible until existing attempt count;
- existing lineup SUCCESS/TERMINAL remains unchanged;
- existing missing identity diagnostics remain unqueued until a candidate implementation is approved;
- existing Transfer evidence remains untouched.

## 10. Claim / Lease / Concurrency Plan

### 10.1 Injury

Repository change:

- `claim_sync_attempt()` includes `claim_owner`;
- claim upsert validates owner/token/lease;
- due query reclaims expired PENDING;
- success/failure updates require token and current fixture;
- stale token update returns false;
- no claim owner override outside transaction.

### 10.2 Lineup

Repository/service change:

- atomically claim REQUIRED/RETRYABLE record;
- set owner/token/lease;
- mark RUNNING;
- run Provider outside transaction;
- revalidate claim before commit;
- expiry is reclaimable;
- stale status/token cannot persist.

### 10.3 Identity/profile

- exact Provider identity is operation key;
- PostgreSQL row/advisory lock is used for Player;
- no name-based duplicate assignment;
- lease only if profile/identity work becomes durable.

### 10.4 Membership/Transfer

- existing Player advisory locks remain;
- transfer evidence partial indexes remain;
- complete-Squad replay is generation aware;
- Player/Membership/evidence writes stay in one transaction.
- Team A omissions and Team B appearances must retain the approved evidence semantics.

### 10.5 Two-Worker behavior

Only one claim owner can persist:

```text
Worker A claim token A
Worker B claim token B
Both start
Only B/B current claim updates allowed
A provider response revalidation rejects stale token
```

Claim lease alone is insufficient; every write verifies owner/token/generation.

## 11. Transaction and Ambiguous Commit Plan

### 11.1 Commit ownership

| Layer | Commit/rollback ownership |
|---|---|
| API route | direct/manual operation commit/rollback |
| Scheduler callback | recovery dispatch only |
| Domain SyncService | transaction mutation and commit |
| Repository | flush/atomic SQL only |
| Provider client | no database transaction |
| Ambiguous commit verifier | new separate transaction |

`get_db()` does not commit/rollback automatically.

### 11.2 Normal transaction flow

1. claim/lock in transaction;
2. commit claim if required;
3. release transaction lock before Provider I/O;
4. call Provider;
5. reacquire/revalidate lock/claim;
6. persist snapshot/evidence;
7. append ledger attempt;
8. commit once;
9. invalidate cache after commit.

### 11.3 Ambiguous commit verification

When commit raises an unknown outcome:

1. do not repeat Provider I/O;
2. do not blindly update state;
3. acquire the same domain lock/claim;
4. verify exact successful generation/snapshot/identity state;
5. verify claim token and expected result;
6. verify ledger has no duplicate attempt record;
7. transition:
   - committed exact result -> success;
   - absent exact result -> retry only after valid identity and claim;
   - mixed result/conflict -> FAILED_NEEDS_REVIEW.

No current source implementation defines this universal verifier. It must be domain-specific.

### 11.4 Commit failure classification

- definite server/transaction failure: DB commit failure, bounded retry;
- ambiguous: verification;
- constraint conflict: integrity/identity failure;
- stale claim: stale write, no retry as a duplicate.

### 11.5 Partial persistence

Player, Membership, evidence, and Provider attempt ledger must commit atomically where they represent one execution.

An append-only ledger should use a unique attempt/request key to prevent duplicate ledger rows under replay.

## 12. Provider Credit Accounting Plan

### 12.1 What is counted

Count:

- every HTTP call;
- 429 responses;
- 5xx responses;
- timeouts;
- malformed responses;
- duplicate/partial snapshots;
- paginated requests;
- requests made during Worker crash;
- manual recovery requests.

Do not count application-level retry state as actual HTTP requests.

### 12.2 Where recorded

The Provider client appends/counters at HTTP completion. The domain execution service adds operation/attempt correlation. The ledger transaction writes the final count only when the HTTP outcome is known.

If database write fails after Provider response:

- Provider request remains in the ledger;
- a separate execution retry must prove whether the provider response was consumed;
- no automatic second request until domain commit state is verified.

### 12.3 Quota inputs

Before implementation, decide:

- rolling daily quota;
- Provider 429 window;
- maximum concurrent HTTP requests;
- retry share;
- first-attempt priority;
- manual requeue budget;
- quota alert threshold.

No current deployed quota value is verified.

The existing Squad settings are closed Phase 2 values and must not become global Player defaults.

## 13. Alembic Migration Plan

### 13.1 Migration parent

The future implementation migration must descend from current source head:

```text
20261202_squad_auto_sync
```

The implementation must confirm the revision after all pre-implementation source changes.

No migration may be written or executed during planning.

### 13.2 Proposed migrations

#### Migration A — Shared ledgers

Likely one migration creates:

- `player_execution_attempts`;
- `player_provider_requests`;
- indexes;
- checks;
- foreign keys if safe.

Ledger tables must not have cascade delete that silently removes audit history.

#### Migration B — Injury

Add:

- `retry_count`;
- `provider_request_count`;
- `failure_category`;
- `claim_owner`;
- `exhausted_at`;
- status constraint update.

Index update:

- `(sync_status, next_eligible_at)`;
- `(lease_expires_at)`.

#### Migration C — Final lineup

Add:

- `next_eligible_at`;
- `retry_count`;
- `provider_request_count`;
- `claim_owner`;
- `claim_token`;
- `lease_expires_at`;
- constraints and indexes.

#### Migration D — Optional profile state

Only if profile refresh is approved. It must be a separate migration/phase.

#### No migration for Transfer

No Phase 1 column or constraint change. No migration for evidence semantics.

#### No migration for Squad activation

Do not alter the closed Squad table or scheduler configuration.

### 13.3 Pre-migration verification

Before upgrade:

- verify each model constraint is present in PostgreSQL;
- find NULL/inconsistent status data;
- find retryable records with invalid next eligibility;
- find duplicate Player/membership/attempt keys;
- find active claims older than lease;
- check installed revision equals source graph or identify extra branches.
- execute upgrade/downgrade in isolated database only.

### 13.4 Backfill

Use conservative backfill:

- counters default to 0;
- claim owner/token/lease remain NULL;
- next eligibility remains NULL for historical unknown states;
- historical terminal/success remains terminal/success;
- historical Injury FAILED remains retryable only if its existing next eligibility is present and status is compatible;
- existing final lineup REQUIRED/RETRYABLE remains eligible.

### 13.5 Rollback limitations

- ledger tables should not be dropped in normal application rollback if audit retention is required;
- domain columns can be removed only after code compatibility is confirmed;
- status constraint downgrade must not invalidate existing data;
- profile migration, if later added, requires separate reversible rollout.

## 14. Worker / Scheduler Integration Plan

### 14.1 Worker startup

`worker.py` starts APScheduler and metrics. The implementation must not add new job registration unless a separate approved domain requires it.

No new universal Scheduler loop is required.

### 14.2 Existing Player jobs

| Job | Existing owner | Retry change |
|---|---|---|
| `refresh_lineups` | scheduler/fixture sync | candidate and attempt metadata |
| `refresh_events` | scheduler/event sync | PostgreSQL candidate reconstruction |
| `refresh_injuries` | scheduler/Injury sync | claim/retry/ledger/Exhausted |
| `sync_squad_auto` | closed Squad sync | no change, remain disabled |
| lineup finalization | fixture scheduler/finalizer | claim, eligibility, ledger |

### 14.3 Redis dependency

Redis may remain:

- cache;
- active Match candidate hint;
- notification broker.

It must not become authoritative for:

- retry state;
- claims;
- next eligibility;
- attempt history;
- permanent failure.

Event candidate discovery must have a PostgreSQL fallback query based on Match status and freshness.

### 14.4 Scheduler implementation rules

Scheduler callbacks:

- discover candidates;
- dispatch domain service;
- log execution;
- never mutate domain business state;
- never calculate/overwrite Transfer evidence;
- never classify Provider failures;
- never start Squad Auto Sync.

## 15. Monitoring and Operator Recovery Plan

### 15.1 Metrics

Required metrics:

- retry-pending gauge;
- retry-due gauge;
- permanent-failure gauge;
- exhausted gauge;
- oldest pending age;
- Provider request volume;
- Provider 429 rate;
- Worker lease-expiry count;
- stale claim count;
- recovery success/failure;
- ambiguous commit count;
- manual requeue count;
- ledger write failure count.

Existing Provider and Scheduler counters can provide transport/Scheduler baselines. They must not replace append-only ledger values.

### 15.2 Logs

Every domain attempt log must include:

- operation type;
- operation key;
- worker identity;
- claim token fingerprint;
- attempt number;
- Provider request count;
- failure category;
- HTTP status;
- next eligibility;
- recovery outcome.

Never log API key, Authorization header, raw Provider payload, or personal secrets.

### 15.3 Operator actions

Future API actions must support:

- inspect failed/retry/exhausted work;
- inspect attempt and Provider history;
- retry an exact eligible operation;
- cancel an invalid pending operation;
- verify ambiguous commit;
- recover expired claim;
- mark permanent failure after approved configuration correction.

Actions must revalidate:

- identity;
- claim;
- transfer evidence;
- Provider budget;
- duplicate request;
- operation eligibility.

No threshold is invented. Alert thresholds require operational approval.

## 16. Backward Compatibility Plan

### 16.1 Existing APIs

- response schemas must remain backward compatible;
- no new required request fields;
- new retry fields may be added only as explicit optional fields;
- direct manual endpoints continue to work;
- cache behavior remains after successful commit.

### 16.2 Existing Scheduler jobs

- preserve job IDs and intervals;
- no Squad job activation;
- do not remove existing injury/lineup/event jobs;
- add ledger writes after existing domain work.

### 16.3 Rolling deployment

Deploy migration and application with compatibility order:

1. migration adds nullable/compatible fields;
2. application release reads old and new state safely;
3. new code starts claim/ledger behavior;
4. old Workers must reject or not duplicate new claim fields;
5. rolling recovery lease must be long enough for deployment overlap.

Exact Worker rollout duration is an operational decision.

### 16.4 Historical state

No historical successful data is deleted or reclassified. Historical terminal/failed data is migrated conservatively.

### 16.5 Redis loss

Redis loss must not cause:

- lost Injury retry state;
- lost finalization retry state;
- lost Transfer evidence;
- lost Membership state;
- lost claim ownership.

Redis loss may require rebuilding event candidates from PostgreSQL.

## 17. Detailed Implementation Phases

### Phase 0 — Baseline and migration verification

Objective:

- verify installed migration, constraints, and worktree.

Likely files:

- read-only inspection only.

Tasks:

- recheck branch/HEAD/diff;
- inspect installed Alembic revision in isolated database;
- run read-only constraint/data inventory;
- confirm migration head;
- confirm no migration branch conflict.

Tests:

- isolated migration graph and upgrade/downgrade rehearsal.

Acceptance:

- migration parent is proven;
- no unexpected installed constraint;
- no historical violations.

Risk: High, blocking.

Rollback: No change.

### Phase 1 — Database/schema foundation

Objective:

- add ledgers and minimal domain fields.

Likely files:

- new Alembic migration;
- `app/models/injury.py`;
- `app/models/match_lineup_finalization.py`;
- `app/models/__init__.py`.

Tasks:

- add ledger models;
- add Injury/lineup fields;
- constraints/indexes;
- backfill;
- downgrade limits.

Tests:

- migration upgrade/downgrade;
- constraint/data compatibility;
- ledger append uniqueness.

Acceptance:

- all existing data remains valid;
- old code can run against compatible schema.

Risk: High.

Rollback:

- application compatibility release first;
- migration downgrade only if ledger is retained or explicitly approved.

### Phase 2 — Shared failure classification and retry policy

Objective:

- centralize small contracts without domain overrides.

Likely files:

- new `app/player_retry` modules;
- `app/providers/base/football_api_client.py`;
- `app/services/base/football_client.py`;
- Provider wrappers.

Tasks:

- implement classification;
- implement backoff/Retry-After;
- remove nested domain HTTP retries;
- define attempt/request accounting API;
- keep Squad settings untouched.

Tests:

- unit tests for all failure classes.

Acceptance:

- permanent 4xx is not retried;
- 429 uses Retry-After;
- actual HTTP call count is available.

Risk: Medium.

Rollback:

- feature/config switch for shared transport wrapper only; no Provider activation change.

### Phase 3 — Append-only ledgers

Objective:

- record execution and Provider requests.

Likely files:

- new ledger models/repositories;
- domain SyncServices;
- HTTP transport wrapper.

Tasks:

- append attempt and request records;
- unique keys prevent replay duplicate;
- preserve provider response metadata;
- no sensitive payloads.

Tests:

- duplicate replay;
- crash after provider call;
- DB failure after Provider call.

Acceptance:

- each actual HTTP call is recorded;
- ledger replays do not duplicate.

Risk: Medium.

Rollback:

- disable ledger writes behind an explicit operational flag only after implementation review.

### Phase 4 — Injury domain integration

Objective:

- add lifetime budget, permanent failure, exhausted state, and claim owner.

Likely files:

- Injury model/repository/service/provider/scheduler.

Tasks:

- owner/token fencing;
- add exhaustion;
- permanent 4xx handling;
- attempt/request ledger;
- preserve snapshot state.

Tests:

- unit/repository/PostgreSQL/Docker crash tests.

Acceptance:

- stale claim cannot write;
- permanent 4xx not retried;
- retry wait and exhaustion are observable.

Risk: High.

Rollback:

- compatibility migration; domain retry feature switch requires separate approval.

### Phase 5 — Final lineup integration

Objective:

- make lineup retry durable and fenced.

Likely files:

- finalization model/repository/service/scheduler.

Tasks:

- next eligibility;
- claim owner/token/lease;
- five-attempt policy;
- ledger;
- commit ambiguity verifier.

Tests:

- claim race;
- commit ambiguity;
- stale claim;
- Redis loss.

Acceptance:

- terminal and success preserve business state;
- no duplicate analytics/lineups.

Risk: High.

Rollback:

- old required/retryable behavior remains compatible while new fields remain nullable.

### Phase 6 — Identity and profile

Objective:

- recover unresolved identities without unsafe canonical writes.

Likely files:

- identity/missing-lineup repositories/services;
- lineup finalizer;
- player provider/repository.

Tasks:

- durable eligibility/candidate selection;
- exact identity only;
- profile state only if approved.

Tests:

- unresolved, ambiguous, collision, and replay.

Acceptance:

- no name-only identity assignment.

Risk: Medium.

Rollback:

- stop candidate discovery while preserving diagnostic records.

### Phase 7 — Event Redis-independent recovery

Objective:

- make event candidates reconstructible.

Likely files:

- active Match service;
- Event repository/service;
- Scheduler.

Tasks:

- PostgreSQL fallback candidate query;
- preserve Redis cache behavior;
- ledger failed refreshes.

Tests:

- Redis key loss;
- Worker restart;
- duplicate event replay.

Acceptance:

- event work is rediscovered.

Risk: Medium.

Rollback:

- Redis hint remains an optimization; fallback query can be disabled only by separate approval.

### Phase 8 — Operator and monitoring

Objective:

- expose retry state and safe recovery.

Likely files:

- admin Player API;
- monitoring;
- ledger repositories/services.

Tasks:

- listing/detail APIs;
- operator actions;
- metrics/logs;
- audit actions.

Tests:

- authorization;
- stale claim action;
- evidence integrity;
- no Squad activation.

Acceptance:

- every action validates identity/budget/lease.

Risk: High if admin actions are broadened.

Rollback:

- remove action endpoints but preserve read/metrics.

### Phase 9 — Verification and isolated runtime

Objective:

- prove implementation behavior.

Likely files:

- focused tests only.

Tasks:

- unit, PostgreSQL, concurrency, Docker fake-Provider, regression tests.

Acceptance:

- no real Provider, production DB/Redis, or Squad activation.

Risk: Medium.

Rollback:

- no deployment until isolated suite passes.

## 18. Test and Verification Matrix

### A. Unit tests

| Test area | Expected result | Evidence |
|---|---|---|
| Failure classification | exact 400/401/403/404/429/5xx/network/payload/DB classes | test results |
| Retry-After numeric/date | max(backoff, Provider deadline) | test results |
| Backoff | existing domain schedule; maximum and bounds | test results |
| State transitions | invalid transitions rejected | test results |
| Provider budgets | actual HTTP count and domain attempt separate | test results |
| Ambiguous commit | no blind write/Provider retry | test results |
| Transfer replay | PENDING/evidence semantics unchanged | test results |

### B. PostgreSQL integration tests

| Test | Expected result |
|---|---|
| Atomic claim | one winner |
| Concurrent claims | duplicate prevented |
| Expired lease | reclaimable |
| stale token | write rejected |
| transaction rollback | no partial domain/ledger success |
| constraint conflict | classified, not retried indefinitely |
| ambiguous commit | exact committed result verified |
| Injury state | exhausted/failed/retry wait valid |
| lineage | duplicate generation not counted |
| ledger | no duplicate attempt/request under replay |

### C. Worker/Docker runtime

Use isolated database/Redis only, no production services.

| Scenario | Expected |
|---|---|
| crash before Provider | lease survives and reclaims |
| crash during Provider | no stale persistence |
| crash after response | commit verification decides |
| crash during transaction | rollback; lease recovery |
| crash after commit | success verification without Provider repeat |
| restart | due state discovered |
| Redis loss | lineup/Injury/Transfer survive; Event fallback |
| two Workers | one claim, stale write rejected |

### D. Provider simulation

Use fake/mock responses for:

- timeout;
- connection failure;
- HTTP 429 with Retry-After;
- 500/502/503/504;
- 400/401/403/404;
- invalid JSON;
- missing identity;
- incomplete snapshot;
- duplicate Provider records;
- partial paginated response;
- fake response after stale claim expiry.

No real Provider API request is allowed in planning or implementation test evidence.

### E. Regression tests

- Transfer Phase 1 rules unchanged;
- Squad Phase 2 remains disabled;
- existing Injury behavior remains correct;
- lineup finalization remains correct;
- events remain canonical;
- Player uniqueness remains intact;
- existing APIs remain backward compatible;
- current Alembic upgrade/downgrade works in isolation.

## 19. Risk Register

| Risk | Impact | Evidence | Mitigation | Blocking? |
|---|---|---|---|---|
| Installed DB migration revision unknown | High | source graph is verified, runtime DB not queried | isolated read-only/upgrade verification before migration | BLOCKED until baseline |
| Exact Provider quota unavailable | High | no quota data in source/design | per-operation ledgers and explicit decision before production defaults | READY WITH ASSUMPTIONS |
| Ambiguous commit not universally implemented | High | existing lineup handles unknown commit but no shared protocol | domain verifiers before retry | READY WITH ASSUMPTIONS |
| Injury permanent 4xx currently retried | Medium/High | source and audit verified | classification and exhausted state | READY |
| Final lineup lacks lease/fencing | High | model/repository verified | minimal migration and claim repository | READY |
| Redis event candidate loss | Medium | source Scheduler uses Redis | PostgreSQL fallback candidate query | READY |
| Profile refresh scope unknown | Medium | no caller/lifecycle found | mark separate optional phase | OUT OF SCOPE until approved |
| Existing historical records violate new constraints | High | live schema/data unverified | read-only inventory and conservative backfill | BLOCKED until baseline |
| Migration graph branch uncertainty | Medium | source graph has one head | runtime Alembic verification; no migration until proven | BLOCKED |
| Squad Auto Sync accidentally activated | Critical | feature currently false but historical closed status | tests, config guard, no scheduler/config edits | OUT OF SCOPE |
| Real Provider consumed in tests | Critical | planning only; no runtime test evidence | fake Provider guard and isolated environment | OUT OF SCOPE |
| Existing test failures | Medium | prior reports include full-suite failures | rerun only isolated suites required for phases | READY WITH ASSUMPTIONS |
| Append-only ledger volume | Medium | no production volume evidence | indexes/retention decision later | READY WITH ASSUMPTIONS |
| Worker rollout compatibility | High | Worker deployment model not verified | nullable fields and compatibility pre-release | READY WITH ASSUMPTIONS |

## 20. Blockers and Decisions Required

### BLOCKED

1. Live/isolated database migration baseline and installed Alembic revision.
2. Existing data compatibility for new constraints and backfill.
3. Production and test database separation evidence at implementation start.

### Decision required

1. Exact global and domain Provider quotas.
2. Whether Injury `INJURY_REFRESH_MAX_ATTEMPTS=20` means total attempts or retries.
3. Profile refresh lifecycle scope.
4. Alert thresholds.
5. Manual requeue budget reset policy.
6. Ledger retention period.
7. Final lineup lease duration and jitter approval.
8. Rollout/rolling Worker compatibility window.

### Out of scope

- Squad Auto Sync activation.
- Transfer Phase 1 redesign.
- real Provider calls.
- production migration/deployment.
- destructive historical repair.

## 21. Acceptance Criteria

Implementation is complete only when:

1. every durable domain state has an explicit next eligible/terminal/claimed behavior;
2. actual Provider HTTP attempts are append-only and auditable;
3. permanent 400/401/403 no longer retry indefinitely;
4. Injuries and lineups use claim-owner/token/lease fencing;
5. stale Workers cannot persist;
6. ambiguous commit outcomes are verified before retry;
7. Player/Membership/Transfer uniqueness remains intact;
8. Transfer Phase 1 evidence rules remain unchanged;
9. Squad Auto Sync remains disabled and inactive;
10. Redis loss does not lose PostgreSQL retry/evidence state;
11. Event candidates have PostgreSQL fallback;
12. operator actions cannot bypass identity/budget/integrity rules;
13. migration upgrade/downgrade is verified in isolated PostgreSQL;
14. fake-Provider tests cover all required failure classes;
15. no real Provider credit or production state was used.

## 22. Rollback Strategy

### Database

- migrate in backward-compatible stages;
- keep new columns nullable and constrained only after backfill;
- retain ledgers unless explicit destructive cleanup approval exists;
- isolate migration rehearsal and rollback;
- no production downgrade until application compatibility is proven.

### Application

- feature gates are allowed for shared contracts/ledgers only;
- domain state migration must be conservative;
- an old application can read newly added nullable fields;
- a new application can ignore old/NULL fields without inferring immediate retry.

### Scheduler/Worker

- no registration changes;
- no new polling loop;
- existing job intervals remain;
- no Squad job activation.

### Provider

- stop retries at the domain service;
- keep transport metadata without nested retries;
- preserve 429 rate-limit behavior;
- manual requeue requires approval/budget.

### Ledger

- if appending fails, domain execution should not claim success without a durable ledger policy decision;
- transaction ownership must prevent silent lost request accounting;
- no normal retry deletes ledger history.

## 23. Final Readiness Verdict

# READY WITH GAPS

The implementation plan is detailed enough for review and phased implementation planning.

It is not ready for an implementation command until:

1. migration baseline and installed schema are verified;
2. global Provider budget and quota are approved;
3. Injury attempt semantics are approved;
4. profile refresh scope is approved;
5. alert thresholds and ledger retention are approved.

No source, migration, database, Redis, Worker, Scheduler, Docker, or Provider state was changed during planning.
