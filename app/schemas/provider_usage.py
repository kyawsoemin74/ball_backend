from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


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


class ProviderUsageSummaryResponse(BaseModel):
    timezone: Literal["UTC"] = "UTC"
    start_date: date
    end_date: date
    provider: str | None = None
    attempt_count: int
    success_count: int
    failure_count: int
    retry_count: int
    unknown_quota_attempt_count: int
    quota_status: Literal["UNKNOWN"] = "UNKNOWN"
    duration_ms_sum: int
    duration_ms_max: int


class ProviderUsageDailyItem(BaseModel):
    usage_date: date
    attempt_count: int
    success_count: int
    failure_count: int
    retry_count: int
    http_error_count: int
    timeout_count: int
    transport_error_count: int
    invalid_response_count: int


class ProviderUsageDailyResponse(BaseModel):
    timezone: Literal["UTC"] = "UTC"
    start_date: date
    end_date: date
    items: list[ProviderUsageDailyItem]


class ProviderUsageEndpointItem(BaseModel):
    endpoint: str
    attempt_count: int
    success_count: int
    failure_count: int
    retry_count: int


class ProviderUsageEndpointResponse(BaseModel):
    timezone: Literal["UTC"] = "UTC"
    start_date: date
    end_date: date
    total: int
    limit: int
    offset: int
    items: list[ProviderUsageEndpointItem]


class ProviderUsageOriginItem(BaseModel):
    origin_module: str
    origin_function: str
    trigger_type: str
    scheduler_job: str | None
    attempt_count: int
    success_count: int
    failure_count: int
    retry_count: int


class ProviderUsageOriginResponse(BaseModel):
    timezone: Literal["UTC"] = "UTC"
    start_date: date
    end_date: date
    total: int
    limit: int
    offset: int
    items: list[ProviderUsageOriginItem]


class ProviderUsageAttemptDetail(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    attempt_id: UUID
    logical_operation_id: UUID
    retry_of_attempt_id: UUID | None
    attempt_number: int
    provider: str
    method: str
    endpoint: str
    started_at: datetime
    duration_ms: int | None
    http_status: int | None
    outcome: str
    failure_category: str | None
    tracking_status: str
    quota_status: Literal["UNKNOWN", "VERIFIED"]
    origin_module: str
    origin_function: str
    trigger_type: str
    scheduler_job: str | None


class ProviderUsageDetailsResponse(BaseModel):
    timezone: Literal["UTC"] = "UTC"
    start_date: date
    end_date: date
    total: int
    limit: int = Field(default=50, ge=1, le=200)
    offset: int = Field(default=0, ge=0)
    items: list[ProviderUsageAttemptDetail]
