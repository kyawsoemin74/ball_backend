import logging

from app.db import async_session
from app.repositories.provider_request_event_repository import (
    ProviderRequestEventRepository,
)
from app.services.base.football_client import (
    ProviderRequestAttemptEvent,
    configure_default_attempt_observer,
)

logger = logging.getLogger(__name__)


async def persist_provider_request_attempt(
    event: ProviderRequestAttemptEvent,
) -> None:
    try:
        async with async_session() as db:
            repository = ProviderRequestEventRepository()
            await repository.persist(db, event)
            await db.commit()
    except Exception as exc:
        logger.warning(
            "Provider request attempt persistence failed category=%s",
            exc.__class__.__name__,
        )


def configure_provider_request_persistence() -> None:
    configure_default_attempt_observer(persist_provider_request_attempt)
