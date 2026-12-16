from datetime import datetime, timedelta, timezone

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.player_team_transfer_evidence import PlayerTeamTransferEvidence


PENDING = "PENDING"
CONFIRMED = "CONFIRMED"
CANCELLED = "CANCELLED"
REJECTED = "REJECTED"
TRANSFER_EVIDENCE_WINDOW = timedelta(days=7)


class PlayerTeamTransferEvidenceRepository:
    """SQL-only persistence for transfer evidence and state transitions."""

    async def get_pending(
        self,
        db: AsyncSession,
        *,
        provider: str,
        player_id: int,
    ) -> PlayerTeamTransferEvidence | None:
        result = await db.execute(
            select(PlayerTeamTransferEvidence).where(
                PlayerTeamTransferEvidence.provider == provider,
                PlayerTeamTransferEvidence.player_id == player_id,
                PlayerTeamTransferEvidence.status == PENDING,
            )
        )
        return result.scalar_one_or_none()

    async def get_by_id(
        self,
        db: AsyncSession,
        transfer_id: int,
    ) -> PlayerTeamTransferEvidence | None:
        result = await db.execute(
            select(PlayerTeamTransferEvidence).where(
                PlayerTeamTransferEvidence.transfer_id == transfer_id
            )
        )
        return result.scalar_one_or_none()

    async def create_pending(
        self,
        db: AsyncSession,
        *,
        provider: str,
        player_id: int,
        old_team_id: int | None,
        new_team_id: int | None,
        observed_at: datetime,
        team_a_first_omission_generation: int | None = None,
        team_a_confirmation_generation: int | None = None,
        team_a_last_observed_at: datetime | None = None,
        team_b_first_generation: int | None = None,
        team_b_last_generation: int | None = None,
        team_b_last_observed_at: datetime | None = None,
        old_membership_id: int | None = None,
    ) -> PlayerTeamTransferEvidence:
        expires_at = observed_at + TRANSFER_EVIDENCE_WINDOW
        table = PlayerTeamTransferEvidence.__table__
        statement = pg_insert(table).values(
            provider=provider,
            player_id=player_id,
            old_team_id=old_team_id,
            new_team_id=new_team_id,
            status=PENDING,
            first_observed_at=observed_at,
            last_observed_at=observed_at,
            expires_at=expires_at,
            team_a_first_omission_generation=team_a_first_omission_generation,
            team_a_confirmation_generation=team_a_confirmation_generation,
            team_a_last_observed_at=team_a_last_observed_at,
            team_b_first_generation=team_b_first_generation,
            team_b_last_generation=team_b_last_generation,
            team_b_last_observed_at=team_b_last_observed_at,
            old_membership_id=old_membership_id,
            created_at=observed_at,
            updated_at=observed_at,
        )
        statement = statement.on_conflict_do_update(
            index_elements=[
                table.c.provider,
                table.c.player_id,
            ],
            index_where=table.c.status == PENDING,
            set_=(
                {
                    "last_observed_at": statement.excluded.last_observed_at,
                    "expires_at": statement.excluded.expires_at,
                    "team_a_first_omission_generation": statement.excluded.team_a_first_omission_generation,
                    "team_a_confirmation_generation": statement.excluded.team_a_confirmation_generation,
                    "team_a_last_observed_at": statement.excluded.team_a_last_observed_at,
                    "team_b_first_generation": statement.excluded.team_b_first_generation,
                    "team_b_last_generation": statement.excluded.team_b_last_generation,
                    "team_b_last_observed_at": statement.excluded.team_b_last_observed_at,
                    "old_membership_id": statement.excluded.old_membership_id,
                    "updated_at": statement.excluded.updated_at,
                }
            ),
        )
        await db.execute(statement)
        evidence = await self.get_pending(db, provider=provider, player_id=player_id)
        if evidence is None:
            raise RuntimeError("Pending transfer evidence upsert failed")
        return evidence

    async def update_team_b_evidence(
        self,
        db: AsyncSession,
        *,
        evidence: PlayerTeamTransferEvidence,
        new_team_id: int,
        generation: int,
        observed_at: datetime,
    ) -> PlayerTeamTransferEvidence:
        if evidence.status != PENDING:
            raise RuntimeError("Transfer evidence is no longer pending")
        if evidence.team_b_last_generation is not None and generation < evidence.team_b_last_generation:
            return evidence
        if evidence.team_b_last_generation == generation:
            evidence.team_b_last_observed_at = observed_at
            evidence.last_observed_at = observed_at
            evidence.expires_at = observed_at + TRANSFER_EVIDENCE_WINDOW
            evidence.updated_at = observed_at
            await db.flush()
            return evidence

        evidence.new_team_id = new_team_id
        evidence.team_b_last_generation = generation
        evidence.team_b_last_observed_at = observed_at
        evidence.last_observed_at = observed_at
        evidence.expires_at = observed_at + TRANSFER_EVIDENCE_WINDOW
        if evidence.team_b_first_generation is None:
            evidence.team_b_first_generation = generation
        evidence.updated_at = observed_at
        await db.flush()
        return evidence

    async def update_team_a_omission(
        self,
        db: AsyncSession,
        *,
        evidence: PlayerTeamTransferEvidence,
        generation: int,
        observed_at: datetime,
    ) -> PlayerTeamTransferEvidence:
        if evidence.status != PENDING:
            raise RuntimeError("Transfer evidence is no longer pending")
        if evidence.team_a_last_observed_at is not None:
            last_generation = (
                evidence.team_a_confirmation_generation
                or evidence.team_a_first_omission_generation
            )
            if isinstance(last_generation, int) and generation <= last_generation:
                return evidence
        if evidence.team_a_first_omission_generation is None:
            evidence.team_a_first_omission_generation = generation
        elif evidence.team_a_confirmation_generation is None:
            if generation == evidence.team_a_first_omission_generation + 1:
                evidence.team_a_confirmation_generation = generation
            elif generation > evidence.team_a_first_omission_generation + 1:
                evidence.team_a_first_omission_generation = generation
                evidence.team_a_confirmation_generation = None

        evidence.team_a_last_observed_at = observed_at
        evidence.last_observed_at = observed_at
        evidence.expires_at = observed_at + TRANSFER_EVIDENCE_WINDOW
        evidence.updated_at = observed_at
        await db.flush()
        return evidence

    async def cancel_reappearance(
        self,
        db: AsyncSession,
        *,
        evidence: PlayerTeamTransferEvidence,
        observed_at: datetime,
        reason: str = "PLAYER_REAPPEARED_IN_TEAM_A",
    ) -> bool:
        if evidence.status != PENDING:
            return False
        evidence.status = CANCELLED
        evidence.cancelled_at = observed_at
        evidence.cancellation_reason = reason
        evidence.last_observed_at = observed_at
        evidence.updated_at = observed_at
        await db.flush()
        return True

    async def reject(
        self,
        db: AsyncSession,
        *,
        evidence: PlayerTeamTransferEvidence,
        observed_at: datetime,
        reason: str,
    ) -> bool:
        if evidence.status != PENDING:
            return False
        evidence.status = REJECTED
        evidence.rejected_at = observed_at
        evidence.rejection_reason = reason
        evidence.last_observed_at = observed_at
        evidence.updated_at = observed_at
        await db.flush()
        return True

    async def expire_due(
        self,
        db: AsyncSession,
        *,
        now: datetime,
        player_ids: list[int] | None = None,
    ) -> int:
        if player_ids is not None and not player_ids:
            return 0
        statement = (
            update(PlayerTeamTransferEvidence)
            .where(
                PlayerTeamTransferEvidence.status == PENDING,
                PlayerTeamTransferEvidence.expires_at.is_not(None),
                PlayerTeamTransferEvidence.expires_at <= now,
            )
            .values(
                status=CANCELLED,
                cancelled_at=now,
                cancellation_reason="STALE_EVIDENCE",
                updated_at=now,
            )
        )
        if player_ids is not None:
            statement = statement.where(
                PlayerTeamTransferEvidence.player_id.in_(player_ids)
            )
        result = await db.execute(statement)
        await db.flush()
        return int(result.rowcount or 0)

    async def confirm(
        self,
        db: AsyncSession,
        *,
        evidence: PlayerTeamTransferEvidence,
        confirmed_at: datetime,
        old_membership_id: int,
        new_membership_id: int,
    ) -> bool:
        if evidence.status != PENDING:
            return False
        evidence.status = CONFIRMED
        evidence.confirmed_at = confirmed_at
        evidence.old_membership_id = old_membership_id
        evidence.new_membership_id = new_membership_id
        evidence.last_observed_at = confirmed_at
        evidence.updated_at = confirmed_at
        await db.flush()
        return True
