# Player Transfer Handling - PT-L1 Lifecycle and Worker Recovery Verification

## 1. Executive Summary

Verification date: 2026-12-13

Environment:

- PostgreSQL: `fover_match_test-postgres-1`
- Host: `127.0.0.1:55432`
- Transfer audit database: `fover_transfer_audit_test`
- Redis: `fover_match_test-redis-1`, DB 15
- `APP_ENV=test`
- Scheduler and Squad Auto Sync disabled

Final verdict: **FAIL**

The synthetic lifecycle verification found a confirmed application defect:

- A transfer can confirm and create the Team B current membership.
- The same snapshot then enters the ordinary present-Player membership upsert path.
- PostgreSQL reports a duplicate current-membership unique constraint violation.

The final failing state is a real database integrity violation in the transfer confirmation plus
ordinary Squad reconciliation workflow.

No application source fix was made. Lifecycle, Worker, and after-commit recovery tests were stopped
after the confirmed defect. The existing verified suite remains passing, but it does not include
the complete service-level A -> B -> C lifecycle.

## 2. Environment and Isolation Evidence

The repository isolated-test guard remained enabled.

Database target:

- Primary: `fover_match_test`
- Transfer audit: `fover_transfer_audit_test`
- Injury audit: `fover_injury_audit_test`
- Redis: `127.0.0.1:56379/15`

No production database, production container, Provider API, or production record was used.

## 3. A -> B Lifecycle Results

Status: **FAIL**

Test node:

```text
test_synthetic_a_b_c_lifecycle
```

Initial fixture:

- Synthetic P1 belonged to synthetic Team A.
- Synthetic Team B existed.
- Synthetic P2/P4/P5/P6 players were prepared.
- P1 and P2 had initial A current memberships.

Operations:

1. Team A snapshot containing P2/P4.
2. Team A snapshot containing P2/P5.
3. Team B snapshot containing P1.

Expected:

- P1 PENDING evidence should become CONFIRMED.
- Team A P1 membership closes.
- Team B P1 membership becomes the one and only current row.
- The same snapshot should not attempt to insert P1 as a second Team B current row.

Actual:

- The third operation failed with:

```text
asyncpg.exceptions.UniqueViolationError:
duplicate key value violates unique constraint
"uq_player_team_membership_one_current"
Key (provider, player_id)=(api-football, 47)
```

The SQL attempted an INSERT with:

- Player ID: `47`
- Target Team ID: `40`
- `is_current=true`

The same Player already had a current membership, or transfer confirmation had already created
the target Team B row.

Test result:

- FAIL

## 4. A -> B -> C Lifecycle Results

Status: **BLOCKED BY CONFIRMED DEFECT**

The A -> B -> C lifecycle could not proceed beyond the failed A -> B confirmation.

No claim is made that Team B -> C or the final C-only membership state works or fails.

## 5. A -> B -> A Lifecycle Results

Status: **FAIL**

Test node:

```text
test_synthetic_a_b_a_reappearance_lifecycle
```

Operations:

1. P2 was prepared with an initial Team A current membership.
2. Team B snapshot contained P2.
3. Team A snapshot contained P2.

Expected:

- Team B appearance creates PENDING evidence.
- Newer Team A appearance cancels PENDING.
- P2 remains/currently returns to exactly one Team A membership.
- No duplicate current membership is created.

Actual:

- The lifecycle failed with the same one-current-membership unique constraint violation.

```text
Key (provider, player_id)=(api-football, 59)
```

The SQL attempted to insert another current membership.

Test result:

- FAIL

## 6. Exact Application Defect

The confirmed execution path is:

```text
Team B snapshot contains P1
  -> PENDING evidence is loaded
  -> Team B/Team A evidence confirmation succeeds
  -> _try_confirm_transfer()
       -> close Team A membership
       -> upsert Team B membership
       -> confirm evidence
  -> return to record_complete_squad()
  -> ordinary present-Player loop processes P1
  -> upsert_current_squad_membership() is attempted again
  -> duplicate current membership violation
```

Relevant source:

- `_try_confirm_transfer()`:
  `app/services/player_team_membership_service.py:263-281`
- `_reconcile_team_b_appearance()`:
  `app/services/player_team_membership_service.py:322-367`
