import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.services.squad_auto_sync_service import SquadAutoSyncService
from app.repositories.team_squad_sync_state_repository import (
    TeamSquadSyncStateRepository,
)


class FakeTeamRepository:
    async def list_squad_auto_sync_candidates(self, _db):
        now = datetime.now(timezone.utc)
        return [
            (SimpleNamespace(team_id=1, provider_id="101"), None),
            (
                SimpleNamespace(team_id=2, provider_id="102"),
                SimpleNamespace(
                    successful_generation=1,
                    last_complete_at=now - timedelta(days=8),
                    sync_status="SUCCESS",
                    next_retry_at=None,
                ),
            ),
            (
                SimpleNamespace(team_id=3, provider_id="103"),
                SimpleNamespace(
                    successful_generation=1,
                    last_complete_at=now - timedelta(days=1),
                    sync_status="SUCCESS",
                    next_retry_at=None,
                ),
            ),
            (
                SimpleNamespace(team_id=4, provider_id="104"),
                SimpleNamespace(
                    successful_generation=1,
                    last_complete_at=now - timedelta(days=8),
                    sync_status="RETRY_WAIT",
                    next_retry_at=now - timedelta(minutes=1),
                ),
            ),
        ]


def test_dynamic_backlog_classification_is_disjoint():
    service = SquadAutoSyncService(team_repository=FakeTeamRepository())
    result = {}

    async def exercise():
        return await service.get_capacity_and_backlog(object())

    import asyncio
    result = asyncio.run(exercise())

    assert result["eligible_count"] == 4
    assert result["never_synced"] == [1]
    assert result["overdue"] == [2]
    assert result["due"] == []
    assert result["retry_due"] == [4]
    assert result["fresh"] == [3]
    assert result["backlog_count"] == 3
    assert result["catch_up_debt"] == 2


def test_retry_share_limits_retry_selection_slots():
    service = SquadAutoSyncService(team_repository=FakeTeamRepository())
    candidates = [
        (SimpleNamespace(team_id=1), None),
        (SimpleNamespace(team_id=2), None),
    ]
    summary = {
        "overdue": [],
        "never_synced": [1, 2],
        "due": [],
        "retry_due": [3, 4, 5, 6, 7, 8],
    }

    selected = service._select_batch(candidates, summary, batch_limit=50)

    assert selected[:2] == [1, 2]
    assert not any(team_id in {3, 4, 5, 6, 7, 8} for team_id in selected)


def test_retry_delay_is_bounded_and_exponential():
    first = SquadAutoSyncService._retry_delay(1)
    third = SquadAutoSyncService._retry_delay(3)
    high = SquadAutoSyncService._retry_delay(100)

    assert first.total_seconds() <= third.total_seconds() <= high.total_seconds()


def test_daily_remaining_capacity_recalculates_for_current_window():
    now = datetime(2026, 12, 7, 12, 0, tzinfo=timezone.utc)
    candidates = [
        (
            SimpleNamespace(team_id=1),
            SimpleNamespace(
                successful_generation=2,
                last_complete_at=datetime(2026, 12, 7, 1, 0, tzinfo=timezone.utc),
            ),
        ),
        (
            SimpleNamespace(team_id=2),
            SimpleNamespace(
                successful_generation=1,
                last_complete_at=datetime(2026, 12, 6, 23, 0, tzinfo=timezone.utc),
            ),
        ),
    ]
    summary = {
        "effective_daily_target": 20,
        "operational_daily_capacity": 50,
    }
    service = SquadAutoSyncService(team_repository=FakeTeamRepository())

    remaining = asyncio.run(
        service.get_remaining_daily_capacity(
            candidates=candidates,
            summary=summary,
            now=now,
        )
    )

    assert remaining == 19


def test_success_recording_persists_success_state():
    state = SimpleNamespace(
        successful_generation=2,
        last_accepted_snapshot_digest="previous-digest",
        snapshot_digest_version=1,
        last_attempted_at=None,
        last_attempt_outcome=None,
        last_complete_at=None,
        last_complete_player_count=None,
        last_error_code="old",
        sync_status="COMMITTING",
        next_retry_at="old",
        retry_count=2,
        lease_owner="old",
        lease_expires_at="old",
        claim_token="old",
        last_error_category="old",
    )
    repository = TeamSquadSyncStateRepository()

    async def exercise():
        class FakeDB:
            async def flush(self):
                return None

        async def get_or_create(_db, _team_id):
            return state

        repository.get_or_create_for_update = get_or_create
        return await repository.record_success(
            FakeDB(),
            team_id=1,
            outcome="SUCCESS_EMPTY",
            attempted_at=datetime(2026, 12, 7, 10, 0, tzinfo=timezone.utc),
            completed_at=datetime(2026, 12, 7, 10, 1, tzinfo=timezone.utc),
            player_count=0,
        )

    result = asyncio.run(exercise())

    assert result.successful_generation == 3
    assert result.sync_status == "SUCCESS"
    assert result.last_attempt_outcome == "SUCCESS_EMPTY"
    assert result.last_error_code is None
    assert result.lease_owner is None


