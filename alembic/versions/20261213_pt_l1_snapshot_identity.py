"""add accepted Team Squad snapshot identity for PT-L1

Revision ID: 20261213_pt_l1_snapshot
Revises: 20261211_match_event_team_fk
"""

from alembic import op
import sqlalchemy as sa


revision = "20261213_pt_l1_snapshot"
down_revision = "20261211_match_event_team_fk"
branch_labels = None
depends_on = None

CONSTRAINT_NAME = "ck_team_squad_sync_state_digest_version"


def upgrade() -> None:
    op.add_column(
        "team_squad_sync_state",
        sa.Column("last_accepted_snapshot_digest", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "team_squad_sync_state",
        sa.Column("snapshot_digest_version", sa.Integer(), nullable=True),
    )
    op.create_check_constraint(
        CONSTRAINT_NAME,
        "team_squad_sync_state",
        "snapshot_digest_version IS NULL OR snapshot_digest_version > 0",
    )


def downgrade() -> None:
    op.drop_constraint(
        CONSTRAINT_NAME,
        "team_squad_sync_state",
        type_=None,
    )
    op.drop_column("team_squad_sync_state", "snapshot_digest_version")
    op.drop_column("team_squad_sync_state", "last_accepted_snapshot_digest")
