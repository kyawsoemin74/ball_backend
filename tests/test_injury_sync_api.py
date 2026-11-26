from types import SimpleNamespace

import pytest

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import matches as matches_api
from app.core.security import get_current_active_admin
from app.db import get_db


class StubSyncService:
    calls = []
    result = None

    def __init__(self, injury_service):
        pass

    async def sync_initial_ingestion(self, db, local_match_id):
        self.__class__.calls.append(local_match_id)
        return self.__class__.result


class StubInjuryService:
    def __init__(self, injury_provider):
        self.injury_provider = injury_provider


class StubInjuryProvider:
    def __init__(self, client):
        pass


class StubFootballAPIClient:
    pass


def build_app():
    app = FastAPI()
    app.include_router(matches_api.router, prefix="/api")

    class FakeDB:
        def __init__(self):
            self.commits = 0
            self.rollbacks = 0

        async def commit(self):
            self.commits += 1
            return None

        async def rollback(self):
            self.rollbacks += 1
            return None

    fake_db = FakeDB()

    async def override_db():
        yield fake_db

    app.dependency_overrides[get_db] = override_db
    app.state.fake_db = fake_db
    return app


def test_injury_sync_route_exists_in_openapi():
    app = build_app()
    openapi = app.openapi()
    injury_path = "/api/matches/{match_id}/sync/injuries"
    assert injury_path in openapi["paths"]
    assert set(openapi["paths"][injury_path]) == {"post"}

    operation = openapi["paths"][injury_path]["post"]
    assert operation["tags"] == ["matches"]
    assert operation["security"] == [{"OAuth2PasswordBearer": []}]

    sync_paths = {
        "/api/matches/{match_id}/sync/injuries",
        "/api/matches/sync/{match_id}/h2h",
        "/api/matches/sync/{match_id}/odds",
        "/api/matches/sync/{match_id}/lineup",
        "/api/matches/sync/{match_id}/events",
        "/api/matches/sync/{match_id}/statistics",
        "/api/matches/sync/season",
        "/api/matches/sync/{date_val}",
    }
    assert sync_paths.issubset(openapi["paths"].keys())

    for sync_path in sync_paths:
        assert "post" in openapi["paths"][sync_path]


def test_authorized_admin_can_trigger_initial_sync(monkeypatch):
    app = build_app()
    monkeypatch.setattr(
        matches_api,
        "_assert_match_allowed",
        async_stub_match_allowed,
    )
    StubSyncService.calls = []
    StubSyncService.result = SimpleNamespace(
        state="success",
        local_match_id=501,
        provider_fixture_id=9001,
        records_created=2,
        sync_status="SUCCESS",
        provider_state="success",
        error_code=None,
        error_message=None,
        next_eligible_at=None,
        freshness="fresh",
        complete_snapshot="unknown",
    )
    monkeypatch.setattr(matches_api, "InjurySyncService", StubSyncService)
    monkeypatch.setattr(matches_api, "InjuryService", StubInjuryService)
    monkeypatch.setattr(matches_api, "InjuryProvider", StubInjuryProvider)
    monkeypatch.setattr(matches_api, "FootballAPIClient", StubFootballAPIClient, raising=False)

    async def override_admin():
        return SimpleNamespace(role="admin", is_active=True)

    app.dependency_overrides[get_current_active_admin] = override_admin

    response = TestClient(app).post("/api/matches/501/sync/injuries")

    assert response.status_code == 200
    assert response.json()["state"] == "success"
    assert response.json()["records_created"] == 2
    assert StubSyncService.calls == [501]


def test_non_admin_request_is_rejected(monkeypatch):
    app = build_app()

    async def override_admin():
        from fastapi import HTTPException, status

        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin required",
        )

    app.dependency_overrides[get_current_active_admin] = override_admin

    response = TestClient(app).post("/api/matches/501/sync/injuries")

    assert response.status_code == 403


def test_match_not_found_is_reported(monkeypatch):
    app = build_app()

    async def override_admin():
        return SimpleNamespace(role="admin", is_active=True)

    app.dependency_overrides[get_current_active_admin] = override_admin

    async def match_not_found(match_id, db):
        from fastapi import HTTPException, status

        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Match not found",
        )

    monkeypatch.setattr(matches_api, "_assert_match_allowed", match_not_found)

    response = TestClient(app).post("/api/matches/501/sync/injuries")

    assert response.status_code == 404
    assert response.json()["detail"] == "Match not found"


@pytest.mark.parametrize(
    ("state", "sync_status", "expected_status"),
    [
        ("already_completed", "SUCCESS", 200),
        ("success_empty", "SUCCESS_EMPTY", 200),
        ("provider_error", "FAILED", 502),
        ("invalid_response", "FAILED", 502),
        ("lock_conflict", None, 409),
        ("persistence_error", "FAILED", 500),
        ("identity_error", "IDENTITY_ERROR", 409),
        ("retry_scheduled", "FAILED", 200),
        ("not_eligible", None, 409),
    ],
)
def test_sync_route_maps_sync_outcomes(
    monkeypatch,
    state,
    sync_status,
    expected_status,
):
    app = build_app()
    monkeypatch.setattr(
        matches_api,
        "_assert_match_allowed",
        async_stub_match_allowed,
    )
    StubSyncService.calls = []
    StubSyncService.result = SimpleNamespace(
        state=state,
        local_match_id=501,
        provider_fixture_id=9001,
        records_created=0,
        sync_status=sync_status,
        provider_state=None,
        error_code="TEST_ERROR",
        error_message="Test error",
        next_eligible_at=None,
        freshness="not_checked",
        complete_snapshot="unknown",
        diagnostic=SimpleNamespace(
            exception_type="ConnectError",
            exception_message="private diagnostic detail",
        ),
    )
    monkeypatch.setattr(matches_api, "InjurySyncService", StubSyncService)
    monkeypatch.setattr(matches_api, "InjuryService", StubInjuryService)
    monkeypatch.setattr(matches_api, "InjuryProvider", StubInjuryProvider)
    monkeypatch.setattr(matches_api, "FootballAPIClient", StubFootballAPIClient, raising=False)

    async def override_admin():
        return SimpleNamespace(role="admin", is_active=True)

    app.dependency_overrides[get_current_active_admin] = override_admin

    response = TestClient(app).post("/api/matches/501/sync/injuries")

    assert response.status_code == expected_status
    assert "state" in response.json()
    assert "diagnostic" not in response.json()
    assert "private diagnostic detail" not in response.text
    if state == "invalid_response":
        assert response.json()["sync_status"] == "FAILED"
        assert app.state.fake_db.commits == 1
        assert app.state.fake_db.rollbacks == 0
    if state == "success_empty":
        assert app.state.fake_db.commits == 1
        assert app.state.fake_db.rollbacks == 0


async def async_stub_match_allowed(match_id, db):
    return SimpleNamespace(local_match_id=match_id)
