import os
import uuid
from pathlib import Path

import asyncpg
import pytest

from ops.repair_match_event_team_ids import (
    build_report,
    execute_repair,
    inspect_database,
)
from app.db.resource_lock import build_resource_identity


pytestmark = pytest.mark.asyncio


def _raw_database_url():
    return os.environ["FOVER_EVENT_TEST_DATABASE_URL"].replace(
        "postgresql+asyncpg://",
        "postgresql://",
        1,
    )


def _expected_target():
    run_id = os.environ["FOVER_EVENT_TEST_RUN_ID"]
    return {
        "host": "127.0.0.1",
        "port": int(os.environ["FOVER_EVENT_TEST_PG_PORT"]),
        "database": f"fover_event_test_{run_id}",
        "role": f"fover_event_app_{run_id}",
        "migration_role": f"fover_event_migrate_{run_id}",
        "run_id": run_id,
        "sentinel": os.environ["FOVER_EVENT_TEST_SENTINEL"],
    }


async def _seed_repairable_events(event_count=1):
    connection = await asyncpg.connect(_raw_database_url())
    suffix = uuid.uuid4().hex[:12]
    home_provider_id = str(1_500_000_000 + int(suffix[:6], 16))
    away_provider_id = str(1_600_000_000 + int(suffix[:6], 16))
    league_provider_id = f"repair-test-{suffix}"
    try:
        async with connection.transaction():
            league_id = await connection.fetchval(
                """
                INSERT INTO leagues (provider, provider_id, name)
                VALUES ('api-football', $1, $2)
                RETURNING league_id
                """,
                league_provider_id,
                f"Repair Test {suffix}",
            )
            home_team_id = await connection.fetchval(
                """
                INSERT INTO teams (provider, provider_id, name)
                VALUES ('api-football', $1, $2)
                RETURNING team_id
                """,
                home_provider_id,
                f"Repair Home {suffix}",
            )
            away_team_id = await connection.fetchval(
                """
                INSERT INTO teams (provider, provider_id, name)
                VALUES ('api-football', $1, $2)
                RETURNING team_id
                """,
                away_provider_id,
                f"Repair Away {suffix}",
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
                700000000 + int(suffix[:6], 16),
                league_id,
                f"Repair Home {suffix}",
                f"Repair Away {suffix}",
                home_team_id,
                away_team_id,
            )
            event_ids = []
            for _ in range(event_count):
                event_ids.append(
                    await connection.fetchval(
                        """
                        INSERT INTO match_events (
                            match_id, time_elapsed, team_id, team_name, type
                        )
                        VALUES ($1, 10, $2, $3, 'Goal')
                        RETURNING id
                        """,
                        match_id,
                        int(home_provider_id),
                        f"Repair Home {suffix}",
                    )
                )
        return {
            "suffix": suffix,
            "league_provider_id": league_provider_id,
            "match_id": match_id,
            "home_team_id": home_team_id,
            "away_team_id": away_team_id,
            "home_provider_id": home_provider_id,
            "event_ids": event_ids,
        }
    finally:
        await connection.close()


async def _cleanup_fixture(fixture):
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
                fixture["league_provider_id"],
            )
    finally:
        await connection.close()


def _legacy_schema_required():
    if os.environ.get("FOVER_EVENT_TEST_REPAIR_LEGACY_SCHEMA") != "1":
        pytest.skip("repair execution requires the isolated pre-Team-FK schema")


async def _approved_plan():
    records, identity = await inspect_database(
        _raw_database_url(),
        _expected_target(),
    )
    return build_report(
        records,
        len(records),
        target_identity=identity,
    )


async def test_real_postgresql_repair_commits_exact_rows_and_is_idempotent(tmp_path: Path):
    _legacy_schema_required()
    fixture = await _seed_repairable_events()
    try:
        plan = await _approved_plan()
        assert plan["classification_counts"]["REPAIRABLE_HOME"] == 1
        assert plan["ineligible_records"] == 0

        report_path = tmp_path / "repair.json"
        result = await execute_repair(
            _raw_database_url(),
            _expected_target(),
            approved_digest=plan["digest"],
            confirm_count=1,
            confirm_matches=1,
            report_path=report_path,
        )
        assert result["status"] == "COMMITTED"
        assert result["changed_events"][0]["event_id"] == fixture["event_ids"][0]
        assert result["changed_events"][0]["before_team_id"] == int(
            fixture["home_provider_id"]
        )
        assert result["changed_events"][0]["after_team_id"] == fixture["home_team_id"]
        assert report_path.exists()

        repaired_plan = await _approved_plan()
        assert repaired_plan["classification_counts"]["ALREADY_VALID"] == 1
        assert repaired_plan["repairable_records"] == 0
        no_op = await execute_repair(
            _raw_database_url(),
            _expected_target(),
            approved_digest=repaired_plan["digest"],
            confirm_count=0,
            confirm_matches=0,
            report_path=tmp_path / "no-op.json",
        )
        assert no_op["status"] == "COMMITTED"
        assert no_op["changed_events"] == []
    finally:
        await _cleanup_fixture(fixture)


