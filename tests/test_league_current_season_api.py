from datetime import datetime, timezone
from types import SimpleNamespace

from fastapi.testclient import TestClient
import pytest

from app.api import admin_leagues, leagues
from app.core.security import get_current_active_admin
from app.db import get_db
from app.main import app
from app.services.league_read_service import (
    InvalidCurrentSeasonDataError,
    MultipleCurrentSeasonsError,
)


client = TestClient(app, raise_server_exceptions=False)


class FakeLeagueReadService:
    def __init__(self, seasons=None, error=None):
        self.seasons = seasons or {}
        self.error = error
        self.calls = []

    async def get_current_seasons(self, db, league_ids):
        self.calls.append(set(league_ids))
        if self.error is not None:
            raise self.error
        return {
            league_id: self.seasons[league_id]
            for league_id in league_ids
            if league_id in self.seasons
        }


class FakeAllowedLeagueRepository:
    async def get_allowed_ids(self, db):
        return {7}


def override_database():
    async def get_test_db():
        yield object()

    app.dependency_overrides[get_db] = get_test_db


def test_grouped_cache_hit_uses_fresh_current_season_and_v2_key(monkeypatch):
    cache_keys = []
    cached = [
        {
            "type": "country",
            "country": "England",
            "leagues": [
                {
                    "league_id": 7,
                    "name": "League",
                    "country": "England",
                    "country_code": None,
                    "logo": None,
                    "season": "legacy",
                    "is_featured": False,
                    "display_order": 1,
                }
            ],
        }
    ]

    async def get_cached(key):
        cache_keys.append(key)
        return cached

    reader = FakeLeagueReadService({7: "2026"})
    monkeypatch.setattr(leagues, "cache_get_json", get_cached)
    monkeypatch.setattr(
        leagues,
        "AllowedLeagueRepository",
        FakeAllowedLeagueRepository,
    )
    monkeypatch.setattr(leagues, "LeagueReadService", lambda: reader)
    override_database()
    try:
        response = client.get("/api/leagues/grouped")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.json()[0]["leagues"][0]["season"] == "2026"
    assert cache_keys == ["fover:leagues_grouped_v2"]
    assert reader.calls == [{7}]


def test_detail_cache_hit_with_no_current_season_returns_null(monkeypatch):
    cache_keys = []
    cached = {
        "league_id": 7,
        "name": "League",
        "country": "England",
        "country_code": None,
        "logo": None,
        "season": "legacy",
        "is_featured": False,
        "display_order": 1,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "updated_at": None,
    }

    async def get_cached(key):
        cache_keys.append(key)
        return cached.copy()

    reader = FakeLeagueReadService()
    monkeypatch.setattr(leagues, "cache_get_json", get_cached)
    monkeypatch.setattr(
        leagues,
        "AllowedLeagueRepository",
        FakeAllowedLeagueRepository,
    )
    monkeypatch.setattr(leagues, "LeagueReadService", lambda: reader)
    override_database()
    try:
        response = client.get("/api/leagues/7")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.json()["season"] is None
    assert cache_keys == ["fover:league_response_v2:7"]
    assert reader.calls == [{7}]


def test_detail_database_miss_overlays_season_before_v2_cache_write(monkeypatch):
    league = SimpleNamespace(
        league_id=7,
        name="League",
        country="England",
        country_code=None,
        logo=None,
        season="legacy",
        is_featured=False,
        display_order=1,
        created_at=datetime.now(timezone.utc),
        updated_at=None,
    )
    cache_writes = []

    class FakeLeagueRepository:
        async def get_by_id(self, db, league_id, allowed_ids=None):
            return league

    async def get_cached(key):
        return None

    async def set_cached(key, payload, ttl):
        cache_writes.append((key, payload, ttl))

    reader = FakeLeagueReadService({7: "2026"})
    monkeypatch.setattr(leagues, "cache_get_json", get_cached)
    monkeypatch.setattr(leagues, "cache_set_json", set_cached)
    monkeypatch.setattr(
        leagues,
        "AllowedLeagueRepository",
        FakeAllowedLeagueRepository,
    )
    monkeypatch.setattr(leagues, "LeagueRepository", FakeLeagueRepository)
    monkeypatch.setattr(leagues, "LeagueReadService", lambda: reader)
    override_database()
    try:
        response = client.get("/api/leagues/7")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.json()["season"] == "2026"
    assert cache_writes[0][0] == "fover:league_response_v2:7"
    assert cache_writes[0][1]["season"] == "2026"


