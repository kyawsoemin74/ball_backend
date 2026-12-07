import asyncio
import os
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4
from contextlib import contextmanager

from sqlalchemy import event, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.providers.injury_provider import InjuryProvider, InjuryProviderResult
from app.repositories.injury_repository import InjuryRepository
from app.repositories.match_repository import MatchRepository
from app.services.injury_service import InjuryPreparationResult, InjuryService
from app.services.injury_sync_service import InjurySyncService
from app.services.resource_lock import build_resource_identity
from app.services.base.football_client import FootballAPIResponse
from app.models.match import Match


TEST_DATABASE_URL = os.getenv("INJURY_AUD02_TEST_DATABASE_URL")


@contextmanager
def raises(expected):
    try:
        yield
    except expected:
        return
    raise AssertionError(f"Expected {expected.__name__} to be raised")


def async_engine():
    if not TEST_DATABASE_URL:
        raise RuntimeError("isolated PostgreSQL test database is not configured")
    database_url = TEST_DATABASE_URL
    if database_url.startswith("postgresql://"):
        database_url = database_url.replace(
            "postgresql://",
            "postgresql+asyncpg://",
            1,
        )
    parsed_url = make_url(database_url)
    if parsed_url.database != "fover_injury_audit_test":
        raise RuntimeError(
            "INJURY_AUD02_TEST_DATABASE_URL must target fover_injury_audit_test"
        )
    return create_async_engine(database_url, future=True)


def new_test_ids():
    value = 1_000_000_000 + uuid4().int % 900_000_000
    return value, value + 1, value + 2


async def seed_match(engine, match_id, fixture_id, league_id):
    async with AsyncSession(engine) as db:
        await db.execute(
            text(
                "INSERT INTO leagues "
                "(league_id, provider, provider_id, name, is_featured, display_order) "
                "VALUES (:league_id, 'api-football', :provider_id, "
                "'AUD-02 isolated test league', false, 999)"
            ),
            {"league_id": league_id, "provider_id": str(league_id)},
        )
        await db.execute(
            text(
                "INSERT INTO matches "
                "(local_match_id, provider, provider_fixture_id, league_id, match_time, "
                "status, home_team, away_team, home_score, away_score) "
                "VALUES (:match_id, 'api-football', :fixture_id, :league_id, "
                "now(), 'NS', 'AUD-02 Home', 'AUD-02 Away', 0, 0)"
            ),
            {
                "match_id": match_id,
                "fixture_id": fixture_id,
                "league_id": league_id,
            },
        )
        await db.commit()


async def cleanup_owned_rows(engine, match_id, league_id):
    async with AsyncSession(engine) as db:
        await db.execute(
            text("DELETE FROM match_injuries WHERE local_match_id=:match_id"),
            {"match_id": match_id},
        )
        await db.execute(
            text(
                "DELETE FROM match_injury_sync_states WHERE local_match_id=:match_id"
            ),
            {"match_id": match_id},
        )
        await db.execute(
            text("DELETE FROM matches WHERE local_match_id=:match_id"),
            {"match_id": match_id},
        )
        await db.execute(
            text("DELETE FROM leagues WHERE league_id=:league_id"),
            {"league_id": league_id},
        )
        await db.execute(
            text(
                "DELETE FROM match_injuries "
                "WHERE provider='api-football' "
                "AND provider_player_id='phase15-player' "
                "AND provider_team_id='phase15-team' "
                "AND local_match_id IS NULL"
            )
        )
        await db.commit()


async def drop_test_trigger(engine, table, trigger_name, function_name):
    async with AsyncSession(engine) as db:
        await db.execute(
            text(f"DROP TRIGGER IF EXISTS {trigger_name} ON {table}")
        )
        await db.execute(text(f"DROP FUNCTION IF EXISTS {function_name}()"))
        await db.commit()


async def row_count(engine, table, match_id):
    async with AsyncSession(engine) as db:
        result = await db.execute(
            text(f"SELECT count(*) FROM {table} WHERE local_match_id=:match_id"),
            {"match_id": match_id},
        )
        return int(result.scalar_one())


async def assert_resource_lock_available(engine, match_id):
    async with AsyncSession(engine) as db:
        result = await db.execute(
            text(
                "SELECT pg_try_advisory_xact_lock("
                "hashtextextended(:lock_identity, 0))"
            ),
            {
                "lock_identity": build_resource_identity(
                    "injury_initial",
                    match_id,
                )
            },
        )
        assert result.scalar_one() is True
        await db.rollback()


