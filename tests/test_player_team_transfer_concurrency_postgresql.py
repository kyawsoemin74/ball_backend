import asyncio
import os
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from urllib.parse import urlparse
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.repositories.player_team_transfer_evidence_repository import (
    PENDING,
    PlayerTeamTransferEvidenceRepository,
)
from app.services.resource_lock import (
    acquire_resource_lock,
    release_resource_lock,
)
from app.models.team_squad_sync_state import TeamSquadSyncState
from app.repositories.player_repository import PlayerRepository
from app.repositories.team_repository import TeamRepository
from app.repositories.player_team_membership_repository import (
    PlayerTeamMembershipRepository,
)
from app.repositories.team_squad_sync_state_repository import (
    TeamSquadSyncStateRepository,
)
from app.services.player_team_membership_service import (
    PlayerTeamMembershipService,
)
from app.services import player_sync_service as player_sync_module
from app.services.player_sync_service import PlayerSyncService


TEST_DATABASE_URL = os.getenv("TRANSFER_AUDIT_TEST_DATABASE_URL")


def isolated_engine():
    if not TEST_DATABASE_URL:
        raise RuntimeError("TRANSFER_AUDIT_TEST_DATABASE_URL is not configured")
    url = TEST_DATABASE_URL
    if url.startswith("postgresql://"):
        url = url.replace("postgresql://", "postgresql+asyncpg://", 1)
    parsed = urlparse(url)
    if parsed.path.rsplit("/", 1)[-1] != "fover_transfer_audit_test":
        raise RuntimeError("Concurrency verification target must be fover_transfer_audit_test")
    return create_async_engine(url)


async def insert_verification_fixture(db):
    player_result = await db.execute(
        text(
            """
            INSERT INTO players (provider, provider_id, name, created_at, updated_at)
            VALUES ('api-football', 'concurrency-transfer-player', 'Concurrency Player', now(), now())
            ON CONFLICT (provider, provider_id) DO UPDATE SET updated_at = now()
            RETURNING player_id
            """
        )
    )
    player_id = player_result.scalar_one()

    old_team_result = await db.execute(
        text(
            """
            INSERT INTO teams (provider, provider_id, name, created_at, updated_at)
            VALUES ('api-football', 'concurrency-transfer-old-team', 'Concurrency Old Team', now(), now())
            ON CONFLICT (provider, provider_id) DO UPDATE SET updated_at = now()
            RETURNING team_id
            """
        )
    )
    old_team_id = old_team_result.scalar_one()

    new_team_result = await db.execute(
        text(
            """
            INSERT INTO teams (provider, provider_id, name, created_at, updated_at)
            VALUES ('api-football', 'concurrency-transfer-new-team', 'Concurrency New Team', now(), now())
            ON CONFLICT (provider, provider_id) DO UPDATE SET updated_at = now()
            RETURNING team_id
            """
        )
    )
    new_team_id = new_team_result.scalar_one()

    membership_result = await db.execute(
        text(
            """
            INSERT INTO player_team_memberships
            (player_id, team_id, provider, provider_team_id, valid_from, is_current, source, created_at, updated_at)
            VALUES (:player_id, :old_team_id, 'api-football', 'concurrency-transfer-old-team', now(), true, 'squad', now(), now())
            ON CONFLICT DO NOTHING
            RETURNING player_team_membership_id
            """
        ),
        {
            "player_id": player_id,
            "old_team_id": old_team_id,
        },
    )
    membership_id = membership_result.scalar_one_or_none()
    if membership_id is None:
        membership_id = await db.scalar(
            text(
                """
                SELECT player_team_membership_id
                FROM player_team_memberships
                WHERE player_id=:player_id
                  AND team_id=:old_team_id
                  AND is_current IS TRUE
                LIMIT 1
                """
            ),
            {"player_id": player_id, "old_team_id": old_team_id},
        )

    return player_id, old_team_id, new_team_id, membership_id


async def cleanup_fixture(db, player_id):
    await db.execute(
        text(
            """
            DELETE FROM player_team_transfer_evidence
            WHERE provider='api-football' AND player_id=:player_id
            """
        ),
        {"player_id": player_id},
    )
    await db.execute(
        text(
            """
            DELETE FROM player_team_memberships
            WHERE player_id=:player_id
            """
        ),
        {"player_id": player_id},
    )
    await db.execute(
        text(
            """
            DELETE FROM players
            WHERE player_id=:player_id
            """
        ),
        {"player_id": player_id},
    )
    await db.execute(
        text(
            """
            DELETE FROM teams
            WHERE provider='api-football'
              AND provider_id IN (
                'concurrency-transfer-old-team',
                'concurrency-transfer-new-team'
              )
            """
        )
    )


