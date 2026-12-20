import os
import uuid

import asyncpg
import pytest
from sqlalchemy import select

from app.db import async_session
from app.models.match import Match
from app.models.match_event import MatchEvent
from app.models.player import Player
from app.repositories.event_repository import EventRepository
from app.services.event_sync_service import EventSyncService
from app.services.resource_lock import acquire_resource_lock


def _raw_database_url():
    return os.environ["FOVER_EVENT_TEST_DATABASE_URL"].replace(
        "postgresql+asyncpg://",
        "postgresql://",
        1,
    )


async def _seed_match():
    connection = await asyncpg.connect(_raw_database_url())
    suffix = uuid.uuid4().hex[:12]
    home_provider_id = str(8100000000 + int(suffix[:8], 16))
    away_provider_id = str(8200000000 + int(suffix[:8], 16))
    try:
        async with connection.transaction():
            league_id = await connection.fetchval(
                """
                INSERT INTO leagues (provider, provider_id, name)
                VALUES ('api-football', $1, $2)
                RETURNING league_id
                """,
                f"event-test-{suffix}",
                f"Event identity test {suffix}",
            )
            home_team_id = await connection.fetchval(
                """
                INSERT INTO teams (provider, provider_id, name)
                VALUES ('api-football', $1, $2)
                RETURNING team_id
                """,
                home_provider_id,
                f"Home {suffix}",
            )
            away_team_id = await connection.fetchval(
                """
                INSERT INTO teams (provider, provider_id, name)
                VALUES ('api-football', $1, $2)
                RETURNING team_id
                """,
                away_provider_id,
                f"Away {suffix}",
            )
            match_id = await connection.fetchval(
                """
                INSERT INTO matches (
                    provider, provider_fixture_id, league_id, match_time, status,
                    home_team, away_team, home_team_id, away_team_id,
                    home_score, away_score
                )
                VALUES (
                    'api-football', $1, $2, now(), 'NS',
                    $3, $4, $5, $6, 0, 0
                )
                RETURNING local_match_id
                """,
                800000000 + int(suffix[:6], 16),
                league_id,
                f"Home {suffix}",
                f"Away {suffix}",
                home_team_id,
                away_team_id,
            )
        return {
            "suffix": suffix,
            "match_id": match_id,
            "home_team_id": home_team_id,
            "away_team_id": away_team_id,
            "home_provider_id": home_provider_id,
            "away_provider_id": away_provider_id,
        }
    finally:
        await connection.close()


async def _remove_match(fixture):
    connection = await asyncpg.connect(_raw_database_url())
    try:
        async with connection.transaction():
            await connection.execute(
                "DELETE FROM match_events WHERE match_id = $1",
                fixture["match_id"],
            )
            await connection.execute(
                "DELETE FROM matches WHERE local_match_id = $1",
                fixture["match_id"],
            )
            await connection.execute(
                "DELETE FROM teams WHERE team_id = ANY($1::int[])",
                [fixture["home_team_id"], fixture["away_team_id"]],
            )
            await connection.execute(
                "DELETE FROM leagues WHERE provider_id = $1",
                f"event-test-{fixture['suffix']}",
            )
            await connection.execute(
                "DELETE FROM players WHERE provider_id LIKE $1",
                f"event-player-{fixture['suffix']}%",
            )
    finally:
        await connection.close()


def _provider_event(provider_team_id, *, player_id=None):
    return {
        "time": {"elapsed": 10, "extra": None},
        "team": {"id": provider_team_id, "name": "Provider Team"},
        "player": (
            {"id": player_id, "name": "Savepoint Player"}
            if player_id is not None
            else {"id": None, "name": None}
        ),
        "assist": {"id": None, "name": None},
        "type": "Goal",
        "detail": None,
        "comments": None,
    }


class _Provider:
    def __init__(self, events):
        self.events = events

    async def get_match_events(self, _fixture_id):
        return {"response": self.events}


class _CreatePlayerResolver:
    async def resolve_provider_player_identity(self, *_args, **_kwargs):
        return type("Resolution", (), {"status": "CREATE_NEW", "local_player_id": None})()


