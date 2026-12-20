import asyncio
import os
import re
import secrets
from urllib.parse import urlsplit

import pytest
import redis
from redis.exceptions import RedisError
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import create_async_engine


_RESTRICTED_ROLE_FLAGS = (
    "rolsuper",
    "rolcreatedb",
    "rolcreaterole",
    "rolreplication",
    "rolbypassrls",
)


def _fail(message):
    raise pytest.UsageError(f"Isolated test environment guard: {message}")


def _expected_identity_from_environment():
    run_id = os.environ.get("FOVER_EVENT_TEST_RUN_ID", "")
    if not re.fullmatch(r"[a-f0-9]{12}", run_id):
        _fail("FOVER_EVENT_TEST_RUN_ID must be a 12-character per-run identifier.")
    return {
        "run_id": run_id,
        "host": "127.0.0.1",
        "port": int(os.environ.get("FOVER_EVENT_TEST_PG_PORT", "0")),
        "database": f"fover_event_test_{run_id}",
        "app_role": f"fover_event_app_{run_id}",
        "migration_role": f"fover_event_migrate_{run_id}",
        "sentinel": os.environ.get("FOVER_EVENT_TEST_SENTINEL", ""),
        "alembic_head": os.environ.get("FOVER_EVENT_TEST_ALEMBIC_HEAD", ""),
    }


def _check_database_url(value, label, expected_role, identity):
    try:
        target = make_url(value)
    except (TypeError, ValueError, SQLAlchemyError):
        _fail(f"{label} is not a valid database URL.")
    if (
        target.drivername not in {"postgresql", "postgresql+asyncpg"}
        or target.host != identity["host"]
        or target.port != identity["port"]
        or target.database != identity["database"]
        or target.username != expected_role
        or not target.password
        or target.query
    ):
        _fail(f"{label} does not match the per-run isolated PostgreSQL target.")
    return target


def _check_redis_url(value, label, expected_port):
    try:
        target = urlsplit(value)
        port = target.port
    except (TypeError, ValueError):
        _fail(f"{label} is not a valid Redis URL.")
    if (
        target.scheme != "redis"
        or target.hostname != "127.0.0.1"
        or port != expected_port
        or target.path != "/15"
        or target.username
        or target.password
        or target.query
        or target.fragment
    ):
        _fail(f"{label} does not target this run's isolated Redis service.")


