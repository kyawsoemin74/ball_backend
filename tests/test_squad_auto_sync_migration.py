import importlib.util
from pathlib import Path
from types import SimpleNamespace


MIGRATION_PATH = (
    Path(__file__).parents[1]
    / "alembic"
    / "versions"
    / "20261202_squad_auto_sync_state.py"
)


def load_migration():
    spec = importlib.util.spec_from_file_location(
        "squad_auto_sync_migration",
        MIGRATION_PATH,
    )
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    return migration


def test_squad_auto_sync_migration_adds_claim_and_retry_fields(monkeypatch):
    migration = load_migration()
    operations = []
    monkeypatch.setattr(
        migration,
        "op",
        SimpleNamespace(
            add_column=lambda *args: operations.append(("add_column", args)),
            create_check_constraint=lambda *args: operations.append(("create_check", args)),
            create_index=lambda *args: operations.append(("create_index", args)),
        ),
    )

    migration.upgrade()

    column_names = [
        args[1].name
        for operation, args in operations
        if operation == "add_column"
    ]
    assert column_names == [
        "sync_status",
        "next_retry_at",
        "retry_count",
        "lease_owner",
        "lease_expires_at",
        "claim_token",
        "last_error_category",
        "last_provider_attempt_count",
        "last_page_count",
    ]
    assert migration.down_revision == "20261127_transfer_evidence"


def test_pt_l1_migration_adds_snapshot_identity_fields(monkeypatch):
    migration_path = (
        Path(__file__).parents[1]
        / "alembic"
        / "versions"
        / "20261213_pt_l1_snapshot_identity.py"
    )
    spec = importlib.util.spec_from_file_location(
        "pt_l1_snapshot_identity_migration",
        migration_path,
    )
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)

    operations = []
    monkeypatch.setattr(
        migration,
        "op",
        SimpleNamespace(
            add_column=lambda *args: operations.append(("add_column", args)),
            create_check_constraint=lambda *args: operations.append(("create_check", args)),
        ),
    )

    migration.upgrade()

    column_names = [
        args[1].name
        for operation, args in operations
        if operation == "add_column"
    ]
    assert migration.down_revision == "20261211_match_event_team_fk"
    assert column_names == [
        "last_accepted_snapshot_digest",
        "snapshot_digest_version",
    ]