@pytest.mark.asyncio
async def test_concurrent_duplicate_pending_evidence_is_one_row():
    if not TEST_DATABASE_URL:
        pytest.skip("TRANSFER_AUDIT_TEST_DATABASE_URL is not configured")
    engine = isolated_engine()
    try:
        async with engine.begin() as setup_connection:
            setup_db = AsyncSession(bind=setup_connection, expire_on_commit=False)
            try:
                database_name = await setup_db.scalar(text("SELECT current_database()"))
                assert database_name == "fover_transfer_audit_test"
                player_id, old_team_id, new_team_id, membership_id = await insert_verification_fixture(
                    setup_db
                )
            finally:
                await setup_db.close()

        now = datetime.now(timezone.utc)

        async def create_pending_session():
            async with engine.begin() as connection:
                db = AsyncSession(bind=connection, expire_on_commit=False)
                try:
                    handle = await acquire_resource_lock(
                        db,
                        "player",
                        f"api-football:{player_id}",
                        blocking=True,
                    )
                    if handle is None:
                        return False
                    try:
                        repository = PlayerTeamTransferEvidenceRepository()
                        await repository.create_pending(
                            db,
                            provider="api-football",
                            player_id=player_id,
                            old_team_id=old_team_id,
                            new_team_id=new_team_id,
                            observed_at=now,
                            team_a_first_omission_generation=None,
                            team_b_first_generation=5,
                            team_b_last_generation=5,
                            team_b_last_observed_at=now,
                            old_membership_id=membership_id,
                        )
                        return True
                    finally:
                        await release_resource_lock(handle)
                finally:
                    await db.close()

        results = await asyncio.gather(
            create_pending_session(),
            create_pending_session(),
        )
        assert True in results

        async with engine.connect() as connection:
            db = AsyncSession(bind=connection, expire_on_commit=False)
            try:
                count = await db.scalar(
                    text(
                        """
                        SELECT count(*)
                        FROM player_team_transfer_evidence
                        WHERE provider='api-football'
                          AND player_id=:player_id
                          AND status='PENDING'
                        """
                    ),
                    {"player_id": player_id},
                )
                assert count == 1
                membership_count = await db.scalar(
                    text(
                        """
                        SELECT count(*)
                        FROM player_team_memberships
                        WHERE player_id=:player_id
                          AND is_current IS TRUE
                        """
                    ),
                    {"player_id": player_id},
                )
                assert membership_count == 1
            finally:
                await db.close()

        async with engine.begin() as cleanup_connection:
            cleanup_db = AsyncSession(bind=cleanup_connection, expire_on_commit=False)
            try:
                await cleanup_fixture(cleanup_db, player_id)
            finally:
                await cleanup_db.close()
    finally:
        await engine.dispose()


async def insert_pt_l1_team_and_player(db, suffix):
    team_id = await db.scalar(
        text(
            """
            INSERT INTO teams
            (provider, provider_id, name, created_at, updated_at)
            VALUES ('api-football', :provider_id, :name, now(), now())
            ON CONFLICT (provider, provider_id) DO UPDATE SET updated_at=now()
            RETURNING team_id
            """
        ),
        {
            "provider_id": f"910{suffix}",
            "name": f"PT-L1 Concurrent Team {suffix}",
        },
    )
    player_id = await db.scalar(
        text(
            """
            INSERT INTO players
            (provider, provider_id, name, created_at, updated_at)
            VALUES ('api-football', :provider_id, :name, now(), now())
            ON CONFLICT (provider, provider_id) DO UPDATE SET updated_at=now()
            RETURNING player_id
            """
        ),
        {
            "provider_id": f"920{suffix}",
            "name": f"PT-L1 Concurrent Player {suffix}",
        },
    )
    return int(team_id), int(player_id)


async def cleanup_pt_l1_team(db, team_id, player_id):
    await db.execute(
        text("DELETE FROM player_team_transfer_evidence WHERE player_id=:player_id"),
        {"player_id": player_id},
    )
    await db.execute(
        text("DELETE FROM player_team_memberships WHERE team_id=:team_id OR player_id=:player_id"),
        {"team_id": team_id, "player_id": player_id},
    )
    await db.execute(
        text("DELETE FROM team_squad_sync_state WHERE team_id=:team_id"),
        {"team_id": team_id},
    )
    await db.execute(
        text("DELETE FROM players WHERE player_id=:player_id"),
        {"player_id": player_id},
    )
    await db.execute(
        text("DELETE FROM teams WHERE team_id=:team_id"),
        {"team_id": team_id},
    )


def build_pt_l1_service():
    team_repository = TeamRepository()
    player_repository = PlayerRepository()
    membership_repository = PlayerTeamMembershipRepository()
    evidence_repository = PlayerTeamTransferEvidenceRepository()
    state_repository = TeamSquadSyncStateRepository()
    membership_service = PlayerTeamMembershipService(
        player_repository=player_repository,
        team_repository=team_repository,
        membership_repository=membership_repository,
        evidence_repository=evidence_repository,
        squad_sync_state_repository=state_repository,
    )

    class FakeProvider:
        client = object()

    return PlayerSyncService(
        player_provider=FakeProvider(),
        player_repository=player_repository,
        membership_service=membership_service,
        team_repository=team_repository,
        squad_sync_state_repository=state_repository,
    )


async def insert_concurrent_transfer_fixture(db, suffix):
    team_ids = {}
    team_provider_ids = {}
    for label, prefix in (("A", "940"), ("B", "950"), ("C", "960")):
        provider_id = f"{prefix}{suffix}"
        team_provider_ids[label] = provider_id
        team_ids[label] = await db.scalar(
            text(
                """
                INSERT INTO teams
                (provider, provider_id, name, created_at, updated_at)
                VALUES ('api-football', :provider_id, :name, now(), now())
                RETURNING team_id
                """
            ),
            {"provider_id": provider_id, "name": f"Concurrency Team {label} {suffix}"},
        )

    player_provider_id = f"930{suffix}"
    player_id = await db.scalar(
        text(
            """
            INSERT INTO players
            (provider, provider_id, name, created_at, updated_at)
            VALUES ('api-football', :provider_id, :name, now(), now())
            RETURNING player_id
            """
        ),
        {"provider_id": player_provider_id, "name": f"Concurrency Player {suffix}"},
    )
    membership_id = await db.scalar(
        text(
            """
            INSERT INTO player_team_memberships
            (player_id, team_id, provider, provider_team_id, valid_from,
             is_current, source, last_seen_generation, created_at, updated_at)
            VALUES (:player_id, :team_id, 'api-football', :provider_team_id, now(),
                    true, 'squad', 1, now(), now())
            RETURNING player_team_membership_id
            """
        ),
        {
            "player_id": player_id,
            "team_id": team_ids["A"],
            "provider_team_id": team_provider_ids["A"],
        },
    )
    return {
        "player_id": int(player_id),
        "player_provider_id": player_provider_id,
        "membership_id": int(membership_id),
        "team_ids": {key: int(value) for key, value in team_ids.items()},
        "team_provider_ids": team_provider_ids,
    }