async def _verify_database_identity(engine, label, expected_role, identity):
    try:
        async with engine.connect() as connection:
            row = (
                await connection.execute(
                    text(
                        """
                        SELECT current_database(),
                               current_user,
                               inet_server_port(),
                               inet_server_addr()::text,
                               pg_get_userbyid(database.datdba),
                               role.rolsuper,
                               role.rolcreatedb,
                               role.rolcreaterole,
                               role.rolreplication,
                               role.rolbypassrls,
                               has_database_privilege(current_user, current_database(), 'CREATE'),
                               has_schema_privilege(current_user, 'public', 'CREATE')
                        FROM pg_database AS database
                        JOIN pg_roles AS role ON role.rolname = current_user
                        WHERE database.datname = current_database()
                        """
                    )
                )
            ).one_or_none()
            if (
                row is None
                or row[0] != identity["database"]
                or row[1] != expected_role
                or row[2] != 5432
                or not row[3]
                or row[4] != identity["migration_role"]
                or any(row[index] for index in range(5, 10))
            ):
                _fail(f"{label} reported an unexpected database, role, owner, or server identity.")
            if expected_role == identity["app_role"] and any(row[index] for index in (10, 11)):
                _fail(f"{label} application role has schema-creation privileges.")

            sentinel = (
                await connection.execute(
                    text(
                        """
                        SELECT sentinel
                        FROM public.fover_test_run_sentinel
                        WHERE run_id = :run_id
                        """
                    ),
                    {"run_id": identity["run_id"]},
                )
            ).scalar_one_or_none()
            if not identity["sentinel"] or sentinel != identity["sentinel"]:
                _fail(f"{label} run sentinel did not match.")

            if expected_role == identity["migration_role"]:
                legacy_head = identity["alembic_head"] == "20261202_squad_auto_sync"
                required_tables = [
                    "to_regclass('public.teams')",
                    "to_regclass('public.matches')",
                    "to_regclass('public.alembic_version')",
                ]
                if not legacy_head:
                    required_tables.insert(
                        2,
                        "to_regclass('public.match_events')",
                    )
                table_count = (
                    await connection.execute(
                        text(
                            """
                            SELECT count(*)
                            FROM unnest(ARRAY[
                                """
                            + ",\n                                ".join(required_tables)
                            + """
                            ]) AS required_table
                            WHERE required_table IS NOT NULL
                            """
                        )
                    )
                ).scalar_one()
                if table_count != len(required_tables):
                    _fail(f"{label} application schema is missing required tables.")

                versions = (
                    await connection.execute(
                        text("SELECT version_num FROM public.alembic_version ORDER BY version_num")
                    )
                ).scalars().all()
                if not identity["alembic_head"] or versions != [identity["alembic_head"]]:
                    _fail(f"{label} Alembic revision is missing or unexpected.")

                if not legacy_head:
                    constraint = (
                        await connection.execute(
                            text(
                                """
                                SELECT pg_get_constraintdef(oid)
                                FROM pg_constraint
                                WHERE conrelid = 'public.teams'::regclass
                                  AND conname = 'uq_teams_provider_provider_id'
                                  AND contype = 'u'
                                  AND convalidated
                                """
                            )
                        )
                    ).scalar_one_or_none()
                    if " ".join((constraint or "").lower().split()) != (
                        "unique (provider, provider_id)"
                    ):
                        _fail(f"{label} Team provider identity constraint is not verified.")

            if expected_role == identity["app_role"]:
                can_select = await connection.execute(
                    text("SELECT has_table_privilege(current_user, 'public.teams', 'SELECT')")
                )
                if can_select.scalar_one() is not True:
                    _fail(f"{label} application role lacks required application-table access.")
    finally:
        await engine.dispose()


def _verify_redis_connectivity(redis_url, expected_port):
    key = f"fover_test_guard:{secrets.token_hex(12)}"
    value = secrets.token_hex(16)
    client = redis.Redis.from_url(
        redis_url,
        decode_responses=True,
        socket_connect_timeout=3,
        socket_timeout=3,
    )
    try:
        if not client.ping():
            _fail("The isolated Redis target did not respond to PING.")
        if not client.set(key, value, ex=30, nx=True):
            _fail("Could not create an isolated Redis guard key.")
        round_trip = client.get(key)
        removed = client.delete(key)
        target = client.connection_pool.connection_kwargs
        if (
            target.get("host") != "127.0.0.1"
            or target.get("port") != expected_port
            or int(target.get("db", -1)) != 15
        ):
            _fail("Redis client is not connected to this run's isolated service.")
    except (RedisError, OSError, TimeoutError) as exc:
        _fail(f"Redis target verification failed ({type(exc).__name__}).")
    finally:
        client.close()
    if round_trip != value or removed != 1:
        _fail("The isolated Redis guard key round-trip or cleanup failed.")


