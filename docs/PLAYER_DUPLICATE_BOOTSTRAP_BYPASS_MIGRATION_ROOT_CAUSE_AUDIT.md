# Player Snapshot Identity Migration — Root Cause Audit

**Audit date:** 2026-12-14  
**Mode:** Read-only  
**Final verdict:** **ROOT CAUSE CONFIRMED**

## 1. Executive Summary

The snapshot identity migration persists the canonical digest and its format
version so `PlayerSyncService` can recognize the same complete Player set
across requests, transactions, and process restarts. The migration was not
first specified by the later Duplicate/Bootstrap plan: an earlier PT-L1
“Repeated Snapshots Create Artificial Team A Generations” plan explicitly
required these fields and a migration, and its implementation report says that
migration was created. A subsequent PT-L1 duplicate-membership plan says no
migration should be added if the PT-L1 migration already exists. The current
Duplicate/Bootstrap plan likewise says to continue persisting the digest “as
today.”

The committed `HEAD` lacks these changes, while the working tree contains the
modified model/service and untracked migration. That makes a previously
documented PT-L1 dependency look like a new migration in the current diff.
Available evidence supports a prior-phase origin, but Git has no commit history
for the migration files, so exact file authorship/timing is not independently
provable.

Durable digest storage is technically necessary for canonical duplicate
idempotency; generation numbers, membership/evidence rows, locks, and
uniqueness constraints cannot reliably substitute for the last accepted
snapshot identity. The current plan’s no-migration clause is best read as
prohibiting an additional migration for the Duplicate/Bootstrap reconciliation
fix, not removing the earlier snapshot-identity migration it assumes is
already present. The unresolved issue is that this prerequisite is not tracked
in the current Git refs and historical environment records are not a
deployment authority.

Accordingly, the prior Final Integration Audit’s attribution of the migration
to the current Duplicate/Bootstrap implementation is not supported by the
earlier PT-L1 plan and implementation report. The integration blocker remains:
the prerequisite is untracked and absent from a clean checkout.

The Player migration's `down_revision` is the current workspace's preceding
Alembic head, `20261211_match_event_team_fk`. The migration's DDL does not
depend on Match Event objects. The dependency is the result of keeping the
repository's migration history as one linear chain, not a missing merge or a
wrong revision identifier in the source graph. It does mean that a database at
`20261202_squad_auto_sync` will encounter the unrelated Match Event migration
before PT-L1. That sequencing must be accepted or redesigned through an
approved graph plan; changing `down_revision` alone would create multiple
heads.

The full current-worktree source graph has 78 revisions, no duplicate revision
IDs or missing parents, and one head: `20261213_pt_l1_snapshot`. Both new
migration files are untracked and absent from the Git refs inspected. The
isolated test database is currently verified at the PT-L1 revision. Production
status is **NOT VERIFIED** in this audit: historical reports record
`20261202`, `20261211`, and `20261213` at different audit points; the current
state was not queried.

No source or migration was modified; no Alembic upgrade/downgrade, test run,
Production connection, or database write was performed.

## 2. Audit Scope

Read-only review covered:

- The five requested PT-L1 documents and related migration/production reports.
- The complete source revision graph and the current Git baseline.
- `TeamSquadSyncState`, its repository, `PlayerSyncService` digest
  classification and persistence, and all repository-wide references to the
  new schema objects.
- The original Team Squad membership and Auto Sync migrations.
- Read-only metadata from the identified isolated test PostgreSQL container.

No Production connection was made. No migration was executed. Production
status is not inferred from source files or historical reports.

## 3. Documents Reviewed

All five requested documents were present:

