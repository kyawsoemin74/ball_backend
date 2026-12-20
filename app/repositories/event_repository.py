from datetime import datetime, timezone
from typing import List

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.resource_lock import (
    build_resource_identity,
    try_acquire_transaction_lock,
)
from app.models.match import Match
from app.models.match_event import MatchEvent
from app.models.team import Team


class EventRepository:
    async def get_by_match_id(self, db: AsyncSession, match_id: int) -> List[MatchEvent]:
        result = await db.execute(
            select(MatchEvent).where(MatchEvent.match_id == match_id).order_by(MatchEvent.time_elapsed, MatchEvent.time_extra)
        )
        return list(result.scalars().all())

    async def delete_by_match_id(self, db: AsyncSession, match_id: int) -> None:
        await db.execute(delete(MatchEvent).where(MatchEvent.match_id == match_id))

    async def replace_match_events(self, db: AsyncSession, match_id: int, events: list[dict]) -> None:
        canonical_team_ids: list[int] = []
        for event in events:
            canonical_team_id = event.get("canonical_team_id")
            if (
                isinstance(canonical_team_id, bool)
                or not isinstance(canonical_team_id, int)
                or canonical_team_id <= 0
            ):
                raise ValueError("Event persistence requires a canonical team ID")
            canonical_team_ids.append(canonical_team_id)

        lock_identity = build_resource_identity("events", match_id)
        if not await try_acquire_transaction_lock(db, lock_identity):
            raise RuntimeError(f"Event snapshot lock unavailable for match_id={match_id}")

        match_result = await db.execute(
            select(Match)
            .where(Match.local_match_id == match_id)
            .with_for_update(read=True)
        )
        match = match_result.scalar_one_or_none()
        if match is None:
            raise ValueError(f"Cannot replace Events for missing match_id={match_id}")

        participant_ids = {
            team_id
            for team_id in (match.home_team_id, match.away_team_id)
            if team_id is not None
        }
        invalid_team_ids = sorted(set(canonical_team_ids) - participant_ids)
        if invalid_team_ids:
            raise ValueError(
                "Event Team IDs must be Match participants; "
                f"match_id={match_id}, team_ids={invalid_team_ids}"
            )

        locked_team_ids: set[int] = set()
        if canonical_team_ids:
            team_result = await db.execute(
                select(Team)
                .where(Team.team_id.in_(sorted(set(canonical_team_ids))))
                .order_by(Team.team_id.asc())
                .with_for_update(read=True)
            )
            locked_team_ids = {
                int(team.team_id) for team in team_result.scalars().all()
            }
        missing_team_ids = sorted(set(canonical_team_ids) - locked_team_ids)
        if missing_team_ids:
            raise ValueError(
                "Event Team IDs must reference existing Teams; "
                f"match_id={match_id}, team_ids={missing_team_ids}"
            )

        await self.delete_by_match_id(db, match_id)
        for event in events:
            resolved_player_id = event.get("resolved_player_id")

            db.add(MatchEvent(
                match_id=match_id,
                time_elapsed=event.get("time", {}).get("elapsed"),
                time_extra=event.get("time", {}).get("extra"),
                team_id=event["canonical_team_id"],
                team_name=event.get("team", {}).get("name"),
                player_id=resolved_player_id,
                provider_player_id=event.get("provider_player_id") or (
                    str(event.get("player", {}).get("id"))
                    if event.get("player", {}).get("id") is not None
                    else None
                ),
                player_name=event.get("player", {}).get("name"),
                assist_id=event.get("resolved_assist_id"),
                provider_assist_id=event.get("provider_assist_id") or (
                    str(event.get("assist", {}).get("id"))
                    if event.get("assist", {}).get("id") is not None
                    else None
                ),
                assist_name=event.get("assist", {}).get("name"),
                type=event.get("type"),
                detail=event.get("detail"),
                comments=event.get("comments"),
                updated_at=datetime.now(timezone.utc),
            ))
