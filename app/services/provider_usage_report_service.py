from datetime import date, datetime, timedelta, timezone

from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories.provider_usage_report_repository import (
    ProviderUsageReportRepository,
)
from app.schemas.provider_usage import (
    ProviderUsageAttemptDetail,
    ProviderUsageDailyItem,
    ProviderUsageDailyResponse,
    ProviderUsageDetailsResponse,
    ProviderUsageEndpointItem,
    ProviderUsageEndpointResponse,
    ProviderUsageOriginItem,
    ProviderUsageOriginResponse,
    ProviderUsageSummaryResponse,
)


OUTCOMES = {
    "HTTP_SUCCESS",
    "HTTP_ERROR",
    "TIMEOUT",
    "TRANSPORT_ERROR",
    "INVALID_RESPONSE",
}
TRIGGER_TYPES = {
    "SCHEDULED",
    "MANUAL",
    "USER_TRIGGERED",
    "RECOVERY",
    "RETRY",
    "OTHER",
}
PROVIDERS = {"api-football"}


class ReversedDateRangeError(ValueError):
    pass


class DateRangeLimitExceededError(ValueError):
    pass


class ProviderUsageReportService:
    def __init__(
        self,
        repository: ProviderUsageReportRepository | None = None,
    ) -> None:
        self.repository = repository or ProviderUsageReportRepository()

    @staticmethod
    def default_dates() -> tuple[date, date]:
        today = datetime.now(timezone.utc).date()
        return today - timedelta(days=7), today - timedelta(days=1)

    def validate_dates(
        self,
        start_date: date | None,
        end_date: date | None,
        *,
        max_days: int,
    ) -> tuple[date, date]:
        default_start, default_end = self.default_dates()
        start = start_date or default_start
        end = end_date or default_end
        if start > end:
            raise ReversedDateRangeError(
                "start_date must be on or before end_date"
            )
        if (end - start).days + 1 > max_days:
            raise DateRangeLimitExceededError(
                f"date range cannot exceed {max_days} days"
            )
        return start, end

    @staticmethod
    def validate_trigger(trigger_type: str | None) -> None:
        if trigger_type is not None and trigger_type not in TRIGGER_TYPES:
            raise ValueError("invalid trigger_type")

    @staticmethod
    def validate_outcome(outcome: str | None) -> None:
        if outcome is not None and outcome not in OUTCOMES:
            raise ValueError("invalid outcome")

    @staticmethod
    def validate_provider(provider: str | None) -> None:
        if provider is not None and provider not in PROVIDERS:
            raise ValueError("invalid provider")

    @staticmethod
    def validate_string(value: str | None, *, name: str, max_length: int) -> None:
        if value is not None:
            if not value or len(value) > max_length:
                raise ValueError(f"{name} is invalid")
            if name == "endpoint" and (
                not value.startswith("/")
                or "?" in value
                or "#" in value
            ):
                raise ValueError("endpoint is invalid")

    async def get_summary(
        self,
        db: AsyncSession,
        *,
        start_date: date | None,
        end_date: date | None,
        provider: str | None,
        endpoint: str | None,
        origin_module: str | None,
        trigger_type: str | None,
    ) -> ProviderUsageSummaryResponse:
        start, end = self.validate_dates(
            start_date,
            end_date,
            max_days=366,
        )
        self.validate_trigger(trigger_type)
        self.validate_provider(provider)
        self.validate_string(endpoint, name="endpoint", max_length=120)
        self.validate_string(origin_module, name="origin_module", max_length=100)
        row = await self.repository.get_summary(
            db,
            start_date=start,
            end_date=end,
            provider=provider,
            endpoint=endpoint,
            origin_module=origin_module,
            trigger_type=trigger_type,
        )
        return ProviderUsageSummaryResponse(
            start_date=start,
            end_date=end,
            provider=provider,
            attempt_count=int(row["attempt_count"]),
            success_count=int(row["success_count"]),
            failure_count=int(row["failure_count"]),
            retry_count=int(row["retry_count"]),
            unknown_quota_attempt_count=int(
                row["unknown_quota_attempt_count"]
            ),
            quota_status="UNKNOWN",
            duration_ms_sum=int(row["duration_ms_sum"]),
            duration_ms_max=int(row["duration_ms_max"]),
        )

    async def get_daily(
        self,
        db: AsyncSession,
        *,
        start_date: date | None,
        end_date: date | None,
        provider: str | None,
        endpoint: str | None,
        origin_module: str | None,
        trigger_type: str | None,
    ) -> ProviderUsageDailyResponse:
        start, end = self.validate_dates(
            start_date,
            end_date,
            max_days=366,
        )
        self.validate_trigger(trigger_type)
        self.validate_provider(provider)
        self.validate_string(endpoint, name="endpoint", max_length=120)
        self.validate_string(origin_module, name="origin_module", max_length=100)
        rows = await self.repository.get_daily(
            db,
            start_date=start,
            end_date=end,
            provider=provider,
            endpoint=endpoint,
            origin_module=origin_module,
            trigger_type=trigger_type,
        )
        items = [
            ProviderUsageDailyItem(
                usage_date=row["usage_date"],
                attempt_count=int(row["attempt_count"]),
                success_count=int(row["success_count"]),
                failure_count=int(row["failure_count"]),
                retry_count=int(row["retry_count"]),
                http_error_count=int(row["http_error_count"]),
                timeout_count=int(row["timeout_count"]),
                transport_error_count=int(row["transport_error_count"]),
                invalid_response_count=int(row["invalid_response_count"]),
            )
            for row in rows
        ]
        return ProviderUsageDailyResponse(
            start_date=start,
            end_date=end,
            items=items,
        )

    async def get_endpoints(
        self,
        db: AsyncSession,
        *,
        start_date: date | None,
        end_date: date | None,
        provider: str | None,
        origin_module: str | None,
        trigger_type: str | None,
        limit: int,
        offset: int,
    ) -> ProviderUsageEndpointResponse:
        start, end = self.validate_dates(
            start_date,
            end_date,
            max_days=366,
        )
        self.validate_trigger(trigger_type)
        self.validate_provider(provider)
        self.validate_string(origin_module, name="origin_module", max_length=100)
        total, rows = await self.repository.get_endpoints(
            db,
            start_date=start,
            end_date=end,
            provider=provider,
            origin_module=origin_module,
            trigger_type=trigger_type,
            limit=limit,
            offset=offset,
        )
        items = [
            ProviderUsageEndpointItem(
                endpoint=row["endpoint"],
                attempt_count=int(row["attempt_count"]),
                success_count=int(row["success_count"]),
                failure_count=int(row["failure_count"]),
                retry_count=int(row["retry_count"]),
            )
            for row in rows
        ]
        return ProviderUsageEndpointResponse(
            start_date=start,
            end_date=end,
            total=total,
            limit=limit,
            offset=offset,
            items=items,
        )

    async def get_origins(
        self,
        db: AsyncSession,
        *,
        start_date: date | None,
        end_date: date | None,
        provider: str | None,
        endpoint: str | None,
        origin_module: str | None,
        origin_function: str | None,
        scheduler_job: str | None,
        trigger_type: str | None,
        limit: int,
        offset: int,
    ) -> ProviderUsageOriginResponse:
        start, end = self.validate_dates(
            start_date,
            end_date,
            max_days=31,
        )
        self.validate_trigger(trigger_type)
        self.validate_provider(provider)
        self.validate_string(endpoint, name="endpoint", max_length=120)
        self.validate_string(origin_module, name="origin_module", max_length=100)
        self.validate_string(
            origin_function,
            name="origin_function",
            max_length=120,
        )
        self.validate_string(
            scheduler_job,
            name="scheduler_job",
            max_length=100,
        )
        total, rows = await self.repository.get_origins(
            db,
            start_date=start,
            end_date=end,
            provider=provider,
            endpoint=endpoint,
            origin_module=origin_module,
            origin_function=origin_function,
            scheduler_job=scheduler_job,
            trigger_type=trigger_type,
            limit=limit,
            offset=offset,
        )
        items = [
            ProviderUsageOriginItem(
                origin_module=row["origin_module"],
                origin_function=row["origin_function"],
                trigger_type=row["trigger_type"],
                scheduler_job=row["scheduler_job"],
                attempt_count=int(row["attempt_count"]),
                success_count=int(row["success_count"]),
                failure_count=int(row["failure_count"]),
                retry_count=int(row["retry_count"]),
            )
            for row in rows
        ]
        return ProviderUsageOriginResponse(
            start_date=start,
            end_date=end,
            total=total,
            limit=limit,
            offset=offset,
            items=items,
        )

    async def get_details(
        self,
        db: AsyncSession,
        *,
        start_date: date | None,
        end_date: date | None,
        provider: str | None,
        endpoint: str | None,
        origin_module: str | None,
        origin_function: str | None,
        scheduler_job: str | None,
        trigger_type: str | None,
        outcome: str | None,
        failure_category: str | None,
        limit: int,
        offset: int,
    ) -> ProviderUsageDetailsResponse:
        start, end = self.validate_dates(
            start_date,
            end_date,
            max_days=31,
        )
        self.validate_trigger(trigger_type)
        self.validate_provider(provider)
        self.validate_outcome(outcome)
        self.validate_string(endpoint, name="endpoint", max_length=120)
        self.validate_string(origin_module, name="origin_module", max_length=100)
        self.validate_string(
            origin_function,
            name="origin_function",
            max_length=120,
        )
        self.validate_string(
            scheduler_job,
            name="scheduler_job",
            max_length=100,
        )
        self.validate_string(
            failure_category,
            name="failure_category",
            max_length=50,
        )
        total, rows = await self.repository.get_details(
            db,
            start_date=start,
            end_date=end,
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
        items = [
            ProviderUsageAttemptDetail(
                attempt_id=row["attempt_id"],
                logical_operation_id=row["logical_operation_id"],
                retry_of_attempt_id=row["retry_of_attempt_id"],
                attempt_number=int(row["attempt_number"]),
                provider=row["provider"],
                method=row["method"],
                endpoint=row["endpoint"],
                started_at=row["started_at"],
                duration_ms=row["duration_ms"],
                http_status=row["http_status"],
                outcome=row["outcome"],
                failure_category=row["failure_category"],
                tracking_status=row["tracking_status"],
                quota_status=row["quota_status"],
                origin_module=row["origin_module"],
                origin_function=row["origin_function"],
                trigger_type=row["trigger_type"],
                scheduler_job=row["scheduler_job"],
            )
            for row in rows
        ]
        return ProviderUsageDetailsResponse(
            start_date=start,
            end_date=end,
            total=total,
            limit=limit,
            offset=offset,
            items=items,
        )
