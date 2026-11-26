import asyncio
from types import SimpleNamespace

import pytest

from app.providers.injury_provider import InjuryProviderResult
from app.providers.base.football_api_client import ProviderRequestDiagnostic
from app.services.injury_service import InjuryService


class StubMatchRepository:
    def __init__(self, match):
        self.match = match
        self.calls = []

    async def get_by_id(self, db, local_match_id, allowed_ids=None):
        self.calls.append((db, local_match_id, allowed_ids))
        return self.match


class StubPlayerRepository:
    def __init__(self, players=None):
        self.players = players or {}
        self.calls = []
        self.upsert_calls = []

    async def get_by_provider_id(self, db, provider_id, provider="api-football"):
        self.calls.append((db, provider_id, provider))
        return self.players.get(str(provider_id))

    async def upsert_one(self, db, player_data):
        self.upsert_calls.append(dict(player_data))
        player = SimpleNamespace(
            player_id=700 + len(self.upsert_calls),
            provider=player_data["provider"],
            provider_id=player_data["provider_id"],
        )
        self.players[player.provider_id] = player
        return player


class StubTeamRepository:
    def __init__(self, teams=None):
        self.teams = teams or {}
        self.calls = []

    async def find_by_provider_identity(self, db, provider, provider_id):
        self.calls.append((db, provider, provider_id))
        return self.teams.get(str(provider_id))


class StubInjuryProvider:
    def __init__(self, result):
        self.result = result
        self.calls = []

    async def get_injuries(self, provider_fixture_id):
        self.calls.append(provider_fixture_id)
        return self.result


class StubInjuryRepository:
    def __init__(self):
        self.created_rows = []
        self.sync_calls = []
        self.read_calls = []
        self.unresolved_records = []
        self.identity_updates = []

    async def get_by_local_match_id(self, db, local_match_id, provider=None, status=None):
        self.read_calls.append((db, local_match_id, provider, status))
        return []

    async def create_initial_records(self, db, rows):
        self.created_rows.append(list(rows))
        return [
            SimpleNamespace(
                injury_id=index,
                local_match_id=row["local_match_id"],
                provider=row["provider"],
                provider_fixture_id=row["provider_fixture_id"],
            )
            for index, row in enumerate(rows, start=1)
        ]

    async def upsert_sync_state(self, db, **kwargs):
        self.sync_calls.append((db, kwargs))

    async def get_unresolved_player_records(self, db, local_match_id, provider="api-football"):
        return list(self.unresolved_records)

    async def update_unresolved_player_identity(
        self,
        db,
        injury_id,
        *,
        local_player_id=None,
        identity_state,
    ):
        self.identity_updates.append(
            (injury_id, local_player_id, identity_state)
        )
        return True


def build_service(
    *,
    match=None,
    provider_result=None,
    players=None,
    teams=None,
):
    if match is not None:
        values = vars(match).copy()
        values.setdefault("status", "NS")
        match = SimpleNamespace(**values)
    match_repository = StubMatchRepository(match)
    player_repository = StubPlayerRepository(players)
    team_repository = StubTeamRepository(teams)
    injury_repository = StubInjuryRepository()
    injury_provider = StubInjuryProvider(
        provider_result or InjuryProviderResult(state="success", records=[], status_code=200)
    )
    service = InjuryService(
        injury_provider,
        match_repository=match_repository,
        player_repository=player_repository,
        team_repository=team_repository,
        injury_repository=injury_repository,
    )
    return service, match_repository, player_repository, team_repository, injury_repository


