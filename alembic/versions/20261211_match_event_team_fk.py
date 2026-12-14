"""add Match Event Team foreign key and index

Revision ID: 20261211_match_event_team_fk
Revises: 20261202_squad_auto_sync
"""

from alembic import op
import sqlalchemy as sa


revision = "20261211_match_event_team_fk"
down_revision = "20261202_squad_auto_sync"
branch_labels = None
depends_on = None

CONSTRAINT_NAME = "fk_match_events_team_id_teams"
INDEX_NAME = "ix_match_events_team_id"


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    existing_team_fks = [
        foreign_key
        for foreign_key in inspector.get_foreign_keys("match_events")
        if foreign_key.get("constrained_columns") == ["team_id"]
    ]
    if existing_team_fks:
        raise RuntimeError(
            "match_events.team_id already has a foreign key; "
            "refusing to alter an existing relationship"
        )

    orphan_count = bind.execute(
        sa.text(
            """
            SELECT count(*)
            FROM match_events AS event
            LEFT JOIN teams AS team ON team.team_id = event.team_id
            WHERE team.team_id IS NULL
            """
        )
    ).scalar_one()
    if orphan_count:
        examples = bind.execute(
            sa.text(
                """
                SELECT event.id, event.match_id, event.team_id
                FROM match_events AS event
                LEFT JOIN teams AS team ON team.team_id = event.team_id
                WHERE team.team_id IS NULL
                ORDER BY event.id
                LIMIT 10
                """
            )
        ).mappings().all()
        raise RuntimeError(
            f"cannot create {CONSTRAINT_NAME}: "
            f"{orphan_count} orphan match-events Team references; examples={examples}"
        )

    mismatch_count = bind.execute(
        sa.text(
            """
            SELECT count(*)
            FROM match_events AS event
            JOIN matches AS match ON match.local_match_id = event.match_id
            WHERE event.team_id <> match.home_team_id
              AND event.team_id <> match.away_team_id
            """
        )
    ).scalar_one()
    if mismatch_count:
        examples = bind.execute(
            sa.text(
                """
                SELECT event.id, event.match_id, event.team_id,
                       match.home_team_id, match.away_team_id
                FROM match_events AS event
                JOIN matches AS match ON match.local_match_id = event.match_id
                WHERE event.team_id <> match.home_team_id
                  AND event.team_id <> match.away_team_id
                ORDER BY event.id
                LIMIT 10
                """
            )
        ).mappings().all()
        raise RuntimeError(
            f"cannot create {CONSTRAINT_NAME}: "
            f"{mismatch_count} match-events Team IDs do not belong to their match; "
            f"examples={examples}"
        )

    op.create_index(
        INDEX_NAME,
        "match_events",
        ["team_id"],
        unique=False,
    )
    op.create_foreign_key(
        CONSTRAINT_NAME,
        "match_events",
        "teams",
        ["team_id"],
        ["team_id"],
        ondelete="RESTRICT",
    )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    if any(
        foreign_key.get("name") == CONSTRAINT_NAME
        for foreign_key in inspector.get_foreign_keys("match_events")
    ):
        op.drop_constraint(CONSTRAINT_NAME, "match_events", type_="foreignkey")

    existing_indexes = {index["name"] for index in inspector.get_indexes("match_events")}
    if INDEX_NAME in existing_indexes:
        op.drop_index(INDEX_NAME, table_name="match_events")
