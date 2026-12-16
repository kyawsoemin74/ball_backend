# Phase 3.2 — Player System Final Retry / Recovery Technical Design

**Design status:** Final technical design, not implementation
**Git baseline:** branch `old-working`, HEAD `4a4af0375b16775e2c605142800a439cb5a4afa8`
**Design verdict:** **READY WITH GAPS**

## 1. Executive Summary

The Fover Player System should use a **Hybrid Architecture**:

1. **Independent, domain-owned durable state** remains authoritative for Injury, final lineup, Squad claims, and Transfer Evidence.
2. A **shared classification and retry policy contract** makes behavior consistent across Provider calls without collapsing unrelated jobs into one generic state machine.
3. Append-only attempt and Provider-request ledgers provide audit and budget visibility, but are not retry queues.
4. The Scheduler discovers due work from each domain repository and dispatches it through existing Services/SyncServices.
5. Provider I/O occurs outside database transactions. Persistence remains transactional and uses PostgreSQL row/advisory locks plus claim tokens.

This is safer than a universal queue because the workflows have different completion semantics:

- Transfer evidence depends on two valid Team generations and must not be reset by generic retry logic.
- Injury refresh is fixture-based and already uses PostgreSQL claims.
- Final lineup is Match/finalization-based and has a five-attempt terminal lifecycle.
- Squad Auto Sync is closed and must remain disabled.
- Event reconciliation is snapshot replacement, not a retryable business workflow.

The design does not reactivate Squad Auto Sync, create a migration, run a Provider request, or implement code.

## 2. Phase 3.1 Audit Findings Summary

### 2.1 Verified existing behavior