def test_provider_failure_classification_separates_permanent_and_retryable():
    assert SquadAutoSyncService._classify_provider_failure({
        "outcome": "FAILED",
        "http_status": 429,
    }) == (True, "HTTP_429")
    assert SquadAutoSyncService._classify_provider_failure({
        "outcome": "FAILED",
        "http_status": 401,
    }) == (False, "HTTP_4XX")
    assert SquadAutoSyncService._classify_provider_failure({
        "outcome": "FAILED",
        "http_status": 503,
    }) == (True, "HTTP_5XX")
    assert SquadAutoSyncService._classify_provider_failure({
        "outcome": "IDENTITY_ERROR",
    }) == (False, "IDENTITY_ERROR")


@pytest.mark.parametrize(
    ("snapshot", "expected"),
    [
        ({"outcome": "FAILED", "http_status": 503}, (True, "HTTP_5XX")),
        ({"outcome": "FAILED", "http_status": 502}, (True, "HTTP_5XX")),
        ({"outcome": "FAILED", "http_status": 500}, (True, "HTTP_5XX")),
        ({"outcome": "FAILED", "http_status": 401}, (False, "HTTP_4XX")),
        ({"outcome": "FAILED", "http_status": 400}, (False, "HTTP_4XX")),
        ({"outcome": "FAILED", "http_status": None}, (True, "PROVIDER_ERROR")),
        ({"outcome": "FAILED", "http_status": "503"}, (True, "PROVIDER_ERROR")),
        ({"outcome": "PARTIAL", "http_status": None}, (True, "PARTIAL")),
    ],
)
def test_http_status_classification_is_safe_for_missing_and_invalid_status(snapshot, expected):
    assert SquadAutoSyncService._classify_provider_failure(snapshot) == expected


@pytest.mark.parametrize(
    ("status", "retryable", "category"),
    [
        (429, True, "HTTP_429"),
        (503, True, "HTTP_5XX"),
        (502, True, "HTTP_5XX"),
        (401, False, "HTTP_4XX"),
        (400, False, "HTTP_4XX"),
        (None, True, "PROVIDER_ERROR"),
    ],
)
def test_record_provider_failure_persists_retry_or_permanent_state(
    monkeypatch,
    status,
    retryable,
    category,
):
    import app.services.squad_auto_sync_service as squad_module

    now = datetime(2026, 12, 7, 10, 0, tzinfo=timezone.utc)
    owner = "worker-test"
    claim_token = uuid4()
    recorded = {}

    class FakeState:
        successful_generation = 0
        retry_count = 0

    class FakeStateRepository:
        async def validate_claim(self, *_args, **_kwargs):
            return SimpleNamespace(successful_generation=0)

        async def get_by_team_id(self, *_args, **_kwargs):
            return FakeState()

        async def record_attempt(self, _db, **kwargs):
            recorded.update(kwargs)
            return SimpleNamespace(sync_status=kwargs["sync_status"])

    class FakeDB:
        async def rollback(self):
            return None

        async def commit(self):
            return None

    class FakeSession:
        async def __aenter__(self):
            return FakeDB()

        async def __aexit__(self, *_args):
            return False

    monkeypatch.setattr(
        squad_module,
        "async_session",
        lambda: FakeSession(),
    )

    service = SquadAutoSyncService(
        squad_state_repository=FakeStateRepository(),
        team_repository=FakeTeamRepository(),
    )
    snapshot = {
        "outcome": "FAILED",
        "http_status": status,
        "provider_attempt_count": 2,
        "page_count": 1,
        "retry_after": "5" if status == 429 else None,
        "error": "provider unavailable",
    }

    result = asyncio.run(
        service._record_provider_failure(
            team_id=1,
            snapshot=snapshot,
            now=now,
            owner=owner,
            claim_token=claim_token,
            expected_generation=0,
        )
    )

    assert result["success"] is False
    assert result["outcome"] == "FAILED"
    assert retryable is (recorded["sync_status"] != "FAILED")
    assert recorded["error_category"] == category
    assert recorded["provider_attempt_count"] == 2
    assert recorded["page_count"] == 1

    if status == 429:
        assert recorded["sync_status"] == "RETRY_WAIT"
        assert recorded["retry_count"] == 1
        assert recorded["next_retry_at"] == now + timedelta(seconds=5)
    elif status in {503, 502}:
        assert recorded["sync_status"] == "RETRY_WAIT"
        assert recorded["retry_count"] == 1
        assert recorded["next_retry_at"] == now + timedelta(seconds=900)
    elif retryable:
        assert recorded["sync_status"] == "RETRY_WAIT"
        assert recorded["retry_count"] == 1
    else:
        assert recorded["sync_status"] == "FAILED"
        assert recorded["next_retry_at"] is None
