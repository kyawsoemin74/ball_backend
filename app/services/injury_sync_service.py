from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from uuid import UUID, uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.injury import MatchInjurySyncState
from app.repositories.injury_repository import InjuryRepository
from app.repositories.match_repository import MatchRepository
from app.services.injury_service import InjuryIngestionResult, InjuryService
from app.services.resource_lock import run_with_resource_lock


INJURY_PROVIDER = "api-football"
INJURY_CLAIM_LEASE_DURATION = timedelta(minutes=2)
INJURY_REFRESH_MAX_ATTEMPTS = 20
INJURY_REFRESH_RETRY_DELAYS = (
    timedelta(minutes=30),
    timedelta(hours=1),
    timedelta(hours=2),
    timedelta(hours=6),
)


@dataclass(frozen=True)
class _ClaimedAttempt:
    provider_fixture_id: int
    claim_token: UUID


class InjurySyncService:
    """Write orchestration for fixture-specific Injury observations."""

    def __init__(
        self,
        injury_service: InjuryService,
        *,
        match_repository: MatchRepository | None = None,
        injury_repository: InjuryRepository | None = None,
    ) -> None:
        self.injury_service = injury_service
        self.match_repository = match_repository or MatchRepository()
        self.injury_repository = injury_repository or InjuryRepository()

    @staticmethod
    def _as_utc(value: datetime) -> datetime:
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)

    @classmethod
    def refresh_interval(cls, match_time: datetime, now: datetime) -> timedelta:
        remaining = cls._as_utc(match_time) - cls._as_utc(now)
        if remaining <= timedelta(hours=6):
            return timedelta(hours=1)
        if remaining <= timedelta(hours=24):
            return timedelta(hours=3)
        return timedelta(hours=12)

    @classmethod
    def next_refresh_at(
        cls,
        *,
        last_success_at: datetime,
        match_time: datetime,
        now: datetime,
    ) -> datetime:
        now = cls._as_utc(now)
        last_success_at = cls._as_utc(last_success_at)
        match_time = cls._as_utc(match_time)
        next_refresh = last_success_at + cls.refresh_interval(match_time, now)
        remaining = match_time - now
        boundary = None
        if remaining > timedelta(hours=24):
            boundary = match_time - timedelta(hours=24)
        elif remaining > timedelta(hours=6):
            boundary = match_time - timedelta(hours=6)
        if boundary is not None and boundary > now:
            return min(next_refresh, boundary)
        return next_refresh

    @classmethod
    def snapshot_freshness(
        cls,
        match,
        sync_state: MatchInjurySyncState | None,
        now: datetime | None = None,
    ) -> str:
        now = cls._as_utc(now or datetime.now(timezone.utc))
        if (
            sync_state is None
            or getattr(sync_state, "provider_fixture_id", None)
            != getattr(match, "provider_fixture_id", None)
            or getattr(sync_state, "last_success_at", None) is None
            or getattr(match, "match_time", None) is None
        ):
            return "not_checked"
        last_success_at = cls._as_utc(sync_state.last_success_at)
        age = now - last_success_at
        return (
            "stale"
            if age > cls.refresh_interval(match.match_time, now) * 2
            else "fresh"
        )

    @staticmethod
    def _match_uses_provider_fixture(
        match,
        provider_fixture_id: int | None,
    ) -> bool:
        current_fixture_id = getattr(match, "provider_fixture_id", None)
        return (
            str(getattr(match, "provider", "") or "").strip().lower()
            == INJURY_PROVIDER
            and isinstance(provider_fixture_id, int)
            and not isinstance(provider_fixture_id, bool)
            and provider_fixture_id > 0
            and isinstance(current_fixture_id, int)
            and not isinstance(current_fixture_id, bool)
            and current_fixture_id > 0
            and current_fixture_id == provider_fixture_id
        )

    @staticmethod
    def _is_success_for_fixture(
        sync_state: MatchInjurySyncState | None,
        provider_fixture_id: int,
    ) -> bool:
        return (
            sync_state is not None
            and sync_state.sync_status in {"SUCCESS", "SUCCESS_EMPTY"}
            and sync_state.provider_fixture_id == provider_fixture_id
        )

    @classmethod
    def _is_attempt_due(
        cls,
        sync_state: MatchInjurySyncState | None,
        match,
        provider_fixture_id: int,
        now: datetime,
    ) -> bool:
        if sync_state is None:
            return True

        sync_status = str(getattr(sync_state, "sync_status", "") or "").strip().upper()
        if sync_status in {"UNSUPPORTED", "IDENTITY_ERROR"}:
            return False

        claim_token = getattr(sync_state, "claim_token", None)
        next_eligible_at = getattr(sync_state, "next_eligible_at", None)
        now_utc = cls._as_utc(now)

        if claim_token is not None:
            if sync_status != "PENDING":
                return False
            if next_eligible_at is None:
                return True
            return cls._as_utc(next_eligible_at) <= now_utc

        if sync_state.provider_fixture_id != provider_fixture_id:
            if sync_status in {"SUCCESS", "SUCCESS_EMPTY", "FAILED"}:
                if next_eligible_at is None:
                    return False
                return cls._as_utc(next_eligible_at) <= now_utc
            if sync_status == "PENDING":
                if next_eligible_at is None:
                    return True
                return cls._as_utc(next_eligible_at) <= now_utc
            if sync_status:
                return False

        if sync_status in {"SUCCESS", "SUCCESS_EMPTY", "FAILED"}:
            if next_eligible_at is None:
                return False
            return cls._as_utc(next_eligible_at) <= now_utc

        if sync_status == "PENDING":
            if next_eligible_at is None:
                return True
            return cls._as_utc(next_eligible_at) <= now_utc

        if sync_status:
            return False

        next_eligible_at = getattr(sync_state, "next_eligible_at", None)
        return next_eligible_at is not None and cls._as_utc(next_eligible_at) <= now_utc

    async def _get_current_match(self, db: AsyncSession, local_match_id: int):
        match = await self.match_repository.get_by_id(db, local_match_id)
        refresh = getattr(db, "refresh", None)
        if match is not None and callable(refresh):
            await refresh(
                match,
                attribute_names=[
                    "provider",
                    "provider_fixture_id",
                    "status",
                    "match_time",
                ],
            )
        return match

    @staticmethod
    def _parse_retry_after(value: str | None, now: datetime) -> datetime | None:
        if not value or len(value) > 128:
            return None
        normalized = value.strip()
        if not normalized:
            return None
        if normalized.isascii() and normalized.isdecimal():
            try:
                return now + timedelta(seconds=int(normalized))
            except (OverflowError, ValueError):
                return None
        try:
            parsed = parsedate_to_datetime(normalized)
        except (TypeError, ValueError, OverflowError):
            return None
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)

    @classmethod
    def _retry_at(
        cls,
        *,
        now: datetime,
        failure_count: int,
        retry_after: str | None,
    ) -> datetime:
        delay_index = min(max(failure_count, 0), len(INJURY_REFRESH_RETRY_DELAYS) - 1)
        retry_at = now + INJURY_REFRESH_RETRY_DELAYS[delay_index]
        provider_retry_at = cls._parse_retry_after(retry_after, now)
        if provider_retry_at is not None:
            retry_at = max(retry_at, provider_retry_at)
        return retry_at

    async def _release_claim(
        self,
        db: AsyncSession,
        attempt: _ClaimedAttempt,
        local_match_id: int,
        now: datetime,
    ) -> bool:
        return await self.injury_repository.release_sync_claim(
            db,
            local_match_id=local_match_id,
            provider=INJURY_PROVIDER,
            provider_fixture_id=attempt.provider_fixture_id,
            claim_token=attempt.claim_token,
            next_eligible_at=now,
        )

    async def _persist_preparation(
        self,
        db: AsyncSession,
        local_match_id: int,
        attempt: _ClaimedAttempt,
        preparation,
    ) -> InjuryIngestionResult:
        now = datetime.now(timezone.utc)

        async def persist() -> InjuryIngestionResult:
            match = await self._get_current_match(db, local_match_id)
            if match is None:
                released = await self._release_claim(
                    db,
                    attempt,
                    local_match_id,
                    now,
                )
                if not released:
                    return InjuryIngestionResult(
                        state="stale_claim",
                        local_match_id=local_match_id,
                        provider_fixture_id=attempt.provider_fixture_id,
                        error_code="INJURY_SYNC_CLAIM_EXPIRED",
                    )
                return InjuryIngestionResult(
                    state="match_not_found",
                    local_match_id=local_match_id,
                    provider_fixture_id=attempt.provider_fixture_id,
                    error_code="MATCH_NOT_FOUND",
                )
            if not self._match_uses_provider_fixture(
                match,
                attempt.provider_fixture_id,
            ):
                released = await self._release_claim(
                    db,
                    attempt,
                    local_match_id,
                    now,
                )
                if not released:
                    return InjuryIngestionResult(
                        state="stale_claim",
                        local_match_id=local_match_id,
                        provider_fixture_id=attempt.provider_fixture_id,
                        error_code="INJURY_SYNC_CLAIM_EXPIRED",
                    )
                return InjuryIngestionResult(
                    state="identity_error",
                    local_match_id=local_match_id,
                    provider_fixture_id=attempt.provider_fixture_id,
                    error_code="MATCH_IDENTITY_CHANGED",
                )
            if str(getattr(match, "status", "") or "").strip().upper() != "NS":
                released = await self._release_claim(
                    db,
                    attempt,
                    local_match_id,
                    now,
                )
                if not released:
                    return InjuryIngestionResult(
                        state="stale_claim",
                        local_match_id=local_match_id,
                        provider_fixture_id=attempt.provider_fixture_id,
                        error_code="INJURY_SYNC_CLAIM_EXPIRED",
                    )
                return InjuryIngestionResult(
                    state="not_eligible",
                    local_match_id=local_match_id,
                    provider_fixture_id=attempt.provider_fixture_id,
                    error_code="MATCH_STATUS_NOT_ELIGIBLE",
                )

            latest_sync_state = await self.injury_repository.get_sync_state(
                db,
                local_match_id,
                INJURY_PROVIDER,
            )
            if (
                latest_sync_state is None
                or latest_sync_state.provider_fixture_id
                != attempt.provider_fixture_id
                or latest_sync_state.claim_token != attempt.claim_token
            ):
                return InjuryIngestionResult(
                    state="stale_claim",
                    local_match_id=local_match_id,
                    provider_fixture_id=attempt.provider_fixture_id,
                    error_code="INJURY_SYNC_CLAIM_EXPIRED",
                )

            if preparation.state in {"success", "success_empty"}:
                rows = preparation.rows or []
                if rows:
                    await self.injury_service.ensure_player_identities(db, rows)
                created_records = await self.injury_repository.reconcile_observations(
                    db,
                    rows,
                )
                sync_status = (
                    "SUCCESS_EMPTY"
                    if preparation.state == "success_empty"
                    else "SUCCESS"
                )
                next_eligible_at = self.next_refresh_at(
                    last_success_at=now,
                    match_time=match.match_time,
                    now=now,
                )
                completed = await self.injury_repository.complete_sync_attempt(
                    db,
                    local_match_id=local_match_id,
                    provider=INJURY_PROVIDER,
                    provider_fixture_id=attempt.provider_fixture_id,
                    claim_token=attempt.claim_token,
                    sync_status=sync_status,
                    now=now,
                    last_record_count=len(rows),
                    next_eligible_at=next_eligible_at,
                )
                if not completed:
                    return InjuryIngestionResult(
                        state="stale_claim",
                        local_match_id=local_match_id,
                        provider_fixture_id=attempt.provider_fixture_id,
                        error_code="INJURY_SYNC_CLAIM_EXPIRED",
                    )
                return InjuryIngestionResult(
                    state=preparation.state,
                    local_match_id=local_match_id,
                    provider_fixture_id=attempt.provider_fixture_id,
                    records_created=len(created_records),
                    records=created_records,
                    sync_status=sync_status,
                    provider_state=preparation.provider_state,
                    next_eligible_at=next_eligible_at,
                    freshness="fresh",
                    complete_snapshot=preparation.complete_snapshot,
                )

            failure_count = max(
                0,
                int(getattr(latest_sync_state, "consecutive_failure_count", 0) or 0),
            )
            retry_at = self._retry_at(
                now=now,
                failure_count=failure_count,
                retry_after=preparation.retry_after,
            )
            failed = await self.injury_repository.fail_sync_attempt(
                db,
                local_match_id=local_match_id,
                provider=INJURY_PROVIDER,
                provider_fixture_id=attempt.provider_fixture_id,
                claim_token=attempt.claim_token,
                now=now,
                error_category=preparation.error_code or preparation.state,
                error=preparation.error_message,
                next_eligible_at=retry_at,
            )
            if not failed:
                return InjuryIngestionResult(
                    state="stale_claim",
                    local_match_id=local_match_id,
                    provider_fixture_id=attempt.provider_fixture_id,
                    error_code="INJURY_SYNC_CLAIM_EXPIRED",
                )
            return InjuryIngestionResult(
                state=preparation.state,
                local_match_id=local_match_id,
                provider_fixture_id=attempt.provider_fixture_id,
                sync_status="FAILED",
                provider_state=preparation.provider_state,
                error_code=preparation.error_code,
                error_message=preparation.error_message,
                diagnostic=preparation.diagnostic,
                next_eligible_at=retry_at,
                freshness=self.snapshot_freshness(match, latest_sync_state, now),
                complete_snapshot=preparation.complete_snapshot,
            )

        locked, outcome = await run_with_resource_lock(
            db,
            "injury_initial",
            local_match_id,
            persist,
        )
        if not locked:
            await db.rollback()
            return InjuryIngestionResult(
                state="lock_conflict",
                local_match_id=local_match_id,
                provider_fixture_id=attempt.provider_fixture_id,
                error_code="INJURY_INITIAL_INGESTION_LOCK_CONFLICT",
            )
        if isinstance(outcome, InjuryIngestionResult) and outcome.state == "stale_claim":
            await db.rollback()
        return outcome

    async def _persist_rejection(
        self,
        db: AsyncSession,
        local_match_id: int,
        attempt: _ClaimedAttempt,
        preparation,
    ) -> InjuryIngestionResult:
        now = datetime.now(timezone.utc)

        async def release() -> InjuryIngestionResult:
            match = await self._get_current_match(db, local_match_id)
            if match is None:
                released = await self._release_claim(
                    db,
                    attempt,
                    local_match_id,
                    now,
                )
                if not released:
                    return InjuryIngestionResult(
                        state="stale_claim",
                        local_match_id=local_match_id,
                        provider_fixture_id=attempt.provider_fixture_id,
                        error_code="INJURY_SYNC_CLAIM_EXPIRED",
                    )
                return InjuryIngestionResult(
                    state="match_not_found",
                    local_match_id=local_match_id,
                    provider_fixture_id=attempt.provider_fixture_id,
                    error_code="MATCH_NOT_FOUND",
                )
            if not self._match_uses_provider_fixture(
                match,
                attempt.provider_fixture_id,
            ):
                released = await self._release_claim(
                    db,
                    attempt,
                    local_match_id,
                    now,
                )
                if not released:
                    return InjuryIngestionResult(
                        state="stale_claim",
                        local_match_id=local_match_id,
                        provider_fixture_id=attempt.provider_fixture_id,
                        error_code="INJURY_SYNC_CLAIM_EXPIRED",
                    )
                return InjuryIngestionResult(
                    state="identity_error",
                    local_match_id=local_match_id,
                    provider_fixture_id=attempt.provider_fixture_id,
                    error_code="MATCH_IDENTITY_CHANGED",
                )
            if str(getattr(match, "status", "") or "").strip().upper() != "NS":
                released = await self._release_claim(
                    db,
                    attempt,
                    local_match_id,
                    now,
                )
                if not released:
                    return InjuryIngestionResult(
                        state="stale_claim",
                        local_match_id=local_match_id,
                        provider_fixture_id=attempt.provider_fixture_id,
                        error_code="INJURY_SYNC_CLAIM_EXPIRED",
                    )
                return InjuryIngestionResult(
                    state="not_eligible",
                    local_match_id=local_match_id,
                    provider_fixture_id=attempt.provider_fixture_id,
                    error_code="MATCH_STATUS_NOT_ELIGIBLE",
                )

            latest_sync_state = await self.injury_repository.get_sync_state(
                db,
                local_match_id,
                INJURY_PROVIDER,
            )
            if (
                latest_sync_state is None
                or latest_sync_state.provider_fixture_id
                != attempt.provider_fixture_id
                or latest_sync_state.claim_token != attempt.claim_token
            ):
                return InjuryIngestionResult(
                    state="stale_claim",
                    local_match_id=local_match_id,
                    provider_fixture_id=attempt.provider_fixture_id,
                    error_code="INJURY_SYNC_CLAIM_EXPIRED",
                )
            released = await self._release_claim(
                db,
                attempt,
                local_match_id,
                now,
            )
            if not released:
                return InjuryIngestionResult(
                    state="stale_claim",
                    local_match_id=local_match_id,
                    provider_fixture_id=attempt.provider_fixture_id,
                    error_code="INJURY_SYNC_CLAIM_EXPIRED",
                )
            return InjuryIngestionResult(
                state=preparation.state,
                local_match_id=local_match_id,
                provider_fixture_id=attempt.provider_fixture_id,
                error_code=preparation.error_code,
                error_message=preparation.error_message,
                diagnostic=preparation.diagnostic,
            )

        locked, outcome = await run_with_resource_lock(
            db,
            "injury_initial",
            local_match_id,
            release,
        )
        if not locked:
            await db.rollback()
            return InjuryIngestionResult(
                state="lock_conflict",
                local_match_id=local_match_id,
                provider_fixture_id=attempt.provider_fixture_id,
                error_code="INJURY_INITIAL_INGESTION_LOCK_CONFLICT",
            )
        if isinstance(outcome, InjuryIngestionResult) and outcome.state == "stale_claim":
            await db.rollback()
        return outcome

    async def sync_initial_ingestion(
        self,
        db: AsyncSession,
        local_match_id: int,
    ) -> InjuryIngestionResult:
        if (
            isinstance(local_match_id, bool)
            or not isinstance(local_match_id, int)
            or local_match_id <= 0
        ):
            return InjuryIngestionResult(
                state="identity_error",
                local_match_id=local_match_id,
                error_code="INVALID_LOCAL_MATCH_ID",
            )

        rollback = getattr(db, "rollback", None)
        if callable(rollback):
            await rollback()

        async def claim_or_skip():
            match = await self._get_current_match(db, local_match_id)
            if match is None:
                return InjuryIngestionResult(
                    state="match_not_found",
                    local_match_id=local_match_id,
                    error_code="MATCH_NOT_FOUND",
                )
            provider_fixture_id = getattr(match, "provider_fixture_id", None)
            if not self._match_uses_provider_fixture(match, provider_fixture_id):
                return InjuryIngestionResult(
                    state="identity_error",
                    local_match_id=local_match_id,
                    provider_fixture_id=(
                        provider_fixture_id
                        if isinstance(provider_fixture_id, int)
                        and not isinstance(provider_fixture_id, bool)
                        else None
                    ),
                    error_code="INVALID_PROVIDER_FIXTURE_ID",
                )
            if str(getattr(match, "status", "") or "").strip().upper() != "NS":
                return InjuryIngestionResult(
                    state="not_eligible",
                    local_match_id=local_match_id,
                    provider_fixture_id=provider_fixture_id,
                    error_code="MATCH_STATUS_NOT_ELIGIBLE",
                )
            match_time = getattr(match, "match_time", None)
            if not isinstance(match_time, datetime):
                return InjuryIngestionResult(
                    state="identity_error",
                    local_match_id=local_match_id,
                    provider_fixture_id=provider_fixture_id,
                    error_code="INVALID_MATCH_TIME",
                )

            now = datetime.now(timezone.utc)
            sync_state = await self.injury_repository.get_sync_state(
                db,
                local_match_id,
                INJURY_PROVIDER,
            )
            due = self._is_attempt_due(
                sync_state,
                match,
                provider_fixture_id,
                now,
            )
            if not due:
                return InjuryIngestionResult(
                    state="retry_scheduled",
                    local_match_id=local_match_id,
                    provider_fixture_id=provider_fixture_id,
                    sync_status=getattr(sync_state, "sync_status", None),
                    next_eligible_at=getattr(
                        sync_state,
                        "next_eligible_at",
                        None,
                    ),
                    freshness=self.snapshot_freshness(match, sync_state, now),
                )

            claim_token = uuid4()
            claimed = await self.injury_repository.claim_sync_attempt(
                db,
                local_match_id=local_match_id,
                provider=INJURY_PROVIDER,
                provider_fixture_id=provider_fixture_id,
                claim_token=claim_token,
                now=now,
                lease_until=now + INJURY_CLAIM_LEASE_DURATION,
                eligible=True,
            )
            if not claimed:
                latest_state = await self.injury_repository.get_sync_state(
                    db,
                    local_match_id,
                    INJURY_PROVIDER,
                )
                return InjuryIngestionResult(
                    state="retry_scheduled",
                    local_match_id=local_match_id,
                    provider_fixture_id=provider_fixture_id,
                    sync_status=getattr(latest_state, "sync_status", None),
                    next_eligible_at=getattr(
                        latest_state,
                        "next_eligible_at",
                        None,
                    ),
                )
            return _ClaimedAttempt(provider_fixture_id, claim_token)

        locked, decision = await run_with_resource_lock(
            db,
            "injury_initial",
            local_match_id,
            claim_or_skip,
        )
        if not locked:
            await db.rollback()
            return InjuryIngestionResult(
                state="lock_conflict",
                local_match_id=local_match_id,
                error_code="INJURY_INITIAL_INGESTION_LOCK_CONFLICT",
            )
        if isinstance(decision, InjuryIngestionResult):
            return decision

        attempt = decision
        await db.commit()
        preparation = await self.injury_service.prepare_initial_ingestion(
            db,
            local_match_id,
            expected_provider_fixture_id=attempt.provider_fixture_id,
        )
        if preparation.state in {
            "match_not_found",
            "identity_error",
            "not_eligible",
        }:
            return await self._persist_rejection(
                db,
                local_match_id,
                attempt,
                preparation,
            )
        if preparation.provider_fixture_id != attempt.provider_fixture_id:
            preparation = preparation.__class__(
                state="identity_error",
                local_match_id=local_match_id,
                provider_fixture_id=preparation.provider_fixture_id,
                error_code="MATCH_IDENTITY_CHANGED",
            )
            return await self._persist_rejection(
                db,
                local_match_id,
                attempt,
                preparation,
            )
        return await self._persist_preparation(
            db,
            local_match_id,
            attempt,
            preparation,
        )
