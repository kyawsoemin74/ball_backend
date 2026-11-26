import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.providers.base.football_api_client import ProviderRequestDiagnostic
from app.services.injury_service import InjuryPreparationResult
from app.services.injury_sync_service import InjurySyncService


class StubDB:
    def __init__(self):
        self.commit_count = 0
        self.rollback_count = 0
        self.in_transaction = False
        self.lock_held = False

    async def commit(self):
        self.commit_count += 1
        self.in_transaction = False
        self.lock_held = False

    async def rollback(self):
        self.rollback_count += 1
        self.in_transaction = False
        self.lock_held = False


class StubMatchRepository:
    def __init__(self, match):
        self.match = match
        self.calls = 0

    async def get_by_id(self, db, local_match_id, allowed_ids=None):
        self.calls += 1
        if isinstance(self.match, list):
            return self.match[min(self.calls - 1, len(self.match) - 1)]
        return self.match


class StubInjuryRepository:
    def __init__(self, sync_state=None):
        self.sync_state = sync_state
        self.rows = []
        self.sync_calls = []
        self.create_calls = 0
        self.update_calls = 0
        self.claim_calls = []
        self.release_calls = 0

    async def get_sync_state(self, db, local_match_id, provider):
        return self.sync_state

    async def claim_sync_attempt(
        self,
        db,
        *,
        local_match_id,
        provider,
        provider_fixture_id,
        claim_token,
        now,
        lease_until,
        eligible,
    ):
        self.claim_calls.append(provider_fixture_id)
        if self.sync_state is not None:
            same_fixture = self.sync_state.provider_fixture_id == provider_fixture_id
            active_claim = (
                same_fixture
                and self.sync_state.claim_token is not None
                and self.sync_state.next_eligible_at is not None
                and self.sync_state.next_eligible_at > now
            )
            if active_claim or (same_fixture and not eligible):
                return False
            last_success_at = (
                self.sync_state.last_success_at if same_fixture else None
            )
            last_record_count = (
                self.sync_state.last_record_count if same_fixture else None
            )
            failure_count = (
                self.sync_state.consecutive_failure_count if same_fixture else 0
            )
        else:
            last_success_at = None
            last_record_count = None
            failure_count = 0

        self.sync_state = SimpleNamespace(
            local_match_id=local_match_id,
            provider=provider,
            provider_fixture_id=provider_fixture_id,
            sync_status="PENDING",
            last_attempt_at=now,
            last_success_at=last_success_at,
            last_record_count=last_record_count,
            last_error_category=None,
            last_error=None,
            next_eligible_at=lease_until,
            consecutive_failure_count=failure_count,
            claim_token=claim_token,
        )
        return True

    async def complete_sync_attempt(
        self,
        db,
        *,
        local_match_id,
        provider,
        provider_fixture_id,
        claim_token,
        sync_status,
        now,
        last_record_count,
        next_eligible_at,
    ):
        self.sync_calls.append(
            {
                "sync_status": sync_status,
                "last_record_count": last_record_count,
                "next_eligible_at": next_eligible_at,
            }
        )
        if self.sync_state.claim_token != claim_token:
            return False
        self.sync_state.sync_status = sync_status
        self.sync_state.last_attempt_at = now
        self.sync_state.last_success_at = now
        self.sync_state.last_record_count = last_record_count
        self.sync_state.last_error_category = None
        self.sync_state.last_error = None
        self.sync_state.next_eligible_at = next_eligible_at
        self.sync_state.consecutive_failure_count = 0
        self.sync_state.claim_token = None
        return True

    async def fail_sync_attempt(
        self,
        db,
        *,
        local_match_id,
        provider,
        provider_fixture_id,
        claim_token,
        now,
        error_category,
        error,
        next_eligible_at,
    ):
        self.sync_calls.append(
            {
                "sync_status": "FAILED",
                "error_category": error_category,
                "next_eligible_at": next_eligible_at,
            }
        )
        if self.sync_state.claim_token != claim_token:
            return False
        self.sync_state.sync_status = "FAILED"
        self.sync_state.last_attempt_at = now
        self.sync_state.last_error_category = error_category
        self.sync_state.last_error = error
        self.sync_state.next_eligible_at = next_eligible_at
        self.sync_state.consecutive_failure_count += 1
        self.sync_state.claim_token = None
        return True

    async def release_sync_claim(
        self,
        db,
        *,
        local_match_id,
        provider,
        provider_fixture_id,
        claim_token,
        next_eligible_at,
    ):
        if (
            self.sync_state is None
            or self.sync_state.provider_fixture_id != provider_fixture_id
            or self.sync_state.claim_token != claim_token
        ):
            return False
        self.sync_state.claim_token = None
        self.sync_state.next_eligible_at = next_eligible_at
        self.release_calls += 1
        return True

    async def update_next_eligible_at(
        self,
        db,
        *,
        local_match_id,
        provider,
        provider_fixture_id,
        next_eligible_at,
    ):
        self.sync_state.next_eligible_at = next_eligible_at
        return True

    async def reconcile_observations(self, db, rows):
        created = []
        for row in rows:
            fingerprint = row.get("record_fingerprint")
            existing = [
                stored
                for stored in self.rows
                if fingerprint is not None
                and stored.get("local_match_id") == row["local_match_id"]
                and stored.get("provider") == row["provider"]
                and stored.get("provider_fixture_id")
                == row["provider_fixture_id"]
                and stored.get("record_fingerprint") == fingerprint
            ]
            if existing:
                self.update_calls += len(existing)
                for stored in existing:
                    stored.update(row)
                continue
            self.create_calls += 1
            created.append(row)
            self.rows.append(row)
        return created


