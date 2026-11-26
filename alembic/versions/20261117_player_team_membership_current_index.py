"""Enforce one current membership per provider/player.

Revision ID: 20261117_player_team_membership_current_index
Revises: 20261114_fast_final_rechecks
"""

from alembic import op
import sqlalchemy as sa


revision = "20261117_player_team_membership_current_index"
down_revision = "20261114_fast_final_rechecks"
branch_labels = None
depends_on = None


def upgrade() -> None:
    duplicate_group_count = op.get_bind().execute(
        sa.text(
            """
            SELECT COUNT(*)
            FROM (
                SELECT provider, player_id
                FROM player_team_memberships
                WHERE is_current IS TRUE
                GROUP BY provider, player_id
                HAVING COUNT(*) > 1
            ) AS duplicate_groups
            """
        )
    ).scalar_one()
    if duplicate_group_count:
        raise RuntimeError(
            "Refusing to create the current-membership unique index: "
            f"{duplicate_group_count} provider/player groups have multiple current memberships. "
            "No membership data was changed."
        )

    op.create_index(
        "uq_player_team_membership_one_current",
        "player_team_memberships",
        ["provider", "player_id"],
        unique=True,
        postgresql_where=sa.text("is_current IS TRUE"),
    )


def downgrade() -> None:
    op.drop_index(
        "uq_player_team_membership_one_current",
        table_name="player_team_memberships",
    )