async def cleanup_concurrent_transfer_fixture(db, fixture):
    player_id = fixture["player_id"]
    team_ids = list(fixture["team_ids"].values())
    await db.execute(
        text("DELETE FROM player_team_transfer_evidence WHERE player_id=:player_id"),
        {"player_id": player_id},
    )
    await db.execute(
        text("DELETE FROM player_team_memberships WHERE player_id=:player_id"),
        {"player_id": player_id},
    )
    await db.execute(
        text("DELETE FROM team_squad_sync_state WHERE team_id=ANY(:team_ids)"),
        {"team_ids": team_ids},
    )
    await db.execute(
        text("DELETE FROM players WHERE player_id=:player_id"),
        {"player_id": player_id},
    )
    await db.execute(
        text("DELETE FROM teams WHERE team_id=ANY(:team_ids)"),
        {"team_ids": team_ids},
    )


def squad_snapshot(fixture, label, *, present):
    return {
        "provider": "api-football",
        "team_provider_id": fixture["team_provider_ids"][label],
        "outcome": "SUCCESS_COMPLETE" if present else "SUCCESS_EMPTY",
        "players": (
            [
                {
                    "id": int(fixture["player_provider_id"]),
                    "name": "Concurrency Player",
                }
            ]
            if present
            else []
        ),
    }


async def run_team_snapshot(engine, fixture, label, *, present, barrier=None):
    if barrier is not None:
        await barrier.wait()
    async with engine.begin() as connection:
        db = AsyncSession(bind=connection, expire_on_commit=False)
        try:
            return await build_pt_l1_service().sync_team_squad(
                db,
                fixture["team_ids"][label],
                snapshot=squad_snapshot(fixture, label, present=present),
            )
        finally:
            await db.close()


@pytest.mark.asyncio
async def test_concurrent_team_a_omission_and_team_b_appearance_serialize():
    if not TEST_DATABASE_URL:
        pytest.skip("TRANSFER_AUDIT_TEST_DATABASE_URL is not configured")
    engine = isolated_engine()
    fixture = None
    try:
        async with engine.begin() as connection:
            db = AsyncSession(bind=connection, expire_on_commit=False)
            try:
                fixture = await insert_concurrent_transfer_fixture(
                    db, str(uuid4().int % 100000000).zfill(8)
                )
            finally:
                await db.close()

        barrier = asyncio.Barrier(2)
        results = await asyncio.gather(
            run_team_snapshot(engine, fixture, "A", present=False, barrier=barrier),
            run_team_snapshot(engine, fixture, "B", present=True, barrier=barrier),
        )
        assert all(result["success"] for result in results)

        async with engine.connect() as connection:
            row = (
                await connection.execute(
                    text(
                        """
                        SELECT e.status, e.old_team_id, e.new_team_id,
                               e.team_a_first_omission_generation,
                               e.team_a_confirmation_generation,
                               e.team_b_last_generation,
                               count(m.player_team_membership_id) FILTER (
                                   WHERE m.is_current IS TRUE
                               ) AS current_count,
                               max(m.team_id) FILTER (
                                   WHERE m.is_current IS TRUE
                               ) AS current_team_id
                        FROM player_team_transfer_evidence AS e
                        LEFT JOIN player_team_memberships AS m
                          ON m.player_id=e.player_id
                        WHERE e.player_id=:player_id AND e.status='PENDING'
                        GROUP BY e.transfer_id
                        """
                    ),
                    {"player_id": fixture["player_id"]},
                )
            ).one()
            assert row.status == "PENDING"
            assert row.old_team_id == fixture["team_ids"]["A"]
            assert row.new_team_id == fixture["team_ids"]["B"]
            assert row.team_a_first_omission_generation == 1
            assert row.team_a_confirmation_generation is None
            assert row.team_b_last_generation == 1
            assert row.current_count == 1
            assert row.current_team_id == fixture["team_ids"]["A"]
    finally:
        if fixture is not None:
            async with engine.begin() as connection:
                db = AsyncSession(bind=connection, expire_on_commit=False)
                try:
                    await cleanup_concurrent_transfer_fixture(db, fixture)
                finally:
                    await db.close()
        await engine.dispose()


@pytest.mark.asyncio
@pytest.mark.parametrize("order", ["a_then_b", "b_then_a"])
async def test_sequential_omission_and_appearance_orders_preserve_pending_membership(order):
    if not TEST_DATABASE_URL:
        pytest.skip("TRANSFER_AUDIT_TEST_DATABASE_URL is not configured")
    engine = isolated_engine()
    fixture = None
    try:
        async with engine.begin() as connection:
            db = AsyncSession(bind=connection, expire_on_commit=False)
            try:
                fixture = await insert_concurrent_transfer_fixture(
                    db, str(uuid4().int % 100000000).zfill(8)
                )
            finally:
                await db.close()

        operations = (
            (("A", False), ("B", True))
            if order == "a_then_b"
            else (("B", True), ("A", False))
        )
        for label, present in operations:
            result = await run_team_snapshot(
                engine, fixture, label, present=present
            )
            assert result["success"] is True

        async with engine.connect() as connection:
            evidence = (
                await connection.execute(
                    text(
                        """
                        SELECT status, team_a_first_omission_generation,
                               team_a_confirmation_generation,
                               team_b_last_generation, new_team_id
                        FROM player_team_transfer_evidence
                        WHERE player_id=:player_id
                        """
                    ),
                    {"player_id": fixture["player_id"]},
                )
            ).one()
            current = (
                await connection.execute(
                    text(
                        """
                        SELECT team_id
                        FROM player_team_memberships
                        WHERE player_id=:player_id AND is_current IS TRUE
                        """
                    ),
                    {"player_id": fixture["player_id"]},
                )
            ).one()
            assert evidence.status == "PENDING"
            assert evidence.team_a_first_omission_generation == 1
            assert evidence.team_a_confirmation_generation is None
            assert evidence.team_b_last_generation == 1
            assert evidence.new_team_id == fixture["team_ids"]["B"]
            assert current.team_id == fixture["team_ids"]["A"]
    finally:
        if fixture is not None:
            async with engine.begin() as connection:
                db = AsyncSession(bind=connection, expire_on_commit=False)
                try:
                    await cleanup_concurrent_transfer_fixture(db, fixture)
                finally:
                    await db.close()
        await engine.dispose()


