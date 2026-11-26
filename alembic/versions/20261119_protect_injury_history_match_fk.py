"""Protect injury history from match deletion

Revision ID: 20261119_protect_injury_history_match_fk
Revises: 20261118_create_injury_tables
"""

from alembic import op
import sqlalchemy as sa


revision = "20261119_protect_injury_history_match_fk"
down_revision = "20261118_create_injury_tables"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint(
        "match_injuries_local_match_id_fkey",
        "match_injuries",
        type_="foreignkey",
    )
    op.alter_column(
        "match_injuries",
        "local_match_id",
        existing_type=sa.Integer(),
        nullable=True,
    )
    op.create_foreign_key(
        "match_injuries_local_match_id_fkey",
        "match_injuries",
        "matches",
        ["local_match_id"],
        ["local_match_id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint(
        "match_injuries_local_match_id_fkey",
        "match_injuries",
        type_="foreignkey",
    )
    op.execute(
        sa.text(
            """
            DO $$
            BEGIN
                IF EXISTS (
                    SELECT 1
                    FROM match_injuries
                    WHERE local_match_id IS NULL
                ) THEN
                    RAISE EXCEPTION
                        'Cannot downgrade: match_injuries has historical rows '
                        'whose local_match_id is NULL';
                END IF;
            END $$;
            """
        )
    )
    op.alter_column(
        "match_injuries",
        "local_match_id",
        existing_type=sa.Integer(),
        nullable=False,
    )
    op.create_foreign_key(
        "match_injuries_local_match_id_fkey",
        "match_injuries",
        "matches",
        ["local_match_id"],
        ["local_match_id"],
        ondelete="CASCADE",
    )
