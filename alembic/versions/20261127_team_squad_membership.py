"""add Squad observation metadata to Player-Team Membership

Revision ID: 20261127_team_squad_membership
Revises: 20261120_injury_refresh_claims
"""

from alembic import op
import sqlalchemy as sa


revision = "20261127_team_squad_membership"
down_revision = "20261120_injury_refresh_claims"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "player_team_memberships",
        sa.Column("shirt_number", sa.Integer(), nullable=True),
    )
    op.add_column(
        "player_team_memberships",
        sa.Column("last_observed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "player_team_memberships",
        sa.Column("last_seen_generation", sa.Integer(), nullable=True),
    )
    op.add_column(
        "player_team_memberships",
        sa.Column("end_reason", sa.String(length=50), nullable=True),
    )
    op.create_table(
        "team_squad_sync_state",
        sa.Column("team_id", sa.Integer(), nullable=False),
        sa.Column(
            "successful_generation",
            sa.Integer(),
            server_default="0",
            nullable=False,
        ),
        sa.Column("last_attempted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_attempt_outcome", sa.String(length=30), nullable=True),
        sa.Column("last_complete_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_complete_player_count", sa.Integer(), nullable=True),
        sa.Column("last_error_code", sa.String(length=100), nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "last_attempt_outcome IS NULL OR last_attempt_outcome IN "
            "('SUCCESS_COMPLETE', 'SUCCESS_EMPTY', 'PARTIAL', 'FAILED', 'IDENTITY_ERROR')",
            name="ck_team_squad_sync_state_outcome",
        ),
        sa.ForeignKeyConstraint(["team_id"], ["teams.team_id"]),
        sa.PrimaryKeyConstraint("team_id"),
    )


def downgrade() -> None:
    op.drop_table("team_squad_sync_state")
    op.drop_column("player_team_memberships", "end_reason")
    op.drop_column("player_team_memberships", "last_seen_generation")
    op.drop_column("player_team_memberships", "last_observed_at")
    op.drop_column("player_team_memberships", "shirt_number")