class StubMatchRepository:
    def __init__(self, fixture_id):
        self.fixture_id = fixture_id

    async def get_by_id(self, db, local_match_id, allowed_ids=None):
        result = await db.execute(
            select(Match).where(
                Match.local_match_id == local_match_id,
                Match.provider == "api-football",
                Match.provider_fixture_id == self.fixture_id,
            )
        )
        return result.scalar_one_or_none()


class StubInjuryService:
    def __init__(self, match_id, fixture_id, *, barrier=None):
        self.match_id = match_id
        self.fixture_id = fixture_id
        self.barrier = barrier

    async def prepare_initial_ingestion(
        self,
        db,
        local_match_id,
        *,
        expected_provider_fixture_id=None,
    ):
        if self.barrier is not None:
            await self.barrier.wait()
        return InjuryPreparationResult(
            state="success",
            local_match_id=self.match_id,
            provider_fixture_id=self.fixture_id,
            provider_state="success",
            rows=[
                {
                    "local_match_id": self.match_id,
                    "provider": "api-football",
                    "provider_fixture_id": self.fixture_id,
                    "record_fingerprint": "a" * 64,
                    "identity_state": "UNRESOLVED",
                    "provider_player_id": "77",
                    "local_player_id": None,
                    "provider_team_id": "33",
                    "local_team_id": None,
                    "provider_type_raw": "Missing Fixture",
                    "provider_reason_raw": "Injury",
                    "availability_status": "CONFIRMED_UNAVAILABLE",
                    "absence_category": "INJURY",
                    "raw_payload": {
                        "fixture": {"id": self.fixture_id},
                        "player": {"id": 77},
                    },
                    "status": "ACTIVE",
                }
            ],
        )

    async def ensure_player_identities(self, db, rows):
        return None

    async def recover_unresolved_player_identities(
        self,
        db,
        local_match_id,
        *,
        provider="api-football",
    ):
        return 0


async def create_failure_trigger(engine, table, trigger_name, function_name):
    async with AsyncSession(engine) as db:
        await db.execute(
            text(
                f"CREATE FUNCTION {function_name}() RETURNS trigger "
                "LANGUAGE plpgsql AS $$ "
                "BEGIN RAISE EXCEPTION 'AUD-02 controlled failure'; END; $$"
            )
        )
        await db.execute(
            text(
                f"CREATE TRIGGER {trigger_name} BEFORE INSERT OR UPDATE ON {table} "
                f"FOR EACH ROW EXECUTE FUNCTION {function_name}()"
            )
        )
        await db.commit()


def scenario_postgresql_injury_insert_failure_rolls_back():
    async def run():
        engine = async_engine()
        match_id, fixture_id, league_id = new_test_ids()
        trigger = ("match_injuries", "aud02_fail_injury", "aud02_raise_injury")
        try:
            await seed_match(engine, match_id, fixture_id, league_id)
            await create_failure_trigger(engine, *trigger)
            async with AsyncSession(engine) as db:
                sync = InjurySyncService(
                    StubInjuryService(match_id, fixture_id),
                    match_repository=StubMatchRepository(fixture_id),
                    injury_repository=InjuryRepository(),
                )
                with raises(Exception):
                    await sync.sync_initial_ingestion(db, match_id)
                await db.rollback()
                check = await db.execute(text("SELECT 1"))
                assert check.scalar_one() == 1
                await db.rollback()

            assert await row_count(engine, "match_injuries", match_id) == 0
            assert await row_count(engine, "match_injury_sync_states", match_id) == 1
            async with AsyncSession(engine) as db:
                state = await db.execute(
                    text(
                        "SELECT sync_status, claim_token "
                        "FROM match_injury_sync_states WHERE local_match_id=:match_id"
                    ),
                    {"match_id": match_id},
                )
                sync_status, claim_token = state.one()
                assert sync_status == "PENDING"
                assert claim_token is not None
            await assert_resource_lock_available(engine, match_id)
        finally:
            await drop_test_trigger(engine, *trigger)
            await cleanup_owned_rows(engine, match_id, league_id)
            await engine.dispose()

    asyncio.run(run())