@pytest.mark.asyncio
async def test_duplicate_team_a_omission_does_not_count_twice():
    if not TEST_DATABASE_URL:
        pytest.skip("TRANSFER_AUDIT_TEST_DATABASE_URL is not configured")
    engine = isolated_engine()
    fixture = None
    try:
        async with engine.begin() as connection:
            db = AsyncSession(bind=connection, expire_on_commit=False)
            try:
                fixture = await insert_concurrent_transfer_fixture(
                    db, str(uuid4().int % 100000000).zfill(8)
                )
            finally:
                await db.close()

        first = await run_team_snapshot(engine, fixture, "A", present=False)
        duplicate = await run_team_snapshot(engine, fixture, "A", present=False)
        assert first["success"] is duplicate["success"] is True
        assert first["generation"] == duplicate["generation"] == 1

        async with engine.connect() as connection:
            state = await connection.scalar(
                text(
                    """
                    SELECT successful_generation
                    FROM team_squad_sync_state WHERE team_id=:team_id
                    """
                ),
                {"team_id": fixture["team_ids"]["A"]},
            )
            evidence = (
                await connection.execute(
                    text(
                        """
                        SELECT status, team_a_first_omission_generation,
                               team_a_confirmation_generation
                        FROM player_team_transfer_evidence
                        WHERE player_id=:player_id
                        """
                    ),
                    {"player_id": fixture["player_id"]},
                )
            ).one()
            current_team_id = await connection.scalar(
                text(
                    """
                    SELECT team_id FROM player_team_memberships
                    WHERE player_id=:player_id AND is_current IS TRUE
                    """
                ),
                {"player_id": fixture["player_id"]},
            )
            assert state == 1
            assert evidence.status == "PENDING"
            assert evidence.team_a_first_omission_generation == 1
            assert evidence.team_a_confirmation_generation is None
            assert current_team_id == fixture["team_ids"]["A"]
    finally:
        if fixture is not None:
            async with engine.begin() as connection:
                db = AsyncSession(bind=connection, expire_on_commit=False)
                try:
                    await cleanup_concurrent_transfer_fixture(db, fixture)
                finally:
                    await db.close()
        await engine.dispose()


@pytest.mark.asyncio
async def test_two_workers_with_contradictory_teams_serialize_on_same_player():
    if not TEST_DATABASE_URL:
        pytest.skip("TRANSFER_AUDIT_TEST_DATABASE_URL is not configured")
    engine = isolated_engine()
    fixture = None
    try:
        async with engine.begin() as connection:
            db = AsyncSession(bind=connection, expire_on_commit=False)
            try:
                fixture = await insert_concurrent_transfer_fixture(
                    db, str(uuid4().int % 100000000).zfill(8)
                )
            finally:
                await db.close()

        barrier = asyncio.Barrier(2)
        results = await asyncio.gather(
            run_team_snapshot(engine, fixture, "B", present=True, barrier=barrier),
            run_team_snapshot(engine, fixture, "C", present=True, barrier=barrier),
        )
        assert all(result["success"] for result in results)

        async with engine.connect() as connection:
            evidence = (
                await connection.execute(
                    text(
                        """
                        SELECT status, rejection_reason
                        FROM player_team_transfer_evidence
                        WHERE player_id=:player_id
                        """
                    ),
                    {"player_id": fixture["player_id"]},
                )
            ).one()
            current = (
                await connection.execute(
                    text(
                        """
                        SELECT team_id
                        FROM player_team_memberships
                        WHERE player_id=:player_id AND is_current IS TRUE
                        """
                    ),
                    {"player_id": fixture["player_id"]},
                )
            ).one()
            assert evidence.status == "REJECTED"
            assert evidence.rejection_reason == "CONFLICTING_TEAM_EVIDENCE"
            assert current.team_id == fixture["team_ids"]["A"]
    finally:
        if fixture is not None:
            async with engine.begin() as connection:
                db = AsyncSession(bind=connection, expire_on_commit=False)
                try:
                    await cleanup_concurrent_transfer_fixture(db, fixture)
                finally:
                    await db.close()
        await engine.dispose()


@pytest.mark.asyncio
async def test_unrelated_player_advisory_locks_do_not_block_each_other():
    if not TEST_DATABASE_URL:
        pytest.skip("TRANSFER_AUDIT_TEST_DATABASE_URL is not configured")
    engine = isolated_engine()
    fixture = None
    second_player_id = None
    release_first = asyncio.Event()
    first_locked = asyncio.Event()
    second_locked = asyncio.Event()
    try:
        async with engine.begin() as connection:
            db = AsyncSession(bind=connection, expire_on_commit=False)
            try:
                fixture = await insert_concurrent_transfer_fixture(
                    db, str(uuid4().int % 100000000).zfill(8)
                )
                second_player_id = await db.scalar(
                    text(
                        """
                        INSERT INTO players
                        (provider, provider_id, name, created_at, updated_at)
                        VALUES ('api-football', :provider_id, 'Unrelated Player', now(), now())
                        RETURNING player_id
                        """
                    ),
                    {"provider_id": f"970{uuid4().int % 100000000}"},
                )
            finally:
                await db.close()

        async def hold_first_player_lock():
            async with engine.begin() as connection:
                db = AsyncSession(bind=connection, expire_on_commit=False)
                try:
                    await acquire_resource_lock(
                        db,
                        "player",
                        f"api-football:{fixture['player_id']}",
                        blocking=True,
                    )
                    first_locked.set()
                    await release_first.wait()
                finally:
                    await db.close()

        async def acquire_second_player_lock():
            await first_locked.wait()
            async with engine.begin() as connection:
                db = AsyncSession(bind=connection, expire_on_commit=False)
                try:
                    await acquire_resource_lock(
                        db,
                        "player",
                        f"api-football:{second_player_id}",
                        blocking=True,
                    )
                    second_locked.set()
                finally:
                    await db.close()

        first_task = asyncio.create_task(hold_first_player_lock())
        try:
            await asyncio.wait_for(acquire_second_player_lock(), timeout=3)
            assert second_locked.is_set()
        finally:
            release_first.set()
            await first_task
    finally:
        if fixture is not None:
            async with engine.begin() as connection:
                db = AsyncSession(bind=connection, expire_on_commit=False)
                try:
                    await cleanup_concurrent_transfer_fixture(db, fixture)
                    if second_player_id is not None:
                        await db.execute(
                            text("DELETE FROM players WHERE player_id=:player_id"),
                            {"player_id": second_player_id},
                        )
                finally:
                    await db.close()
        await engine.dispose()


