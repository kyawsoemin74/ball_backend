#!/usr/bin/env python3
"""Controlled dry-run and repair tool for historical Match Event Team IDs."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from collections import Counter
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

import asyncpg


@dataclass(frozen=True)
class MappingRecord:
    event_id: int
    match_id: int
    provider_fixture_id: int | None
    current_team_id: int
    resolved_team_id: int | None
    resolution_side: str
    event_team_name: str | None
    resolved_team_name: str | None
    home_team_id: int | None
    away_team_id: int | None
    home_provider_id: str | None
    away_provider_id: str | None
    reason: str


CANDIDATE_QUERY = """
WITH candidates AS (
    SELECT
        event.id AS event_id,
        event.match_id,
        event.team_id AS current_team_id,
        event.team_name AS event_team_name,
        event.created_at,
        event.updated_at,
        match.provider_fixture_id,
        match.home_team_id,
        match.away_team_id,
        home_team.provider_id AS home_provider_id,
        home_team.team_id AS resolved_home_team_id,
        home_team.name AS resolved_home_team_name,
        away_team.provider_id AS away_provider_id,
        away_team.team_id AS resolved_away_team_id,
        away_team.name AS resolved_away_team_name
    FROM match_events AS event
    JOIN matches AS match ON match.local_match_id = event.match_id
    LEFT JOIN teams AS home_team ON home_team.team_id = match.home_team_id
    LEFT JOIN teams AS away_team ON away_team.team_id = match.away_team_id
    LEFT JOIN teams AS current_team ON current_team.team_id = event.team_id
    WHERE current_team.team_id IS NULL
       OR (
            event.team_id <> match.home_team_id
            AND event.team_id <> match.away_team_id
       )
)
SELECT
    candidate.*,
    CASE
        WHEN candidate.current_team_id::text = candidate.home_provider_id
         AND candidate.current_team_id::text <> candidate.away_provider_id
        THEN candidate.resolved_home_team_id
        WHEN candidate.current_team_id::text = candidate.away_provider_id
         AND candidate.current_team_id::text <> candidate.home_provider_id
        THEN candidate.resolved_away_team_id
        ELSE NULL
    END AS resolved_team_id,
    CASE
        WHEN candidate.current_team_id::text = candidate.home_provider_id
         AND candidate.current_team_id::text <> candidate.away_provider_id
        THEN 'HOME'
        WHEN candidate.current_team_id::text = candidate.away_provider_id
         AND candidate.current_team_id::text <> candidate.home_provider_id
        THEN 'AWAY'
        ELSE 'AMBIGUOUS'
    END AS resolution_side,
    CASE
        WHEN candidate.current_team_id::text = candidate.home_provider_id
         AND candidate.current_team_id::text <> candidate.away_provider_id
        THEN candidate.resolved_home_team_name
        WHEN candidate.current_team_id::text = candidate.away_provider_id
         AND candidate.current_team_id::text <> candidate.home_provider_id
        THEN candidate.resolved_away_team_name
        ELSE NULL
    END AS resolved_team_name
FROM candidates AS candidate
ORDER BY candidate.match_id, candidate.event_id
"""

TOTAL_EVENTS_QUERY = "SELECT count(*) FROM match_events"

INVALID_COUNT_QUERY = """
SELECT count(*)
FROM match_events AS event
JOIN matches AS match ON match.local_match_id = event.match_id
LEFT JOIN teams AS team ON team.team_id = event.team_id
WHERE team.team_id IS NULL
   OR (
        event.team_id <> match.home_team_id
        AND event.team_id <> match.away_team_id
   )
