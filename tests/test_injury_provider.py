import asyncio

import pytest

from app.providers.injury_provider import InjuryProvider
from app.providers.base.football_api_client import ProviderRequestDiagnostic
from app.services.base.football_client import FootballAPIResponse


class FakeClient:
    def __init__(self, payload=None):
        self.payload = payload
        self.calls = []

    async def get(self, path, params=None, timeout=30.0):
        self.calls.append({"path": path, "params": dict(params or {}), "timeout": timeout})
        return self.payload


class FakeMetadataClient:
    def __init__(self, result):
        self.result = result
        self.calls = []

    async def get_with_metadata(self, path, params=None, timeout=30.0, retries=2):
        self.calls.append(
            {
                "path": path,
                "params": dict(params or {}),
                "timeout": timeout,
                "retries": retries,
            }
        )
        return self.result


@pytest.mark.parametrize("fixture_id", [0, -1, True, None, "9001"])
def test_injury_provider_rejects_invalid_fixture_id(fixture_id):
    provider = InjuryProvider(FakeClient({"response": []}))

    with pytest.raises(ValueError):
        asyncio.run(provider.get_injuries(fixture_id))


def test_injury_provider_requests_fixture_parameter():
    client = FakeClient(
        {
            "get": "injuries",
            "errors": [],
            "response": [],
        }
    )
    provider = InjuryProvider(client)

    result = asyncio.run(provider.get_injuries(9001))

    assert client.calls == [
        {"path": "/injuries", "params": {"fixture": 9001}, "timeout": 30.0}
    ]
    assert result.state == "empty"
    assert result.status_code == 200
    assert result.records == []
    assert result.complete_snapshot == "unknown"


def test_injury_provider_preserves_multiple_records_and_unknown_fields():
    payload = {
        "get": "injuries",
        "errors": [],
        "results": 2,
        "paging": {"current": 1, "total": 1},
        "response": [
            {
                "player": {
                    "id": 77,
                    "name": "Player A",
                    "type": "Missing Fixture",
                    "reason": "Knee Injury",
                },
                "team": {"id": 33, "extra": "preserved"},
                "fixture": {"id": 9001},
                "provider_extension": {"value": "kept"},
            },
            {
                "player": {
                    "id": 77,
                    "name": "Player A",
                    "type": "Questionable",
                    "reason": "Fitness",
                },
                "team": {"id": 33},
                "fixture": {"id": 9001},
            },
        ],
    }
    provider = InjuryProvider(FakeClient(payload))

    result = asyncio.run(provider.get_injuries(9001))

    assert result.state == "success"
    assert result.payload is payload
    assert len(result.records) == 2
    assert result.records[0]["team"]["extra"] == "preserved"
    assert result.records[0]["provider_extension"]["value"] == "kept"
    assert result.records[0]["player"]["id"] == result.records[1]["player"]["id"]
    assert result.complete_snapshot == "unknown"


@pytest.mark.parametrize(
    "record,error_code",
    [
        ({"player": {"id": 77}}, "missing_fixture_identity"),
        ({"fixture": None}, "missing_fixture_identity"),
        ({"fixture": {}}, "missing_fixture_identity"),
        ({"fixture": {"id": None}}, "invalid_fixture_id"),
    ],
)
def test_injury_provider_rejects_records_without_valid_fixture_identity(
    record,
    error_code,
):
    payload = {"response": [record]}

    result = asyncio.run(
        InjuryProvider(FakeClient(payload)).get_injuries(9001)
    )

    assert result.state == "invalid_response"
    assert result.error_code == error_code
    assert result.records == []