def test_valid_match_passes_provider_fixture_id_not_local_match_id():
    match = SimpleNamespace(provider="api-football", provider_fixture_id=9001)
    provider_result = InjuryProviderResult(
        state="success",
        status_code=200,
        records=[
            {
                "fixture": {"id": 9001},
                "player": {"id": 77, "type": "Missing Fixture", "reason": "Injury"},
                "team": {"id": 33},
            }
        ],
    )
    service, match_repository, _, _, repository = build_service(
        match=match,
        provider_result=provider_result,
    )

    result = asyncio.run(service.prepare_initial_ingestion(object(), 501))

    assert len(match_repository.calls) == 1
    assert match_repository.calls[0][1] == 501
    assert match_repository.calls[0][2] is None
    assert service.injury_provider.calls == [9001]
    assert result.state == "success"
    assert result.local_match_id == 501
    assert result.provider_fixture_id == 9001
    assert len(result.rows) == 1


@pytest.mark.parametrize(
    "records,error_code",
    [
        ([{"player": {"id": 77}}], "missing_fixture_identity"),
        (
            [
                {"fixture": {"id": 9001}, "player": {"id": 77}},
                {"player": {"id": 88}},
            ],
            "missing_fixture_identity",
        ),
        ([None], "invalid_injury_item"),
        ([{"fixture": {"id": 9002}}], "fixture_mismatch"),
    ],
)
def test_invalid_provider_item_rejects_entire_snapshot(records, error_code):
    provider_result = InjuryProviderResult(
        state="success",
        status_code=200,
        records=records,
    )
    service, _, player_repository, team_repository, _ = build_service(
        match=SimpleNamespace(provider="api-football", provider_fixture_id=9001),
        provider_result=provider_result,
    )

    result = asyncio.run(service.prepare_initial_ingestion(object(), 501))

    assert result.state == "invalid_response"
    assert result.provider_state == "invalid_response"
    assert result.error_code == error_code
    assert result.rows is None
    assert player_repository.calls == []
    assert team_repository.calls == []


@pytest.mark.parametrize(
    "nested_field,wrong_value,error_code",
    [
        ("player", "77", "missing_or_invalid_player"),
        ("player", ["77"], "missing_or_invalid_player"),
        ("player", 77, "missing_or_invalid_player"),
        ("player", True, "missing_or_invalid_player"),
        ("team", "33", "missing_or_invalid_team"),
        ("team", ["33"], "missing_or_invalid_team"),
        ("team", 33, "missing_or_invalid_team"),
        ("team", False, "missing_or_invalid_team"),
    ],
)
def test_malformed_nested_objects_reject_entire_snapshot(
    nested_field,
    wrong_value,
    error_code,
):
    record = {
        "fixture": {"id": 9001},
        "player": {"id": 77},
        "team": {"id": 33},
    }
    record[nested_field] = wrong_value
    provider_result = InjuryProviderResult(
        state="success",
        status_code=200,
        records=[record],
    )
    service, _, player_repository, team_repository, repository = build_service(
        match=SimpleNamespace(provider="api-football", provider_fixture_id=9001),
        provider_result=provider_result,
    )

    result = asyncio.run(service.prepare_initial_ingestion(object(), 501))

    assert result.state == "invalid_response"
    assert result.error_code == error_code
    assert result.rows is None
    assert player_repository.calls == []
    assert team_repository.calls == []
    assert repository.created_rows == []


@pytest.mark.parametrize(
    "nested_field,wrong_id,error_code",
    [
        ("player", True, "invalid_player_id"),
        ("player", [], "invalid_player_id"),
        ("player", 0, "invalid_player_id"),
        ("team", False, "invalid_team_id"),
        ("team", {}, "invalid_team_id"),
        ("team", -1, "invalid_team_id"),
    ],
)
def test_malformed_nested_ids_reject_entire_snapshot(
    nested_field,
    wrong_id,
    error_code,
):
    record = {
        "fixture": {"id": 9001},
        "player": {"id": 77},
        "team": {"id": 33},
    }
    record[nested_field]["id"] = wrong_id
    provider_result = InjuryProviderResult(
        state="success",
        status_code=200,
        records=[
            {
                "fixture": {"id": 9001},
                "player": {"id": 77},
                "team": {"id": 33},
            },
            record,
        ],
    )
    service, _, player_repository, team_repository, repository = build_service(
        match=SimpleNamespace(provider="api-football", provider_fixture_id=9001),
        provider_result=provider_result,
    )

    result = asyncio.run(service.prepare_initial_ingestion(object(), 501))

    assert result.state == "invalid_response"
    assert result.error_code == error_code
    assert result.rows is None
    assert player_repository.calls == []
    assert team_repository.calls == []
    assert repository.created_rows == []


