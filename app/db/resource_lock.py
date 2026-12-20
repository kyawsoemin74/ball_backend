from sqlalchemy import text


_RESOURCE_PREFIX = "fover:sync"
_ADVISORY_LOCK_SQL = (
    "SELECT pg_try_advisory_xact_lock(hashtextextended(:lock_identity, 0))"
)
_BLOCKING_ADVISORY_LOCK_SQL = (
    "SELECT pg_advisory_xact_lock(hashtextextended(:lock_identity, 0))"
)


def build_resource_identity(resource_type: str, resource_identity: object) -> str:
    normalized_type = str(resource_type).strip().casefold()
    normalized_identity = str(resource_identity).strip().casefold()
    if not normalized_type or not normalized_identity:
        raise ValueError("resource type and identity are required")
    return f"{_RESOURCE_PREFIX}:{normalized_type}:{normalized_identity}"


async def try_acquire_transaction_lock(db, lock_identity: str) -> bool:
    result = await db.execute(
        text(_ADVISORY_LOCK_SQL),
        {"lock_identity": lock_identity},
    )
    acquired = result.scalar_one()
    if not isinstance(acquired, bool):
        raise TypeError("advisory lock query returned a non-boolean result")
    return acquired


async def acquire_blocking_transaction_lock(db, lock_identity: str) -> None:
    await db.execute(
        text(_BLOCKING_ADVISORY_LOCK_SQL),
        {"lock_identity": lock_identity},
    )
