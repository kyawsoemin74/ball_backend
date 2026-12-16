"""add daily provider usage aggregation

Revision ID: 20261215_provider_usage_daily
Revises: 20261215_api_usage_tracking
"""

from alembic import op
import sqlalchemy as sa


revision = "20261215_provider_usage_daily"
down_revision = "20261215_api_usage_tracking"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "provider_usage_daily",
        sa.Column("usage_date", sa.Date(), nullable=False),
        sa.Column("provider", sa.String(length=50), nullable=False),
        sa.Column("endpoint", sa.String(length=120), nullable=False),
        sa.Column("origin_module", sa.String(length=100), nullable=False),
        sa.Column("trigger_type", sa.String(length=30), nullable=False),
        sa.Column("attempt_count", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("retry_count", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("success_count", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("failure_count", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("http_error_count", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("timeout_count", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("transport_error_count", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("invalid_response_count", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("duration_ms_sum", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("duration_ms_max", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("quota_unknown_attempt_count", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.PrimaryKeyConstraint(
            "usage_date",
            "provider",
            "endpoint",
            "origin_module",
            "trigger_type",
            name="provider_usage_daily_pkey",
        ),
        sa.CheckConstraint(
            "attempt_count >= 0",
            name="ck_provider_usage_daily_attempt_count",
        ),
        sa.CheckConstraint(
            "retry_count >= 0",
            name="ck_provider_usage_daily_retry_count",
        ),
        sa.CheckConstraint(
            "success_count >= 0",
            name="ck_provider_usage_daily_success_count",
        ),
        sa.CheckConstraint(
            "failure_count >= 0",
            name="ck_provider_usage_daily_failure_count",
        ),
        sa.CheckConstraint(
            "http_error_count >= 0",
            name="ck_provider_usage_daily_http_error_count",
        ),
        sa.CheckConstraint(
            "timeout_count >= 0",
            name="ck_provider_usage_daily_timeout_count",
        ),
        sa.CheckConstraint(
            "transport_error_count >= 0",
            name="ck_provider_usage_daily_transport_error_count",
        ),
        sa.CheckConstraint(
            "invalid_response_count >= 0",
            name="ck_provider_usage_daily_invalid_response_count",
        ),
        sa.CheckConstraint(
            "duration_ms_sum >= 0",
            name="ck_provider_usage_daily_duration_ms_sum",
        ),
        sa.CheckConstraint(
            "duration_ms_max >= 0",
            name="ck_provider_usage_daily_duration_ms_max",
        ),
        sa.CheckConstraint(
            "quota_unknown_attempt_count >= 0",
            name="ck_provider_usage_daily_quota_unknown_attempt_count",
        ),
        sa.CheckConstraint(
            "attempt_count = success_count + failure_count",
            name="ck_provider_usage_daily_attempt_reconciliation",
        ),
        sa.CheckConstraint(
            "http_error_count + timeout_count + transport_error_count "
            "+ invalid_response_count = failure_count",
            name="ck_provider_usage_daily_failure_reconciliation",
        ),
        sa.CheckConstraint(
            "trigger_type IN ('SCHEDULED', 'MANUAL', 'USER_TRIGGERED', "
            "'RECOVERY', 'RETRY', 'OTHER')",
            name="ck_provider_usage_daily_trigger_type",
        ),
    )
    op.create_index(
        "ix_provider_usage_daily_usage_provider",
        "provider_usage_daily",
        ["usage_date", "provider"],
    )
    op.create_index(
        "ix_provider_usage_daily_usage_origin",
        "provider_usage_daily",
        ["usage_date", "origin_module"],
    )
    op.create_index(
        "ix_provider_usage_daily_usage_endpoint",
        "provider_usage_daily",
        ["usage_date", "endpoint"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_provider_usage_daily_usage_endpoint",
        table_name="provider_usage_daily",
    )
    op.drop_index(
        "ix_provider_usage_daily_usage_origin",
        table_name="provider_usage_daily",
    )
    op.drop_index(
        "ix_provider_usage_daily_usage_provider",
        table_name="provider_usage_daily",
    )
    op.drop_table("provider_usage_daily")
