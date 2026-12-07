import importlib.util
from pathlib import Path
from types import SimpleNamespace


MIGRATION_PATH = (
    Path(__file__).parents[1]
    / "alembic"
    / "versions"
    / "20261127_team_squad_membership.py"
)


def load_migration():
    spec = importlib.util.spec_from_file_location(
        "team_squad_membership_migration",
        MIGRATION_PATH,
    )
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    return migration


def test_upgrade_adds_only_nullable_membership_metadata_and_state_table(monkeypatch):
    migration = load_migration()
    operations = []
    monkeypatch.setattr(
        migration,
        "op",
        SimpleNamespace(
            add_column=lambda *args: operations.append(("add_column", args)),
            create_table=lambda *args: operations.append(("create_table", args)),
        ),
    )

    migration.upgrade()

    assert migration.down_revision == "20261120_injury_refresh_claims"
    assert [operation[0] for operation in operations] == [
        "add_column",
        "add_column",
        "add_column",
        "add_column",
        "create_table",
    ]
    assert [operation[1][1].name for operation in operations[:4]] == [
        "shirt_number",
        "last_observed_at",
        "last_seen_generation",
        "end_reason",
    ]
    assert all(operation[1][1].nullable for operation in operations[:4])
    assert operations[-1][1][0] == "team_squad_sync_state"


def test_downgrade_drops_only_new_state_and_columns(monkeypatch):
    migration = load_migration()
    operations = []
    monkeypatch.setattr(
        migration,
        "op",
        SimpleNamespace(
            drop_table=lambda *args: operations.append(("drop_table", args)),
            drop_column=lambda *args: operations.append(("drop_column", args)),
        ),
    )

    migration.downgrade()

    assert operations == [
        ("drop_table", ("team_squad_sync_state",)),
        ("drop_column", ("player_team_memberships", "end_reason")),
        ("drop_column", ("player_team_memberships", "last_seen_generation")),
        ("drop_column", ("player_team_memberships", "last_observed_at")),
        ("drop_column", ("player_team_memberships", "shirt_number")),
    ]
