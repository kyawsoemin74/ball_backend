"""add Squad Auto Sync claim and retry state

Revision ID: 20261202_squad_auto_sync
Revises: 20261127_transfer_evidence
"""

from alembic import op
import sqlalchemy as sa


revision = "20261202_squad_auto_sync"
down_revision = "20261127_transfer_evidence"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "team_squad_sync_state",
        sa.Column("sync_status", sa.String(length=30), server_default="PENDING", nullable=False),
    )
    op.add_column(
        "team_squad_sync_state",
        sa.Column("next_retry_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "team_squad_sync_state",
        sa.Column("retry_count", sa.Integer(), server_default="0", nullable=False),
    )
    op.add_column(
        "team_squad_sync_state",
        sa.Column("lease_owner", sa.String(length=100), nullable=True),
    )
    op.add_column(
        "team_squad_sync_state",
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "team_squad_sync_state",
        sa.Column("claim_token", sa.String(length=36), nullable=True),
    )
    op.add_column(
        "team_squad_sync_state",
        sa.Column("last_error_category", sa.String(length=50), nullable=True),
    )
    op.add_column(
        "team_squad_sync_state",
        sa.Column("last_provider_attempt_count", sa.Integer(), nullable=True),
    )
    op.add_column(
        "team_squad_sync_state",
        sa.Column("last_page_count", sa.Integer(), nullable=True),
    )
    op.create_check_constraint(
        "ck_team_squad_sync_state_status",
        "team_squad_sync_state",
        "sync_status IN ('PENDING','CLAIMED','RUNNING','COMMITTING','RETRY_WAIT','FAILED','EXHAUSTED','SUCCESS')",
    )
    op.create_check_constraint(
        "ck_team_squad_sync_state_retry_count",
        "team_squad_sync_state",
        "retry_count >= 0",
    )
    op.create_check_constraint(
        "ck_team_squad_sync_state_attempt_count",
        "team_squad_sync_state",
        "last_provider_attempt_count IS NULL OR last_provider_attempt_count >= 0",
    )
    op.create_check_constraint(
        "ck_team_squad_sync_state_page_count",
        "team_squad_sync_state",
        "last_page_count IS NULL OR last_page_count >= 0",
    )
    op.create_index(
        "ix_team_squad_sync_state_status_lease",
        "team_squad_sync_state",
        ["sync_status", "lease_expires_at"],
    )
    op.create_index(
        "ix_team_squad_sync_state_next_retry",
        "team_squad_sync_state",
        ["next_retry_at"],
    )
    op.create_index(
        "ix_team_squad_sync_state_last_complete",
        "team_squad_sync_state",
        ["last_complete_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_team_squad_sync_state_last_complete", table_name="team_squad_sync_state")
    op.drop_index("ix_team_squad_sync_state_next_retry", table_name="team_squad_sync_state")
    op.drop_index("ix_team_squad_sync_state_status_lease", table_name="team_squad_sync_state")
    op.drop_constraint("ck_team_squad_sync_state_page_count", "team_squad_sync_state", type_=None)
    op.drop_constraint("ck_team_squad_sync_state_attempt_count", "team_squad_sync_state", type_=None)
    op.drop_constraint("ck_team_squad_sync_state_retry_count", "team_squad_sync_state", type_=None)
    op.drop_constraint("ck_team_squad_sync_state_status", "team_squad_sync_state", type_=None)
    op.drop_column("team_squad_sync_state", "last_page_count")
    op.drop_column("team_squad_sync_state", "last_provider_attempt_count")
    op.drop_column("team_squad_sync_state", "last_error_category")
    op.drop_column("team_squad_sync_state", "claim_token")
    op.drop_column("team_squad_sync_state", "lease_expires_at")
    op.drop_column("team_squad_sync_state", "lease_owner")
    op.drop_column("team_squad_sync_state", "retry_count")
    op.drop_column("team_squad_sync_state", "next_retry_at")
    op.drop_column("team_squad_sync_state", "sync_status")
