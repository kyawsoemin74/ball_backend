from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest

from app.services import player_team_membership_service as membership_service_module
from app.services.player_team_membership_service import PlayerTeamMembershipService


class FakeSession:
    def __init__(self, events):
        self.events = events

    @asynccontextmanager
    async def begin_nested(self):
        self.events.append("savepoint_begin")
        try:
            yield
        except BaseException:
            self.events.append("savepoint_rollback")
            raise
        else:
            self.events.append("savepoint_end")


class FakeTeamRepository:
    async def find_by_provider_identity(self, _db, _provider, provider_id):
        return SimpleNamespace(team_id=int(provider_id))


class FakePlayerRepository:
    async def get_by_provider_id(self, _db, _provider_id, _provider):
        return SimpleNamespace(player_id=7)


class FakeMembershipRepository:
    def __init__(self, events, *, current=None, upsert_error=None):
        self.events = events
        self.current = current
        self.upsert_error = upsert_error

    async def get_current_membership(self, _db, *, player_id, provider):
        self.events.append("get_current")
        return self.current

    async def get_current_membership_by_team(self, _db, *, player_id, team_id, provider):
        self.events.append("get_target")
        return None

    async def close_other_current_memberships(self, _db, *, player_id, team_id, provider):
        self.events.append("close_other")

    async def upsert_current_squad_membership(self, _db, **_kwargs):
        self.events.append("upsert")
        if self.upsert_error is not None:
            raise self.upsert_error


@pytest.mark.asyncio
async def test_transition_waits_for_player_lock_and_runs_inside_savepoint(monkeypatch):
    events = []
    lock_handle = object()

    async def acquire_lock(_db, resource_type, resource_identity, *, blocking):
        events.append(("lock", resource_type, resource_identity, blocking))
        return lock_handle

    async def release_lock(handle):
        assert handle is lock_handle
        events.append("lock_scope_exit")

    monkeypatch.setattr(membership_service_module, "acquire_resource_lock", acquire_lock)
    monkeypatch.setattr(membership_service_module, "release_resource_lock", release_lock)

    service = PlayerTeamMembershipService(
        player_repository=FakePlayerRepository(),
        team_repository=FakeTeamRepository(),
        membership_repository=FakeMembershipRepository(events),
    )
    db = FakeSession(events)

    result = await service.record_current_squad(
        db,
        provider_team_id=42,
        provider_player_ids=["77"],
    )

    assert result["success"] is True
    assert events == [
        ("lock", "player", "api-football:7", True),
        "savepoint_begin",
        "get_current",
        "get_target",
        "upsert",
        "savepoint_end",
        "lock_scope_exit",
    ]


@pytest.mark.asyncio
async def test_transition_failure_rolls_back_savepoint_and_propagates(monkeypatch):
    events = []
    failure = RuntimeError("membership write failed")

    async def acquire_lock(*_args, **_kwargs):
        return object()

    async def release_lock(_handle):
        events.append("lock_scope_exit")

    monkeypatch.setattr(membership_service_module, "acquire_resource_lock", acquire_lock)
    monkeypatch.setattr(membership_service_module, "release_resource_lock", release_lock)

    service = PlayerTeamMembershipService(
        player_repository=FakePlayerRepository(),
        team_repository=FakeTeamRepository(),
        membership_repository=FakeMembershipRepository(events, upsert_error=failure),
    )

    with pytest.raises(RuntimeError, match="membership write failed"):
        await service.record_current_squad(
            FakeSession(events),
            provider_team_id=42,
            provider_player_ids=["77"],
        )

    assert "savepoint_rollback" in events
    assert events[-1] == "lock_scope_exit"
