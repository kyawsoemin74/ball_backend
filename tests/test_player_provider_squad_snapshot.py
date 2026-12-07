import asyncio
from types import SimpleNamespace

from app.providers.player_provider import PlayerProvider


class FakeClient:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    async def get(self, path, params=None):
        self.calls.append((path, params))
        value = self.responses.pop(0)
        if isinstance(value, Exception):
            raise value
        return value


def _page(team_id=7, *, players=None, current=1, total=1, errors=None):
    return {
        "response": [{"team": {"id": team_id}, "players": players or []}],
        "paging": {"current": current, "total": total},
        "errors": errors or {},
    }


def test_collect_team_squad_reports_complete_empty_separately():
    result = asyncio.run(
        PlayerProvider(FakeClient([_page()])).collect_team_squad(7)
    )

    assert result["outcome"] == "SUCCESS_EMPTY"
    assert result["players"] == []


def test_collect_team_squad_rejects_missing_paging_as_partial():
    client = FakeClient([{"response": [{"team": {"id": 7}, "players": []}]}])

    result = asyncio.run(PlayerProvider(client).collect_team_squad(7))

    assert result["outcome"] == "PARTIAL"
    assert len(client.calls) == 1


def test_collect_team_squad_rejects_provider_errors_even_with_empty_response():
    result = asyncio.run(
        PlayerProvider(FakeClient([_page(errors={"team": "not found"})]))
        .collect_team_squad(7)
    )

    assert result["outcome"] == "FAILED"


def test_collect_team_squad_rejects_mismatched_team_identity():
    result = asyncio.run(
        PlayerProvider(FakeClient([_page(team_id=8)])).collect_team_squad(7)
    )

    assert result["outcome"] == "IDENTITY_ERROR"


def test_collect_team_squad_requires_all_pages_to_have_same_total():
    client = FakeClient([
        _page(players=[{"id": 11, "name": "One"}], total=2),
        _page(players=[{"id": 12, "name": "Two"}], current=2, total=3),
    ])

    result = asyncio.run(PlayerProvider(client).collect_team_squad(7))

    assert result["outcome"] == "PARTIAL"
    assert len(client.calls) == 2


def test_collect_team_squad_fails_on_provider_transport_error():
    result = asyncio.run(
        PlayerProvider(FakeClient([ConnectionError()])).collect_team_squad(7)
    )
    assert result["outcome"] == "FAILED"


def test_collect_team_squad_records_http_429_metadata_without_retries():
    class MetadataClient:
        async def get_with_metadata(self, path, params=None, timeout=30.0, retries=2):
            assert path == "/players/squads"
            assert params == {"team": 7}
            assert retries == 0
            return SimpleNamespace(
                payload={"errors": {"rateLimit": "Too many requests"}},
                status_code=429,
                retry_after="60",
                error_code="rateLimit",
                error_message="Too many requests",
            )

    result = asyncio.run(
        PlayerProvider(MetadataClient()).collect_team_squad(7)
    )

    assert result["outcome"] == "FAILED"
    assert result["provider_attempt_count"] == 1
    assert result["http_status"] == 429
    assert result["retry_after"] == "60"


def test_collect_team_squad_deduplicates_identical_players_and_rejects_conflict():
    same = {"id": 11, "name": "One"}
    result = asyncio.run(
        PlayerProvider(
            FakeClient([_page(players=[same, dict(same)])])
        ).collect_team_squad(7)
    )
    assert result["outcome"] == "SUCCESS_COMPLETE"
    assert len(result["players"]) == 1

    conflict = asyncio.run(
        PlayerProvider(
            FakeClient([_page(players=[same, {"id": 11, "name": "Other"}])])
        ).collect_team_squad(7)
    )
    assert conflict["outcome"] == "IDENTITY_ERROR"