def test_success_provider_result_with_no_records_is_rejected():
    provider_result = InjuryProviderResult(
        state="success",
        status_code=200,
        records=[],
    )
    service, _, player_repository, team_repository, _ = build_service(
        match=SimpleNamespace(provider="api-football", provider_fixture_id=9001),
        provider_result=provider_result,
    )

    result = asyncio.run(service.prepare_initial_ingestion(object(), 501))

    assert result.state == "invalid_response"
    assert result.error_code == "empty_success_response"
    assert result.rows is None
    assert player_repository.calls == []
    assert team_repository.calls == []


@pytest.mark.parametrize("local_match_id", [0, -1, True, None, "501"])
def test_invalid_local_match_id_returns_identity_error(local_match_id):
    service, _, _, _, repository = build_service(match=None)

    result = asyncio.run(service.ingest_initial(object(), local_match_id))

    assert result.state == "identity_error"
    assert result.error_code == "INVALID_LOCAL_MATCH_ID"
    assert repository.created_rows == []


def test_match_not_found_returns_explicit_result():
    service, _, _, _, repository = build_service(match=None)

    result = asyncio.run(service.ingest_initial(object(), 501))

    assert result.state == "match_not_found"
    assert result.error_code == "MATCH_NOT_FOUND"
    assert repository.created_rows == []


@pytest.mark.parametrize(
    "provider,fixture_id",
    [
        ("other", 9001),
        ("api-football", None),
        ("api-football", 0),
        ("api-football", True),
        ("api-football", "9001"),
    ],
)
def test_missing_or_invalid_provider_identity_is_rejected(provider, fixture_id):
    match = SimpleNamespace(provider=provider, provider_fixture_id=fixture_id)
    service, _, _, _, repository = build_service(match=match)

    result = asyncio.run(service.ingest_initial(object(), 501))

    assert result.state == "identity_error"
    assert repository.created_rows == []


def test_empty_provider_response_is_not_complete_snapshot():
    match = SimpleNamespace(provider="api-football", provider_fixture_id=9001)
    provider_result = InjuryProviderResult(
        state="empty",
        status_code=200,
        records=[],
        complete_snapshot="unknown",
    )
    service, _, _, _, repository = build_service(
        match=match,
        provider_result=provider_result,
    )

    result = asyncio.run(service.ingest_initial(object(), 501))

    assert result.state == "success_empty"
    assert result.sync_status == "SUCCESS_EMPTY"
    assert result.records_created == 0
    assert repository.created_rows == []


def test_http_204_is_not_treated_as_empty_success():
    match = SimpleNamespace(provider="api-football", provider_fixture_id=9001)
    provider_result = InjuryProviderResult(
        state="no_content",
        status_code=204,
        records=[],
        complete_snapshot="unknown",
    )
    service, _, _, _, repository = build_service(
        match=match,
        provider_result=provider_result,
    )

    result = asyncio.run(service.ingest_initial(object(), 501))

    assert result.state == "invalid_response"
    assert result.provider_state == "no_content"
    assert result.sync_status == "FAILED"
    assert repository.created_rows == []


def test_provider_error_does_not_persist_records():
    match = SimpleNamespace(provider="api-football", provider_fixture_id=9001)
    provider_result = InjuryProviderResult(
        state="provider_error",
        status_code=500,
        records=[],
        error_code="server_error",
        error_message="Server error",
    )
    service, _, _, _, repository = build_service(
        match=match,
        provider_result=provider_result,
    )

    result = asyncio.run(service.ingest_initial(object(), 501))

    assert result.state == "provider_error"
    assert result.sync_status == "FAILED"
    assert result.records_created == 0
    assert repository.created_rows == []


