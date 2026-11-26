import importlib.util
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest


MIGRATION_PATH = (
    Path(__file__).parents[1]
    / "alembic"
    / "versions"
    / "20261117_player_team_membership_current_index.py"
)


def load_migration():
    spec = importlib.util.spec_from_file_location(
        "player_team_membership_current_index",
        MIGRATION_PATH,
    )
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    return migration


@pytest.mark.parametrize("duplicate_groups", [1, 119])
def test_upgrade_refuses_existing_duplicate_current_groups(monkeypatch, duplicate_groups):
    migration = load_migration()
    bind = SimpleNamespace(
        execute=Mock(return_value=SimpleNamespace(scalar_one=lambda: duplicate_groups))
    )
    create_index = Mock()
    monkeypatch.setattr(
        migration,
        "op",
        SimpleNamespace(get_bind=lambda: bind, create_index=create_index),
    )

    with pytest.raises(RuntimeError, match=f"{duplicate_groups} provider/player groups"):
        migration.upgrade()

    create_index.assert_not_called()


def test_upgrade_creates_partial_unique_index_when_preflight_is_clear(monkeypatch):
    migration = load_migration()
    bind = SimpleNamespace(
        execute=Mock(return_value=SimpleNamespace(scalar_one=lambda: 0))
    )
    create_index = Mock()
    monkeypatch.setattr(
        migration,
        "op",
        SimpleNamespace(get_bind=lambda: bind, create_index=create_index),
    )

    migration.upgrade()

    create_index.assert_called_once()
    args, kwargs = create_index.call_args
    assert args[:3] == (
        "uq_player_team_membership_one_current",
        "player_team_memberships",
        ["provider", "player_id"],
    )
    assert kwargs["unique"] is True
    assert "is_current IS TRUE" in str(kwargs["postgresql_where"])
