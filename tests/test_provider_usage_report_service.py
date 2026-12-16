from datetime import date

import pytest
from pydantic import ValidationError

from app.services.provider_usage_report_service import (
    DateRangeLimitExceededError,
    ProviderUsageReportService,
    ReversedDateRangeError,
)
from app.schemas.provider_usage import ProviderUsageAttemptDetail


class FakeRepository:
    def __init__(self):
        self.calls = []
        self.detail_quota_status = "UNKNOWN"

    async def get_summary(self, db, **kwargs):
        self.calls.append(("summary", kwargs))
        return {
            "attempt_count": 3,
            "success_count": 1,
            "failure_count": 2,
            "retry_count": 1,
            "unknown_quota_attempt_count": 3,
            "duration_ms_sum": 600,
            "duration_ms_max": 300,
        }

    async def get_details(self, db, **kwargs):
        return 1, [
            {
                "attempt_id": "11111111111111111111111111111111",
                "logical_operation_id": "22222222222222222222222222222222",
                "retry_of_attempt_id": None,
                "attempt_number": 1,
                "provider": "api-football",
                "method": "GET",
                "endpoint": "/fixtures",
                "started_at": "2026-12-15T00:00:00Z",
                "duration_ms": 100,
                "http_status": 200,
                "outcome": "HTTP_SUCCESS",
                "failure_category": None,
                "tracking_status": "NORMAL",
                "quota_status": self.detail_quota_status,
                "origin_module": "fixture",
                "origin_function": "sync_daily_fixtures",
                "trigger_type": "SCHEDULED",
                "scheduler_job": "sync_daily_fixtures",
            }
        ]


def test_service_summary_rejects_reversed_range():
    service = ProviderUsageReportService(repository=FakeRepository())

    async def exercise():
        await service.get_summary(
            object(),
            start_date=date(2026, 12, 16),
            end_date=date(2026, 12, 15),
            provider="api-football",
            endpoint="/fixtures",
            origin_module="scheduler",
            trigger_type="SCHEDULED",
        )

    with pytest.raises(ReversedDateRangeError, match="start_date"):
        import asyncio
        asyncio.run(exercise())


@pytest.mark.parametrize(
    ("max_days", "start_date", "end_date"),
    [
        (366, date(2026, 1, 1), date(2027, 1, 2)),
        (31, date(2026, 12, 1), date(2027, 1, 2)),
    ],
)
def test_service_rejects_over_limit_range(max_days, start_date, end_date):
    service = ProviderUsageReportService(repository=FakeRepository())
    with pytest.raises(DateRangeLimitExceededError, match="date range"):
        service.validate_dates(
            start_date,
            end_date,
            max_days=max_days,
        )


def test_service_accepts_exact_range_boundaries():
    service = ProviderUsageReportService(repository=FakeRepository())
    assert service.validate_dates(
        date(2026, 1, 1),
        date(2026, 12, 31),
        max_days=366,
    ) == (date(2026, 1, 1), date(2026, 12, 31))
    assert service.validate_dates(
        date(2026, 12, 1),
        date(2026, 12, 31),
        max_days=31,
    ) == (date(2026, 12, 1), date(2026, 12, 31))


def test_service_summary_preserves_unknown_quota_and_counts():
    import asyncio

    repository = FakeRepository()
    service = ProviderUsageReportService(repository=repository)

    result = asyncio.run(
        service.get_summary(
            object(),
            start_date=date(2026, 12, 10),
            end_date=date(2026, 12, 15),
            provider="api-football",
            endpoint=None,
            origin_module=None,
            trigger_type=None,
        )
    )

    assert result.attempt_count == 3
    assert result.success_count == 1
    assert result.failure_count == 2
    assert result.retry_count == 1
    assert result.quota_status == "UNKNOWN"
    assert result.provider == "api-football"


def test_service_rejects_invalid_provider_and_outcome():
    service = ProviderUsageReportService(repository=FakeRepository())
    with pytest.raises(ValueError, match="provider"):
        service.validate_provider("other")
    with pytest.raises(ValueError, match="outcome"):
        service.validate_outcome("NOT_AN_OUTCOME")


@pytest.mark.parametrize("quota_status", ["UNKNOWN", "VERIFIED"])
def test_service_maps_persisted_detail_quota_status(quota_status):
    import asyncio

    repository = FakeRepository()
    repository.detail_quota_status = quota_status
    service = ProviderUsageReportService(repository=repository)

    result = asyncio.run(
        service.get_details(
            object(),
            start_date=date(2026, 12, 10),
            end_date=date(2026, 12, 15),
            provider="api-football",
            endpoint="/fixtures",
            origin_module=None,
            origin_function=None,
            scheduler_job=None,
            trigger_type=None,
            outcome=None,
            failure_category=None,
            limit=50,
            offset=0,
        )
    )

    assert result.items[0].quota_status == quota_status


@pytest.mark.parametrize("quota_status", ["UNKNOWN", "VERIFIED"])
def test_detail_schema_accepts_persisted_quota_status(quota_status):
    detail = ProviderUsageAttemptDetail(
        attempt_id="11111111111111111111111111111111",
        logical_operation_id="22222222222222222222222222222222",
        retry_of_attempt_id=None,
        attempt_number=1,
        provider="api-football",
        method="GET",
        endpoint="/fixtures",
        started_at="2026-12-15T00:00:00Z",
        duration_ms=100,
        http_status=200,
        outcome="HTTP_SUCCESS",
        failure_category=None,
        tracking_status="NORMAL",
        quota_status=quota_status,
        origin_module="fixture",
        origin_function="sync_daily_fixtures",
        trigger_type="SCHEDULED",
        scheduler_job="sync_daily_fixtures",
    )
    assert detail.quota_status == quota_status


def test_detail_schema_rejects_unapproved_quota_status():
    with pytest.raises(ValidationError):
        ProviderUsageAttemptDetail(
            attempt_id="11111111111111111111111111111111",
            logical_operation_id="22222222222222222222222222222222",
            retry_of_attempt_id=None,
            attempt_number=1,
            provider="api-football",
            method="GET",
            endpoint="/fixtures",
            started_at="2026-12-15T00:00:00Z",
            duration_ms=100,
            http_status=200,
            outcome="HTTP_SUCCESS",
            failure_category=None,
            tracking_status="NORMAL",
            quota_status="ESTIMATED",
            origin_module="fixture",
            origin_function="sync_daily_fixtures",
            trigger_type="SCHEDULED",
            scheduler_job="sync_daily_fixtures",
        )