def scenario_postgresql_sync_state_failure_rolls_back_injury_records():
    async def run():
        engine = async_engine()
        match_id, fixture_id, league_id = new_test_ids()
        trigger = (
            "match_injury_sync_states",
            "aud02_fail_sync_state",
            "aud02_raise_sync_state",
        )
        try:
            await seed_match(engine, match_id, fixture_id, league_id)
            await create_failure_trigger(engine, *trigger)
            async with AsyncSession(engine) as db:
                sync = InjurySyncService(
                    StubInjuryService(match_id, fixture_id),
                    match_repository=StubMatchRepository(fixture_id),
                    injury_repository=InjuryRepository(),
                )
                with raises(Exception):
                    await sync.sync_initial_ingestion(db, match_id)
                await db.rollback()
                check = await db.execute(text("SELECT 1"))
                assert check.scalar_one() == 1
                await db.rollback()

            assert await row_count(engine, "match_injuries", match_id) == 0
            assert await row_count(engine, "match_injury_sync_states", match_id) == 0
            await assert_resource_lock_available(engine, match_id)
        finally:
            await drop_test_trigger(engine, *trigger)
            await cleanup_owned_rows(engine, match_id, league_id)
            await engine.dispose()

    asyncio.run(run())


def scenario_postgresql_provider_failure_is_not_successful():
    async def run():
        engine = async_engine()
        match_id, fixture_id, league_id = new_test_ids()
        try:
            await seed_match(engine, match_id, fixture_id, league_id)

            class FailedPreparationService:
                async def prepare_initial_ingestion(
                    self,
                    db,
                    local_match_id,
                    *,
                    expected_provider_fixture_id=None,
                ):
                    return InjuryPreparationResult(
                        state="provider_error",
                        local_match_id=local_match_id,
                        provider_fixture_id=fixture_id,
                        error_code="CONTROLLED_PROVIDER_FAILURE",
                    )

            async with AsyncSession(engine) as db:
                sync = InjurySyncService(
                    FailedPreparationService(),
                    match_repository=StubMatchRepository(fixture_id),
                    injury_repository=InjuryRepository(),
                )
                result = await sync.sync_initial_ingestion(db, match_id)
                assert result.state == "provider_error"
                assert result.sync_status == "FAILED"
                await db.commit()

            assert await row_count(engine, "match_injuries", match_id) == 0
            async with AsyncSession(engine) as db:
                state = await db.execute(
                    text(
                        "SELECT sync_status FROM match_injury_sync_states "
                        "WHERE local_match_id=:match_id"
                    ),
                    {"match_id": match_id},
                )
                assert state.scalar_one() == "FAILED"
        finally:
            await cleanup_owned_rows(engine, match_id, league_id)
            await engine.dispose()

    asyncio.run(run())