- Ordinary present-Player loop:
  `app/services/player_team_membership_service.py:625-648`
- Repository upsert:
  `app/repositories/player_team_membership_repository.py:106-143`
- One-current index:
  `app/models/player_team_membership.py:16-26`

The PENDING lookup is used to defer ordinary P1 processing. After confirmation, the evidence is
no longer PENDING, so the ordinary loop no longer defers P1. It calls the repository upsert again
instead of proving that the confirmed target membership already exists.

The repository lookup is expected to find and update the newly confirmed Team B membership.
Runtime evidence shows that the ordinary upsert nevertheless attempts a second INSERT and violates
the one-current-membership index.

## 7. Worker Normal Restart Results

Status: **NOT EXECUTED**

The Worker normal restart test was not started because the same transfer lifecycle had a confirmed
membership-integrity defect.

Worker entrypoint source:

- `worker.py:14-40`
- Scheduler start: `app/services/scheduler.py:525-540`
- Squad Auto Sync: `app/services/squad_auto_sync_service.py:600-635`

No claim is made for process-level restart recovery.

## 8. Worker Before-Commit Interruption Results

Status: **NOT EXECUTED**

The lifecycle test stopped at the confirmed membership defect, so Worker interruption testing was
not started.

## 9. Worker After-Commit Interruption Results

Status: **NOT EXECUTED**

No process-level after-commit interruption test was run.

## 10. PENDING Evidence Recovery Results

Status: **NOT COMPLETED**

PENDING creation and repository behavior are source-supported and existing tests pass.

The lifecycle failure demonstrates that PENDING evidence can enter confirmation and trigger the
defect before a complete B/C membership transition can finish.

No PENDING recovery PASS claim is made.

## 11. PostgreSQL State Before and After

Before each lifecycle fixture:

- P1/P2 had initial synthetic Team A memberships.
- Team B and Team C had no P1 current membership.
- No PENDING evidence existed.

After failed confirmation:

- PostgreSQL rolled back the affected transaction.
- The one-current-membership constraint remained intact.
- No synthetic lifecycle fixture remained after test cleanup.

Existing synthetic cleanup verification showed:

- 0 lifecycle Teams
- 0 lifecycle Players
- 0 lifecycle memberships
- 0 lifecycle Squad state rows

## 12. Test Commands and Actual Results

Lifecycle test command:

```text
pytest -vv
tests/test_player_team_transfer_concurrency_postgresql.py::test_synthetic_a_b_c_lifecycle
tests/test_player_team_transfer_concurrency_postgresql.py::test_synthetic_a_b_a_reappearance_lifecycle
--tb=long
```

Actual result:

```text
2 failed
```

Both failures were `uq_player_team_membership_one_current` unique violations.

Existing required suite rerun:

```text
pytest -q
tests/test_squad_membership_sync.py
tests/test_squad_auto_sync_service.py
tests/test_squad_auto_sync_migration.py
tests/test_player_team_transfer_postgresql_runtime.py
tests/test_player_team_transfer_full_service_postgresql.py
tests/test_player_team_transfer_concurrency_postgresql.py
--tb=short
```

Actual result:

```text
41 passed, 3 warnings
```

Compile result:

- The concurrency test module compiled successfully.

`git diff --check`:

- Passed.

## 13. Changed Files

No application source, migration, or business logic was changed.

The temporary lifecycle/Worker test additions were removed after the confirmed defect was found.

No additional test file remains for the lifecycle failure.

## 14. Remaining Limitations

1. A -> B -> C lifecycle not verified.
2. A -> B -> A lifecycle not successfully verified.
3. Normal Worker restart not executed.
4. Before-commit Worker interruption not executed.
5. After-commit Worker interruption not executed.
6. PENDING evidence recovery under a real Worker restart not executed.
7. The lifecycle defect requires a separate implementation fix plan and approval.

## 15. Final Verdict

**FAIL**

The lifecycle verification found a confirmed application defect:

- The transfer confirmation creates a Team B current membership.
- The ordinary present-Player reconciliation path attempts a second Team B current membership.
- PostgreSQL rejects the duplicate through `uq_player_team_membership_one_current`.

No application fix was made.

Worker and remaining lifecycle verification stop here until a separate implementation fix plan
is approved.
