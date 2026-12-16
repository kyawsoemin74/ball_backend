from types import SimpleNamespace

from fastapi import HTTPException
import pytest
from fastapi.testclient import TestClient

from app.core.security import get_current_active_admin
from app.db import get_db
from app.main import app
import app.api.admin_usage as admin_usage


client = TestClient(app)


async def override_admin():
    return SimpleNamespace(
        id=7,
        username="admin",
        role="admin",
        is_active=True,
    )


async def override_db():
    yield object()


def test_admin_usage_summary_requires_admin(monkeypatch):
    async def fake_summary(*args, **kwargs):
        from app.schemas.provider_usage import ProviderUsageSummaryResponse

        return ProviderUsageSummaryResponse(
            start_date="2026-12-10",
            end_date="2026-12-15",
            provider="api-football",
            attempt_count=3,
            success_count=1,
            failure_count=2,
            retry_count=1,
            unknown_quota_attempt_count=3,
            quota_status="UNKNOWN",
            duration_ms_sum=600,
            duration_ms_max=300,
        )

    monkeypatch.setattr(admin_usage.service, "get_summary", fake_summary)
    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_current_active_admin] = override_admin
    try:
        response = client.get(
            "/api/admin/provider-usage/summary",
            params={
                "start_date": "2026-12-10",
                "end_date": "2026-12-15",
                "provider": "api-football",
            },
        )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200


def test_admin_usage_summary_rejects_non_admin():
    async def override_non_admin():
        raise HTTPException(status_code=403, detail="Forbidden")

    app.dependency_overrides[get_current_active_admin] = override_non_admin
    try:
        response = client.get("/api/admin/provider-usage/summary")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 403


def test_admin_usage_summary_rejects_missing_token():
    app.dependency_overrides.clear()
    response = client.get("/api/admin/provider-usage/summary")
    assert response.status_code == 401


def test_admin_usage_rejects_invalid_date_range(monkeypatch):
    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_current_active_admin] = override_admin
    try:
        response = client.get(
            "/api/admin/provider-usage/summary",
            params={
                "start_date": "2026-12-16",
                "end_date": "2026-12-15",
            },
        )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 400


@pytest.mark.parametrize(
    ("path", "start_date", "end_date"),
    [
        ("summary", "2025-01-01", "2027-01-01"),
        ("daily", "2025-01-01", "2027-01-01"),
        ("endpoints", "2025-01-01", "2027-01-01"),
        ("origins", "2025-12-01", "2027-01-01"),
        ("details", "2025-12-01", "2027-01-01"),
    ],
)
def test_admin_usage_rejects_over_limit_range_with_422(
    monkeypatch,
    path,
    start_date,
    end_date,
):
    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_current_active_admin] = override_admin
    try:
        response = client.get(
            f"/api/admin/provider-usage/{path}",
            params={
                "start_date": start_date,
                "end_date": end_date,
            },
        )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 422


def test_admin_usage_details_redacts_sensitive_fields(monkeypatch):
    async def fake_details(*args, **kwargs):
        from app.schemas.provider_usage import ProviderUsageDetailsResponse

        return ProviderUsageDetailsResponse(
            start_date="2026-12-10",
            end_date="2026-12-15",
            total=0,
            limit=50,
            offset=0,
            items=[],
        )

    monkeypatch.setattr(admin_usage.service, "get_details", fake_details)
    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_current_active_admin] = override_admin
    try:
        response = client.get(
            "/api/admin/provider-usage/details",
            params={
                "start_date": "2026-12-10",
                "end_date": "2026-12-15",
            },
        )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    payload = response.json()
    assert "normalized_parameters" not in str(payload)
    assert "parameter_fingerprint" not in str(payload)