def scenario_postgresql_invalid_snapshots_fail_and_retry():
    async def run():
        engine = async_engine()
        owned_matches = []

        class ControlledClient:
            def __init__(self, fixture_id, responses):
                self.fixture_id = fixture_id
                self.responses = list(responses)
                self.calls = 0

            async def get_with_metadata(self, path, params=None, retries=2):
                assert path == "/injuries"
                assert params == {"fixture": self.fixture_id}
                assert retries == 0
                self.calls += 1
                status_code, payload = self.responses.pop(0)
                return FootballAPIResponse(
                    status_code=status_code,
                    payload=payload,
                )

        def valid_item(fixture_id, suffix):
            return {
                "fixture": {"id": fixture_id},
                "player": {
                    "id": f"aud02-player-{suffix}",
                    "type": "Missing Fixture",
                    "reason": "Knee Injury",
                },
                "team": {"id": f"aud02-team-{suffix}"},
            }

        async def new_match():
            match_id, fixture_id, league_id = new_test_ids()
            owned_matches.append((match_id, league_id))
            await seed_match(engine, match_id, fixture_id, league_id)
            return match_id, fixture_id

        async def run_sync(match_id, fixture_id, client):
            service = InjuryService(
                InjuryProvider(client),
                match_repository=MatchRepository(),
                injury_repository=InjuryRepository(),
            )
            sync = InjurySyncService(
                service,
                match_repository=MatchRepository(),
                injury_repository=InjuryRepository(),
            )
            async with AsyncSession(engine) as db:
                result = await sync.sync_initial_ingestion(db, match_id)
                if result.state in {
                    "already_completed",
                    "success",
                    "success_empty",
                    "provider_error",
                    "invalid_response",
                    "identity_error",
                    "not_eligible",
                    "match_not_found",
                }:
                    await db.commit()
                else:
                    await db.rollback()
            return result

        async def make_retry_due(match_id):
            async with AsyncSession(engine) as db:
                await db.execute(
                    text(
                        "UPDATE match_injury_sync_states "
                        "SET next_eligible_at=now()-interval '1 second' "
                        "WHERE local_match_id=:match_id"
                    ),
                    {"match_id": match_id},
                )
                await db.commit()

        async def assert_state(match_id, *, injury_count, sync_status, record_count):
            async with AsyncSession(engine) as db:
                injuries = await db.execute(
                    text(
                        "SELECT count(*) FROM match_injuries "
                        "WHERE local_match_id=:match_id"
                    ),
                    {"match_id": match_id},
                )
                state = await db.execute(
                    text(
                        "SELECT sync_status,last_record_count "
                        "FROM match_injury_sync_states WHERE local_match_id=:match_id"
                    ),
                    {"match_id": match_id},
                )
                state_row = state.one_or_none()
            assert injuries.scalar_one() == injury_count
            if sync_status is None:
                assert state_row is None
            else:
                assert state_row == (sync_status, record_count)

        try:
            match_id, fixture_id = await new_match()
            valid_client = ControlledClient(
                fixture_id,
                [(200, {"response": [valid_item(fixture_id, "valid")]})],
            )
            result = await run_sync(match_id, fixture_id, valid_client)
            assert result.state == "success"
            await assert_state(
                match_id,
                injury_count=1,
                sync_status="SUCCESS",
                record_count=1,
            )
            duplicate = await run_sync(match_id, fixture_id, valid_client)
            assert duplicate.state == "retry_scheduled"
            assert valid_client.calls == 1

            match_id, fixture_id = await new_match()
            fixtureless = {
                "player": {"id": "aud02-player-missing", "type": "Missing Fixture"},
                "team": {"id": "aud02-team-missing"},
            }
            retry_client = ControlledClient(
                fixture_id,
                [
                    (200, {"response": [fixtureless]}),
                    (200, {"response": [valid_item(fixture_id, "retry")]}),
                ],
            )
            result = await run_sync(match_id, fixture_id, retry_client)
            assert result.state == "invalid_response"
            assert result.sync_status == "FAILED"
            await assert_state(
                match_id,
                injury_count=0,
                sync_status="FAILED",
                record_count=None,
            )
            await make_retry_due(match_id)
            retried = await run_sync(match_id, fixture_id, retry_client)
            assert retried.state == "success"
            await assert_state(
                match_id,
                injury_count=1,
                sync_status="SUCCESS",
                record_count=1,
            )
            duplicate = await run_sync(match_id, fixture_id, retry_client)
            assert duplicate.state == "retry_scheduled"
            assert retry_client.calls == 2

            invalid_payloads = [
                (
                    "mixed",
                    {
                        "response": [
                            valid_item(0, "mixed"),
                            fixtureless,
                        ]
                    },
                ),
                (
                    "mismatch",
                    {
                        "response": [
                            {
                                "fixture": {"id": 42},
                                "player": {"id": "aud02-player-wrong"},
                                "team": {"id": "aud02-team-wrong"},
                            }
                        ]
                    },
                ),
                ("malformed", {"response": [None]}),
            ]
            for name, payload in invalid_payloads:
                match_id, fixture_id = await new_match()
                if name == "mixed":
                    payload["response"][0]["fixture"]["id"] = fixture_id
                client = ControlledClient(fixture_id, [(200, payload)])
                result = await run_sync(match_id, fixture_id, client)
                assert result.state == "invalid_response", name
                assert result.sync_status == "FAILED", name
                await assert_state(
                    match_id,
                    injury_count=0,
                    sync_status="FAILED",
                    record_count=None,
                )

            match_id, fixture_id = await new_match()
            empty_client = ControlledClient(fixture_id, [(200, {"response": []})])
            result = await run_sync(match_id, fixture_id, empty_client)
            assert result.state == "success_empty"
            assert result.sync_status == "SUCCESS_EMPTY"
            await assert_state(
                match_id,
                injury_count=0,
                sync_status="SUCCESS_EMPTY",
                record_count=0,
            )

            match_id, fixture_id = await new_match()
            no_content_client = ControlledClient(fixture_id, [(204, None)])
            result = await run_sync(match_id, fixture_id, no_content_client)
            assert result.state == "invalid_response"
            assert result.sync_status == "FAILED"
            await assert_state(
                match_id,
                injury_count=0,
                sync_status="FAILED",
                record_count=None,
            )
        finally:
            for match_id, league_id in owned_matches:
                await cleanup_owned_rows(engine, match_id, league_id)
            await engine.dispose()

    asyncio.run(run())


