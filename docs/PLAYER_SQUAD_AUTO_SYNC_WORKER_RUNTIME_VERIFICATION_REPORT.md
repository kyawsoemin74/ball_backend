# Player Squad Auto Sync — Live Worker Runtime Verification Report

**Verification date:** 2026-12-07
**Mode:** Verification-only, isolated Docker test Workers
**Production containers modified:** No
**Source or test files modified:** No source changes; temporary runtime-only
files were removed after verification

## A. Executive Summary

The live two-Worker race passed:

- two separate application `worker.py` containers started;
- both used `fover_match_test` and Redis DB 15;
- both used the actual Scheduler and Squad Auto Sync dispatch;
- one Worker acquired the global Squad lock and Team claim;
- the other Worker observed global-lock contention and did not persist;
- final state was `SUCCESS`, generation 1, exactly one membership.

Real Docker Worker crash/restart recovery is **BLOCKED**:

- a dedicated Worker container was unexpectedly terminated with exit code 137;
- the claim observed after the termination had already reached `SUCCESS`
  instead of remaining `RUNNING`;
- no subsequent container restart/recovery cycle was verified;
- a later crash attempt could not capture `RUNNING` before fake Provider
  completion.

**Final verdict: PASS WITH LIMITATIONS**

## B. Environment and Safety

### Application containers

Production/application containers were not modified or restarted:

- `fover_api`
- `fover_worker`
- `fover_postgres`
- `fover_redis`

### Dedicated live race Worker containers

Live race containers:

| Worker | Container ID | Image | Status |
|---|---|---|---|
| A | `9baebf9dfcb255c3987212c839f3ff1b82b4436f418a8beaa589c12e2eebc80e` | `sha256:32b3028f3212f30943664886f83e26926c7cb379cb5943575e33157615dcf2de` | stopped/removed after race |
| B | `33c90a36e0f74d902a76555f5528e4ee5e4d052b5939bcc081b7c13b199820f2` | `sha256:32b3028f3212f30943664886f83e26926c7cb379cb5943575e33157615dcf2de` | stopped/removed after race |

Both containers:

- ran `python worker.py`;
- used `APP_ENV=test`;
- used `SCHEDULER_ENABLED=true`;
- used `SQUAD_AUTO_SYNC_ENABLED=true`;
- used `SQUAD_AUTO_SYNC_JOB_INTERVAL_SECONDS=60`;
- used `SQUAD_AUTO_SYNC_LEASE_SECONDS=30`;
- used a runtime-only fake Provider with a 5-second delay;
- used the same isolated PostgreSQL database;
- used the same Redis DB 15.

Dedicated test database:

```text
database=fover_match_test
role=fover_match_test
port=55432
Alembic revision=20261202_squad_auto_sync
```

Dedicated Redis:

```text
host=127.0.0.1
port=56379
database=15
```

No Production database or Redis instance was used.

### Source/image parity

Relevant files matched host and running Worker container SHA256:

| File | Match |
|---|---|
| `app/services/squad_auto_sync_service.py` | YES |
| `app/repositories/team_squad_sync_state_repository.py` | YES |
| `app/services/resource_lock.py` | YES |
| `app/services/scheduler.py` | YES |
| `app/monitoring.py` | YES |
| `worker.py` | YES |

The fake Provider was loaded through a runtime-only `PYTHONPATH` helper in
the verification session. It was not added to repository source.

## C. Live Two-Worker Race Results

### Setup

One disposable eligible Team was seeded:

```text
Team ID=34
Provider ID=998000003
initial sync_status=PENDING
successful_generation=0
```

Both dedicated Workers started the actual application entrypoint and
registered the `sync_squad_auto` APScheduler job.

### Worker A evidence

Worker A logs showed:

- scheduler start;
- `sync_squad_auto` job dispatch;
- `SCHEDULER_ADVISORY_LOCK_ACQUIRED lock_key=9342005`;
- Team resource lock:
  `fover:sync:player_squad_photo:34`;
- Player membership resource lock;
- successful job completion;
- `SCHEDULER_JOB_COMPLETED job=sync_squad_auto result={'success': True}`.

### Worker B evidence

Worker B logs showed:

- scheduler start;
- `sync_squad_auto` job dispatch;
- `SQUAD_AUTO_SYNC_SKIPPED reason=global_lock_not_acquired`;
- no duplicate persistence path.

### Claim evidence

Final database state:

```text
Team 34 sync_status=SUCCESS
successful_generation=1
lease_owner=NULL
claim_token=NULL
```

Membership evidence:

```text
membership_rows=1
current_rows=1
```

### Duplicate detection

Final result:

- exactly one current membership;
- exactly one successful generation advance;
- no duplicate claim owner;
- no duplicate snapshot row.

**Live two-Worker race result: PASS**

The race used two actual application Worker containers and the real
APScheduler/lock/claim/service path.

## D. Real Worker Crash/Restart Results

### Initial crash attempt

Worker A was unexpectedly killed with:

```text
docker kill fover_squad_worker_a
exit code=137
exit OOMKilled=false
```

Immediately after the kill, Team 35 had already reached:

```text
sync_status=SUCCESS
successful_generation=1
lease_owner=NULL
claim_token=NULL
```

Therefore this kill was not during an in-flight `RUNNING` claim.

### Long-delay crash rerun

A separate crash configuration used:

- 60-second fake Provider delay;
- 120-second lease;
- a sole crash candidate Team 36.

The claim did not remain observable at `RUNNING` before it reached success
during polling. The 60-second fake provider delay was not sufficiently
intercepted by the runtime-only patch for this container configuration.

### Container restart

No Worker container was restarted after an interrupted `RUNNING` claim.

### Recovery result

Because no real container interruption occurred while the database row remained
`RUNNING`, the normal application recovery mechanism was not executed for a
live crash/restart event.

The repository's lease recovery behavior was separately verified in prior
Docker/runtime work:

```text
expired RUNNING -> PENDING
lease_owner=NULL
claim_token=NULL
```

This source/repository evidence is not a substitute for a real crashed
application Worker container.

**Real Docker crash/restart result: BLOCKED**

## E. Data Integrity and Cleanup

Final disposable database verification:

```text
teams=0
team_squad_sync_state=0
players=0
player_team_memberships=0
```

Redis DB 15:

```text
DBSIZE=0
```

Dedicated test Worker containers were stopped and removed:

- `fover_squad_worker_a`
- `fover_squad_worker_b`

Temporary runtime and seed helpers were removed.
No Production containers, database rows, Redis keys, migrations, or source
files were changed.

## F. Limitations

1. The live race did not include real Provider HTTP traffic.
2. The live race used the runtime-only fake Provider patch.
3. No real live stale Worker persisted concurrently after a newer successful
   snapshot.
4. The unexpected container kill occurred after the claim had already reached
   success.
5. The longer fake delay did not keep the later crash candidate visibly in
   `RUNNING`.
6. The Worker was not restarted after an actual interrupted `RUNNING` claim.
7. Normal application lease recovery was not observed in a live container
   restart cycle.

## G. Final Verdict

**PASS WITH LIMITATIONS**

- Live Two-Worker Race: **PASS**
- Real Docker Worker Crash/Restart: **BLOCKED**

The live race passed with actual separate Docker Worker containers and
PostgreSQL duplicate/ownership evidence.

Crash/restart remains blocked because no interrupted container was observed
while a durable `RUNNING` claim existed and subsequently restarted for normal
application recovery.
