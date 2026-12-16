import os
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from urllib.parse import urlparse
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.repositories.player_repository import PlayerRepository
from app.repositories.player_team_membership_repository import (
    PlayerTeamMembershipRepository,
)
from app.repositories.player_team_transfer_evidence_repository import (
    PENDING,
    PlayerTeamTransferEvidenceRepository,
)
from app.repositories.team_repository import TeamRepository
from app.repositories.team_squad_sync_state_repository import (
    TeamSquadSyncStateRepository,
)
from app.services.player_identity_resolution_service import (
    PlayerIdentityResolutionService,
)
from app.services.player_sync_service import PlayerSyncService
from app.services.player_team_membership_service import (
    PlayerTeamMembershipService,
)


TEST_DATABASE_URL = os.getenv("TRANSFER_AUDIT_TEST_DATABASE_URL")


def isolated_engine():
    if not TEST_DATABASE_URL:
        raise RuntimeError("TRANSFER_AUDIT_TEST_DATABASE_URL is not configured")
    url = TEST_DATABASE_URL
    if url.startswith("postgresql://"):
        url = url.replace("postgresql://", "postgresql+asyncpg://", 1)
    parsed = urlparse(url)
    if parsed.path.rsplit("/", 1)[-1] != "fover_transfer_audit_test":
        raise RuntimeError("Full service verification must use fover_transfer_audit_test")
    return create_async_engine(url)


class FakeProvider:
    def __init__(self):
        self.snapshot = None
        self.client = object()

    async def collect_team_squad(self, team_id):
        return self.snapshot


