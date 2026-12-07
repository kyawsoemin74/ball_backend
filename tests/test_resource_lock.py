import asyncio
import os
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

import app.services.resource_lock as resource_lock
import app.services.squad_auto_sync_service as squad_auto_sync_module
from app.core.config import settings
from app.services.resource_lock import (
    ResourceLockAcquisitionError,
    acquire_resource_lock,
    build_resource_identity,
    run_with_resource_lock,
)
from app.services.squad_auto_sync_service import SquadAutoSyncService
from app.repositories.team_squad_sync_state_repository import (
    TeamSquadSyncStateRepository,
)


class FakeResult:
    def __init__(self, acquired):
        self.acquired = acquired

    def scalar_one(self):
        return self.acquired


class FakeDB:
    def __init__(self, acquired=True):
        self.acquired = acquired
        self.queries = []
        self.commit_calls = 0
        self.rollback_calls = 0

    async def execute(self, statement, params):
        self.queries.append((str(statement), params))
        if "pg_try_advisory_xact_lock" in str(statement):
            return FakeResult(self.acquired)
        return FakeResult(True)

    async def commit(self):
        self.commit_calls += 1

    async def rollback(self):
        self.rollback_calls += 1


class FailingResult:
    def scalar_one(self):
        raise RuntimeError("result unavailable")


def test_fixture_query_identity_is_exact_and_normalized():
    assert build_resource_identity("FIXTURE_QUERY", "GLOBAL") == "fover:sync:fixture_query:global"


def test_fixture_query_identity_does_not_create_surrogate_scopes():
    identity = build_resource_identity("fixture_query", "global")

    assert identity == "fover:sync:fixture_query:global"
    assert "daily" not in identity
    assert "season" not in identity
    assert "live" not in identity
    assert "repair" not in identity


def test_resource_identity_is_deterministic_and_match_identity_remains_compatible():
    assert build_resource_identity("fixture_query", "global") == build_resource_identity("FIXTURE_QUERY", "GLOBAL")
    assert build_resource_identity("match", 501) == "fover:sync:match:501"


def test_acquisition_uses_hashtextextended_with_canonical_identity():
    db = FakeDB()

    handle = asyncio.run(acquire_resource_lock(db, "FIXTURE_QUERY", "GLOBAL"))

    assert handle is not None
    assert "hashtextextended" in db.queries[0][0]
    assert db.queries[0][1] == {"lock_identity": "fover:sync:fixture_query:global"}


def test_blocking_acquisition_waits_with_transaction_scoped_lock():
    db = FakeDB(acquired=False)

    handle = asyncio.run(
        acquire_resource_lock(db, "player", "api-football:7", blocking=True)
    )

    assert handle is not None
    assert len(db.queries) == 1
    assert "pg_advisory_xact_lock(" in db.queries[0][0]
    assert "pg_try_advisory_xact_lock(" not in db.queries[0][0]
    assert db.queries[0][1] == {"lock_identity": "fover:sync:player:api-football:7"}
    assert db.commit_calls == 0
    assert db.rollback_calls == 0


def test_contended_lock_returns_none_without_business_transaction_calls():
    db = FakeDB(acquired=False)

    handle = asyncio.run(acquire_resource_lock(db, "fixture_query", "global"))

    assert handle is None
    assert db.commit_calls == 0
    assert db.rollback_calls == 0


def test_run_with_resource_lock_does_not_execute_after_contention():
    db = FakeDB(acquired=False)
    calls = []

    async def operation():
        calls.append("operation")

    locked, result = asyncio.run(
        run_with_resource_lock(db, "fixture_query", "global", operation)
    )

    assert (locked, result) == (False, None)
    assert calls == []


def test_missing_execute_interface_fails_closed():
    calls = []

    async def operation():
        calls.append("operation")

    with pytest.raises(ResourceLockAcquisitionError) as error:
        asyncio.run(run_with_resource_lock(object(), "odds", 100, operation))

    assert isinstance(error.value.__cause__, TypeError)
    assert calls == []


def test_sql_execution_failure_is_not_contention():
    original_error = RuntimeError("database unavailable")

    class FailingDB(FakeDB):
        async def execute(self, _statement, _params):
            raise original_error

    calls = []

    async def operation():
        calls.append("operation")

    with pytest.raises(ResourceLockAcquisitionError) as error:
        asyncio.run(
            run_with_resource_lock(FailingDB(), "odds", 100, operation)
        )

    assert error.value.__cause__ is original_error
    assert calls == []


