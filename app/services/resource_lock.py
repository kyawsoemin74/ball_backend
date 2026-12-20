import logging
from dataclasses import dataclass
from collections.abc import Awaitable, Callable

from app.db.resource_lock import (
    acquire_blocking_transaction_lock,
    build_resource_identity as _build_resource_identity,
    try_acquire_transaction_lock,
)

logger = logging.getLogger(__name__)


class ResourceLockAcquisitionError(RuntimeError):
    def __init__(self, lock_key: str) -> None:
        super().__init__("Resource lock acquisition failed")
        self.lock_key = lock_key


@dataclass(frozen=True)
class ResourceLockHandle:
    db: object
    lock_key: str



def build_resource_identity(resource_type: str, resource_identity: object) -> str:
    """Build the normalized, namespaced identity used by every sync actor."""
    return _build_resource_identity(resource_type, resource_identity)


def resource_lock_identity(resource_type: str, resource_identity: object) -> str:
    """Backward-compatible alias for canonical resource identity generation."""
    return build_resource_identity(resource_type, resource_identity)


async def acquire_resource_lock(
    db,
    resource_type: str,
    resource_identity: object,
    *,
    blocking: bool = False,
) -> ResourceLockHandle | None:
    """Acquire a transaction-scoped advisory lock, optionally waiting on contention."""
    lock_key = build_resource_identity(resource_type, resource_identity)
    try:
        if not callable(getattr(db, "execute", None)):
            raise TypeError("database session does not provide execute()")
        logger.info("RESOURCE_LOCK_ACQUIRE_ATTEMPT lock_identity=%s", lock_key)
        if blocking:
            await acquire_blocking_transaction_lock(db, lock_key)
            logger.info("RESOURCE_LOCK_ACQUIRED lock_identity=%s", lock_key)
            return ResourceLockHandle(db=db, lock_key=lock_key)

        acquired = await try_acquire_transaction_lock(db, lock_key)
        if not acquired:
            logger.info("RESOURCE_LOCK_CONFLICT lock_identity=%s", lock_key)
            return None
        logger.info("RESOURCE_LOCK_ACQUIRED lock_identity=%s", lock_key)
        return ResourceLockHandle(db=db, lock_key=lock_key)
    except Exception as exc:
        logger.exception("RESOURCE_LOCK_ACQUIRE_FAILED lock_identity=%s", lock_key)
        raise ResourceLockAcquisitionError(lock_key) from exc


async def release_resource_lock(handle: ResourceLockHandle | None) -> None:
    """Log callback-scope exit; the caller's transaction controls actual lock release."""
    if handle is None:
        return
    logger.info("RESOURCE_LOCK_SCOPE_EXIT lock_identity=%s", handle.lock_key)


async def run_with_resource_lock(
    db,
    resource_type: str,
    resource_identity: object,
    operation: Callable[[], Awaitable[object]],
) -> tuple[bool, object | None]:
    """Run an operation while holding one shared resource lock."""
    handle = await acquire_resource_lock(db, resource_type, resource_identity)
    if handle is None:
        return False, None
    try:
        return True, await operation()
    finally:
        await release_resource_lock(handle)