@pytest.mark.asyncio
async def test_reappearance_races_with_confirmation_without_partial_transition():
    if not TEST_DATABASE_URL:
        pytest.skip("TRANSFER_AUDIT_TEST_DATABASE_URL is not configured")
    engine = isolated_engine()
    fixture = None
    try:
        async with engine.begin() as connection:
            db = AsyncSession(bind=connection, expire_on_commit=False)
            try:
                fixture = await insert_concurrent_transfer_fixture(
                    db, str(uuid4().int % 100000000).zfill(8)
                )
                now = datetime.now(timezone.utc)
                state_repository = TeamSquadSyncStateRepository()
                for label in ("A", "B"):
                    team_provider_id = fixture["team_provider_ids"][label]
                    digest = PlayerSyncService.build_squad_snapshot_digest(
                        team_provider_id,
                        [{"provider_id": fixture["player_provider_id"]}],
                    )
                    await state_repository.record_success(
                        db,
                        team_id=fixture["team_ids"][label],
                        outcome="SUCCESS_COMPLETE",
                        attempted_at=now,
                        completed_at=now,
                        player_count=1,
                        snapshot_digest=digest,
                        snapshot_digest_version=1,
                    )
                evidence = await PlayerTeamTransferEvidenceRepository().create_pending(
                    db,
                    provider="api-football",
                    player_id=fixture["player_id"],
                    old_team_id=fixture["team_ids"]["A"],
                    new_team_id=fixture["team_ids"]["B"],
                    observed_at=now,
                    team_a_first_omission_generation=1,
                    team_a_confirmation_generation=2,
                    team_a_last_observed_at=now,
                    team_b_first_generation=1,
                    team_b_last_generation=1,
                    team_b_last_observed_at=now,
                    old_membership_id=fixture["membership_id"],
                )
                assert evidence.status == PENDING
            finally:
                await db.close()

        barrier = asyncio.Barrier(2)
        results = await asyncio.gather(
            run_team_snapshot(engine, fixture, "A", present=True, barrier=barrier),
            run_team_snapshot(engine, fixture, "B", present=True, barrier=barrier),
        )
        assert all(result["success"] for result in results)

        async with engine.connect() as connection:
            current = (
                await connection.execute(
                    text(
                        """
                        SELECT team_id, count(*) OVER () AS current_count
                        FROM player_team_memberships
                        WHERE player_id=:player_id AND is_current IS TRUE
                        """
                    ),
                    {"player_id": fixture["player_id"]},
                )
            ).one()
            evidence_rows = (
                await connection.execute(
                    text(
                        """
                        SELECT status, old_team_id, new_team_id
                        FROM player_team_transfer_evidence
                        WHERE player_id=:player_id
                        ORDER BY transfer_id
                        """
                    ),
                    {"player_id": fixture["player_id"]},
                )
            ).all()
            assert current.current_count == 1
            if current.team_id == fixture["team_ids"]["A"]:
                assert not any(
                    row.status == "CONFIRMED"
                    and row.old_team_id == fixture["team_ids"]["A"]
                    and row.new_team_id == fixture["team_ids"]["B"]
                    for row in evidence_rows
                )
                assert any(row.status == "CANCELLED" for row in evidence_rows)
            else:
                assert current.team_id == fixture["team_ids"]["B"]
                assert any(
                    row.status == "CONFIRMED"
                    and row.old_team_id == fixture["team_ids"]["A"]
                    and row.new_team_id == fixture["team_ids"]["B"]
                    for row in evidence_rows
                )
                assert any(
                    row.status == "PENDING"
                    and row.old_team_id == fixture["team_ids"]["B"]
                    and row.new_team_id == fixture["team_ids"]["A"]
                    for row in evidence_rows
                )
    finally:
        if fixture is not None:
            async with engine.begin() as connection:
                db = AsyncSession(bind=connection, expire_on_commit=False)
                try:
                    await cleanup_concurrent_transfer_fixture(db, fixture)
                finally:
                    await db.close()
        await engine.dispose()


@pytest.mark.asyncio
async def test_current_membership_unique_index_remains_enforced():
    if not TEST_DATABASE_URL:
        pytest.skip("TRANSFER_AUDIT_TEST_DATABASE_URL is not configured")
    engine = isolated_engine()
    fixture = None
    try:
        async with engine.begin() as connection:
            db = AsyncSession(bind=connection, expire_on_commit=False)
            try:
                fixture = await insert_concurrent_transfer_fixture(
                    db, str(uuid4().int % 100000000).zfill(8)
                )
                index_exists = await db.scalar(
                    text(
                        """
                        SELECT EXISTS (
                            SELECT 1 FROM pg_indexes
                            WHERE schemaname=current_schema()
                              AND indexname='uq_player_team_membership_one_current'
                              AND indexdef ILIKE 'CREATE UNIQUE INDEX%'
                        )
                        """
                    )
                )
                assert index_exists is True
                with pytest.raises(IntegrityError):
                    async with db.begin_nested():
                        await db.execute(
                            text(
                                """
                                INSERT INTO player_team_memberships
                                (player_id, team_id, provider, provider_team_id,
                                 valid_from, is_current, source, created_at, updated_at)
                                VALUES (:player_id, :team_id, 'api-football',
                                        :provider_team_id, now(), true, 'squad',
                                        now(), now())
                                """
                            ),
                            {
                                "player_id": fixture["player_id"],
                                "team_id": fixture["team_ids"]["B"],
                                "provider_team_id": fixture["team_provider_ids"]["B"],
                            },
                        )
                current_count = await db.scalar(
                    text(
                        """
                        SELECT count(*) FROM player_team_memberships
                        WHERE player_id=:player_id AND is_current IS TRUE
                        """
                    ),
                    {"player_id": fixture["player_id"]},
                )
                assert current_count == 1
            finally:
                await db.close()
    finally:
        if fixture is not None:
            async with engine.begin() as connection:
                db = AsyncSession(bind=connection, expire_on_commit=False)
                try:
                    await cleanup_concurrent_transfer_fixture(db, fixture)
                finally:
                    await db.close()
        await engine.dispose()