def test_provider_request_diagnostic_survives_service_preparation():
    diagnostic = ProviderRequestDiagnostic(
        endpoint="https://v3.football.api-sports.io/injuries",
        http_status=None,
        duration_ms=10.0,
        api_key_configured=True,
        failure_category="transport_error",
        exception_type="ConnectError",
        exception_message="connection failed",
    )
    provider_result = InjuryProviderResult(
        state="provider_error",
        exception_type="ConnectError",
        error_message="connection failed",
        diagnostic=diagnostic,
    )
    service, _, _, _, _ = build_service(
        match=SimpleNamespace(provider="api-football", provider_fixture_id=9001),
        provider_result=provider_result,
    )

    result = asyncio.run(service.prepare_initial_ingestion(object(), 501))

    assert result.state == "provider_error"
    assert result.diagnostic is diagnostic


def test_malformed_response_does_not_persist_records():
    match = SimpleNamespace(provider="api-football", provider_fixture_id=9001)
    provider_result = InjuryProviderResult(
        state="malformed_response",
        status_code=200,
        records=[],
        error_code="malformed_json",
    )
    service, _, _, _, repository = build_service(
        match=match,
        provider_result=provider_result,
    )

    result = asyncio.run(service.ingest_initial(object(), 501))

    assert result.state == "invalid_response"
    assert result.sync_status == "FAILED"
    assert repository.created_rows == []


def test_valid_response_resolves_existing_player_and_team():
    match = SimpleNamespace(provider="api-football", provider_fixture_id=9001)
    provider_result = InjuryProviderResult(
        state="success",
        status_code=200,
        records=[
            {
                "player": {
                    "id": 77,
                    "name": "Player A",
                    "type": "Missing Fixture",
                    "reason": "Knee Injury",
                },
                "team": {"id": 33, "name": "Team A"},
                "fixture": {"id": 9001},
            }
        ],
        complete_snapshot="unknown",
    )
    player = SimpleNamespace(player_id=77)
    team = SimpleNamespace(team_id=33)
    service, _, player_repository, team_repository, repository = build_service(
        match=match,
        provider_result=provider_result,
        players={"77": player},
        teams={"33": team},
    )

    result = asyncio.run(service.prepare_initial_ingestion(object(), 501))

    assert result.state == "success"
    assert len(result.rows) == 1
    assert len(player_repository.calls) == 1
    assert player_repository.calls[0][1] == "77"
    assert player_repository.calls[0][2] == "api-football"
    assert len(team_repository.calls) == 1
    assert team_repository.calls[0][1] == "api-football"
    assert team_repository.calls[0][2] == "33"
    row = result.rows[0]
    assert row["local_player_id"] == 77
    assert row["local_team_id"] == 33
    assert row["identity_state"] == "RESOLVED"
    assert row["provider_player_id"] == "77"
    assert row["provider_team_id"] == "33"
    assert row["raw_payload"]["player"]["id"] == 77


def test_unknown_player_and_team_remain_unresolved_without_master_creation():
    match = SimpleNamespace(provider="api-football", provider_fixture_id=9001)
    provider_result = InjuryProviderResult(
        state="success",
        status_code=200,
        records=[
            {
                "player": {"id": 999, "type": "Questionable", "reason": "Fitness"},
                "team": {"id": 333},
                "fixture": {"id": 9001},
            }
        ],
    )
    service, _, player_repository, team_repository, repository = build_service(
        match=match,
        provider_result=provider_result,
    )

    result = asyncio.run(service.prepare_initial_ingestion(object(), 501))

    assert len(result.rows) == 1
    row = result.rows[0]
    assert row["identity_state"] == "UNRESOLVED"
    assert row["local_player_id"] is None
    assert row["local_team_id"] is None
    assert row["provider_player_id"] == "999"
    assert row["provider_team_id"] == "333"
    assert player_repository.calls
    assert team_repository.calls