def test_detail_provider_fallback_overlays_authoritative_season(monkeypatch):
    league = SimpleNamespace(
        league_id=7,
        name="League",
        country="England",
        country_code=None,
        logo=None,
        season="legacy",
        is_featured=False,
        display_order=1,
        created_at=datetime.now(timezone.utc),
        updated_at=None,
    )
    events = []

    class FakeLeagueRepository:
        async def get_by_id(self, db, league_id, allowed_ids=None):
            return None

    class FakeFootballService:
        async def get_league_details(self, league_id):
            return {"response": [{"league": {"id": 70}}]}

        async def upsert_league(self, db, league_data):
            return league

    class FakeDB:
        async def commit(self):
            events.append("commit")

    class TrackingLeagueReadService:
        async def get_current_seasons(self, db, league_ids):
            events.append("current_seasons")
            return {7: "2026"}

    cache_writes = []

    async def get_cached(key):
        return None

    async def set_cached(key, payload, ttl):
        cache_writes.append((key, payload))

    monkeypatch.setattr(leagues, "cache_get_json", get_cached)
    monkeypatch.setattr(leagues, "cache_set_json", set_cached)
    monkeypatch.setattr(
        leagues,
        "AllowedLeagueRepository",
        FakeAllowedLeagueRepository,
    )
    monkeypatch.setattr(leagues, "LeagueRepository", FakeLeagueRepository)
    monkeypatch.setattr(
        leagues,
        "LeagueReadService",
        TrackingLeagueReadService,
    )
    monkeypatch.setattr(leagues, "football_service", FakeFootballService())

    async def get_test_db():
        yield FakeDB()

    app.dependency_overrides[get_db] = get_test_db
    try:
        response = client.get("/api/leagues/7")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.json()["season"] == "2026"
    assert events == ["commit", "current_seasons"]
    assert cache_writes[0][0] == "fover:league_response_v2:7"
    assert cache_writes[0][1]["season"] == "2026"


@pytest.mark.parametrize("record_count", [2, 3])
def test_grouped_cache_hit_duplicate_seasons_returns_safe_500(
    record_count,
    caplog,
    monkeypatch,
):
    records = [
        SimpleNamespace(id=10 + index, season=str(2025 + index))
        for index in range(record_count)
    ]
    reader = FakeLeagueReadService(
        error=MultipleCurrentSeasonsError(7, records)
    )
    cache_writes = []

    async def get_cached(key):
        return [
            {
                "type": "country",
                "country": "England",
                "leagues": [{"league_id": 7, "season": "stale"}],
            }
        ]

    async def set_cached(*args):
        cache_writes.append(args)

    monkeypatch.setattr(leagues, "cache_get_json", get_cached)
    monkeypatch.setattr(leagues, "cache_set_json", set_cached)
    monkeypatch.setattr(
        leagues,
        "AllowedLeagueRepository",
        FakeAllowedLeagueRepository,
    )
    monkeypatch.setattr(leagues, "LeagueReadService", lambda: reader)
    override_database()
    try:
        with caplog.at_level("ERROR"):
            response = client.get("/api/leagues/grouped")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 500
    assert response.json() == {
        "detail": {
            "error_code": "MULTIPLE_CURRENT_SEASONS",
            "message": "Current season data is inconsistent",
        }
    }
    assert all(record.season not in response.text for record in records)
    assert "record_ids" not in response.text
    assert cache_writes == []
    log = next(
        record
        for record in caplog.records
        if record.message == "LEAGUE_CURRENT_SEASON_INTEGRITY_ERROR"
    )
    assert log.league_id == 7
    assert log.current_count == record_count
    assert log.season_values == [record.season for record in records]
    assert log.record_ids == [record.id for record in records]
    assert log.endpoint == "/api/leagues/grouped"
    assert datetime.fromisoformat(log.timestamp).tzinfo is not None