- [`FootballAPIClient.request()`](../app/services/base/football_client.py#L145) retries exceptions and HTTP statuses with the generic loop and no delay; it has no durable retry state.
- [`request_with_metadata()`](../app/services/base/football_client.py#L184) provides status, malformed JSON, Retry-After, and limited 5xx/exception retry behavior.
- [`PlayerProvider.collect_team_squad()`](../app/providers/player_provider.py#L24) already calls metadata transport with `retries=0` and counts Provider attempts.
- [`InjurySyncService`](../app/services/injury_sync_service.py) owns a PostgreSQL PENDING claim for a two-minute lease, UUID claim token, failure count, and 30-minute/1-hour/2-hour/6-hour backoff.
- [`InjuryRepository.claim_sync_attempt()`](../app/repositories/injury_repository.py#L411) performs claim claimability and fencing through PostgreSQL upsert conditions.
- [`MatchLineupFinalization`](../app/models/match_lineup_finalization.py) provides REQUIRED/RUNNING/RETRYABLE/TERMINAL/SUCCESS plus an attempt count and failure category.
- [`FinalLineupFinalizationRepository.get_retry_candidates()`](../app/repositories/final_lineup_finalization_repository.py#L115) discovers due final-lineup work.
- [`TeamSquadSyncState`](../app/models/team_squad_sync_state.py) provides PENDING/CLAIMED/RUNNING/COMMITTING/RETRY_WAIT/FAILED/EXHAUSTED/SUCCESS, lease owner, lease, claim token, retry count, and retry deadline.
- [`SquadAutoSyncService`](../app/services/squad_auto_sync_service.py) has stale-lease recovery and five-retry budgeting, but Squad Auto Sync is disabled and its job remains closed.
- [`PlayerTeamTransferEvidence`](../app/models/player_team_transfer_evidence.py) implements PENDING/CONFIRMED/CANCELLED/REJECTED evidence and lazy seven-day expiry.
- [`PlayerTeamMembershipService.record_complete_squad()`](../app/services/player_team_membership_service.py#L491) performs membership reconciliation and Player advisory locking in the complete-Squad transaction.
- [`resource_lock.py`](../app/services/resource_lock.py) defines PostgreSQL transaction-scoped advisory locks. Lock release is tied to transaction completion, not the advisory handle.
- [`worker.py`](../worker.py#L16) starts metrics, health checks, and the APScheduler. It does not persist APScheduler state.

### 2.2 Core phase 3.1 gaps

1. Injury has no lifetime attempt cap, EXHAUSTED state, or permanent 400/401/403 classification.
2. Final lineup has no explicit next-eligible retry timestamp or claim owner/token.
3. Missing lineup identity records contain `retry_eligible`, but no scheduled identity retry work consumes that field.
4. Event candidates depend on Redis active-Match keys.
5. Direct/manual Squad sync does not share the closed Auto Sync retry state machine.
6. No Player profile-refresh lifecycle exists.
7. No unified attempt history or Provider request accounting ledger exists.
8. Ambiguous commit outcome is not verified by a common idempotency protocol.
9. Historical runtime evidence is incomplete and some Injury and Docker scenarios remain unverified.

## 3. Existing Architecture and Recovery Inventory

| Module | Existing durable state | Current recovery owner | Idempotency | Missing capability |
|---|---|---|---|---|
| Player identity | Player unique `(provider, provider_id)`; lineup/missing and injury diagnostic records | Domain service/reconciliation; no Scheduler candidate for every diagnostic | Exact canonical upsert | Durable retry record for unresolved identities |
| Player Master/profile | `players` row; no profile freshness/attempt state | Manual Provider/Sync caller | `(provider, provider_id)` upsert | Profile refresh lifecycle; profile refresh ledger |
| Membership | Unique current membership and unique Team/Player generation-related structure | Complete-Squad reconciliation | One current membership per Provider/Player | Explicit replay key across opposing Team snapshots |
| Transfer evidence | PENDING/CONFIRMED/CANCELLED/REJECTED; seven-day expiry | Later valid complete-Squad reconciliation | Partial PENDING/CONFIRMED unique indexes | No generic retry needed; attempt visibility only |
| Squad direct sync | `team_squad_sync_state` latest attempt fields | Manual API + complete-Squad service | Snapshot/Persistence transaction | Manual state must not emulate closed Auto Sync |
| Squad Auto Sync | Claim/retry/lease state | Closed domain service/Scheduler job | Claim token/generation/fencing | Remains disabled; no changes in this design |
| Final lineup | REQUIRED/RUNNING/RETRYABLE/TERMINAL/SUCCESS | Fixture finalization/Scheduler | Match primary key; replacement transaction | Claim, next eligibility, retry count, Provider budget |
| Injury | PENDING/SUCCESS/SUCCESS_EMPTY/FAILED/UNSUPPORTED/IDENTITY_ERROR | Injury repository/Scheduler | Fixture/claim token; exact observation fingerprint | Lifetime attempt cap, permanent/Exhausted states, claim owner |
| Events | Match event rows and Redis active-Match candidates | Event service/Scheduler | Replace Match events transactionally | PostgreSQL candidate reconstruction/recovery |
| Provider | Metadata/legacy HTTP methods | Provider client | Provider-specific request metadata | No shared nested retry and budget boundary |
| Worker/Scheduler | PostgreSQL domain state | APScheduler and domain services | Advisory/row locks and claim tokens | Durable Scheduler job state not required for all domains |

## 4. Architectural Alternatives Comparison

| Criterion | A. Universal Player Retry Queue | B. Independent domain states | C. Hybrid, recommended |
|---|---|---|---|
| Existing architecture fit | Low | High | High |
| Data integrity | Moderate; generic transitions may conflict with business lifecycle | High | High |
| Transaction boundaries | Complex | Natural | Natural |
| Idempotency | Central queue but domain-specific write semantics still required | Existing models retain semantics | Shared ledger plus domain keys |
| Concurrency | Queue claim can add duplicate ownership | Existing claims/advisory locks already work | Reuse proven mechanisms |
| Crash recovery | Strong only if queue is complete | Strong only in domains already implemented | Adds recovery only where missing |
| Migration risk | High | Low to moderate | Moderate and incremental |
| Provider budget | Centralized | Harder to unify | Shared request ledger; domain budgets |
| Maintainability | Generic layer is easy but domain exceptions accumulate | Higher duplication | Clear contracts, fewer abstractions |

### Rejected alternative A

A universal queue would duplicate the existing Injury, lineup finalization, Squad, Transfer, and Match state machines. It would create a second owner for eligibility and add a high-risk migration while providing little benefit to snapshot or evidence workflows.

### Rejected alternative B

Purely independent states would leave 400/401/403 classification, backoff, Provider request counting, logs, and manual recovery inconsistent. It would also leave duplicate retry code in the Provider client and Scheduler.

### Selected alternative C

Alternative C defines a shared contract and infrastructure primitives, while preserving domain lifecycle ownership. This design is preferred because it:

- avoids duplicating business state;
- preserves the existing `Provider -> Service -> SyncService -> Repository -> Database` direction;
- reuses PostgreSQL claims/advisory locks;
- can add recovery to lineup/Injury/identity safely;
- keeps Transfer evidence and Squad behavior isolated;
- provides a single Provider budget and operator view.

## 5. Selected Final Architecture

### 5.1 Architecture diagram

```text
Scheduler
  |
  | discover due work using domain repository
  v
Domain SyncService
  | 1. validate identity and business eligibility
  | 2. acquire PostgreSQL claim/row/advisory lock
  | 3. write durable execution state
  | 4. exit transaction before Provider I/O
  v
Shared Provider Execution Contract
  | - retries=0 at the Provider HTTP primitive
  | - classify timeout / HTTP / payload / identity errors
  | - count every actual HTTP attempt
  | - honor 429 Retry-After
  v
Provider

Provider result
  v
Domain SyncService
  | 5. revalidate claim/lease/token
  | 6. Provider I/O outside database transaction
  | 7. persist domain data + retry/terminal state in one transaction
  | 8. append attempt/provider ledger rows
  v
PostgreSQL
  - domain state tables
  - Player/Membership/Match data
  - append-only attempt ledger
  - append-only Provider request ledger

Redis
  - optional cache and event/notification hints only
  - never authoritative retry state
```

### 5.2 Shared infrastructure

The shared infrastructure is limited to:

- `FailureClassification` result;
- backoff and Retry-After calculation;
- attempt ledger append;
- Provider request budget check and recording;
- claim validation helpers;
- structured log/metric conventions.

The shared infrastructure must not decide whether:

- a membership closes;
- Transfer evidence becomes PENDING or CONFIRMED;
- a final lineup is terminal;
- an Injury snapshot is valid;
- a Provider identity is authoritative.

Those decisions remain in domain Services/Repositories.

## 6. Failure Classification Matrix

The Provider primitive returns raw metadata. The domain SyncService, not a generic Scheduler callback, owns the final class.

| Failure | Exact classification | Retryable | Retry owner | Delay | Max | Terminal/manual | Data preservation |
|---|---|---:|---|---|---|---|---|
| Connection timeout | `TEMPORARY_PROVIDER_TIMEOUT` | Yes | Domain service | Shared backoff | Per operation | EXHAUSTED after budget; manual requeue | Preserve prior snapshot |
| Read timeout | `TEMPORARY_PROVIDER_TIMEOUT` | Yes | Domain service | Shared backoff | Per operation | EXHAUSTED after budget | Preserve prior snapshot |
| Network interruption | `TEMPORARY_PROVIDER_NETWORK` | Yes | Domain service | Shared backoff | Per operation | EXHAUSTED after budget | Preserve prior snapshot |
| HTTP 429 | `TEMPORARY_PROVIDER_RATE_LIMIT` | Yes, unless budget exhausted | Domain service | Retry-After, otherwise backoff | Per operation; Provider budget | RETRY_WAIT/EXHAUSTED; manual requeue after correction | Preserve prior snapshot |
| HTTP 500/502/503/504 | `TEMPORARY_PROVIDER_5XX` | Yes | Domain service | Shared backoff | Per operation | EXHAUSTED | Preserve prior snapshot |
| HTTP 400 | `PERMANENT_INVALID_REQUEST` by default | No | Domain service | None | 0 future retries | FAILED; manual requeue after request/config correction | Preserve prior snapshot |
| HTTP 401/403 | `PERMANENT_AUTHORIZATION` | No | Domain service | None | 0 future retries | FAILED/await configuration; manual requeue after credential correction | Preserve prior snapshot |
| HTTP 404 | `CONDITIONAL_NOT_FOUND` | Conditional | Domain service | Domain-specific | Domain-specific | Retry only if resource identity or eligibility is known unstable; otherwise FAILED | Preserve prior snapshot |
| Invalid JSON | `INVALID_PROVIDER_RESPONSE` | Yes for one policy cycle, not transiently indefinite | Domain service | Backoff | Per operation | EXHAUSTED | Reject payload atomically |
| Malformed response | `INVALID_PROVIDER_RESPONSE` | Yes, limited | Domain service | Backoff | Per operation | EXHAUSTED | Reject payload atomically |
| Missing required identity | `IDENTITY_ERROR` | Conditional | Identity/domain service | Existing finalization backoff or later evidence | Per operation | TERMINAL/FAILED depending on workflow | Preserve valid Master data |
| Invalid Player ID | `IDENTITY_ERROR` | No for non-numeric/invalid value | Domain service | None | 0 | FAILED/TERMINAL | Reject row |
| Team/fixture mismatch | `IDENTITY_CONFLICT` | No | Domain service | None | 0 | FAILED/TERMINAL | Preserve business snapshot |
| Ambiguous identity | `IDENTITY_CONFLICT` | No unless data source is repaired | Identity/domain service | Manual correction | 0 automatic | TERMINAL/FAILED | No automatic write |
| Duplicate Provider records | `PROVIDER_DUPLICATE_RECORD` | No | Domain service | None | 0 | FAILED/TERMINAL | Reject duplicate snapshot |
| Incomplete snapshot | `INCOMPLETE_SNAPSHOT` | Conditional, with explicit verification state | Domain sync | Backoff | Per operation | EXHAUSTED | Preserve prior valid snapshot |
| PostgreSQL connection failure | `DATABASE_TRANSIENT` | Yes, only after transaction rollback | SyncService | Short bounded backoff | Per operation | EXHAUSTED | No partial write |
| Deadlock/serialization | `DATABASE_TRANSIENT_CONFLICT` | Yes | SyncService | Short exponential backoff | Per operation | EXHAUSTED | Retry entire transaction |
| Constraint/integrity conflict | `DATABASE_INTEGRITY_CONFLICT` | No by default | Domain service | None | 0 | FAILED/IDENTITY_CONFLICT | Preserve prior state |
| Flush failure | `DB_FLUSH_FAILURE` | Conditional | SyncService | Short backoff | Per operation | FAILED/EXHAUSTED | Roll back savepoint/transaction |
| Commit failure | `DB_COMMIT_AMBIGUOUS` or `DB_COMMIT_FAILED` | Conditional only after verification | SyncService | None until committed state is verified | 0 blind retries | FAILED/RETRY_WAIT after verification | No duplicate mutation |
| Worker crash | `WORKER_CRASH` | Yes through lease recovery | Worker/Repository | Existing lease expiry | Lease-based; no request | PENDING/RETRY_WAIT | Claim survives; snapshot never doubles |
| Stale worker | `STALE_CLAIM` | No automatic Provider persistence | Claim repository | Reclaimer delay | Lease | Stale result rejected | Preserve newer claim |
| Scheduler misfire | `SCHEDULER_DELAY` | Yes, no extra Provider attempt | Scheduler | Next eligible time | Domain limit | Remain due | State is durable |

## 7. Retry Policy

### 7.1 Shared contract

Every retryable operation must use the same result shape:

```text
FailureClass
Retryable
ErrorCode
ErrorReason
HTTPStatus
RetryAfter
ProviderAttemptCount
AttemptCount
NextEligibleAt
TerminalReason
ClaimOwner
ClaimToken
```

The Provider primitive must be transport-only. It must not apply nested retries to Player operations.

The domain SyncService is responsible for classification and persistence. The Provider client only returns metadata and transport diagnostics.

### 7.2 Backoff

Use:

- **Base:** existing domain default where already defined.
- **Maximum:** existing domain maximum where already defined.
- **Jitter:** proposed optional ±10% for large batches. This is a design proposal, not existing behavior.
- **Retry-After:** use for HTTP 429 and Provider-declared retry timing. The calculated deadline is `max(backoff, provider_retry_after)`.

Proposed defaults:

| Domain | Attempt count | Existing evidence-based default |
|---|---:|---|
| Injury | Maximum 20 Provider attempts per record | Reuse `INJURY_REFRESH_MAX_ATTEMPTS=20` as an actual lifetime attempt budget, not a batch selection limit |
| Final lineup | Maximum 5 attempts | Existing `FINAL_LINEUP_MAX_ATTEMPTS = 5` |
| Squad Auto Sync | Maximum 5 retries | Existing closed implementation, unchanged |
| Transfer evidence | No independent attempt budget | Retry by replaying later valid complete snapshots |
| Identity diagnostic | Maximum 5 attempts per required lineage | Align with lineup attempt budget unless a future operation requires a different contract |
| Event reconciliation | Match refresh cooldown | Existing 600-second interval; no Player-wide queue |

The Injury 30m/1h/2h/6h schedule should remain the starting policy. It can be configuration-controlled:

- `PLAYER_INJURY_RETRY_DELAYS`
- `PLAYER_INJURY_MAX_ATTEMPTS`

Squad settings remain unchanged and inactive.

### 7.3 Permanent failure handling

Permanent failures must transition immediately to:

- `FAILED` for a record-level operation;
- `TERMINAL` for a Match/finalization operation;
- no next-eligible timestamp;
- no automatic retry unless configuration or identity is corrected.

Manual requeue is explicitly not automatic. It requires successful validation and a new attempt budget/Provider budget allowance.

### 7.4 Provider request budget

One domain operation can make many HTTP requests. The budget must count:

- each HTTP call;
- retries and 429 responses;
- paginated Squad requests;
- malformed/invalid responses;
- a Provider call that times out;
- a request whose response arrives after the lease expires.

The existing Squad operational daily capacity is 50 and must remain unused because Phase 2 is closed.

The design requires future configuration of scope:

- per-domain attempt budget;
- per-record Provider request budget;
- global Provider budget window;
- concurrency limit;
- backoff quota.

Exact global request numbers are a **REQUIRES USER DECISION** item. The existing configuration has no proven deployed global budget and must not be invented here.

## 8. Durable State and Lifecycle

### 8.1 Shared business/execution/provider distinction

The system must maintain three concepts:

1. **Business state** — Player, Membership, evidence, injury record, lineup result.
2. **Retry execution state** — PENDING/CLAIMED/RUNNING/RETRY_WAIT/FAILED/EXHAUSTED/SUCCESS.
3. **Provider request state** — append-only attempt count, HTTP status, retry budget, and actual HTTP call count.

The domain table owns business and execution state. Append-only ledgers own request history.

### 8.2 Injury lifecycle

Existing:

```text
ABSENT
  -> PENDING claim
  -> SUCCESS / SUCCESS_EMPTY
  -> due refresh -> PENDING

PENDING
  -> lease expired -> PENDING reclaim
  -> failure -> FAILED + next_eligible_at
  -> success -> SUCCESS
```

Proposed addition:

```text
FAILED
  -> permanent 400/401/403 -> FAILED (no next eligibility)
  -> retryable failure under attempt budget -> RETRY_WAIT
  -> attempt budget exhausted -> EXHAUSTED

RETRY_WAIT
  -> next eligible and NS Match -> PENDING
  -> manual requeue after correction -> PENDING

PENDING
  -> expired lease -> PENDING reclaim with new token/owner
```

An existing `FAILED` row with `next_eligible_at` is historical retryable work, not terminal. A `NULL` next eligibility must be interpreted as non-retryable or historical/manual work; it must never be automatically promoted to “immediately due.”

Required fields beyond the existing state:

- `retry_count`;
- `provider_request_count`;
- `failure_category`;
- `claim_owner`;
- `exhausted_at`;
- `last_successful_at`/existing success timestamp is retained.

### 8.3 Final lineup lifecycle

Existing state machine:

```text
REQUIRED
  -> RUNNING
  -> SUCCESS
  -> RETRYABLE
  -> RUNNING
  -> TERMINAL or SUCCESS
```

Proposed eligibility/claim additions:

```text
REQUIRED / RETRYABLE
  -> PENDING claim by Repository
  -> RUNNING
  -> SUCCESS
  -> RETRYABLE + next_eligible_at
  -> TERMINAL at attempt/provider budget
```

The `PENDING` state is optional for final lineup if REQUIRED/RETRYABLE plus the claim fields are sufficient. Domain state must remain clear: the `RUNNING` state means execution, not provider or DB state.

Required additions:

- `next_eligible_at`;
- `retry_count`;
- `provider_request_count`;
- `claim_owner`;
- `claim_token`;
- `lease_expires_at`.

`required_at` and `attempt_count` remain the domain timing fields.

### 8.4 Transfer evidence lifecycle

```text
No evidence
  -> PENDING
  -> CONFIRMED
  -> CANCELLED
  -> REJECTED

PENDING
  -> lazy expiry -> CANCELLED(STALE_EVIDENCE)
```

No generic retry state is added. PENDING evidence is preserved across Player job failures. A failed Squad transaction must roll back evidence changes; a later valid complete snapshot is the retry/recovery mechanism.

### 8.5 Squad state

No state transition changes are proposed.

The existing Squad state remains closed and disabled. The architecture may reuse the claim/repository pattern in future approved domains, but must not start or register the existing job.

### 8.6 Player profile state

No current refresh lifecycle is verified. If profile refresh is approved later, it should use a domain-owned profile refresh state keyed by exact Player identity and include:

- PENDING/CLAIMED/RUNNING/RETRY_WAIT/SUCCESS/FAILED/EXHAUSTED;
- source Provider player ID;
- claim/lease;
- attempt/provider counters;
- last successful completion;
- next eligibility;
- field ownership/freshness.

No profile table or migration is required for this design-only document.

### 8.7 Event reconciliation

Event recovery should remain Match-level:

```text
candidate selected
  -> validate Match status and Team identities
  -> transaction replace events
  -> update freshness
  -> no generic Player retry queue
```

Redis active-Match keys are hints. The domain repository must be able to reconstruct overdue candidates from PostgreSQL Match status/timestamp before the event cannot be recovered.

## 9. Worker Crash / Restart Recovery

### 9.1 Crash scenarios

| Crash point | Required behavior | State and persistence |
|---|---|---|
| Before Provider request | Lease expires and work becomes eligible | No Provider or domain mutation |
| During Provider request | Original lease expires; response may be lost | Append attempt after response only; no success claim |
| After response, before persistence | Work returns to PENDING/RETRY_WAIT | New Worker reclaims; do not trust stale response |
| During transaction | PostgreSQL rollbacks uncommitted work | Claim lease expires or row lock ends |
| After commit, before reporting SUCCESS | Commit verification detects data and claim state | Report recovery, append ledger only if missing |
| Restart with expired claim | Repository atomically changes lease owner/token | No manual database state rewrite |
| Two Workers race | One claim wins atomically | Other Worker receives stale/claim conflict |
| Stale Worker continues | Lease/token/generation validation rejects persistence | Stale Worker cannot overwrite newer data |
| Scheduler delayed/misfired | Next eligibility remains durable | Next run discovers due work |

### 9.2 Lease rules

A lease is a liveness hint, not write authorization.

Every persistence operation must verify:

- `claim_owner == worker_identity`;
- `claim_token == execution_token`;
- `lease_expires_at >= now`;
- `generation == expected_generation` where generation exists;
- business record is still eligible;
- no newer terminal/success state exists.

The existing Injury service currently fences claim token and fixture state. The existing Squad implementation provides a stronger owner/token/generation pattern. These patterns should be extended or reused only within their domains.

### 9.3 Atomic claim

The claim repository must perform claim/reclaim in one SQL statement or transaction. It must use:

- row-level `FOR UPDATE SKIP LOCKED` for batch records;
- an atomic `UPDATE ... WHERE eligible` for claim owner/token changes;
- transaction-scoped PostgreSQL advisory locks for domain operations that already use them;
- no Redis claim for authoritative state.

Candidate discovery and claim must be two statements inside a transaction: discovery can provide hints, but only the claim update is authoritative.

## 10. Concurrency and Fencing

The following fencing dimensions are required:

| Workflow | Identity | Fencing |
|---|---|---|
| Injury | Local Match + exact Provider fixture | Claim token and Provider fixture equality |
| Final lineup | Local Match | Match lock; proposed claim owner/token/lease |
| Lineup Match event | Local Match | Lineup/advisory lock |
| Squad snapshot | Local Team + Provider Team ID | Closed existing owner/token/generation pattern |
| Transfer evidence | Exact Provider/Player | Partial PENDING/CONFIRMED uniqueness and Player lock |
| Membership | Provider/Player | Partial unique current membership; Team/Player locks |
| Profile refresh | Provider/Player | Proposed exact-identity claim |

A stale Worker must not update domain state by plain Provider fixture/Player/Team identity alone. It must prove the current execution claim.

Historical records:

- valid terminal records must not be reclassified as PENDING;
- stale claim fields must be recoverable with a new token;
- NULL `next_eligible_at` without explicit terminal state must be evaluated by migration-safe repository logic, not assumed eligible;
- historical rows without claim owner/token must not bypass identity validation.

## 11. Transaction and Data Integrity

### 11.1 Ownership

| Phase | Owner |
|---|---|
| Validation | Domain Service |
| Claim | Repository inside Worker transaction |
| Provider I/O | SyncService outside DB transaction |
| Domain write | Repository/SyncService transaction |
| Commit | Caller/SyncService top-level transaction |
| Rollback | Caller/SyncService on exception |
| Recovery | Repository claim discovery plus Worker |
| Cache invalidation | Caller after commit, never a commit substitute |

The current database session does not commit automatically ([`app/db/__init__.py`](../app/db/__init__.py#L84)); the API/Worker/Scheduler path owns commit.

### 11.2 Provider I/O outside transactions

Claim state may be committed before Provider I/O. The Provider call must not hold a database transaction open. This avoids lease conflicts and connection/lock exhaustion.

The Provider result must be revalidated against:

- claim token;
- lease;
- exact Team/Fixture/Match/Player identity;
- current business generation.

### 11.3 Idempotent writes

Player upsert:

- target `(provider, provider_id)`;
- preserve canonical identity;
- never insert by name only;
- reject ambiguous provider IDs;
- use conflict constraint rather than application-only uniqueness.

Membership:

- one current Membership per Provider/Player;
- no duplicate `(provider, player_id, team_id, valid_from)` row;
- close a current membership only after evidence rules permit it;
- retain historical Membership and omission generation.

Transfer evidence:

- PENDING evidence survives retry and worker restart;
- newer complete Team A snapshot can cancel PENDING;
- omission closure remains withheld while valid PENDING exists;
- a 7-day expiry is lazy and evaluated during complete-Squad reconciliation;
- generic retry must not change any approved Phase 1 rule.

Lineups/events:

- replay can overwrite lineups/events through whole-snapshot replacement only after validation;
- event Team IDs must resolve through Team Master;
- Provider IDs must not be written as local IDs.

### 11.4 Ambiguous commit

If `COMMIT` raises without a definitive result:

1. do not repeat the Provider request;
2. do not run the write blindly;
3. open a verification transaction;
4. verify:
   - success generation;
   - canonical Player/Membership state;
   - claim token/current result;
   - evidence state;
5. If exact write is committed, mark success and append the attempt only if missing.
6. If exact write is absent, the work may be retried without resetting newer data.
7. If state is mixed or identity conflicts are present, mark `FAILED/NEEDS_MANUAL_REVIEW` and stop automatic retry.

Provider I/O is not repeated until verification proves that the original domain write did not commit or the domain explicitly chooses to resync.

### 11.5 Flush and commit failures

- `flush()` failure: roll back savepoint/transaction and classify database failure.
- constraint conflict: classify as integrity/identity conflict, not a transient network retry.
- deadlock/serialization: bounded retry of transaction from a fresh claim.
- commit ambiguity: verification as above.

## 12. Provider API Credit Protection

### 12.1 Budget hierarchy

Use three scopes:

1. **Per-operation request budget**: Provider calls for one domain execution.
2. **Per-record attempt budget**: retries for one Team/Match/Player.
3. **Global Provider window**: configurable rolling or daily capacity.

The existing Squad 50/day capacity must not be reused as a general Player capacity. It is a closed Phase 2 setting.

### 12.2 Ledger

An append-only Provider request ledger should record:

- operation type;
- operation key;
- attempt ID;
- worker identity;
- HTTP method/path;
- Provider endpoint parameters hash;
- HTTP status;
- response timing;
- retry-after;
- success/failure;
- timestamp.

The existing Provider metrics are runtime counters. They are not a durable budget ledger.

### 12.3 Backpressure and concurrency

- scheduler batch limit is configurable and discovery-driven;
- claims prevent duplicate work;
- 429/HTTP 503 moves the record to retry wait;
- Retry-After may extend the existing backoff;
- batch sizing must be quota-aware;
- retries have lower priority than first attempts;
- no automatic new polling loop is proposed.

### 12.4 429 behavior

HTTP 429:

1. count the actual request;
2. extract `Retry-After`;
3. set next eligibility to `max(backoff, retry_after)`;
4. stop the current batch item;
5. do not immediately launch a replacement Provider call;
6. increment global 429 metrics;
7. alert if repeated records enter 429 state.

## 13. Domain Recovery Ownership Matrix

| Domain | Error classification | Retry state owner | Candidate discovery | Persistence owner | Manual recovery |
|---|---|---|---|---|---|
| Player identity | Identity service | Missing identity/finalization/Injury record | Domain repository/Scheduler | Identity repository + SyncService | Requeue specific Match or identity |
| Player Master | SyncService/Repository | Profile state if introduced | Profile repository | Player repository | Re-fetch exact Provider identity |
| Membership | Membership service | Complete-Squad replay; optional attempt ledger | Team complete snapshot | Membership repository | Reconcile exact complete Team snapshot |
| Transfer evidence | Membership service | Evidence domain state | Complete-Squad reconciliation | Evidence/Membership repository | No generic retry; operator can inspect/cancel by approved API |
| Squad direct sync | Player sync service | Latest attempt state | Manual API only | Player sync repository | Manual repeat |
| Squad Auto Sync | Closed service | Closed state table | Closed scheduler job | Closed repository/service | Must remain disabled |
| Final lineup | Lineup/Fixture service | Finalization table | Repository candidate query | Fixture/lineup service | Requeue Match if not terminal |
| Injury | Injury sync/service | Injury sync-state table | Due Match repository | Injury repository | Requeue due/failed Match |
| Events | Event sync service | Match/event freshness | PostgreSQL/active-Match candidates | Event repository | Re-sync Match events |
| Provider | Provider/transport client | None | Domain repository | Domain service | Correct credential/configuration, then requeue |

Scheduler responsibilities stop at discovery and dispatch. It must not:

- classify domain failures;
- mutate Player/Membership evidence;
- call the Provider directly;
- decide phase-1 Transfer semantics;
- clear business state.

## 14. Worker Crash / Restart Concrete Recovery

Example, Injury:

```text
T0   Worker A claims Match 42, token A, lease T0+2m
T1   Provider request starts
Crash Worker A
T2   Claim remains PENDING with token A and lease T0+2m
T3   Scheduler discovers expired PENDING claim
T4   Worker B claims Match 42, token B
T5   Stale persistence using token A is rejected
T6   Worker B persists and transitions SUCCESS or FAILED
```

Example, commit ambiguity:

```text
T0 Provider response received
T1 Transaction starts
T2 COMMIT returns ambiguous error
T3 No blind Provider retry
T4 Verification reads exact generation and claim
T5 committed -> mark success
T6 absent -> requeue using valid claim
T7 mixed -> FAILED_NEEDS_REVIEW
```

Example, stale Squad snapshot:

```text
generation=20 claimed
  Worker loses lease
  Worker B claims generation=20 with new token
  Worker A writes token-old generation=20
  Repository rejects token owner/generation
  No membership or evidence state is overwritten
```

## 15. Manual Recovery Design

Future implementation may add read-only and action APIs, but no API is created in this design.

### 15.1 Required listings

- retry-pending work;
- failed work;
- exhausted work;
- expired/stale claims;
- active claim owner/token metadata;
- last successful completion;
- next eligible retry;
- Provider request and attempt counts.

### 15.2 Required details

- exact operation ID and domain;
- failure classification and HTTP status;
- last error and provider diagnostic;
- attempt history;
- owner/token/lease expiry;
- successful generation where applicable;
- current business state;
- provider budget remaining.

### 15.3 Actions

Allowed:

- retry one exact eligible record;
- retry after credential/configuration correction;
- cancel an invalid PENDING operation;
- refresh a stale Redis candidate from PostgreSQL;
- mark a mixed commit state for review.

Forbidden:

- clearing claim token and lease without repository fencing;
- bypassing PENDING Transfer evidence;
- forcing a Player name to canonical identity;
- repeating Provider work after ambiguous commit;
- reactivating Squad Auto Sync;
- bypassing identity/Player/Team validation;
- bypassing Provider budget.

Manual actions must be audited with operator identity, timestamp, reason, old state, new state, and resulting claim token.

## 16. Monitoring and Alerting

### 16.1 Metrics

Required domain metrics:

- due backlog;
- retry-pending count;
- running count;
- failed count;
- exhausted count;
- stale/expired lease count;
- claim conflict count;
- Provider 429 count;
- Provider 5xx count;
- permanent 4xx count;
- actual Provider request count;
- Provider budget remaining;
- retry success rate;
- recovery latency;
- last successful execution age;
- commit ambiguity count;
- stale-write rejection count;
- manual recovery count.

### 16.2 Structured logs

Logs must include:

- `operation_type`;
- exact domain key;
- `worker_identity`;
- `claim_token` or token fingerprint;
- `attempt_number`;
- `provider_request_count`;
- failure category/error code;
- next eligibility;
- transaction result.

Raw API keys and Provider secrets must never be logged.

### 16.3 Alerts

Alert only on actionable thresholds:

- no successful Injury refresh by policy freshness;
- final lineup retryable/terminal backlog;
- stale leases for longer than configured recovery limit;
- repeated 429/5xx;
- Provider budget below a defined threshold;
- commit ambiguity;
- terminal identity conflicts;
- Scheduler/Worker health failure.

An exact threshold is a **REQUIRES USER DECISION** value. It must be based on Provider quotas and operational response targets.

## 17. Test and Verification Matrix

### 17.1 Unit tests

- failure classification 400/401/403/404/429/5xx;
- malformed JSON;
- Retry-After parsing;
- exponential backoff and jitter boundaries;
- attempt/provider budget calculations;
- legal state transitions;
- invalid transition rejection;
- claim token owner validation;
- manual requeue authorization;
- Transfer evidence remains unchanged by retry;
- Squad remains disabled.

### 17.2 PostgreSQL integration tests

- atomic claim and expired claim;
- concurrent claims;
- stale token rejection;
- `FOR UPDATE SKIP LOCKED`;
- claim owner mismatch;
- transaction rollback;
- commit ambiguity verification;
- duplicate Player prevention;
- duplicate Membership prevention;
- PENDING evidence partial uniqueness;
- seven-day lazy expiry;
- lineage generation older/duplicate replay.

### 17.3 Worker runtime tests

- crash before Provider I/O;
- crash during Provider I/O;
- crash after response before persistence;
- crash during transaction;
- crash after commit before success reporting;
- restart and lease recovery;
- two Workers claim the same record;
- stale Worker cannot persist;
- scheduler delay/misfire.

### 17.4 Provider failure tests

- timeout;
- 429 with date/numeric Retry-After;
- 500/502/503/504;
- 400/401/403/404;
- malformed JSON;
- incomplete snapshot;
- duplicate Provider rows;
- identity mismatch;
- partial page failure.

### 17.5 Domain regressions

- Transfer PENDING behavior unchanged;
- two distinct Team A generations;
- cancellation on newer Team A snapshot;
- omission withheld by PENDING;
- lazy 7-day expiry;
- existing final lineup five-attempt behavior;
- Injury existing due/claim/lease behavior;
- Event canonical Team identity;
- no duplicate event relationships;
- Squad Auto Sync remains disabled and Provider not called.

No test has to claim PASS until executed in its documented environment.

## 18. Migration and Backward Compatibility

### 18.1 No universal queue migration

No generic universal queue table is proposed.

### 18.2 Proposed domain-compatible extensions

Future implementation must evaluate minimal migrations:

1. **Injury sync state**
   - `retry_count`;
   - `provider_request_count`;
   - `failure_category`;
   - `claim_owner`;
   - `exhausted_at`;
   - EXHAUSTED/possibly FAILED permanent-state constraints.
2. **Final lineup finalization**
   - `next_eligible_at`;
   - `retry_count`;
   - `provider_request_count`;
   - `claim_owner`;
   - `claim_token`;
   - `lease_expires_at`.
3. **Shared append-only attempt ledger**
   - operation type/key;
   - attempt number;
   - failure category;
   - HTTP status;
   - Provider request count;
   - next eligibility;
   - timestamps and worker identity.
4. **Shared append-only Provider request ledger**
   - operation/attempt key;
   - HTTP status;
   - endpoint;
   - request timestamp;
   - retry-after;
   - success/failure.
5. **Profile refresh state**
   - only if a profile refresh workflow is approved.
6. **No Squad migration**
   - existing `team_squad_sync_state` remains the Phase 2 pattern only.

### 18.3 Migration ordering

Future migrations must:

1. add nullable columns first;
2. backfill historical values conservatively;
3. add indexes;
4. add constraints only after data validation;
5. keep historical `FAILED` rows non-eligible unless explicitly classified;
6. preserve existing finalization and Injury statuses;
7. not add claim owner/token without a migration-safe default/NULL handling;
8. leave existing Alembic heads mergeable.

The Alembic migration graph already includes separate branches for transfer evidence, Squad state, Injury claims, lineup finalization, odds, and H2H work. A future migration must merge or extend the appropriate head, not assume a linear graph.

### 18.4 Historical data treatment

- `FAILED` with next eligibility becomes retryable only if evidence proves domain eligibility.
- `FAILED` with NULL next eligibility remains manual/terminal and is not promoted blindly.
- existing finalization `RETRYABLE` with attempt count is eligible until MAX_ATTEMPTS.
- existing finalization `TERMINAL` stays terminal.
- existing lineup `SUCCESS` stays success.
- missing identity rows remain diagnostics, not independently retried unless candidate discovery is added.
- historical Transfer evidence keeps its approved state semantics.

## 19. Scalability

The design scales from individual jobs to dynamic backlog by:

- `FOR UPDATE SKIP LOCKED`/atomic claim;
- configurable batch and concurrency limits;
- repository indexes on eligibility/next times/status;
- domain-specific candidate discovery;
- request-budget-aware scheduling;
- no fixed population assumptions;
- retry success priority over repeated low-value retries;
- append-only ledger partitioning only if future volume proves it necessary.

Proposed candidate indexes:

- Injury: status, next eligibility, Match status;
- final lineup: status/required-at/Match status;
- profile: Provider identity/status/next eligibility;
- Squad closed: existing state indexes remain.
- attempt ledger: operation type/key/attempt/timestamp;
- Provider ledger: operation/attempt/status/timestamp.

As volume grows, batch size must derive from:

- eligible record count;
- remaining Provider quota;
- Worker concurrency;
- lease duration;
- 429/retry wait proportion;
- p95 Provider latency.

Redis remains optional. It must not become the source of truth for due work.

## 20. Risks and Trade-offs

| Risk | Assessment | Mitigation |
|---|---|---|
| More domain migrations than a single queue | Moderate complexity but lower lifecycle risk | Add only required fields/ledgers |
| Injury terminal classification change | Avoids repeated permanent failures | Explicit 400/401/403 policy and manual requeue |
| Lease overhead | Short lease can reclaim too aggressively | Lease exceeds p95 Provider+verification latency |
| Append-only ledger growth | Storage growth | Retention policy and indexed time partitions if future volume requires |
| Provider budget unknown | Cannot set exact global quota now | Requires user decision |
| Redis candidate loss | Event gaps | PostgreSQL candidate reconstruction |
| Ambiguous commit complexity | Highest write-safety risk | Verification before retry, no blind Provider repeat |
| Manual requeue abuse | May consume budget/cause duplicates | Authorization, budget, identity, fencing, audit |
| Migration data ambiguity | Historical retry rows may have unknown semantics | Conservative classification and manual review |

## 21. Explicitly Excluded Scope

- Squad Auto Sync activation or scheduler registration change.
- Any Squad Provider call or configuration change.
- Any application source, model, repository, API, or Scheduler implementation.
- Alembic migration creation or execution.
- PostgreSQL/Redis data or schema mutation.
- Worker/Scheduler/Docker start, stop, restart, or reconfiguration.
- Provider API call or API credit consumption.
- Transfer evidence semantic redesign.
- Mutation tests or production runtime verification.
- Implementation Plan creation.

## 22. Final Design Decision

**Selected architecture: Hybrid domain-owned state with a shared classification/retry contract and append-only ledgers.**

This is the safest decision for Fover because:

- domain lifecycle remains owned by its existing table/service;
- the universal queue was not demonstrated to be necessary;
- existing Injury, lineup, Squad, and Transfer semantics remain separate;
- claims and fencing remain in PostgreSQL;
- Provider request and attempt visibility can be standardized;
- the design minimizes migration scope and avoids reopening closed work.

## 23. Evidence Gaps and Unverified Assumptions

### 23.1 Evidence gaps

1. Live PostgreSQL schema/data were not inspected in this design task.
2. The installed Alembic head is not proven from runtime database evidence.
3. Injury claim concurrency and stale-token behavior remain incompletely verified in some historical reports.
4. Lineup absent-Worker production runtime is documented historically, not reverified now.
5. Event Redis reconstruction from PostgreSQL was not executed.
6. Exact deployed Provider quotas and 429 windows are unknown.
7. Ambiguous commit behavior is a proposed protocol, not existing implementation.
8. Historical 44/68/10 test counts are prior evidence, not new execution.

### 23.2 Requires user decision

- exact global Provider request quota/window;
- alert thresholds;
- whether to expose profile refresh in the Phase 3 implementation;
- whether manual exhausted retry should reset attempt/provider budgets;
- whether cancelled PENDING evidence can be manually re-inspected;
- exact retention period for attempt/Provider ledger history.

## 24. Future Implementation Plan Requirements

A separate implementation plan must include:

1. schema/migration strategy and rollback;
2. current and migration-safe state treatment;
3. shared classification and backoff contracts;
4. domain-by-domain implementation slices;
5. no Squad Auto Sync activation;
6. append-only ledger implementation and retention;
7. claim/lease/fencing updates;
8. Provider I/O transaction boundaries;
9. ambiguous commit verification;
10. manual API design only after authorization approval;
11. unit/PostgreSQL/concurrency/Docker test plan;
12. no production or real Provider execution in implementation validation.

**Final status: READY WITH GAPS.** The architecture is decided and safe for future planning; exact Provider budgets, alert thresholds, profile refresh scope, and live database evidence remain unresolved.