def scenario_postgresql_commit_failure_propagates_through_api_and_rolls_back(monkeypatch):
    async def run():
        from app.api import matches as matches_api

        engine = async_engine()
        match_id, fixture_id, league_id = new_test_ids()
        trigger = (
            "match_injury_sync_states",
            "aud02_fail_commit",
            "aud02_raise_commit",
        )
        try:
            await seed_match(engine, match_id, fixture_id, league_id)
            await create_failure_trigger(engine, *trigger)
            async with AsyncSession(engine) as db:
                async def allowed_match(_match_id, _db):
                    return SimpleNamespace(match_id=match_id)

                class ProviderStub:
                    def __init__(self, client):
                        pass

                monkeypatch.setattr(matches_api, "_assert_match_allowed", allowed_match)
                monkeypatch.setattr(matches_api, "InjuryProvider", ProviderStub)
                monkeypatch.setattr(matches_api, "FootballAPIClient", lambda: object())
                monkeypatch.setattr(
                    matches_api,
                    "InjuryService",
                    lambda _provider: StubInjuryService(match_id, fixture_id),
                )

                with raises(Exception):
                    await matches_api.sync_match_injuries(match_id, db)
                check = await db.execute(text("SELECT 1"))
                assert check.scalar_one() == 1
                await db.rollback()

            assert await row_count(engine, "match_injuries", match_id) == 0
            assert await row_count(engine, "match_injury_sync_states", match_id) == 0
            await assert_resource_lock_available(engine, match_id)
        finally:
            await drop_test_trigger(engine, *trigger)
            await cleanup_owned_rows(engine, match_id, league_id)
            await engine.dispose()

    asyncio.run(run())


def scenario_postgresql_concurrent_duplicate_initial_sync_is_serialized():
    async def run():
        engine = async_engine()
        match_id, fixture_id, league_id = new_test_ids()
        provider_started = asyncio.Event()
        release_provider = asyncio.Event()
        preparation_count = 0

        class BlockingService(StubInjuryService):
            async def prepare_initial_ingestion(
                self,
                db,
                local_match_id,
                *,
                expected_provider_fixture_id=None,
            ):
                nonlocal preparation_count
                preparation_count += 1
                provider_started.set()
                await release_provider.wait()
                return await super().prepare_initial_ingestion(
                    db,
                    local_match_id,
                    expected_provider_fixture_id=expected_provider_fixture_id,
                )

        try:
            await seed_match(engine, match_id, fixture_id, league_id)

            async def run_one(injury_service):
                async with AsyncSession(engine) as db:
                    sync = InjurySyncService(
                        injury_service,
                        match_repository=StubMatchRepository(fixture_id),
                        injury_repository=InjuryRepository(),
                    )
                    result = await sync.sync_initial_ingestion(db, match_id)
                    if result.state in {
                        "success",
                        "success_empty",
                        "provider_error",
                        "invalid_response",
                    }:
                        await db.commit()
                    else:
                        await db.rollback()
                    return result.state

            first = asyncio.create_task(
                run_one(BlockingService(match_id, fixture_id))
            )
            await asyncio.wait_for(provider_started.wait(), timeout=10)
            second_state = await run_one(StubInjuryService(match_id, fixture_id))
            release_provider.set()
            first_state = await asyncio.wait_for(first, timeout=15)

            assert sorted([first_state, second_state]) == [
                "retry_scheduled",
                "success",
            ]
            assert preparation_count == 1
            assert await row_count(engine, "match_injuries", match_id) == 1
            async with AsyncSession(engine) as db:
                result = await db.execute(
                    text(
                        "SELECT sync_status FROM match_injury_sync_states "
                        "WHERE local_match_id=:match_id"
                    ),
                    {"match_id": match_id},
                )
                assert result.scalar_one() == "SUCCESS"
        finally:
            await cleanup_owned_rows(engine, match_id, league_id)
            await engine.dispose()

    asyncio.run(run())