def test_detail_cache_hit_invalid_season_returns_safe_500(caplog, monkeypatch):
    reader = FakeLeagueReadService(
        error=InvalidCurrentSeasonDataError(
            7,
            12,
            "start_date",
            "start_date must be a valid ISO date or datetime",
        )
    )
    cached = {
        "league_id": 7,
        "name": "League",
        "country": "England",
        "country_code": None,
        "logo": None,
        "season": "legacy-secret",
        "is_featured": False,
        "display_order": 1,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "updated_at": None,
    }

    async def get_cached(key):
        return cached

    monkeypatch.setattr(leagues, "cache_get_json", get_cached)
    monkeypatch.setattr(
        leagues,
        "AllowedLeagueRepository",
        FakeAllowedLeagueRepository,
    )
    monkeypatch.setattr(leagues, "LeagueReadService", lambda: reader)
    override_database()
    try:
        with caplog.at_level("ERROR"):
            response = client.get("/api/leagues/7")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 500
    assert response.json()["detail"]["error_code"] == "INVALID_CURRENT_SEASON_DATA"
    assert "legacy-secret" not in response.text
    assert "12" not in response.text
    assert "start_date must be" not in response.text
    log = next(
        record
        for record in caplog.records
        if record.message == "LEAGUE_CURRENT_SEASON_INTEGRITY_ERROR"
    )
    assert log.league_id == 7
    assert log.record_id == 12
    assert log.invalid_field == "start_date"
    assert log.safe_reason == "start_date must be a valid ISO date or datetime"
    assert log.endpoint == "/api/leagues/7"
    assert datetime.fromisoformat(log.timestamp).tzinfo is not None


def test_admin_registration_uses_authoritative_current_season(monkeypatch):
    league = SimpleNamespace(
        league_id=7,
        provider="api-football",
        provider_id="70",
        name="League",
        country="England",
        country_code=None,
        logo=None,
        type="League",
        national=False,
        country_id=None,
        season="legacy",
        is_featured=False,
        display_order=999,
    )

    class FakeCache:
        async def delete(self, key):
            return None

    class FakeLeagueService:
        cache_service = FakeCache()

        async def register_league(self, db, provider, provider_id):
            return league, False

    class FakeDB:
        async def commit(self):
            raise AssertionError("existing registrations are not committed")

    reader = FakeLeagueReadService({7: "2026"})
    monkeypatch.setattr(
        admin_leagues,
        "football_service",
        SimpleNamespace(league_service=FakeLeagueService()),
    )
    monkeypatch.setattr(admin_leagues, "LeagueReadService", lambda: reader)

    async def get_test_db():
        yield FakeDB()

    async def get_test_admin():
        return SimpleNamespace(id=1, username="admin")

    app.dependency_overrides[get_db] = get_test_db
    app.dependency_overrides[get_current_active_admin] = get_test_admin
    try:
        response = client.post(
            "/api/admin/leagues",
            json={"provider": "api-football", "provider_id": 70},
        )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.json()["season"] == "2026"
    assert reader.calls == [{7}]


def test_admin_registration_does_not_mask_integrity_errors(monkeypatch):
    league = SimpleNamespace(
        league_id=7,
        provider="api-football",
        provider_id="70",
        name="League",
        country="England",
        country_code=None,
        logo=None,
        type="League",
        national=False,
        country_id=None,
        season="legacy",
        is_featured=False,
        display_order=999,
    )
    records = [
        SimpleNamespace(id=10, season="2025"),
        SimpleNamespace(id=11, season="2026"),
    ]

    class FakeCache:
        async def delete(self, key):
            return None

    class FakeLeagueService:
        cache_service = FakeCache()

        async def register_league(self, db, provider, provider_id):
            return league, False

    class FakeLeagueReadService:
        async def get_current_seasons(self, db, league_ids):
            raise MultipleCurrentSeasonsError(7, records)

    class FakeDB:
        async def rollback(self):
            raise AssertionError("read integrity errors do not roll back registration")

    monkeypatch.setattr(
        admin_leagues,
        "football_service",
        SimpleNamespace(league_service=FakeLeagueService()),
    )
    monkeypatch.setattr(
        admin_leagues,
        "LeagueReadService",
        FakeLeagueReadService,
    )

    async def get_test_db():
        yield FakeDB()

    async def get_test_admin():
        return SimpleNamespace(id=1, username="admin")

    app.dependency_overrides[get_db] = get_test_db
    app.dependency_overrides[get_current_active_admin] = get_test_admin
    try:
        response = client.post(
            "/api/admin/leagues",
            json={"provider": "api-football", "provider_id": 70},
        )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 500
    assert response.json()["detail"]["error_code"] == "MULTIPLE_CURRENT_SEASONS"
    assert response.json()["detail"]["message"] != "League registration failed"
