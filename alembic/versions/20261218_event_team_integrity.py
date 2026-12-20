"""validate Match Event Team relationships after the FK migration

Revision ID: 20261218_event_team_integrity
Revises: 20261215_provider_usage_daily
"""

import logging

from alembic import op
import sqlalchemy as sa


revision = "20261218_event_team_integrity"
down_revision = "20261215_provider_usage_daily"
branch_labels = None
depends_on = None

TEAM_FK_NAME = "fk_match_events_team_id_teams"
TEAM_INDEX_NAME = "ix_match_events_team_id"
TEAM_IDENTITY_CONSTRAINT = "uq_teams_provider_provider_id"
logger = logging.getLogger("alembic.runtime.migration")


def _count_and_examples(bind, count_sql: str, examples_sql: str):
    count = int(bind.execute(sa.text(count_sql)).scalar_one())
    examples = (
        bind.execute(sa.text(examples_sql))
        .mappings()
        .all()
    )
    return count, [dict(row) for row in examples]


def _verify_schema(bind) -> list[str]:
    inspector = sa.inspect(bind)
    failures: list[str] = []

    team_fks = [
        item
        for item in inspector.get_foreign_keys("match_events")
        if "team_id" in (item.get("constrained_columns") or [])
    ]
    expected_fk = [
        item
        for item in team_fks
        if item.get("name") == TEAM_FK_NAME
        and item.get("constrained_columns") == ["team_id"]
        and item.get("referred_table") == "teams"
        and item.get("referred_columns") == ["team_id"]
        and (item.get("options") or {}).get("ondelete", "").upper() == "RESTRICT"
    ]
    if len(team_fks) != 1 or len(expected_fk) != 1:
        failures.append(
            f"expected exactly {TEAM_FK_NAME} on match_events.team_id "
            "to teams.team_id ON DELETE RESTRICT"
        )

    match_fks = [
        item
        for item in inspector.get_foreign_keys("match_events")
        if item.get("constrained_columns") == ["match_id"]
        and item.get("referred_table") == "matches"
        and item.get("referred_columns") == ["local_match_id"]
    ]
    if len(match_fks) != 1:
        failures.append(
            "expected one match_events.match_id foreign key to "
            "matches.local_match_id"
        )

    team_indexes = [
        item
        for item in inspector.get_indexes("match_events")
        if item.get("name") == TEAM_INDEX_NAME
    ]
    if (
        len(team_indexes) != 1
        or team_indexes[0].get("column_names") != ["team_id"]
        or team_indexes[0].get("unique") is not False
    ):
        failures.append(
            f"expected non-unique index {TEAM_INDEX_NAME} on match_events.team_id"
        )
    else:
        index_state = bind.execute(
            sa.text(
                """
                SELECT index_class.relname,
                       index_info.indisvalid,
                       index_info.indisready,
                       index_info.indisunique,
                       index_info.indnkeyatts,
                       index_info.indnatts
                FROM pg_class AS table_class
                JOIN pg_index AS index_info
                  ON index_info.indrelid = table_class.oid
                JOIN pg_class AS index_class
                  ON index_class.oid = index_info.indexrelid
                WHERE table_class.oid = 'public.match_events'::regclass
                  AND index_class.relname = :index_name
                """
            ),
            {"index_name": TEAM_INDEX_NAME},
        ).mappings().one_or_none()
        if (
            index_state is None
            or not index_state["indisvalid"]
            or not index_state["indisready"]
            or index_state["indisunique"]
            or index_state["indnkeyatts"] != 1
            or index_state["indnatts"] != 1
        ):
            failures.append(f"index {TEAM_INDEX_NAME} is invalid or has an unexpected definition")

    unique_constraints = [
        item
        for item in inspector.get_unique_constraints("teams")
        if item.get("name") == TEAM_IDENTITY_CONSTRAINT
        and item.get("column_names") == ["provider", "provider_id"]
    ]
    if len(unique_constraints) != 1:
        failures.append(
            f"expected unique Team provider identity constraint {TEAM_IDENTITY_CONSTRAINT}"
        )
    else:
        identity_state = bind.execute(
            sa.text(
                """
                SELECT convalidated
                FROM pg_constraint
                WHERE conrelid = 'public.teams'::regclass
                  AND conname = :constraint_name
                  AND contype = 'u'
                """
            ),
            {"constraint_name": TEAM_IDENTITY_CONSTRAINT},
        ).scalar_one_or_none()
        if identity_state is not True:
            failures.append(f"constraint {TEAM_IDENTITY_CONSTRAINT} is not validated")

    return failures


