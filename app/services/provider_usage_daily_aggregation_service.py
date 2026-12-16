from __future__ import annotations

import logging
from datetime import date, datetime, timedelta, timezone
from typing import Iterable

from app.db import async_session
from app.repositories.provider_usage_daily_repository import (
    ProviderUsageDailyRepository,
)
from app.services.resource_lock import run_with_resource_lock


logger = logging.getLogger(__name__)

RECENT_AGGREGATION_LOOKBACK_DAYS = 7


def _normalize_date(value: date | datetime | str) -> date:
    if isinstance(value, datetime):
        if value.tzinfo is not None:
            value = value.astimezone(timezone.utc)
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        return date.fromisoformat(value.strip())
    raise TypeError("usage date must be date, datetime, or ISO date string")


def _iter_dates(from_date: date, to_date: date) -> Iterable[date]:
    current = from_date
    while current <= to_date:
        yield current
        current += timedelta(days=1)


class ProviderUsageDailyAggregationService:
    def __init__(
        self,
        repository: ProviderUsageDailyRepository | None = None,
    ) -> None:
        self.repository = repository or ProviderUsageDailyRepository()

    async def aggregate_date(
        self,
        db,
        usage_date: date | datetime | str,
    ) -> dict:
        normalized_date = _normalize_date(usage_date)
        lock_identity = normalized_date.isoformat()

        async def recompute() -> dict:
            updated = await self.repository.recompute_for_date(
                db,
                normalized_date,
            )
            await db.commit()
            return {
                "usage_date": normalized_date.isoformat(),
                "updated": updated,
                "success": True,
                "lock_skipped": False,
            }

        try:
            locked, result = await run_with_resource_lock(
                db,
                "usage_daily",
                lock_identity,
                recompute,
            )
        except Exception:
            await db.rollback()
            logger.exception(
                "DAILY_USAGE_AGGREGATION_FAILED usage_date=%s",
                normalized_date.isoformat(),
            )
            raise

        if not locked:
            return {
                "usage_date": normalized_date.isoformat(),
                "updated": 0,
                "success": True,
                "lock_skipped": True,
            }
        logger.info(
            "DAILY_USAGE_AGGREGATION_COMPLETE usage_date=%s updated=%s",
            result["usage_date"],
            result["updated"],
        )
        return result

    async def aggregate_range(
        self,
        from_date: date | datetime | str,
        to_date: date | datetime | str,
    ) -> dict:
        normalized_from = _normalize_date(from_date)
        normalized_to = _normalize_date(to_date)
        if normalized_from > normalized_to:
            raise ValueError("from_date must be on or before to_date")

        dates = []
        updated = 0
        lock_skipped = False
        for usage_date in _iter_dates(normalized_from, normalized_to):
            async with async_session() as db:
                result = await self.aggregate_date(db, usage_date)
            dates.append(result)
            updated += int(result["updated"])
            lock_skipped = lock_skipped or bool(result["lock_skipped"])

        return {
            "from_date": normalized_from.isoformat(),
            "to_date": normalized_to.isoformat(),
            "dates": dates,
            "updated": updated,
            "success": True,
            "lock_skipped": lock_skipped,
        }


async def aggregate_provider_usage_daily_for_date(
    usage_date: date | datetime | str,
) -> dict:
    async with async_session() as db:
        service = ProviderUsageDailyAggregationService()
        return await service.aggregate_date(db, usage_date)


async def aggregate_provider_usage_daily_range(
    from_date: date | datetime | str,
    to_date: date | datetime | str,
) -> dict:
    service = ProviderUsageDailyAggregationService()
    return await service.aggregate_range(from_date, to_date)


async def recover_recent_provider_usage_daily() -> dict:
    current_date = datetime.now(timezone.utc).date()
    from_date = current_date - timedelta(
        days=RECENT_AGGREGATION_LOOKBACK_DAYS
    )
    return await aggregate_provider_usage_daily_range(
        from_date,
        current_date,
    )