class StubInjuryService:
    def __init__(self, preparation):
        self.preparation = preparation
        self.calls = []
        self.identity_calls = []
        self.recovery_calls = []
        self.preparation_boundaries = []
        self.on_prepare = None

    async def prepare_initial_ingestion(
        self,
        db,
        local_match_id,
        *,
        expected_provider_fixture_id=None,
    ):
        self.calls.append((db, local_match_id, expected_provider_fixture_id))
        self.preparation_boundaries.append(
            (db.in_transaction, db.lock_held, db.commit_count)
        )
        if self.on_prepare is not None:
            self.on_prepare()
        return self.preparation

    async def ensure_player_identities(self, db, rows):
        self.identity_calls.append((db, rows))

    async def recover_unresolved_player_identities(
        self,
        db,
        local_match_id,
        *,
        provider="api-football",
    ):
        self.recovery_calls.append((db, local_match_id, provider))
        return 0


@pytest.fixture(autouse=True)
def acquire_test_locks(monkeypatch):
    async def acquired_lock(db, resource_type, resource_identity, operation):
        db.in_transaction = True
        db.lock_held = True
        return True, await operation()

    monkeypatch.setattr(
        "app.services.injury_sync_service.run_with_resource_lock",
        acquired_lock,
    )


def build_sync_service(*, match, preparation, sync_state=None):
    now = datetime.now(timezone.utc)
    if isinstance(match, list):
        matches = []
        for item in match:
            values = vars(item).copy()
            values.setdefault("status", "NS")
            values.setdefault("match_time", now + timedelta(hours=48))
            matches.append(SimpleNamespace(**values))
        match = matches
    else:
        values = vars(match).copy()
        values.setdefault("status", "NS")
        values.setdefault("match_time", now + timedelta(hours=48))
        match = SimpleNamespace(**values)

    match_repository = StubMatchRepository(match)
    injury_repository = StubInjuryRepository(sync_state)
    injury_service = StubInjuryService(preparation)
    sync_service = InjurySyncService(
        injury_service,
        match_repository=match_repository,
        injury_repository=injury_repository,
    )
    return (
        sync_service,
        match_repository,
        injury_repository,
        injury_service,
        StubDB(),
    )


def successful_preparation(fixture_id=9001, rows=None):
    return InjuryPreparationResult(
        state="success",
        local_match_id=501,
        provider_fixture_id=fixture_id,
        rows=rows or [],
        provider_state="success",
    )


def test_same_fixture_success_future_timestamp_blocks_without_mutation():
    now = datetime.now(timezone.utc)
    sync_state = SimpleNamespace(
        sync_status="SUCCESS",
        provider_fixture_id=9001,
        last_success_at=now,
        last_record_count=1,
        next_eligible_at=now + timedelta(hours=12),
        consecutive_failure_count=0,
        claim_token=None,
    )
    sync_service, _, injury_repository, injury_service, db = build_sync_service(
        match=SimpleNamespace(provider="api-football", provider_fixture_id=9001),
        preparation=successful_preparation(),
        sync_state=sync_state,
    )
    old_record = {
        "local_match_id": 501,
        "provider": "api-football",
        "provider_fixture_id": 9001,
        "record_fingerprint": "a" * 64,
    }
    injury_repository.rows.append(old_record)

    result = asyncio.run(sync_service.sync_initial_ingestion(db, 501))

    assert result.state == "retry_scheduled"
    assert result.sync_status == "SUCCESS"
    assert injury_service.calls == []
    assert injury_repository.rows == [old_record]
    assert injury_repository.create_calls == 0
    assert injury_service.recovery_calls == []
    assert injury_repository.sync_state.next_eligible_at == now + timedelta(hours=12)
    assert db.commit_count == 0
    assert db.rollback_count >= 1


def test_changed_fixture_after_success_ingests_without_reassigning_history():
    old_record = {
        "local_match_id": 501,
        "provider": "api-football",
        "provider_fixture_id": 9001,
        "record_fingerprint": "a" * 64,
    }
    new_record = {
        "local_match_id": 501,
        "provider": "api-football",
        "provider_fixture_id": 9002,
        "record_fingerprint": "b" * 64,
    }
    sync_state = SimpleNamespace(
        sync_status="SUCCESS",
        provider_fixture_id=9001,
        last_success_at=datetime.now(timezone.utc),
        last_record_count=1,
        next_eligible_at=datetime.now(timezone.utc) - timedelta(seconds=1),
        consecutive_failure_count=0,
        claim_token=None,
    )
    sync_service, _, injury_repository, injury_service, db = build_sync_service(
        match=SimpleNamespace(provider="api-football", provider_fixture_id=9002),
        preparation=successful_preparation(9002, [new_record]),
        sync_state=sync_state,
    )
    injury_repository.rows.append(old_record)

    result = asyncio.run(sync_service.sync_initial_ingestion(db, 501))
    repeated = asyncio.run(sync_service.sync_initial_ingestion(db, 501))

    assert result.state == "success"
    assert result.records_created == 1
    assert injury_repository.rows == [old_record, new_record]
    assert old_record["provider_fixture_id"] == 9001
    assert injury_repository.sync_state.provider_fixture_id == 9002
    assert injury_repository.sync_state.sync_status == "SUCCESS"
    assert repeated.state == "retry_scheduled"
    assert len(injury_service.calls) == 1
    assert injury_repository.create_calls == 1


def test_provider_preparation_starts_after_claim_commit_releases_lock():
    sync_service, _, _, injury_service, db = build_sync_service(
        match=SimpleNamespace(provider="api-football", provider_fixture_id=9001),
        preparation=successful_preparation(),
    )

    result = asyncio.run(sync_service.sync_initial_ingestion(db, 501))

    assert result.state == "success"
    assert injury_service.preparation_boundaries == [(False, False, 1)]


def test_kickoff_reschedule_does_not_override_future_stored_timestamp():
    now = datetime.now(timezone.utc)
    last_success_at = now - timedelta(hours=1)
    sync_state = SimpleNamespace(
        sync_status="SUCCESS",
        provider_fixture_id=9001,
        last_success_at=last_success_at,
        last_record_count=1,
        next_eligible_at=now + timedelta(hours=11),
        consecutive_failure_count=0,
        claim_token=None,
    )
    sync_service, _, injury_repository, injury_service, db = build_sync_service(
        match=SimpleNamespace(
            provider="api-football",
            provider_fixture_id=9001,
            match_time=now + timedelta(hours=20),
        ),
        preparation=successful_preparation(),
        sync_state=sync_state,
    )

    result = asyncio.run(sync_service.sync_initial_ingestion(db, 501))

    assert result.state == "retry_scheduled"
    assert injury_service.calls == []
    assert injury_repository.claim_calls == []
    assert injury_service.recovery_calls == []
    assert injury_repository.sync_state.next_eligible_at == now + timedelta(hours=11)


def test_provider_failure_on_changed_fixture_preserves_old_fixture_records():
    old_record = {
        "local_match_id": 501,
        "provider": "api-football",
        "provider_fixture_id": 9001,
        "record_fingerprint": "a" * 64,
    }
    sync_state = SimpleNamespace(
        sync_status="SUCCESS",
        provider_fixture_id=9001,
        last_success_at=datetime.now(timezone.utc),
        last_record_count=1,
        next_eligible_at=datetime.now(timezone.utc) - timedelta(seconds=1),
        consecutive_failure_count=0,
        claim_token=None,
    )
    sync_service, _, injury_repository, _, db = build_sync_service(
        match=SimpleNamespace(provider="api-football", provider_fixture_id=9002),
        preparation=InjuryPreparationResult(
            state="provider_error",
            local_match_id=501,
            provider_fixture_id=9002,
            error_code="provider_failure",
        ),
        sync_state=sync_state,
    )
    injury_repository.rows.append(old_record)

    result = asyncio.run(sync_service.sync_initial_ingestion(db, 501))

    assert result.state == "provider_error"
    assert result.sync_status == "FAILED"
    assert injury_repository.rows == [old_record]
    assert injury_repository.sync_state.provider_fixture_id == 9002
    assert injury_repository.sync_state.last_success_at is None
    assert injury_repository.sync_state.consecutive_failure_count == 1


def test_failed_sync_retries_when_due_and_success_resets_failures():
    now = datetime.now(timezone.utc)
    sync_state = SimpleNamespace(
        sync_status="FAILED",
        provider_fixture_id=9001,
        last_success_at=None,
        last_record_count=None,
        next_eligible_at=now - timedelta(seconds=1),
        consecutive_failure_count=1,
        claim_token=None,
    )
    sync_service, _, injury_repository, injury_service, db = build_sync_service(
        match=SimpleNamespace(provider="api-football", provider_fixture_id=9001),
        preparation=successful_preparation(),
        sync_state=sync_state,
    )

    result = asyncio.run(sync_service.sync_initial_ingestion(db, 501))

    assert result.state == "success"
    assert len(injury_service.calls) == 1
    assert injury_repository.sync_state.sync_status == "SUCCESS"
    assert injury_repository.sync_state.consecutive_failure_count == 0


def test_same_fixture_failure_preserves_success_time_and_schedules_retry():
    now = datetime.now(timezone.utc)
    previous_success = now - timedelta(hours=25)
    sync_state = SimpleNamespace(
        sync_status="SUCCESS",
        provider_fixture_id=9001,
        last_success_at=previous_success,
        last_record_count=2,
        next_eligible_at=now - timedelta(seconds=1),
        consecutive_failure_count=0,
        claim_token=None,
    )
    sync_service, _, injury_repository, _, db = build_sync_service(
        match=SimpleNamespace(provider="api-football", provider_fixture_id=9001),
        preparation=InjuryPreparationResult(
            state="provider_error",
            local_match_id=501,
            provider_fixture_id=9001,
            error_code="rate_limit",
            retry_after="3600",
        ),
        sync_state=sync_state,
    )

    result = asyncio.run(sync_service.sync_initial_ingestion(db, 501))

    assert result.state == "provider_error"
    assert result.sync_status == "FAILED"
    assert injury_repository.sync_state.last_success_at == previous_success
    assert injury_repository.sync_state.last_record_count == 2
    assert injury_repository.sync_state.consecutive_failure_count == 1
    assert result.next_eligible_at >= datetime.now(timezone.utc) + timedelta(
        minutes=59
    )


def test_success_empty_is_persisted_without_deleting_old_observations():
    old_record = {
        "local_match_id": 501,
        "provider": "api-football",
        "provider_fixture_id": 9001,
        "record_fingerprint": "a" * 64,
    }
    sync_service, _, injury_repository, _, db = build_sync_service(
        match=SimpleNamespace(provider="api-football", provider_fixture_id=9001),
        preparation=InjuryPreparationResult(
            state="success_empty",
            local_match_id=501,
            provider_fixture_id=9001,
            provider_state="empty",
            complete_snapshot="unknown",
        ),
    )
    injury_repository.rows.append(old_record)

    result = asyncio.run(sync_service.sync_initial_ingestion(db, 501))

    assert result.state == "success_empty"
    assert result.sync_status == "SUCCESS_EMPTY"
    assert result.complete_snapshot == "unknown"
    assert injury_repository.sync_state.last_record_count == 0
    assert injury_repository.sync_state.consecutive_failure_count == 0
    assert injury_repository.rows == [old_record]
    assert injury_repository.create_calls == 0


def test_exact_fingerprint_refresh_updates_observation_without_duplicate():
    now = datetime.now(timezone.utc)
    existing = {
        "local_match_id": 501,
        "provider": "api-football",
        "provider_fixture_id": 9001,
        "record_fingerprint": "a" * 64,
        "last_seen_at": now - timedelta(hours=13),
    }
    sync_state = SimpleNamespace(
        sync_status="SUCCESS",
        provider_fixture_id=9001,
        last_success_at=now - timedelta(hours=13),
        last_record_count=1,
        next_eligible_at=now - timedelta(hours=1),
        consecutive_failure_count=0,
        claim_token=None,
    )
    row = {
        "local_match_id": 501,
        "provider": "api-football",
        "provider_fixture_id": 9001,
        "record_fingerprint": "a" * 64,
        "last_seen_at": now,
        "provider_reason_raw": "Updated provider text",
    }
    sync_service, _, injury_repository, _, db = build_sync_service(
        match=SimpleNamespace(provider="api-football", provider_fixture_id=9001),
        preparation=successful_preparation(rows=[row]),
        sync_state=sync_state,
    )
    injury_repository.rows.append(existing)

    result = asyncio.run(sync_service.sync_initial_ingestion(db, 501))

    assert result.state == "success"
    assert result.records_created == 0
    assert injury_repository.create_calls == 0
    assert injury_repository.update_calls == 1
    assert len(injury_repository.rows) == 1
    assert existing["provider_reason_raw"] == "Updated provider text"


def test_fixture_identity_change_during_provider_call_releases_claim():
    first_match = SimpleNamespace(
        provider="api-football",
        provider_fixture_id=9001,
        status="NS",
        match_time=datetime.now(timezone.utc) + timedelta(hours=48),
    )
    changed_match = SimpleNamespace(
        provider="api-football",
        provider_fixture_id=9002,
        status="NS",
        match_time=datetime.now(timezone.utc) + timedelta(hours=48),
    )
    sync_service, _, injury_repository, _, db = build_sync_service(
        match=[first_match, changed_match],
        preparation=successful_preparation(9001, [{"record_fingerprint": "a" * 64}]),
    )

    result = asyncio.run(sync_service.sync_initial_ingestion(db, 501))

    assert result.state == "identity_error"
    assert result.error_code == "MATCH_IDENTITY_CHANGED"
    assert injury_repository.rows == []
    assert injury_repository.sync_state.claim_token is None
    assert injury_repository.release_calls == 1


def test_stale_claim_cannot_persist_provider_rows():
    repository = StubInjuryRepository()
    preparation = successful_preparation(
        rows=[
            {
                "local_match_id": 501,
                "provider": "api-football",
                "provider_fixture_id": 9001,
                "record_fingerprint": "a" * 64,
            }
        ]
    )
    sync_service, _, injury_repository, injury_service, db = build_sync_service(
        match=SimpleNamespace(provider="api-football", provider_fixture_id=9001),
        preparation=preparation,
        sync_state=None,
    )

    def replace_claim():
        injury_repository.sync_state.claim_token = uuid4()

    injury_service.on_prepare = replace_claim

    result = asyncio.run(sync_service.sync_initial_ingestion(db, 501))

    assert result.state == "stale_claim"
    assert injury_repository.rows == []
    assert injury_repository.create_calls == 0
    assert db.rollback_count > 0


def test_non_ns_match_does_not_claim_or_request_provider():
    sync_service, _, injury_repository, injury_service, db = build_sync_service(
        match=SimpleNamespace(
            provider="api-football",
            provider_fixture_id=9001,
            status="FT",
        ),
        preparation=successful_preparation(),
    )

    result = asyncio.run(sync_service.sync_initial_ingestion(db, 501))

    assert result.state == "not_eligible"
    assert injury_repository.claim_calls == []
    assert injury_service.calls == []


def test_failed_sync_before_retry_time_is_not_requested_again():
    now = datetime.now(timezone.utc)
    sync_state = SimpleNamespace(
        sync_status="FAILED",
        provider_fixture_id=9001,
        last_success_at=None,
        last_record_count=None,
        next_eligible_at=now + timedelta(minutes=30),
        consecutive_failure_count=1,
        claim_token=None,
    )
    sync_service, _, injury_repository, injury_service, db = build_sync_service(
        match=SimpleNamespace(provider="api-football", provider_fixture_id=9001),
        preparation=successful_preparation(),
        sync_state=sync_state,
    )

    result = asyncio.run(sync_service.sync_initial_ingestion(db, 501))

    assert result.state == "retry_scheduled"
    assert injury_service.calls == []
    assert injury_repository.claim_calls == []


@pytest.mark.parametrize(
    ("sync_status", "next_eligible_at"),
    [
        ("FAILED", None),
        ("SUCCESS", None),
        ("SUCCESS_EMPTY", None),
        ("SUCCESS", datetime.now(timezone.utc) + timedelta(minutes=30)),
        ("SUCCESS_EMPTY", datetime.now(timezone.utc) + timedelta(minutes=30)),
        ("UNSUPPORTED", datetime.now(timezone.utc) - timedelta(seconds=1)),
        ("IDENTITY_ERROR", datetime.now(timezone.utc) - timedelta(seconds=1)),
    ],
)
def test_invalid_sync_states_do_not_claim_or_request_provider(sync_status, next_eligible_at):
    sync_state = SimpleNamespace(
        sync_status=sync_status,
        provider_fixture_id=9001,
        last_success_at=None,
        last_record_count=None,
        next_eligible_at=next_eligible_at,
        consecutive_failure_count=0,
        claim_token=None,
    )
    sync_service, _, injury_repository, injury_service, db = build_sync_service(
        match=SimpleNamespace(provider="api-football", provider_fixture_id=9001),
        preparation=successful_preparation(),
        sync_state=sync_state,
    )

    result = asyncio.run(sync_service.sync_initial_ingestion(db, 501))

    assert result.state == "retry_scheduled"
    assert injury_repository.claim_calls == []
    assert injury_service.calls == []
    assert injury_service.recovery_calls == []
    assert injury_service.identity_calls == []
    assert injury_repository.create_calls == 0
    assert injury_repository.update_calls == 0
    assert sync_state.next_eligible_at == next_eligible_at
    assert sync_state.sync_status == sync_status


@pytest.mark.parametrize(
    ("sync_status", "next_eligible_at"),
    [
        ("FAILED", None),
        ("SUCCESS", None),
        ("SUCCESS_EMPTY", None),
        ("UNSUPPORTED", datetime.now(timezone.utc) - timedelta(seconds=1)),
        ("IDENTITY_ERROR", datetime.now(timezone.utc) - timedelta(seconds=1)),
    ],
)
def test_fixture_change_does_not_bypass_invalid_sync_state(sync_status, next_eligible_at):
    sync_state = SimpleNamespace(
        sync_status=sync_status,
        provider_fixture_id=9001,
        last_success_at=None,
        last_record_count=None,
        next_eligible_at=next_eligible_at,
        consecutive_failure_count=0,
        claim_token=None,
    )
    sync_service, _, injury_repository, injury_service, db = build_sync_service(
        match=SimpleNamespace(provider="api-football", provider_fixture_id=9002),
        preparation=successful_preparation(9002),
        sync_state=sync_state,
    )

    result = asyncio.run(sync_service.sync_initial_ingestion(db, 501))

    assert result.state == "retry_scheduled"
    assert injury_repository.claim_calls == []
    assert injury_service.calls == []
    assert sync_state.provider_fixture_id == 9001


def test_active_pending_claim_blocks_duplicate_processing():
    now = datetime.now(timezone.utc)
    sync_state = SimpleNamespace(
        sync_status="PENDING",
        provider_fixture_id=9001,
        last_success_at=None,
        last_record_count=None,
        next_eligible_at=now + timedelta(minutes=1),
        consecutive_failure_count=0,
        claim_token=uuid4(),
    )
    sync_service, _, injury_repository, injury_service, db = build_sync_service(
        match=SimpleNamespace(provider="api-football", provider_fixture_id=9001),
        preparation=successful_preparation(),
        sync_state=sync_state,
    )

    result = asyncio.run(sync_service.sync_initial_ingestion(db, 501))

    assert result.state == "retry_scheduled"
    assert injury_repository.claim_calls == []
    assert injury_service.calls == []
    assert injury_service.recovery_calls == []


def test_refresh_cadence_and_staleness_boundaries():
    now = datetime.now(timezone.utc)
    assert InjurySyncService.refresh_interval(
        now + timedelta(hours=48),
        now,
    ) == timedelta(hours=12)
    assert InjurySyncService.refresh_interval(
        now + timedelta(hours=24),
        now,
    ) == timedelta(hours=3)
    assert InjurySyncService.refresh_interval(
        now + timedelta(hours=6),
        now,
    ) == timedelta(hours=1)
    assert InjurySyncService.next_refresh_at(
        last_success_at=now,
        match_time=now + timedelta(hours=30),
        now=now,
    ) == now + timedelta(hours=6)

    match = SimpleNamespace(
        provider_fixture_id=9001,
        match_time=now + timedelta(hours=48),
    )
    state = SimpleNamespace(
        provider_fixture_id=9001,
        last_success_at=now - timedelta(hours=24),
    )
    assert InjurySyncService.snapshot_freshness(match, state, now) == "fresh"
    state.last_success_at = now - timedelta(hours=24, seconds=1)
    assert InjurySyncService.snapshot_freshness(match, state, now) == "stale"


@pytest.mark.parametrize(
    "failure_count,expected_delay",
    [
        (0, timedelta(minutes=30)),
        (1, timedelta(hours=1)),
        (2, timedelta(hours=2)),
        (3, timedelta(hours=6)),
        (10, timedelta(hours=6)),
    ],
)
def test_failure_retry_backoff_is_bounded(failure_count, expected_delay):
    now = datetime.now(timezone.utc)

    retry_at = InjurySyncService._retry_at(
        now=now,
        failure_count=failure_count,
        retry_after=None,
    )

    assert retry_at == now + expected_delay


def test_provider_diagnostic_survives_sync_orchestration():
    diagnostic = ProviderRequestDiagnostic(
        endpoint="https://v3.football.api-sports.io/injuries",
        http_status=None,
        duration_ms=10.0,
        api_key_configured=True,
        failure_category="transport_error",
        exception_type="ConnectError",
        exception_message="connection failed",
    )
    sync_service, _, _, _, db = build_sync_service(
        match=SimpleNamespace(provider="api-football", provider_fixture_id=9001),
        preparation=InjuryPreparationResult(
            state="provider_error",
            local_match_id=501,
            provider_fixture_id=9001,
            error_message="connection failed",
            diagnostic=diagnostic,
        ),
    )

    result = asyncio.run(sync_service.sync_initial_ingestion(db, 501))

    assert result.state == "provider_error"
    assert result.diagnostic is diagnostic