def scenario_postgresql_different_matches_do_not_share_resource_lock():
    async def run():
        engine = async_engine()
        first = new_test_ids()
        second = new_test_ids()
        both_entered_insert = asyncio.Event()
        insert_count = 0

        class IndependentRepository(InjuryRepository):
            async def reconcile_observations(self, db, rows):
                nonlocal insert_count
                insert_count += 1
                if insert_count == 2:
                    both_entered_insert.set()
                await both_entered_insert.wait()
                return await super().reconcile_observations(db, rows)

        try:
            await seed_match(engine, *first)
            await seed_match(engine, *second)

            async def run_one(ids):
                match_id, fixture_id, _ = ids
                async with AsyncSession(engine) as db:
                    sync = InjurySyncService(
                        StubInjuryService(match_id, fixture_id),
                        match_repository=StubMatchRepository(fixture_id),
                        injury_repository=IndependentRepository(),
                    )
                    result = await sync.sync_initial_ingestion(db, match_id)
                    if result.state == "success":
                        await db.commit()
                    else:
                        await db.rollback()
                    return result.state

            results = await asyncio.wait_for(
                asyncio.gather(run_one(first), run_one(second)),
                timeout=15,
            )
            assert results == ["success", "success"]
            assert await row_count(engine, "match_injuries", first[0]) == 1
            assert await row_count(engine, "match_injuries", second[0]) == 1
        finally:
            await cleanup_owned_rows(engine, first[0], first[2])
            await cleanup_owned_rows(engine, second[0], second[2])
            await engine.dispose()

    asyncio.run(run())


def scenario_postgresql_resource_lock_recovers_after_persistence_exception():
    async def run():
        engine = async_engine()
        match_id, fixture_id, league_id = new_test_ids()

        class FailOnceRepository(InjuryRepository):
            fail_once = True

            async def reconcile_observations(self, db, rows):
                if self.fail_once:
                    self.fail_once = False
                    raise RuntimeError("controlled persistence exception")
                return await super().reconcile_observations(db, rows)

        try:
            await seed_match(engine, match_id, fixture_id, league_id)
            repository = FailOnceRepository()
            async with AsyncSession(engine) as db:
                sync = InjurySyncService(
                    StubInjuryService(match_id, fixture_id),
                    match_repository=StubMatchRepository(fixture_id),
                    injury_repository=repository,
                )
                with raises(RuntimeError):
                    await sync.sync_initial_ingestion(db, match_id)
                await db.rollback()
                check = await db.execute(text("SELECT 1"))
                assert check.scalar_one() == 1
                await db.rollback()
                assert await row_count(engine, "match_injuries", match_id) == 0
                await assert_resource_lock_available(engine, match_id)
                await db.execute(
                    text(
                        "UPDATE match_injury_sync_states "
                        "SET claim_token=NULL, "
                        "next_eligible_at=now()-interval '1 second' "
                        "WHERE local_match_id=:match_id"
                    ),
                    {"match_id": match_id},
                )
                await db.commit()
                result = await sync.sync_initial_ingestion(db, match_id)
                assert result.state == "success"
                await db.commit()

            assert await row_count(engine, "match_injuries", match_id) == 1
            assert await row_count(engine, "match_injury_sync_states", match_id) == 1
        finally:
            await cleanup_owned_rows(engine, match_id, league_id)
            await engine.dispose()

    asyncio.run(run())