@pytest.mark.asyncio
async def test_retryable_failure_rolls_back_snapshot_and_releases_player_lock(monkeypatch):
    if not TEST_DATABASE_URL:
        pytest.skip("TRANSFER_AUDIT_TEST_DATABASE_URL is not configured")
    engine = isolated_engine()
    fixture = None
    probe_results = []
    try:
        async with engine.begin() as connection:
            db = AsyncSession(bind=connection, expire_on_commit=False)
            try:
                fixture = await insert_concurrent_transfer_fixture(
                    db, str(uuid4().int % 100000000).zfill(8)
                )
                now = datetime.now(timezone.utc)
                team_b_digest = PlayerSyncService.build_squad_snapshot_digest(
                    fixture["team_provider_ids"]["B"],
                    [{"provider_id": fixture["player_provider_id"]}],
                )
                await TeamSquadSyncStateRepository().record_success(
                    db,
                    team_id=fixture["team_ids"]["B"],
                    outcome="SUCCESS_COMPLETE",
                    attempted_at=now,
                    completed_at=now,
                    player_count=1,
                    snapshot_digest=team_b_digest,
                    snapshot_digest_version=1,
                )
                await PlayerTeamTransferEvidenceRepository().create_pending(
                    db,
                    provider="api-football",
                    player_id=fixture["player_id"],
                    old_team_id=fixture["team_ids"]["A"],
                    new_team_id=fixture["team_ids"]["B"],
                    observed_at=now,
                    team_a_first_omission_generation=1,
                    team_a_confirmation_generation=2,
                    team_a_last_observed_at=now,
                    team_b_first_generation=1,
                    team_b_last_generation=1,
                    team_b_last_observed_at=now,
                    old_membership_id=fixture["membership_id"],
                )
            finally:
                await db.close()

        service = build_pt_l1_service()
        original_reconcile = service.membership_service.record_complete_squad
        calls = 0

        async def fail_once_after_membership_write(db, **kwargs):
            nonlocal calls
            calls += 1
            result = await original_reconcile(db, **kwargs)
            if calls == 1:
                await db.execute(
                    text(
                        "DO $$ BEGIN RAISE EXCEPTION 'retryable test failure' "
                        "USING ERRCODE = '40001'; END $$"
                    )
                )
            return result

        async def verify_lock_released(delay):
            await asyncio.sleep(delay)
            async with engine.begin() as connection:
                result = await connection.scalar(
                    text(
                        """
                        SELECT pg_try_advisory_xact_lock(
                            hashtextextended(:lock_identity, 0)
                        )
                        """
                    ),
                    {
                        "lock_identity": (
                            f"fover:sync:player:api-football:{fixture['player_id']}"
                        )
                    },
                )
                current_team_id = await connection.scalar(
                    text(
                        """
                        SELECT team_id FROM player_team_memberships
                        WHERE player_id=:player_id AND is_current IS TRUE
                        """
                    ),
                    {"player_id": fixture["player_id"]},
                )
                evidence_status = await connection.scalar(
                    text(
                        """
                        SELECT status FROM player_team_transfer_evidence
                        WHERE player_id=:player_id
                        """
                    ),
                    {"player_id": fixture["player_id"]},
                )
                target_membership_count = await connection.scalar(
                    text(
                        """
                        SELECT count(*) FROM player_team_memberships
                        WHERE player_id=:player_id AND team_id=:team_id
                        """
                    ),
                    {
                        "player_id": fixture["player_id"],
                        "team_id": fixture["team_ids"]["B"],
                    },
                )
                probe_results.append(
                    (
                        bool(result),
                        current_team_id,
                        evidence_status,
                        target_membership_count,
                    )
                )

        monkeypatch.setattr(
            player_sync_module,
            "asyncio",
            SimpleNamespace(sleep=verify_lock_released),
        )
        service.membership_service.record_complete_squad = fail_once_after_membership_write

        async with engine.begin() as connection:
            db = AsyncSession(bind=connection, expire_on_commit=False)
            try:
                result = await service.sync_team_squad(
                    db,
                    fixture["team_ids"]["B"],
                    snapshot=squad_snapshot(fixture, "B", present=True),
                )
                assert result["success"] is True
            finally:
                await db.close()

        assert calls == 2
        assert probe_results == [
            (
                True,
                fixture["team_ids"]["A"],
                "PENDING",
                0,
            )
        ]
        async with engine.connect() as connection:
            generation = await connection.scalar(
                text(
                    """
                    SELECT successful_generation FROM team_squad_sync_state
                    WHERE team_id=:team_id
                    """
                ),
                {"team_id": fixture["team_ids"]["B"]},
            )
            current_count = await connection.scalar(
                text(
                    """
                    SELECT count(*) FROM player_team_memberships
                    WHERE player_id=:player_id AND is_current IS TRUE
                    """
                ),
                {"player_id": fixture["player_id"]},
            )
            current_team_id = await connection.scalar(
                text(
                    """
                    SELECT team_id FROM player_team_memberships
                    WHERE player_id=:player_id AND is_current IS TRUE
                    """
                ),
                {"player_id": fixture["player_id"]},
            )
            evidence_status = await connection.scalar(
                text(
                    """
                    SELECT status FROM player_team_transfer_evidence
                    WHERE player_id=:player_id
                    """
                ),
                {"player_id": fixture["player_id"]},
            )
            historical_a_count = await connection.scalar(
                text(
                    """
                    SELECT count(*) FROM player_team_memberships
                    WHERE player_id=:player_id AND team_id=:team_id
                      AND is_current IS FALSE
                    """
                ),
                {
                    "player_id": fixture["player_id"],
                    "team_id": fixture["team_ids"]["A"],
                },
            )
            assert generation == 1
            assert current_count == 1
            assert current_team_id == fixture["team_ids"]["B"]
            assert evidence_status == "CONFIRMED"
            assert historical_a_count == 1
    finally:
        if fixture is not None:
            async with engine.begin() as connection:
                db = AsyncSession(bind=connection, expire_on_commit=False)
                try:
                    await cleanup_concurrent_transfer_fixture(db, fixture)
                finally:
                    await db.close()
        await engine.dispose()