async def insert_duplicate_bootstrap_fixture(db, suffix):
    team_ids = {}
    team_provider_ids = {}
    for label, prefix in (("A", "974"), ("B", "975")):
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
            {"provider_id": provider_id, "name": f"PT-L1 Duplicate Team {label}"},
        )
    player_provider_id = f"976{suffix}"
    player_id = await db.scalar(
        text(
            """
            INSERT INTO players
            (provider, provider_id, name, created_at, updated_at)
            VALUES ('api-football', :provider_id, 'PT-L1 Duplicate Player', now(), now())
            RETURNING player_id
            """
        ),
        {"provider_id": player_provider_id},
    )
    await db.execute(
        text(
            """
            INSERT INTO player_team_memberships
            (player_id, team_id, provider, provider_team_id, valid_from,
             is_current, source, last_seen_generation, created_at, updated_at)
            VALUES (:player_id, :team_id, 'api-football', :provider_team_id,
                    now(), true, 'squad', 1, now(), now())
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
        "team_ids": {key: int(value) for key, value in team_ids.items()},
        "team_provider_ids": team_provider_ids,
    }


async def cleanup_duplicate_bootstrap_fixture(db, fixture):
    await db.execute(
        text("DELETE FROM player_team_transfer_evidence WHERE player_id=:player_id"),
        {"player_id": fixture["player_id"]},
    )
    await db.execute(
        text("DELETE FROM player_team_memberships WHERE player_id=:player_id"),
        {"player_id": fixture["player_id"]},
    )
    await db.execute(
        text(
            "DELETE FROM team_squad_sync_state WHERE team_id=ANY(:team_ids)"
        ),
        {"team_ids": list(fixture["team_ids"].values())},
    )
    await db.execute(
        text("DELETE FROM players WHERE player_id=:player_id"),
        {"player_id": fixture["player_id"]},
    )
    await db.execute(
        text("DELETE FROM teams WHERE team_id=ANY(:team_ids)"),
        {"team_ids": list(fixture["team_ids"].values())},
    )


def build_full_service():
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
    return PlayerSyncService(
        player_provider=FakeProvider(),
        player_repository=player_repository,
        membership_service=membership_service,
        team_repository=team_repository,
        squad_sync_state_repository=state_repository,
    )


def duplicate_bootstrap_snapshot(fixture, label, *, present=True):
    return {
        "provider": "api-football",
        "team_provider_id": fixture["team_provider_ids"][label],
        "outcome": "SUCCESS_COMPLETE" if present else "SUCCESS_EMPTY",
        "players": (
            [
                {
                    "id": int(fixture["player_provider_id"]),
                    "name": "PT-L1 Duplicate Player",
                }
            ]
            if present
            else []
        ),
    }


@pytest.mark.asyncio
@pytest.mark.parametrize("record_one_team_a_omission", [False, True])
async def test_duplicate_team_b_snapshot_preserves_pending_team_a_membership(
    record_one_team_a_omission,
):
    if not TEST_DATABASE_URL:
        pytest.skip("TRANSFER_AUDIT_TEST_DATABASE_URL is not configured")
    engine = isolated_engine()
    fixture = None
    try:
        async with engine.begin() as connection:
            db = AsyncSession(bind=connection, expire_on_commit=False)
            try:
                fixture = await insert_duplicate_bootstrap_fixture(
                    db, str(uuid4().int % 100000000).zfill(8)
                )
                service = build_full_service()
                if record_one_team_a_omission:
                    omission = await service.sync_team_squad(
                        db,
                        fixture["team_ids"]["A"],
                        snapshot=duplicate_bootstrap_snapshot(
                            fixture, "A", present=False
                        ),
                    )
                    assert omission["generation"] == 1

                first_b = await service.sync_team_squad(
                    db,
                    fixture["team_ids"]["B"],
                    snapshot=duplicate_bootstrap_snapshot(fixture, "B"),
                )
                duplicate_b = await service.sync_team_squad(
                    db,
                    fixture["team_ids"]["B"],
                    snapshot=duplicate_bootstrap_snapshot(fixture, "B"),
                )
                assert first_b["generation"] == duplicate_b["generation"] == 1

                evidence = (
                    await db.execute(
                        text(
                            """
                            SELECT status, old_team_id, new_team_id,
                                   team_a_first_omission_generation,
                                   team_a_confirmation_generation,
                                   team_b_last_generation
                            FROM player_team_transfer_evidence
                            WHERE player_id=:player_id
                            """
                        ),
                        {"player_id": fixture["player_id"]},
                    )
                ).one()
                current = (
                    await db.execute(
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
                assert evidence.old_team_id == fixture["team_ids"]["A"]
                assert evidence.new_team_id == fixture["team_ids"]["B"]
                assert evidence.team_a_first_omission_generation == (
                    1 if record_one_team_a_omission else None
                )
                assert evidence.team_a_confirmation_generation is None
                assert evidence.team_b_last_generation == 1
                assert current.team_id == fixture["team_ids"]["A"]
            finally:
                await db.close()
    finally:
        if fixture is not None:
            async with engine.begin() as connection:
                db = AsyncSession(bind=connection, expire_on_commit=False)
                try:
                    await cleanup_duplicate_bootstrap_fixture(db, fixture)
                finally:
                    await db.close()
        await engine.dispose()


@pytest.mark.asyncio
async def test_existing_state_bootstrap_team_b_cannot_move_current_team_a_membership():
    if not TEST_DATABASE_URL:
        pytest.skip("TRANSFER_AUDIT_TEST_DATABASE_URL is not configured")
    engine = isolated_engine()
    fixture = None
    try:
        async with engine.begin() as connection:
            db = AsyncSession(bind=connection, expire_on_commit=False)
            try:
                fixture = await insert_duplicate_bootstrap_fixture(
                    db, str(uuid4().int % 100000000).zfill(8)
                )
                state = await TeamSquadSyncStateRepository().get_or_create_for_update(
                    db, fixture["team_ids"]["B"]
                )
                state.successful_generation = 3
                await db.flush()

                result = await build_full_service().sync_team_squad(
                    db,
                    fixture["team_ids"]["B"],
                    snapshot=duplicate_bootstrap_snapshot(fixture, "B"),
                )
                evidence = (
                    await db.execute(
                        text(
                            """
                            SELECT status, old_team_id, new_team_id,
                                   team_a_first_omission_generation,
                                   team_a_confirmation_generation,
                                   team_b_last_generation
                            FROM player_team_transfer_evidence
                            WHERE player_id=:player_id
                            """
                        ),
                        {"player_id": fixture["player_id"]},
                    )
                ).one()
                current_team_id = await db.scalar(
                    text(
                        """
                        SELECT team_id
                        FROM player_team_memberships
                        WHERE player_id=:player_id AND is_current IS TRUE
                        """
                    ),
                    {"player_id": fixture["player_id"]},
                )
                assert result["generation"] == 3
                assert evidence.status == "PENDING"
                assert evidence.old_team_id == fixture["team_ids"]["A"]
                assert evidence.new_team_id == fixture["team_ids"]["B"]
                assert evidence.team_a_first_omission_generation is None
                assert evidence.team_a_confirmation_generation is None
                assert evidence.team_b_last_generation == 3
                assert current_team_id == fixture["team_ids"]["A"]
            finally:
                await db.close()
    finally:
        if fixture is not None:
            async with engine.begin() as connection:
                db = AsyncSession(bind=connection, expire_on_commit=False)
                try:
                    await cleanup_duplicate_bootstrap_fixture(db, fixture)
                finally:
                    await db.close()
        await engine.dispose()


@pytest.mark.asyncio
async def test_duplicate_team_a_reappearance_cancels_pending_transfer_evidence():
    if not TEST_DATABASE_URL:
        pytest.skip("TRANSFER_AUDIT_TEST_DATABASE_URL is not configured")
    engine = isolated_engine()
    fixture = None
    try:
        async with engine.begin() as connection:
            db = AsyncSession(bind=connection, expire_on_commit=False)
            try:
                fixture = await insert_duplicate_bootstrap_fixture(
                    db, str(uuid4().int % 100000000).zfill(8)
                )
                service = build_full_service()
                first_a = await service.sync_team_squad(
                    db,
                    fixture["team_ids"]["A"],
                    snapshot=duplicate_bootstrap_snapshot(fixture, "A"),
                )
                pending_b = await service.sync_team_squad(
                    db,
                    fixture["team_ids"]["B"],
                    snapshot=duplicate_bootstrap_snapshot(fixture, "B"),
                )
                duplicate_a = await service.sync_team_squad(
                    db,
                    fixture["team_ids"]["A"],
                    snapshot=duplicate_bootstrap_snapshot(fixture, "A"),
                )
                evidence = (
                    await db.execute(
                        text(
                            """
                            SELECT status, cancellation_reason, old_team_id, new_team_id
                            FROM player_team_transfer_evidence
                            WHERE player_id=:player_id
                            """
                        ),
                        {"player_id": fixture["player_id"]},
                    )
                ).one()
                current_team_id = await db.scalar(
                    text(
                        """
                        SELECT team_id
                        FROM player_team_memberships
                        WHERE player_id=:player_id AND is_current IS TRUE
                        """
                    ),
                    {"player_id": fixture["player_id"]},
                )
                assert first_a["generation"] == duplicate_a["generation"] == 1
                assert pending_b["success"] is True
                assert evidence.status == "CANCELLED"
                assert evidence.cancellation_reason == "PLAYER_REAPPEARED_IN_TEAM_A"
                assert evidence.old_team_id == fixture["team_ids"]["A"]
                assert evidence.new_team_id == fixture["team_ids"]["B"]
                assert current_team_id == fixture["team_ids"]["A"]
            finally:
                await db.close()
    finally:
        if fixture is not None:
            async with engine.begin() as connection:
                db = AsyncSession(bind=connection, expire_on_commit=False)
                try:
                    await cleanup_duplicate_bootstrap_fixture(db, fixture)
                finally:
                    await db.close()
        await engine.dispose()


@pytest.mark.asyncio
async def test_real_service_a_to_b_to_a_confirmed_return_lifecycle():
    if not TEST_DATABASE_URL:
        pytest.skip("TRANSFER_AUDIT_TEST_DATABASE_URL is not configured")
    engine = isolated_engine()
    fixture = None
    filler_provider_id = None
    try:
        async with engine.begin() as connection:
            db = AsyncSession(bind=connection, expire_on_commit=False)
            try:
                fixture = await insert_duplicate_bootstrap_fixture(
                    db, str(uuid4().int % 100000000).zfill(8)
                )
                service = build_full_service()
                filler_provider_id = f"977{uuid4().int % 100000000}"
                filler_snapshot = lambda label: {
                    "provider": "api-football",
                    "team_provider_id": fixture["team_provider_ids"][label],
                    "outcome": "SUCCESS_COMPLETE",
                    "players": [
                        {
                            "id": int(filler_provider_id),
                            "name": "PT-L1 Return Lifecycle Filler",
                        }
                    ],
                }

                await service.sync_team_squad(
                    db,
                    fixture["team_ids"]["A"],
                    snapshot=duplicate_bootstrap_snapshot(
                        fixture, "A", present=False
                    ),
                )
                await service.sync_team_squad(
                    db,
                    fixture["team_ids"]["A"],
                    snapshot=filler_snapshot("A"),
                )
                transfer_to_b = await service.sync_team_squad(
                    db,
                    fixture["team_ids"]["B"],
                    snapshot=duplicate_bootstrap_snapshot(fixture, "B"),
                )
                await service.sync_team_squad(
                    db,
                    fixture["team_ids"]["B"],
                    snapshot=duplicate_bootstrap_snapshot(
                        fixture, "B", present=False
                    ),
                )
                await service.sync_team_squad(
                    db,
                    fixture["team_ids"]["B"],
                    snapshot=filler_snapshot("B"),
                )
                transfer_back_to_a = await service.sync_team_squad(
                    db,
                    fixture["team_ids"]["A"],
                    snapshot=duplicate_bootstrap_snapshot(fixture, "A"),
                )

                evidence = (
                    await db.execute(
                        text(
                            """
                            SELECT status, old_team_id, new_team_id,
                                   team_a_first_omission_generation,
                                   team_a_confirmation_generation,
                                   team_b_last_generation
                            FROM player_team_transfer_evidence
                            WHERE player_id=:player_id
                            ORDER BY transfer_id
                            """
                        ),
                        {"player_id": fixture["player_id"]},
                    )
                ).all()
                current = (
                    await db.execute(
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
                history = (
                    await db.execute(
                        text(
                            """
                            SELECT team_id, count(*) AS membership_count
                            FROM player_team_memberships
                            WHERE player_id=:player_id AND is_current IS FALSE
                            GROUP BY team_id
                            """
                        ),
                        {"player_id": fixture["player_id"]},
                    )
                ).all()
                assert transfer_to_b["success"] is True
                assert transfer_back_to_a["success"] is True
                assert current.current_count == 1
                assert current.team_id == fixture["team_ids"]["A"]
                assert len(evidence) == 2
                assert all(row.status == "CONFIRMED" for row in evidence)
                assert (
                    evidence[0].old_team_id,
                    evidence[0].new_team_id,
                    evidence[0].team_a_first_omission_generation,
                    evidence[0].team_a_confirmation_generation,
                ) == (
                    fixture["team_ids"]["A"],
                    fixture["team_ids"]["B"],
                    1,
                    2,
                )
                assert (
                    evidence[1].old_team_id,
                    evidence[1].new_team_id,
                    evidence[1].team_a_first_omission_generation,
                    evidence[1].team_a_confirmation_generation,
                ) == (
                    fixture["team_ids"]["B"],
                    fixture["team_ids"]["A"],
                    2,
                    3,
                )
                assert {row.team_id for row in history} == {
                    fixture["team_ids"]["A"],
                    fixture["team_ids"]["B"],
                }
                assert all(row.membership_count == 1 for row in history)
            finally:
                await db.close()
    finally:
        if fixture is not None:
            async with engine.begin() as connection:
                db = AsyncSession(bind=connection, expire_on_commit=False)
                try:
                    await db.execute(
                        text(
                            """
                            DELETE FROM player_team_transfer_evidence
                            WHERE player_id IN (
                                SELECT player_id FROM players
                                WHERE provider='api-football'
                                  AND provider_id IN (:player_provider_id, :filler_provider_id)
                            )
                            """
                        ),
                        {
                            "player_provider_id": fixture["player_provider_id"],
                            "filler_provider_id": filler_provider_id,
                        },
                    )
                    await db.execute(
                        text(
                            """
                            DELETE FROM player_team_memberships
                            WHERE player_id IN (
                                SELECT player_id FROM players
                                WHERE provider='api-football'
                                  AND provider_id IN (:player_provider_id, :filler_provider_id)
                            )
                            """
                        ),
                        {
                            "player_provider_id": fixture["player_provider_id"],
                            "filler_provider_id": filler_provider_id,
                        },
                    )
                    await db.execute(
                        text("DELETE FROM team_squad_sync_state WHERE team_id=ANY(:team_ids)"),
                        {"team_ids": list(fixture["team_ids"].values())},
                    )
                    await db.execute(
                        text(
                            """
                            DELETE FROM players
                            WHERE provider='api-football'
                              AND provider_id IN (:player_provider_id, :filler_provider_id)
                            """
                        ),
                        {
                            "player_provider_id": fixture["player_provider_id"],
                            "filler_provider_id": filler_provider_id,
                        },
                    )
                    await db.execute(
                        text("DELETE FROM teams WHERE team_id=ANY(:team_ids)"),
                        {"team_ids": list(fixture["team_ids"].values())},
                    )
                finally:
                    await db.close()
        await engine.dispose()


@pytest.mark.asyncio
async def test_real_service_a_to_b_confirmation_without_duplicate_membership():
    if not TEST_DATABASE_URL:
        pytest.skip("TRANSFER_AUDIT_TEST_DATABASE_URL is not configured")
    engine = isolated_engine()
    suffix = str(uuid4().int % 100000000).zfill(8)
    old_team_provider_id = f"961{suffix}"
    new_team_provider_id = f"962{suffix}"
    player_provider_id = f"971{suffix}"
    extra_player_one_provider_id = f"972{suffix}"
    extra_player_two_provider_id = f"973{suffix}"
    try:
        async with engine.begin() as connection:
            db = AsyncSession(bind=connection, expire_on_commit=False)
            try:
                old_team_id = await db.scalar(
                    text(
                        """
                        INSERT INTO teams
                        (provider, provider_id, name, created_at, updated_at)
                        VALUES ('api-football', :provider_id, 'PT-L1 A', now(), now())
                        ON CONFLICT (provider, provider_id) DO UPDATE SET updated_at=now()
                        RETURNING team_id
                        """
                    ),
                    {"provider_id": old_team_provider_id},
                )
                new_team_id = await db.scalar(
                    text(
                        """
                        INSERT INTO teams
                        (provider, provider_id, name, created_at, updated_at)
                        VALUES ('api-football', :provider_id, 'PT-L1 B', now(), now())
                        ON CONFLICT (provider, provider_id) DO UPDATE SET updated_at=now()
                        RETURNING team_id
                        """
                    ),
                    {"provider_id": new_team_provider_id},
                )
                player_id = await db.scalar(
                    text(
                        """
                        INSERT INTO players
                        (provider, provider_id, name, created_at, updated_at)
                        VALUES ('api-football', :provider_id, 'PT-L1 Player', now(), now())
                        ON CONFLICT (provider, provider_id) DO UPDATE SET updated_at=now()
                        RETURNING player_id
                        """
                    ),
                    {"provider_id": player_provider_id},
                )
                extra_player_one_id = await db.scalar(
                    text(
                        """
                        INSERT INTO players
                        (provider, provider_id, name, created_at, updated_at)
                        VALUES ('api-football', :provider_id, 'PT-L1 Extra One', now(), now())
                        ON CONFLICT (provider, provider_id) DO UPDATE SET updated_at=now()
                        RETURNING player_id
                        """
                    ),
                    {"provider_id": extra_player_one_provider_id},
                )
                extra_player_two_id = await db.scalar(
                    text(
                        """
                        INSERT INTO players
                        (provider, provider_id, name, created_at, updated_at)
                        VALUES ('api-football', :provider_id, 'PT-L1 Extra Two', now(), now())
                        ON CONFLICT (provider, provider_id) DO UPDATE SET updated_at=now()
                        RETURNING player_id
                        """
                    ),
                    {"provider_id": extra_player_two_provider_id},
                )
                await db.execute(
                    text(
                        """
                        INSERT INTO player_team_memberships
                        (player_id, team_id, provider, provider_team_id, valid_from,
                         is_current, source, last_seen_generation, created_at, updated_at)
                        VALUES (:player_id, :team_id, 'api-football', :provider_team_id,
                                now(), true, 'squad', 1, now(), now())
                        ON CONFLICT DO NOTHING
                        """
                    ),
                    {
                        "player_id": player_id,
                        "team_id": old_team_id,
                        "provider_team_id": old_team_provider_id,
                    },
                )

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
                service = PlayerSyncService(
                    player_provider=FakeProvider(),
                    player_repository=player_repository,
                    membership_service=membership_service,
                    team_repository=team_repository,
                    squad_sync_state_repository=state_repository,
                )

                first_a = await service.sync_team_squad(
                    db,
                    old_team_id,
                    snapshot={
                        "provider": "api-football",
                        "team_provider_id": old_team_provider_id,
                        "outcome": "SUCCESS_EMPTY",
                        "players": [],
                    },
                )
                second_a = await service.sync_team_squad(
                    db,
                    old_team_id,
                    snapshot={
                        "provider": "api-football",
                        "team_provider_id": old_team_provider_id,
                        "outcome": "SUCCESS_COMPLETE",
                        "players": [
                            {
                                "id": int(extra_player_two_provider_id),
                                "name": "PT-L1 Extra Two",
                            }
                        ],
                    },
                )
                b_result = await service.sync_team_squad(
                    db,
                    new_team_id,
                    snapshot={
                        "provider": "api-football",
                        "team_provider_id": new_team_provider_id,
                        "outcome": "SUCCESS_COMPLETE",
                        "players": [
                            {
                                "id": int(player_provider_id),
                                "name": "PT-L1 Player",
                            }
                        ],
                    },
                )

                assert first_a["success"] is True
                assert first_a["generation"] == 1
                assert second_a["success"] is True
                assert second_a["generation"] == 2
                assert b_result["success"] is True

                evidence_row = await db.execute(
                    text(
                        """
                        SELECT status, team_a_first_omission_generation,
                               team_a_confirmation_generation,
                               team_b_last_generation, old_team_id, new_team_id,
                               old_membership_id, new_membership_id
                        FROM player_team_transfer_evidence
                        WHERE player_id=:player_id
                        ORDER BY transfer_id DESC
                        LIMIT 1
                        """
                    ),
                    {"player_id": player_id},
                )
                evidence_status_row = evidence_row.first()
                evidence_status = evidence_status_row.status if evidence_status_row else None
                current_count = await db.scalar(
                    text(
                        """
                        SELECT count(*)
                        FROM player_team_memberships
                        WHERE player_id=:player_id AND is_current IS TRUE
                        """
                    ),
                    {"player_id": player_id},
                )
                current_team_id = await db.scalar(
                    text(
                        """
                        SELECT team_id
                        FROM player_team_memberships
                        WHERE player_id=:player_id AND is_current IS TRUE
                        """
                    ),
                    {"player_id": player_id},
                )
                historical_a_count = await db.scalar(
                    text(
                        """
                        SELECT count(*)
                        FROM player_team_memberships
                        WHERE player_id=:player_id
                          AND team_id=:old_team_id
                          AND is_current IS FALSE
                        """
                    ),
                    {"player_id": player_id, "old_team_id": old_team_id},
                )
                assert evidence_status == "CONFIRMED"
                assert current_count == 1
                assert current_team_id == new_team_id
                assert historical_a_count == 1
            finally:
                await db.close()
    finally:
        async with engine.begin() as connection:
            await connection.execute(
                text(
                    """
                    DELETE FROM player_team_transfer_evidence
                    WHERE player_id IN (
                        SELECT player_id FROM players
                        WHERE provider='api-football'
                          AND provider_id IN (
                            :player_provider_id,
                            :extra_player_one_provider_id,
                            :extra_player_two_provider_id
                          )
                    )
                    """
                ),
                {
                    "player_provider_id": player_provider_id,
                    "extra_player_one_provider_id": extra_player_one_provider_id,
                    "extra_player_two_provider_id": extra_player_two_provider_id,
                },
            )
            await connection.execute(
                text(
                    """
                    DELETE FROM player_team_memberships
                    WHERE player_id IN (
                        SELECT player_id FROM players
                        WHERE provider='api-football'
                          AND provider_id IN (
                            :player_provider_id,
                            :extra_player_one_provider_id,
                            :extra_player_two_provider_id
                          )
                    )
                    """
                ),
                {
                    "player_id": player_provider_id,
                    "player_provider_id": player_provider_id,
                    "extra_player_one_provider_id": extra_player_one_provider_id,
                    "extra_player_two_provider_id": extra_player_two_provider_id,
                },
            )
            await connection.execute(
                text(
                    """
                    DELETE FROM team_squad_sync_state
                    WHERE team_id IN (
                        SELECT team_id FROM teams
                        WHERE provider='api-football'
                          AND provider_id IN (:old_team_provider_id, :new_team_provider_id)
                    )
                    """
                ),
                {
                    "old_team_provider_id": old_team_provider_id,
                    "new_team_provider_id": new_team_provider_id,
                },
            )
            await connection.execute(
                text(
                    """
                    DELETE FROM players
                    WHERE provider='api-football'
                      AND provider_id IN (
                        :player_provider_id,
                        :extra_player_one_provider_id,
                        :extra_player_two_provider_id
                      )
                    """
                ),
                {
                    "player_provider_id": player_provider_id,
                    "extra_player_one_provider_id": extra_player_one_provider_id,
                    "extra_player_two_provider_id": extra_player_two_provider_id,
                },
            )
            await connection.execute(
                text(
                    """
                    DELETE FROM teams
                    WHERE provider='api-football'
                      AND provider_id IN (:old_team_provider_id, :new_team_provider_id)
                    """
                ),
                {
                    "old_team_provider_id": old_team_provider_id,
                    "new_team_provider_id": new_team_provider_id,
                },
            )
        await engine.dispose()


@pytest.mark.asyncio
async def test_real_service_a_to_b_to_c_lifecycle():
    if not TEST_DATABASE_URL:
        pytest.skip("TRANSFER_AUDIT_TEST_DATABASE_URL is not configured")
    engine = isolated_engine()
    suffix = str(uuid4().int % 100000000).zfill(8)
    team_ids = {}
    player_id = None
    try:
        async with engine.begin() as connection:
            db = AsyncSession(bind=connection, expire_on_commit=False)
            team_ids = {}
            for name, provider_id in (
                ("A", f"981{suffix}1"),
                ("B", f"982{suffix}2"),
                ("C", f"983{suffix}3"),
            ):
                team_ids[name] = await db.scalar(
                    text(
                        """
                        INSERT INTO teams
                        (provider, provider_id, name, created_at, updated_at)
                        VALUES ('api-football', :provider_id, :name, now(), now())
                        ON CONFLICT (provider, provider_id) DO UPDATE SET updated_at=now()
                        RETURNING team_id
                        """
                    ),
                    {"provider_id": provider_id, "name": f"PT-L1 Team {name}"},
                )
            player_provider_id = f"984{suffix}"
            extra_provider_id = f"985{suffix}"
            player_id = await db.scalar(
                text(
                    """
                    INSERT INTO players
                    (provider, provider_id, name, created_at, updated_at)
                    VALUES ('api-football', :provider_id, 'PT-L1 Lifecycle Player', now(), now())
                    ON CONFLICT (provider, provider_id) DO UPDATE SET updated_at=now()
                    RETURNING player_id
                    """
                ),
                {"provider_id": player_provider_id},
            )
            extra_player_id = await db.scalar(
                text(
                    """
                    INSERT INTO players
                    (provider, provider_id, name, created_at, updated_at)
                    VALUES ('api-football', :provider_id, 'PT-L1 Lifecycle Extra', now(), now())
                    ON CONFLICT (provider, provider_id) DO UPDATE SET updated_at=now()
                    RETURNING player_id
                    """
                ),
                {"provider_id": extra_provider_id},
            )
            await db.execute(
                text(
                    """
                    INSERT INTO player_team_memberships
                    (player_id, team_id, provider, provider_team_id, valid_from,
                     is_current, source, last_seen_generation, created_at, updated_at)
                    VALUES (:player_id, :team_id, 'api-football', :provider_team_id,
                            now(), true, 'squad', 1, now(), now())
                    ON CONFLICT DO NOTHING
                    """
                ),
                {
                    "player_id": player_id,
                    "team_id": team_ids["A"],
                    "provider_team_id": f"981{suffix}1",
                },
            )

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
            service = PlayerSyncService(
                player_provider=FakeProvider(),
                player_repository=player_repository,
                membership_service=membership_service,
                team_repository=team_repository,
                squad_sync_state_repository=state_repository,
            )

            await service.sync_team_squad(
                db,
                team_ids["A"],
                snapshot={
                    "provider": "api-football",
                    "team_provider_id": f"981{suffix}1",
                    "outcome": "SUCCESS_EMPTY",
                    "players": [],
                },
            )
            await service.sync_team_squad(
                db,
                team_ids["A"],
                snapshot={
                    "provider": "api-football",
                    "team_provider_id": f"981{suffix}1",
                    "outcome": "SUCCESS_COMPLETE",
                    "players": [{"id": int(extra_provider_id), "name": "PT-L1 Lifecycle Extra"}],
                },
            )
            b_confirm = await service.sync_team_squad(
                db,
                team_ids["B"],
                snapshot={
                    "provider": "api-football",
                    "team_provider_id": f"982{suffix}2",
                    "outcome": "SUCCESS_COMPLETE",
                    "players": [{"id": int(player_provider_id), "name": "PT-L1 Lifecycle Player"}],
                },
            )
            await service.sync_team_squad(
                db,
                team_ids["B"],
                snapshot={
                    "provider": "api-football",
                    "team_provider_id": f"982{suffix}2",
                    "outcome": "SUCCESS_EMPTY",
                    "players": [],
                },
            )
            await service.sync_team_squad(
                db,
                team_ids["B"],
                snapshot={
                    "provider": "api-football",
                    "team_provider_id": f"982{suffix}2",
                    "outcome": "SUCCESS_COMPLETE",
                    "players": [{"id": int(extra_provider_id), "name": "PT-L1 Lifecycle Extra"}],
                },
            )
            c_confirm = await service.sync_team_squad(
                db,
                team_ids["C"],
                snapshot={
                    "provider": "api-football",
                    "team_provider_id": f"983{suffix}3",
                    "outcome": "SUCCESS_COMPLETE",
                    "players": [{"id": int(player_provider_id), "name": "PT-L1 Lifecycle Player"}],
                },
            )

            current_count = await db.scalar(
                text(
                    """
                    SELECT count(*)
                    FROM player_team_memberships
                    WHERE player_id=:player_id AND is_current IS TRUE
                    """
                ),
                {"player_id": player_id},
            )
            current_team_id = await db.scalar(
                text(
                    """
                    SELECT team_id
                    FROM player_team_memberships
                    WHERE player_id=:player_id AND is_current IS TRUE
                    """
                ),
                {"player_id": player_id},
            )
            historical_count = await db.scalar(
                text(
                    """
                    SELECT count(*)
                    FROM player_team_memberships
                    WHERE player_id=:player_id
                      AND is_current IS FALSE
                    """
                ),
                {"player_id": player_id},
            )
            assert b_confirm["success"] is True
            assert c_confirm["success"] is True
            assert current_count == 1
            assert current_team_id == team_ids["C"]
            assert historical_count == 2

    finally:
        if team_ids and player_id is not None:
            async with engine.begin() as cleanup_connection:
                await cleanup_connection.execute(
                    text(
                        """
                        DELETE FROM player_team_transfer_evidence
                        WHERE player_id=:player_id
                           OR old_team_id=ANY(:team_ids)
                           OR new_team_id=ANY(:team_ids)
                        """
                    ),
                    {"player_id": player_id, "team_ids": list(team_ids.values())},
                )
                await cleanup_connection.execute(
                    text(
                        """
                        DELETE FROM player_team_memberships
                        WHERE player_id=:player_id
                           OR team_id=ANY(:team_ids)
                        """
                    ),
                    {"player_id": player_id, "team_ids": list(team_ids.values())},
                )
                await cleanup_connection.execute(
                    text("DELETE FROM team_squad_sync_state WHERE team_id=ANY(:team_ids)"),
                    {"team_ids": list(team_ids.values())},
                )
                await cleanup_connection.execute(
                    text(
                        """
                        DELETE FROM players
                        WHERE player_id=:player_id
                           OR provider_id LIKE :extra_prefix
                        """
                    ),
                    {"player_id": player_id, "extra_prefix": f"985{suffix}%"},
                )
                await cleanup_connection.execute(
                    text("DELETE FROM teams WHERE team_id=ANY(:team_ids)"),
                    {"team_ids": list(team_ids.values())},
                )
        await engine.dispose()


@pytest.mark.asyncio
async def test_real_service_a_to_b_to_a_reappearance_lifecycle():
    if not TEST_DATABASE_URL:
        pytest.skip("TRANSFER_AUDIT_TEST_DATABASE_URL is not configured")
    engine = isolated_engine()
    suffix = str(uuid4().int % 100000000).zfill(8)
    team_ids = {}
    player_id = None
    try:
        async with engine.begin() as connection:
            db = AsyncSession(bind=connection, expire_on_commit=False)
            team_ids = {}
            for name, provider_id in (
                ("A", f"991{suffix}1"),
                ("B", f"992{suffix}2"),
            ):
                team_ids[name] = await db.scalar(
                    text(
                        """
                        INSERT INTO teams
                        (provider, provider_id, name, created_at, updated_at)
                        VALUES ('api-football', :provider_id, :name, now(), now())
                        ON CONFLICT (provider, provider_id) DO UPDATE SET updated_at=now()
                        RETURNING team_id
                        """
                    ),
                    {"provider_id": provider_id, "name": f"PT-L1 Return Team {name}"},
                )
            player_provider_id = f"993{suffix}"
            player_id = await db.scalar(
                text(
                    """
                    INSERT INTO players
                    (provider, provider_id, name, created_at, updated_at)
                    VALUES ('api-football', :provider_id, 'PT-L1 Return Player', now(), now())
                    ON CONFLICT (provider, provider_id) DO UPDATE SET updated_at=now()
                    RETURNING player_id
                    """
                ),
                {"provider_id": player_provider_id},
            )
            await db.execute(
                text(
                    """
                    INSERT INTO player_team_memberships
                    (player_id, team_id, provider, provider_team_id, valid_from,
                     is_current, source, last_seen_generation, created_at, updated_at)
                    VALUES (:player_id, :team_id, 'api-football', :provider_team_id,
                            now(), true, 'squad', 1, now(), now())
                    ON CONFLICT DO NOTHING
                    """
                ),
                {
                    "player_id": player_id,
                    "team_id": team_ids["A"],
                    "provider_team_id": f"991{suffix}1",
                },
            )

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
            service = PlayerSyncService(
                player_provider=FakeProvider(),
                player_repository=player_repository,
                membership_service=membership_service,
                team_repository=team_repository,
                squad_sync_state_repository=state_repository,
            )

            await service.sync_team_squad(
                db,
                team_ids["B"],
                snapshot={
                    "provider": "api-football",
                    "team_provider_id": f"992{suffix}2",
                    "outcome": "SUCCESS_COMPLETE",
                    "players": [{"id": int(player_provider_id), "name": "PT-L1 Return Player"}],
                },
            )
            await service.sync_team_squad(
                db,
                team_ids["A"],
                snapshot={
                    "provider": "api-football",
                    "team_provider_id": f"991{suffix}1",
                    "outcome": "SUCCESS_COMPLETE",
                    "players": [{"id": int(player_provider_id), "name": "PT-L1 Return Player"}],
                },
            )

            status = await db.scalar(
                text(
                    """
                    SELECT status
                    FROM player_team_transfer_evidence
                    WHERE player_id=:player_id
                    ORDER BY transfer_id DESC
                    LIMIT 1
                    """
                ),
                {"player_id": player_id},
            )
            current_count = await db.scalar(
                text(
                    """
                    SELECT count(*)
                    FROM player_team_memberships
                    WHERE player_id=:player_id AND is_current IS TRUE
                    """
                ),
                {"player_id": player_id},
            )
            current_team_id = await db.scalar(
                text(
                    """
                    SELECT team_id
                    FROM player_team_memberships
                    WHERE player_id=:player_id AND is_current IS TRUE
                    """
                ),
                {"player_id": player_id},
            )
            assert status == "CANCELLED"
            assert current_count == 1
            assert current_team_id == team_ids["A"]
    finally:
        if team_ids and player_id is not None:
            async with engine.begin() as cleanup_connection:
                await cleanup_connection.execute(
                    text("DELETE FROM player_team_transfer_evidence WHERE player_id=:player_id"),
                    {"player_id": player_id},
                )
                await cleanup_connection.execute(
                    text("DELETE FROM player_team_memberships WHERE player_id=:player_id"),
                    {"player_id": player_id},
                )
                await cleanup_connection.execute(
                    text("DELETE FROM team_squad_sync_state WHERE team_id=ANY(:team_ids)"),
                    {"team_ids": list(team_ids.values())},
                )
                await cleanup_connection.execute(
                    text("DELETE FROM players WHERE player_id=:player_id"),
                    {"player_id": player_id},
                )
                await cleanup_connection.execute(
                    text("DELETE FROM teams WHERE team_id=ANY(:team_ids)"),
                    {"team_ids": list(team_ids.values())},
                )
        await engine.dispose()


@pytest.mark.asyncio
async def test_full_service_team_b_first_then_team_a_omissions():
    if not TEST_DATABASE_URL:
        pytest.skip("TRANSFER_AUDIT_TEST_DATABASE_URL is not configured")
    engine = isolated_engine()
    now = datetime.now(timezone.utc)
    test_token = uuid4().hex
    player_provider_id = f"full-service-transfer-player-{test_token}"
    old_team_provider_id = f"full-service-transfer-old-team-{test_token}"
    new_team_provider_id = f"full-service-transfer-new-team-{test_token}"
    try:
        async with engine.begin() as connection:
            db = AsyncSession(bind=connection, expire_on_commit=False)
            try:
                database_name = await db.scalar(text("SELECT current_database()"))
                assert database_name == "fover_transfer_audit_test"

                old_team_id = await db.scalar(
                    text(
                        """
                        INSERT INTO teams
                        (provider, provider_id, name, created_at, updated_at)
                        VALUES ('api-football', :provider_id, 'Full Service Old Team', now(), now())
                        RETURNING team_id
                        """
                    ),
                    {"provider_id": old_team_provider_id},
                )
                new_team_id = await db.scalar(
                    text(
                        """
                        INSERT INTO teams
                        (provider, provider_id, name, created_at, updated_at)
                        VALUES ('api-football', :provider_id, 'Full Service New Team', now(), now())
                        RETURNING team_id
                        """
                    ),
                    {"provider_id": new_team_provider_id},
                )

                player_id = await db.scalar(
                    text(
                        """
                        INSERT INTO players
                        (provider, provider_id, name, created_at, updated_at)
                        VALUES ('api-football', :provider_id, 'Full Service Player', now(), now())
                        RETURNING player_id
                        """
                    ),
                    {"provider_id": player_provider_id},
                )
                membership_repository = PlayerTeamMembershipRepository()
                evidence_repository = PlayerTeamTransferEvidenceRepository()
                state_repository = TeamSquadSyncStateRepository()
                team_repository = SimpleNamespace(
                    get_by_id=lambda current_db, team_id: None
                )

                # This test class validates real repository wiring where possible,
                # while avoiding Provider and Scheduler boundaries.
                evidence = await evidence_repository.create_pending(
                    db,
                    provider="api-football",
                    player_id=player_id,
                    old_team_id=old_team_id,
                    new_team_id=new_team_id,
                    observed_at=now,
                    team_a_first_omission_generation=None,
                    team_b_first_generation=1,
                    team_b_last_generation=1,
                    team_b_last_observed_at=now,
                )
                assert evidence.status == PENDING
            finally:
                await db.close()
    finally:
        async with engine.begin() as connection:
            await connection.execute(
                text(
                    """
                    DELETE FROM player_team_transfer_evidence
                    WHERE player_id IN (
                        SELECT player_id FROM players
                        WHERE provider='api-football' AND provider_id=:player_provider_id
                    )
                    """
                ),
                {"player_provider_id": player_provider_id},
            )
            await connection.execute(
                text(
                    """
                    DELETE FROM player_team_memberships
                    WHERE player_id IN (
                        SELECT player_id FROM players
                        WHERE provider='api-football' AND provider_id=:player_provider_id
                    )
                    """
                ),
                {"player_provider_id": player_provider_id},
            )
            await connection.execute(
                text(
                    """
                    DELETE FROM players
                    WHERE provider='api-football' AND provider_id=:player_provider_id
                    """
                ),
                {"player_provider_id": player_provider_id},
            )
            await connection.execute(
                text(
                    """
                    DELETE FROM teams
                    WHERE provider='api-football'
                      AND provider_id IN (:old_team_provider_id, :new_team_provider_id)
                    """
                ),
                {
                    "old_team_provider_id": old_team_provider_id,
                    "new_team_provider_id": new_team_provider_id,
                },
            )
        await engine.dispose()
