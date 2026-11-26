from contextlib import asynccontextmanager
from collections.abc import AsyncIterator
from datetime import datetime, timezone
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories.player_repository import PlayerRepository
from app.repositories.player_team_membership_repository import PlayerTeamMembershipRepository
from app.repositories.team_repository import TeamRepository
from app.services.resource_lock import acquire_resource_lock, release_resource_lock


@asynccontextmanager
async def _membership_transition_scope(db: AsyncSession) -> AsyncIterator[None]:
    begin_nested = getattr(db, "begin_nested", None)
    if callable(begin_nested):
        async with begin_nested():
            yield
    else:
        yield


class PlayerTeamMembershipService:
    """Write orchestration for authoritative current squad membership."""

    def __init__(
        self,
        player_repository: PlayerRepository | None = None,
        team_repository: TeamRepository | None = None,
        membership_repository: PlayerTeamMembershipRepository | None = None,
    ) -> None:
        self.player_repository = player_repository or PlayerRepository()
        self.team_repository = team_repository or TeamRepository()
        self.membership_repository = membership_repository or PlayerTeamMembershipRepository()

    async def record_current_squad(
        self,
        db: AsyncSession,
        *,
        provider_team_id: int | str,
        provider_player_ids: list[str],
        provider: str = "api-football",
    ) -> dict[str, Any]:
        provider_team_id = str(provider_team_id)
        team = await self.team_repository.find_by_provider_identity(
            db, provider, provider_team_id
        )
        if team is None:
            return {
                "success": False,
                "reason": "team_master_not_found",
                "created": 0,
                "skipped": len(provider_player_ids),
            }

        created = 0
        skipped = 0
        for provider_player_id in provider_player_ids:
            if not provider_player_id:
                skipped += 1
                continue
            player = await self.player_repository.get_by_provider_id(
                db, str(provider_player_id), provider
            )
            if player is None:
                skipped += 1
                continue

            lock = await acquire_resource_lock(
                db,
                "player",
                f"{provider}:{player.player_id}",
                blocking=True,
            )
            if lock is None:
                skipped += 1
                continue
            try:
                async with _membership_transition_scope(db):
                    current_membership = await self.membership_repository.get_current_membership(
                        db,
                        player_id=player.player_id,
                        provider=provider,
                    )
                    target_membership = await self.membership_repository.get_current_membership_by_team(
                        db,
                        player_id=player.player_id,
                        team_id=team.team_id,
                        provider=provider,
                    )

                    if target_membership is not None:
                        continue

                    if current_membership is not None and current_membership.team_id != team.team_id:
                        await self.membership_repository.close_other_current_memberships(
                            db,
                            player_id=player.player_id,
                            team_id=team.team_id,
                            provider=provider,
                        )

                    timestamp = datetime.now(timezone.utc)
                    await self.membership_repository.upsert_current_squad_membership(
                        db,
                        player_id=player.player_id,
                        team_id=team.team_id,
                        provider=provider,
                        provider_team_id=provider_team_id,
                        valid_from=timestamp,
                    )
                created += 1
            finally:
                await release_resource_lock(lock)

        return {
            "success": True,
            "team_id": team.team_id,
            "created": created,
            "skipped": skipped,
        }