# Squad Auto Sync — Real Docker Worker Crash/Restart Recovery

**Verification date:** 2026-12-07  
**Mode:** Isolated Docker runtime verification; fake Provider only  
**Verdict:** **PASS**

## Executive summary

The actual application Worker was killed while the fake Provider was blocked and the target Team had a committed `RUNNING` claim. The claim remained durable after termination. The same container was restarted through its normal `python worker.py` command; after the lease expired, the Scheduler ran the normal Squad Auto Sync path, recovered the stale claim, and acquired a new owner/token. The old owner/token failed the repository's claim validation. Releasing the second fake Provider request completed persistence with one successful generation, one Player, and one current membership.

No Production service, database, or Redis instance was used or changed. The live two-Worker race was not repeated.

## 1. Pre-verification audit

The existing [Worker runtime verification report](./PLAYER_SQUAD_AUTO_SYNC_WORKER_RUNTIME_VERIFICATION_REPORT.md) marked Docker crash/restart recovery as blocked because the earlier kill occurred after `SUCCESS`, and no restart recovery cycle was observed.

Current code path inspected before execution:

| Path and function | Relevant behavior |
|---|---|
| `worker.py:16` — `run_worker()` | Starts the dedicated scheduler service and waits for shutdown. |
| `scheduler_service.py:13` — `start_scheduler()` | Starts the shared `LiveUpdateScheduler`. |
| `app/services/scheduler.py:665` — `start()` | Registers the `sync_squad_auto` interval job. |
| `app/services/scheduler.py:525` — `_sync_squad_auto_job()` | Acquires the global advisory lock and dispatches `SquadAutoSyncService.run_batch()`. |
| `app/services/squad_auto_sync_service.py:433` — `run_batch()` | Runs lease recovery, selects eligible Teams, claims each Team, marks it running, calls the Provider, and persists the resulting snapshot. |
| `app/repositories/team_squad_sync_state_repository.py:111` — `recover_expired_leases()` | Selects expired `CLAIMED`/`RUNNING`/`COMMITTING` rows under row lock and resets them to `PENDING`, clearing lease ownership and token. |
| `app/repositories/team_squad_sync_state_repository.py:134` — `claim_team()` | Locks the state row and assigns a new owner, token, and lease. |
| `app/repositories/team_squad_sync_state_repository.py:172` — `validate_claim()` | Rejects mismatched owner/token, expired leases, and generation mismatches. |
| `app/repositories/team_squad_sync_state_repository.py:203` — `mark_running()` | Validates the claim before transitioning it to `RUNNING`. |
| `app/providers/player_provider.py:24` — `collect_team_squad()` | Provider boundary called after the durable claim is marked running. |

The temporary runtime observer wrapped `recover_expired_leases()` only to record its return count and timestamp; it called the original repository method. The Provider boundary was replaced at runtime by a local barrier that never made network requests. No application source or Scheduler configuration was edited.

## 2. Environment and isolation

| Item | Evidence |
|---|---|
| Git revision | `767774d0081eefd4432f8cecdcf97aff8d384765` |
| Worker image | `fover_backend-worker:latest`, `sha256:32b3028f3212f30943664886f83e26926c7cb379cb5943575e33157615dcf2de` |
| Worker container | `d7a7aa1a959b0c1524dee3f4321be70eae8477cd3bd1ee531031b226e4762a05` |
| PostgreSQL container | `fover_match_test-postgres-1` (`postgres:15-alpine`) |
| Redis container | `fover_match_test-redis-1` (`redis:7-alpine`) |
| Database | `fover_match_test`; Alembic revision `20261202_squad_auto_sync` |
| Redis | `test-redis`, DB 15 |
| Worker network | `fover_squad_crash_20261207`; Docker reported `Internal=true`. Worker was attached only to this network. |
| Worker process | `python worker.py`; actual image command and Scheduler startup path |
| Test settings | `APP_ENV=test`, Squad Auto Sync enabled, 60-second scheduler interval, 30-second lease |

Host and Worker image SHA256 values matched for all relevant files:

| File | SHA256 |
|---|---|
| `app/services/squad_auto_sync_service.py` | `c2c5860b65da1eba202a9fcb364684e70dacb08dab6dd7881bbf35f4127f308b` |
| `app/repositories/team_squad_sync_state_repository.py` | `de0f031e39250919670242cf6d1a68610054f65807ce9702693c86a77b0bfbd0` |
| `app/services/scheduler.py` | `6356399af7a8a0f525699c6b3bbca2942ce547f306d5de039de6016618b982af` |
| `worker.py` | `0a9ca7b6b23f4fea8d031caf3ab9b710710df1881091ee82d400c5a730d6d4ea` |