def _integrity_failures(bind) -> tuple[list[str], int, list[dict]]:
    checks = (
        (
            "orphan Team references",
            """
            SELECT count(*)
            FROM match_events AS e
            LEFT JOIN teams AS t ON t.team_id = e.team_id
            WHERE t.team_id IS NULL
            """,
            """
            SELECT e.id, e.match_id, e.team_id
            FROM match_events AS e
            LEFT JOIN teams AS t ON t.team_id = e.team_id
            WHERE t.team_id IS NULL
            ORDER BY e.id
            LIMIT 10
            """,
        ),
        (
            "missing Match references",
            """
            SELECT count(*)
            FROM match_events AS e
            LEFT JOIN matches AS m ON m.local_match_id = e.match_id
            WHERE m.local_match_id IS NULL
            """,
            """
            SELECT e.id, e.match_id, e.team_id
            FROM match_events AS e
            LEFT JOIN matches AS m ON m.local_match_id = e.match_id
            WHERE m.local_match_id IS NULL
            ORDER BY e.id
            LIMIT 10
            """,
        ),
        (
            "Match participant mismatches",
            """
            SELECT count(*)
            FROM match_events AS e
            JOIN matches AS m ON m.local_match_id = e.match_id
            WHERE e.team_id IS DISTINCT FROM m.home_team_id
              AND e.team_id IS DISTINCT FROM m.away_team_id
            """,
            """
            SELECT e.id, e.match_id, e.team_id,
                   m.home_team_id, m.away_team_id
            FROM match_events AS e
            JOIN matches AS m ON m.local_match_id = e.match_id
            WHERE e.team_id IS DISTINCT FROM m.home_team_id
              AND e.team_id IS DISTINCT FROM m.away_team_id
            ORDER BY e.id
            LIMIT 10
            """,
        ),
    )
    failures: list[str] = []
    for label, count_sql, examples_sql in checks:
        count, examples = _count_and_examples(bind, count_sql, examples_sql)
        if count:
            failures.append(f"{label}: count={count}, examples={examples}")

    incomplete_count, incomplete_examples = _count_and_examples(
        bind,
        """
        SELECT count(*)
        FROM match_events AS e
        JOIN matches AS m ON m.local_match_id = e.match_id
        WHERE m.home_team_id IS NULL OR m.away_team_id IS NULL
        """,
        """
        SELECT e.id, e.match_id, e.team_id,
               m.home_team_id, m.away_team_id
        FROM match_events AS e
        JOIN matches AS m ON m.local_match_id = e.match_id
        WHERE m.home_team_id IS NULL OR m.away_team_id IS NULL
        ORDER BY e.id
        LIMIT 10
        """,
    )
    return failures, incomplete_count, incomplete_examples


def upgrade() -> None:
    bind = op.get_bind()
    bind.execute(sa.text("SET LOCAL lock_timeout = '5s'"))
    bind.execute(sa.text("LOCK TABLE matches IN SHARE MODE"))
    bind.execute(sa.text("LOCK TABLE teams IN SHARE MODE"))
    bind.execute(sa.text("LOCK TABLE match_events IN SHARE MODE"))

    schema_failures = _verify_schema(bind)
    integrity_failures, incomplete_count, incomplete_examples = _integrity_failures(bind)
    if incomplete_count:
        logger.warning(
            "Match Event preflight found %s Events with incomplete participant context; "
            "these are reported separately and are rejected only when the NULL-safe "
            "participant predicate identifies a mismatch; examples=%s",
            incomplete_count,
            incomplete_examples,
        )
    failures = schema_failures + integrity_failures
    if failures:
        raise RuntimeError(
            "Match Event Team integrity preflight failed: " + "; ".join(failures)
        )


def downgrade() -> None:
    # This revision validates existing state and owns no schema objects.
    pass
