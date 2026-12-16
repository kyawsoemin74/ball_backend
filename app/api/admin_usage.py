from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import get_current_active_admin
from app.db import get_db
from app.schemas.provider_usage import (
    ProviderUsageDailyResponse,
    ProviderUsageDetailsResponse,
    ProviderUsageEndpointResponse,
    ProviderUsageOriginResponse,
    ProviderUsageSummaryResponse,
)
from app.services.provider_usage_report_service import (
    DateRangeLimitExceededError,
    ProviderUsageReportService,
    ReversedDateRangeError,
)


router = APIRouter()
service = ProviderUsageReportService()

ProviderName = Literal["api-football"]
UsageTriggerType = Literal[
    "SCHEDULED",
    "MANUAL",
    "USER_TRIGGERED",
    "RECOVERY",
    "RETRY",
    "OTHER",
]
UsageOutcome = Literal[
    "HTTP_SUCCESS",
    "HTTP_ERROR",
    "TIMEOUT",
    "TRANSPORT_ERROR",
    "INVALID_RESPONSE",
]


def _invalid_range(exc: ValueError) -> HTTPException:
    if isinstance(exc, DateRangeLimitExceededError):
        return HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        )
    if isinstance(exc, ReversedDateRangeError):
        return HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        )
    return HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail=str(exc),
    )


@router.get("/summary", response_model=ProviderUsageSummaryResponse)
async def get_usage_summary(
    start_date: date | None = Query(default=None),
    end_date: date | None = Query(default=None),
    provider: ProviderName | None = Query(default=None),
    endpoint: str | None = Query(default=None, max_length=120),
    origin_module: str | None = Query(default=None, max_length=100),
    trigger_type: UsageTriggerType | None = Query(default=None),
    db: AsyncSession = Depends(get_db),
    _admin=Depends(get_current_active_admin),
) -> ProviderUsageSummaryResponse:
    try:
        return await service.get_summary(
            db,
            start_date=start_date,
            end_date=end_date,
            provider=provider,
            endpoint=endpoint,
            origin_module=origin_module,
            trigger_type=trigger_type,
        )
    except ValueError as exc:
        raise _invalid_range(exc) from exc


@router.get("/daily", response_model=ProviderUsageDailyResponse)
async def get_usage_daily(
    start_date: date | None = Query(default=None),
    end_date: date | None = Query(default=None),
    provider: ProviderName | None = Query(default=None),
    endpoint: str | None = Query(default=None, max_length=120),
    origin_module: str | None = Query(default=None, max_length=100),
    trigger_type: UsageTriggerType | None = Query(default=None),
    db: AsyncSession = Depends(get_db),
    _admin=Depends(get_current_active_admin),
) -> ProviderUsageDailyResponse:
    try:
        return await service.get_daily(
            db,
            start_date=start_date,
            end_date=end_date,
            provider=provider,
            endpoint=endpoint,
            origin_module=origin_module,
            trigger_type=trigger_type,
        )
    except ValueError as exc:
        raise _invalid_range(exc) from exc


@router.get("/endpoints", response_model=ProviderUsageEndpointResponse)
async def get_usage_endpoints(
    start_date: date | None = Query(default=None),
    end_date: date | None = Query(default=None),
    provider: ProviderName | None = Query(default=None),
    origin_module: str | None = Query(default=None, max_length=100),
    trigger_type: UsageTriggerType | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: AsyncSession = Depends(get_db),
    _admin=Depends(get_current_active_admin),
) -> ProviderUsageEndpointResponse:
    try:
        return await service.get_endpoints(
            db,
            start_date=start_date,
            end_date=end_date,
            provider=provider,
            origin_module=origin_module,
            trigger_type=trigger_type,
            limit=limit,
            offset=offset,
        )
    except ValueError as exc:
        raise _invalid_range(exc) from exc


@router.get("/origins", response_model=ProviderUsageOriginResponse)
async def get_usage_origins(
    start_date: date | None = Query(default=None),
    end_date: date | None = Query(default=None),
    provider: ProviderName | None = Query(default=None),
    endpoint: str | None = Query(default=None, max_length=120),
    origin_module: str | None = Query(default=None, max_length=100),
    origin_function: str | None = Query(default=None, max_length=120),
    scheduler_job: str | None = Query(default=None, max_length=100),
    trigger_type: UsageTriggerType | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: AsyncSession = Depends(get_db),
    _admin=Depends(get_current_active_admin),
) -> ProviderUsageOriginResponse:
    try:
        return await service.get_origins(
            db,
            start_date=start_date,
            end_date=end_date,
            provider=provider,
            endpoint=endpoint,
            origin_module=origin_module,
            origin_function=origin_function,
            scheduler_job=scheduler_job,
            trigger_type=trigger_type,
            limit=limit,
            offset=offset,
        )
    except ValueError as exc:
        raise _invalid_range(exc) from exc


@router.get("/details", response_model=ProviderUsageDetailsResponse)
async def get_usage_details(
    start_date: date | None = Query(default=None),
    end_date: date | None = Query(default=None),
    provider: ProviderName | None = Query(default=None),
    endpoint: str | None = Query(default=None, max_length=120),
    origin_module: str | None = Query(default=None, max_length=100),
    origin_function: str | None = Query(default=None, max_length=120),
    scheduler_job: str | None = Query(default=None, max_length=100),
    trigger_type: UsageTriggerType | None = Query(default=None),
    outcome: UsageOutcome | None = Query(default=None),
    failure_category: str | None = Query(default=None, max_length=50),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: AsyncSession = Depends(get_db),
    _admin=Depends(get_current_active_admin),
) -> ProviderUsageDetailsResponse:
    try:
        return await service.get_details(
            db,
            start_date=start_date,
            end_date=end_date,
            provider=provider,
            endpoint=endpoint,
            origin_module=origin_module,
            origin_function=origin_function,
            scheduler_job=scheduler_job,
            trigger_type=trigger_type,
            outcome=outcome,
            failure_category=failure_category,
            limit=limit,
            offset=offset,
        )
    except ValueError as exc:
        raise _invalid_range(exc) from exc
