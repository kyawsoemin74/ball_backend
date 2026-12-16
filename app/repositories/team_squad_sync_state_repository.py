from datetime import datetime, timedelta, timezone
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.team_squad_sync_state import TeamSquadSyncState


class TeamSquadSyncStateRepository:
    """Persistence for the latest Squad snapshot generation and attempt state."""

    async def get_by_team_id(
        self,
        db: AsyncSession,
        team_id: int,
    ) -> TeamSquadSyncState | None:
        result = await db.execute(
            select(TeamSquadSyncState).where(TeamSquadSyncState.team_id == team_id)
        )
        return result.scalar_one_or_none()

    async def get_or_create_for_update(
        self,
        db: AsyncSession,
        team_id: int,
    ) -> TeamSquadSyncState:
        await db.execute(
            pg_insert(TeamSquadSyncState)
            .values(team_id=team_id, successful_generation=0)
            .on_conflict_do_nothing(index_elements=[TeamSquadSyncState.team_id])
        )
        result = await db.execute(
            select(TeamSquadSyncState)
            .where(TeamSquadSyncState.team_id == team_id)
            .with_for_update()
        )
        state = result.scalar_one_or_none()
        if state is None:
            raise RuntimeError(f"Squad sync state could not be loaded for team_id={team_id}")
        return state

    async def record_attempt(
        self,
        db: AsyncSession,
        *,
        team_id: int,
        outcome: str,
        attempted_at: datetime,
        error_code: str | None = None,
        sync_status: str | None = None,
        next_retry_at: datetime | None = None,
        retry_count: int | None = None,
        error_category: str | None = None,
        provider_attempt_count: int | None = None,
        page_count: int | None = None,
    ) -> TeamSquadSyncState:
        state = await self.get_or_create_for_update(db, team_id)
        state.last_attempted_at = attempted_at
        state.last_attempt_outcome = outcome
        state.last_error_code = error_code
        if error_category is not None:
            state.last_error_category = error_category
        if provider_attempt_count is not None:
            state.last_provider_attempt_count = provider_attempt_count
        if page_count is not None:
            state.last_page_count = page_count
        if retry_count is not None:
            state.retry_count = retry_count
        if next_retry_at is not None:
            state.next_retry_at = next_retry_at
        if sync_status is not None:
            state.sync_status = sync_status
        if sync_status in {"PENDING", "RETRY_WAIT", "FAILED", "EXHAUSTED", "SUCCESS"}:
            state.lease_owner = None
            state.lease_expires_at = None
            state.claim_token = None
        await db.flush()
        return state

    async def record_success(
        self,
        db: AsyncSession,
        *,
        team_id: int,
        outcome: str,
        attempted_at: datetime,
        completed_at: datetime,
        player_count: int,
        snapshot_digest: str | None = None,
        snapshot_digest_version: int | None = None,
        advance_generation: bool = True,
    ) -> TeamSquadSyncState:
        if outcome not in {"SUCCESS_COMPLETE", "SUCCESS_EMPTY"}:
            raise ValueError("Only complete Squad snapshots may advance generation")
        state = await self.get_or_create_for_update(db, team_id)
        if snapshot_digest is not None:
            if (
                getattr(state, "last_accepted_snapshot_digest", None) == snapshot_digest
                and getattr(state, "snapshot_digest_version", None) == snapshot_digest_version
            ):
                advance_generation = False
        if advance_generation:
            state.successful_generation += 1
        if snapshot_digest is not None:
            state.last_accepted_snapshot_digest = snapshot_digest
            state.snapshot_digest_version = snapshot_digest_version
        state.last_attempted_at = attempted_at
        state.last_attempt_outcome = outcome
        state.last_complete_at = completed_at
        state.last_complete_player_count = player_count
        state.last_error_code = None
        state.sync_status = "SUCCESS"
        state.next_retry_at = None
        state.retry_count = 0
        state.lease_owner = None
        state.lease_expires_at = None
        state.claim_token = None
        state.last_error_category = None
        await db.flush()
        return state

    async def recover_expired_leases(
        self,
        db: AsyncSession,
        *,
        now: datetime,
    ) -> int:
        result = await db.execute(
            select(TeamSquadSyncState)
            .where(TeamSquadSyncState.sync_status.in_(["CLAIMED", "RUNNING", "COMMITTING"]))
            .where(TeamSquadSyncState.lease_expires_at.is_not(None))
            .where(TeamSquadSyncState.lease_expires_at <= now)
            .with_for_update()
        )
        states = list(result.scalars().all())
        for state in states:
            state.sync_status = "PENDING"
            state.next_retry_at = None
            state.lease_owner = None
            state.lease_expires_at = None
            state.claim_token = None
        await db.flush()
        return len(states)

    async def claim_team(
        self,
        db: AsyncSession,
        *,
        team_id: int,
        owner: str,
        claim_token: UUID,
        now: datetime,
        lease_seconds: int,
    ) -> TeamSquadSyncState | None:
        await db.execute(
            pg_insert(TeamSquadSyncState)
            .values(team_id=team_id, successful_generation=0)
            .on_conflict_do_nothing(index_elements=[TeamSquadSyncState.team_id])
        )
        result = await db.execute(
            select(TeamSquadSyncState)
            .where(TeamSquadSyncState.team_id == team_id)
            .with_for_update()
        )
        state = result.scalar_one_or_none()
        if state is None:
            return None
        if state.sync_status not in {"PENDING", "RETRY_WAIT"}:
            return None
        if (
            state.sync_status == "RETRY_WAIT"
            and state.next_retry_at is not None
            and state.next_retry_at > now
        ):
            return None
        state.sync_status = "CLAIMED"
        state.lease_owner = owner
        state.lease_expires_at = now + timedelta(seconds=lease_seconds)
        state.claim_token = str(claim_token)
        await db.flush()
        return state

    async def validate_claim(
        self,
        db: AsyncSession,
        *,
        team_id: int,
        owner: str,
        claim_token: UUID,
        now: datetime,
        expected_generation: int | None = None,
    ) -> TeamSquadSyncState | None:
        result = await db.execute(
            select(TeamSquadSyncState)
            .where(TeamSquadSyncState.team_id == team_id)
            .with_for_update()
        )
        state = result.scalar_one_or_none()
        if state is None:
            return None
        if state.lease_owner != owner:
            return None
        if state.claim_token != str(claim_token):
            return None
        if state.lease_expires_at is None or state.lease_expires_at <= now:
            return None
        if (
            expected_generation is not None
            and int(state.successful_generation or 0) != expected_generation
        ):
            return None
        return state

    async def mark_running(
        self,
        db: AsyncSession,
        *,
        team_id: int,
        owner: str,
        claim_token: UUID,
    ) -> bool:
        state = await self.validate_claim(
            db,
            team_id=team_id,
            owner=owner,
            claim_token=claim_token,
            now=datetime.now(timezone.utc),
        )
        if state is None:
            return False
        state.sync_status = "RUNNING"
        await db.flush()
        return True