1. [`PLAYER_DUPLICATE_BOOTSTRAP_BYPASS_DESIGN.md`](PLAYER_DUPLICATE_BOOTSTRAP_BYPASS_DESIGN.md)
2. [`PLAYER_DUPLICATE_BOOTSTRAP_BYPASS_IMPLEMENTATION_PLAN.md`](PLAYER_DUPLICATE_BOOTSTRAP_BYPASS_IMPLEMENTATION_PLAN.md)
3. [`PLAYER_DUPLICATE_BOOTSTRAP_BYPASS_CONCURRENCY_AUDIT.md`](PLAYER_DUPLICATE_BOOTSTRAP_BYPASS_CONCURRENCY_AUDIT.md)
4. [`PLAYER_DUPLICATE_BOOTSTRAP_BYPASS_FINAL_INTEGRATION_AUDIT.md`](PLAYER_DUPLICATE_BOOTSTRAP_BYPASS_FINAL_INTEGRATION_AUDIT.md)
5. [`PLAYER_TRANSFER_HANDLING_PT_L1_POST_IMPLEMENTATION_VERIFICATION_REPORT.md`](PLAYER_TRANSFER_HANDLING_PT_L1_POST_IMPLEMENTATION_VERIFICATION_REPORT.md)

Additional history evidence reviewed:

- [`PLAYER_TRANSFER_HANDLING_PT_L1_IMPLEMENTATION_REPORT.md`](PLAYER_TRANSFER_HANDLING_PT_L1_IMPLEMENTATION_REPORT.md)
- [`PLAYER_TRANSFER_HANDLING_PT_L1_FINAL_DEPLOYMENT_READINESS_AUDIT.md`](PLAYER_TRANSFER_HANDLING_PT_L1_FINAL_DEPLOYMENT_READINESS_AUDIT.md)
- [`PLAYER_TRANSFER_HANDLING_POST_IMPLEMENTATION_PRODUCTION_AUDIT.md`](PLAYER_TRANSFER_HANDLING_POST_IMPLEMENTATION_PRODUCTION_AUDIT.md)
- [`TEAM_MASTER_PRODUCTION_READINESS_AUDIT.md`](TEAM_MASTER_PRODUCTION_READINESS_AUDIT.md)
- [`MATCH_EVENTS_TEAM_ID_REPAIR_IMPLEMENTATION_REPORT.md`](MATCH_EVENTS_TEAM_ID_REPAIR_IMPLEMENTATION_REPORT.md)
- [`PLAYER_TRANSFER_HANDLING_PT_L1_ROOT_CAUSE_FIX_PLAN.md`](PLAYER_TRANSFER_HANDLING_PT_L1_ROOT_CAUSE_FIX_PLAN.md)
- [`PLAYER_TRANSFER_HANDLING_PT_L1_DUPLICATE_MEMBERSHIP_FIX_PLAN.md`](PLAYER_TRANSFER_HANDLING_PT_L1_DUPLICATE_MEMBERSHIP_FIX_PLAN.md)
- [`PLAYER_TRANSFER_HANDLING_PT_L1_DUPLICATE_MEMBERSHIP_FIX_IMPLEMENTATION_REPORT.md`](PLAYER_TRANSFER_HANDLING_PT_L1_DUPLICATE_MEMBERSHIP_FIX_IMPLEMENTATION_REPORT.md)

## 4. Migration History

### Source graph

Alembic source inspection and `alembic heads`/`history` metadata report:

| Property | Result |
|---|---|
| Revision files parsed | 78 |
| Duplicate revision identifiers | None |
| Missing `down_revision` references | None |
| Current-worktree heads | One: `20261213_pt_l1_snapshot` |
| `20261213_pt_l1_snapshot.branch_labels` | `None` |
| `20261213_pt_l1_snapshot.depends_on` | `None` |

The relevant revision chain is:

```text
20261127_team_squad_membership
  -> 20261127_transfer_evidence
  -> 20261202_squad_auto_sync
  -> 20261211_match_event_team_fk
  -> 20261213_pt_l1_snapshot
```

The baseline commit `4a4af03` contains the chain through
`20261202_squad_auto_sync`. The two later migration files are untracked in the
current worktree and are not present in the Git refs inspected. In the
committed baseline alone, the PT-L1 model changes and migrations are not
available. Prior PT-L1 reports nevertheless document the digest migration as
an earlier implementation artifact; the uncommitted source state, not the
commit history, is what the later Duplicate/Bootstrap plan assumed.

