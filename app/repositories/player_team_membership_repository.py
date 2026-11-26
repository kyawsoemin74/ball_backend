from datetime import datetime, timezone

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.player_team_membership import PlayerTeamMembership


class PlayerTeamMembershipRepository:
    """SQL-only persistence for Player-Team membership observations."""

    async def get_identity(
        self,
        db: AsyncSession,
        *,
        player_id: int,
        team_id: int,
        provider: str,
        valid_from: datetime | None,
    ) -> PlayerTeamMembership | None:
        query = select(PlayerTeamMembership).where(
            PlayerTeamMembership.player_id == player_id,
            PlayerTeamMembership.team_id == team_id,
            PlayerTeamMembership.provider == provider,
        )
        if valid_from is None:
            query = query.where(PlayerTeamMembership.valid_from.is_(None))
        else:
            query = query.where(PlayerTeamMembership.valid_from == valid_from)
        result = await db.execute(query)
        return result.scalar_one_or_none()

    async def get_current_membership(
        self,
        db: AsyncSession,
        *,
        player_id: int,
        provider: str,
    ) -> PlayerTeamMembership | None:
        result = await db.execute(
            select(PlayerTeamMembership)
            .where(
                PlayerTeamMembership.player_id == player_id,
                PlayerTeamMembership.provider == provider,
                PlayerTeamMembership.is_current.is_(True),
            )
            .order_by(
                PlayerTeamMembership.updated_at.desc(),
                PlayerTeamMembership.player_team_membership_id.desc(),
            )
        )
        return result.scalar_one_or_none()

    async def get_current_membership_by_team(
        self,
        db: AsyncSession,
        *,
        player_id: int,
        team_id: int,
        provider: str,
    ) -> PlayerTeamMembership | None:
        result = await db.execute(
            select(PlayerTeamMembership)
            .where(
                PlayerTeamMembership.player_id == player_id,
                PlayerTeamMembership.team_id == team_id,
                PlayerTeamMembership.provider == provider,
                PlayerTeamMembership.is_current.is_(True),
            )
            .order_by(
                PlayerTeamMembership.updated_at.desc(),
                PlayerTeamMembership.player_team_membership_id.desc(),
            )
        )
        return result.scalar_one_or_none()

    async def upsert_current_squad_membership(
        self,
        db: AsyncSession,
        *,
        player_id: int,
        team_id: int,
        provider: str,
        provider_team_id: str,
        valid_from: datetime | None = None,
    ) -> PlayerTeamMembership:
        membership = await self.get_current_membership_by_team(
            db,
            player_id=player_id,
            team_id=team_id,
            provider=provider,
        )
        if membership is None:
            timestamp = valid_from or datetime.now(timezone.utc)
            membership = PlayerTeamMembership(
                player_id=player_id,
                team_id=team_id,
                provider=provider,
                provider_team_id=provider_team_id,
                valid_from=timestamp,
                valid_to=None,
                is_current=True,
                source="squad",
            )
            db.add(membership)
        else:
            membership.provider_team_id = provider_team_id
            membership.is_current = True
            membership.valid_to = None
            membership.source = "squad"
            if membership.valid_from is None:
                membership.valid_from = valid_from or datetime.now(timezone.utc)
        await db.flush()
        return membership

    async def close_other_current_memberships(
        self,
        db: AsyncSession,
        *,
        player_id: int,
        team_id: int,
        provider: str,
    ) -> None:
        await db.execute(
            update(PlayerTeamMembership)
            .where(
                PlayerTeamMembership.player_id == player_id,
                PlayerTeamMembership.team_id != team_id,
                PlayerTeamMembership.provider == provider,
                PlayerTeamMembership.is_current.is_(True),
            )
            .values(is_current=False, valid_to=func.now(), updated_at=func.now())
        )