from datetime import datetime, timedelta, timezone
from typing import Iterable
from uuid import UUID

from sqlalchemy import and_, case, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.match import Match
from app.models.injury import MatchInjury, MatchInjurySyncState


IDENTITY_STATES = frozenset({"RESOLVED", "UNRESOLVED", "COLLISION"})
AVAILABILITY_STATUSES = frozenset(
    {"CONFIRMED_UNAVAILABLE", "QUESTIONABLE", "UNKNOWN"}
)
ABSENCE_CATEGORIES = frozenset({"INJURY", "SUSPENSION", "OTHER", "UNKNOWN"})
SYNC_STATUSES = frozenset(
    {"PENDING", "SUCCESS", "SUCCESS_EMPTY", "FAILED", "UNSUPPORTED", "IDENTITY_ERROR"}
)


class InjuryRepository:
    """SQL-only persistence for initial Injury ingestion and sync state."""

    async def get_by_local_match_id(
        self,
        db: AsyncSession,
        local_match_id: int,
        *,
        provider: str | None = None,
        provider_fixture_id: int | None = None,
        status: str | None = None,
    ) -> list[MatchInjury]:
        if (
            isinstance(local_match_id, bool)
            or not isinstance(local_match_id, int)
            or local_match_id <= 0
        ):
            raise ValueError("local_match_id must be a positive integer")
        if status is not None and status not in {"ACTIVE", "INACTIVE"}:
            raise ValueError("status must be ACTIVE or INACTIVE")
        if provider_fixture_id is not None and (
            isinstance(provider_fixture_id, bool)
            or not isinstance(provider_fixture_id, int)
            or provider_fixture_id <= 0
        ):
            raise ValueError("provider_fixture_id must be a positive integer")

        query = select(MatchInjury).where(MatchInjury.local_match_id == local_match_id)
        if provider:
            query = query.where(MatchInjury.provider == provider)
        if provider_fixture_id is not None:
            query = query.where(
                MatchInjury.provider_fixture_id == provider_fixture_id
            )
        if status:
            query = query.where(MatchInjury.status == status)

        result = await db.execute(
            query.order_by(MatchInjury.first_seen_at.asc(), MatchInjury.injury_id.asc())
        )
        return list(result.scalars().all())

    async def get_by_local_match_and_provider(
        self,
        db: AsyncSession,
        local_match_id: int,
        provider: str,
    ) -> list[MatchInjury]:
        if not provider or not str(provider).strip():
            raise ValueError("provider is required")
        return await self.get_by_local_match_id(
            db,
            local_match_id,
            provider=str(provider).strip(),
        )

    async def get_by_id(
        self,
        db: AsyncSession,
        injury_id: int,
    ) -> MatchInjury | None:
        if isinstance(injury_id, bool) or not isinstance(injury_id, int) or injury_id <= 0:
            raise ValueError("injury_id must be a positive integer")
        result = await db.execute(
            select(MatchInjury).where(MatchInjury.injury_id == injury_id)
        )
        return result.scalar_one_or_none()

    async def get_unresolved_player_records(
        self,
        db: AsyncSession,
        local_match_id: int,
        *,
        provider: str = "api-football",
    ) -> list[MatchInjury]:
        if (
            isinstance(local_match_id, bool)
            or not isinstance(local_match_id, int)
            or local_match_id <= 0
        ):
            raise ValueError("local_match_id must be a positive integer")
        if not provider or not str(provider).strip():
            raise ValueError("provider is required")

        result = await db.execute(
            select(MatchInjury)
            .where(
                MatchInjury.local_match_id == local_match_id,
                MatchInjury.provider == str(provider).strip(),
                MatchInjury.local_player_id.is_(None),
            )
            .order_by(MatchInjury.injury_id.asc())
        )
        return list(result.scalars().all())

    async def update_unresolved_player_identity(
        self,
        db: AsyncSession,
        injury_id: int,
        *,
        local_player_id: int | None = None,
        identity_state: str,
    ) -> bool:
        if (
            isinstance(injury_id, bool)
            or not isinstance(injury_id, int)
            or injury_id <= 0
        ):
            raise ValueError("injury_id must be a positive integer")
        if identity_state not in IDENTITY_STATES:
            raise ValueError("invalid injury identity_state")
        if local_player_id is not None and (
            isinstance(local_player_id, bool)
            or not isinstance(local_player_id, int)
            or local_player_id <= 0
        ):
            raise ValueError("local_player_id must be a positive integer or null")
        if local_player_id is None and identity_state != "UNRESOLVED":
            raise ValueError("null local_player_id requires UNRESOLVED identity_state")
        if local_player_id is not None and identity_state == "UNRESOLVED":
            raise ValueError(
                "resolved local_player_id cannot have UNRESOLVED identity_state"
            )

        statement = update(MatchInjury).where(
            MatchInjury.injury_id == injury_id,
            MatchInjury.local_player_id.is_(None),
        )
        if local_player_id is None:
            statement = statement.where(MatchInjury.identity_state == "RESOLVED")
        statement = statement.values(
            local_player_id=local_player_id,
            identity_state=identity_state,
            updated_at=datetime.now(timezone.utc),
        )
        result = await db.execute(statement)
        await db.flush()
        return getattr(result, "rowcount", 0) > 0

    @staticmethod
    def _validate_initial_row(row: dict) -> dict:
        if not isinstance(row, dict):
            raise ValueError("Injury persistence row must be a dictionary")

        local_match_id = row.get("local_match_id")
        if (
            isinstance(local_match_id, bool)
            or not isinstance(local_match_id, int)
            or local_match_id <= 0
        ):
            raise ValueError("local_match_id must be a positive integer")

        provider = str(row.get("provider") or "").strip()
        if provider != "api-football":
            raise ValueError("only api-football is supported")

        provider_fixture_id = row.get("provider_fixture_id")
        if (
            isinstance(provider_fixture_id, bool)
            or not isinstance(provider_fixture_id, int)
            or provider_fixture_id <= 0
        ):
            raise ValueError("provider_fixture_id must be a positive integer")

        identity_state = str(row.get("identity_state") or "UNRESOLVED").strip().upper()
        if identity_state not in IDENTITY_STATES:
            raise ValueError("invalid injury identity_state")

        availability_status = str(
            row.get("availability_status") or "UNKNOWN"
        ).strip().upper()
        if availability_status not in AVAILABILITY_STATUSES:
            availability_status = "UNKNOWN"

        absence_category = str(
            row.get("absence_category") or "UNKNOWN"
        ).strip().upper()
        if absence_category not in ABSENCE_CATEGORIES:
            absence_category = "UNKNOWN"

        raw_payload = row.get("raw_payload")
        if not isinstance(raw_payload, dict):
            raise ValueError("raw_payload must be a provider record dictionary")

        now = datetime.now(timezone.utc)
        provider_player_id = row.get("provider_player_id")
        provider_team_id = row.get("provider_team_id")

        if provider_player_id is not None:
            provider_player_id = str(provider_player_id).strip() or None
        if provider_team_id is not None:
            provider_team_id = str(provider_team_id).strip() or None

        record_fingerprint = row.get("record_fingerprint")
        if record_fingerprint is not None:
            record_fingerprint = str(record_fingerprint).strip() or None
            if record_fingerprint and len(record_fingerprint) != 64:
                raise ValueError("record_fingerprint must be a 64-character SHA-256 value")

        local_player_id = row.get("local_player_id")
        local_team_id = row.get("local_team_id")

        if local_player_id is not None and (
            isinstance(local_player_id, bool)
            or not isinstance(local_player_id, int)
            or local_player_id <= 0
        ):
            raise ValueError("local_player_id must be a positive integer or null")
        if local_team_id is not None and (
            isinstance(local_team_id, bool)
            or not isinstance(local_team_id, int)
            or local_team_id <= 0
        ):
            raise ValueError("local_team_id must be a positive integer or null")

        provider_type_raw = row.get("provider_type_raw")
        provider_reason_raw = row.get("provider_reason_raw")

        return {
            "local_match_id": local_match_id,
            "provider": provider,
            "provider_fixture_id": provider_fixture_id,
            "record_fingerprint": record_fingerprint,
            "identity_state": identity_state,
            "provider_player_id": provider_player_id,
            "local_player_id": local_player_id,
            "provider_team_id": provider_team_id,
            "local_team_id": local_team_id,
            "provider_type_raw": (
                str(provider_type_raw).strip() if provider_type_raw is not None else None
            ),
            "provider_reason_raw": (
                str(provider_reason_raw).strip() if provider_reason_raw is not None else None
            ),
            "availability_status": availability_status,
            "absence_category": absence_category,
            "raw_payload": raw_payload,
            "status": "ACTIVE",
            "first_seen_at": row.get("first_seen_at") or now,
            "last_seen_at": row.get("last_seen_at") or now,
            "created_at": row.get("created_at") or now,
            "updated_at": row.get("updated_at") or now,
        }

    async def create_initial_records(
        self,
        db: AsyncSession,
        rows: Iterable[dict],
    ) -> list[MatchInjury]:
        normalized_rows = [
            self._validate_initial_row(row)
            for row in rows
        ]
        if not normalized_rows:
            return []

        records = [MatchInjury(**row) for row in normalized_rows]
        db.add_all(records)
        await db.flush()
        return records

    async def reconcile_observations(
        self,
        db: AsyncSession,
        rows: Iterable[dict],
    ) -> list[MatchInjury]:
        normalized_rows = [
            self._validate_initial_row(row)
            for row in rows
        ]
        deduplicated_rows: dict[tuple[int, str, int, str], dict] = {}
        unkeyed_rows = []
        for row in normalized_rows:
            fingerprint = row["record_fingerprint"]
            if fingerprint is None:
                unkeyed_rows.append(row)
                continue
            key = (
                row["local_match_id"],
                row["provider"],
                row["provider_fixture_id"],
                fingerprint,
            )
            previous = deduplicated_rows.get(key)
            if previous is None:
                deduplicated_rows[key] = row
            else:
                row["identity_state"] = "COLLISION"
                deduplicated_rows[key] = row

        created_records = []
        for row in [*deduplicated_rows.values(), *unkeyed_rows]:
            fingerprint = row["record_fingerprint"]
            if fingerprint is not None:
                result = await db.execute(
                    update(MatchInjury)
                    .where(
                        MatchInjury.local_match_id == row["local_match_id"],
                        MatchInjury.provider == row["provider"],
                        MatchInjury.provider_fixture_id
                        == row["provider_fixture_id"],
                        MatchInjury.record_fingerprint == fingerprint,
                    )
                    .values(
                        identity_state=row["identity_state"],
                        provider_player_id=row["provider_player_id"],
                        local_player_id=row["local_player_id"],
                        provider_team_id=row["provider_team_id"],
                        local_team_id=row["local_team_id"],
                        provider_type_raw=row["provider_type_raw"],
                        provider_reason_raw=row["provider_reason_raw"],
                        availability_status=row["availability_status"],
                        absence_category=row["absence_category"],
                        raw_payload=row["raw_payload"],
                        status="ACTIVE",
                        last_seen_at=row["last_seen_at"],
                        updated_at=row["updated_at"],
                    )
                )
                if getattr(result, "rowcount", 0) > 0:
                    continue

            created_records.append(MatchInjury(**row))

        if created_records:
            db.add_all(created_records)
        await db.flush()
        return created_records

    async def get_due_refresh_match_ids(
        self,
        db: AsyncSession,
        *,
        now: datetime,
        limit: int,
    ) -> list[int]:
        if isinstance(limit, bool) or not isinstance(limit, int) or limit <= 0:
            raise ValueError("limit must be a positive integer")

        state = MatchInjurySyncState
        state_join = and_(
            state.local_match_id == Match.local_match_id,
            state.provider == Match.provider,
        )
        success_refresh_due = and_(
            state.sync_status.in_(("SUCCESS", "SUCCESS_EMPTY")),
            state.claim_token.is_(None),
            state.next_eligible_at.is_not(None),
            state.next_eligible_at <= now,
        )
        due = or_(
            state.sync_state_id.is_(None),
            and_(
                state.claim_token.is_not(None),
                or_(
                    state.next_eligible_at.is_(None),
                    state.next_eligible_at <= now,
                ),
                state.sync_status == "PENDING",
            ),
            and_(
                state.claim_token.is_(None),
                state.next_eligible_at.is_not(None),
                state.next_eligible_at <= now,
            ),
            success_refresh_due,
        )
        result = await db.execute(
            select(Match.local_match_id)
            .outerjoin(state, state_join)
            .where(
                Match.provider == "api-football",
                Match.status == "NS",
                or_(state.sync_state_id.is_(None),
                    state.sync_status.notin_(("UNSUPPORTED", "IDENTITY_ERROR"))),
                or_(state.sync_state_id.is_(None),
                    state.sync_status != "FAILED",
                    state.next_eligible_at.is_not(None)),
                or_(state.sync_state_id.is_(None),
                    state.sync_status.notin_(("SUCCESS", "SUCCESS_EMPTY")),
                    state.next_eligible_at.is_not(None)),
                due,
            )
            .order_by(Match.match_time.asc(), Match.local_match_id.asc())
            .limit(limit)
        )
        return [int(local_match_id) for local_match_id in result.scalars().all()]

    async def claim_sync_attempt(
        self,
        db: AsyncSession,
        *,
        local_match_id: int,
        provider: str,
        provider_fixture_id: int,
        claim_token: UUID,
        now: datetime,
        lease_until: datetime,
        eligible: bool,
    ) -> bool:
        if not isinstance(claim_token, UUID):
            raise ValueError("claim_token must be a UUID")
        table = MatchInjurySyncState.__table__
        statement = pg_insert(table).values(
            local_match_id=local_match_id,
            provider=provider,
            provider_fixture_id=provider_fixture_id,
            sync_status="PENDING",
            last_attempt_at=now,
            last_success_at=None,
            last_record_count=None,
            last_error_category=None,
            last_error=None,
            next_eligible_at=lease_until,
            consecutive_failure_count=0,
            claim_token=claim_token,
            created_at=now,
            updated_at=now,
        )
        same_fixture = table.c.provider_fixture_id == statement.excluded.provider_fixture_id
        valid_status = table.c.sync_status.notin_(
            ("UNSUPPORTED", "IDENTITY_ERROR")
        )
        stored_due = and_(
            table.c.next_eligible_at.is_not(None),
            table.c.next_eligible_at <= now,
        )
        successful_or_failed_due = and_(
            table.c.sync_status.in_(("SUCCESS", "SUCCESS_EMPTY", "FAILED")),
            stored_due,
        )
        claimable = or_(
            and_(
                table.c.provider_fixture_id != statement.excluded.provider_fixture_id,
                valid_status,
                table.c.claim_token.is_(None),
                successful_or_failed_due,
            ),
            and_(
                table.c.provider_fixture_id != statement.excluded.provider_fixture_id,
                valid_status,
                table.c.sync_status == "PENDING",
                or_(
                    table.c.next_eligible_at.is_(None),
                    table.c.next_eligible_at <= now,
                ),
            ),
            and_(
                table.c.provider_fixture_id != statement.excluded.provider_fixture_id,
                valid_status,
                table.c.claim_token.is_not(None),
                or_(
                    table.c.next_eligible_at.is_(None),
                    table.c.next_eligible_at <= now,
                ),
                table.c.sync_status == "PENDING",
            ),
            and_(
                table.c.claim_token.is_(None),
                eligible,
                valid_status,
                or_(
                    and_(
                        table.c.sync_status == "PENDING",
                        or_(
                            table.c.next_eligible_at.is_(None),
                            table.c.next_eligible_at <= now,
                        ),
                    ),
                    stored_due,
                ),
            ),
            and_(
                table.c.claim_token.is_not(None),
                or_(
                    table.c.next_eligible_at.is_(None),
                    table.c.next_eligible_at <= now,
                ),
                valid_status,
                table.c.sync_status == "PENDING",
            ),
        )
        upsert = statement.on_conflict_do_update(
            index_elements=[table.c.local_match_id, table.c.provider],
            set_={
                "provider_fixture_id": statement.excluded.provider_fixture_id,
                "sync_status": "PENDING",
                "last_attempt_at": now,
                "last_success_at": case(
                    (same_fixture, table.c.last_success_at),
                    else_=None,
                ),
                "last_record_count": case(
                    (same_fixture, table.c.last_record_count),
                    else_=None,
                ),
                "last_error_category": None,
                "last_error": None,
                "next_eligible_at": lease_until,
                "consecutive_failure_count": case(
                    (same_fixture, table.c.consecutive_failure_count),
                    else_=0,
                ),
                "claim_token": claim_token,
                "updated_at": now,
            },
            where=claimable,
        ).returning(table.c.sync_state_id)
        result = await db.execute(upsert)
        await db.flush()
        return result.scalar_one_or_none() is not None

    async def complete_sync_attempt(
        self,
        db: AsyncSession,
        *,
        local_match_id: int,
        provider: str,
        provider_fixture_id: int,
        claim_token: UUID,
        sync_status: str,
        now: datetime,
        last_record_count: int,
        next_eligible_at: datetime,
    ) -> bool:
        if sync_status not in {"SUCCESS", "SUCCESS_EMPTY"}:
            raise ValueError("sync_status must be SUCCESS or SUCCESS_EMPTY")
        if (
            isinstance(last_record_count, bool)
            or not isinstance(last_record_count, int)
            or last_record_count < 0
        ):
            raise ValueError("last_record_count must be a non-negative integer")
        result = await db.execute(
            update(MatchInjurySyncState)
            .where(
                MatchInjurySyncState.local_match_id == local_match_id,
                MatchInjurySyncState.provider == provider,
                MatchInjurySyncState.provider_fixture_id == provider_fixture_id,
                MatchInjurySyncState.claim_token == claim_token,
            )
            .values(
                sync_status=sync_status,
                last_attempt_at=now,
                last_success_at=now,
                last_record_count=last_record_count,
                last_error_category=None,
                last_error=None,
                next_eligible_at=next_eligible_at,
                consecutive_failure_count=0,
                claim_token=None,
                updated_at=now,
            )
        )
        await db.flush()
        return getattr(result, "rowcount", 0) > 0

    async def fail_sync_attempt(
        self,
        db: AsyncSession,
        *,
        local_match_id: int,
        provider: str,
        provider_fixture_id: int,
        claim_token: UUID,
        now: datetime,
        error_category: str | None,
        error: str | None,
        next_eligible_at: datetime,
    ) -> bool:
        if not isinstance(next_eligible_at, datetime):
            raise ValueError("next_eligible_at must be a datetime")
        if next_eligible_at.tzinfo is None:
            raise ValueError("next_eligible_at must be timezone-aware")
        result = await db.execute(
            update(MatchInjurySyncState)
            .where(
                MatchInjurySyncState.local_match_id == local_match_id,
                MatchInjurySyncState.provider == provider,
                MatchInjurySyncState.provider_fixture_id == provider_fixture_id,
                MatchInjurySyncState.claim_token == claim_token,
            )
            .values(
                sync_status="FAILED",
                last_attempt_at=now,
                last_error_category=(
                    str(error_category).strip()[:50]
                    if error_category
                    else None
                ),
                last_error=str(error).strip() if error else None,
                next_eligible_at=next_eligible_at,
                consecutive_failure_count=(
                    MatchInjurySyncState.consecutive_failure_count + 1
                ),
                claim_token=None,
                updated_at=now,
            )
        )
        await db.flush()
        return getattr(result, "rowcount", 0) > 0

    async def release_sync_claim(
        self,
        db: AsyncSession,
        *,
        local_match_id: int,
        provider: str,
        provider_fixture_id: int,
        claim_token: UUID,
        next_eligible_at: datetime,
    ) -> bool:
        result = await db.execute(
            update(MatchInjurySyncState)
            .where(
                MatchInjurySyncState.local_match_id == local_match_id,
                MatchInjurySyncState.provider == provider,
                MatchInjurySyncState.provider_fixture_id == provider_fixture_id,
                MatchInjurySyncState.claim_token == claim_token,
            )
            .values(
                claim_token=None,
                next_eligible_at=next_eligible_at,
                updated_at=datetime.now(timezone.utc),
            )
        )
        await db.flush()
        return getattr(result, "rowcount", 0) > 0

    async def update_next_eligible_at(
        self,
        db: AsyncSession,
        *,
        local_match_id: int,
        provider: str,
        provider_fixture_id: int,
        next_eligible_at: datetime,
    ) -> bool:
        result = await db.execute(
            update(MatchInjurySyncState)
            .where(
                MatchInjurySyncState.local_match_id == local_match_id,
                MatchInjurySyncState.provider == provider,
                MatchInjurySyncState.provider_fixture_id == provider_fixture_id,
                MatchInjurySyncState.claim_token.is_(None),
            )
            .values(
                next_eligible_at=next_eligible_at,
                updated_at=datetime.now(timezone.utc),
            )
        )
        await db.flush()
        return getattr(result, "rowcount", 0) > 0

    async def get_sync_state(
        self,
        db: AsyncSession,
        local_match_id: int,
        provider: str = "api-football",
    ) -> MatchInjurySyncState | None:
        if (
            isinstance(local_match_id, bool)
            or not isinstance(local_match_id, int)
            or local_match_id <= 0
        ):
            raise ValueError("local_match_id must be a positive integer")
        if not provider or not str(provider).strip():
            raise ValueError("provider is required")

        result = await db.execute(
            select(MatchInjurySyncState).where(
                MatchInjurySyncState.local_match_id == local_match_id,
                MatchInjurySyncState.provider == str(provider).strip(),
            )
        )
        return result.scalar_one_or_none()

    async def upsert_sync_state(
        self,
        db: AsyncSession,
        *,
        local_match_id: int,
        provider: str,
        provider_fixture_id: int,
        sync_status: str,
        last_attempt_at: datetime | None = None,
        last_success_at: datetime | None = None,
        last_record_count: int | None = None,
        last_error_category: str | None = None,
        last_error: str | None = None,
        next_eligible_at: datetime | None = None,
    ) -> None:
        if (
            isinstance(local_match_id, bool)
            or not isinstance(local_match_id, int)
            or local_match_id <= 0
        ):
            raise ValueError("local_match_id must be a positive integer")
        if not provider or not str(provider).strip():
            raise ValueError("provider is required")
        if (
            isinstance(provider_fixture_id, bool)
            or not isinstance(provider_fixture_id, int)
            or provider_fixture_id <= 0
        ):
            raise ValueError("provider_fixture_id must be a positive integer")
        if sync_status not in SYNC_STATUSES:
            raise ValueError("invalid sync_status")
        if last_record_count is not None and (
            isinstance(last_record_count, bool)
            or not isinstance(last_record_count, int)
            or last_record_count < 0
        ):
            raise ValueError("last_record_count must be a non-negative integer or null")

        now = datetime.now(timezone.utc)
        table = MatchInjurySyncState.__table__
        statement = pg_insert(table).values(
            local_match_id=local_match_id,
            provider=str(provider).strip(),
            provider_fixture_id=provider_fixture_id,
            sync_status=sync_status,
            last_attempt_at=last_attempt_at,
            last_success_at=last_success_at,
            last_record_count=last_record_count,
            last_error_category=(
                str(last_error_category).strip() if last_error_category else None
            ),
            last_error=str(last_error).strip() if last_error else None,
            next_eligible_at=next_eligible_at,
            created_at=now,
            updated_at=now,
        )
        upsert = statement.on_conflict_do_update(
            index_elements=[table.c.local_match_id, table.c.provider],
            set_={
                "provider_fixture_id": statement.excluded.provider_fixture_id,
                "sync_status": statement.excluded.sync_status,
                "last_attempt_at": statement.excluded.last_attempt_at,
                "last_success_at": case(
                    (
                        and_(
                            table.c.provider_fixture_id
                            == statement.excluded.provider_fixture_id,
                            statement.excluded.last_success_at.is_(None),
                        ),
                        table.c.last_success_at,
                    ),
                    else_=statement.excluded.last_success_at,
                ),
                "last_record_count": case(
                    (
                        and_(
                            table.c.provider_fixture_id
                            == statement.excluded.provider_fixture_id,
                            statement.excluded.last_record_count.is_(None),
                        ),
                        table.c.last_record_count,
                    ),
                    else_=statement.excluded.last_record_count,
                ),
                "last_error_category": statement.excluded.last_error_category,
                "last_error": statement.excluded.last_error,
                "next_eligible_at": statement.excluded.next_eligible_at,
                "updated_at": statement.excluded.updated_at,
            },
        )
        await db.execute(upsert)
        await db.flush()
