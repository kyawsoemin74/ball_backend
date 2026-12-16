from sqlalchemy import (
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.sql import func

from app.db import Base


class ProviderRequestEvent(Base):
    __tablename__ = "provider_request_events"
    __table_args__ = (
        CheckConstraint(
            "attempt_number >= 1",
            name="ck_provider_request_events_attempt_number",
        ),
        CheckConstraint(
            "method IN ('GET', 'POST')",
            name="ck_provider_request_events_method",
        ),
        CheckConstraint(
            "outcome IN ('HTTP_SUCCESS', 'HTTP_ERROR', 'TIMEOUT', "
            "'TRANSPORT_ERROR', 'INVALID_RESPONSE')",
            name="ck_provider_request_events_outcome",
        ),
        CheckConstraint(
            "trigger_type IN ('SCHEDULED', 'MANUAL', 'USER_TRIGGERED', "
            "'RECOVERY', 'RETRY', 'OTHER')",
            name="ck_provider_request_events_trigger_type",
        ),
        CheckConstraint(
            "quota_measurement_status IN ('VERIFIED', 'UNKNOWN')",
            name="ck_provider_request_events_quota_status",
        ),
        CheckConstraint(
            "tracking_status IN ('NORMAL', 'DEGRADED')",
            name="ck_provider_request_events_tracking_status",
        ),
        Index(
            "ix_provider_request_events_logical_operation",
            "logical_operation_id",
            "started_at",
        ),
        Index(
            "ix_provider_request_events_started_endpoint",
            "started_at",
            "endpoint",
        ),
        Index(
            "ix_provider_request_events_started_origin",
            "started_at",
            "origin_module",
            "origin_function",
        ),
        Index(
            "ix_provider_request_events_started_outcome",
            "started_at",
            "outcome",
        ),
        Index(
            "ix_provider_request_events_provider_started",
            "provider",
            "started_at",
        ),
    )

    attempt_id = Column(
        UUID(as_uuid=False),
        primary_key=True,
        nullable=False,
    )
    logical_operation_id = Column(
        UUID(as_uuid=False),
        nullable=False,
    )
    retry_of_attempt_id = Column(
        UUID(as_uuid=False),
        ForeignKey(
            "provider_request_events.attempt_id",
            name="fk_provider_request_events_retry_of",
            ondelete="RESTRICT",
        ),
        nullable=True,
    )
    attempt_number = Column(Integer, nullable=False)
    provider = Column(String(50), nullable=False)
    method = Column(String(10), nullable=False)
    endpoint = Column(String(120), nullable=False)
    parameter_fingerprint = Column(String(64), nullable=False)
    normalized_parameters = Column(JSONB, nullable=False)
    origin_module = Column(String(100), nullable=False)
    origin_function = Column(String(120), nullable=False)
    trigger_type = Column(String(30), nullable=False)
    scheduler_job = Column(String(100), nullable=True)
    correlation_id = Column(UUID(as_uuid=False), nullable=True)
    request_id = Column(UUID(as_uuid=False), nullable=True)
    started_at = Column(DateTime(timezone=True), nullable=False)
    duration_ms = Column(Integer, nullable=True)
    http_status = Column(Integer, nullable=True)
    outcome = Column(String(30), nullable=False)
    failure_category = Column(String(50), nullable=True)
    retry_after = Column(DateTime(timezone=True), nullable=True)
    quota_measurement_status = Column(
        String(30),
        nullable=False,
        server_default="UNKNOWN",
    )
    quota_source = Column(String(50), nullable=True)
    provider_remaining_quota = Column(Numeric, nullable=True)
    provider_quota_limit = Column(Numeric, nullable=True)
    provider_quota_unit = Column(String(30), nullable=True)
    credit_cost = Column(Numeric, nullable=True)
    credit_measurement_source = Column(String(50), nullable=True)
    tracking_status = Column(
        String(30),
        nullable=False,
        server_default="NORMAL",
    )
    created_at = Column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    updated_at = Column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )
