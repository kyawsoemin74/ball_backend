import asyncio
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException

from app.api import teams
from app.api.v2 import player_contracts
from app.services.team_service import TeamService


class FakeCache:
    def __init__(self, value=None, *, get_error=None, set_error=None):
        self.value = value
        self.get_error = get_error
        self.set_error = set_error
        self.set_calls = []

    async def get_json(self, _key):
        if self.get_error:
            raise self.get_error
        return self.value

    async def set_json(self, key, value, ttl):
        if self.set_error:
            raise self.set_error
        self.set_calls.append((key, value, ttl))


class FakeProvider:
    def __init__(self):
        self.calls = 0

    async def get_team_squad(self, _provider_team_id):
        self.calls += 1
        raise AssertionError("Squad reads must not call API-Football")


def _service(cache):
    provider = FakeProvider()
    service = TeamService(
        client=object(),
        cache_service=cache,
        team_provider=provider,
    )
    service.team_repository = SimpleNamespace(
        get_by_id=AsyncMock(
            return_value=SimpleNamespace(
                team_id=7,
                provider="api-football",
                provider_id="700",
                name="Canonical Team",
            )
        )
    )
    service._squad_sync_state_repository = SimpleNamespace(
        get_by_team_id=AsyncMock(
            return_value=SimpleNamespace(
                successful_generation=3,
                last_complete_at=datetime.now(timezone.utc),
            )
        )
    )
    service._membership_repository = SimpleNamespace(
        get_current_squad_projection=AsyncMock(
            return_value=[{
                "player_id": 45,
                "provider_id": "71",
                "name": "Player One",
                "birth_date": datetime(2000, 1, 1, tzinfo=timezone.utc),
                "nationality": "Country",
                "position": "Defender",
                "photo": "https://example.test/71.png",
                "team_name": "Canonical Team",
            }]
        )
    )
    return service, provider


@pytest.mark.asyncio
async def test_squad_cache_miss_reads_postgres_and_caches_only_db_projection():
    cache = FakeCache()
    service, provider = _service(cache)

    payload = await service.get_cached_team_squad(object(), 7)

    assert payload["team_name"] == "Canonical Team"
    assert payload["players"][0]["player_id"] == 71
    assert payload["players"][0]["local_player_id"] == 45
    assert cache.set_calls[0][1]["_cache_source"] == "postgres_squad_v1"
    assert cache.set_calls[0][1]["payload"] == payload
    assert provider.calls == 0


@pytest.mark.asyncio
async def test_squad_cache_hit_returns_db_tagged_payload_without_database_or_provider():
    expected = {"team_id": 7, "team_name": "Cached Team", "players": []}
    cache = FakeCache({
        "_cache_source": "postgres_squad_v1",
        "payload": expected,
    })
    service, provider = _service(cache)
    service.team_repository.get_by_id = AsyncMock(side_effect=AssertionError("DB read"))

    assert await service.get_cached_team_squad(object(), 7) == expected
    assert provider.calls == 0


@pytest.mark.asyncio
async def test_redis_failure_falls_back_to_postgres_and_returns_data():
    cache = FakeCache(get_error=ConnectionError("Redis unavailable"))
    service, provider = _service(cache)

    payload = await service.get_cached_team_squad(object(), 7)

    assert payload["players"][0]["local_player_id"] == 45
    assert service.team_repository.get_by_id.await_count == 1
    assert provider.calls == 0


@pytest.mark.asyncio
async def test_legacy_provider_cache_entry_is_not_served_as_postgres_data():
    cache = FakeCache({
        "team_id": 7,
        "team_name": "Old provider cache",
        "players": [{"player_id": 999}],
    })
    service, provider = _service(cache)

    payload = await service.get_cached_team_squad(object(), 7)

    assert payload["team_name"] == "Canonical Team"
    assert payload["players"][0]["local_player_id"] == 45
    assert provider.calls == 0


@pytest.mark.asyncio
async def test_squad_without_successful_snapshot_is_not_cached_as_empty():
    cache = FakeCache()
    service, provider = _service(cache)
    service._squad_sync_state_repository.get_by_team_id = AsyncMock(return_value=None)

    result = await service.get_cached_team_squad(object(), 7)

    assert result == {"error": "squad_not_synced", "team_id": 7}
    assert cache.set_calls == []
    assert provider.calls == 0


@pytest.mark.asyncio
async def test_failed_first_attempt_is_not_treated_as_successful_empty():
    cache = FakeCache()
    service, provider = _service(cache)
    service._squad_sync_state_repository.get_by_team_id = AsyncMock(
        return_value=SimpleNamespace(
            successful_generation=0,
            last_complete_at=None,
        )
    )

    result = await service.get_cached_team_squad(object(), 7)

    assert result["error"] == "squad_not_synced"
    assert cache.set_calls == []
    assert provider.calls == 0


@pytest.mark.asyncio
async def test_v2_squad_route_uses_local_ids_from_projection_without_player_lookups(monkeypatch):
    payload = {
        "team_id": 7,
        "team_name": "Canonical Team",
        "players": [{
            "player_id": 71,
            "provider_player_id": "71",
            "local_player_id": 45,
            "player_name": "Player One",
            "age": 26,
            "nationality": "Country",
            "position": "Defender",
            "photo": None,
        }],
    }
    monkeypatch.setattr(
        player_contracts.football_service,
        "get_team_squad",
        AsyncMock(return_value=payload),
    )
    player_lookup = AsyncMock()
    monkeypatch.setattr(player_contracts.player_repository, "get_by_provider_id", player_lookup)

    result = await player_contracts.get_team_squad_v2(team_id=7, db=object())

    assert result["players"][0]["player_id"] == 45
    assert result["players"][0]["provider_player_id"] == "71"
    player_lookup.assert_not_awaited()


@pytest.mark.asyncio
async def test_legacy_squad_route_does_not_add_provider_fallback(monkeypatch):
    expected = {"team_id": 7, "team_name": "Canonical Team", "players": []}
    get_squad = AsyncMock(return_value=expected)
    monkeypatch.setattr(teams.football_service, "get_team_squad", get_squad)

    assert await teams.get_team_squad(team_id=7, db=object()) == expected
    get_squad.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "handler",
    [teams.get_team_squad, player_contracts.get_team_squad_v2],
)
async def test_public_squad_routes_distinguish_never_synced_from_empty(monkeypatch, handler):
    monkeypatch.setattr(
        teams.football_service,
        "get_team_squad",
        AsyncMock(return_value={"error": "squad_not_synced", "team_id": 7}),
    )

    with pytest.raises(HTTPException) as exc_info:
        await handler(team_id=7, db=object())

    assert exc_info.value.status_code == 503