"""


def _same_team_name(left: str | None, right: str | None) -> bool:
    if left is None or right is None:
        return False
    return left.strip().casefold() == right.strip().casefold()


def classify_rows(rows: Iterable[asyncpg.Record]) -> list[tuple[MappingRecord, str | None]]:
    records: list[tuple[MappingRecord, str | None]] = []
    for row in rows:
        resolved_team_id = row["resolved_team_id"]
        resolution_side = row["resolution_side"]
        resolved_team_name = row["resolved_team_name"]
        event_team_name = row["event_team_name"]

        reason: str | None = None
        if resolution_side == "AMBIGUOUS" or resolved_team_id is None:
            reason = "AMBIGUOUS_OR_UNRESOLVED"
        elif resolution_side not in {"HOME", "AWAY"}:
            reason = "INVALID_RESOLUTION_SIDE"
        elif not _same_team_name(event_team_name, resolved_team_name):
            reason = "TEAM_NAME_MISMATCH"

        record = MappingRecord(
            event_id=int(row["event_id"]),
            match_id=int(row["match_id"]),
            provider_fixture_id=(
                int(row["provider_fixture_id"])
                if row["provider_fixture_id"] is not None
                else None
            ),
            current_team_id=int(row["current_team_id"]),
            resolved_team_id=int(resolved_team_id) if resolved_team_id is not None else None,
            resolution_side=resolution_side,
            event_team_name=event_team_name,
            resolved_team_name=resolved_team_name,
            home_team_id=(
                int(row["home_team_id"])
                if row["home_team_id"] is not None
                else None
            ),
            away_team_id=(
                int(row["away_team_id"])
                if row["away_team_id"] is not None
                else None
            ),
            home_provider_id=row["home_provider_id"],
            away_provider_id=row["away_provider_id"],
            reason=reason or "ELIGIBLE",
        )
        records.append((record, reason))
    return records


def build_report(
    records: list[tuple[MappingRecord, str | None]],
    total_events: int,
    invalid_count: int,
) -> dict:
    eligible = [record for record, reason in records if reason is None]
    ineligible = [record for record, reason in records if reason is not None]
    side_counts = Counter(record.resolution_side for record in eligible)
    old_to_new = {}
    for record in eligible:
        old_to_new[str(record.current_team_id)] = int(record.resolved_team_id)

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "total_event_records": total_events,
        "invalid_event_records": invalid_count,
        "candidate_records": len(records),
        "eligible_records": len(eligible),
        "ineligible_records": len(ineligible),
        "affected_matches": len({record.match_id for record, _reason in records}),
        "distinct_invalid_ids": len(
            {record.current_team_id for record, _reason in records}
        ),
        "home_side_mappings": side_counts["HOME"],
        "away_side_mappings": side_counts["AWAY"],
        "ambiguous_records": sum(
            record.reason == "AMBIGUOUS_OR_UNRESOLVED"
            for record in ineligible
        ),
        "unresolved_records": sum(
            record.reason == "AMBIGUOUS_OR_UNRESOLVED"
            for record in ineligible
        ),
        "old_to_new_mapping": old_to_new,
        "eligible": [asdict(record) for record in eligible],
        "ineligible": [asdict(record) for record in ineligible],
    }


async def inspect_database(
    database_url: str,
) -> tuple[list[tuple[MappingRecord, str | None]], int, int]:
    connection = await asyncpg.connect(database_url)
    try:
        rows = await connection.fetch(CANDIDATE_QUERY)
        total_events = int(await connection.fetchval(TOTAL_EVENTS_QUERY))
        invalid_count = int(await connection.fetchval(INVALID_COUNT_QUERY))
        return classify_rows(rows), total_events, invalid_count
    finally:
        await connection.close()


async def execute_repair(
    database_url: str,
    eligible: list[MappingRecord],
    *,
    confirm_count: int,
    confirm_matches: int,
    json_report: Path | None,
) -> dict:
    if confirm_count != len(eligible):
        raise RuntimeError(
            f"repair refusal: confirmed count {confirm_count} != eligible count {len(eligible)}"
        )

    affected_matches = sorted({record.match_id for record in eligible})
    if confirm_matches != len(affected_matches):
        raise RuntimeError(
            f"repair refusal: confirmed match count {confirm_matches} "
            f"!= affected match count {len(affected_matches)}"
        )

    connection = await asyncpg.connect(database_url)
    try:
        event_count_before = int(await connection.fetchval(TOTAL_EVENTS_QUERY))

        async with connection.transaction():
            for match_id in affected_matches:
                lock_identity = f"fover:sync:events:{match_id}"
                acquired = await connection.fetchval(
                    "SELECT pg_try_advisory_xact_lock(hashtextextended($1, 0))",
                    lock_identity,
                )
                if acquired is not True:
                    raise RuntimeError(
                        f"repair refusal: Event sync lock unavailable for match_id={match_id}"
                    )

            await connection.execute(
                "SELECT local_match_id "
                "FROM matches "
                "WHERE local_match_id = ANY($1::int[]) "
                "FOR UPDATE",
                affected_matches,
            )

            event_ids = [record.event_id for record in eligible]
            await connection.execute(
                "SELECT id "
                "FROM match_events "
                "WHERE id = ANY($1::int[]) "
                "FOR UPDATE",
                event_ids,
            )

            updated = 0
            already_repaired = 0
            for record in eligible:
                row = await connection.fetchrow(
                    """
                    SELECT team_id
                    FROM match_events
                    WHERE id = $1
                      AND match_id = $2
                    """,
                    record.event_id,
                    record.match_id,
                )
                if row is None:
                    raise RuntimeError(
                        f"repair refusal: event_id={record.event_id} disappeared"
                    )

                current_team_id = int(row["team_id"])
                if current_team_id == record.resolved_team_id:
                    already_repaired += 1
                    continue
                if current_team_id != record.current_team_id:
                    raise RuntimeError(
                        f"repair refusal: event_id={record.event_id} changed "
                        f"from expected {record.current_team_id} to {current_team_id}"
                    )

                result = await connection.execute(
                    """
                    UPDATE match_events
                    SET team_id = $1
                    WHERE id = $2
                      AND match_id = $3
                      AND team_id = $4
                    """,
                    record.resolved_team_id,
                    record.event_id,
                    record.match_id,
                    record.current_team_id,
                )
                if result != "UPDATE 1":
                    raise RuntimeError(
                        f"repair refusal: event_id={record.event_id} update count was not 1"
                    )
                updated += 1

            invalid_after = int(await connection.fetchval(INVALID_COUNT_QUERY))
            event_count_after = int(await connection.fetchval(TOTAL_EVENTS_QUERY))
            if invalid_after != 0:
                raise RuntimeError(
                    f"repair refusal: invalid Event Team count remains {invalid_after}"
                )
            if event_count_after != event_count_before:
                raise RuntimeError(
                    "repair refusal: Event row count changed "
                    f"from {event_count_before} to {event_count_after}"
                )

        report = {
            "completed_at": datetime.now(timezone.utc).isoformat(),
            "eligible_records": len(eligible),
            "affected_matches": len(affected_matches),
            "updated_records": updated,
            "already_repaired_records": already_repaired,
            "invalid_event_records_after": 0,
            "event_row_count_before": event_count_before,
            "event_row_count_after": event_count_before,
        }
        if json_report:
            json_report.parent.mkdir(parents=True, exist_ok=True)
            json_report.write_text(
                json.dumps(report, indent=2, sort_keys=True) + "\n",
                encoding="utf-8",
            )
        return report
    finally:
        await connection.close()


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Dry-run or execute the historical Match Event Team ID repair",
    )
    parser.add_argument(
        "--database-url",
        default=os.getenv("DATABASE_URL"),
        help="PostgreSQL database URL; production requires explicit confirmation",
    )
    parser.add_argument(
        "--execute",
        action="store_true",
        help="Execute the repair; dry-run is the default",
    )
    parser.add_argument(
        "--confirm-count",
        type=int,
        help="Required eligible Event count for execution",
    )
    parser.add_argument(
        "--confirm-matches",
        type=int,
        help="Required affected Match count for execution",
    )
    parser.add_argument(
        "--i-confirm-production-repair",
        action="store_true",
        help="Explicitly confirm production data repair",
    )
    parser.add_argument(
        "--production-database-name",
        help="Required exact production database name when production repair is confirmed",
    )
    parser.add_argument(
        "--json-report",
        type=Path,
        help="Write the report to this JSON file",
    )
    return parser.parse_args(argv)


async def main_async(args: argparse.Namespace) -> int:
    if not args.database_url:
        raise SystemExit("--database-url or DATABASE_URL is required")

    records, total_events, invalid_count = await inspect_database(args.database_url)
    eligible = [record for record, reason in records if reason is None]
    report = build_report(records, total_events, invalid_count)
    report["mode"] = "EXECUTE" if args.execute else "DRY_RUN"

    if args.execute:
        if not args.i_confirm_production_repair:
            raise SystemExit(
                "execution requires --i-confirm-production-repair"
            )
        if not args.production_database_name:
            raise SystemExit(
                "production execution requires --production-database-name"
            )
        if args.confirm_count is None or args.confirm_matches is None:
            raise SystemExit(
                "--confirm-count and --confirm-matches are required for execution"
            )

        if args.production_database_name:
            connection = await asyncpg.connect(args.database_url)
            try:
                actual_database = await connection.fetchval("SELECT current_database()")
            finally:
                await connection.close()
            if actual_database != args.production_database_name:
                raise SystemExit(
                    f"database mismatch: actual={actual_database}, "
                    f"confirmed={args.production_database_name}"
                )

        execution = await execute_repair(
            args.database_url,
            eligible,
            confirm_count=args.confirm_count,
            confirm_matches=args.confirm_matches,
            json_report=args.json_report,
        )
        report["execution"] = execution

    if args.json_report:
        args.json_report.parent.mkdir(parents=True, exist_ok=True)
        args.json_report.write_text(
            json.dumps(report, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )

    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


def main() -> int:
    args = parse_args()
    try:
        return asyncio.run(main_async(args))
    except (asyncpg.PostgresError, RuntimeError, SystemExit) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
