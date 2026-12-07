"""add Player-Team transfer evidence

Revision ID: 20261127_transfer_evidence
Revises: 20261127_team_squad_membership
"""

from alembic import op
import sqlalchemy as sa


revision = "20261127_transfer_evidence"
down_revision = "20261127_team_squad_membership"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "player_team_transfer_evidence",
        sa.Column("transfer_id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("provider", sa.String(length=50), server_default="api-football", nullable=False),
        sa.Column("player_id", sa.Integer(), nullable=False),
        sa.Column("old_team_id", sa.Integer(), nullable=True),
        sa.Column("new_team_id", sa.Integer(), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("first_observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("rejected_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cancellation_reason", sa.String(length=100), nullable=True),
        sa.Column("rejection_reason", sa.String(length=100), nullable=True),
        sa.Column("team_b_first_generation", sa.Integer(), nullable=True),
        sa.Column("team_b_last_generation", sa.Integer(), nullable=True),
        sa.Column("team_b_last_observed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("team_a_first_omission_generation", sa.Integer(), nullable=True),
        sa.Column("team_a_confirmation_generation", sa.Integer(), nullable=True),
        sa.Column("team_a_last_observed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("old_membership_id", sa.Integer(), nullable=True),
        sa.Column("new_membership_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint(
            "status IN ('PENDING', 'CONFIRMED', 'CANCELLED', 'REJECTED')",
            name="ck_player_team_transfer_evidence_status",
        ),
        sa.CheckConstraint(
            "old_team_id IS NULL OR new_team_id IS NULL OR old_team_id != new_team_id",
            name="ck_player_team_transfer_evidence_team_difference",
        ),
        sa.CheckConstraint(
            "(status != 'CONFIRMED') OR "
            "(confirmed_at IS NOT NULL AND old_membership_id IS NOT NULL "
            "AND new_membership_id IS NOT NULL)",
            name="ck_player_team_transfer_confirmed_evidence",
        ),
        sa.CheckConstraint(
            "(status != 'CANCELLED') OR "
            "(cancelled_at IS NOT NULL AND cancellation_reason IS NOT NULL)",
            name="ck_player_team_transfer_cancelled_evidence",
        ),
        sa.CheckConstraint(
            "(status != 'REJECTED') OR "
            "(rejected_at IS NOT NULL AND rejection_reason IS NOT NULL)",
            name="ck_player_team_transfer_rejected_evidence",
        ),
        sa.ForeignKeyConstraint(
            ["player_id"],
            ["players.player_id"],
            name="fk_player_team_transfer_player",
        ),
        sa.ForeignKeyConstraint(
            ["old_team_id"],
            ["teams.team_id"],
            name="fk_player_team_transfer_old_team",
        ),
        sa.ForeignKeyConstraint(
            ["new_team_id"],
            ["teams.team_id"],
            name="fk_player_team_transfer_new_team",
        ),
        sa.ForeignKeyConstraint(
            ["old_membership_id"],
            ["player_team_memberships.player_team_membership_id"],
            name="fk_player_team_transfer_old_membership",
        ),
        sa.ForeignKeyConstraint(
            ["new_membership_id"],
            ["player_team_memberships.player_team_membership_id"],
            name="fk_player_team_transfer_new_membership",
        ),
        sa.PrimaryKeyConstraint("transfer_id"),
    )
    op.create_index(
        "uq_player_team_transfer_pending",
        "player_team_transfer_evidence",
        ["provider", "player_id"],
        unique=True,
        postgresql_where=sa.text("status = 'PENDING'"),
    )
    op.create_index(
        "uq_player_team_transfer_confirmed_identity",
        "player_team_transfer_evidence",
        [
            "provider",
            "player_id",
            "old_team_id",
            "new_team_id",
            "team_a_confirmation_generation",
            "team_b_last_generation",
        ],
        unique=True,
        postgresql_where=sa.text("status = 'CONFIRMED'"),
    )
    op.create_index(
        "ix_player_team_transfer_evidence_player_status",
        "player_team_transfer_evidence",
        ["provider", "player_id", "status"],
    )
    op.create_index(
        "ix_player_team_transfer_evidence_old_team",
        "player_team_transfer_evidence",
        ["old_team_id", "status"],
    )
    op.create_index(
        "ix_player_team_transfer_evidence_new_team",
        "player_team_transfer_evidence",
        ["new_team_id", "status"],
    )
    op.create_index(
        "ix_player_team_transfer_evidence_expiry",
        "player_team_transfer_evidence",
        ["expires_at"],
        postgresql_where=sa.text("status = 'PENDING'"),
    )


def downgrade() -> None:
    op.drop_index(
        "ix_player_team_transfer_evidence_expiry",
        table_name="player_team_transfer_evidence",
    )
    op.drop_index(
        "ix_player_team_transfer_evidence_new_team",
        table_name="player_team_transfer_evidence",
    )
    op.drop_index(
        "ix_player_team_transfer_evidence_old_team",
        table_name="player_team_transfer_evidence",
    )
    op.drop_index(
        "ix_player_team_transfer_evidence_player_status",
        table_name="player_team_transfer_evidence",
    )
    op.drop_index(
        "uq_player_team_transfer_confirmed_identity",
        table_name="player_team_transfer_evidence",
    )
    op.drop_index(
        "uq_player_team_transfer_pending",
        table_name="player_team_transfer_evidence",
    )
    op.drop_table("player_team_transfer_evidence")