def test_result_reading_failure_is_not_contention():
    class FailingDB(FakeDB):
        async def execute(self, _statement, _params):
            return FailingResult()

    calls = []

    async def operation():
        calls.append("operation")

    with pytest.raises(ResourceLockAcquisitionError) as error:
        asyncio.run(
            run_with_resource_lock(FailingDB(), "odds", 100, operation)
        )

    assert isinstance(error.value.__cause__, RuntimeError)
    assert calls == []


def test_non_boolean_lock_result_is_not_contention():
    class InvalidResultDB(FakeDB):
        async def execute(self, _statement, _params):
            return FakeResult(None)

    with pytest.raises(ResourceLockAcquisitionError) as error:
        asyncio.run(acquire_resource_lock(InvalidResultDB(), "odds", 100))

    assert isinstance(error.value.__cause__, TypeError)


def test_cancelled_acquisition_propagates_without_running_operation():
    async def probe():
        execute_started = asyncio.Event()
        operation_calls = []

        class CancelledDB:
            async def execute(self, _statement, _params):
                execute_started.set()
                await asyncio.Event().wait()

        async def operation():
            operation_calls.append(True)

        task = asyncio.create_task(
            run_with_resource_lock(
                CancelledDB(),
                "fixture_query",
                "global",
                operation,
            )
        )
        await execute_started.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

        assert operation_calls == []

    asyncio.run(probe())


def test_transaction_lock_releases_after_successful_operation():
    db = FakeDB()
    calls = []

    async def operation():
        calls.append("operation")
        return "ok"

    locked, result = asyncio.run(run_with_resource_lock(db, "fixture_query", "global", operation))

    assert locked is True
    assert result == "ok"
    assert calls == ["operation"]
    assert any("pg_try_advisory_xact_lock" in query for query, _ in db.queries)


def test_callback_exception_propagates_and_scope_exit_runs(monkeypatch):
    db = FakeDB()
    scope_exits = []

    async def record_scope_exit(handle):
        scope_exits.append(handle.lock_key)

    monkeypatch.setattr(resource_lock, "release_resource_lock", record_scope_exit)

    async def operation():
        raise RuntimeError("sync failed")

    with pytest.raises(RuntimeError, match="sync failed"):
        asyncio.run(run_with_resource_lock(db, "fixture_query", "global", operation))

    assert any("pg_try_advisory_xact_lock" in query for query, _ in db.queries)
    assert scope_exits == ["fover:sync:fixture_query:global"]


def test_cancelled_callback_runs_scope_exit(monkeypatch):
    db = FakeDB()
    scope_exits = []

    async def record_scope_exit(handle):
        scope_exits.append(handle.lock_key)

    monkeypatch.setattr(resource_lock, "release_resource_lock", record_scope_exit)

    async def probe():
        entered = asyncio.Event()

        async def operation():
            entered.set()
            await asyncio.Event().wait()

        task = asyncio.create_task(
            run_with_resource_lock(db, "fixture_query", "global", operation)
        )
        await entered.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(probe())
    assert scope_exits == ["fover:sync:fixture_query:global"]


def test_lock_abstraction_does_not_own_business_transaction():
    db = FakeDB()

    async def operation():
        return "ok"

    asyncio.run(run_with_resource_lock(db, "fixture_query", "global", operation))

    assert db.commit_calls == 0
    assert db.rollback_calls == 0


def test_concurrent_resource_lock_attempt_runs_only_one_operation():
    lock_state = {"held": False}
    first_entered = asyncio.Event()
    release_first = asyncio.Event()
    second_calls = []

    class ConcurrentDB(FakeDB):
        async def execute(self, statement, params):
            if "pg_try_advisory_xact_lock" in str(statement):
                if lock_state["held"]:
                    self.queries.append((str(statement), params))
                    return FakeResult(False)
                lock_state["held"] = True
                self.queries.append((str(statement), params))
                return FakeResult(True)
            return await super().execute(statement, params)

        async def commit(self):
            self.commit_calls += 1
            lock_state["held"] = False

    async def probe():
        first_db = ConcurrentDB()
        second_db = ConcurrentDB()

        async def first_operation():
            first_entered.set()
            await release_first.wait()
            await first_db.commit()
            return "first"

        async def second_operation():
            second_calls.append(True)
            return "second"

        first_task = asyncio.create_task(
            run_with_resource_lock(
                first_db,
                "fixture_query",
                "global",
                first_operation,
            )
        )
        await first_entered.wait()
        second_result = await run_with_resource_lock(
            second_db,
            "fixture_query",
            "global",
            second_operation,
        )
        release_first.set()
        first_result = await first_task
        return first_result, second_result

    first_result, second_result = asyncio.run(probe())

    assert first_result == (True, "first")
    assert second_result == (False, None)
    assert second_calls == []
    assert lock_state["held"] is False


class FakeBatchLockResult:
    def __init__(self, acquired):
        self.acquired = acquired

    def scalar_one(self):
        return self.acquired


class FakeBatchDB:
    def __init__(self, events, *, lock_acquired=True):
        self.events = events
        self.lock_acquired = lock_acquired

    async def execute(self, statement, _params):
        if "pg_try_advisory_xact_lock" in str(statement):
            self.events.append("lock_acquired" if self.lock_acquired else "lock_contended")
            return FakeBatchLockResult(self.lock_acquired)
        return FakeBatchLockResult(True)

    async def commit(self):
        self.events.append("commit")

    async def rollback(self):
        self.events.append("rollback")

    async def flush(self):
        self.events.append("flush")


class FakeBatchSession:
    def __init__(self, db):
        self.db = db

    async def __aenter__(self):
        return self.db

    async def __aexit__(self, *_exc):
        return False


class FakeBatchStateRepository:
    def __init__(self):
        self.state = SimpleNamespace(
            successful_generation=0,
            sync_status="CLAIMED",
            claim_token=None,
            retry_count=0,
        )

    async def recover_expired_leases(self, _db, *, now):
        return 0

    async def claim_team(self, _db, *, claim_token, **_kwargs):
        self.state.claim_token = str(claim_token)
        self.state.sync_status = "CLAIMED"
        return self.state

    async def mark_running(self, _db, **_kwargs):
        self.state.sync_status = "RUNNING"
        return True

    async def validate_claim(self, _db, **_kwargs):
        return self.state

    async def get_by_team_id(self, _db, _team_id):
        return self.state

    async def record_attempt(self, _db, **values):
        self.state.sync_status = values["sync_status"]
        self.state.retry_count = values["retry_count"]
        return self.state


class FakeBatchTeamRepository:
    def __init__(self):
        self.team = SimpleNamespace(team_id=42, provider_id="4242")

    async def list_squad_auto_sync_candidates(self, _db):
        return [(self.team, None)]

    async def is_squad_auto_sync_eligible(self, _db, _team_id):
        return True

    async def get_by_id(self, _db, _team_id):
        return self.team


async def _append_cache_delete(events):
    events.append("cache_delete")
    return True


def _configure_squad_auto_sync(
    monkeypatch,
    *,
    player_sync_error=None,
    player_sync_result=None,
    provider_snapshot=None,
    lock_acquired=True,
):
    events = []
    db = FakeBatchDB(events, lock_acquired=lock_acquired)
    state_repository = FakeBatchStateRepository()
    team_repository = FakeBatchTeamRepository()

    class FakeProvider:
        async def collect_team_squad(self, provider_team_id):
            assert provider_team_id == 4242
            events.append("provider")
            return provider_snapshot or {
                "outcome": "SUCCESS_COMPLETE",
                "provider_attempt_count": 1,
                "http_status": 200,
            }

    class FakePlayerSync:
        async def sync_team_squad(self, current_db, team_id, *, snapshot):
            assert current_db is db
            assert team_id == 42
            assert snapshot["outcome"] == "SUCCESS_COMPLETE"
            events.append("player_sync")
            if player_sync_error is not None:
                raise player_sync_error
            return player_sync_result or {
                "success": True,
                "outcome": "SUCCESS_COMPLETE",
                "team_id": team_id,
            }

    async def scope_exit(_handle):
        events.append("lock_released")

    monkeypatch.setattr(
        squad_auto_sync_module,
        "async_session",
        lambda: FakeBatchSession(db),
    )
    monkeypatch.setattr(
        squad_auto_sync_module,
        "cache_delete",
        lambda _key: _append_cache_delete(events),
    )
    monkeypatch.setattr(resource_lock, "release_resource_lock", scope_exit)
    monkeypatch.setattr(settings, "SQUAD_AUTO_SYNC_ENABLED", True)
    monkeypatch.setattr(settings, "SQUAD_AUTO_SYNC_BATCH_SIZE", 1)
    monkeypatch.setattr(settings, "SQUAD_AUTO_SYNC_OPERATIONAL_DAILY_CAPACITY", 1)
    service = SquadAutoSyncService(
        team_repository=team_repository,
        squad_state_repository=state_repository,
        player_provider=FakeProvider(),
        player_sync_service=FakePlayerSync(),
    )
    return service, events