def test_missing_player_is_created_through_player_sync_and_local_id_is_assigned():
    provider_result = InjuryProviderResult(
        state="success",
        records=[
            {
                "player": {"id": 999, "name": "New Player"},
                "team": {"id": 333},
                "fixture": {"id": 9001},
            }
        ],
    )
    service, _, player_repository, _, _ = build_service(
        match=SimpleNamespace(provider="api-football", provider_fixture_id=9001),
        provider_result=provider_result,
    )

    result = asyncio.run(service.prepare_initial_ingestion(object(), 501))
    asyncio.run(service.ensure_player_identities(object(), result.rows))

    row = result.rows[0]
    assert row["provider_player_id"] == "999"
    assert row["local_player_id"] == 701
    assert row["identity_state"] == "RESOLVED"
    assert len(player_repository.upsert_calls) == 1
    assert player_repository.upsert_calls[0]["provider_id"] == "999"


def test_missing_provider_player_id_never_creates_a_player():
    provider_result = InjuryProviderResult(
        state="success",
        records=[
            {
                "player": {"name": "No Provider ID"},
                "team": {"id": 333},
                "fixture": {"id": 9001},
            }
        ],
    )
    service, _, player_repository, _, _ = build_service(
        match=SimpleNamespace(provider="api-football", provider_fixture_id=9001),
        provider_result=provider_result,
    )

    result = asyncio.run(service.prepare_initial_ingestion(object(), 501))
    asyncio.run(service.ensure_player_identities(object(), result.rows))

    assert result.rows[0]["local_player_id"] is None
    assert result.rows[0]["identity_state"] == "UNRESOLVED"
    assert player_repository.upsert_calls == []


def test_ensure_player_identities_preserves_existing_local_player_id():
    service, _, player_repository, _, _ = build_service()
    rows = [
        {
            "provider_player_id": "77",
            "local_player_id": 88,
            "identity_state": "RESOLVED",
            "raw_payload": {"player": {"id": 77, "name": "Player A"}},
        }
    ]

    asyncio.run(service.ensure_player_identities(object(), rows))

    assert rows[0]["local_player_id"] == 88
    assert rows[0]["identity_state"] == "RESOLVED"
    assert player_repository.calls == []
    assert player_repository.upsert_calls == []


def test_team_resolution_does_not_mark_player_identity_resolved():
    provider_result = InjuryProviderResult(
        state="success",
        records=[
            {
                "player": {"id": 999, "name": "Unknown Player"},
                "team": {"id": 333},
                "fixture": {"id": 9001},
            }
        ],
    )
    service, _, _, _, _ = build_service(
        match=SimpleNamespace(provider="api-football", provider_fixture_id=9001),
        provider_result=provider_result,
        teams={"333": SimpleNamespace(team_id=55)},
    )

    result = asyncio.run(service.prepare_initial_ingestion(object(), 501))

    assert result.rows[0]["local_team_id"] == 55
    assert result.rows[0]["local_player_id"] is None
    assert result.rows[0]["identity_state"] == "UNRESOLVED"


def test_player_sync_failure_preserves_injury_identity_as_unresolved(caplog):
    class FailedPlayerRepository(StubPlayerRepository):
        async def upsert_one(self, db, player_data):
            raise RuntimeError("player sync failed")

    provider_result = InjuryProviderResult(
        state="success",
        records=[
            {
                "player": {"id": 999, "name": "New Player"},
                "team": {"id": 333},
                "fixture": {"id": 9001},
            }
        ],
    )
    player_repository = FailedPlayerRepository()
    service, _, _, _, _ = build_service(
        match=SimpleNamespace(provider="api-football", provider_fixture_id=9001),
        provider_result=provider_result,
    )
    service.player_repository = player_repository
    service.player_identity_resolution_service.player_repository = player_repository
    service.player_sync_service.player_repository = player_repository

    result = asyncio.run(service.prepare_initial_ingestion(object(), 501))
    asyncio.run(service.ensure_player_identities(object(), result.rows))

    assert result.rows[0]["local_player_id"] is None
    assert result.rows[0]["identity_state"] == "UNRESOLVED"
    assert "INJURY_PLAYER_SYNC_FAILED" in caplog.text


