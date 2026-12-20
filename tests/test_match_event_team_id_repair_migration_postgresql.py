import asyncio
import os
import subprocess
import sys
import uuid

import asyncpg
import pytest


pytestmark = pytest.mark.asyncio


def _raw_database_url():
    return os.environ["FOVER_EVENT_TEST_DATABASE_URL"].replace(
        "postgresql+asyncpg://",
        "postgresql://",
        1,
    )


def _run_alembic(*arguments):
    root = os.path.dirname(os.path.dirname(__file__))
    environment = os.environ.copy()
    environment["DATABASE_URL"] = environment["FOVER_EVENT_TEST_MIGRATION_DATABASE_URL"]
    environment["FOVER_EVENT_TEST_MIGRATION_MODE"] = "1"
    return subprocess.run(
        [sys.executable, "-m", "alembic", *arguments],
        cwd=root,
        env=environment,
        text=True,
        capture_output=True,
        check=False,
    )


async def _seed_match(*, home_team_present=True):
    connection = await asyncpg.connect(_raw_database_url())
    suffix = uuid.uuid4().hex[:12]
    home_provider_id = str(1_300_000_000 + int(suffix[:6], 16))
    away_provider_id = str(1_400_000_000 + int(suffix[:6], 16))
    outsider_provider_id = str(1_700_000_000 + int(suffix[:6], 16))
    league_provider_id = f"migration-test-{suffix}"
    try:
        async with connection.transaction():
            league_id = await connection.fetchval(
                """
                INSERT INTO leagues (provider, provider_id, name)
                VALUES ('api-football', $1, $2)
                RETURNING league_id
                """,
                league_provider_id,
                f"Migration Test {suffix}",
            )
            home_team_id = await connection.fetchval(
                """
                INSERT INTO teams (provider, provider_id, name)
                VALUES ('api-football', $1, $2)
                RETURNING team_id
                """,
                home_provider_id,
                f"Migration Home {suffix}",
            )
            away_team_id = await connection.fetchval(
                """
                INSERT INTO teams (provider, provider_id, name)
                VALUES ('api-football', $1, $2)
                RETURNING team_id
                """,
                away_provider_id,
                f"Migration Away {suffix}",
            )
            outsider_team_id = await connection.fetchval(
                """
                INSERT INTO teams (provider, provider_id, name)
                VALUES ('api-football', $1, $2)
                RETURNING team_id
                """,
                outsider_provider_id,
                f"Migration Outsider {suffix}",
            )
            match_id = await connection.fetchval(
                """
                INSERT INTO matches (
                    provider, provider_fixture_id, league_id, match_time, status,
                    home_team, away_team, home_team_id, away_team_id,
                    home_score, away_score
                )
                VALUES (
                    'api-football', $1, $2, now(), 'FT',
                    $3, $4, $5, $6, 0, 0
                )
                RETURNING local_match_id
                """,
                600000000 + int(suffix[:6], 16),
                league_id,
                f"Migration Home {suffix}",
                f"Migration Away {suffix}",
                home_team_id if home_team_present else None,
                away_team_id,
            )
        return {
            "suffix": suffix,
            "league_provider_id": league_provider_id,
            "match_id": match_id,
            "home_team_id": home_team_id,
            "away_team_id": away_team_id,
            "outsider_team_id": outsider_team_id,
            "provider_team_id": int(outsider_provider_id),
        }
    finally:
        await connection.close()


async def _cleanup(fixture):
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
                [
                    fixture["home_team_id"],
                    fixture["away_team_id"],
                    fixture["outsider_team_id"],
                ],
            )
            await connection.execute(
                "DELETE FROM leagues WHERE provider_id = $1",
                fixture["league_provider_id"],
            )
    finally:
        await connection.close()


def _skip_unless_legacy_schema():
    if os.environ.get("FOVER_EVENT_TEST_REPAIR_LEGACY_SCHEMA") != "1":
        pytest.skip("migration bad-data fixture requires the isolated pre-Team-FK schema")


def _skip_unless_full_schema():
    if (
        os.environ.get("FOVER_EVENT_TEST_REPAIR_LEGACY_SCHEMA") == "1"
        or os.environ.get("FOVER_EVENT_TEST_ALEMBIC_HEAD")
        != "20261218_event_team_integrity"
    ):
        pytest.skip("follow-up migration fixture requires the current isolated schema")


async def test_existing_fk_migration_fails_fast_on_orphan_team():
    _skip_unless_legacy_schema()
    fixture = await _seed_match()
    connection = await asyncpg.connect(_raw_database_url())
    try:
        event_id = await connection.fetchval(
            """
            INSERT INTO match_events (match_id, time_elapsed, team_id, type)
            VALUES ($1, 10, $2, 'Goal')
            RETURNING id
            """,
            fixture["match_id"],
            fixture["provider_team_id"] if fixture["provider_team_id"] not in (
                fixture["home_team_id"],
                fixture["away_team_id"],
                fixture["outsider_team_id"],
            ) else 2_147_483_647,
        )
        result = await asyncio.to_thread(
            _run_alembic,
            "upgrade",
            "20261211_match_event_team_fk",
        )
        output = result.stdout + result.stderr
        assert result.returncode != 0
        assert "orphan match-events Team references" in output
        assert "cannot create fk_match_events_team_id_teams" in output
        version = await connection.fetchval(
            "SELECT version_num FROM alembic_version"
        )
        assert version == "20261202_squad_auto_sync"
        assert await connection.fetchval(
            """
            SELECT count(*)
            FROM pg_constraint
            WHERE conrelid = 'public.match_events'::regclass
              AND conname = 'fk_match_events_team_id_teams'
            """
        ) == 0
        assert event_id is not None
    finally:
        await connection.close()
        await _cleanup(fixture)


async def test_followup_migration_null_safe_failure_and_valid_one_side():
    _skip_unless_full_schema()
    fixture = await _seed_match(home_team_present=False)
    connection = await asyncpg.connect(_raw_database_url())
    try:
        await _run_alembic("downgrade", "20261215_provider_usage_daily")
        invalid_event_id = await connection.fetchval(
            """
            INSERT INTO match_events (
                match_id, time_elapsed, team_id, type
            )
            VALUES ($1, 10, $2, 'Goal')
            RETURNING id
            """,
            fixture["match_id"],
            fixture["outsider_team_id"],
        )
        failed_upgrade = await asyncio.to_thread(_run_alembic, "upgrade", "heads")
        output = failed_upgrade.stdout + failed_upgrade.stderr
        assert failed_upgrade.returncode != 0
        assert "Match participant mismatches: count=1" in output
        assert f"'id': {invalid_event_id}" in output
        assert await connection.fetchval(
            "SELECT version_num FROM alembic_version"
        ) == "20261215_provider_usage_daily"

        await connection.execute(
            "DELETE FROM match_events WHERE id = $1",
            invalid_event_id,
        )
        valid_event_id = await connection.fetchval(
            """
            INSERT INTO match_events (
                match_id, time_elapsed, team_id, type
            )
            VALUES ($1, 11, $2, 'Goal')
            RETURNING id
            """,
            fixture["match_id"],
            fixture["away_team_id"],
        )
        successful_upgrade = await asyncio.to_thread(_run_alembic, "upgrade", "heads")
        assert successful_upgrade.returncode == 0
        assert await connection.fetchval(
            "SELECT version_num FROM alembic_version"
        ) == "20261218_event_team_integrity"
        assert await connection.fetchval(
            "SELECT team_id FROM match_events WHERE id = $1",
            valid_event_id,
        ) == fixture["away_team_id"]
    finally:
        await connection.close()
        await _cleanup(fixture)
