"""Add Injury refresh failure count and claim token

Revision ID: 20261120_injury_refresh_claims
Revises: 20261119_protect_injury_history_match_fk
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "20261120_injury_refresh_claims"
down_revision = "20261119_protect_injury_history_match_fk"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "match_injury_sync_states",
        sa.Column(
            "consecutive_failure_count",
            sa.Integer(),
            server_default="0",
            nullable=False,
        ),
    )
    op.add_column(
        "match_injury_sync_states",
        sa.Column("claim_token", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.create_check_constraint(
        "ck_match_injury_sync_states_failure_count_nonnegative",
        "match_injury_sync_states",
        "consecutive_failure_count >= 0",
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_match_injury_sync_states_failure_count_nonnegative",
        "match_injury_sync_states",
        type_="check",
    )
    op.drop_column("match_injury_sync_states", "claim_token")
    op.drop_column("match_injury_sync_states", "consecutive_failure_count")
