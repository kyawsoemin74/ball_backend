from app.repositories.allowed_league_repository import AllowedLeagueRepository
from app.repositories.league_repository import LeagueRepository
from app.services.league_grouping_service import LeagueGroupingService
from app.services.league_read_service import LeagueReadService


class HomeService:
    """Builds the frontend-ready home screen payload."""

    def __init__(
        self,
        league_repository: LeagueRepository | None = None,
        grouping_service: LeagueGroupingService | None = None,
        league_read_service: LeagueReadService | None = None,
    ) -> None:
        self.league_repository = league_repository or LeagueRepository()
        self.grouping_service = grouping_service or LeagueGroupingService()
        self.league_read_service = league_read_service or LeagueReadService()

    async def get_home_payload(self, db) -> dict:
        try:
            allowed_ids = await AllowedLeagueRepository().get_allowed_ids(db)
        except Exception:
            allowed_ids = set()

        live_today = self._order_leagues(
            await self.league_repository.get_leagues_with_matches_today(db, allowed_ids)
        )
        featured = self._order_leagues(
            await self.league_repository.get_featured_leagues(db, allowed_ids)
        )
        all_leagues = await self.league_repository.get_all_leagues(db, allowed_ids)
        league_ids = {
            int(league.league_id)
            for league in [*live_today, *featured, *all_leagues]
        }
        current_seasons = await self.league_read_service.get_current_seasons(
            db,
            league_ids,
        )

        countries = self.grouping_service.build_groups(
            [
                league
                for league in all_leagues
                if not getattr(league, "is_featured", False)
            ],
            current_seasons,
        )

        return {
            "live_today": [
                self._serialize(league, current_seasons) for league in live_today
            ],
            "featured": [
                self._serialize(league, current_seasons) for league in featured
            ],
            "countries": countries,
        }

    def _order_leagues(self, leagues) -> list:
        return sorted(
            leagues,
            key=lambda league: (
                int(getattr(league, "display_order", 999) or 999),
                str(getattr(league, "name", "")).lower(),
                int(getattr(league, "league_id", 0) or 0),
            ),
        )

    def _serialize(self, league, current_seasons) -> dict:
        return self.grouping_service._serialize(league, current_seasons)
