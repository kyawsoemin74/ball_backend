import asyncio
from types import SimpleNamespace

from app.services import league_sync_service
from app.services.league_identity_recovery_service import LeagueIdentityRecoveryService
from app.services.league_sync_service import LeagueSyncService


def test_league_sync_invalidates_v2_cache_keys_after_commit(monkeypatch):
    deleted = []

    class FakeCache:
        def delete_sync(self, key):
            deleted.append(key)

    class FakeSyncSession:
        def __init__(self):
            self.info = {}

    class FakeDB:
        def __init__(self):
            self.sync_session = FakeSyncSession()

    db = FakeDB()
    service = LeagueSyncService(cache_service=FakeCache())
    service._queue_league_cache_invalidation(db, 7)
    queued_keys = next(iter(db.sync_session.info.values()))
    assert queued_keys == {
        "fover:league_response_v2:7",
        "fover:leagues_grouped_v2",
    }

    monkeypatch.setattr(league_sync_service, "cache_delete_sync", deleted.append)
    league_sync_service._run_league_post_commit_cache_invalidation(db.sync_session)

    assert set(deleted) == queued_keys
    assert db.sync_session.info == {}


def test_identity_recovery_invalidates_v2_keys_after_commit():
    events = []
    league = SimpleNamespace(
        league_id=7,
        name="League",
        country="England",
        country_code="GB",
        provider=None,
        provider_id=None,
    )
    recovery_record = SimpleNamespace(attempt_count=0, state="IDENTITY_RESOLUTION_RETRY")

    class FakeProvider:
        async def get_leagues_by_name(self, name):
            return {
                "response": [
                    {
                        "league": {"id": 70, "name": "League"},
                        "country": {"name": "England", "code": "GB"},
                    }
                ]
            }

    class FakeLeagueRepository:
        async def get_by_id(self, db, league_id):
            return league if league_id == 7 else None

        async def find_by_provider_identity(self, db, provider, provider_id):
            if league.provider == provider and league.provider_id == provider_id:
                return league
            return None

        async def attach_provider_identity(self, db, league_id, provider, provider_id):
            league.provider = provider
            league.provider_id = provider_id

    class FakeRecoveryRepository:
        async def ensure_required(self, db, league_id):
            return recovery_record

        async def mark_running(self, db, record, now):
            return None

        async def mark_resolved(self, db, record, provider, provider_id, now):
            return None

    class FakeCache:
        async def delete(self, key):
            events.append(("cache", key))

    class FakeDB:
        async def commit(self):
            events.append("commit")

        async def rollback(self):
            events.append("rollback")

    service = LeagueIdentityRecoveryService(
        league_provider=FakeProvider(),
        league_repository=FakeLeagueRepository(),
        recovery_repository=FakeRecoveryRepository(),
        cache_service=FakeCache(),
    )

    result = asyncio.run(service._recover_locked(FakeDB(), 7))

    assert result["success"] is True
    assert events == [
        "commit",
        ("cache", "fover:league_response_v2:7"),
        ("cache", "fover:leagues_grouped_v2"),
    ]