def test_recovery_maps_existing_player_without_recreating_injury():
    record = SimpleNamespace(
        injury_id=41,
        provider_player_id="77",
        local_player_id=None,
        identity_state="UNRESOLVED",
        raw_payload={"player": {"id": 77, "name": "Player A"}},
    )
    service, _, _, _, injury_repository = build_service(
        players={
            "77": SimpleNamespace(
                player_id=701,
                provider="api-football",
                provider_id="77",
            )
        },
    )
    injury_repository.unresolved_records = [record]

    recovered = asyncio.run(
        service.recover_unresolved_player_identities(object(), 501)
    )

    assert recovered == 1
    assert injury_repository.identity_updates == [(41, 701, "RESOLVED")]


def test_recovery_resets_false_resolved_state_when_player_is_unmapped():
    record = SimpleNamespace(
        injury_id=42,
        provider_player_id="missing",
        local_player_id=None,
        identity_state="RESOLVED",
        raw_payload={"player": {"id": "missing", "name": "Unmapped"}},
    )
    service, _, _, _, injury_repository = build_service()
    injury_repository.unresolved_records = [record]

    recovered = asyncio.run(
        service.recover_unresolved_player_identities(object(), 501)
    )

    assert recovered == 0
    assert injury_repository.identity_updates == [(42, None, "UNRESOLVED")]


def test_duplicate_provider_rows_are_stored_separately():
    match = SimpleNamespace(provider="api-football", provider_fixture_id=9001)
    duplicate = {
        "player": {"id": 77, "type": "Missing Fixture", "reason": "Injury"},
        "team": {"id": 33},
        "fixture": {"id": 9001},
    }
    provider_result = InjuryProviderResult(
        state="success",
        status_code=200,
        records=[duplicate, duplicate],
    )
    service, _, _, _, repository = build_service(
        match=match,
        provider_result=provider_result,
    )

    result = asyncio.run(service.prepare_initial_ingestion(object(), 501))

    assert len(result.rows) == 2
    assert (
        result.rows[0]["record_fingerprint"]
        == result.rows[1]["record_fingerprint"]
    )


def test_fixture_mismatch_is_not_persisted():
    match = SimpleNamespace(provider="api-football", provider_fixture_id=9001)
    provider_result = InjuryProviderResult(
        state="success",
        status_code=200,
        records=[
            {
                "player": {"id": 77},
                "team": {"id": 33},
                "fixture": {"id": 9002},
            }
        ],
    )
    service, _, _, _, repository = build_service(
        match=match,
        provider_result=provider_result,
    )

    result = asyncio.run(service.prepare_initial_ingestion(object(), 501))

    assert result.state == "invalid_response"
    assert result.error_code == "fixture_mismatch"
    assert result.rows is None


def test_no_synchronization_or_inactivation_behavior_is_exposed():
    match = SimpleNamespace(provider="api-football", provider_fixture_id=9001)
    service, _, _, _, repository = build_service(match=match)

    assert not hasattr(service, "reconcile_missing")
    assert not hasattr(service, "increment_missing_count")
    assert not hasattr(service, "deactivate_missing")
    assert not hasattr(service, "create_injury_sync_service")
    assert repository.created_rows == []


def test_read_operation_uses_local_match_id_and_repository_provider_scope():
    db = object()
    match = SimpleNamespace(provider="api-football", provider_fixture_id=9001)
    service, _, _, _, repository = build_service(match=match)

    records = asyncio.run(
        service.get_injuries(db, 501, provider="api-football")
    )

    assert records == []
    assert repository.read_calls == [(db, 501, "api-football", None)]