def pytest_configure(config):
    if os.environ.get("APP_ENV", "").lower() != "test":
        _fail("APP_ENV must be explicitly set to test.")
    if os.environ.get("TEST_DATABASE_URL"):
        _fail("TEST_DATABASE_URL is not an approved database source.")
    for name in (
        "INJURY_AUD02_TEST_DATABASE_URL",
        "TRANSFER_AUDIT_TEST_DATABASE_URL",
    ):
        if os.environ.get(name):
            _fail(f"{name} is outside this per-run isolated test profile.")

    identity = _expected_identity_from_environment()
    if not identity["sentinel"] or not identity["alembic_head"]:
        _fail("run sentinel and expected Alembic head are required.")
    app_url = os.environ.get("FOVER_EVENT_TEST_DATABASE_URL")
    migration_url = os.environ.get("FOVER_EVENT_TEST_MIGRATION_DATABASE_URL")
    if not app_url or not migration_url:
        _fail("dedicated app and migration database URLs are required.")
    _check_database_url(app_url, "FOVER_EVENT_TEST_DATABASE_URL", identity["app_role"], identity)
    _check_database_url(
        migration_url,
        "FOVER_EVENT_TEST_MIGRATION_DATABASE_URL",
        identity["migration_role"],
        identity,
    )
    generic_url = os.environ.get("DATABASE_URL")
    if generic_url is not None and generic_url != app_url:
        _fail("DATABASE_URL must not override the dedicated test database URL.")
    os.environ["DATABASE_URL"] = app_url

    redis_url = os.environ.get("REDIS_URL")
    redis_port = int(os.environ.get("FOVER_EVENT_TEST_REDIS_PORT", "0"))
    if not redis_url or not 1 < redis_port < 65536:
        _fail("the per-run isolated Redis target is required.")
    _check_redis_url(redis_url, "REDIS_URL", redis_port)
    if os.environ.get("SCHEDULER_ENABLED", "").lower() not in {"false", "0"}:
        _fail("SCHEDULER_ENABLED must be explicitly disabled.")
    if os.environ.get("SQUAD_AUTO_SYNC_ENABLED", "").lower() not in {"false", "0"}:
        _fail("SQUAD_AUTO_SYNC_ENABLED must be explicitly disabled.")

    try:
        app_engine = create_async_engine(app_url, pool_pre_ping=True)
        migration_target = make_url(migration_url)
        if migration_target.drivername == "postgresql":
            migration_target = migration_target.set(
                drivername="postgresql+asyncpg"
            )
        migration_engine = create_async_engine(migration_target, pool_pre_ping=True)

        async def verify_targets():
            await _verify_database_identity(
                app_engine,
                "application URL",
                identity["app_role"],
                identity,
            )
            await _verify_database_identity(
                migration_engine,
                "migration URL",
                identity["migration_role"],
                identity,
            )

        asyncio.run(verify_targets())

        from app.core.config import settings
        from app.db import DATABASE_URL, _get_or_create_engine
        from app.redis import async_redis, sync_redis

        if (
            settings.APP_ENV.lower() != "test"
            or settings.SCHEDULER_ENABLED
            or settings.SQUAD_AUTO_SYNC_ENABLED
            or DATABASE_URL != app_url
        ):
            _fail("effective application settings do not match the isolated test profile.")
        _check_database_url(
            str(_get_or_create_engine().url),
            "application SQLAlchemy engine",
            identity["app_role"],
            identity,
        )
        for label, client in (("sync Redis client", sync_redis), ("async Redis client", async_redis)):
            target = client.connection_pool.connection_kwargs
            if (
                target.get("host") != "127.0.0.1"
                or target.get("port") != redis_port
                or int(target.get("db", -1)) != 15
            ):
                _fail(f"{label} does not target this run's isolated Redis service.")
    except (SQLAlchemyError, OSError, TimeoutError, ValueError) as exc:
        try:
            env_driver = make_url(os.environ["DATABASE_URL"]).drivername
            env_database = make_url(os.environ["DATABASE_URL"]).database
        except Exception:
            env_driver = "invalid"
            env_database = "unknown"
        try:
            import app.db as app_db
            app_driver = make_url(app_db.DATABASE_URL).drivername
        except Exception:
            app_driver = "unimported"
        _fail(
            "isolated PostgreSQL verification failed "
            f"({type(exc).__name__}: {exc}; env_driver={env_driver}; "
            f"env_database={env_database}; app_driver={app_driver})."
        )

    _verify_redis_connectivity(redis_url, redis_port)