def scenario_provider_http_is_outside_transaction_and_resource_lock():
    async def run():
        engine = async_engine()
        match_id, fixture_id, league_id = new_test_ids()
        observed = []
        sync_connection = engine.sync_engine

        def capture_advisory_lock(_conn, _cursor, statement, _params, _context, _many):
            if "pg_try_advisory_xact_lock" in statement:
                observed.append(("lock", None))

        class ProviderStub:
            async def get_injuries(self, provider_fixture_id):
                observed.append(("provider", db.in_transaction()))
                return InjuryProviderResult(
                    state="success",
                    records=[
                        {
                            "fixture": {"id": provider_fixture_id},
                            "player": {"id": "unknown-player", "type": "Missing Fixture"},
                            "team": {"id": "unknown-team"},
                        }
                    ],
                )

        event.listen(sync_connection, "before_cursor_execute", capture_advisory_lock)
        try:
            await seed_match(engine, match_id, fixture_id, league_id)
            async with AsyncSession(engine) as db:
                service = InjuryService(
                    ProviderStub(),
                    match_repository=MatchRepository(),
                )
                sync = InjurySyncService(
                    service,
                    injury_repository=InjuryRepository(),
                )
                result = await sync.sync_initial_ingestion(db, match_id)
                assert result.state == "success"
                await db.commit()

            provider_event = next(item for item in observed if item[0] == "provider")
            lock_event_index = next(
                index for index, item in enumerate(observed) if item[0] == "lock"
            )
            provider_event_index = observed.index(provider_event)
            assert provider_event[1] is False
            assert lock_event_index < provider_event_index
            assert any(
                item[0] == "lock"
                for item in observed[provider_event_index + 1 :]
            )
            async with AsyncSession(engine) as db:
                player_count = await db.execute(
                    text(
                        "SELECT count(*) FROM players WHERE provider='api-football' "
                        "AND provider_id='unknown-player'"
                    )
                )
                team_count = await db.execute(
                    text(
                        "SELECT count(*) FROM teams WHERE provider='api-football' "
                        "AND provider_id='unknown-team'"
                    )
                )
                assert player_count.scalar_one() == 0
                assert team_count.scalar_one() == 0
        finally:
            event.remove(sync_connection, "before_cursor_execute", capture_advisory_lock)
            await cleanup_owned_rows(engine, match_id, league_id)
            await engine.dispose()

    asyncio.run(run())


def scenario_postgresql_match_deletion_preserves_injury_history():
    if not TEST_DATABASE_URL:
        raise RuntimeError("isolated PostgreSQL test database is not configured")
    engine = async_engine()

    async def run():
        async with engine.connect() as db:
            database_name = await db.execute(text("SELECT current_database()"))
            assert database_name.scalar_one() == "fover_injury_audit_test"

        match_id, fixture_id, league_id = new_test_ids()
        await seed_match(engine, match_id, fixture_id, league_id)
        try:
            async with AsyncSession(engine) as db:
                await db.execute(
                    text(
                        "INSERT INTO match_injuries "
                        "(local_match_id, provider, provider_fixture_id, identity_state, "
                        "provider_player_id, provider_team_id, availability_status, "
                        "absence_category, raw_payload, status) "
                        "VALUES (:match_id, 'api-football', :fixture_id, 'UNRESOLVED', "
                        "'phase15-player', 'phase15-team', 'UNKNOWN', 'UNKNOWN', "
                        "'{}'::jsonb, 'ACTIVE')"
                    ),
                    {"match_id": match_id, "fixture_id": fixture_id},
                )
                await db.commit()

            async with AsyncSession(engine) as db:
                await db.execute(
                    text("DELETE FROM matches WHERE local_match_id=:match_id"),
                    {"match_id": match_id},
                )
                await db.commit()

            async with AsyncSession(engine) as db:
                row = await db.execute(
                    text(
                        "SELECT provider_fixture_id, local_match_id "
                        "FROM match_injuries "
                        "WHERE provider='api-football' "
                        "AND provider_fixture_id=:fixture_id"
                    ),
                    {"fixture_id": fixture_id},
                )
                assert row.one_or_none() == (fixture_id, None)
        finally:
            await cleanup_owned_rows(engine, match_id, league_id)
        await engine.dispose()

    asyncio.run(run())


