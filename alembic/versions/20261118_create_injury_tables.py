"""create fixture-specific injury tables

Revision ID: 20261118_create_injury_tables
Revises: 20261117_player_team_membership_current_index
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB


revision = "20261118_create_injury_tables"
down_revision = "20261117_player_team_membership_current_index"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "match_injuries",
        sa.Column("injury_id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("local_match_id", sa.Integer(), nullable=False),
        sa.Column("provider", sa.String(length=50), server_default="api-football", nullable=False),
        sa.Column("provider_fixture_id", sa.Integer(), nullable=False),
        sa.Column("record_fingerprint", sa.String(length=64), nullable=True),
        sa.Column("identity_state", sa.String(length=20), server_default="UNRESOLVED", nullable=False),
        sa.Column("provider_player_id", sa.String(length=100), nullable=True),
        sa.Column("local_player_id", sa.Integer(), nullable=True),
        sa.Column("provider_team_id", sa.String(length=100), nullable=True),
        sa.Column("local_team_id", sa.Integer(), nullable=True),
        sa.Column("provider_type_raw", sa.String(length=255), nullable=True),
        sa.Column("provider_reason_raw", sa.Text(), nullable=True),
        sa.Column("availability_status", sa.String(length=30), server_default="UNKNOWN", nullable=False),
        sa.Column("absence_category", sa.String(length=30), server_default="UNKNOWN", nullable=False),
        sa.Column("raw_payload", JSONB(), nullable=False),
        sa.Column("status", sa.String(length=10), server_default="ACTIVE", nullable=False),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint(
            "identity_state IN ('RESOLVED', 'UNRESOLVED', 'COLLISION')",
            name="ck_match_injuries_identity_state",
        ),
        sa.CheckConstraint(
            "status IN ('ACTIVE', 'INACTIVE')",
            name="ck_match_injuries_status",
        ),
        sa.CheckConstraint(
            "availability_status IN ('CONFIRMED_UNAVAILABLE', 'QUESTIONABLE', 'UNKNOWN')",
            name="ck_match_injuries_availability_status",
        ),
        sa.CheckConstraint(
            "absence_category IN ('INJURY', 'SUSPENSION', 'OTHER', 'UNKNOWN')",
            name="ck_match_injuries_absence_category",
        ),
        sa.ForeignKeyConstraint(
            ["local_match_id"],
            ["matches.local_match_id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["local_player_id"],
            ["players.player_id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["local_team_id"],
            ["teams.team_id"],
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("injury_id"),
    )
    op.create_index(
        "ix_match_injuries_match_status",
        "match_injuries",
        ["local_match_id", "status"],
        unique=False,
    )
    op.create_index(
        "ix_match_injuries_match_provider_player",
        "match_injuries",
        ["local_match_id", "provider_player_id"],
        unique=False,
    )
    op.create_index(
        "ix_match_injuries_match_fingerprint",
        "match_injuries",
        ["local_match_id", "record_fingerprint"],
        unique=False,
    )
    op.create_index(
        "ix_match_injuries_local_player",
        "match_injuries",
        ["local_player_id"],
        unique=False,
    )
    op.create_index(
        "ix_match_injuries_local_team",
        "match_injuries",
        ["local_team_id"],
        unique=False,
    )

    op.create_table(
        "match_injury_sync_states",
        sa.Column("sync_state_id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("local_match_id", sa.Integer(), nullable=False),
        sa.Column("provider", sa.String(length=50), server_default="api-football", nullable=False),
        sa.Column("provider_fixture_id", sa.Integer(), nullable=False),
        sa.Column(
            "sync_status",
            sa.String(length=30),
            server_default="PENDING",
            nullable=False,
        ),
        sa.Column("last_attempt_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_success_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_record_count", sa.Integer(), nullable=True),
        sa.Column("last_error_category", sa.String(length=50), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("next_eligible_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint(
            "sync_status IN ('PENDING', 'SUCCESS', 'SUCCESS_EMPTY', "
            "'FAILED', 'UNSUPPORTED', 'IDENTITY_ERROR')",
            name="ck_match_injury_sync_states_sync_status",
        ),
        sa.ForeignKeyConstraint(
            ["local_match_id"],
            ["matches.local_match_id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("sync_state_id"),
        sa.UniqueConstraint(
            "local_match_id",
            "provider",
            name="uq_match_injury_sync_states_match_provider",
        ),
    )
    op.create_index(
        "ix_match_injury_sync_states_status_next",
        "match_injury_sync_states",
        ["sync_status", "next_eligible_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_match_injury_sync_states_status_next",
        table_name="match_injury_sync_states",
    )
    op.drop_table("match_injury_sync_states")

    op.drop_index(
        "ix_match_injuries_local_team",
        table_name="match_injuries",
    )
    op.drop_index(
        "ix_match_injuries_local_player",
        table_name="match_injuries",
    )
    op.drop_index(
        "ix_match_injuries_match_fingerprint",
        table_name="match_injuries",
    )
    op.drop_index(
        "ix_match_injuries_match_provider_player",
        table_name="match_injuries",
    )
    op.drop_index(
        "ix_match_injuries_match_status",
        table_name="match_injuries",
    )
    op.drop_table("match_injuries")
