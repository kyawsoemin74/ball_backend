import asyncio
import os
import secrets
from urllib.parse import urlsplit

import asyncpg
import pytest
import redis
from redis.exceptions import RedisError
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import create_async_engine


_DATABASE_HOST = "127.0.0.1"
_DATABASE_PORT = 55432
_DATABASE_NAME = "fover_match_test"
_DATABASE_USER = "fover_match_test"
_AUDIT_DATABASES = {
    "INJURY_AUD02_TEST_DATABASE_URL": (
        "fover_injury_audit_test",
        "fover_injury_audit_test",
    ),
    "TRANSFER_AUDIT_TEST_DATABASE_URL": (
        "fover_transfer_audit_test",
        "fover_transfer_audit_test",
    ),
}
_REDIS_HOST = "127.0.0.1"
_REDIS_PORT = 56379
_REDIS_DB = 15


def _fail(message):
    raise pytest.UsageError(f"Isolated test environment guard: {message}")


def _check_database_url(value, label, database_name, database_user):
    try:
        target = make_url(value)
    except (TypeError, ValueError, SQLAlchemyError):
        _fail(f"{label} is not a valid database URL.")

    if (
        target.drivername not in {"postgresql", "postgresql+asyncpg"}
        or target.host != _DATABASE_HOST
        or target.port != _DATABASE_PORT
        or target.database != database_name
        or target.username != database_user
        or not target.password
        or target.query
    ):
        _fail(f"{label} does not target the approved isolated PostgreSQL instance.")


def _check_redis_url(value, label):
    try:
        target = urlsplit(value)
        port = target.port
    except (TypeError, ValueError):
        _fail(f"{label} is not a valid Redis URL.")

    if (
        target.scheme != "redis"
        or target.hostname != _REDIS_HOST
        or port != _REDIS_PORT
        or target.path != f"/{_REDIS_DB}"
        or target.username
        or target.password
        or target.query
        or target.fragment
    ):
        _fail(f"{label} does not target the approved isolated Redis database.")


def _check_redis_client(client, label):
    target = client.connection_pool.connection_kwargs
    if (
        target.get("host") != _REDIS_HOST
        or target.get("port") != _REDIS_PORT
        or int(target.get("db", -1)) != _REDIS_DB
    ):
        _fail(f"{label} does not target the approved isolated Redis database.")


def _verify_raw_environment():
    if os.environ.get("APP_ENV", "").lower() != "test":
        _fail("APP_ENV must be explicitly set to test.")
    if os.environ.get("TEST_DATABASE_URL"):
        _fail("TEST_DATABASE_URL must be unset; it selects an unapproved database target.")
    for name in _AUDIT_DATABASES:
        if not os.environ.get(name):
            _fail(f"{name} must be explicitly set to its isolated audit database.")
    if os.environ.get("SCHEDULER_ENABLED", "").lower() not in {"false", "0"}:
        _fail("SCHEDULER_ENABLED must be explicitly disabled.")
    if os.environ.get("SQUAD_AUTO_SYNC_ENABLED", "").lower() not in {"false", "0"}:
        _fail("SQUAD_AUTO_SYNC_ENABLED must be explicitly disabled.")

    database_url = os.environ.get("DATABASE_URL")
    if not database_url:
        _fail("DATABASE_URL must be explicitly set.")
    _check_database_url(
        database_url,
        "DATABASE_URL",
        _DATABASE_NAME,
        _DATABASE_USER,
    )
    audit_database_urls = {}
    for name, (database_name, database_user) in _AUDIT_DATABASES.items():
        value = os.environ[name]
        _check_database_url(value, name, database_name, database_user)
        audit_database_urls[name] = value

    redis_url = os.environ.get("REDIS_URL")
    if not redis_url:
        _fail("REDIS_URL must be explicitly set.")
    _check_redis_url(redis_url, "REDIS_URL")
    return database_url, redis_url, audit_database_urls


async def _verify_database_identity(
    engine,
    label,
    expected_database,
    expected_role,
    *,
    restricted_role=False,
):
    try:
        async with engine.connect() as connection:
            row = (
                await connection.execute(
                    text(
                        """
                        SELECT current_database(),
                               current_user,
                               inet_server_port(),
                               pg_get_userbyid(d.datdba),
                               r.rolsuper,
                               r.rolcreatedb,
                               r.rolcreaterole,
                               r.rolreplication,
                               r.rolbypassrls
                        FROM pg_database AS d
                        JOIN pg_roles AS r ON r.rolname = current_user
                        WHERE d.datname = current_database()
                        """
                    )
                )
            ).one()
    finally:
        await engine.dispose()
    if (
        row[0] != expected_database
        or row[1] != expected_role
        or row[2] != 5432
        or row[3] != expected_role
    ):
        _fail(f"{label} reported an unexpected database, role, owner, or server port.")
    if restricted_role and any(row[4:]):
        _fail(f"{label} must use a non-privileged, database-scoped test role.")


def _verify_redis_connectivity(redis_url):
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
    except (RedisError, OSError, TimeoutError) as exc:
        _fail(f"Redis target verification failed ({type(exc).__name__}).")
    finally:
        client.close()
    if round_trip != value or removed != 1:
        _fail("The isolated Redis guard key round-trip or cleanup failed.")


def pytest_configure(config):
    database_url, redis_url, audit_database_urls = _verify_raw_environment()

    try:
        from app.core.config import settings
        from app.db import DATABASE_URL, _get_or_create_engine
        from app.redis import async_redis, sync_redis
    except (ImportError, ValueError) as exc:
        _fail(f"Application settings could not be verified ({type(exc).__name__}).")

    if settings.APP_ENV.lower() != "test":
        _fail("Effective application APP_ENV is not test.")
    if settings.SCHEDULER_ENABLED or settings.SQUAD_AUTO_SYNC_ENABLED:
        _fail("An application scheduler or automatic sync setting is enabled.")
    os.environ.pop("SCHEDULER_ENABLED", None)
    os.environ.pop("SQUAD_AUTO_SYNC_ENABLED", None)
    _check_database_url(
        DATABASE_URL,
        "app.db.DATABASE_URL",
        _DATABASE_NAME,
        _DATABASE_USER,
    )
    _check_redis_url(settings.REDIS_URL, "settings.REDIS_URL")
    _check_redis_client(sync_redis, "app.redis.sync_redis")
    _check_redis_client(async_redis, "app.redis.async_redis")

    engine = _get_or_create_engine()
    _check_database_url(
        str(engine.url),
        "SQLAlchemy engine",
        _DATABASE_NAME,
        _DATABASE_USER,
    )

    try:
        async def verify_targets():
            await _verify_database_identity(
                engine,
                "DATABASE_URL",
                _DATABASE_NAME,
                _DATABASE_USER,
            )
            for name, (database_name, database_user) in _AUDIT_DATABASES.items():
                audit_url = make_url(audit_database_urls[name])
                if audit_url.drivername == "postgresql":
                    audit_url = audit_url.set(drivername="postgresql+asyncpg")
                audit_engine = create_async_engine(
                    audit_url,
                    pool_pre_ping=True,
                )
                await _verify_database_identity(
                    audit_engine,
                    name,
                    database_name,
                    database_user,
                    restricted_role=True,
                )

        asyncio.run(verify_targets())
    except (SQLAlchemyError, asyncpg.PostgresError, OSError, TimeoutError) as exc:
        _fail(f"PostgreSQL target verification failed ({type(exc).__name__}).")

    _verify_redis_connectivity(redis_url)
