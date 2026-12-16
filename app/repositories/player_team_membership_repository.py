from datetime import datetime, timezone

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.player import Player
from app.models.player_team_membership import PlayerTeamMembership
from app.models.team import Team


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
            .join(Player, Player.player_id == PlayerTeamMembership.player_id)
            .where(
                PlayerTeamMembership.player_id == player_id,
                PlayerTeamMembership.team_id == team_id,
                PlayerTeamMembership.provider == provider,
                Player.provider == provider,
                PlayerTeamMembership.is_current.is_(True),
            )
            .order_by(
                PlayerTeamMembership.updated_at.desc(),
                PlayerTeamMembership.player_team_membership_id.desc(),
            )
        )
        return result.scalar_one_or_none()

    async def close_current_membership(
        self,
        db: AsyncSession,
        *,
        membership: PlayerTeamMembership,
        closed_at: datetime,
        end_reason: str,
    ) -> PlayerTeamMembership:
        membership.is_current = False
        membership.valid_to = closed_at
        membership.end_reason = end_reason
        membership.updated_at = closed_at
        await db.flush()
        return membership

    async def upsert_current_squad_membership(
        self,
        db: AsyncSession,
        *,
        player_id: int,
        team_id: int,
        provider: str,
        provider_team_id: str,
        valid_from: datetime | None = None,
        shirt_number: int | None = None,
        last_observed_at: datetime | None = None,
        last_seen_generation: int | None = None,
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
                shirt_number=shirt_number,
                last_observed_at=last_observed_at or timestamp,
                last_seen_generation=last_seen_generation,
                end_reason=None,
            )
            db.add(membership)
        else:
            membership.provider_team_id = provider_team_id
            membership.is_current = True
            membership.valid_to = None
            membership.source = "squad"
            membership.shirt_number = shirt_number
            membership.last_observed_at = last_observed_at or datetime.now(timezone.utc)
            membership.last_seen_generation = last_seen_generation
            membership.end_reason = None
            if membership.valid_from is None:
                membership.valid_from = valid_from or datetime.now(timezone.utc)
        await db.flush()
        return membership

    async def get_current_memberships_for_team(
        self,
        db: AsyncSession,
        *,
        team_id: int,
        provider: str,
        player_ids: list[int] | None = None,
    ) -> list[PlayerTeamMembership]:
        statement = (
            select(PlayerTeamMembership)
            .where(
                PlayerTeamMembership.team_id == team_id,
                PlayerTeamMembership.provider == provider,
                PlayerTeamMembership.is_current.is_(True),
            )
            .order_by(PlayerTeamMembership.player_id)
        )
        if player_ids is not None:
            if not player_ids:
                return []
            statement = statement.where(PlayerTeamMembership.player_id.in_(player_ids))
        result = await db.execute(statement)
        return list(result.scalars().all())

    async def get_current_membership_player_ids_for_team(
        self,
        db: AsyncSession,
        *,
        team_id: int,
        provider: str,
    ) -> list[int]:
        result = await db.execute(
            select(PlayerTeamMembership.player_id)
            .where(
                PlayerTeamMembership.team_id == team_id,
                PlayerTeamMembership.provider == provider,
                PlayerTeamMembership.is_current.is_(True),
            )
            .order_by(PlayerTeamMembership.player_id)
        )
        return [int(player_id) for player_id in result.scalars().all()]

    async def initialize_unobserved_memberships(
        self,
        db: AsyncSession,
        *,
        team_id: int,
        provider: str,
        generation: int,
        player_ids: list[int],
    ) -> None:
        if not player_ids:
            return
        await db.execute(
            update(PlayerTeamMembership)
            .where(
                PlayerTeamMembership.team_id == team_id,
                PlayerTeamMembership.provider == provider,
                PlayerTeamMembership.is_current.is_(True),
                PlayerTeamMembership.last_seen_generation.is_(None),
                PlayerTeamMembership.player_id.in_(player_ids),
            )
            .values(last_seen_generation=generation)
        )

    async def close_memberships_missing_for_two_generations(
        self,
        db: AsyncSession,
        *,
        team_id: int,
        provider: str,
        generation: int,
        closed_at: datetime,
        locked_player_ids: list[int],
        excluded_player_ids: list[int] | None = None,
    ) -> int:
        if not locked_player_ids:
            return 0
        statement = (
            update(PlayerTeamMembership)
            .where(
                PlayerTeamMembership.team_id == team_id,
                PlayerTeamMembership.provider == provider,
                PlayerTeamMembership.is_current.is_(True),
                PlayerTeamMembership.last_seen_generation <= generation - 2,
                PlayerTeamMembership.player_id.in_(locked_player_ids),
            )
        )
        if excluded_player_ids:
            statement = statement.where(
                PlayerTeamMembership.player_id.not_in(excluded_player_ids)
            )
        statement = statement.values(
            is_current=False,
            valid_to=closed_at,
            end_reason="confirmed_squad_absence",
            updated_at=closed_at,
        )
        result = await db.execute(statement)
        return int(result.rowcount or 0)

    async def get_last_closed_membership(
        self,
        db: AsyncSession,
        *,
        player_id: int,
        provider: str,
        team_id: int,
    ) -> PlayerTeamMembership | None:
        result = await db.execute(
            select(PlayerTeamMembership)
            .where(
                PlayerTeamMembership.player_id == player_id,
                PlayerTeamMembership.provider == provider,
                PlayerTeamMembership.is_current.is_(False),
                PlayerTeamMembership.team_id == team_id,
                PlayerTeamMembership.end_reason == "confirmed_squad_absence",
            )
            .order_by(
                PlayerTeamMembership.valid_to.desc(),
                PlayerTeamMembership.player_team_membership_id.desc(),
            )
        )
        return result.scalar_one_or_none()

    async def get_current_squad_projection(
        self,
        db: AsyncSession,
        *,
        team_id: int,
        provider: str,
        generation: int,
    ) -> list[dict]:
        result = await db.execute(
            select(
                Player.player_id,
                Player.provider_id,
                Player.name,
                Player.birth_date,
                Player.nationality,
                Player.position,
                Player.photo,
                Team.name.label("team_name"),
            )
            .select_from(PlayerTeamMembership)
            .join(Player, Player.player_id == PlayerTeamMembership.player_id)
            .join(Team, Team.team_id == PlayerTeamMembership.team_id)
            .where(
                PlayerTeamMembership.team_id == team_id,
                PlayerTeamMembership.provider == provider,
                PlayerTeamMembership.is_current.is_(True),
                PlayerTeamMembership.last_seen_generation == generation,
            )
            .order_by(Player.name, Player.player_id)
        )
        return [dict(row._mapping) for row in result.all()]