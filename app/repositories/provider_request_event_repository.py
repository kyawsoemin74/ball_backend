from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.provider_request_event import ProviderRequestEvent
from app.services.base.football_client import ProviderRequestAttemptEvent


def _uuid_or_error(value: str) -> str:
    parsed = UUID(str(value))
    return str(parsed)


def _uuid_or_none(value: str | None) -> str | None:
    if value is None:
        return None
    try:
        return str(UUID(str(value)))
    except (TypeError, ValueError, AttributeError):
        return None


def _retry_after_datetime(
    value: str | None,
    *,
    started_at: datetime,
) -> datetime | None:
    if value is None:
        return None
    stripped = str(value).strip()
    if not stripped:
        return None
    try:
        seconds = int(stripped)
        if seconds >= 0:
            return started_at + timedelta(seconds=seconds)
    except (TypeError, ValueError):
        pass
    try:
        parsed = parsedate_to_datetime(stripped)
    except (TypeError, ValueError, OverflowError):
        return None
    if parsed is None:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


class ProviderRequestEventRepository:
    async def persist(
        self,
        db: AsyncSession,
        event: ProviderRequestAttemptEvent,
    ) -> bool:
        attempt_id = _uuid_or_error(event.attempt_id)
        logical_operation_id = _uuid_or_error(event.logical_operation_id)
        retry_of_attempt_id = _uuid_or_none(event.retry_of_attempt_id)
        tracking_status = "NORMAL"
        if retry_of_attempt_id is not None:
            previous = await db.execute(
                select(ProviderRequestEvent.attempt_id).where(
                    ProviderRequestEvent.attempt_id == retry_of_attempt_id
                )
            )
            if previous.scalar_one_or_none() is None:
                retry_of_attempt_id = None
                tracking_status = "DEGRADED"
        statement = pg_insert(ProviderRequestEvent).values(
            attempt_id=attempt_id,
            logical_operation_id=logical_operation_id,
            retry_of_attempt_id=retry_of_attempt_id,
            attempt_number=event.attempt_number,
            provider=event.provider,
            method=event.method,
            endpoint=event.endpoint,
            parameter_fingerprint=event.parameter_fingerprint,
            normalized_parameters=event.normalized_parameters,
            origin_module=event.origin_module,
            origin_function=event.origin_function,
            trigger_type=event.trigger_type,
            scheduler_job=event.scheduler_job,
            correlation_id=_uuid_or_none(event.correlation_id),
            request_id=_uuid_or_none(event.request_id),
            started_at=event.started_at,
            duration_ms=event.duration_ms,
            http_status=event.http_status,
            outcome=event.outcome,
            failure_category=event.failure_category,
            retry_after=_retry_after_datetime(
                event.retry_after,
                started_at=event.started_at,
            ),
            quota_measurement_status="UNKNOWN",
            tracking_status=tracking_status,
        )
        result = await db.execute(
            statement.on_conflict_do_nothing(
                index_elements=[ProviderRequestEvent.attempt_id]
            ).returning(ProviderRequestEvent.attempt_id)
        )
        return result.scalar_one_or_none() is not None

    async def get_by_attempt_id(
        self,
        db: AsyncSession,
        attempt_id: str,
    ) -> ProviderRequestEvent | None:
        result = await db.execute(
            select(ProviderRequestEvent).where(
                ProviderRequestEvent.attempt_id == _uuid_or_error(attempt_id)
            )
        )
        return result.scalar_one_or_none()