class PostgreSQLAud02IntegrationTests(unittest.TestCase):
    @unittest.skipUnless(
        TEST_DATABASE_URL,
        "Set INJURY_AUD02_TEST_DATABASE_URL to an isolated PostgreSQL database",
    )
    def test_match_deletion_preserves_injury_history(self):
        scenario_postgresql_match_deletion_preserves_injury_history()

    @unittest.skipUnless(
        TEST_DATABASE_URL,
        "Set INJURY_AUD02_TEST_DATABASE_URL to an isolated PostgreSQL database",
    )
    def test_injury_insert_failure_rolls_back(self):
        scenario_postgresql_injury_insert_failure_rolls_back()

    @unittest.skipUnless(
        TEST_DATABASE_URL,
        "Set INJURY_AUD02_TEST_DATABASE_URL to an isolated PostgreSQL database",
    )
    def test_sync_state_failure_rolls_back_injury_records(self):
        scenario_postgresql_sync_state_failure_rolls_back_injury_records()

    @unittest.skipUnless(
        TEST_DATABASE_URL,
        "Set INJURY_AUD02_TEST_DATABASE_URL to an isolated PostgreSQL database",
    )
    def test_provider_failure_never_persists_success_state(self):
        scenario_postgresql_provider_failure_is_not_successful()

    @unittest.skipUnless(
        TEST_DATABASE_URL,
        "Set INJURY_AUD02_TEST_DATABASE_URL to an isolated PostgreSQL database",
    )
    def test_invalid_snapshots_fail_and_retry(self):
        scenario_postgresql_invalid_snapshots_fail_and_retry()

    @unittest.skipUnless(
        TEST_DATABASE_URL,
        "Set INJURY_AUD02_TEST_DATABASE_URL to an isolated PostgreSQL database",
    )
    def test_commit_failure_propagates_through_api_and_rolls_back(self):
        monkeypatch = NoopMonkeyPatch()
        try:
            scenario_postgresql_commit_failure_propagates_through_api_and_rolls_back(
                monkeypatch
            )
        finally:
            monkeypatch.undo()

    @unittest.skipUnless(
        TEST_DATABASE_URL,
        "Set INJURY_AUD02_TEST_DATABASE_URL to an isolated PostgreSQL database",
    )
    def test_concurrent_duplicate_initial_sync_is_serialized(self):
        scenario_postgresql_concurrent_duplicate_initial_sync_is_serialized()

    @unittest.skipUnless(
        TEST_DATABASE_URL,
        "Set INJURY_AUD02_TEST_DATABASE_URL to an isolated PostgreSQL database",
    )
    def test_different_matches_do_not_share_resource_lock(self):
        scenario_postgresql_different_matches_do_not_share_resource_lock()

    @unittest.skipUnless(
        TEST_DATABASE_URL,
        "Set INJURY_AUD02_TEST_DATABASE_URL to an isolated PostgreSQL database",
    )
    def test_resource_lock_recovers_after_persistence_exception(self):
        scenario_postgresql_resource_lock_recovers_after_persistence_exception()

    @unittest.skipUnless(
        TEST_DATABASE_URL,
        "Set INJURY_AUD02_TEST_DATABASE_URL to an isolated PostgreSQL database",
    )
    def test_resource_lock_recovers_after_cancellation(self):
        scenario_postgresql_resource_lock_recovers_after_cancellation()

    @unittest.skipUnless(
        TEST_DATABASE_URL,
        "Set INJURY_AUD02_TEST_DATABASE_URL to an isolated PostgreSQL database",
    )
    def test_provider_http_is_outside_transaction_and_resource_lock(self):
        scenario_provider_http_is_outside_transaction_and_resource_lock()


class NoopMonkeyPatch:
    def __init__(self):
        self.originals = []

    def setattr(self, obj, name, value):
        self.originals.append((obj, name, getattr(obj, name)))
        setattr(obj, name, value)

    def undo(self):
        for obj, name, value in reversed(self.originals):
            setattr(obj, name, value)


def scenario_postgresql_resource_lock_recovers_after_cancellation():
    async def run():
        engine = async_engine()
        match_id, fixture_id, league_id = new_test_ids()
        entered_persistence = asyncio.Event()

        class BlockingRepository(InjuryRepository):
            async def reconcile_observations(self, db, rows):
                entered_persistence.set()
                await asyncio.Event().wait()

        try:
            await seed_match(engine, match_id, fixture_id, league_id)
            async with AsyncSession(engine) as db:
                sync = InjurySyncService(
                    StubInjuryService(match_id, fixture_id),
                    match_repository=StubMatchRepository(fixture_id),
                    injury_repository=BlockingRepository(),
                )
                task = asyncio.create_task(
                    sync.sync_initial_ingestion(db, match_id)
                )
                await asyncio.wait_for(entered_persistence.wait(), timeout=10)
                task.cancel()
                with raises(asyncio.CancelledError):
                    await task
                await db.rollback()
                check = await db.execute(text("SELECT 1"))
                assert check.scalar_one() == 1
                await db.rollback()

            assert await row_count(engine, "match_injuries", match_id) == 0
            await assert_resource_lock_available(engine, match_id)
        finally:
            await cleanup_owned_rows(engine, match_id, league_id)
            await engine.dispose()

    asyncio.run(run())


if __name__ == "__main__":
    unittest.main()
