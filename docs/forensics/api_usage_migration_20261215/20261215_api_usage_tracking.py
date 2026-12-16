"""add API usage attempt event persistence

Revision ID: 20261215_api_usage_tracking
Revises: 20261213_pt_l1_snapshot
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "20261215_api_usage_tracking"
down_revision = "20261213_pt_l1_snapshot"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "provider_request_events",
        sa.Column("attempt_id", postgresql.UUID(as_uuid=False), nullable=False),
        sa.Column(
            "logical_operation_id",
            postgresql.UUID(as_uuid=False),
            nullable=False,
        ),
        sa.Column(
            "retry_of_attempt_id",
            postgresql.UUID(as_uuid=False),
            nullable=True,
        ),
        sa.Column("attempt_number", sa.Integer(), nullable=False),
        sa.Column("provider", sa.String(length=50), nullable=False),
        sa.Column("method", sa.String(length=10), nullable=False),
        sa.Column("endpoint", sa.String(length=120), nullable=False),
        sa.Column("parameter_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("normalized_parameters", postgresql.JSONB(), nullable=False),
        sa.Column("origin_module", sa.String(length=100), nullable=False),
        sa.Column("origin_function", sa.String(length=120), nullable=False),
        sa.Column("trigger_type", sa.String(length=30), nullable=False),
        sa.Column("scheduler_job", sa.String(length=100), nullable=True),
        sa.Column("correlation_id", postgresql.UUID(as_uuid=False), nullable=True),
        sa.Column("request_id", postgresql.UUID(as_uuid=False), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("duration_ms", sa.Integer(), nullable=True),
        sa.Column("http_status", sa.Integer(), nullable=True),
        sa.Column("outcome", sa.String(length=30), nullable=False),
        sa.Column("failure_category", sa.String(length=50), nullable=True),
        sa.Column("retry_after", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "quota_measurement_status",
            sa.String(length=30),
            server_default="UNKNOWN",
            nullable=False,
        ),
        sa.Column("quota_source", sa.String(length=50), nullable=True),
        sa.Column("provider_remaining_quota", sa.Numeric(), nullable=True),
        sa.Column("provider_quota_limit", sa.Numeric(), nullable=True),
        sa.Column("provider_quota_unit", sa.String(length=30), nullable=True),
        sa.Column("credit_cost", sa.Numeric(), nullable=True),
        sa.Column(
            "credit_measurement_source",
            sa.String(length=50),
            nullable=True,
        ),
        sa.Column(
            "tracking_status",
            sa.String(length=30),
            server_default="NORMAL",
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "attempt_number >= 1",
            name="ck_provider_request_events_attempt_number",
        ),
        sa.CheckConstraint(
            "method IN ('GET', 'POST')",
            name="ck_provider_request_events_method",
        ),
        sa.CheckConstraint(
            "outcome IN ('HTTP_SUCCESS', 'HTTP_ERROR', 'TIMEOUT', "
            "'TRANSPORT_ERROR', 'INVALID_RESPONSE')",
            name="ck_provider_request_events_outcome",
        ),
        sa.CheckConstraint(
            "trigger_type IN ('SCHEDULED', 'MANUAL', 'USER_TRIGGERED', "
            "'RECOVERY', 'RETRY', 'OTHER')",
            name="ck_provider_request_events_trigger_type",
        ),
        sa.CheckConstraint(
            "quota_measurement_status IN ('VERIFIED', 'UNKNOWN')",
            name="ck_provider_request_events_quota_status",
        ),
        sa.CheckConstraint(
            "tracking_status IN ('NORMAL', 'DEGRADED')",
            name="ck_provider_request_events_tracking_status",
        ),
        sa.ForeignKeyConstraint(
            ["retry_of_attempt_id"],
            ["provider_request_events.attempt_id"],
            name="fk_provider_request_events_retry_of",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint(
            "attempt_id",
            name="provider_request_events_pkey",
        ),
    )
    op.create_index(
        "ix_provider_request_events_logical_operation",
        "provider_request_events",
        ["logical_operation_id", "started_at"],
    )
    op.create_index(
        "ix_provider_request_events_started_endpoint",
        "provider_request_events",
        ["started_at", "endpoint"],
    )
    op.create_index(
        "ix_provider_request_events_started_origin",
        "provider_request_events",
        ["started_at", "origin_module", "origin_function"],
    )
    op.create_index(
        "ix_provider_request_events_started_outcome",
        "provider_request_events",
        ["started_at", "outcome"],
    )
    op.create_index(
        "ix_provider_request_events_provider_started",
        "provider_request_events",
        ["provider", "started_at"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_provider_request_events_provider_started",
        table_name="provider_request_events",
    )
    op.drop_index(
        "ix_provider_request_events_started_outcome",
        table_name="provider_request_events",
    )
    op.drop_index(
        "ix_provider_request_events_started_origin",
        table_name="provider_request_events",
    )
    op.drop_index(
        "ix_provider_request_events_started_endpoint",
        table_name="provider_request_events",
    )
    op.drop_index(
        "ix_provider_request_events_logical_operation",
        table_name="provider_request_events",
    )
    op.drop_table("provider_request_events")
