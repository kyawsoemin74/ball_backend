import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.services import player_team_membership_service as membership_module
from app.services.player_sync_service import PlayerSyncService
from app.services.player_team_membership_service import (
    PlayerMembershipIdentityConflict,
    PlayerTeamMembershipService,
)


class FakeSession:
    def __init__(self):
        self.savepoint_rollbacks = 0

    @asynccontextmanager
    async def begin_nested(self):
        try:
            yield
        except BaseException:
            self.savepoint_rollbacks += 1
            raise


class FakeTeamRepository:
    async def get_by_id(self, _db, team_id):
        return SimpleNamespace(
            team_id=team_id,
            provider="api-football",
            provider_id="700",
            name="Team",
        )


class FakeMembershipRepository:
    def __init__(self):
        self.rows = {}

    async def get_current_membership(self, _db, *, player_id, provider):
        row = self.rows.get(player_id)
        return row if row and row.is_current and row.provider == provider else None

    async def get_current_membership_by_team(
        self, _db, *, player_id, team_id, provider
    ):
        row = await self.get_current_membership(
            _db, player_id=player_id, provider=provider
        )
        return row if row and row.team_id == team_id else None

    async def get_current_membership_player_ids_for_team(
        self, _db, *, team_id, provider
    ):
        return [
            row.player_id
            for row in self.rows.values()
            if row.team_id == team_id and row.provider == provider and row.is_current
        ]

    async def get_current_memberships_for_team(
        self, _db, *, team_id, provider, player_ids=None
    ):
        player_ids = None if player_ids is None else set(player_ids)
        return [
            row
            for row in self.rows.values()
            if row.team_id == team_id
            and row.provider == provider
            and row.is_current
            and (player_ids is None or row.player_id in player_ids)
        ]

    async def initialize_unobserved_memberships(
        self, _db, *, team_id, provider, generation, player_ids
    ):
        player_ids = set(player_ids)
        for row in self.rows.values():
            if (
                row.team_id == team_id
                and row.provider == provider
                and row.is_current
                and row.player_id in player_ids
                and row.last_seen_generation is None
            ):
                row.last_seen_generation = generation

    async def upsert_current_squad_membership(
        self,
        _db,
        *,
        player_id,
        team_id,
        provider,
        provider_team_id,
        valid_from=None,
        shirt_number=None,
        last_observed_at=None,
        last_seen_generation=None,
    ):
        row = self.rows.get(player_id)
        if row is None or not row.is_current:
            row = SimpleNamespace(
                player_id=player_id,
                team_id=team_id,
                provider=provider,
                provider_team_id=provider_team_id,
                valid_from=valid_from,
                is_current=True,
                end_reason=None,
            )
            self.rows[player_id] = row
        row.team_id = team_id
        row.shirt_number = shirt_number
        row.last_observed_at = last_observed_at
        row.last_seen_generation = last_seen_generation
        row.end_reason = None
        return row

    async def close_memberships_missing_for_two_generations(
        self,
        _db,
        *,
        team_id,
        provider,
        generation,
        closed_at,
        locked_player_ids,
        excluded_player_ids=None,
    ):
        locked_player_ids = set(locked_player_ids)
        excluded_player_ids = set(excluded_player_ids or ())
        closed = 0
        for row in self.rows.values():
            if (
                row.team_id == team_id
                and row.provider == provider
                and row.is_current
                and row.player_id in locked_player_ids
                and row.player_id not in excluded_player_ids
                and row.last_seen_generation <= generation - 2
            ):
                row.is_current = False
                row.valid_to = closed_at
                row.end_reason = "confirmed_squad_absence"
                closed += 1
        return closed


def _lock_membership_service(
    monkeypatch, membership_repository, evidence_repository=None
):
    monkeypatch.setattr(
        membership_module,
        "acquire_resource_lock",
        AsyncMock(return_value=object()),
    )
    monkeypatch.setattr(
        membership_module,
        "release_resource_lock",
        AsyncMock(),
    )
    return PlayerTeamMembershipService(
        team_repository=FakeTeamRepository(),
        membership_repository=membership_repository,
        evidence_repository=evidence_repository,
    )


class FakeEvidenceRepository:
    def __init__(self, evidence=None):
        self.evidence = evidence
        self.expiry_calls = []

    async def expire_due(self, _db, *, now, player_ids):
        self.expiry_calls.append((now, list(player_ids)))
        return 0

    async def get_pending(self, _db, *, provider, player_id):
        return self.evidence if self.evidence and self.evidence.status == "PENDING" else None

    async def create_pending(self, _db, **values):
        self.evidence = SimpleNamespace(
            transfer_id=1,
            status="PENDING",
            **values,
        )
        return self.evidence

    async def cancel_reappearance(self, _db, *, evidence, observed_at, reason=None):
        evidence.status = "CANCELLED"
        evidence.cancelled_at = observed_at
        evidence.cancellation_reason = reason or "PLAYER_REAPPEARED_IN_TEAM_A"
        return True


@pytest.mark.asyncio
async def test_nonadvancing_present_player_reconciles_without_moving_membership(monkeypatch):
    repository = FakeMembershipRepository()
    repository.rows[17] = SimpleNamespace(
        player_id=17,
        team_id=8,
        provider="api-football",
        is_current=True,
        last_seen_generation=1,
    )
    evidence = FakeEvidenceRepository()
    service = _lock_membership_service(monkeypatch, repository, evidence)
    observed_at = datetime.now(timezone.utc)

    result = await service.record_complete_squad(
        object(),
        team_id=7,
        provider_team_id="700",
        players=[{"player_id": 17, "provider_id": "71"}],
        generation=1,
        observed_at=observed_at,
        advance_omission_evidence=False,
    )

    assert result["created"] == result["updated"] == result["closed"] == 0
    assert repository.rows[17].is_current is True
    assert repository.rows[17].team_id == 8
    assert evidence.evidence.status == "PENDING"
    assert evidence.evidence.old_team_id == 8
    assert evidence.evidence.new_team_id == 7
    assert evidence.expiry_calls == [(observed_at, [17])]


@pytest.mark.asyncio
async def test_nonadvancing_team_a_reappearance_cancels_pending_evidence(monkeypatch):
    repository = FakeMembershipRepository()
    repository.rows[17] = SimpleNamespace(
        player_id=17,
        team_id=7,
        provider="api-football",
        is_current=True,
        last_seen_generation=1,
        shirt_number=8,
    )
    pending = SimpleNamespace(
        transfer_id=1,
        status="PENDING",
        old_team_id=7,
        new_team_id=8,
        expires_at=None,
    )
    evidence = FakeEvidenceRepository(pending)
    service = _lock_membership_service(monkeypatch, repository, evidence)

    await service.record_complete_squad(
        object(),
        team_id=7,
        provider_team_id="700",
        players=[{"player_id": 17, "provider_id": "71", "shirt_number": 9}],
        generation=1,
        observed_at=datetime.now(timezone.utc),
        advance_omission_evidence=False,
    )

    assert repository.rows[17].is_current is True
    assert repository.rows[17].team_id == 7
    assert repository.rows[17].shirt_number == 9
    assert evidence.evidence.status == "CANCELLED"
    assert evidence.evidence.cancellation_reason == "PLAYER_REAPPEARED_IN_TEAM_A"


@pytest.mark.asyncio
async def test_generic_upsert_rejects_cross_team_current_membership(monkeypatch):
    repository = FakeMembershipRepository()
    repository.rows[17] = SimpleNamespace(
        player_id=17,
        team_id=8,
        provider="api-football",
        is_current=True,
    )
    service = _lock_membership_service(monkeypatch, repository)

    with pytest.raises(PlayerMembershipIdentityConflict):
        await service._upsert_present_membership(
            object(),
            team_id=7,
            provider_team_id="700",
            player_id=17,
            shirt_number=None,
            generation=2,
            observed_at=datetime.now(timezone.utc),
            provider="api-football",
        )

    assert repository.rows[17].is_current is True
    assert repository.rows[17].team_id == 8



@pytest.mark.asyncio
async def test_two_complete_omissions_close_membership_without_transfer_label(monkeypatch):
    repository = FakeMembershipRepository()
    service = _lock_membership_service(monkeypatch, repository)
    member = {"player_id": 17, "provider_id": "71", "shirt_number": 8}

    await service.record_complete_squad(
        object(), team_id=7, provider_team_id="700", players=[member],
        generation=1, observed_at=datetime.now(timezone.utc),
    )
    first_omission = await service.record_complete_squad(
        object(), team_id=7, provider_team_id="700", players=[],
        generation=2, observed_at=datetime.now(timezone.utc),
    )
    row = repository.rows[17]
    assert first_omission["closed"] == 0
    assert row.is_current is True

    second_omission = await service.record_complete_squad(
        object(), team_id=7, provider_team_id="700", players=[],
        generation=3, observed_at=datetime.now(timezone.utc),
    )
    assert second_omission["closed"] == 1
    assert row.is_current is False
    assert row.end_reason == "confirmed_squad_absence"
    assert "transfer" not in row.end_reason


@pytest.mark.asyncio
async def test_player_returning_after_one_omission_keeps_same_current_membership(monkeypatch):
    repository = FakeMembershipRepository()
    service = _lock_membership_service(monkeypatch, repository)
    member = {"player_id": 17, "provider_id": "71", "shirt_number": 8}

    await service.record_complete_squad(
        object(), team_id=7, provider_team_id="700", players=[member],
        generation=1, observed_at=datetime.now(timezone.utc),
    )
    await service.record_complete_squad(
        object(), team_id=7, provider_team_id="700", players=[],
        generation=2, observed_at=datetime.now(timezone.utc),
    )
    returned = await service.record_complete_squad(
        object(), team_id=7, provider_team_id="700",
        players=[{**member, "shirt_number": 10}],
        generation=3, observed_at=datetime.now(timezone.utc),
    )

    assert returned["created"] == 0
    assert returned["updated"] == 1
    assert repository.rows[17].is_current is True
    assert repository.rows[17].shirt_number == 10
    assert repository.rows[17].last_seen_generation == 3


@pytest.mark.asyncio
async def test_player_observed_at_another_team_is_identity_conflict(monkeypatch):
    repository = FakeMembershipRepository()
    repository.rows[17] = SimpleNamespace(
        player_id=17,
        team_id=8,
        provider="api-football",
        is_current=True,
        last_seen_generation=1,
    )
    service = _lock_membership_service(monkeypatch, repository)

    with pytest.raises(PlayerMembershipIdentityConflict):
        await service.record_complete_squad(
            object(),
            team_id=7,
            provider_team_id="700",
            players=[{"player_id": 17, "provider_id": "71"}],
            generation=2,
            observed_at=datetime.now(timezone.utc),
        )

    assert repository.rows[17].team_id == 8
    assert repository.rows[17].is_current is True


class FakeStateRepository:
    def __init__(self, generation=0):
        self.state = SimpleNamespace(
            successful_generation=generation,
            last_accepted_snapshot_digest=None,
            snapshot_digest_version=None,
        )
        self.attempts = []
        self.successes = []

    async def get_by_team_id(self, _db, _team_id):
        return self.state

    async def get_or_create_for_update(self, _db, _team_id):
        return self.state

    async def record_attempt(self, _db, **values):
        self.attempts.append(values)
        return self.state

    async def record_success(self, _db, **values):
        self.successes.append(values)
        if values.get("advance_generation", True):
            self.state.successful_generation += 1
        self.state.last_accepted_snapshot_digest = values.get("snapshot_digest")
        self.state.snapshot_digest_version = values.get("snapshot_digest_version")
        return self.state


class FakeProvider:
    def __init__(self, result):
        self.result = result
        self.calls = 0

    async def collect_team_squad(self, _team_id):
        self.calls += 1
        return self.result


def _sync_service(snapshot, membership_service, state_repository):
    class PlayerRepository:
        async def get_by_provider_id(self, _db, _provider_id, _provider):
            return None

    service = PlayerSyncService(
        player_provider=FakeProvider(snapshot),
        player_repository=PlayerRepository(),
        membership_service=membership_service,
        team_repository=FakeTeamRepository(),
        squad_sync_state_repository=state_repository,
    )

    async def upsert(_db, player):
        return SimpleNamespace(
            player_id=int(player["provider_id"]),
            photo=player.get("photo"),
        )

    service.upsert_player = upsert
    return service


@pytest.mark.asyncio
@pytest.mark.parametrize("outcome", ["PARTIAL", "FAILED", "IDENTITY_ERROR"])
async def test_non_complete_snapshot_does_not_touch_memberships(outcome):
    class MembershipService:
        calls = 0

        async def record_complete_squad(self, *_args, **_kwargs):
            self.calls += 1

    membership = MembershipService()
    states = FakeStateRepository(generation=4)
    service = _sync_service(
        {
            "outcome": outcome,
            "team_provider_id": "700",
            "players": [],
            "error": "provider_problem",
        },
        membership,
        states,
    )

    result = await service.sync_team_squad(FakeSession(), 7)

    assert result["outcome"] == outcome
    assert membership.calls == 0
    assert states.successes == []
    assert states.state.successful_generation == 4
    assert states.attempts[-1]["outcome"] == outcome


@pytest.mark.asyncio
async def test_empty_snapshot_bootstraps_existing_generation_without_increment():
    class MembershipService:
        calls = []

        async def record_complete_squad(self, _db, **kwargs):
            assert kwargs["players"] == []
            self.calls.append(kwargs)
            return {"created": 0, "updated": 0, "closed": 0}

    states = FakeStateRepository(generation=2)
    membership = MembershipService()
    service = _sync_service(
        {
            "outcome": "SUCCESS_EMPTY",
            "team_provider_id": "700",
            "players": [],
        },
        membership,
        states,
    )

    result = await service.sync_team_squad(FakeSession(), 7)

    assert result["outcome"] == "SUCCESS_EMPTY"
    assert result["generation"] == 2
    assert states.state.successful_generation == 2
    assert states.state.last_accepted_snapshot_digest is not None
    assert states.state.snapshot_digest_version == 1
    assert states.successes[-1]["advance_generation"] is False
    assert membership.calls[-1]["advance_omission_evidence"] is False
    assert states.successes[-1]["player_count"] == 0


@pytest.mark.asyncio
async def test_identity_conflict_rolls_back_snapshot_and_does_not_advance_generation():
    class MembershipService:
        async def record_complete_squad(self, *_args, **_kwargs):
            raise PlayerMembershipIdentityConflict("other current Team")

    states = FakeStateRepository(generation=2)
    service = _sync_service(
        {
            "outcome": "SUCCESS_COMPLETE",
            "team_provider_id": "700",
            "players": [{"id": 71, "name": "Player"}],
        },
        MembershipService(),
        states,
    )
    db = FakeSession()

    result = await service.sync_team_squad(db, 7)

    assert result["outcome"] == "IDENTITY_ERROR"
    assert db.savepoint_rollbacks == 1
    assert states.successes == []
    assert states.state.successful_generation == 2
    assert states.attempts[-1]["outcome"] == "IDENTITY_ERROR"


@pytest.mark.asyncio
async def test_partial_does_not_interrupt_repeated_empty_generation():
    class MembershipService:
        generations = []

        async def record_complete_squad(self, _db, **kwargs):
            self.generations.append(kwargs["generation"])
            return {"created": 0, "updated": 0, "closed": 0}

    states = FakeStateRepository(generation=0)
    membership = MembershipService()
    service = _sync_service(
        {"outcome": "SUCCESS_EMPTY", "team_provider_id": "700", "players": []},
        membership,
        states,
    )
    first = await service.sync_team_squad(FakeSession(), 7)
    service.player_provider.result = {
        "outcome": "PARTIAL",
        "team_provider_id": "700",
        "players": [],
    }
    partial = await service.sync_team_squad(FakeSession(), 7)
    service.player_provider.result = {
        "outcome": "SUCCESS_EMPTY",
        "team_provider_id": "700",
        "players": [],
    }
    second = await service.sync_team_squad(FakeSession(), 7)

    assert first["generation"] == 1
    assert partial["outcome"] == "PARTIAL"
    assert second["generation"] == 1
    assert membership.generations == [1, 1]


@pytest.mark.asyncio
async def test_identical_complete_snapshot_does_not_advance_generation():
    class MembershipService:
        calls = []

        async def record_complete_squad(self, _db, **kwargs):
            self.calls.append(kwargs)
            return {"created": 0, "updated": 1, "closed": 0}

    states = FakeStateRepository(generation=0)
    membership = MembershipService()
    snapshot = {
        "outcome": "SUCCESS_COMPLETE",
        "team_provider_id": "700",
        "players": [
            {"id": 72, "name": "Player Two", "photo": "old"},
        ],
    }
    service = _sync_service(snapshot, membership, states)

    first = await service.sync_team_squad(FakeSession(), 7)
    service.player_provider.result = {
        "outcome": "SUCCESS_COMPLETE",
        "team_provider_id": "700",
        "players": [
            {"id": 72, "name": "Player Two", "photo": "new"},
        ],
    }
    second = await service.sync_team_squad(FakeSession(), 7)

    assert first["generation"] == 1
    assert second["generation"] == 1
    assert states.state.successful_generation == 1
    assert len(states.successes) == 2
    assert states.successes[1]["advance_generation"] is False
    assert membership.calls[1]["advance_omission_evidence"] is False


def test_squad_snapshot_digest_is_order_and_profile_independent():
    normalized_players = [
        {"provider_id": "72", "name": "Player Two", "photo": "old"},
        {"provider_id": "71", "name": "Player One", "photo": "old"},
    ]
    reordered = [
        {"provider_id": "71", "name": "Player One", "photo": "new"},
        {"provider_id": "72", "name": "Player Two", "photo": "new"},
    ]

    assert PlayerSyncService.build_squad_snapshot_digest(
        "700",
        normalized_players,
    ) == PlayerSyncService.build_squad_snapshot_digest(
        "700",
        reordered,
    )
