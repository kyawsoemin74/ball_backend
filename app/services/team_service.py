import logging
from datetime import datetime
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.cache import make_cache_key
from app.core.config import settings
from app.models.match import Match
from app.repositories.player_team_membership_repository import PlayerTeamMembershipRepository
from app.repositories.team_squad_sync_state_repository import TeamSquadSyncStateRepository
from app.providers.team_provider import TeamProvider
from app.repositories.team_repository import TeamRepository
from app.services.base.football_client import FootballAPIClient
from app.services.cache_service import CacheService
from app.services.team_sync_service import TeamSyncService

logger = logging.getLogger(__name__)


class TeamService:
    def __init__(
        self,
        client: FootballAPIClient,
        cache_service: CacheService | None = None,
        team_provider: TeamProvider | None = None,
    ) -> None:
        self.team_provider = team_provider or TeamProvider(client)
        self.cache_service = cache_service or CacheService()
        self._team_repository = TeamRepository()
        self._membership_repository = PlayerTeamMembershipRepository()
        self._squad_sync_state_repository = TeamSquadSyncStateRepository()
        self.team_sync_service = TeamSyncService(
            cache_service=self.cache_service,
            team_repository=self._team_repository,
            team_provider=self.team_provider,
        )
        self._team_sync_ensure_impl = self.team_sync_service.ensure_teams_exist
        self._team_sync_upsert_impl = self.team_sync_service.upsert_team
        self.team_sync_service.ensure_teams_exist = self._ensure_teams_exist_bridge
        self.team_sync_service.upsert_team = self._upsert_team_bridge

    @property
    def team_repository(self):
        return self._team_repository

    @team_repository.setter
    def team_repository(self, value):
        self._team_repository = value
        self.team_sync_service.team_repository = value

    async def _ensure_teams_exist_bridge(self, db: AsyncSession, teams_data: list[dict]) -> dict:
        # Compatibility hook: preserve TeamService subclass interception.
        return await self.ensure_teams_exist(db, teams_data)

    async def _upsert_team_bridge(
        self,
        db: AsyncSession,
        team_data: dict,
        *,
        provider_id: str | int | None = None,
    ):
        # Compatibility hook: preserve TeamService subclass interception.
        return await self.upsert_team(db, team_data, provider_id=provider_id)

    @staticmethod
    def _normalize_fixture_result(fixture: dict, team_id: int) -> Optional[str]:
        try:
            home_id = int(fixture.get("teams", {}).get("home", {}).get("id") or 0)
            away_id = int(fixture.get("teams", {}).get("away", {}).get("id") or 0)
            home_score = int(fixture.get("goals", {}).get("home") or 0)
            away_score = int(fixture.get("goals", {}).get("away") or 0)
        except (TypeError, ValueError):
            return None

        if fixture.get("fixture", {}).get("status", {}).get("short") not in {"FT", "AET", "PEN"}:
            return None

        if team_id == home_id:
            return "W" if home_score > away_score else "D" if home_score == away_score else "L"
        if team_id == away_id:
            return "W" if away_score > home_score else "D" if home_score == away_score else "L"
        return None

    @staticmethod
    def _normalize_fixture_item(fixture: dict, team_id: int) -> dict[str, Any]:
        info = fixture.get("fixture", {}) or {}
        league = fixture.get("league", {}) or {}
        teams = fixture.get("teams", {}) or {}
        goals = fixture.get("goals", {}) or {}
        return {
            "match_id": info.get("id"),
            "date": info.get("date"),
            "league_id": league.get("id"),
            "league_name": league.get("name"),
            "home_team_id": teams.get("home", {}).get("id"),
            "home_team": teams.get("home", {}).get("name"),
            "away_team_id": teams.get("away", {}).get("id"),
            "away_team": teams.get("away", {}).get("name"),
            "home_score": goals.get("home"),
            "away_score": goals.get("away"),
            "status": info.get("status", {}).get("short"),
            "result": TeamService._normalize_fixture_result(fixture, team_id),
        }

    async def get_team_details(self, db: AsyncSession, team_id: int) -> Optional[dict]:
        team = await self.team_repository.get_by_id(db, team_id)
        if team is None or getattr(team, "provider_id", None) is None:
            return None
        return await self.team_provider.get_team_details(int(team.provider_id))

    @staticmethod
    def _normalize_db_fixture_item(match: Match, team_id: int) -> dict[str, Any]:
        home_team_id = getattr(match, "home_team_id", None)
        away_team_id = getattr(match, "away_team_id", None)
        home_score = getattr(match, "home_score", None)
        away_score = getattr(match, "away_score", None)
        status = getattr(match, "status", None)
        match_time = getattr(match, "match_time", None)
        if hasattr(match_time, "isoformat"):
            match_time_value = match_time.isoformat()
        else:
            match_time_value = match_time

        result = None
        if status in {"FT", "AET", "PEN"}:
            if team_id == home_team_id:
                if home_score > away_score:
                    result = "W"
                elif home_score == away_score:
                    result = "D"
                else:
                    result = "L"
            elif team_id == away_team_id:
                if away_score > home_score:
                    result = "W"
                elif home_score == away_score:
                    result = "D"
                else:
                    result = "L"

        return {
            "match_id": getattr(match, "match_id", None),
            "date": match_time_value,
            "league_id": getattr(match, "league_id", None),
            "league_name": getattr(match, "league_name", None),
            "home_team_id": home_team_id,
            "home_team": getattr(match, "home_team", None),
            "away_team_id": away_team_id,
            "away_team": getattr(match, "away_team", None),
            "home_score": home_score,
            "away_score": away_score,
            "status": status,
            "result": result,
        }

    async def get_cached_team_fixtures(self, db: AsyncSession, team_id: int) -> Optional[dict]:
        cache_key = make_cache_key("team", team_id, "fixtures")
        cached = await self.cache_service.get_json(cache_key)
        if cached is not None:
            return cached

        recent_query = (
            select(Match)
            .where((Match.home_team_id == team_id) | (Match.away_team_id == team_id))
            .where(Match.status.in_(["FT", "AET", "PEN"]))
            .order_by(Match.match_time.desc())
            .limit(10)
        )
        upcoming_query = (
            select(Match)
            .where((Match.home_team_id == team_id) | (Match.away_team_id == team_id))
            .where(Match.status == "NS")
            .order_by(Match.match_time.asc())
            .limit(10)
        )

        recent_result = await db.execute(recent_query)
        upcoming_result = await db.execute(upcoming_query)

        recent = [self._normalize_db_fixture_item(item, team_id) for item in recent_result.scalars().all()]
        upcoming = [self._normalize_db_fixture_item(item, team_id) for item in upcoming_result.scalars().all()]

        payload = {"team_id": team_id, "recent": recent, "upcoming": upcoming}
        await self.cache_service.set_json(cache_key, payload, settings.REDIS_TTL_TEAM_FIXTURES)
        return payload

    async def get_cached_team_squad(self, db: AsyncSession, team_id: int) -> Optional[dict]:
        cache_key = make_cache_key("team", team_id, "squad")
        try:
            cached = await self.cache_service.get_json(cache_key)
        except Exception:
            logger.warning(
                "SQUAD_CACHE_READ_FAILED_FALLING_BACK_TO_DATABASE",
                extra={"team_id": team_id, "cache_key": cache_key},
                exc_info=True,
            )
            cached = None
        if (
            isinstance(cached, dict)
            and cached.get("_cache_source") == "postgres_squad_v1"
            and isinstance(cached.get("payload"), dict)
        ):
            return cached["payload"]

        team = await self.team_repository.get_by_id(db, team_id)
        if team is None:
            return None

        state = await self._squad_sync_state_repository.get_by_team_id(db, team_id)
        if (
            state is None
            or state.last_complete_at is None
            or state.successful_generation <= 0
        ):
            return {"error": "squad_not_synced", "team_id": team_id}
        projection = await self._membership_repository.get_current_squad_projection(
            db,
            team_id=team_id,
            provider=team.provider,
            generation=state.successful_generation,
        )
        players = []
        for row in projection:
            try:
                legacy_player_id = int(row["provider_id"])
            except (TypeError, ValueError):
                legacy_player_id = None
            players.append({
                "player_id": legacy_player_id,
                "provider_player_id": str(row["provider_id"]),
                "local_player_id": row["player_id"],
                "player_name": row["name"],
                "age": self._age_from_birth_date(row["birth_date"]),
                "nationality": row["nationality"],
                "position": row["position"],
                "photo": row["photo"],
            })
        payload = {
            "team_id": team_id,
            "team_name": team.name,
            "players": players,
        }
        try:
            await self.cache_service.set_json(
                cache_key,
                {"_cache_source": "postgres_squad_v1", "payload": payload},
                settings.REDIS_TTL_TEAM_SQUAD,
            )
        except Exception:
            logger.warning(
                "SQUAD_CACHE_WRITE_FAILED",
                extra={"team_id": team_id, "cache_key": cache_key},
                exc_info=True,
            )
        return payload

    @staticmethod
    def _age_from_birth_date(birth_date) -> int | None:
        if birth_date is None:
            return None
        birth = birth_date.date() if hasattr(birth_date, "date") else birth_date
        today = datetime.now().date()
        return today.year - birth.year - ((today.month, today.day) < (birth.month, birth.day))

    async def get_cached_team_statistics(self, db: AsyncSession, team_id: int, league_id: int, season: int) -> Optional[dict]:
        from app.cache import make_cache_key

        cache_key = make_cache_key("team", team_id, "statistics", league_id, season)
        cached = await self.cache_service.get_json(cache_key)
        if cached is not None:
            return cached

        team = await self.team_repository.get_by_id(db, team_id)
        provider_id = getattr(team, "provider_id", None) if team is not None else None
        if provider_id is None:
            return {"error": "Team identity not found"}

        result = await self.team_provider.get_team_statistics(int(provider_id), league_id, season)
        if not result or "response" not in result or not result["response"]:
            return {"error": "Statistics not found"}

        stats = result["response"]
        if isinstance(stats, list):
            stats = stats[0] if stats else {}

        goals_for = stats.get("goals", {}).get("for", {}).get("total", {}).get("total")
        goals_against = stats.get("goals", {}).get("against", {}).get("total", {}).get("total")
        average_goals_scored = stats.get("goals", {}).get("for", {}).get("average", {}).get("total")
        average_goals_conceded = stats.get("goals", {}).get("against", {}).get("average", {}).get("total")

        payload = {
            "team_id": team_id,
            "league_id": league_id,
            "season": season,
            "played": stats.get("games", {}).get("played"),
            "wins": stats.get("games", {}).get("wins"),
            "draws": stats.get("games", {}).get("draws"),
            "losses": stats.get("games", {}).get("loses"),
            "goals_for": int(goals_for) if goals_for is not None else None,
            "goals_against": int(goals_against) if goals_against is not None else None,
            "clean_sheets": stats.get("clean_sheet", {}).get("home") if isinstance(stats.get("clean_sheet"), dict) else None,
            "failed_to_score": stats.get("failed_to_score", {}).get("home") if isinstance(stats.get("failed_to_score"), dict) else None,
            "average_goals_scored": float(average_goals_scored) if average_goals_scored is not None else None,
            "average_goals_conceded": float(average_goals_conceded) if average_goals_conceded is not None else None,
        }
        await self.cache_service.set_json(cache_key, payload, settings.REDIS_TTL_TEAM_STATISTICS)
        return payload

    async def ensure_teams_exist(self, db: AsyncSession, teams_data: list[dict]) -> dict:
        return await self._team_sync_ensure_impl(db, teams_data)

    async def resolve_provider_teams(self, db: AsyncSession, teams_data: list[dict]) -> dict:
        return await self.team_sync_service.resolve_provider_teams(db, teams_data)

    async def resolve_provider_team_identity(
        self,
        db: AsyncSession,
        provider: str,
        provider_id: str | int,
        payload: dict | None = None,
        canonical_team_id: int | None = None,
    ):
        return await self.team_sync_service.resolve_provider_team_identity(
            db,
            provider,
            provider_id,
            payload,
            canonical_team_id,
        )

    async def upsert_team(
        self,
        db: AsyncSession,
        team_data: dict,
        *,
        provider_id: str | int | None = None,
    ):
        return await self._team_sync_upsert_impl(
            db,
            team_data,
            provider_id=provider_id,
        )
