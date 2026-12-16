# PT-L1 Duplicate / Bootstrap Bypass — Final Integration Audit

**Audit result: BLOCKED**

## Executive summary

The active complete-snapshot path now addresses the duplicate/bootstrap
reconciliation bypass and the previously identified omission-versus-appearance
race. Source inspection confirms one shared, sorted Player advisory-lock set
for present and omitted Players, snapshot generation classification under the
Team sync-state row lock, and an atomic evidence-backed membership transition.
The existing unique current-membership index remains present.

The implementation cannot be signed off against the supplied approved plan:

1. The plan explicitly prohibits a schema migration, but the implementation
   adds snapshot-digest columns through an untracked PT-L1 migration. That
   migration also depends on an untracked, unrelated Match Event migration.
2. The exact Problem #1 PostgreSQL regression verification report is absent.
   The latest successful test counts are historical evidence from the prior
   approved run; no tests were rerun during this audit.
3. There are focused test-coverage gaps for B-first transfer completion and
   SQLSTATE `40P01`.

No active production code path was found that directly bypasses the
`PlayerSyncService` complete-snapshot flow. The older `PlayerMasterRebuildService`
uses the safe conflict-rejecting `record_current_squad()` helper but does not
participate in PT-L1 evidence cancellation or generation tracking; it has no
application call site in the current repository. If that path is reactivated
or treated as an authoritative complete snapshot, its reappearance behavior
needs separate review.

This is an audit-only result. No Python or test code was changed, no migration
was run, and no production connection or operation was made.

## Scope and evidence

Reviewed the approved PT-L1 design and implementation plan, concurrency and
test-environment audit documents, current services/repositories/models,
relevant API and worker callers, PostgreSQL tests, migration sources, prior
verification/readiness reports, current Git status, and the isolated test
database. The audit references:

- [`PlayerSyncService.sync_team_squad()`](../app/services/player_sync_service.py#L575)
- [`PlayerTeamMembershipService.record_complete_squad()`](../app/services/player_team_membership_service.py#L735)
- [`PlayerTeamMembershipService._reconcile_present_player()`](../app/services/player_team_membership_service.py#L490)
- [`PlayerTeamMembershipService._reconcile_team_a_omission()`](../app/services/player_team_membership_service.py#L663)
- [`PlayerTeamMembershipService._try_confirm_transfer()`](../app/services/player_team_membership_service.py#L190)
- [`acquire_resource_lock()`](../app/services/resource_lock.py#L42)
- [`TeamSquadSyncStateRepository.get_or_create_for_update()`](../app/repositories/team_squad_sync_state_repository.py#L24)

The named `PLAYER_DUPLICATE_BOOTSTRAP_BYPASS_POSTGRESQL_REGRESSION_VERIFICATION_REPORT.md`
was not present. The available
[`PT-L1 post-implementation verification report`](PLAYER_TRANSFER_HANDLING_PT_L1_POST_IMPLEMENTATION_VERIFICATION_REPORT.md)
is a different, earlier report and is not a substitute for the missing
Problem #1 report.

## Integration findings

### Active complete-snapshot flow

1. The admin Squad endpoint and auto-sync worker obtain the Team-scoped
   `player_squad_photo` advisory lock, call `sync_team_squad()`, and commit or
   roll back the owning transaction. The API path is in
   [`admin_player_sync.py`](../app/api/admin_player_sync.py#L53); the worker
   persists and commits in
   [`squad_auto_sync_service.py`](../app/services/squad_auto_sync_service.py#L620).
2. `sync_team_squad()` validates the complete provider response, calculates a
   canonical digest from the Provider Team ID and sorted Provider Player IDs,
   and opens a savepoint. It locks the Team sync-state row with
   `SELECT ... FOR UPDATE`, classifies duplicates and existing-state bootstrap
   snapshots as non-advancing, then calls `record_complete_squad()` and records
   success in the same savepoint.
3. `record_complete_squad()` obtains the union of present Player IDs and the
   Team's current-member Player IDs, deduplicates and sorts them, then acquires
   the same transaction-scoped Player advisory lock for each ID before
   evidence or membership decisions. This makes Team A omissions and Team B
   appearances contend on the same Player key across workers. Locks are
   namespaced as `fover:sync:player:<provider>:<player_id>`. The helper's
   release function only logs scope exit; PostgreSQL releases these
   transaction locks at transaction end.
4. Present Players, including those from duplicate/bootstrap snapshots, use
   `_reconcile_present_player()`. `advance_omission_evidence=False` prevents
   an omission generation or closure from advancing, while still allowing
   valid existing evidence to be evaluated and allowing Team A reappearance
   to cancel applicable PENDING evidence.
5. Omitted current members are re-read within the locked Player set. PENDING
   transfer evidence excludes those memberships from generic closure.
   `_try_confirm_transfer()` is the only evidence-backed cross-Team transition:
   it closes the old current membership, upserts the new one, and confirms the
   evidence inside a nested transition scope. The outer snapshot savepoint
   includes both membership and evidence writes.

### Invariants checked

- **Generation/digest idempotency:** duplicate digest and existing-generation
  bootstrap are non-advancing; first generation-zero bootstrap remains
  advancing. The Team sync-state row lock serializes concurrent snapshots for
  the same Team.
- **Transfer evidence:** omission generations are consecutive, the same
  generation is not counted twice, stale evidence is rejected/cancelled, and
  the evidence window remains seven days.
- **Reappearance and protection:** the active complete-snapshot path cancels
  applicable PENDING evidence on Team A reappearance and excludes PENDING
  Players from premature closure.
- **Membership history/uniqueness:** the transition closes rather than
  deletes the prior membership. PostgreSQL still has
  `uq_player_team_membership_one_current` on `(provider, player_id)` where
  `is_current IS TRUE`.
- **Lifecycle:** historical PostgreSQL tests cover A→B, A→B→C, and A→B→A.
  The A→B→C test verifies current Team and historical membership counts, but
  does not assert the evidence status for each hop.
- **Lock ordering/retry:** the lock set is acquired in ascending local
  Player-ID order. Snapshot retries are limited to three total attempts for
  SQLSTATE `40P01` and `40001`, with bounded jitter and a full savepoint
  retry. Unclassified errors propagate.

### Alternate membership path

`PlayerMasterRebuildService.rebuild()` calls
`record_current_squad()` for individual Players
([`player_master_rebuild_service.py`](../app/services/player_master_rebuild_service.py#L304)).
That helper also takes sorted Player locks and refuses an upsert when a
different Team currently owns the membership; it does not close or move that
membership. It has no evidence-repository wiring by default and does not
update Team snapshot generations or cancel PENDING evidence. A repository-wide
search found no current application caller constructing this rebuild service.
It is therefore not an active PT-L1 snapshot path, but must not be used as an
authoritative substitute for `sync_team_squad()` without separately defining
its evidence/reappearance semantics.

## Concurrency test review

The real-PostgreSQL concurrency tests now include:

- simultaneous Team A omission and Team B appearance, asserting A remains
  current while evidence is PENDING;
- both sequential orders for one A omission and one B appearance;
- duplicate A omission generation idempotency;
- contradictory B/C evidence on one Player;
- A reappearance racing with confirmation;
- unrelated Player lock independence;
- unique current-membership constraint enforcement; and
- rollback after a controlled SQLSTATE `40001` injected after membership
  writes, followed by successful retry.

Coverage limitations:

- `test_full_service_team_b_first_then_team_a_omissions()` in
  [`test_player_team_transfer_full_service_postgresql.py`](../tests/test_player_team_transfer_full_service_postgresql.py#L1313)
  creates PENDING evidence directly through the repository. It does not run
  Team B or Team A snapshots and does not prove a B-first full-service
  lifecycle.
- The sequential B-first PostgreSQL case proves safety after one A omission,
  but there is no end-to-end B-first sequence through two distinct A omission
  generations to confirmation.
- The retry regression injects `40001`; no test explicitly injects PostgreSQL
  deadlock SQLSTATE `40P01`, tests exhaustion after all three attempts, or
  verifies an unclassified error is not retried.
- The reappearance race uses independent PostgreSQL transactions and a
  barrier, but the barrier releases both operations at their starts rather
  than asserting from PostgreSQL that both are simultaneously blocked at the
  shared Player lock.

These are verification gaps, not evidence that the tested active path currently
violates the PT-L1 invariants.

## Isolated database verification

Read-only inspection was allowed after confirming container identity:

- Compose project/service: `fover_match_test` / `postgres`
- Container state: running and healthy
- Database: `fover_transfer_audit_test`
- Database owner and selected test role: `fover_transfer_audit_test`
- Alembic revision: `20261213_pt_l1_snapshot`
- Both audit roles inspected were non-superuser, non-createdb,
  non-createrole, non-replication, and without bypass-RLS privileges.

The inspection used a read-only transaction and did not connect to Production.
At inspection time the isolated database contained zero Players, Teams,
memberships, sync-state rows, or transfer-evidence rows. It had zero duplicate
current-membership groups and zero duplicate PENDING evidence groups. The
partial unique current-membership index, transfer-evidence indexes, and
membership/evidence/sync-state constraints were present. Since the tables were
empty, these current counts are integrity checks on an empty database, not
post-run evidence about test fixtures.

The prior approved test session reported successful results of 28 focused
regressions, 14 Squad membership tests, 20 Squad Auto Sync tests, 9 full-service
PostgreSQL tests, and 14 PostgreSQL concurrency tests. Those results are
historical; they were not rerun or independently reproduced in this audit.
The earlier post-test verification recorded no fixture rows, duplicate
membership/evidence groups, dangling evidence references, or evidence-state
violations. No claim is made that this audit reran those checks.

## Approved-plan variance and deployment blocker

The approved
[`implementation plan`](PLAYER_DUPLICATE_BOOTSTRAP_BYPASS_IMPLEMENTATION_PLAN.md)
states that no migration is authorized or required. The current implementation
adds `last_accepted_snapshot_digest`, `snapshot_digest_version`, and a check
constraint through the untracked
[`20261213_pt_l1_snapshot_identity.py`](../alembic/versions/20261213_pt_l1_snapshot_identity.py).
These fields are required by the digest-based duplicate detection in
`sync_team_squad()`; without the migration, the model/repository and database
schema are inconsistent.

The PT-L1 migration's `down_revision` is the unrelated, untracked
[`20261211_match_event_team_fk.py`](../alembic/versions/20261211_match_event_team_fk.py).
That creates a release dependency on an unrelated Match Event migration and
its source file. The isolated audit database is at the PT-L1 revision, but
this does not authorize or verify any Production migration. The latest dated
Production readiness report records the earlier `20261211` revision; that is
historical documentation, not a current Production check.

The schema change and migration-chain dependency require explicit plan
reconciliation/approval before this implementation can be considered
release-ready. No migration or database modification was made during this
audit.

## Prior readiness findings and current status

| Prior finding/report | Classification in this audit |
|---|---|
| `PLAYER_DUPLICATE_BOOTSTRAP_BYPASS_TEST_ENVIRONMENT_READINESS.md` says BLOCKED | Historical status predates the later authorized role rotation and successful isolated test run. The test database was independently identified read-only here; no tests were rerun. |
| `TEAM_MASTER_PRODUCTION_READINESS_AUDIT.md` records unrelated Match Event integrity and earlier blocked-test findings | Not a PT-L1 code change. The earlier test blocker is superseded by the later historical test run; the Match Event finding remains outside this audit and was not revalidated. |
| `PLAYER_SQUAD_AUTO_SYNC_PRODUCTION_READINESS_AUDIT_REPORT.md` says auto-sync is disabled/not ready to enable | Separate production-readiness issue, outside Problem #1. This audit did not change or verify production scheduler/configuration state. |
| `PLAYER_TRANSFER_HANDLING_POST_IMPLEMENTATION_PRODUCTION_AUDIT.md` describes prior duplicate-generation/omission-lock defects | The active code and later isolated tests address those PT-L1 paths, but no Production database or runtime was checked. Do not treat this audit as Production sign-off. |

## Git preservation and changed-file classification

HEAD remained `4a4af03` (`old-working`). Before creating this report, the worktree
already contained staged, unstaged, and untracked changes. The implementation
artifacts most directly related to PT-L1 were:

- [`player_sync_service.py`](../app/services/player_sync_service.py)
- [`player_team_membership_service.py`](../app/services/player_team_membership_service.py)
- [`player_team_membership_repository.py`](../app/repositories/player_team_membership_repository.py)
- [`player_team_transfer_evidence_repository.py`](../app/repositories/player_team_transfer_evidence_repository.py)
- [`team_squad_sync_state_repository.py`](../app/repositories/team_squad_sync_state_repository.py)
- [`team_squad_sync_state.py`](../app/models/team_squad_sync_state.py)
- [`test_squad_membership_sync.py`](../tests/test_squad_membership_sync.py)
- [`test_player_team_transfer_full_service_postgresql.py`](../tests/test_player_team_transfer_full_service_postgresql.py)
- [`test_player_team_transfer_concurrency_postgresql.py`](../tests/test_player_team_transfer_concurrency_postgresql.py)
- the PT-L1 snapshot identity migration noted above.

Pre-existing unrelated work includes Match Event model/migration/repair changes,
Player retry-recovery documentation and `player_retry_contract.py`, and other
untracked audit/design/repair documents. The two PostgreSQL test files were
already `AM` (staged and also modified in the worktree); this audit did not
stage, unstage, revert, or otherwise alter them.

Only this requested audit report was added by the current audit. No pre-existing
staged, unstaged, or untracked changes were modified. The new report remains
untracked and unstaged.

## Final disposition

**BLOCKED** — the active PT-L1 snapshot flow is supported by source inspection,
prior isolated PostgreSQL results, and read-only schema checks, but release
sign-off is blocked by the explicit no-migration plan conflict and the
unresolved migration dependency. The missing durable Problem #1 test report
and noted concurrency coverage gaps remain limitations. No Production
deployment, migration, or code change is authorized by this audit.