async def test_ineligible_row_blocks_every_repair(tmp_path: Path):
    _legacy_schema_required()
    fixture = await _seed_repairable_events(event_count=2)
    connection = await asyncpg.connect(_raw_database_url())
    try:
        await connection.execute(
            """
            INSERT INTO match_events (match_id, time_elapsed, team_id, team_name, type)
            VALUES ($1, 20, 1999999999, 'No identity', 'Card')
            """,
            fixture["match_id"],
        )
        plan = await _approved_plan()
        assert plan["repairable_records"] == 2
        assert plan["ineligible_records"] == 1
        with pytest.raises(RuntimeError, match="ineligible"):
            await execute_repair(
                _raw_database_url(),
                _expected_target(),
                approved_digest=plan["digest"],
                confirm_count=2,
                confirm_matches=1,
                report_path=tmp_path / "blocked.json",
            )
        values = await connection.fetch(
            "SELECT team_id FROM match_events WHERE match_id = $1 ORDER BY id",
            fixture["match_id"],
        )
        assert [row["team_id"] for row in values] == [
            int(fixture["home_provider_id"]),
            int(fixture["home_provider_id"]),
            1999999999,
        ]
    finally:
        await connection.close()
        await _cleanup_fixture(fixture)


async def test_stale_digest_and_event_lock_conflict_do_not_update(tmp_path: Path):
    _legacy_schema_required()
    fixture = await _seed_repairable_events()
    connection = await asyncpg.connect(_raw_database_url())
    try:
        plan = await _approved_plan()
        await connection.execute(
            "UPDATE teams SET name = $1 WHERE team_id = $2",
            f"Changed {fixture['suffix']}",
            fixture["home_team_id"],
        )
        with pytest.raises(RuntimeError, match="digest"):
            await execute_repair(
                _raw_database_url(),
                _expected_target(),
                approved_digest=plan["digest"],
                confirm_count=1,
                confirm_matches=1,
                report_path=tmp_path / "stale.json",
            )
        unchanged = await connection.fetchval(
            "SELECT team_id FROM match_events WHERE id = $1",
            fixture["event_ids"][0],
        )
        assert unchanged == int(fixture["home_provider_id"])

        await connection.execute(
            "UPDATE teams SET name = $1 WHERE team_id = $2",
            f"Repair Home {fixture['suffix']}",
            fixture["home_team_id"],
        )
        current_plan = await _approved_plan()
        await connection.execute("BEGIN")
        lock_identity = build_resource_identity("events", fixture["match_id"])
        await connection.fetchval(
            "SELECT pg_advisory_xact_lock(hashtextextended($1, 0))",
            lock_identity,
        )
        with pytest.raises(RuntimeError, match="events lock unavailable"):
            await execute_repair(
                _raw_database_url(),
                _expected_target(),
                approved_digest=current_plan["digest"],
                confirm_count=1,
                confirm_matches=1,
                report_path=tmp_path / "lock-conflict.json",
            )
        await connection.execute("ROLLBACK")
        unchanged = await connection.fetchval(
            "SELECT team_id FROM match_events WHERE id = $1",
            fixture["event_ids"][0],
        )
        assert unchanged == int(fixture["home_provider_id"])
    finally:
        await connection.close()
        await _cleanup_fixture(fixture)


class _FailingUpdateConnection:
    def __init__(self, connection):
        self.connection = connection
        self.update_count = 0

    def transaction(self, **kwargs):
        return self.connection.transaction(**kwargs)

    async def fetch(self, *args, **kwargs):
        return await self.connection.fetch(*args, **kwargs)

    async def fetchval(self, *args, **kwargs):
        return await self.connection.fetchval(*args, **kwargs)

    async def fetchrow(self, *args, **kwargs):
        return await self.connection.fetchrow(*args, **kwargs)

    async def execute(self, query, *args, **kwargs):
        if query.lstrip().startswith("UPDATE match_events"):
            self.update_count += 1
            if self.update_count == 2:
                raise RuntimeError("injected repair update failure")
        return await self.connection.execute(query, *args, **kwargs)

    async def close(self):
        await self.connection.close()


async def test_repair_failure_rolls_back_all_updates(tmp_path: Path):
    _legacy_schema_required()
    fixture = await _seed_repairable_events(event_count=2)
    try:
        plan = await _approved_plan()

        async def failing_connection(database_url):
            return _FailingUpdateConnection(await asyncpg.connect(database_url))

        with pytest.raises(RuntimeError, match="injected repair update failure"):
            await execute_repair(
                _raw_database_url(),
                _expected_target(),
                approved_digest=plan["digest"],
                confirm_count=2,
                confirm_matches=1,
                report_path=tmp_path / "rollback.json",
                connection_factory=failing_connection,
            )

        connection = await asyncpg.connect(_raw_database_url())
        try:
            values = await connection.fetch(
                "SELECT team_id FROM match_events WHERE match_id = $1 ORDER BY id",
                fixture["match_id"],
            )
        finally:
            await connection.close()
        assert [row["team_id"] for row in values] == [
            int(fixture["home_provider_id"]),
            int(fixture["home_provider_id"]),
        ]
    finally:
        await _cleanup_fixture(fixture)
