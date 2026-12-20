#!/usr/bin/env python3
"""Dry-run and guarded repair for historical Match Event Team identities."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import re
import sys
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable
from urllib.parse import urlsplit

import asyncpg

from app.db.resource_lock import build_resource_identity


CLASSIFICATIONS = (
    "ALREADY_VALID",
    "REPAIRABLE_HOME",
    "REPAIRABLE_AWAY",
    "UNRESOLVED",
    "AMBIGUOUS",
    "MATCH_PARTICIPANT_MISMATCH",
    "MATCH_CONTEXT_INCOMPLETE",
    "PROVIDER_NAMESPACE_MISMATCH",
)
REPAIRABLE = {"REPAIRABLE_HOME", "REPAIRABLE_AWAY"}
INELIGIBLE = {
    "UNRESOLVED",
    "AMBIGUOUS",
    "MATCH_PARTICIPANT_MISMATCH",
    "MATCH_CONTEXT_INCOMPLETE",
    "PROVIDER_NAMESPACE_MISMATCH",
}

CLASSIFICATION_QUERY = """
SELECT
    e.id AS event_id,
    e.match_id,
    e.team_id AS current_team_id,
    e.team_name AS event_team_name,
    (m.local_match_id IS NOT NULL) AS match_exists,
    m.provider AS match_provider,
    m.provider_fixture_id,
    m.home_team_id,
    m.away_team_id,
    (current_team.team_id IS NOT NULL) AS current_team_exists,
    home_team.team_id AS home_team_row_id,
    home_team.provider AS home_provider,
    home_team.provider_id AS home_provider_id,
    home_team.name AS home_team_name,
    away_team.team_id AS away_team_row_id,
    away_team.provider AS away_provider,
    away_team.provider_id AS away_provider_id,
    away_team.name AS away_team_name,
    identity.expected_count,
    identity.candidate_team_id,
    identity.candidate_team_name,
    identity.other_namespace_count,
    (
        home_team.provider_id = e.team_id::text
        AND home_team.provider <> 'api-football'
    ) AS home_namespace_conflict,
    (
        away_team.provider_id = e.team_id::text
        AND away_team.provider <> 'api-football'
    ) AS away_namespace_conflict
FROM match_events AS e
LEFT JOIN matches AS m
    ON m.local_match_id = e.match_id
LEFT JOIN teams AS current_team
    ON current_team.team_id = e.team_id
LEFT JOIN teams AS home_team
    ON home_team.team_id = m.home_team_id
LEFT JOIN teams AS away_team
    ON away_team.team_id = m.away_team_id
LEFT JOIN LATERAL (
    SELECT
        count(*) FILTER (WHERE t.provider = 'api-football') AS expected_count,
        min(t.team_id) FILTER (WHERE t.provider = 'api-football')
            AS candidate_team_id,
        min(t.name) FILTER (WHERE t.provider = 'api-football')
            AS candidate_team_name,
        count(*) FILTER (WHERE t.provider <> 'api-football')
            AS other_namespace_count
    FROM teams AS t
    WHERE t.provider_id = e.team_id::text
) AS identity ON TRUE
ORDER BY e.id
"""
TOTAL_EVENTS_QUERY = "SELECT count(*) FROM match_events"

TARGET_IDENTITY_QUERY = """
SELECT current_database() AS database_name,
       current_user AS role_name,
       inet_server_port() AS server_port,
       pg_get_userbyid(database.datdba) AS database_owner,
       app_role.rolsuper AS app_superuser,
       app_role.rolcreatedb AS app_createdb,
       app_role.rolcreaterole AS app_createrole,
       app_role.rolreplication AS app_replication,
       app_role.rolbypassrls AS app_bypassrls,
       migration_role.rolsuper AS migration_superuser,
       migration_role.rolcreatedb AS migration_createdb,
       migration_role.rolcreaterole AS migration_createrole,
       migration_role.rolreplication AS migration_replication,
       migration_role.rolbypassrls AS migration_bypassrls,
       inet_server_addr()::text AS server_address