def test_auto_sync_fetches_provider_before_persistence_lock_and_commits_before_cache(monkeypatch):
    service, events = _configure_squad_auto_sync(monkeypatch)

    result = asyncio.run(service.run_batch())

    assert result["results"][0]["success"] is True
    assert events.index("provider") < events.index("lock_acquired")
    assert events.index("lock_acquired") < events.index("player_sync")
    assert events.index("player_sync") < events.index("commit", events.index("player_sync"))
    assert events.index("commit", events.index("player_sync")) < events.index("cache_delete")
    assert events.index("cache_delete") < events.index("lock_released")


def test_auto_sync_rolls_back_once_and_releases_lock_after_callback_exception(monkeypatch):
    service, events = _configure_squad_auto_sync(
        monkeypatch,
        player_sync_error=RuntimeError("persistence failed"),
    )

    result = asyncio.run(service.run_batch())

    assert result["results"][0]["success"] is False
    assert result["results"][0]["outcome"] == "FAILED"
    assert events.index("provider") < events.index("lock_acquired")
    assert events.index("lock_acquired") < events.index("player_sync")
    assert events.index("lock_released") < events.index("rollback")
    assert events.count("rollback") == 1
    assert "cache_delete" not in events


def test_auto_sync_lock_contention_skips_provider_and_rolls_back_once(monkeypatch):
    service, events = _configure_squad_auto_sync(monkeypatch, lock_acquired=False)

    result = asyncio.run(service.run_batch())

    assert result["results"][0]["outcome"] == "TEAM_LOCK_CONFLICT"
    assert "provider" in events
    assert events.index("provider") < events.index("lock_contended")
    assert events.count("rollback") == 1
    assert "cache_delete" not in events


def test_auto_sync_failed_provider_does_not_invalidate_cache(monkeypatch):
    service, events = _configure_squad_auto_sync(
        monkeypatch,
        provider_snapshot={
            "outcome": "FAILED",
            "provider_attempt_count": 1,
            "http_status": 503,
            "error": "provider unavailable",
        },
    )

    result = asyncio.run(service.run_batch())

    assert result["results"][0]["success"] is False
    assert "lock_acquired" not in events
    assert "provider" in events
    assert "player_sync" not in events
    assert "cache_delete" not in events


def test_auto_sync_failed_persistence_result_does_not_invalidate_cache(monkeypatch):
    service, events = _configure_squad_auto_sync(
        monkeypatch,
        player_sync_result={
            "success": False,
            "outcome": "FAILED",
            "team_id": 42,
        },
    )

    result = asyncio.run(service.run_batch())

    assert result["results"][0]["success"] is False
    assert events.index("player_sync") < events.index("commit", events.index("player_sync"))
    assert "cache_delete" not in events


