# FOVER PT-L1 - Test Preservation Report

## A. Initial Git State

- Branch: `old-working`
- Initial status: existing modifications were present in application source, unit tests, migrations,
  scripts, and documentation.
- Existing user changes were preserved. No reset, checkout, blanket revert, commit, or push was used.
- The initial worktree was not clean.
- The two target PostgreSQL test files were present but untracked and ignored.

## B. Test File Inspection

### File A

`tests/test_player_team_transfer_full_service_postgresql.py`

VERIFIED:

- File exists and contains four asynchronous full-service PostgreSQL tests.
- Covers direct A -> B confirmation.
- Covers A -> B -> C lifecycle behavior.
- Covers A -> B -> A reappearance behavior.
- Covers Team B first followed by Team A omissions.
- Direct lifecycle assertions verify confirmed evidence, exactly one current membership,
  expected historical membership count, and expected current Team.
- Cleanup is scoped to created evidence, memberships, sync state, Players, and Teams.

Safety findings:

- Requires `TRANSFER_AUDIT_TEST_DATABASE_URL`.
- Runtime URL validation requires database name `fover_transfer_audit_test`.
- No hardcoded Production URL or credential was found.
- No migration, container, or worker restart logic is present.
- Tests have no `xfail` or disabled isolation guard.
- Skipped execution only occurs when the transfer audit environment variable is missing.

### File B

`tests/test_player_team_transfer_concurrency_postgresql.py`

VERIFIED:

- File exists and contains five asynchronous PostgreSQL concurrency tests.
- Covers duplicate PENDING evidence serialization.
- Covers concurrent identical complete snapshots.
- Covers concurrent differing snapshots.
- Covers concurrent identical empty snapshots.
- Covers controlled transaction rollback and retry.
- Concurrency tests use `asyncio.gather`, barriers, separate transactions, and scoped cleanup.
- Cleanup is limited to test Player, Team, evidence, memberships, and sync state.

Safety findings:

- Requires `TRANSFER_AUDIT_TEST_DATABASE_URL`.
- Runtime URL validation requires database name `fover_transfer_audit_test`.
- No hardcoded Production URL or credential was found.
- No migration, container, or worker restart logic is present.
- No destructive SQL against an unspecified database was found.
- Tests have no `xfail` or disabled isolation guard.
- Skipped execution only occurs when the transfer audit environment variable is missing.

## C. Git Ignore Analysis

- Original rule: `tests/*`
- The parent `tests/` directory is already unignored by `!tests/`, so no parent-directory exception
  was required.
- Exact additions:

  ```gitignore
  !tests/test_player_team_transfer_full_service_postgresql.py
  !tests/test_player_team_transfer_concurrency_postgresql.py
  ```

These exceptions are narrow and preserve the existing broad rule for every unrelated test file.

## D. Git Tracking Verification

- Lifecycle test: staged and present in the Git index.
- Concurrency test: staged and present in the Git index.
- `git check-ignore` reports both files as matching explicit negation exceptions, not ignore rules.
- `git ls-files --error-unmatch` confirms both target files are indexed.
- Exactly three files are staged:
  - `.gitignore`
  - `tests/test_player_team_transfer_full_service_postgresql.py`
  - `tests/test_player_team_transfer_concurrency_postgresql.py`
- `git diff --cached --check` reports one existing whitespace limitation:
  `tests/test_player_team_transfer_concurrency_postgresql.py:714: new blank line at EOF`.
  No test logic was changed to remove it.
- No unrelated file is staged.

## E. Safety Verification

- Application source changes: **NO NEW CHANGES**
- Database changes: **NO**
- Migration changes: **NO**
- Docker changes: **NO**
- Production changes: **NO**
- PostgreSQL tests executed: **NO**
- Git commit created: **NO**
- Git push performed: **NO**

Existing unstaged application, test, migration, and documentation changes were left untouched.

## F. Final Verdict

**PASS WITH LIMITATIONS**

VERIFIED:

- Both target test files are safely added to the Git index.
- Only `.gitignore` and the two approved test files are staged.
- The existing broad `tests/*` rule remains in place.
- No application, database, migration, Docker, Worker, Scheduler, Production, commit, or push operation
  was performed.

NOT VERIFIED:

- PostgreSQL test execution was intentionally not performed.
- The staged concurrency test has an EOF blank-line whitespace warning.