FROM pg_database AS database
JOIN pg_roles AS app_role ON app_role.rolname = current_user
JOIN pg_roles AS migration_role ON migration_role.rolname = $1
WHERE database.datname = current_database()
"""

TEAM_IDENTITY_CONSTRAINT_QUERY = """
SELECT pg_get_constraintdef(oid)
FROM pg_constraint
WHERE conrelid = 'public.teams'::regclass
  AND conname = 'uq_teams_provider_provider_id'
  AND contype = 'u'
  AND convalidated
"""


@dataclass(frozen=True)
class ClassifiedEvent:
    event_id: int
    match_id: int
    current_team_id: int
    classification: str
    resolved_team_id: int | None
    evidence: dict


def _normalized_name(value: str | None) -> str | None:
    if value is None:
        return None
    normalized = " ".join(value.split()).casefold()
    return normalized or None


def _row_value(row, key: str):
    try:
        return row[key]
    except (KeyError, TypeError):
        return getattr(row, key)


def classify_event(row) -> ClassifiedEvent:
    event_id = int(_row_value(row, "event_id"))
    match_id = int(_row_value(row, "match_id"))
    current_team_id = int(_row_value(row, "current_team_id"))
    evidence = {
        key: _row_value(row, key)
        for key in (
            "match_exists",
            "match_provider",
            "provider_fixture_id",
            "home_team_id",
            "away_team_id",
            "current_team_exists",
            "home_team_row_id",
            "home_provider",
            "home_provider_id",
            "home_team_name",
            "away_team_row_id",
            "away_provider",
            "away_provider_id",
            "away_team_name",
            "event_team_name",
            "expected_count",
            "candidate_team_id",
            "candidate_team_name",
            "other_namespace_count",
            "home_namespace_conflict",
            "away_namespace_conflict",
        )
    }

    def outcome(label: str, resolved_team_id: int | None = None) -> ClassifiedEvent:
        return ClassifiedEvent(
            event_id=event_id,
            match_id=match_id,
            current_team_id=current_team_id,
            classification=label,
            resolved_team_id=resolved_team_id,
            evidence=evidence,
        )

    home_id = evidence["home_team_id"]
    away_id = evidence["away_team_id"]
    if not evidence["match_exists"]:
        return outcome("MATCH_CONTEXT_INCOMPLETE")
    if current_team_id <= 0:
        return outcome("UNRESOLVED")
    if evidence["current_team_exists"] and current_team_id in (home_id, away_id):
        return outcome("ALREADY_VALID")
    if (
        home_id is None
        or away_id is None
        or (
            home_id is not None
            and evidence["home_team_row_id"] is None
        )
        or (
            away_id is not None
            and evidence["away_team_row_id"] is None
        )
    ):
        return outcome("MATCH_CONTEXT_INCOMPLETE")
    if evidence["current_team_exists"]:
        return outcome("MATCH_PARTICIPANT_MISMATCH")
    if evidence["match_provider"] != "api-football":
        return outcome("PROVIDER_NAMESPACE_MISMATCH")
    if evidence["home_namespace_conflict"] or evidence["away_namespace_conflict"]:
        return outcome("PROVIDER_NAMESPACE_MISMATCH")

    expected_count = int(evidence["expected_count"] or 0)
    if expected_count > 1:
        return outcome("AMBIGUOUS")
    if expected_count == 0:
        if int(evidence["other_namespace_count"] or 0) > 0:
            return outcome("PROVIDER_NAMESPACE_MISMATCH")
        return outcome("UNRESOLVED")

    candidate_team_id = evidence["candidate_team_id"]
    if candidate_team_id not in (home_id, away_id):
        return outcome("MATCH_PARTICIPANT_MISMATCH")
    if home_id == away_id:
        return outcome("AMBIGUOUS")

    event_name = _normalized_name(evidence["event_team_name"])
    candidate_name = _normalized_name(evidence["candidate_team_name"])
    if event_name is None or candidate_name is None:
        return outcome("UNRESOLVED")
    if event_name != candidate_name:
        return outcome("AMBIGUOUS")
    if candidate_team_id == home_id:
        return outcome("REPAIRABLE_HOME", int(candidate_team_id))
    return outcome("REPAIRABLE_AWAY", int(candidate_team_id))


def classify_rows(rows: Iterable) -> list[ClassifiedEvent]:
    records = [classify_event(row) for row in rows]
    event_ids = [record.event_id for record in records]
    if len(event_ids) != len(set(event_ids)):
        raise RuntimeError("classification produced duplicate Event IDs")
    return records


def _digest(records: list[ClassifiedEvent]) -> str:
    payload = json.dumps(
        [asdict(record) for record in sorted(records, key=lambda item: item.event_id)],
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def build_report(
    records: list[ClassifiedEvent],
    total_events: int,
    *,
    target_identity: dict | None = None,
    code_revision: str | None = None,
) -> dict:
    if len(records) != total_events:
        raise RuntimeError(
            f"classification count mismatch: {len(records)} != {total_events}"
        )
    if len({record.event_id for record in records}) != total_events:
        raise RuntimeError("classification Event IDs do not reconcile to total")

    counts = {label: 0 for label in CLASSIFICATIONS}
    for record in records:
        if record.classification not in counts:
            raise RuntimeError(f"unknown classification: {record.classification}")
        counts[record.classification] += 1
    if sum(counts.values()) != total_events:
        raise RuntimeError("classification labels do not reconcile to total")

    repairable = [record for record in records if record.classification in REPAIRABLE]
    ineligible = [record for record in records if record.classification in INELIGIBLE]
    affected_matches = sorted({record.match_id for record in repairable})
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "target_identity": target_identity,
        "code_revision": code_revision,
        "total_event_records": total_events,
        "classification_counts": counts,
        "classification_reconciles": sum(counts.values()) == total_events,
        "repairable_records": len(repairable),
        "ineligible_records": len(ineligible),
        "affected_matches": len(affected_matches),
        "affected_match_ids": affected_matches,
        "distinct_non_valid_team_ids": len(
            {record.current_team_id for record in records if record.classification != "ALREADY_VALID"}
        ),
        "proposed_changes": [
            {
                "event_id": record.event_id,
                "match_id": record.match_id,
                "old_team_id": record.current_team_id,
                "new_team_id": record.resolved_team_id,
                "classification": record.classification,
                "evidence": record.evidence,
            }
            for record in repairable
        ],
        "classified_events": [asdict(record) for record in records],
        "digest": _digest(records),
    }


def _target_parts(database_url: str, expected: dict) -> dict:
    parsed = urlsplit(database_url)
    try:
        port = parsed.port
    except ValueError as exc:
        raise RuntimeError("database URL contains an invalid port") from exc
    if (
        parsed.scheme not in {"postgresql", "postgresql+asyncpg"}
        or parsed.hostname != expected["host"]
        or port != expected["port"]
        or parsed.path.lstrip("/") != expected["database"]
        or parsed.username != expected["role"]
        or not parsed.password
        or parsed.query
        or parsed.fragment
    ):
        raise RuntimeError("database URL does not match the explicitly approved target")
    if parsed.hostname not in {"localhost", "127.0.0.1", "::1"}:
        raise RuntimeError("repair is restricted to loopback test databases")
    run_id = expected["run_id"]
    if (
        expected["database"] != f"fover_event_test_{run_id}"
        or expected["role"] != f"fover_event_app_{run_id}"
        or expected["migration_role"] != f"fover_event_migrate_{run_id}"
        or not re.fullmatch(r"[a-f0-9]{12}", run_id)
        or not expected["sentinel"]
    ):
        raise RuntimeError("explicit target identity is not a per-run isolated target")
    return {
        "host": parsed.hostname,
        "port": port,
        "database": parsed.path.lstrip("/"),
        "role": parsed.username,
        "run_id": run_id,
        "sentinel": expected["sentinel"],
    }


async def _verify_database_identity(connection, expected: dict) -> dict:
    identity_row = await connection.fetchrow(
        TARGET_IDENTITY_QUERY,
        expected["migration_role"],
    )
    if identity_row is None:
        raise RuntimeError("target database identity could not be verified")
    identity = dict(identity_row)
    if (
        identity["database_name"] != expected["database"]
        or identity["role_name"] != expected["role"]
        or identity["server_port"] != 5432
        or identity["database_owner"] != expected["migration_role"]
        or any(identity[key] for key in (
            "app_superuser",
            "app_createdb",
            "app_createrole",
            "app_replication",
            "app_bypassrls",
            "migration_superuser",
            "migration_createdb",
            "migration_createrole",
            "migration_replication",
            "migration_bypassrls",
        ))
    ):
        raise RuntimeError("database roles or server identity fail the isolated-target policy")

    sentinel_row = await connection.fetchrow(
        """
        SELECT run_id, sentinel
        FROM public.fover_test_run_sentinel
        WHERE run_id = $1
        """,
        expected["run_id"],
    )
    if (
        sentinel_row is None
        or sentinel_row["sentinel"] != expected["sentinel"]
    ):
        raise RuntimeError("per-run database sentinel verification failed")

    schema_rows = await connection.fetchval(
        """
        SELECT count(*)
        FROM unnest(ARRAY[
            to_regclass('public.teams'),
            to_regclass('public.matches'),
            to_regclass('public.match_events'),
            to_regclass('public.alembic_version')
        ]) AS required_table
        WHERE required_table IS NOT NULL
        """
    )
    if int(schema_rows) != 4:
        raise RuntimeError("required application schema is missing")

    versions = await connection.fetch(
        "SELECT version_num FROM public.alembic_version ORDER BY version_num"
    )
    expected_head = os.environ.get("FOVER_EVENT_TEST_ALEMBIC_HEAD")
    if not expected_head or [row["version_num"] for row in versions] != [expected_head]:
        raise RuntimeError("isolated database Alembic revision is missing or unexpected")

    constraint = await connection.fetchval(TEAM_IDENTITY_CONSTRAINT_QUERY)
    normalized_constraint = re.sub(r"\s+", " ", (constraint or "").lower())
    if normalized_constraint != "unique (provider, provider_id)":
        raise RuntimeError("Team provider identity uniqueness constraint is not verified")

    return {
        "host": expected["host"],
        "port": expected["port"],
        "database": identity["database_name"],
        "role": identity["role_name"],
        "server_port": identity["server_port"],
        "server_address": identity["server_address"],
        "database_owner": identity["database_owner"],
        "run_id": expected["run_id"],
        "sentinel_verified": True,
        "alembic_revision": expected_head,
        "team_identity_constraint_verified": True,
    }


async def _discover(connection) -> tuple[list[ClassifiedEvent], int]:
    rows = await connection.fetch(CLASSIFICATION_QUERY)
    total_events = int(await connection.fetchval(TOTAL_EVENTS_QUERY))
    records = classify_rows(rows)
    if len(records) != total_events:
        raise RuntimeError("classification count does not reconcile to total Event count")
    return records, total_events


async def inspect_database(database_url: str, expected: dict) -> tuple[list[ClassifiedEvent], dict]:
    _target_parts(database_url, expected)
    connection = await asyncpg.connect(database_url)
    try:
        async with connection.transaction(isolation="repeatable_read", readonly=True):
            target_identity = await _verify_database_identity(connection, expected)
            records, total_events = await _discover(connection)
            if len(records) != total_events:
                raise RuntimeError("classified Event count differs from independent total")
        return records, target_identity
    finally:
        await connection.close()


def _atomic_write_report(path: Path, report: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = path.with_suffix(path.suffix + ".tmp")
    temporary_path.write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    temporary_path.replace(path)


async def execute_repair(
    database_url: str,
    expected: dict,
    *,
    approved_digest: str,
    confirm_count: int,
    confirm_matches: int,
    report_path: Path,
    code_revision: str | None = None,
    connection_factory=None,
) -> dict:
    _target_parts(database_url, expected)
    connector = connection_factory or asyncpg.connect
    connection = await connector(database_url)
    transaction = connection.transaction(isolation="read_committed")
    await transaction.start()
    committed = False
    commit_started = False
    prepared_report = None
    try:
        target_identity = await _verify_database_identity(connection, expected)
        fresh_records, fresh_total = await _discover(connection)
        fresh_report = build_report(
            fresh_records,
            fresh_total,
            target_identity=target_identity,
            code_revision=code_revision,
        )
        if fresh_report["digest"] != approved_digest:
            raise RuntimeError("fresh classification digest differs from approved digest")
        if fresh_report["ineligible_records"] != 0:
            raise RuntimeError("repair refused: at least one Event is ineligible")
        if fresh_report["repairable_records"] != confirm_count:
            raise RuntimeError("confirmed repair count differs from fresh repairable count")
        if fresh_report["affected_matches"] != confirm_matches:
            raise RuntimeError("confirmed Match count differs from fresh affected Match count")

        match_ids = fresh_report["affected_match_ids"]
        for match_id in match_ids:
            lock_identity = build_resource_identity("match_result", match_id)
            if not await connection.fetchval(
                "SELECT pg_try_advisory_xact_lock(hashtextextended($1, 0))",
                lock_identity,
            ):
                raise RuntimeError(f"match_result lock unavailable for match_id={match_id}")
        for match_id in match_ids:
            lock_identity = build_resource_identity("events", match_id)
            if not await connection.fetchval(
                "SELECT pg_try_advisory_xact_lock(hashtextextended($1, 0))",
                lock_identity,
            ):
                raise RuntimeError(f"events lock unavailable for match_id={match_id}")

        locked_matches = await connection.fetch(
            """
            SELECT local_match_id, home_team_id, away_team_id
            FROM matches
            WHERE local_match_id = ANY($1::int[])
            ORDER BY local_match_id
            FOR SHARE
            """,
            match_ids,
        )
        if [row["local_match_id"] for row in locked_matches] != match_ids:
            raise RuntimeError("one or more affected Matches disappeared before locking")

        team_ids = sorted({
            int(team_id)
            for row in locked_matches
            for team_id in (row["home_team_id"], row["away_team_id"])
            if team_id is not None
        })
        locked_teams = await connection.fetch(
            """
            SELECT team_id, provider, provider_id, name
            FROM teams
            WHERE team_id = ANY($1::int[])
            ORDER BY team_id
            FOR SHARE
            """,
            team_ids,
        )
        if [row["team_id"] for row in locked_teams] != team_ids:
            raise RuntimeError("a Match participant Team disappeared before locking")

        locked_events = await connection.fetch(
            """
            SELECT id
            FROM match_events
            WHERE match_id = ANY($1::int[])
            ORDER BY id
            FOR UPDATE
            """,
            match_ids,
        )
        event_ids_before = [row["id"] for row in locked_events]

        locked_records, locked_total = await _discover(connection)
        locked_report = build_report(
            locked_records,
            locked_total,
            target_identity=target_identity,
            code_revision=code_revision,
        )
        if locked_report["digest"] != approved_digest:
            raise RuntimeError("classification changed while acquiring locks")
        if locked_report["ineligible_records"] != 0:
            raise RuntimeError("repair refused: locked classification has ineligible Events")

        changes = []
        for record in locked_records:
            if record.classification not in REPAIRABLE:
                continue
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
                    f"conditional Event update affected {result} rows for event_id={record.event_id}"
                )
            changes.append({
                "event_id": record.event_id,
                "match_id": record.match_id,
                "before_team_id": record.current_team_id,
                "after_team_id": record.resolved_team_id,
                "classification": record.classification,
                "evidence": record.evidence,
            })

        after_records, after_total = await _discover(connection)
        after_report = build_report(
            after_records,
            after_total,
            target_identity=target_identity,
            code_revision=code_revision,
        )
        if (
            after_report["ineligible_records"] != 0
            or after_report["classification_counts"]["ALREADY_VALID"]
            != after_report["total_event_records"]
        ):
            raise RuntimeError("post-repair integrity validation failed")
        if len(changes) != fresh_report["repairable_records"]:
            raise RuntimeError("updated row count differs from approved repairable count")

        event_ids_after = [
            row["id"]
            for row in await connection.fetch(
                """
                SELECT id
                FROM match_events
                WHERE match_id = ANY($1::int[])
                ORDER BY id
                """,
                match_ids,
            )
        ]
        if event_ids_after != event_ids_before:
            raise RuntimeError("Event identities changed during repair")

        prepared_report = {
            "status": "PREPARED",
            "target_identity": target_identity,
            "approved_digest": approved_digest,
            "fresh_digest": fresh_report["digest"],
            "classification_counts_before": fresh_report["classification_counts"],
            "classification_counts_after": after_report["classification_counts"],
            "repairable_records": len(changes),
            "affected_match_ids": match_ids,
            "changed_events": changes,
            "event_ids_before": event_ids_before,
            "event_ids_after": event_ids_after,
            "prepared_at": datetime.now(timezone.utc).isoformat(),
        }
        _atomic_write_report(report_path, prepared_report)
        commit_started = True
        try:
            await transaction.commit()
        except Exception as commit_error:
            prepared_report["status"] = "COMMIT_UNKNOWN"
            prepared_report["commit_error_type"] = type(commit_error).__name__
            prepared_report["reconciliation_required"] = True
            try:
                _atomic_write_report(report_path, prepared_report)
            except OSError as report_error:
                prepared_report["commit_unknown_report_write_error_type"] = (
                    type(report_error).__name__
                )
            return prepared_report
        committed = True
        prepared_report["status"] = "COMMITTED"
        prepared_report["committed_at"] = datetime.now(timezone.utc).isoformat()
        try:
            _atomic_write_report(report_path, prepared_report)
        except OSError as report_error:
            prepared_report["status"] = "COMMIT_UNKNOWN"
            prepared_report["reconciliation_required"] = True
            prepared_report["final_report_write_error_type"] = type(report_error).__name__
        return prepared_report
    except Exception:
        if not committed and not commit_started:
            try:
                await transaction.rollback()
            except Exception as rollback_error:
                raise RuntimeError(
                    "repair failed and transaction rollback could not be confirmed"
                ) from rollback_error
        raise
    finally:
        await connection.close()


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Classify or repair Match Event Team IDs in a per-run isolated test database",
    )
    parser.add_argument("--database-url", required=True)
    parser.add_argument("--expected-host", required=True)
    parser.add_argument("--expected-port", required=True, type=int)
    parser.add_argument("--expected-database", required=True)
    parser.add_argument("--expected-role", required=True)
    parser.add_argument("--expected-migration-role", required=True)
    parser.add_argument("--expected-run-id", required=True)
    parser.add_argument("--expected-sentinel", required=True)
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--approved-digest")
    parser.add_argument("--confirm-count", type=int)
    parser.add_argument("--confirm-matches", type=int)
    parser.add_argument(
        "--approve-isolated-test-repair",
        action="store_true",
        help="Explicitly approve execution against the verified per-run isolated test database",
    )
    parser.add_argument("--json-report", type=Path)
    return parser.parse_args(argv)


async def main_async(args: argparse.Namespace) -> int:
    expected = {
        "host": args.expected_host,
        "port": args.expected_port,
        "database": args.expected_database,
        "role": args.expected_role,
        "migration_role": args.expected_migration_role,
        "run_id": args.expected_run_id,
        "sentinel": args.expected_sentinel,
    }
    _target_parts(args.database_url, expected)
    records, target_identity = await inspect_database(args.database_url, expected)
    report = build_report(
        records,
        len(records),
        target_identity=target_identity,
    )
    report["mode"] = "EXECUTE" if args.execute else "DRY_RUN"
    report["execution"] = {"status": "NOT_EXECUTED"}

    if args.execute:
        if not args.approve_isolated_test_repair:
            raise RuntimeError("execution requires --approve-isolated-test-repair")
        if not args.json_report:
            raise RuntimeError("execution requires --json-report for durable audit evidence")
        if not args.approved_digest:
            raise RuntimeError("--approved-digest is required for execution")
        if args.confirm_count is None or args.confirm_matches is None:
            raise RuntimeError("--confirm-count and --confirm-matches are required")
        execution = await execute_repair(
            args.database_url,
            expected,
            approved_digest=args.approved_digest,
            confirm_count=args.confirm_count,
            confirm_matches=args.confirm_matches,
            report_path=args.json_report,
        )
        report["execution"] = execution

    if args.json_report and not args.execute:
        _atomic_write_report(args.json_report, report)
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


def main() -> int:
    try:
        return asyncio.run(main_async(parse_args()))
    except (asyncpg.PostgresError, OSError, RuntimeError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
