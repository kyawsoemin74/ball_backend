from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    Index,
    Integer,
    PrimaryKeyConstraint,
    String,
)
from sqlalchemy.sql import func

from app.db import Base


class ProviderUsageDaily(Base):
    __tablename__ = "provider_usage_daily"
    __table_args__ = (
        PrimaryKeyConstraint(
            "usage_date",
            "provider",
            "endpoint",
            "origin_module",
            "trigger_type",
            name="provider_usage_daily_pkey",
        ),
        CheckConstraint(
            "attempt_count >= 0",
            name="ck_provider_usage_daily_attempt_count",
        ),
        CheckConstraint(
            "retry_count >= 0",
            name="ck_provider_usage_daily_retry_count",
        ),
        CheckConstraint(
            "success_count >= 0",
            name="ck_provider_usage_daily_success_count",
        ),
        CheckConstraint(
            "failure_count >= 0",
            name="ck_provider_usage_daily_failure_count",
        ),
        CheckConstraint(
            "http_error_count >= 0",
            name="ck_provider_usage_daily_http_error_count",
        ),
        CheckConstraint(
            "timeout_count >= 0",
            name="ck_provider_usage_daily_timeout_count",
        ),
        CheckConstraint(
            "transport_error_count >= 0",
            name="ck_provider_usage_daily_transport_error_count",
        ),
        CheckConstraint(
            "invalid_response_count >= 0",
            name="ck_provider_usage_daily_invalid_response_count",
        ),
        CheckConstraint(
            "duration_ms_sum >= 0",
            name="ck_provider_usage_daily_duration_ms_sum",
        ),
        CheckConstraint(
            "duration_ms_max >= 0",
            name="ck_provider_usage_daily_duration_ms_max",
        ),
        CheckConstraint(
            "quota_unknown_attempt_count >= 0",
            name="ck_provider_usage_daily_quota_unknown_attempt_count",
        ),
        CheckConstraint(
            "attempt_count = success_count + failure_count",
            name="ck_provider_usage_daily_attempt_reconciliation",
        ),
        CheckConstraint(
            "http_error_count + timeout_count + transport_error_count "
            "+ invalid_response_count = failure_count",
            name="ck_provider_usage_daily_failure_reconciliation",
        ),
        CheckConstraint(
            "trigger_type IN ('SCHEDULED', 'MANUAL', 'USER_TRIGGERED', "
            "'RECOVERY', 'RETRY', 'OTHER')",
            name="ck_provider_usage_daily_trigger_type",
        ),
        Index(
            "ix_provider_usage_daily_usage_provider",
            "usage_date",
            "provider",
        ),
        Index(
            "ix_provider_usage_daily_usage_origin",
            "usage_date",
            "origin_module",
        ),
        Index(
            "ix_provider_usage_daily_usage_endpoint",
            "usage_date",
            "endpoint",
        ),
    )

    usage_date = Column(Date, nullable=False)
    provider = Column(String(50), nullable=False)
    endpoint = Column(String(120), nullable=False)
    origin_module = Column(String(100), nullable=False)
    trigger_type = Column(String(30), nullable=False)
    attempt_count = Column(
        BigInteger,
        nullable=False,
        server_default="0",
    )
    retry_count = Column(
        BigInteger,
        nullable=False,
        server_default="0",
    )
    success_count = Column(
        BigInteger,
        nullable=False,
        server_default="0",
    )
    failure_count = Column(
        BigInteger,
        nullable=False,
        server_default="0",
    )
    http_error_count = Column(
        BigInteger,
        nullable=False,
        server_default="0",
    )
    timeout_count = Column(
        BigInteger,
        nullable=False,
        server_default="0",
    )
    transport_error_count = Column(
        BigInteger,
        nullable=False,
        server_default="0",
    )
    invalid_response_count = Column(
        BigInteger,
        nullable=False,
        server_default="0",
    )
    duration_ms_sum = Column(
        BigInteger,
        nullable=False,
        server_default="0",
    )
    duration_ms_max = Column(
        Integer,
        nullable=False,
        server_default="0",
    )
    quota_unknown_attempt_count = Column(
        BigInteger,
        nullable=False,
        server_default="0",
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
