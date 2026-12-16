# PT-L1 Test Credential Recovery Audit

**Report date:** 2026-12-14
**Mode:** Read-only credential recovery audit
**Final verdict:** **CREDENTIAL ROTATION APPROVAL REQUIRED**

## 1. Objective

Determine whether the PT-L1 test credential blocker can be resolved from
existing authorized test credential sources without creating or rotating any
credential.

No pytest command was run. No password was created or rotated. No role,
permission, database, container, volume, source, migration, or Git state was
changed.

## 2. Credential Sources Inspected

The following authorized sources were inspected:

- Process environment variables.
- User environment variables.
- Machine environment variables.
- Windows Credential Manager target names.
- Existing local test configuration file names and `.env.example` variable
  names.
- Dedicated test container configuration variable names.
- Existing test setup documentation.
- `isolated_test_guard.py`.
- `docker-compose.match-test.yml`.

The production `.env` file was not inspected or used.

### Credential Manager

Windows Credential Manager was accessible. Its relevant target-name scan found
only:

- staging database-backup encryption;
- staging asset-backup encryption.

No Fover test PostgreSQL or Redis credential target was found.

### Local test configuration

The repository contains:

- `.env`
- `.env.example`

The production `.env` file was not read. `.env.example` contains variable
names for `APP_ENV`, `DATABASE_URL`, `REDIS_URL`, scheduler settings, and
other application settings, but no audit database URL names.

No dedicated test-specific `.env` file was found.

### Dedicated test container configuration

The dedicated test container configuration contains:

- `POSTGRES_DB`
- `POSTGRES_USER`
- `POSTGRES_PASSWORD`

The container's `POSTGRES_PASSWORD` is the bootstrap-role credential for
`fover_match_test`. It is not the audit-role password.

The audit-role passwords are not present in the container configuration.

## 3. Required Variable Status

The current process, User, and Machine environment variables were checked
without printing values.

| Required variable | Status |
|---|---|
| `APP_ENV` | UNSET |
| `DATABASE_URL` | UNSET |
| `TRANSFER_AUDIT_TEST_DATABASE_URL` | UNSET |
| `INJURY_AUD02_TEST_DATABASE_URL` | UNSET |
| `REDIS_URL` | UNSET |
| `TEST_POSTGRES_PASSWORD` | UNSET |

The test guard also requires:

- `TEST_DATABASE_URL` to be unset;
- `SCHEDULER_ENABLED=false` or `0`;
- `SQUAD_AUTO_SYNC_ENABLED=false` or `0`.

Those three process variables were also unset.

`TEST_POSTGRES_PASSWORD` is not an `isolated_test_guard.py` requirement. It
is a Compose interpolation variable used when creating the container.
The current container is already running.

## 4. Existing Credential Recovery

### Primary test database credential

The dedicated container's `POSTGRES_PASSWORD` was recovered in memory from
the authorized test container configuration.

It was used only for a live read-only host connection to:

- host `127.0.0.1`;
- port `55432`;
- database `fover_match_test`;
- role `fover_match_test`.

The connection verified:

```text
current_database = fover_match_test
current_user = fover_match_test
server_port = 5432
database_owner = fover_match_test
```

The secret was not printed, written to source, written to a report, or
retained after the verification process.

### Audit-role credentials

The existing approved audit-role passwords could not be recovered.

The prior setup documentation explicitly states that:

- distinct random passwords were used for audit-role provisioning;
- the temporary DPAPI-protected session file was removed;
- the test-role passwords were not retained.

The dedicated container configuration contains only the bootstrap-role
password. Windows Credential Manager has no relevant test credential target.
No other approved secret store contains a recoverable audit-role credential.

Therefore:

- `fover_transfer_audit_test` password: unavailable;
- `fover_injury_audit_test` password: unavailable.

Both are required by `isolated_test_guard.py`, even for PT-L1-only test
scope, because the guard verifies both audit database URLs at plugin startup.

## 5. Credential Identity Verification

### Primary test credential

Verified:

- intended test role: `fover_match_test`;
- intended test database: `fover_match_test`;
- dedicated test host: `127.0.0.1`;
- dedicated test port: `55432`;
- server-side port: `5432`;
- database owner: `fover_match_test`.

The primary test credential is not a Production credential.

### Audit-role credentials

No audit-role plaintext credential was available to verify.

The current database catalog confirms:

- `fover_transfer_audit_test` owns
  `fover_transfer_audit_test`;
- `fover_injury_audit_test` owns
  `fover_injury_audit_test`;
- both audit roles are non-superuser, non-createdb, non-createrole,
  non-replication, and non-bypass-RLS.

The audit-role password hashes exist, but hashes cannot establish the
plaintext credential that a test URL requires.

## 6. Database and Redis Isolation

### PostgreSQL

The dedicated test container is:

- Compose project `fover_match_test`;
- service `postgres`;
- loopback host `127.0.0.1`;
- host port `55432`;
- server port `5432`;
- separate from the Production `fover_backend` Compose project.

The test databases are:

- `fover_match_test`;
- `fover_transfer_audit_test`;
- `fover_injury_audit_test`.

The transfer audit database is currently at
`20261213_pt_l1_snapshot`, has the digest columns/check, and has the existing
unique current-membership index.

The database was empty at inspection time.

### Audit-role database scope

The `fover_transfer_audit_test` role has:

- database owner privileges on `fover_transfer_audit_test`;
- restricted role flags;
- database-level CONNECT/TEMPORARY privileges on unrelated test databases
  through PUBLIC grants;
- no CREATE privilege on unrelated test databases.

The strict isolation requirement that the audit role cannot access unrelated
databases is therefore **not fully proven**. The test container does not
contain a Production database, but the role can connect to unrelated test
databases.

This permission-scope issue requires separate approval before role permission
changes.

### Redis

The dedicated test Redis container is:

- Compose project `fover_match_test`;
- loopback host `127.0.0.1`;
- host port `56379`;
- database index `15`.

Read-only Redis verification returned:

```text
PING => PONG
DB 15 keyspace => no populated keyspace
```

The current process has no `REDIS_URL`, so effective application Redis client
configuration was not established.

## 7. Test Guard Readiness

`isolated_test_guard.py` was source-inspected but not invoked.

The guard requires all of the following:

- `APP_ENV=test`;
- `DATABASE_URL` targeting `fover_match_test`;
- `TRANSFER_AUDIT_TEST_DATABASE_URL` targeting
  `fover_transfer_audit_test`;
- `INJURY_AUD02_TEST_DATABASE_URL` targeting
  `fover_injury_audit_test`;
- `REDIS_URL` targeting `127.0.0.1:56379/15`;
- scheduler flags disabled;
- `TEST_DATABASE_URL` unset.

The primary test credential was recovered and verified. The audit-role
credentials were not recovered. The required process variables remain unset.

Test guard readiness is therefore **BLOCKED**.

## 8. Existing Credentials Recovered

**Partial recovery only.**

Recovered:

- the dedicated `fover_match_test` bootstrap credential from the authorized
  test container configuration.

Not recovered:

- `fover_transfer_audit_test` plaintext password;
- `fover_injury_audit_test` plaintext password.

No existing approved credential source contains the missing audit-role
passwords.

## 9. Remaining Blockers

1. `TRANSFER_AUDIT_TEST_DATABASE_URL` is unset and its password is unavailable.
2. `INJURY_AUD02_TEST_DATABASE_URL` is unset and its password is unavailable.
3. `APP_ENV`, `DATABASE_URL`, `REDIS_URL`, and scheduler flags remain unset.
4. The test guard requires both audit database URLs, even for PT-L1 scope.
5. The audit-role database permission scope is not fully restricted to its
   own database.
6. No approved secure secret store entry exists for the audit roles.

## 10. Credential Rotation Proposal

Credential rotation requires separate approval.

### Roles

Reuse the existing restricted roles:

- `fover_transfer_audit_test`;
- `fover_injury_audit_test`.

Do not rotate or change the primary `fover_match_test` bootstrap credential
unless separately approved.

### Required permissions

For each audit role:

- non-superuser;
- non-createdb;
- non-createrole;
- non-replication;
- non-bypass-RLS;
- database owner of its dedicated audit database;
- CONNECT, CREATE, and TEMPORARY on its dedicated database;
- USAGE and CREATE on the `public` schema;
- DML and sequence privileges required by the test fixtures.

Before test execution, separately approve whether to revoke PUBLIC
CONNECT/TEMPORARY on unrelated test databases and grant only the dedicated
database privileges required by the guard.

### Secure credential storage

Store each new plaintext password only in an approved DPAPI-protected local
secret store, such as a separate Windows Credential Manager generic target
for each audit role.

Do not store the password in:

- source code;
- Git-tracked files;
- documentation;
- `.env`;
- command-line arguments.

### Secure pytest injection

The approved execution shell should retrieve each secret in memory and set
process-only variables:

- `TRANSFER_AUDIT_TEST_DATABASE_URL`;
- `INJURY_AUD02_TEST_DATABASE_URL`;
- `DATABASE_URL`;
- `REDIS_URL`;
- `APP_ENV`;
- scheduler flags.

The URL must be constructed in memory. The secret must not be printed.
The pytest process must run in the same process environment.

### Old credential invalidation

After the new password is accepted:

1. Confirm the new password can connect to the intended audit database and
   role.
2. Confirm the old password fails.
3. Remove the old secret-store entry.
4. Preserve the test database and schema.

No old-password invalidation is authorized by this audit.

### Production/shared database protection

Before rotation:

- verify the dedicated Compose project and loopback host/port;
- verify database owner and role flags;
- verify no Production database exists in the test container;
- verify test Redis DB 15;
- verify `TEST_DATABASE_URL` is unset;
- verify no Production `.env` is read.

After rotation:

- run the test guard;
- verify database identity and role flags;
- verify the audit role's database privilege scope;
- verify Redis DB 15;
- run no pytest until a separate test approval is granted.

## 11. Changes Made

No change was made.

No credential was created or rotated.
No environment variable was set permanently.
No role or permission was changed.
No database or container was changed.
No source, migration, Git state, or test was changed.

The recovered primary test credential was used only in memory and removed
after verification.

## 12. Final Disposition

**CREDENTIAL ROTATION APPROVAL REQUIRED**

The primary `fover_match_test` credential was recovered safely from the
dedicated test container configuration and verified against the intended
isolated test database.

The `fover_transfer_audit_test` and `fover_injury_audit_test` plaintext
passwords could not be recovered. The test guard requires both audit URLs,
even for PT-L1 scope. The existing audit roles can be reused, but password
rotation and separate permission-scope approval are required.

No pytest test was executed.
