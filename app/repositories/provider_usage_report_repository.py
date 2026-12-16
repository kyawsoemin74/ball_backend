from datetime import date, datetime, time, timedelta, timezone
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


class ProviderUsageReportRepository:
    async def get_summary(
        self,
        db: AsyncSession,
        *,
        start_date: date,
        end_date: date,
        provider: str | None,
        endpoint: str | None,
        origin_module: str | None,
        trigger_type: str | None,
    ) -> dict[str, Any]:
        clauses = [
            "usage_date >= :start_date",
            "usage_date <= :end_date",
        ]
        params: dict[str, Any] = {
            "start_date": start_date,
            "end_date": end_date,
        }
        if provider:
            clauses.append("provider = :provider")
            params["provider"] = provider
        if endpoint:
            clauses.append("endpoint = :endpoint")
            params["endpoint"] = endpoint
        if origin_module:
            clauses.append("origin_module = :origin_module")
            params["origin_module"] = origin_module
        if trigger_type:
            clauses.append("trigger_type = :trigger_type")
            params["trigger_type"] = trigger_type

        statement = text(
            """
            SELECT
                COALESCE(SUM(attempt_count), 0) AS attempt_count,
                COALESCE(SUM(success_count), 0) AS success_count,
                COALESCE(SUM(failure_count), 0) AS failure_count,
                COALESCE(SUM(retry_count), 0) AS retry_count,
                COALESCE(SUM(quota_unknown_attempt_count), 0)
                    AS unknown_quota_attempt_count,
                COALESCE(SUM(duration_ms_sum), 0) AS duration_ms_sum,
                COALESCE(MAX(duration_ms_max), 0) AS duration_ms_max
            FROM provider_usage_daily
            WHERE """
            + " AND ".join(clauses)
        )
        result = await db.execute(statement, params)
        row = result.mappings().one()
        return dict(row)

    async def get_daily(
        self,
        db: AsyncSession,
        *,
        start_date: date,
        end_date: date,
        provider: str | None,
        endpoint: str | None,
        origin_module: str | None,
        trigger_type: str | None,
    ) -> list[dict[str, Any]]:
        clauses = [
            "usage_date >= :start_date",
            "usage_date <= :end_date",
        ]
        params: dict[str, Any] = {
            "start_date": start_date,
            "end_date": end_date,
        }
        if provider:
            clauses.append("provider = :provider")
            params["provider"] = provider
        if endpoint:
            clauses.append("endpoint = :endpoint")
            params["endpoint"] = endpoint
        if origin_module:
            clauses.append("origin_module = :origin_module")
            params["origin_module"] = origin_module
        if trigger_type:
            clauses.append("trigger_type = :trigger_type")
            params["trigger_type"] = trigger_type

        statement = text(
            """
            SELECT
                usage_date,
                SUM(attempt_count) AS attempt_count,
                SUM(success_count) AS success_count,
                SUM(failure_count) AS failure_count,
                SUM(retry_count) AS retry_count,
                SUM(http_error_count) AS http_error_count,
                SUM(timeout_count) AS timeout_count,
                SUM(transport_error_count) AS transport_error_count,
                SUM(invalid_response_count) AS invalid_response_count
            FROM provider_usage_daily
            WHERE """
            + " AND ".join(clauses)
            + """
            GROUP BY usage_date
            ORDER BY usage_date ASC
            """
        )
        result = await db.execute(statement, params)
        return [dict(row) for row in result.mappings().all()]

    async def get_endpoints(
        self,
        db: AsyncSession,
        *,
        start_date: date,
        end_date: date,
        provider: str | None,
        origin_module: str | None,
        trigger_type: str | None,
        limit: int,
        offset: int,
    ) -> tuple[int, list[dict[str, Any]]]:
        clauses = [
            "usage_date >= :start_date",
            "usage_date <= :end_date",
        ]
        params: dict[str, Any] = {
            "start_date": start_date,
            "end_date": end_date,
            "limit": limit,
            "offset": offset,
        }
        if provider:
            clauses.append("provider = :provider")
            params["provider"] = provider
        if origin_module:
            clauses.append("origin_module = :origin_module")
            params["origin_module"] = origin_module
        if trigger_type:
            clauses.append("trigger_type = :trigger_type")
            params["trigger_type"] = trigger_type

        where = " AND ".join(clauses)
        count_statement = text(
            """
            SELECT COUNT(*) FROM (
                SELECT endpoint
                FROM provider_usage_daily
                WHERE """
            + where
            + """
                GROUP BY endpoint
            ) grouped
            """
        )
        count_result = await db.execute(count_statement, params)
        total = int(count_result.scalar_one())

        data_statement = text(
            """
            SELECT
                endpoint,
                SUM(attempt_count) AS attempt_count,
                SUM(success_count) AS success_count,
                SUM(failure_count) AS failure_count,
                SUM(retry_count) AS retry_count
            FROM provider_usage_daily
            WHERE """
            + where
            + """
            GROUP BY endpoint
            ORDER BY SUM(attempt_count) DESC, endpoint ASC
            LIMIT :limit OFFSET :offset
            """
        )
        data_result = await db.execute(data_statement, params)
        rows = [dict(row) for row in data_result.mappings().all()]
        return total, rows

    async def get_origins(
        self,
        db: AsyncSession,
        *,
        start_date: date,
        end_date: date,
        provider: str | None,
        endpoint: str | None,
        origin_module: str | None,
        origin_function: str | None,
        scheduler_job: str | None,
        trigger_type: str | None,
        limit: int,
        offset: int,
    ) -> tuple[int, list[dict[str, Any]]]:
        start_at = datetime.combine(start_date, time.min, tzinfo=timezone.utc)
        end_at = datetime.combine(
            end_date + timedelta(days=1),
            time.min,
            tzinfo=timezone.utc,
        )
        clauses = [
            "started_at >= :start_at",
            "started_at < :end_at",
        ]
        params: dict[str, Any] = {
            "start_at": start_at,
            "end_at": end_at,
            "limit": limit,
            "offset": offset,
        }
        if provider:
            clauses.append("provider = :provider")
            params["provider"] = provider
        if endpoint:
            clauses.append("endpoint = :endpoint")
            params["endpoint"] = endpoint
        if origin_module:
            clauses.append("origin_module = :origin_module")
            params["origin_module"] = origin_module
        if origin_function:
            clauses.append("origin_function = :origin_function")
            params["origin_function"] = origin_function
        if scheduler_job:
            clauses.append("scheduler_job = :scheduler_job")
            params["scheduler_job"] = scheduler_job
        if trigger_type:
            clauses.append("trigger_type = :trigger_type")
            params["trigger_type"] = trigger_type

        where = " AND ".join(clauses)
        count_statement = text(
            """
            SELECT COUNT(*) FROM (
                SELECT 1
                FROM provider_request_events
                WHERE """
            + where
            + """
                GROUP BY origin_module, origin_function,
                         trigger_type, scheduler_job
            ) grouped
            """
        )
        count_result = await db.execute(count_statement, params)
        total = int(count_result.scalar_one())

        data_statement = text(
            """
            SELECT
                origin_module,
                origin_function,
                trigger_type,
                scheduler_job,
                COUNT(*) AS attempt_count,
                COUNT(*) FILTER (WHERE outcome = 'HTTP_SUCCESS')
                    AS success_count,
                COUNT(*) FILTER (WHERE outcome <> 'HTTP_SUCCESS')
                    AS failure_count,
                COUNT(*) FILTER (WHERE attempt_number > 1)
                    AS retry_count
            FROM provider_request_events
            WHERE """
            + where
            + """
            GROUP BY origin_module, origin_function,
                     trigger_type, scheduler_job
            ORDER BY COUNT(*) DESC, origin_module ASC,
                     origin_function ASC
            LIMIT :limit OFFSET :offset
            """
        )
        data_result = await db.execute(data_statement, params)
        rows = [dict(row) for row in data_result.mappings().all()]
        return total, rows

    async def get_details(
        self,
        db: AsyncSession,
        *,
        start_date: date,
        end_date: date,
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
    ) -> tuple[int, list[dict[str, Any]]]:
        start_at = datetime.combine(start_date, time.min, tzinfo=timezone.utc)
        end_at = datetime.combine(
            end_date + timedelta(days=1),
            time.min,
            tzinfo=timezone.utc,
        )
        clauses = [
            "started_at >= :start_at",
            "started_at < :end_at",
        ]
        params: dict[str, Any] = {
            "start_at": start_at,
            "end_at": end_at,
            "limit": limit,
            "offset": offset,
        }
        if provider:
            clauses.append("provider = :provider")
            params["provider"] = provider
        if endpoint:
            clauses.append("endpoint = :endpoint")
            params["endpoint"] = endpoint
        if origin_module:
            clauses.append("origin_module = :origin_module")
            params["origin_module"] = origin_module
        if origin_function:
            clauses.append("origin_function = :origin_function")
            params["origin_function"] = origin_function
        if scheduler_job:
            clauses.append("scheduler_job = :scheduler_job")
            params["scheduler_job"] = scheduler_job
        if trigger_type:
            clauses.append("trigger_type = :trigger_type")
            params["trigger_type"] = trigger_type
        if outcome:
            clauses.append("outcome = :outcome")
            params["outcome"] = outcome
        if failure_category:
            clauses.append("failure_category = :failure_category")
            params["failure_category"] = failure_category

        where = " AND ".join(clauses)
        count_result = await db.execute(
            text(
                "SELECT COUNT(*) FROM provider_request_events WHERE "
                + where
            ),
            params,
        )
        total = int(count_result.scalar_one())

        data_statement = text(
            """
            SELECT
                attempt_id,
                logical_operation_id,
                retry_of_attempt_id,
                attempt_number,
                provider,
                method,
                endpoint,
                started_at,
                duration_ms,
                http_status,
                outcome,
                failure_category,
                tracking_status,
                quota_measurement_status AS quota_status,
                origin_module,
                origin_function,
                trigger_type,
                scheduler_job
            FROM provider_request_events
            WHERE """
            + where
            + """
            ORDER BY started_at DESC, attempt_id DESC
            LIMIT :limit OFFSET :offset
            """
        )
        data_result = await db.execute(data_statement, params)
        rows = [dict(row) for row in data_result.mappings().all()]
        return total, rows
