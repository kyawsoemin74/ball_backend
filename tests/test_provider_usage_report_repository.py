from datetime import date

from app.repositories.provider_usage_report_repository import (
    ProviderUsageReportRepository,
)


class FakeResult:
    def __init__(self, one=None, all_rows=None, scalar=None):
        self._one = one
        self._all = all_rows or []
        self._scalar = scalar

    def mappings(self):
        return self

    def one(self):
        return self._one

    def all(self):
        return self._all

    def scalar_one(self):
        return self._scalar


class FakeDB:
    def __init__(self):
        self.queries = []

    async def execute(self, statement, params):
        sql = str(statement)
        self.queries.append((sql, params))
        if "COALESCE(SUM(attempt_count)" in sql:
            return FakeResult(
                one={
                    "attempt_count": 3,
                    "success_count": 1,
                    "failure_count": 2,
                    "retry_count": 1,
                    "unknown_quota_attempt_count": 3,
                    "duration_ms_sum": 600,
                    "duration_ms_max": 300,
                }
            )
        if "SELECT COUNT(*) FROM provider_request_events" in sql:
            return FakeResult(scalar=2)
        if "SELECT COUNT(*) FROM (" in sql:
            return FakeResult(scalar=2)
        if "FROM provider_request_events" in sql:
            return FakeResult(all_rows=[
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
                    "quota_status": "VERIFIED",
                    "origin_module": "fixture",
                    "origin_function": "sync_daily_fixtures",
                    "trigger_type": "SCHEDULED",
                    "scheduler_job": "sync_daily_fixtures",
                }
            ])
        return FakeResult(all_rows=[], scalar=0)


def test_summary_repository_uses_daily_table():
    import asyncio

    db = FakeDB()
    repository = ProviderUsageReportRepository()
    result = asyncio.run(
        repository.get_summary(
            db,
            start_date=date(2026, 12, 10),
            end_date=date(2026, 12, 15),
            provider="api-football",
            endpoint=None,
            origin_module=None,
            trigger_type=None,
        )
    )

    assert result["attempt_count"] == 3
    assert "FROM provider_usage_daily" in db.queries[0][0]
    assert "FROM provider_request_events" not in db.queries[0][0]


def test_details_repository_never_selects_sensitive_parameters():
    import asyncio

    db = FakeDB()
    repository = ProviderUsageReportRepository()
    total, rows = asyncio.run(
        repository.get_details(
            db,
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

    assert total == 2
    assert len(rows) == 1
    data_sql = db.queries[-1][0]
    assert "FROM provider_request_events" in data_sql
    assert "normalized_parameters" not in data_sql
    assert "parameter_fingerprint" not in data_sql
