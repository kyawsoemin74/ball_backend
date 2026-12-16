from datetime import date

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


_DELETE_DAILY_ROWS_SQL = text(
    """
    DELETE FROM provider_usage_daily
    WHERE usage_date = :usage_date
    """
)

_RECOMPUTE_DAILY_ROWS_SQL = text(
    """
    INSERT INTO provider_usage_daily (
        usage_date,
        provider,
        endpoint,
        origin_module,
        trigger_type,
        attempt_count,
        retry_count,
        success_count,
        failure_count,
        http_error_count,
        timeout_count,
        transport_error_count,
        invalid_response_count,
        duration_ms_sum,
        duration_ms_max,
        quota_unknown_attempt_count
    )
    SELECT
        (:usage_date)::date AS usage_date,
        provider,
        endpoint,
        origin_module,
        trigger_type,
        COUNT(*) AS attempt_count,
        COUNT(*) FILTER (WHERE attempt_number > 1) AS retry_count,
        COUNT(*) FILTER (WHERE outcome = 'HTTP_SUCCESS') AS success_count,
        COUNT(*) FILTER (WHERE outcome <> 'HTTP_SUCCESS') AS failure_count,
        COUNT(*) FILTER (WHERE outcome = 'HTTP_ERROR') AS http_error_count,
        COUNT(*) FILTER (WHERE outcome = 'TIMEOUT') AS timeout_count,
        COUNT(*) FILTER (
            WHERE outcome = 'TRANSPORT_ERROR'
        ) AS transport_error_count,
        COUNT(*) FILTER (
            WHERE outcome = 'INVALID_RESPONSE'
        ) AS invalid_response_count,
        COALESCE(SUM(duration_ms), 0) AS duration_ms_sum,
        COALESCE(MAX(duration_ms), 0) AS duration_ms_max,
        COUNT(*) FILTER (
            WHERE quota_measurement_status = 'UNKNOWN'
        ) AS quota_unknown_attempt_count
    FROM provider_request_events
    WHERE (started_at AT TIME ZONE 'UTC')::date = (:usage_date)::date
    GROUP BY provider, endpoint, origin_module, trigger_type
    """
)


class ProviderUsageDailyRepository:
    async def recompute_for_date(
        self,
        db: AsyncSession,
        usage_date: date,
    ) -> int:
        await db.execute(
            _DELETE_DAILY_ROWS_SQL,
            {"usage_date": usage_date},
        )
        result = await db.execute(
            _RECOMPUTE_DAILY_ROWS_SQL,
            {"usage_date": usage_date},
        )
        return result.rowcount if result.rowcount is not None else 0
