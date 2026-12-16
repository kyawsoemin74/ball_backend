import os
from datetime import date, datetime, time, timedelta, timezone
from urllib.parse import urlparse
from uuid import uuid4

import pytest
from sqlalchemy import delete, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.models.provider_request_event import ProviderRequestEvent
from app.models.provider_usage_daily import ProviderUsageDaily
from app.repositories.provider_usage_report_repository import (
    ProviderUsageReportRepository,
)
from app.repositories.provider_usage_daily_repository import (
    ProviderUsageDailyRepository,
)


TEST_DATABASE_URL = os.getenv("TRANSFER_AUDIT_TEST_DATABASE_URL")


def isolated_engine():
    if not TEST_DATABASE_URL:
        raise RuntimeError("TRANSFER_AUDIT_TEST_DATABASE_URL is not configured")
    url = TEST_DATABASE_URL
    if url.startswith("postgresql://"):
        url = url.replace("postgresql://", "postgresql+asyncpg://", 1)
    parsed = urlparse(url)
    if parsed.path.rsplit("/", 1)[-1] != "fover_transfer_audit_test":
        raise RuntimeError("Admin usage test must use fover_transfer_audit_test")
    return create_async_engine(url)


@pytest.mark.asyncio
async def test_admin_usage_reporting_read_queries():
    if not TEST_DATABASE_URL:
        pytest.skip("TRANSFER_AUDIT_TEST_DATABASE_URL is not configured")

    engine = isolated_engine()
    usage_date = date(2097, 1, 2)
    attempt_ids = [uuid4().hex, uuid4().hex]
    logical_ids = [uuid4().hex, uuid4().hex]

    try:
        async with engine.begin() as connection:
            db = AsyncSession(bind=connection, expire_on_commit=False)
            try:
                identity = await db.scalar(text("SELECT current_database()"))
                assert identity == "fover_transfer_audit_test"

                await db.execute(
                    insert(ProviderRequestEvent).values(
                        attempt_id=attempt_ids[0],
                        logical_operation_id=logical_ids[0],
                        retry_of_attempt_id=None,
                        attempt_number=1,
                        provider="api-football",
                        method="GET",
                        endpoint="/fixtures",
                        parameter_fingerprint="a" * 64,
                        normalized_parameters={"fixture": 209701},
                        origin_module="fixture",
                        origin_function="sync_daily_fixtures",
                        trigger_type="SCHEDULED",
                        scheduler_job="sync_daily_fixtures",
                        started_at=datetime(
                            2097,
                            1,
                            2,
                            12,
                            0,
                            tzinfo=timezone.utc,
                        ),
                        duration_ms=100,
                        http_status=200,
                        outcome="HTTP_SUCCESS",
                        failure_category=None,
                        retry_after=None,
                        quota_measurement_status="UNKNOWN",
                        tracking_status="NORMAL",
                    )
                )
                await db.execute(
                    insert(ProviderRequestEvent).values(
                        attempt_id=attempt_ids[1],
                        logical_operation_id=logical_ids[0],
                        retry_of_attempt_id=attempt_ids[0],
                        attempt_number=2,
                        provider="api-football",
                        method="GET",
                        endpoint="/fixtures",
                        parameter_fingerprint="b" * 64,
                        normalized_parameters={"fixture": 209701},
                        origin_module="fixture",
                        origin_function="sync_daily_fixtures",
                        trigger_type="SCHEDULED",
                        scheduler_job="sync_daily_fixtures",
                        started_at=datetime(
                            2097,
                            1,
                            2,
                            12,
                            1,
                            tzinfo=timezone.utc,
                        ),
                        duration_ms=200,
                        http_status=None,
                        outcome="TIMEOUT",
                        failure_category="timeout",
                        retry_after=None,
                        quota_measurement_status="UNKNOWN",
                        tracking_status="NORMAL",
                    )
                )

                daily_repository = ProviderUsageDailyRepository()
                await daily_repository.recompute_for_date(db, usage_date)
                await daily_repository.recompute_for_date(db, usage_date)

                report_repository = ProviderUsageReportRepository()
                summary = await report_repository.get_summary(
                    db,
                    start_date=usage_date,
                    end_date=usage_date,
                    provider="api-football",
                    endpoint="/fixtures",
                    origin_module="fixture",
                    trigger_type="SCHEDULED",
                )
                assert int(summary["attempt_count"]) == 2
                assert int(summary["success_count"]) == 1
                assert int(summary["failure_count"]) == 1
                assert int(summary["retry_count"]) == 1

                daily = await report_repository.get_daily(
                    db,
                    start_date=usage_date,
                    end_date=usage_date,
                    provider="api-football",
                    endpoint="/fixtures",
                    origin_module="fixture",
                    trigger_type="SCHEDULED",
                )
                assert len(daily) == 1
                assert int(daily[0]["attempt_count"]) == 2

                endpoints = await report_repository.get_endpoints(
                    db,
                    start_date=usage_date,
                    end_date=usage_date,
                    provider="api-football",
                    origin_module="fixture",
                    trigger_type="SCHEDULED",
                    limit=50,
                    offset=0,
                )
                assert endpoints[0] == 1
                assert endpoints[1][0]["endpoint"] == "/fixtures"
                assert int(endpoints[1][0]["attempt_count"]) == 2

                origins = await report_repository.get_origins(
                    db,
                    start_date=usage_date,
                    end_date=usage_date,
                    provider="api-football",
                    endpoint="/fixtures",
                    origin_module="fixture",
                    origin_function="sync_daily_fixtures",
                    scheduler_job="sync_daily_fixtures",
                    trigger_type="SCHEDULED",
                    limit=50,
                    offset=0,
                )
                assert origins[0] == 1
                assert int(origins[1][0]["attempt_count"]) == 2

                details = await report_repository.get_details(
                    db,
                    start_date=usage_date,
                    end_date=usage_date,
                    provider="api-football",
                    endpoint="/fixtures",
                    origin_module="fixture",
                    origin_function="sync_daily_fixtures",
                    scheduler_job="sync_daily_fixtures",
                    trigger_type="SCHEDULED",
                    outcome=None,
                    failure_category=None,
                    limit=50,
                    offset=0,
                )
                assert details[0] == 2
                assert len(details[1]) == 2
                assert all(
                    "normalized_parameters" not in row
                    and "parameter_fingerprint" not in row
                    for row in details[1]
                )
            finally:
                await db.execute(
                    delete(ProviderRequestEvent).where(
                        ProviderRequestEvent.attempt_id.in_(attempt_ids)
                    )
                )
                await db.execute(
                    delete(ProviderUsageDaily).where(
                        ProviderUsageDaily.usage_date == usage_date
                    )
                )
                await db.commit()
                await db.close()
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_admin_usage_detail_preserves_verified_quota_status():
    if not TEST_DATABASE_URL:
        pytest.skip("TRANSFER_AUDIT_TEST_DATABASE_URL is not configured")

    engine = isolated_engine()
    attempt_id = uuid4().hex
    try:
        async with engine.begin() as connection:
            db = AsyncSession(bind=connection, expire_on_commit=False)
            try:
                identity = await db.scalar(text("SELECT current_database()"))
                assert identity == "fover_transfer_audit_test"

                await db.execute(
                    insert(ProviderRequestEvent).values(
                        attempt_id=attempt_id,
                        logical_operation_id=uuid4().hex,
                        retry_of_attempt_id=None,
                        attempt_number=1,
                        provider="api-football",
                        method="GET",
                        endpoint="/verified-quota-test",
                        parameter_fingerprint="c" * 64,
                        normalized_parameters={"fixture": 209702},
                        origin_module="fixture",
                        origin_function="sync_daily_fixtures",
                        trigger_type="SCHEDULED",
                        scheduler_job="sync_daily_fixtures",
                        started_at=datetime(
                            2097,
                            1,
                            3,
                            12,
                            0,
                            tzinfo=timezone.utc,
                        ),
                        duration_ms=100,
                        http_status=200,
                        outcome="HTTP_SUCCESS",
                        failure_category=None,
                        retry_after=None,
                        quota_measurement_status="VERIFIED",
                        tracking_status="NORMAL",
                    )
                )

                repository = ProviderUsageReportRepository()
                _, rows = await repository.get_details(
                    db,
                    start_date=date(2097, 1, 3),
                    end_date=date(2097, 1, 3),
                    provider="api-football",
                    endpoint="/verified-quota-test",
                    origin_module=None,
                    origin_function=None,
                    scheduler_job=None,
                    trigger_type=None,
                    outcome=None,
                    failure_category=None,
                    limit=50,
                    offset=0,
                )
                assert len(rows) == 1
                assert rows[0]["quota_status"] == "VERIFIED"
            finally:
                await db.execute(
                    delete(ProviderRequestEvent).where(
                        ProviderRequestEvent.attempt_id == attempt_id
                    )
                )
                await db.commit()
                await db.close()
    finally:
        await engine.dispose()
