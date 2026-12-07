from collections import defaultdict
from collections.abc import Iterable
from datetime import date, datetime, time, timezone

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.league_season import LeagueSeason
from app.repositories.league_season_repository import LeagueSeasonRepository
from app.services.season_identity import normalize_season


class CurrentSeasonIntegrityError(Exception):
    code: str

    def __init__(self, league_id: int) -> None:
        self.league_id = league_id
        super().__init__(self.code)


class MultipleCurrentSeasonsError(CurrentSeasonIntegrityError):
    code = "MULTIPLE_CURRENT_SEASONS"

    def __init__(self, league_id: int, records: list[LeagueSeason]) -> None:
        super().__init__(league_id)
        self.current_count = len(records)
        self.record_ids = [record.id for record in records]
        self.seasons = [record.season for record in records]


class InvalidCurrentSeasonDataError(CurrentSeasonIntegrityError):
    code = "INVALID_CURRENT_SEASON_DATA"

    def __init__(
        self,
        league_id: int,
        record_id: int | None,
        invalid_field: str,
        safe_reason: str,
    ) -> None:
        super().__init__(league_id)
        self.record_id = record_id
        self.invalid_field = invalid_field
        self.safe_reason = safe_reason


class LeagueReadService:
    def __init__(
        self,
        league_season_repository: LeagueSeasonRepository | None = None,
    ) -> None:
        self.league_season_repository = (
            league_season_repository or LeagueSeasonRepository()
        )

    async def get_current_seasons(
        self,
        db: AsyncSession,
        league_ids: Iterable[int],
    ) -> dict[int, str]:
        requested_ids = sorted({int(league_id) for league_id in league_ids})
        if not requested_ids:
            return {}

        records = await self.league_season_repository.list_current_by_league_ids(
            db,
            requested_ids,
        )
        records_by_league: dict[int, list[LeagueSeason]] = defaultdict(list)
        for record in records:
            records_by_league[int(record.league_id)].append(record)

        current_seasons: dict[int, str] = {}
        for league_id in requested_ids:
            league_records = records_by_league.get(league_id, [])
            if len(league_records) > 1:
                raise MultipleCurrentSeasonsError(league_id, league_records)
            if not league_records:
                continue

            record = league_records[0]
            season = self._validate_season(record)
            self._validate_dates(record)
            current_seasons[league_id] = season

        return current_seasons

    @staticmethod
    def _invalid(
        record: LeagueSeason,
        field: str,
        reason: str,
    ) -> InvalidCurrentSeasonDataError:
        return InvalidCurrentSeasonDataError(
            league_id=int(record.league_id),
            record_id=getattr(record, "id", None),
            invalid_field=field,
            safe_reason=reason,
        )

    def _validate_season(self, record: LeagueSeason) -> str:
        value = record.season
        if not isinstance(value, str):
            raise self._invalid(
                record,
                "season",
                "Season value must be a canonical positive ASCII-digit year",
            )

        try:
            normalized = normalize_season(value)
        except ValueError as exc:
            raise self._invalid(
                record,
                "season",
                "Season value must be a canonical positive ASCII-digit year",
            ) from exc

        if normalized != value:
            raise self._invalid(
                record,
                "season",
                "Season value must not require normalization",
            )
        return value

    def _validate_dates(self, record: LeagueSeason) -> None:
        start = self._parse_date(record, "start_date", record.start_date)
        end = self._parse_date(record, "end_date", record.end_date)
        if start is not None and end is not None and start > end:
            raise self._invalid(
                record,
                "start_date",
                "start_date must not be later than end_date",
            )

    def _parse_date(
        self,
        record: LeagueSeason,
        field: str,
        value: object,
    ) -> datetime | None:
        if value is None:
            return None

        if isinstance(value, datetime):
            parsed = value
        elif isinstance(value, date):
            parsed = datetime.combine(value, time.min)
        elif isinstance(value, str):
            try:
                parsed = datetime.fromisoformat(
                    value.strip().replace("Z", "+00:00")
                )
            except ValueError as exc:
                raise self._invalid(
                    record,
                    field,
                    f"{field} must be a valid ISO date or datetime",
                ) from exc
        else:
            raise self._invalid(
                record,
                field,
                f"{field} must be a valid date or datetime",
            )

        if parsed.tzinfo is None or parsed.utcoffset() is None:
            return parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)