@pytest.mark.asyncio
async def test_concurrent_identical_complete_snapshot_is_one_generation():
    if not TEST_DATABASE_URL:
        pytest.skip("TRANSFER_AUDIT_TEST_DATABASE_URL is not configured")
    engine = isolated_engine()
    suffix = str(uuid4().int % 100000000).zfill(8)
    team_id = player_id = None
    try:
        async with engine.begin() as setup_connection:
            setup_db = AsyncSession(bind=setup_connection, expire_on_commit=False)
            try:
                team_id, player_id = await insert_pt_l1_team_and_player(setup_db, suffix)
            finally:
                await setup_db.close()

        provider_team_id = f"910{suffix}"
        provider_player_id = f"920{suffix}"
        snapshot = {
            "provider": "api-football",
            "team_provider_id": provider_team_id,
            "outcome": "SUCCESS_COMPLETE",
            "players": [
                {
                    "id": int(provider_player_id),
                    "name": f"PT-L1 Concurrent Player {suffix}",
                }
            ],
        }
        barrier = asyncio.Barrier(2)

        async def run_snapshot():
            await barrier.wait()
            async with engine.begin() as connection:
                db = AsyncSession(bind=connection, expire_on_commit=False)
                try:
                    return await build_pt_l1_service().sync_team_squad(
                        db,
                        team_id,
                        snapshot=snapshot,
                    )
                finally:
                    await db.close()

        results = await asyncio.gather(run_snapshot(), run_snapshot())
        assert all(result["success"] for result in results)

        async with engine.connect() as connection:
            db = AsyncSession(bind=connection, expire_on_commit=False)
            try:
                state = await db.scalar(
                    text(
                        """
                        SELECT successful_generation
                        FROM team_squad_sync_state
                        WHERE team_id=:team_id
                        """
                    ),
                    {"team_id": team_id},
                )
                digest = await db.scalar(
                    text(
                        """
                        SELECT last_accepted_snapshot_digest
                        FROM team_squad_sync_state
                        WHERE team_id=:team_id
                        """
                    ),
                    {"team_id": team_id},
                )
                evidence_count = await db.scalar(
                    text(
                        """
                        SELECT count(*)
                        FROM player_team_transfer_evidence
                        WHERE player_id=:player_id
                        """
                    ),
                    {"player_id": player_id},
                )
                assert state == 1
                assert isinstance(digest, str) and len(digest) == 64
                assert evidence_count == 0
            finally:
                await db.close()
    finally:
        if team_id is not None and player_id is not None:
            async with engine.begin() as cleanup_connection:
                cleanup_db = AsyncSession(bind=cleanup_connection, expire_on_commit=False)
                try:
                    await cleanup_pt_l1_team(cleanup_db, team_id, player_id)
                finally:
                    await cleanup_db.close()
        await engine.dispose()


@pytest.mark.asyncio
async def test_concurrent_different_snapshots_serialize_once():
    if not TEST_DATABASE_URL:
        pytest.skip("TRANSFER_AUDIT_TEST_DATABASE_URL is not configured")
    engine = isolated_engine()
    suffix = str(uuid4().int % 100000000).zfill(8)
    team_id = player_id = None
    try:
        async with engine.begin() as setup_connection:
            setup_db = AsyncSession(bind=setup_connection, expire_on_commit=False)
            try:
                team_id, player_id = await insert_pt_l1_team_and_player(setup_db, suffix)
            finally:
                await setup_db.close()

        provider_team_id = f"910{suffix}"
        provider_player_id = f"920{suffix}"
        snapshots = [
            {
                "provider": "api-football",
                "team_provider_id": provider_team_id,
                "outcome": "SUCCESS_EMPTY",
                "players": [],
            },
            {
                "provider": "api-football",
                "team_provider_id": provider_team_id,
                "outcome": "SUCCESS_COMPLETE",
                "players": [
                    {
                        "id": int(provider_player_id),
                        "name": f"PT-L1 Concurrent Player {suffix}",
                    }
                ],
            },
        ]
        barrier = asyncio.Barrier(2)

        async def run_snapshot(snapshot):
            await barrier.wait()
            async with engine.begin() as connection:
                db = AsyncSession(bind=connection, expire_on_commit=False)
                try:
                    return await build_pt_l1_service().sync_team_squad(
                        db,
                        team_id,
                        snapshot=snapshot,
                    )
                finally:
                    await db.close()

        results = await asyncio.gather(
            run_snapshot(snapshots[0]),
            run_snapshot(snapshots[1]),
        )
        assert all(result["success"] for result in results)

        async with engine.connect() as connection:
            db = AsyncSession(bind=connection, expire_on_commit=False)
            try:
                state = await db.scalar(
                    text(
                        """
                        SELECT successful_generation
                        FROM team_squad_sync_state
                        WHERE team_id=:team_id
                        """
                    ),
                    {"team_id": team_id},
                )
                digest = await db.scalar(
                    text(
                        """
                        SELECT last_accepted_snapshot_digest
                        FROM team_squad_sync_state
                        WHERE team_id=:team_id
                        """
                    ),
                    {"team_id": team_id},
                )
                assert state == 2
                assert isinstance(digest, str) and len(digest) == 64
            finally:
                await db.close()
    finally:
        if team_id is not None and player_id is not None:
            async with engine.begin() as cleanup_connection:
                cleanup_db = AsyncSession(bind=cleanup_connection, expire_on_commit=False)
                try:
                    await cleanup_pt_l1_team(cleanup_db, team_id, player_id)
                finally:
                    await cleanup_db.close()
        await engine.dispose()