class _CreatePlayerService:
    def __init__(self):
        self.player_identity_resolution_service = _CreatePlayerResolver()
        self.player_repository = type("Repository", (), {"upsert_one": object()})()

    @staticmethod
    def normalize_event_player(event):
        payload = event.get("player")
        if not isinstance(payload, dict) or payload.get("id") is None:
            return None
        return {
            "provider": "api-football",
            "provider_id": f"event-player-{payload['id']}",
            "name": payload.get("name") or "Player",
        }

    @staticmethod
    async def upsert_player(db, player_data):
        player = Player(
            provider=player_data["provider"],
            provider_id=player_data["provider_id"],
            name=player_data["name"],
        )
        db.add(player)
        await db.flush()
        return player


class _FailAfterReplaceRepository(EventRepository):
    async def replace_match_events(self, db, match_id, events):
        await super().replace_match_events(db, match_id, events)
        raise RuntimeError("injected Event persistence failure")


@pytest.mark.asyncio
async def test_real_savepoint_rollback_preserves_final_match_state_and_old_snapshot():
    fixture = await _seed_match()
    player_provider_id = f"event-player-{fixture['suffix']}-rollback"
    try:
        async with async_session() as session:
            async with session.begin():
                match = await session.get(Match, fixture["match_id"])
                match.status = "FT"
                lock = await acquire_resource_lock(session, "events", fixture["match_id"])
                assert lock is not None
                session.add(
                    MatchEvent(
                        match_id=fixture["match_id"],
                        time_elapsed=1,
                        team_id=fixture["home_team_id"],
                        team_name="Existing snapshot",
                        type="Goal",
                    )
                )
                await session.flush()
                service = EventSyncService(
                    event_provider=_Provider(
                        [
                            _provider_event(
                                int(fixture["home_provider_id"]),
                                player_id=f"{fixture['suffix']}-rollback",
                            )
                        ]
                    ),
                    event_repository=_FailAfterReplaceRepository(),
                    player_sync_service=_CreatePlayerService(),
                )
                with pytest.raises(RuntimeError, match="injected Event persistence failure"):
                    await service.refresh_match_events(
                        session,
                        fixture["match_id"],
                        provider_fixture_id=800000000 + int(fixture["suffix"][:6], 16),
                    )

        async with async_session() as session:
            match = await session.get(Match, fixture["match_id"])
            events = (
                await session.execute(
                    select(MatchEvent).where(MatchEvent.match_id == fixture["match_id"])
                )
            ).scalars().all()
            players = (
                await session.execute(
                    select(Player).where(Player.provider_id == player_provider_id)
                )
            ).scalars().all()
            assert match.status == "FT"
            assert [event.team_name for event in events] == ["Existing snapshot"]
            assert players == []
    finally:
        await _remove_match(fixture)


@pytest.mark.asyncio
async def test_postgresql_match_team_share_lock_blocks_identity_mutation():
    fixture = await _seed_match()
    first = await asyncpg.connect(_raw_database_url())
    second = await asyncpg.connect(_raw_database_url())
    first_transaction = first.transaction()
    second_transaction = second.transaction()
    try:
        await first_transaction.start()
        await first.fetchval(
            "SELECT team_id FROM teams WHERE team_id = $1 FOR SHARE",
            fixture["home_team_id"],
        )
        await second_transaction.start()
        await second.execute("SET LOCAL lock_timeout = '100ms'")
        with pytest.raises(asyncpg.LockNotAvailableError):
            await second.execute(
                "UPDATE teams SET provider_id = $1 WHERE team_id = $2",
                f"changed-{fixture['suffix']}",
                fixture["home_team_id"],
            )
        await second_transaction.rollback()
        await first_transaction.commit()

        async with second.transaction():
            await second.execute(
                "UPDATE teams SET provider_id = $1 WHERE team_id = $2",
                fixture["home_provider_id"],
                fixture["home_team_id"],
            )
    finally:
        if first.is_in_transaction():
            await first_transaction.rollback()
        if second.is_in_transaction():
            await second_transaction.rollback()
        await first.close()
        await second.close()
        await _remove_match(fixture)