@pytest.mark.asyncio
async def test_postgresql_two_session_duplicate_team_claim_is_one_winner():
    database_url = os.environ.get("DATABASE_URL")
    if not database_url:
        pytest.skip("DATABASE_URL is not configured")

    engine = create_async_engine(database_url)
    repository = TeamSquadSyncStateRepository()
    provider_team_id = f"claim-{uuid4().hex}"
    team_id = None
    try:
        async with engine.begin() as connection:
            db = AsyncSession(bind=connection, expire_on_commit=False)
            try:
                team_id = await db.scalar(
                    text(
                        """
                        INSERT INTO teams
                        (provider, provider_id, name, created_at, updated_at)
                        VALUES ('api-football', :provider_id, 'Claim Verification Team', now(), now())
                        RETURNING team_id
                        """
                    ),
                    {"provider_id": provider_team_id},
                )
            finally:
                await db.close()

        now = datetime.now(timezone.utc)

        async def claim_one():
            async with engine.begin() as connection:
                db = AsyncSession(bind=connection, expire_on_commit=False)
                try:
                    owner = f"worker-{uuid4().hex}"
                    token = uuid4()
                    claimed = await repository.claim_team(
                        db,
                        team_id=int(team_id),
                        owner=owner,
                        claim_token=token,
                        now=now,
                        lease_seconds=900,
                    )
                    return claimed
                finally:
                    await db.close()

        first, second = await asyncio.gather(claim_one(), claim_one())
        winners = [row for row in (first, second) if row is not None]

        assert len(winners) == 1
        assert winners[0].sync_status == "CLAIMED"
        assert winners[0].lease_owner
        assert winners[0].claim_token
        assert winners[0].lease_expires_at > now
    finally:
        async with engine.begin() as connection:
            db = AsyncSession(bind=connection, expire_on_commit=False)
            try:
                if team_id is not None:
                    await db.execute(
                        text("DELETE FROM team_squad_sync_state WHERE team_id=:team_id"),
                        {"team_id": team_id},
                    )
                    await db.execute(
                        text("DELETE FROM teams WHERE team_id=:team_id"),
                        {"team_id": team_id},
                    )
            finally:
                await db.close()
        await engine.dispose()


@pytest.mark.asyncio
async def test_postgresql_stale_claim_is_rejected_by_owner_token_and_generation():
    database_url = os.environ.get("DATABASE_URL")
    if not database_url:
        pytest.skip("DATABASE_URL is not configured")

    engine = create_async_engine(database_url)
    repository = TeamSquadSyncStateRepository()
    provider_team_id = f"stale-{uuid4().hex}"
    team_id = None
    try:
        async with engine.begin() as connection:
            db = AsyncSession(bind=connection, expire_on_commit=False)
            try:
                team_id = await db.scalar(
                    text(
                        """
                        INSERT INTO teams
                        (provider, provider_id, name, created_at, updated_at)
                        VALUES ('api-football', :provider_id, 'Stale Claim Team', now(), now())
                        RETURNING team_id
                        """
                    ),
                    {"provider_id": provider_team_id},
                )
            finally:
                await db.close()

        now = datetime.now(timezone.utc)
        owner = f"worker-{uuid4().hex}"
        token = uuid4()
        async with engine.begin() as connection:
            db = AsyncSession(bind=connection, expire_on_commit=False)
            try:
                claimed = await repository.claim_team(
                    db,
                    team_id=int(team_id),
                    owner=owner,
                    claim_token=token,
                    now=now,
                    lease_seconds=900,
                )
                assert claimed is not None
            finally:
                await db.close()

        async with engine.connect() as connection:
            db = AsyncSession(bind=connection, expire_on_commit=False)
            try:
                valid = await repository.validate_claim(
                    db,
                    team_id=int(team_id),
                    owner=owner,
                    claim_token=token,
                    now=now + timedelta(seconds=1),
                    expected_generation=0,
                )
                assert valid is not None

                stale_owner = await repository.validate_claim(
                    db,
                    team_id=int(team_id),
                    owner="other-worker",
                    claim_token=token,
                    now=now + timedelta(seconds=1),
                    expected_generation=0,
                )
                assert stale_owner is None

                stale_generation = await repository.validate_claim(
                    db,
                    team_id=int(team_id),
                    owner=owner,
                    claim_token=token,
                    now=now + timedelta(seconds=1),
                    expected_generation=99,
                )
                assert stale_generation is None
            finally:
                await db.close()
    finally:
        async with engine.begin() as connection:
            db = AsyncSession(bind=connection, expire_on_commit=False)
            try:
                if team_id is not None:
                    await db.execute(
                        text("DELETE FROM team_squad_sync_state WHERE team_id=:team_id"),
                        {"team_id": team_id},
                    )
                    await db.execute(
                        text("DELETE FROM teams WHERE team_id=:team_id"),
                        {"team_id": team_id},
                    )
            finally:
                await db.close()
        await engine.dispose()