### Relevant migration metadata

- [`20261211_match_event_team_fk.py`](../alembic/versions/20261211_match_event_team_fk.py):
  revision `20261211_match_event_team_fk`, down revision
  `20261202_squad_auto_sync`, `branch_labels=None`, `depends_on=None`.
- [`20261213_pt_l1_snapshot_identity.py`](../alembic/versions/20261213_pt_l1_snapshot_identity.py):
  revision `20261213_pt_l1_snapshot`, down revision
  `20261211_match_event_team_fk`, `branch_labels=None`, `depends_on=None`.

## 5. Root Cause of Migration Introduction

### Finding F-001 — Snapshot identity migration originated in earlier PT-L1 work

**Severity:** HIGH  
**Classification:** VERIFIED documentary/source facts; exact Git chronology NOT VERIFIED  
**Evidence/files:**

- [`PlayerSyncService.build_squad_snapshot_digest()` and `sync_team_squad()`](../app/services/player_sync_service.py#L113)
- [`TeamSquadSyncState`](../app/models/team_squad_sync_state.py#L46)
- [`TeamSquadSyncStateRepository.record_success()`](../app/repositories/team_squad_sync_state_repository.py#L82)
- [`20261213_pt_l1_snapshot_identity.py`](../alembic/versions/20261213_pt_l1_snapshot_identity.py#L11)
- [`Earlier PT-L1 plan: migration required`](PLAYER_TRANSFER_HANDLING_PT_L1_ROOT_CAUSE_FIX_PLAN.md#L511)
- [`Earlier PT-L1 implementation report: migration created`](PLAYER_TRANSFER_HANDLING_PT_L1_IMPLEMENTATION_REPORT.md#L1)
- [`Follow-up duplicate-membership plan: no new migration if PT-L1 migration exists`](PLAYER_TRANSFER_HANDLING_PT_L1_DUPLICATE_MEMBERSHIP_FIX_PLAN.md#L517)
- [`Current plan: no migration for this fix`](PLAYER_DUPLICATE_BOOTSTRAP_BYPASS_IMPLEMENTATION_PLAN.md#L21)

**Verified facts**

1. The design requires the canonical digest to identify duplicate snapshots.
   The implementation computes a SHA-256 digest from the Provider Team ID and
   normalized Provider Player IDs.
2. `sync_team_squad()` reads `last_accepted_snapshot_digest` and
   `snapshot_digest_version` when classifying a snapshot and passes those
   values to `record_success()`.
3. `record_success()` compares and persists the digest/version on the
   per-Team sync-state row.
4. The current model defines those two columns and a positive-version check.
   The PT-L1 migration adds exactly those columns and the check constraint.
5. The earlier PT-L1 root-cause plan explicitly calls a migration required,
   lists the digest/version columns and check, and includes a migration
   implementation step.
6. Its implementation report says the migration was created (but not applied
   during that implementation report).
7. A later PT-L1 duplicate-membership plan says not to add a migration if the
   PT-L1 migration already exists. The current Duplicate/Bootstrap plan
   prohibits a migration for its own fix and says to continue recording the
   digest/version “as today.”
8. The committed baseline `4a4af03` lacks the fields and migration, but they
   exist in the dirty worktree. The migration files are untracked and no Git
   refs inspected contain their history.

**Root cause**

The migration’s documented origin is the earlier PT-L1 snapshot-generation
fix, which explicitly required persistence. The later Duplicate/Bootstrap
plan treated that schema as an existing prerequisite and prohibited adding
another migration. The apparent contradiction arose because the earlier
model/service/migration changes were not committed: comparing the later plan
to `HEAD=4a4af03` makes the prerequisite look newly introduced.

Thus, available evidence does **not** show that the current
Duplicate/Bootstrap implementation authored this migration or violated its
“no new migration” boundary. It does show a serious integration/provenance
problem: the required prior PT-L1 schema change is untracked and absent from
the current revision history. The exact author chronology cannot be proven
from Git.

**First-divergence assessment:** the earliest documented requirement is the
earlier PT-L1 plan’s migration section; its implementation report documents
the migration as created. That is consistent with that earlier plan. No
source-level divergence by the current Duplicate/Bootstrap implementation is
established. The apparent divergence begins when the current commit is used
as the baseline despite the plan’s dependency on untracked prior PT-L1 work.

**Impact**

- Omitting the migration while retaining the current ORM/service code leaves
  application queries and writes requiring columns absent from the schema.
- Removing the service behavior or substituting a non-durable comparison would
  weaken the canonical duplicate-snapshot rule.
- A clean checkout of the current commit cannot reproduce the digest-backed
  implementation shown in the worktree.

**Recommended resolution**

Do not silently remove the digest behavior or migration. Preserve the earlier
PT-L1 schema prerequisite if that earlier plan remains approved. Confirm that
the current approval covers carrying this prerequisite into the working
change; no additional migration should be created for the
Duplicate/Bootstrap fix.

## 6. Alembic Dependency Analysis

### Finding F-002 — PT-L1 migration is linearly ordered after Match Event work

**Severity:** MEDIUM  
**Classification:** VERIFIED graph facts; author intent is an inference  
**Evidence/files:**

- [`20261213_pt_l1_snapshot_identity.py`](../alembic/versions/20261213_pt_l1_snapshot_identity.py#L11)
- [`20261211_match_event_team_fk.py`](../alembic/versions/20261211_match_event_team_fk.py#L11)
- [`test_pt_l1_migration_adds_snapshot_identity_fields()`](../tests/test_squad_auto_sync_migration.py#L58)

**Verified facts**

- PT-L1’s `down_revision` is `20261211_match_event_team_fk`.
- The Match Event migration’s parent is `20261202_squad_auto_sync`.
- The PT-L1 migration only alters `team_squad_sync_state`; it does not read or
  reference `match_events`, Match Event indexes, or Match Event constraints.
- The full current-worktree graph has one head, no missing parent, and no
  duplicate revision ID.
- The tracked test explicitly asserts `20261211_match_event_team_fk` as the
  PT-L1 migration parent.
- Both migration source files are untracked in this worktree and have no
  commit history in the Git refs inspected.

**Root cause and classification**

The dependency is not required by the PT-L1 DDL. It is the direct parent
because `20261211_match_event_team_fk` is the preceding revision on the
workspace’s linear Alembic chain. Using that revision keeps a single head.
The graph does not show a missing merge or an incorrect revision reference.
There is no code comment or commit history establishing the author’s intent;
the most supportable explanation is that the new migration was created as the
next sequential revision after the then-current head.

Therefore:

- **Not a missing merge:** the source graph already has one head.
- **Not an incorrect reference in the current graph:** the parent exists and
  is the actual preceding revision.
- **Not a functional dependency:** PT-L1 DDL does not use Match Event schema.
- **Verified deployment-order coupling:** upgrading from
  `20261202_squad_auto_sync` to the PT-L1 head runs the Match Event migration
  first. That migration can reject a database containing orphan or
  inconsistent Match Event Team references, preventing PT-L1 from being
  reached.
- **Likely process cause:** the PT-L1 migration was appended to the current
  linear head rather than given an approved branch/merge or deployment
  strategy. Exact intent is not verifiable from the untracked files.

**Recommended resolution**

Do not change `down_revision` blindly. First establish the approved canonical
base revision for each target environment and whether the Match Event
migration is already part of the supported release history. If the canonical
shared head is `20261211_match_event_team_fk`, retaining it as the parent is
structurally correct, but the Match Event migration source must be included
and its rollout effect accepted. If PT-L1 and Match Event work were intended
as parallel branches, define and review the resulting heads and merge revision
explicitly; a bare parent change would create another head.

## 7. Database Schema Necessity

### Existing state at the committed baseline

The original `team_squad_sync_state` schema was created by
[`20261127_team_squad_membership.py`](../alembic/versions/20261127_team_squad_membership.py#L30)
and extended by
[`20261202_squad_auto_sync_state.py`](../alembic/versions/20261202_squad_auto_sync_state.py#L18).
It included:

- `successful_generation`;
- `last_complete_at` and `last_complete_player_count`;
- attempt outcome/time/error fields; and
- retry, lease, and claim state.

It did not include a digest, snapshot identity, or equivalent content field.
The existing `team_id` primary key identifies the Team row, not the contents
of its latest accepted Squad.

### Existing structures do not provide equivalent identity

- `successful_generation` is a counter; it cannot tell whether the latest
  request repeats the prior Player set.
- `last_complete_player_count` cannot distinguish two rosters of equal size.
- Timestamps and attempt/error fields are not canonical membership identity
  and can change on retries or failures.
- Current membership rows can be changed by later Team reconciliation and do
  not preserve the exact last accepted snapshot contents.
- Transfer evidence is Player-scoped and records transition observations, not
  the last complete Team snapshot identity.
- The current-membership unique index prevents multiple current rows; it does
  not identify duplicate snapshots.
- Team-row and Player advisory locks serialize work; they do not persist a
  prior snapshot’s content.

The workspace database metadata was independently inspected read-only after
verifying the dedicated `fover_match_test` PostgreSQL container. Database
`fover_transfer_audit_test` was at `20261213_pt_l1_snapshot` and had the
digest/version columns. This verifies the isolated test database schema only,
not Production.

### Option A — Reuse existing schema

**Conclusion: not technically equivalent.** No existing field can store and
compare the canonical digest across requests and process restarts without
redefining unrelated field semantics. Reconstructing from memberships is not
equivalent to the last accepted snapshot after another Team’s reconciliation
or an omission/closure. A cache-only identity would not provide the required
database transaction durability or cross-worker/restart behavior.

Using `last_error_code` or another unrelated field as an ad hoc digest slot is
not recommended: normal attempt/success handling owns those fields, their
meaning would be corrupted, and no invariant protects them as snapshot
identity.

### Option B — New persistent schema

**Conclusion: required if canonical digest idempotency is retained.** A
nullable 64-character digest and nullable digest-format version on the
existing per-Team state row provide the needed durable state without adding a
table or index. The version check rejects non-positive non-null versions.
The separate version column is a compatibility/design choice supporting
versioned canonicalization; it is not required by PostgreSQL itself, but the
current service uses it to accept only digest version `1`.

The actual migration adds no index and no new table.

### Repository references to the new objects

The repository-wide search found the following direct uses:

- [`TeamSquadSyncState`](../app/models/team_squad_sync_state.py#L31) declares
  the two columns and check constraint.
- [`PlayerSyncService.sync_team_squad()`](../app/services/player_sync_service.py#L766)
  reads digest/version for duplicate and bootstrap classification and passes
  version `1` when recording success.
- [`TeamSquadSyncStateRepository.record_success()`](../app/repositories/team_squad_sync_state_repository.py#L82)
  compares and writes the persisted digest/version.
- [`test_squad_membership_sync.py`](../tests/test_squad_membership_sync.py#L384)
  initializes fake state and asserts persisted digest/version behavior.
- [`test_squad_auto_sync_service.py`](../tests/test_squad_auto_sync_service.py#L134)
  supplies prior digest/version state.
- [`test_player_team_transfer_concurrency_postgresql.py`](../tests/test_player_team_transfer_concurrency_postgresql.py#L1276)
  reads the persisted digest in PostgreSQL snapshot tests.
- [`test_squad_auto_sync_migration.py`](../tests/test_squad_auto_sync_migration.py#L58)
  loads the PT-L1 migration and asserts its parent and added columns.

No other runtime module or migration defines an equivalent snapshot-identity
field.

## 8. Migration Safety

### Finding F-003 — Upgrade/downgrade behavior and application compatibility

**Severity:** MEDIUM  
**Classification:** Source-verified; runtime history is documentary  
**Evidence/file:** [`20261213_pt_l1_snapshot_identity.py`](../alembic/versions/20261213_pt_l1_snapshot_identity.py#L18)

**Upgrade operations**

- Add nullable `last_accepted_snapshot_digest VARCHAR(64)`.
- Add nullable `snapshot_digest_version INTEGER`.
- Add check: version is NULL or greater than zero.
- No default, backfill, index, table, membership, or evidence changes.

**Compatibility and failure conditions**

- Existing rows receive NULL values, which satisfy the check. The service’s
  existing-state bootstrap path is designed to preserve a positive generation
  when the digest is absent and establish a digest on a later accepted
  snapshot.
- Upgrade requires `team_squad_sync_state` to exist; the earlier Team Squad
  migration creates it.
- The migration has no `IF NOT EXISTS` guards. Replaying it against a
  database where the columns or constraint already exist can fail; normal
  Alembic revision tracking, not migration-level idempotency, is expected to
  prevent replay.
- The Match Event parent migration can fail before PT-L1 is reached if its
  orphan/mismatch preconditions are not satisfied.
- The earlier PT-L1 verification report documents isolated upgrade,
  downgrade, and re-upgrade success. No migration was executed in this audit.

**Downgrade behavior**

Downgrade drops the check and both digest columns. It does not delete
membership/evidence rows or reset generations, but it permanently discards
the persisted accepted digest/version. The older application can tolerate
extra nullable columns; the new application cannot safely run after those
columns are removed. A rollback must therefore roll the application back
before schema downgrade, and a later re-upgrade cannot recover the dropped
digest values.

**Clean-install conclusion**

If all current workspace migration files are included, Alembic reports one
head and the chain can be traversed linearly. However, the PT-L1 and Match
Event migration files are untracked and absent from the current Git refs
inspected. A clean checkout of the current commit does not contain them; it
cannot reproduce the workspace’s PT-L1 head. This packaging issue must be
resolved before treating the graph as a release graph.

## 9. Environment Compatibility

### Isolated test environment

**VERIFIED, read-only:** the dedicated Compose project/service was
`fover_match_test` / `postgres`, running and healthy. The selected database
was `fover_transfer_audit_test`, owned by its isolated audit role. Its
`alembic_version` was `20261213_pt_l1_snapshot`; the digest/version columns
and positive-version check existed. No migration was executed in this audit.

The earlier
[`PT-L1 post-implementation verification report`](PLAYER_TRANSFER_HANDLING_PT_L1_POST_IMPLEMENTATION_VERIFICATION_REPORT.md)
also records an isolated upgrade/downgrade/re-upgrade cycle ending at the
PT-L1 revision. This is historical execution evidence, not a new migration
run.

### Production

**NOT VERIFIED in this audit.** No Production connection was made. Historical
documents record different revisions at different audit points:

- `TEAM_MASTER_PRODUCTION_READINESS_AUDIT.md` records
  `20261202_squad_auto_sync`.
- `PLAYER_TRANSFER_HANDLING_POST_IMPLEMENTATION_PRODUCTION_AUDIT.md` records
  `20261211_match_event_team_fk`.
- The dated 2026-12-13 `PLAYER_TRANSFER_HANDLING_PT_L1_FINAL_DEPLOYMENT_READINESS_AUDIT.md`
  claims a read-only Production revision of `20261213_pt_l1_snapshot` and
  presence of the new columns.
- The 2026-12-13
  `PLAYER_TRANSFER_HANDLING_PT_L1_POST_IMPLEMENTATION_VERIFICATION_REPORT.md`
  documents the isolated test database at `20261213_pt_l1_snapshot` and says
  no migration was applied to `fover_db` during that verification.
- The earlier PT-L1 implementation report says the migration was created but
  not applied; the Final Integration Audit records `20261211` as the earlier
  documented revision.

These are historical report claims at different times and are not a substitute
for current authorized metadata. Do not apply, skip, stamp, or reapply a
revision based on this audit.

## 10. Approved Design Compliance

### Finding F-004 — Prior schema prerequisite is absent from tracked history

**Severity:** HIGH  
**Classification:** VERIFIED worktree/Git state; prior-phase origin is documented  
**Evidence/files:**

- [`PLAYER_DUPLICATE_BOOTSTRAP_BYPASS_DESIGN.md`](PLAYER_DUPLICATE_BOOTSTRAP_BYPASS_DESIGN.md#L148)
- [`PLAYER_DUPLICATE_BOOTSTRAP_BYPASS_IMPLEMENTATION_PLAN.md`](PLAYER_DUPLICATE_BOOTSTRAP_BYPASS_IMPLEMENTATION_PLAN.md#L21)
- [`PLAYER_TRANSFER_HANDLING_PT_L1_ROOT_CAUSE_FIX_PLAN.md`](PLAYER_TRANSFER_HANDLING_PT_L1_ROOT_CAUSE_FIX_PLAN.md#L511)
- [`PLAYER_TRANSFER_HANDLING_PT_L1_IMPLEMENTATION_REPORT.md`](PLAYER_TRANSFER_HANDLING_PT_L1_IMPLEMENTATION_REPORT.md#L1)
- [`PLAYER_TRANSFER_HANDLING_PT_L1_DUPLICATE_MEMBERSHIP_FIX_PLAN.md`](PLAYER_TRANSFER_HANDLING_PT_L1_DUPLICATE_MEMBERSHIP_FIX_PLAN.md#L517)
- [`TeamSquadSyncState`](../app/models/team_squad_sync_state.py#L31)
- [`20261213_pt_l1_snapshot_identity.py`](../alembic/versions/20261213_pt_l1_snapshot_identity.py#L18)

The earlier PT-L1 plan explicitly required the persistence migration and its
implementation report records that it was created. The later
Duplicate/Bootstrap plan prohibits adding a migration for that fix and assumes
digest/version persistence already exists. Thus there is no documentary
evidence that the current fix authored a new migration or exceeded its
no-additional-migration scope.

The integration issue is that the prior migration and its model/service
changes are untracked and absent from the current `HEAD`/Git refs inspected.
The current plan’s assumption is therefore true in the working tree and
isolated test database, but not reproducible from a clean checkout of the
tracked baseline. This is a release/provenance blocker, not proof that the
later implementation newly introduced the migration.

The documents’ status labels (“Design only,” “Proposed,” and “No
implementation has started”) are not Git approval records. The earlier
implementation report does describe its plan as approved, but exact approval
and file authorship chronology cannot be independently established from
untracked files.

## 11. Resolution Options

| Option | Technical correctness | Data safety / backward compatibility | Migration and deployment risk | Required tests |
|---|---|---|---|---|
| **1. Remove the migration** | Not viable while the current model/service require digest fields and canonical duplicate idempotency remains required. Removing only the migration makes the ORM/schema incompatible; removing the fields/behavior loses the approved idempotency rule. | No direct row deletion, but duplicate generations could be counted again or the service could fail on missing columns. | Avoids applying new DDL only by sacrificing required behavior or introducing another unsupported persistence mechanism. | Would need explicit redesign and tests for the weakened/changed duplicate rule; not recommended. |
| **2. Reuse existing schema** | No existing field encodes the last accepted roster identity. Generation/count/locks/evidence are insufficient. Reusing error or attempt fields is semantically unsafe. | No new column, but risks corrupting unrelated state semantics and failing after restarts/concurrent workers. | Appears migration-free but transfers risk into fragile application behavior; not equivalent to current contract. | Prove same digest behavior across duplicate, empty, changed, bootstrap, retry, concurrency, and restart cases; current evidence does not establish this. |
| **3. Retain the prior PT-L1 migration** | Correct for durable canonical digest identity. Adds fields to the existing Team state row rather than a new table. | Nullable columns preserve existing rows; downgrade loses digest metadata and requires app rollback first. | Requires confirmation that the earlier PT-L1 plan remains approved, a canonical migration baseline, inclusion of parent files, and environment-specific revision verification. Do not add a second migration for the current fix. | Clean database upgrade; upgrade from each supported prior head; existing-row NULL bootstrap; check-constraint violation; service duplicate/bootstrap/retry/concurrency; app/schema rollout and rollback ordering. |

## 12. Recommended Technical Direction

**Recommend Option 3: retain the earlier PT-L1 migration, subject to
confirming its approval and release provenance.** Do not remove the migration
or change its parent as an audit-only “cleanup.” Do not create another
migration for the Duplicate/Bootstrap fix.

Before any code or database change:

1. Confirm with the project owner that the earlier PT-L1 plan and its
   persistent digest/version schema remain approved. The current
   Duplicate/Bootstrap plan assumes that schema and does not authorize an
   additional migration.
2. Have the migration owner establish the canonical revision expected by each
   target environment through approved read-only metadata. Production remains
   NOT VERIFIED here.
3. Decide whether `20261211_match_event_team_fk` is part of the accepted
   migration history for the PT-L1 release. If it is the canonical shared
   head, retain the linear dependency and include the migration source. If
   work was developed on parallel branches, document and review the merge
   graph; do not repoint the parent without resolving resulting heads.
4. Ensure the already-created PT-L1 migration and any required parent
   migration are tracked and present in a clean checkout before considering
   the migration graph release-ready.
5. Test migration paths in an isolated database only: clean install, each
   supported prior revision, preservation of existing positive generations
   with NULL digests, schema constraints, and rollback ordering. Do not stamp
   revisions to bypass missing history.

## 13. Remaining Risks

### Finding F-005 — Untracked migration source and unverified environment history

**Severity:** HIGH  
**Classification:** VERIFIED repository state; environment status NOT VERIFIED  
**Evidence/files:** the two migration files above; tracked
[`test_squad_auto_sync_migration.py`](../tests/test_squad_auto_sync_migration.py#L58);
the three historical environment reports listed in Section 9.

- Both new migration files are untracked in the current worktree and absent
  from the Git refs inspected. The tracked migration test nevertheless loads
  the PT-L1 migration by path and asserts its Match Event parent.
- The isolated database is at PT-L1. Historical Production reports record
  different revisions, but this audit cannot establish their exact ordering
  or whether a Production target currently has the PT-L1 migration.

**Impact:** a clean checkout/build may not contain the migration required by
the modified model/service or the test that references it; deployment
instructions based on a stale or conflicting revision report risk replaying,
skipping, or failing the migration chain.

**Recommended resolution:** reconcile tracked source and deployment history,
then verify environment revisions with authorized read-only metadata before
planning any apply/skip action.

Other risks:

- Downgrade irreversibly drops accepted digest/version values.
- A database at `20261202_squad_auto_sync` may run the Match Event migration
  first and fail its integrity preconditions before PT-L1.
- The version column is nullable for historical rows; bootstrap correctness
  must remain covered by tests.
- No Production migration or schema status was independently checked.

## 14. Required Next Steps

1. Confirm explicit approval/provenance for the earlier PT-L1 digest
   persistence migration; do not infer that the current fix created it.
2. Establish the canonical Alembic baseline and branch/merge policy; preserve
   the actual validated graph rather than editing `down_revision` by guess.
3. Reconcile all migration files and tests into a tracked, clean-checkout
   source state under the approved implementation workflow.
4. Before deployment planning, obtain current authorized read-only revision
   and schema evidence for each target environment. Production is NOT VERIFIED
   by this audit.
5. Run the required isolated migration and application tests only after
   separate approval and test-environment verification.

No code or database action is authorized by this report.

## 15. Final Verdict

**ROOT CAUSE CONFIRMED** — Documentary evidence shows the migration was
required and created by earlier PT-L1 snapshot-identity work. Later
duplicate-membership and Duplicate/Bootstrap plans explicitly assume that
migration exists and prohibit adding another one. It appears newly
introduced relative to the current commit because the prerequisite model and
migration changes are untracked and absent from inspected Git history. The
`20261211_match_event_team_fk` parent is a linear Alembic sequencing
dependency, not a PT-L1 DDL dependency; it adds deployment-order coupling.
Exact Git authorship/approval chronology and current Production migration
state remain unverified.