The local `.env` targets `fover_db` and Redis DB 0; it was not used. Worker settings explicitly targeted the isolated database and Redis DB 15. The Worker had no external network route, and the fake Provider recorded both requests at its barrier. No API-Football request was sent. No migration was run.

The worktree already contained unrelated tracked and untracked changes at the start; these were preserved.

## 3. Crash and recovery evidence

Test fixture: Team `38` (`provider_id=999990000102`), isolated League `19`, with one eligible current season. The lease was configured for 30 seconds.

| UTC timestamp | Event and evidence |
|---|---|
| `07:22:14.215301` | Fake Provider request 1 entered and blocked. |
| `07:22:14.338622` | Pre-kill PostgreSQL state: `RUNNING`; owner `squad-auto-sync:b4207a70-b167-46de-883e-cfb00094d206`; token `9fd224ee-3b35-42e8-9964-dd414dfa627b`; lease expiry `07:22:44.163829`; generation `0`. |
| `07:22:14.341222` | `docker kill` executed against the exact Worker container ID above. |
| `07:22:14.402586` | Container exited with code `137`, `OOMKilled=false`. |
| Immediately after kill | PostgreSQL still showed the same `RUNNING` status, owner, token, expiry, and generation. Fake Player count and Team membership count were both `0`. |
| `07:22:36.935678` | The same stopped container was started again; Docker reported it running with the same image and `python worker.py` command. |
| `07:23:38.579254` | Runtime observer recorded `lease_recovery_completed`, `recovered=1`, after the original lease expiry. This call invoked the original repository recovery method. |
| `07:23:38.624144` | Fake Provider request 2 entered and blocked. PostgreSQL showed a new `RUNNING` owner `squad-auto-sync:15d2f780-a0c3-4bdf-9921-113d7bbf59bd`, token `d2f9e023-3047-4ff2-80ca-00b03efcad09`, and expiry `07:24:08.571997`; both owner and token differed from the killed claim. |
| Before release | Called the real `TeamSquadSyncStateRepository.validate_claim()` with the old owner/token while the new claim was running. It returned `None` (`stale_owner_token_valid=False`); no database state was changed by this check. |
| `07:23:54.548174` | Released fake Provider request 2. |
| `07:23:54.594702` | Final Team state: `SUCCESS`, outcome `SUCCESS_COMPLETE`, generation `1`, complete Player count `1`; owner, token, and lease were `NULL`. |

Relevant Worker logs confirmed Scheduler registration and `sync_squad_auto` dispatch, acquisition/release of the Squad global advisory lock, the Team persistence resource lock, and successful job completion.

## 4. Persistence and integrity

Before cleanup, PostgreSQL showed:

- Sync state: `SUCCESS`, `successful_generation=1`, `last_complete_player_count=1`, `last_attempt_outcome=SUCCESS_COMPLETE`.
- No remaining claim owner, token, or lease.
- Exactly one fake Player row for provider ID `999990000001`.
- Exactly one membership for Team `38`; it was current and had `last_seen_generation=1`.
- One distinct Player across that membership; no duplicate membership was present.
- No active `CLAIMED`/`RUNNING`/`COMMITTING` claim remained for the test Team.
- Redis DB 15 remained empty (`DBSIZE=0`).

## 5. Cleanup and Production safety

Removed only the verification-created Team, League, allowed-League link, LeagueSeason, sync-state row, fake Player, and membership. Post-cleanup queries returned zero for each verification identity. The pre-existing test League `16` (`Live Crash E2E League`) remained present and was not modified.

The temporary test database role was dropped. The Worker, isolated PostgreSQL/Redis containers, internal test network, and runtime harness files were removed. The existing `fover_match_test_postgres_data` volume was retained; it was not deleted or recreated. Redis DB 15 was verified empty before its disposable container was removed.

No Production service, database, Redis, migration, or Provider API was connected to or changed. The local `.env` was inspected only to identify its database and Redis targets; its Production database URL was not used or modified.

At the final Docker listing, separate `fover_*` service containers were running although no containers were running in the initial inventory. This environment may be shared; their startup was not attributed to this verification. They were not inspected, connected to, or modified.

After all success assertions, Docker cleanup of the idle Worker also ended that disposable container with exit code `137` (`OOMKilled=false`). This happened after the verified recovery and persistence, not during the in-flight crash test; the container was removed. It does not change the crash/recovery result.

## 6. Final verdict

**PASS**

The deterministic Provider barrier, durable in-flight claim, unexpected Docker termination, same-container restart, normal expired-lease recovery, new claim acquisition, stale-token rejection, and single successful persistence were all observed. The live two-Worker race was not repeated.
