import hashlib
import logging
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timezone
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.injury import MatchInjury
from app.providers.base.football_api_client import ProviderRequestDiagnostic
from app.providers.injury_provider import InjuryProvider, InjuryProviderResult
from app.repositories.injury_repository import InjuryRepository
from app.repositories.match_repository import MatchRepository
from app.repositories.player_repository import PlayerRepository
from app.repositories.team_repository import TeamRepository
from app.services.player_identity_resolution_service import (
    PlayerIdentityResolutionService,
)
from app.services.player_sync_service import PlayerSyncService


logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class InjuryIngestionResult:
    state: str
    local_match_id: int | None = None
    provider_fixture_id: int | None = None
    records_created: int = 0
    records: list[MatchInjury] | None = None
    sync_status: str | None = None
    provider_state: str | None = None
    error_code: str | None = None
    error_message: str | None = None
    diagnostic: ProviderRequestDiagnostic | None = None
    next_eligible_at: datetime | None = None
    freshness: str | None = None
    complete_snapshot: str = "unknown"


@dataclass(frozen=True)
class InjuryPreparationResult:
    state: str
    local_match_id: int | None = None
    provider_fixture_id: int | None = None
    rows: list[dict] | None = None
    provider_state: str | None = None
    error_code: str | None = None
    error_message: str | None = None
    diagnostic: ProviderRequestDiagnostic | None = None
    retry_after: str | None = None
    complete_snapshot: str = "unknown"