def test_injury_provider_rejects_entire_mixed_snapshot():
    payload = {
        "response": [
            {"fixture": {"id": 9001}, "player": {"id": 77}},
            {"player": {"id": 88}},
        ]
    }

    result = asyncio.run(
        InjuryProvider(FakeClient(payload)).get_injuries(9001)
    )

    assert result.state == "invalid_response"
    assert result.error_code == "missing_fixture_identity"
    assert result.records == []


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
        ("team", True, "missing_or_invalid_team"),
    ],
)
def test_injury_provider_rejects_wrong_typed_nested_objects(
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

    result = asyncio.run(
        InjuryProvider(FakeClient({"response": [record]})).get_injuries(9001)
    )

    assert result.state == "invalid_response"
    assert result.error_code == error_code
    assert result.records == []


@pytest.mark.parametrize(
    "nested_field,wrong_id",
    [
        ("player", True),
        ("player", []),
        ("player", 0),
        ("team", False),
        ("team", {}),
        ("team", -1),
    ],
)
def test_injury_provider_rejects_invalid_nested_identity_types(
    nested_field,
    wrong_id,
):
    record = {
        "fixture": {"id": 9001},
        "player": {"id": 77},
        "team": {"id": 33},
    }
    record[nested_field]["id"] = wrong_id

    result = asyncio.run(
        InjuryProvider(FakeClient({"response": [record]})).get_injuries(9001)
    )

    assert result.state == "invalid_response"
    assert result.error_code == f"invalid_{nested_field}_id"
    assert result.records == []


@pytest.mark.parametrize("nested_field", ["player", "team"])
def test_injury_provider_rejects_missing_nested_object(nested_field):
    record = {
        "fixture": {"id": 9001},
        "player": {"id": 77},
        "team": {"id": 33},
    }
    record.pop(nested_field)

    result = asyncio.run(
        InjuryProvider(FakeClient({"response": [record]})).get_injuries(9001)
    )

    assert result.state == "invalid_response"
    assert result.error_code == f"missing_or_invalid_{nested_field}"
    assert result.records == []


def test_injury_provider_accepts_empty_http_200_without_snapshot_claim():
    payload = {"get": "injuries", "errors": [], "response": []}
    provider = InjuryProvider(FakeClient(payload))

    result = asyncio.run(provider.get_injuries(9001))

    assert result.state == "empty"
    assert result.status_code == 200
    assert result.payload is payload
    assert result.records == []
    assert result.complete_snapshot == "unknown"


def test_injury_provider_handles_http_204_as_distinct_no_content():
    client = FakeMetadataClient(
        FootballAPIResponse(
            status_code=204,
            payload=None,
            error_code="malformed_json",
            error_message="no JSON body",
            exception_type="ValueError",
        )
    )
    provider = InjuryProvider(client)

    result = asyncio.run(provider.get_injuries(9001))

    assert client.calls == [
        {
            "path": "/injuries",
            "params": {"fixture": 9001},
            "timeout": 30.0,
            "retries": 0,
        }
    ]
    assert result.state == "no_content"
    assert result.status_code == 204
    assert result.payload is None
    assert result.records == []
    assert result.complete_snapshot == "unknown"


@pytest.mark.parametrize(
    "payload",
    [
        [],
        {"get": "injuries", "errors": [], "paging": {"current": 1}},
        {"get": "injuries", "errors": [], "response": {}},
        {"get": "injuries", "errors": [], "response": [None]},
        {"get": "injuries", "errors": [], "response": ["not an object"]},
    ],
)
def test_injury_provider_rejects_malformed_or_missing_response(payload):
    provider = InjuryProvider(FakeClient(payload))

    result = asyncio.run(provider.get_injuries(9001))

    assert result.state in {"malformed_response", "invalid_response"}
    assert result.records == []
    assert result.complete_snapshot == "unknown"


def test_injury_provider_rejects_meaningful_provider_errors():
    payload = {
        "get": "injuries",
        "errors": {"fixture": "Invalid fixture"},
        "response": [],
    }
    provider = InjuryProvider(FakeClient(payload))

    result = asyncio.run(provider.get_injuries(9001))

    assert result.state == "provider_error"
    assert result.payload is payload
    assert result.records == []
    assert result.complete_snapshot == "unknown"


def test_injury_provider_uses_metadata_http_error():
    client = FakeMetadataClient(
        FootballAPIResponse(
            status_code=429,
            payload={"errors": {"rateLimit": "Too many requests"}},
            error_code="rateLimit",
            error_message="Too many requests",
            retry_after="60",
        )
    )
    provider = InjuryProvider(client)

    result = asyncio.run(provider.get_injuries(9001))

    assert result.state == "provider_error"
    assert result.status_code == 429
    assert result.error_code == "rateLimit"
    assert result.retry_after == "60"
    assert result.records == []


def test_injury_provider_preserves_request_diagnostic():
    diagnostic = ProviderRequestDiagnostic(
        endpoint="https://v3.football.api-sports.io/injuries",
        http_status=None,
        duration_ms=12.5,
        api_key_configured=True,
        failure_category="transport_error",
        exception_type="ConnectError",
        exception_message="connection failed",
    )
    client = FakeMetadataClient(
        FootballAPIResponse(
            error_message="connection failed",
            exception_type="ConnectError",
            diagnostic=diagnostic,
        )
    )

    result = asyncio.run(InjuryProvider(client).get_injuries(9001))

    assert result.state == "provider_error"
    assert result.exception_type == "ConnectError"
    assert result.diagnostic is diagnostic


@pytest.mark.parametrize(
    "status_code,error_code,error_message",
    [
        (401, "missing_api_key", "Unauthorized"),
        (404, "not_found", "Fixture not found"),
        (500, "server_error", "Server error"),
    ],
)
def test_injury_provider_classifies_http_errors(status_code, error_code, error_message):
    client = FakeMetadataClient(
        FootballAPIResponse(
            status_code=status_code,
            payload={"errors": {error_code: error_message}},
            error_code=error_code,
            error_message=error_message,
        )
    )
    provider = InjuryProvider(client)

    result = asyncio.run(provider.get_injuries(9001))

    assert result.state == "provider_error"
    assert result.status_code == status_code
    assert result.records == []


def test_injury_provider_basic_client_transport_failure_is_provider_error():
    provider = InjuryProvider(FakeClient(None))

    result = asyncio.run(provider.get_injuries(9001))

    assert result.state == "provider_error"
    assert result.error_code == "request_failed"
    assert result.records == []


def test_injury_provider_rejects_mismatched_fixture_response():
    payload = {
        "response": [
            {
                "player": {"id": 77},
                "team": {"id": 33},
                "fixture": {"id": 9002},
            }
        ]
    }
    provider = InjuryProvider(FakeClient(payload))

    result = asyncio.run(provider.get_injuries(9001))

    assert result.state == "invalid_response"
    assert result.error_code == "fixture_mismatch"
    assert result.payload is payload
    assert result.records == []


def test_injury_provider_does_not_generate_or_deduplicate_fingerprint():
    payload = {
        "response": [
            {
                "player": {"id": 77, "type": "Missing Fixture", "reason": "Injury"},
                "team": {"id": 33},
                "fixture": {"id": 9001},
            },
            {
                "player": {"id": 77, "type": "Missing Fixture", "reason": "Injury"},
                "team": {"id": 33},
                "fixture": {"id": 9001},
            },
        ]
    }
    provider = InjuryProvider(FakeClient(payload))

    result = asyncio.run(provider.get_injuries(9001))

    assert result.state == "success"
    assert len(result.records) == 2
