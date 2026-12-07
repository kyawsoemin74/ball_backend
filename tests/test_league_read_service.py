import asyncio
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from sqlalchemy.dialects import postgresql

from app.repositories.league_season_repository import LeagueSeasonRepository
from app.services.league_read_service import (
    InvalidCurrentSeasonDataError,
    LeagueReadService,
    MultipleCurrentSeasonsError,
)


def season_record(
    *,
    record_id=1,
    league_id=7,
    season="2026",
    current=True,
    start_date=None,
    end_date=None,
):
    return SimpleNamespace(
        id=record_id,
        league_id=league_id,
        season=season,
        current=current,
        start_date=start_date,
        end_date=end_date,
    )


class FakeSeasonRepository:
    def __init__(self, records=()):
        self.records = list(records)
        self.calls = []

    async def list_current_by_league_ids(self, db, league_ids):
        self.calls.append((db, list(league_ids)))
        return [
            record
            for record in self.records
            if record.league_id in league_ids and record.current is True
        ]


def test_repository_skips_query_for_empty_league_ids():
    class FakeDB:
        def __init__(self):
            self.calls = 0

        async def execute(self, query):
            self.calls += 1
            raise AssertionError("empty IDs must not issue SQL")

    db = FakeDB()
    result = asyncio.run(LeagueSeasonRepository().list_current_by_league_ids(db, []))

    assert result == []
    assert db.calls == 0


def test_repository_query_returns_all_current_rows_in_one_batch():
    records = [season_record(record_id=1), season_record(record_id=2, season="2025")]

    class FakeScalars:
        def all(self):
            return records

    class FakeResult:
        def scalars(self):
            return FakeScalars()

    class FakeDB:
        def __init__(self):
            self.queries = []

        async def execute(self, query):
            self.queries.append(query)
            return FakeResult()

    db = FakeDB()
    result = asyncio.run(
        LeagueSeasonRepository().list_current_by_league_ids(db, [7, 8, 7])
    )

    sql = str(db.queries[0].compile(dialect=postgresql.dialect()))
    assert result == records
    assert len(db.queries) == 1
    assert "league_seasons.league_id IN" in sql
    assert "league_seasons.current IS true" in sql
    assert "LIMIT" not in sql.upper()


def test_read_service_batches_ids_and_returns_only_current_records():
    repository = FakeSeasonRepository(
        [
            season_record(league_id=1, season="2025"),
            season_record(record_id=2, league_id=2, current=False),
            season_record(record_id=3, league_id=3, current=None),
        ]
    )
    service = LeagueReadService(repository)

    result = asyncio.run(service.get_current_seasons(None, [1, 2, 3, 4, 1]))

    assert result == {1: "2025"}
    assert repository.calls == [(None, [1, 2, 3, 4])]


def test_read_service_accepts_missing_dates_and_supported_year_without_ceiling():
    repository = FakeSeasonRepository(
        [
            season_record(
                league_id=1,
                season="99999999999999999999",
            )
        ]
    )

    result = asyncio.run(LeagueReadService(repository).get_current_seasons(None, [1]))

    assert result == {1: "99999999999999999999"}


@pytest.mark.parametrize("record_count", [2, 3])
def test_read_service_rejects_all_duplicate_current_records(record_count):
    records = [
        season_record(
            record_id=record_id,
            season=str(2026 - record_id),
        )
        for record_id in range(1, record_count + 1)
    ]

    with pytest.raises(MultipleCurrentSeasonsError) as error:
        asyncio.run(
            LeagueReadService(FakeSeasonRepository(records)).get_current_seasons(
                None,
                [7],
            )
        )

    assert error.value.code == "MULTIPLE_CURRENT_SEASONS"
    assert error.value.current_count == record_count
    assert error.value.record_ids == [record.id for record in records]
    assert error.value.seasons == [record.season for record in records]


@pytest.mark.parametrize(
    "season",
    [None, 0, "0", "02026", " 2026 ", "-2026", "2026x", "２０２６"],
)
def test_read_service_rejects_invalid_or_noncanonical_season(season):
    record = season_record(season=season)

    with pytest.raises(InvalidCurrentSeasonDataError) as error:
        asyncio.run(
            LeagueReadService(FakeSeasonRepository([record])).get_current_seasons(
                None,
                [7],
            )
        )

    assert error.value.code == "INVALID_CURRENT_SEASON_DATA"
    assert error.value.invalid_field == "season"


@pytest.mark.parametrize(
    ("start_date", "end_date", "invalid_field"),
    [
        ("not-a-date", None, "start_date"),
        (None, "not-a-date", "end_date"),
        (
            datetime(2026, 12, 31, tzinfo=timezone.utc),
            datetime(2026, 1, 1, tzinfo=timezone.utc),
            "start_date",
        ),
    ],
)
def test_read_service_rejects_invalid_dates(start_date, end_date, invalid_field):
    record = season_record(start_date=start_date, end_date=end_date)

    with pytest.raises(InvalidCurrentSeasonDataError) as error:
        asyncio.run(
            LeagueReadService(FakeSeasonRepository([record])).get_current_seasons(
                None,
                [7],
            )
        )

    assert error.value.code == "INVALID_CURRENT_SEASON_DATA"
    assert error.value.invalid_field == invalid_field


def test_read_service_returns_empty_mapping_when_no_current_row_exists():
    repository = FakeSeasonRepository(
        [
            season_record(current=False),
            season_record(record_id=2, current=None, season="2025"),
        ]
    )

    assert asyncio.run(
        LeagueReadService(repository).get_current_seasons(None, [7])
    ) == {}