@pytest.mark.asyncio
async def test_concurrent_empty_snapshots_are_one_generation():
    if not TEST_DATABASE_URL:
        pytest.skip("TRANSFER_AUDIT_TEST_DATABASE_URL is not configured")
    engine = isolated_engine()
    suffix = str(uuid4().int % 100000000).zfill(8)
    team_id = player_id = None
    try:
        async with engine.begin() as setup_connection:
            setup_db = AsyncSession(bind=setup_connection, expire_on_commit=False)
            try:
                team_id, player_id = await insert_pt_l1_team_and_player(setup_db, suffix)
            finally:
                await setup_db.close()

        provider_team_id = f"910{suffix}"
        snapshot = {
            "provider": "api-football",
            "team_provider_id": provider_team_id,
            "outcome": "SUCCESS_EMPTY",
            "players": [],
        }
        barrier = asyncio.Barrier(2)

        async def run_snapshot():
            await barrier.wait()
            async with engine.begin() as connection:
                db = AsyncSession(bind=connection, expire_on_commit=False)
                try:
                    return await build_pt_l1_service().sync_team_squad(
                        db,
                        team_id,
                        snapshot=snapshot,
                    )
                finally:
                    await db.close()

        results = await asyncio.gather(run_snapshot(), run_snapshot())
        assert all(result["success"] for result in results)

        async with engine.connect() as connection:
            db = AsyncSession(bind=connection, expire_on_commit=False)
            try:
                state = await db.scalar(
                    text(
                        "SELECT successful_generation FROM team_squad_sync_state WHERE team_id=:team_id"
                    ),
                    {"team_id": team_id},
                )
                evidence_count = await db.scalar(
                    text(
                        "SELECT count(*) FROM player_team_transfer_evidence WHERE player_id=:player_id"
                    ),
                    {"player_id": player_id},
                )
                assert state == 1
                assert evidence_count == 0
            finally:
                await db.close()
    finally:
        if team_id is not None and player_id is not None:
            async with engine.begin() as cleanup_connection:
                cleanup_db = AsyncSession(bind=cleanup_connection, expire_on_commit=False)
                try:
                    await cleanup_pt_l1_team(cleanup_db, team_id, player_id)
                finally:
                    await cleanup_db.close()
        await engine.dispose()


@pytest.mark.asyncio
async def test_transaction_rollback_and_retry_are_atomic():
    if not TEST_DATABASE_URL:
        pytest.skip("TRANSFER_AUDIT_TEST_DATABASE_URL is not configured")
    engine = isolated_engine()
    suffix = str(uuid4().int % 100000000).zfill(8)
    team_id = player_id = None
    try:
        async with engine.begin() as setup_connection:
            setup_db = AsyncSession(bind=setup_connection, expire_on_commit=False)
            try:
                team_id, player_id = await insert_pt_l1_team_and_player(setup_db, suffix)
            finally:
                await setup_db.close()

        repository = TeamSquadSyncStateRepository()
        now = datetime.now(timezone.utc)
        digest = "b" * 64

        try:
            async with engine.begin() as connection:
                db = AsyncSession(bind=connection, expire_on_commit=False)
                try:
                    await repository.record_success(
                        db,
                        team_id=team_id,
                        outcome="SUCCESS_COMPLETE",
                        attempted_at=now,
                        completed_at=now,
                        player_count=1,
                        snapshot_digest=digest,
                        snapshot_digest_version=1,
                        advance_generation=True,
                    )
                    raise RuntimeError("controlled rollback injection")
                finally:
                    await db.close()
        except RuntimeError:
            pass

        async with engine.connect() as connection:
            db = AsyncSession(bind=connection, expire_on_commit=False)
            try:
                state = await db.scalar(
                    text(
                        """
                        SELECT successful_generation
                        FROM team_squad_sync_state
                        WHERE team_id=:team_id
                        """
                    ),
                    {"team_id": team_id},
                )
                assert state is None
            finally:
                await db.close()

        async with engine.begin() as connection:
            db = AsyncSession(bind=connection, expire_on_commit=False)
            try:
                await repository.record_success(
                    db,
                    team_id=team_id,
                    outcome="SUCCESS_COMPLETE",
                    attempted_at=now,
                    completed_at=now,
                    player_count=1,
                    snapshot_digest=digest,
                    snapshot_digest_version=1,
                    advance_generation=True,
                )
            finally:
                await db.close()

        async with engine.connect() as connection:
            db = AsyncSession(bind=connection, expire_on_commit=False)
            try:
                state = await db.scalar(
                    text(
                        """
                        SELECT successful_generation
                        FROM team_squad_sync_state
                        WHERE team_id=:team_id
                        """
                    ),
                    {"team_id": team_id},
                )
                persisted_digest = await db.scalar(
                    text(
                        """
                        SELECT last_accepted_snapshot_digest
                        FROM team_squad_sync_state
                        WHERE team_id=:team_id
                        """
                    ),
                    {"team_id": team_id},
                )
                assert state == 1
                assert persisted_digest == digest
            finally:
                await db.close()
    finally:
        if team_id is not None and player_id is not None:
            async with engine.begin() as cleanup_connection:
                cleanup_db = AsyncSession(bind=cleanup_connection, expire_on_commit=False)
                try:
                    await cleanup_pt_l1_team(cleanup_db, team_id, player_id)
                finally:
                    await cleanup_db.close()
        await engine.dispose()