class InjuryService:
    """Read service and initial-ingestion boundary for fixture-specific injuries."""

    def __init__(
        self,
        injury_provider: InjuryProvider,
        *,
        match_repository: MatchRepository | None = None,
        player_repository: PlayerRepository | None = None,
        team_repository: TeamRepository | None = None,
        injury_repository: InjuryRepository | None = None,
        player_sync_service: PlayerSyncService | None = None,
        player_identity_resolution_service: (
            PlayerIdentityResolutionService | None
        ) = None,
    ) -> None:
        self.injury_provider = injury_provider
        self.match_repository = match_repository or MatchRepository()
        self.player_repository = player_repository or PlayerRepository()
        self.team_repository = team_repository or TeamRepository()
        self.injury_repository = injury_repository or InjuryRepository()
        if (
            player_identity_resolution_service is None
            and player_sync_service is not None
        ):
            player_identity_resolution_service = getattr(
                player_sync_service,
                "player_identity_resolution_service",
                None,
            )
        self.player_identity_resolution_service = (
            player_identity_resolution_service
            or PlayerIdentityResolutionService(
                player_repository=self.player_repository,
            )
        )
        self.player_sync_service = player_sync_service or PlayerSyncService(
            player_repository=self.player_repository,
            player_identity_resolution_service=self.player_identity_resolution_service,
        )

    async def get_injuries(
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
        if not provider or str(provider).strip() != "api-football":
            raise ValueError("unsupported provider")

        match = await self.match_repository.get_by_id(
            db,
            local_match_id,
        )
        if match is None:
            return []
        return await self.injury_repository.get_by_local_match_id(
            db,
            local_match_id,
            provider=provider,
        )

    @staticmethod
    def _normalize_provider_id(value: object) -> str | None:
        if value is None or isinstance(value, bool):
            return None
        normalized = str(value).strip()
        if not normalized:
            return None
        if normalized.isdecimal():
            normalized = str(int(normalized))
        return normalized

    @staticmethod
    def _is_valid_provider_player_id(provider_player_id: str | None) -> bool:
        if provider_player_id is None or not provider_player_id.isdecimal():
            return False
        try:
            return int(provider_player_id) > 0
        except ValueError:
            return False

    async def _resolve_player_local_id(
        self,
        db: AsyncSession,
        provider_player_id: str | None,
        player_payload: object,
        *,
        create_if_missing: bool,
    ) -> int | None:
        if not self._is_valid_provider_player_id(provider_player_id):
            if create_if_missing:
                logger.warning(
                    "INJURY_PLAYER_IDENTITY_UNRESOLVED provider_player_id=%s "
                    "reason=invalid_provider_player_id",
                    provider_player_id,
                )
            return None

        try:
            resolver = self.player_identity_resolution_service
            resolution = await resolver.resolve_provider_player_identity(
                db,
                "api-football",
                provider_player_id,
                player_data=(
                    player_payload
                    if isinstance(player_payload, dict)
                    else None
                ),
                allow_legacy_reuse=False,
            )
        except Exception:
            logger.exception(
                "INJURY_PLAYER_IDENTITY_LOOKUP_FAILED provider_player_id=%s",
                provider_player_id,
            )
            return None

        if resolution.status == "RESOLVED_EXISTING":
            local_player_id = resolution.local_player_id
            if (
                isinstance(local_player_id, bool)
                or not isinstance(local_player_id, int)
                or local_player_id <= 0
            ):
                logger.error(
                    "INJURY_PLAYER_IDENTITY_INVALID_LOCAL_ID provider_player_id=%s",
                    provider_player_id,
                )
                return None
            if (
                str(resolution.provider).strip().casefold() != "api-football"
                or str(resolution.provider_id).strip() != provider_player_id
            ):
                logger.error(
                    "INJURY_PLAYER_IDENTITY_MISMATCH provider_player_id=%s",
                    provider_player_id,
                )
                return None
            return local_player_id

        if resolution.status != "CREATE_NEW":
            logger.warning(
                "INJURY_PLAYER_IDENTITY_UNRESOLVED provider_player_id=%s "
                "reason=identity_resolution_%s",
                provider_player_id,
                resolution.status,
            )
            return None
        if not create_if_missing:
            return None

        if not isinstance(player_payload, dict):
            logger.warning(
                "INJURY_PLAYER_IDENTITY_UNRESOLVED provider_player_id=%s "
                "reason=player_payload_missing",
                provider_player_id,
            )
            return None
        payload_provider_player_id = self._normalize_provider_id(
            player_payload.get("id")
        )
        if payload_provider_player_id != provider_player_id:
            logger.warning(
                "INJURY_PLAYER_IDENTITY_UNRESOLVED provider_player_id=%s "
                "reason=provider_id_mismatch",
                provider_player_id,
            )
            return None

        player_data = self.player_sync_service.normalize_squad_player(
            {**player_payload, "id": provider_player_id}
        )
        player_name = player_data.get("name") if player_data else None
        if not isinstance(player_name, str) or not player_name.strip():
            logger.warning(
                "INJURY_PLAYER_IDENTITY_UNRESOLVED provider_player_id=%s "
                "reason=player_name_missing",
                provider_player_id,
            )
            return None

        try:
            player = await self.player_sync_service.upsert_player(
                db,
                player_data,
                allow_legacy_reuse=False,
            )
            raw_local_player_id = player.player_id
            if (
                isinstance(raw_local_player_id, bool)
                or not isinstance(raw_local_player_id, int)
                or raw_local_player_id <= 0
            ):
                raise ValueError(
                    "PlayerSyncService returned an invalid local player ID"
                )
            local_player_id = raw_local_player_id
        except Exception:
            logger.exception(
                "INJURY_PLAYER_SYNC_FAILED provider_player_id=%s",
                provider_player_id,
            )
            return None

        if (
            str(getattr(player, "provider", "")).strip().casefold()
            != "api-football"
            or str(getattr(player, "provider_id", "")).strip()
            != provider_player_id
        ):
            logger.error(
                "INJURY_PLAYER_SYNC_IDENTITY_MISMATCH provider_player_id=%s",
                provider_player_id,
            )
            return None
        return local_player_id

    async def ensure_player_identities(
        self,
        db: AsyncSession,
        rows: list[dict],
    ) -> None:
        for row in rows:
            if row.get("local_player_id") is None:
                raw_payload = row.get("raw_payload")
                player_payload = (
                    raw_payload.get("player")
                    if isinstance(raw_payload, dict)
                    else None
                )
                row["local_player_id"] = await self._resolve_player_local_id(
                    db,
                    row.get("provider_player_id"),
                    player_payload,
                    create_if_missing=True,
                )
            if row.get("identity_state") != "COLLISION":
                row["identity_state"] = (
                    "RESOLVED"
                    if row.get("local_player_id") is not None
                    else "UNRESOLVED"
                )

    async def recover_unresolved_player_identities(
        self,
        db: AsyncSession,
        local_match_id: int,
        *,
        provider: str = "api-football",
    ) -> int:
        if str(provider).strip().casefold() != "api-football":
            raise ValueError("unsupported provider")
        records = await self.injury_repository.get_unresolved_player_records(
            db,
            local_match_id,
            provider=provider,
        )
        recovered = 0
        for record in records:
            raw_payload = getattr(record, "raw_payload", None)
            player_payload = (
                raw_payload.get("player")
                if isinstance(raw_payload, dict)
                else None
            )
            local_player_id = await self._resolve_player_local_id(
                db,
                self._normalize_provider_id(
                    getattr(record, "provider_player_id", None)
                ),
                player_payload,
                create_if_missing=True,
            )
            if local_player_id is None:
                if getattr(record, "identity_state", None) == "RESOLVED":
                    await self.injury_repository.update_unresolved_player_identity(
                        db,
                        record.injury_id,
                        identity_state="UNRESOLVED",
                    )
                continue

            identity_state = (
                "COLLISION"
                if getattr(record, "identity_state", None) == "COLLISION"
                else "RESOLVED"
            )
            updated = await self.injury_repository.update_unresolved_player_identity(
                db,
                record.injury_id,
                local_player_id=local_player_id,
                identity_state=identity_state,
            )
            recovered += int(updated)
        return recovered

    @staticmethod
    def _provider_record_error(
        item: object,
        provider_fixture_id: int,
    ) -> str | None:
        if not isinstance(item, dict):
            return "invalid_injury_item"

        fixture = item.get("fixture")
        if not isinstance(fixture, dict) or "id" not in fixture:
            return "missing_fixture_identity"

        raw_fixture_id = fixture.get("id")
        if isinstance(raw_fixture_id, bool) or raw_fixture_id is None:
            return "invalid_fixture_id"
        try:
            item_fixture_id = int(raw_fixture_id)
        except (TypeError, ValueError):
            return "invalid_fixture_id"
        if item_fixture_id != provider_fixture_id:
            return "fixture_mismatch"

        player = item.get("player")
        if not isinstance(player, dict):
            return "missing_or_invalid_player"
        team = item.get("team")
        if not isinstance(team, dict):
            return "missing_or_invalid_team"

        for object_name, nested in (("player", player), ("team", team)):
            if "id" not in nested:
                continue
            raw_id = nested.get("id")
            if raw_id is None:
                continue
            if isinstance(raw_id, bool) or not isinstance(raw_id, (int, str)):
                return f"invalid_{object_name}_id"
            if isinstance(raw_id, str):
                if not raw_id.strip():
                    return f"invalid_{object_name}_id"
            elif raw_id <= 0:
                return f"invalid_{object_name}_id"
        return None

    @staticmethod
    def _provider_fixture_record_error(
        item: object,
        provider_fixture_id: int,
    ) -> str | None:
        if not isinstance(item, dict):
            return "invalid_injury_item"
        fixture = item.get("fixture")
        if not isinstance(fixture, dict) or "id" not in fixture:
            return "missing_fixture_identity"
        raw_fixture_id = fixture.get("id")
        if isinstance(raw_fixture_id, bool) or raw_fixture_id is None:
            return "invalid_fixture_id"
        try:
            item_fixture_id = int(raw_fixture_id)
        except (TypeError, ValueError):
            return "invalid_fixture_id"
        if item_fixture_id != provider_fixture_id:
            return "fixture_mismatch"
        return None

    @staticmethod
    def _provider_nested_record_error(item: object) -> str | None:
        if not isinstance(item, dict):
            return "invalid_injury_item"
        player = item.get("player")
        if not isinstance(player, dict):
            return "missing_or_invalid_player"
        team = item.get("team")
        if not isinstance(team, dict):
            return "missing_or_invalid_team"
        for object_name, nested in (("player", player), ("team", team)):
            if "id" not in nested:
                continue
            raw_id = nested.get("id")
            if raw_id is None:
                continue
            if isinstance(raw_id, bool) or not isinstance(raw_id, (int, str)):
                return f"invalid_{object_name}_id"
            if isinstance(raw_id, str):
                if not raw_id.strip():
                    return f"invalid_{object_name}_id"
            elif raw_id <= 0:
                return f"invalid_{object_name}_id"
        return None

    @classmethod
    def _normalize_fingerprint_text(cls, value: object) -> str:
        if value is None:
            return "<null>"
        normalized = unicodedata.normalize("NFKC", str(value))
        normalized = " ".join(normalized.strip().split()).casefold()
        return normalized if normalized else "<empty>"

    @classmethod
    def _fingerprint(
        cls,
        *,
        provider: str,
        provider_fixture_id: int,
        provider_player_id: object,
        provider_team_id: object,
        provider_type_raw: object,
        provider_reason_raw: object,
    ) -> str:
        player_id = cls._normalize_provider_id(provider_player_id)
        team_id = cls._normalize_provider_id(provider_team_id)
        fields = (
            cls._normalize_fingerprint_text(provider),
            str(int(provider_fixture_id)),
            cls._normalize_fingerprint_text(player_id),
            cls._normalize_fingerprint_text(team_id),
            cls._normalize_fingerprint_text(provider_type_raw),
            cls._normalize_fingerprint_text(provider_reason_raw),
        )
        framed = "".join(
            f"{len(field.encode('utf-8'))}:{field}"
            for field in fields
        )
        return hashlib.sha256(framed.encode("utf-8")).hexdigest()

    @staticmethod
    def _normalize_availability(value: object) -> str:
        normalized = str(value or "").strip().casefold()
        if normalized == "missing fixture":
            return "CONFIRMED_UNAVAILABLE"
        if normalized == "questionable":
            return "QUESTIONABLE"
        return "UNKNOWN"

    @staticmethod
    def _normalize_absence_category(
        provider_type_raw: object,
        provider_reason_raw: object,
    ) -> str:
        text = " ".join(
            [
                str(provider_type_raw or "").strip().casefold(),
                str(provider_reason_raw or "").strip().casefold(),
            ]
        )
        if "suspension" in text or "suspended" in text or "red card" in text:
            return "SUSPENSION"
        if "injury" in text or "injured" in text or "knee" in text or "muscle" in text:
            return "INJURY"
        if text.strip():
            return "OTHER"
        return "UNKNOWN"

    async def ingest_initial(
        self,
        db: AsyncSession,
        local_match_id: int,
    ) -> InjuryIngestionResult:
        preparation = await self.prepare_initial_ingestion(db, local_match_id)
        if preparation.state != "success":
            return InjuryIngestionResult(
                state=preparation.state,
                local_match_id=preparation.local_match_id,
                provider_fixture_id=preparation.provider_fixture_id,
                sync_status=(
                    "FAILED"
                    if preparation.state
                    in {"provider_error", "invalid_response", "identity_error"}
                    else (
                        "SUCCESS_EMPTY"
                        if preparation.state == "success_empty"
                        else None
                    )
                ),
                provider_state=preparation.provider_state,
                error_code=preparation.error_code,
                error_message=preparation.error_message,
                diagnostic=preparation.diagnostic,
            )

        raise RuntimeError(
            "InjuryService cannot persist initial ingestion; use InjurySyncService"
        )

    async def prepare_initial_ingestion(
        self,
        db: AsyncSession,
        local_match_id: int,
        *,
        expected_provider_fixture_id: int | None = None,
    ) -> InjuryPreparationResult:
        if (
            isinstance(local_match_id, bool)
            or not isinstance(local_match_id, int)
            or local_match_id <= 0
        ):
            return InjuryPreparationResult(
                state="identity_error",
                local_match_id=local_match_id,
                error_code="INVALID_LOCAL_MATCH_ID",
            )

        match = await self.match_repository.get_by_id(db, local_match_id)
        if match is None:
            return InjuryPreparationResult(
                state="match_not_found",
                local_match_id=local_match_id,
                error_code="MATCH_NOT_FOUND",
            )
        refresh = getattr(db, "refresh", None)
        if callable(refresh):
            await refresh(
                match,
                attribute_names=[
                    "provider",
                    "provider_fixture_id",
                    "status",
                ],
            )

        provider = str(getattr(match, "provider", "") or "").strip().lower()
        provider_fixture_id = getattr(match, "provider_fixture_id", None)
        if provider != "api-football":
            return InjuryPreparationResult(
                state="identity_error",
                local_match_id=local_match_id,
                provider_fixture_id=(
                    provider_fixture_id
                    if isinstance(provider_fixture_id, int)
                    else None
                ),
                error_code="UNSUPPORTED_PROVIDER",
            )
        if (
            isinstance(provider_fixture_id, bool)
            or not isinstance(provider_fixture_id, int)
            or provider_fixture_id <= 0
        ):
            return InjuryPreparationResult(
                state="identity_error",
                local_match_id=local_match_id,
                error_code="INVALID_PROVIDER_FIXTURE_ID",
            )
        if (
            expected_provider_fixture_id is not None
            and provider_fixture_id != expected_provider_fixture_id
        ):
            return InjuryPreparationResult(
                state="identity_error",
                local_match_id=local_match_id,
                provider_fixture_id=provider_fixture_id,
                error_code="MATCH_IDENTITY_CHANGED",
            )
        if str(getattr(match, "status", "") or "").strip().upper() != "NS":
            return InjuryPreparationResult(
                state="not_eligible",
                local_match_id=local_match_id,
                provider_fixture_id=provider_fixture_id,
                error_code="MATCH_STATUS_NOT_ELIGIBLE",
            )

        rollback = getattr(db, "rollback", None)
        if callable(rollback):
            await rollback()

        provider_result: InjuryProviderResult = await self.injury_provider.get_injuries(
            provider_fixture_id
        )

        if provider_result.state == "provider_error":
            return InjuryPreparationResult(
                state="provider_error",
                local_match_id=local_match_id,
                provider_fixture_id=provider_fixture_id,
                provider_state=provider_result.state,
                error_code=provider_result.error_code,
                error_message=provider_result.error_message,
                diagnostic=provider_result.diagnostic,
                retry_after=provider_result.retry_after,
                complete_snapshot=provider_result.complete_snapshot,
            )

        if provider_result.state == "empty":
            return InjuryPreparationResult(
                state="success_empty",
                local_match_id=local_match_id,
                provider_fixture_id=provider_fixture_id,
                provider_state=provider_result.state,
                complete_snapshot=provider_result.complete_snapshot,
            )

        if provider_result.state == "no_content":
            return InjuryPreparationResult(
                state="invalid_response",
                local_match_id=local_match_id,
                provider_fixture_id=provider_fixture_id,
                provider_state=provider_result.state,
                error_code="provider_no_content",
                retry_after=provider_result.retry_after,
                complete_snapshot=provider_result.complete_snapshot,
            )

        if provider_result.state in {"malformed_response", "invalid_response"}:
            return InjuryPreparationResult(
                state="invalid_response",
                local_match_id=local_match_id,
                provider_fixture_id=provider_fixture_id,
                provider_state=provider_result.state,
                error_code=provider_result.error_code,
                diagnostic=provider_result.diagnostic,
                retry_after=provider_result.retry_after,
                complete_snapshot=provider_result.complete_snapshot,
            )

        if provider_result.state != "success":
            return InjuryPreparationResult(
                state="provider_error",
                local_match_id=local_match_id,
                provider_fixture_id=provider_fixture_id,
                provider_state=provider_result.state,
                error_code=provider_result.error_code,
                diagnostic=provider_result.diagnostic,
                retry_after=provider_result.retry_after,
                complete_snapshot=provider_result.complete_snapshot,
            )

        if (
            not isinstance(provider_result.records, list)
            or not provider_result.records
        ):
            return InjuryPreparationResult(
                state="invalid_response",
                local_match_id=local_match_id,
                provider_fixture_id=provider_fixture_id,
                provider_state="invalid_response",
                error_code="empty_success_response",
                retry_after=provider_result.retry_after,
                complete_snapshot=provider_result.complete_snapshot,
            )

        for item in provider_result.records:
            error_code = self._provider_fixture_record_error(
                item,
                provider_fixture_id,
            )
            if error_code is not None:
                return InjuryPreparationResult(
                    state="invalid_response",
                    local_match_id=local_match_id,
                    provider_fixture_id=provider_fixture_id,
                    provider_state="invalid_response",
                    error_code=error_code,
                )

        for item in provider_result.records:
            error_code = self._provider_nested_record_error(item)
            if error_code is not None:
                return InjuryPreparationResult(
                    state="invalid_response",
                    local_match_id=local_match_id,
                    provider_fixture_id=provider_fixture_id,
                    provider_state="invalid_response",
                    error_code=error_code,
                )

        rows = []
        now = datetime.now(timezone.utc)
        duplicate_fingerprint_counts: dict[str, int] = {}

        for item in provider_result.records:
            player = item.get("player")
            team = item.get("team")
            if not isinstance(player, dict):
                player = {}
            if not isinstance(team, dict):
                team = {}

            provider_player_id = self._normalize_provider_id(player.get("id"))
            provider_team_id = self._normalize_provider_id(team.get("id"))

            local_player_id = None
            local_team_id = None
            identity_state = "UNRESOLVED"

            if provider_player_id is not None:
                local_player_id = await self._resolve_player_local_id(
                    db,
                    provider_player_id,
                    player,
                    create_if_missing=False,
                )
                if local_player_id is not None:
                    identity_state = "RESOLVED"

            if provider_team_id is not None:
                existing_team = await self.team_repository.find_by_provider_identity(
                    db,
                    "api-football",
                    provider_team_id,
                )
                if existing_team is not None:
                    local_team_id = int(existing_team.team_id)

            provider_type_raw = player.get("type")
            provider_reason_raw = player.get("reason")
            fingerprint = self._fingerprint(
                provider="api-football",
                provider_fixture_id=provider_fixture_id,
                provider_player_id=provider_player_id,
                provider_team_id=provider_team_id,
                provider_type_raw=provider_type_raw,
                provider_reason_raw=provider_reason_raw,
            )
            duplicate_fingerprint_counts[fingerprint] = (
                duplicate_fingerprint_counts.get(fingerprint, 0) + 1
            )
            if duplicate_fingerprint_counts[fingerprint] > 1:
                identity_state = "COLLISION"

            rows.append(
                {
                    "local_match_id": local_match_id,
                    "provider": "api-football",
                    "provider_fixture_id": provider_fixture_id,
                    "record_fingerprint": fingerprint,
                    "identity_state": identity_state,
                    "provider_player_id": provider_player_id,
                    "local_player_id": local_player_id,
                    "provider_team_id": provider_team_id,
                    "local_team_id": local_team_id,
                    "provider_type_raw": (
                        str(provider_type_raw).strip()
                        if provider_type_raw is not None
                        else None
                    ),
                    "provider_reason_raw": (
                        str(provider_reason_raw).strip()
                        if provider_reason_raw is not None
                        else None
                    ),
                    "availability_status": self._normalize_availability(provider_type_raw),
                    "absence_category": self._normalize_absence_category(
                        provider_type_raw,
                        provider_reason_raw,
                    ),
                    "raw_payload": item,
                    "status": "ACTIVE",
                    "first_seen_at": now,
                    "last_seen_at": now,
                    "created_at": now,
                    "updated_at": now,
                }
            )

        return InjuryPreparationResult(
            state="success",
            local_match_id=local_match_id,
            provider_fixture_id=provider_fixture_id,
            rows=rows,
            provider_state=provider_result.state,
            retry_after=provider_result.retry_after,
            complete_snapshot=provider_result.complete_snapshot,
        )
