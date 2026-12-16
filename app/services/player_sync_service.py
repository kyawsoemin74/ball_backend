import asyncio
import hashlib
import json
import logging
import random
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlsplit

from sqlalchemy.exc import DBAPIError, MultipleResultsFound
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.player import Player
from app.providers.player_provider import PlayerProvider
from app.repositories.player_repository import PlayerRepository
from app.repositories.player_team_membership_repository import (
    PlayerTeamMembershipRepository,
)
from app.repositories.team_repository import TeamRepository
from app.repositories.player_team_transfer_evidence_repository import (
    PlayerTeamTransferEvidenceRepository,
)
from app.repositories.team_squad_sync_state_repository import TeamSquadSyncStateRepository
from app.services.player_identity_resolution_service import PlayerIdentityResolutionService
from app.services.player_team_membership_service import (
    PlayerMembershipIdentityConflict,
    PlayerTeamMembershipService,
)
from app.services.resource_lock import ResourceLockAcquisitionError

logger = logging.getLogger(__name__)

_RETRYABLE_SNAPSHOT_SQLSTATES = {"40P01", "40001"}


def _database_sqlstate(error: BaseException) -> str | None:
    pending = [error]
    visited = set()
    while pending:
        current = pending.pop()
        if id(current) in visited:
            continue
        visited.add(id(current))
        for attribute in ("sqlstate", "pgcode"):
            sqlstate = getattr(current, attribute, None)
            if sqlstate:
                return str(sqlstate)
        diagnostic = getattr(current, "diag", None)
        sqlstate = getattr(diagnostic, "sqlstate", None)
        if sqlstate:
            return str(sqlstate)
        for attribute in ("orig", "__cause__", "__context__"):
            nested = getattr(current, attribute, None)
            if isinstance(nested, BaseException):
                pending.append(nested)
    return None


class PlayerIdentityResolutionError(RuntimeError):
    """Raised when a provider player cannot be assigned to an exact safe identity."""


class PlayerSyncService:
    """
    Write orchestration for Player Master.
    
    Responsibilities:
    - Normalize provider payload to Player data contract
    - Resolve player identity
    - Call PlayerRepository
    - Transaction orchestration
    
    Does NOT:
    - Call external API directly (uses PlayerProvider)
    - Perform raw SQL (uses PlayerRepository)
    """

    def __init__(
        self,
        player_provider: Optional[PlayerProvider] = None,
        player_repository: Optional[PlayerRepository] = None,
        membership_service: Optional[PlayerTeamMembershipService] = None,
        player_identity_resolution_service: Optional[PlayerIdentityResolutionService] = None,
        client: Any | None = None,
        team_repository: TeamRepository | None = None,
        squad_sync_state_repository: TeamSquadSyncStateRepository | None = None,
    ) -> None:
        if player_provider is not None:
            self.player_provider = player_provider
            self.client = client or getattr(player_provider, "client", None)
        else:
            from app.services.base.football_client import FootballAPIClient

            self.client = client or FootballAPIClient()
            self.player_provider = PlayerProvider(self.client)
        self.player_repository = player_repository or PlayerRepository()
        self.player_identity_resolution_service = player_identity_resolution_service or PlayerIdentityResolutionService(
            player_repository=self.player_repository,
        )
        self.team_repository = team_repository or TeamRepository()
        self.squad_sync_state_repository = (
            squad_sync_state_repository or TeamSquadSyncStateRepository()
        )
        self.transfer_evidence_repository = PlayerTeamTransferEvidenceRepository()
        self.membership_service = membership_service or PlayerTeamMembershipService(
            player_repository=self.player_repository,
            team_repository=self.team_repository,
            membership_repository=PlayerTeamMembershipRepository(),
            evidence_repository=self.transfer_evidence_repository,
            squad_sync_state_repository=self.squad_sync_state_repository,
        )

    @staticmethod
    def build_squad_snapshot_digest(
        provider_team_id: str,
        normalized_players: list[dict[str, Any]],
    ) -> str:
        provider_player_ids = sorted(
            {
                str(player.get("provider_id") or "").strip()
                for player in normalized_players
                if str(player.get("provider_id") or "").strip()
            },
            key=lambda value: int(value),
        )
        canonical = {
            "digest_version": 1,
            "team_provider_id": str(provider_team_id),
            "provider_player_ids": provider_player_ids,
        }
        encoded = json.dumps(
            canonical,
            ensure_ascii=True,
            separators=(",", ":"),
            sort_keys=True,
        ).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()

    def normalize_squad_player(self, squad_player: dict) -> dict:
        """
        Normalize a player from /players/squads endpoint.
        
        Source payload structure:
        {
            "id": 10080,
            "name": "Fábio",
            "age": 45,
            "nationality": "Brazil",
            "position": "Goalkeeper",
            "number": 1,
            "photo": "https://..."
        }
        """
        if not isinstance(squad_player, dict):
            return {}

        player_id = squad_player.get("id")
        if not player_id:
            return {}

        return {
            "provider": "api-football",
            "provider_id": str(player_id),
            "name": squad_player.get("name") or "",
            "nationality": squad_player.get("nationality"),
            "position": squad_player.get("position"),
            "photo": squad_player.get("photo"),
            "height": None,
            "weight": None,
            "preferred_foot": None,
            "birth_date": None,
            "birth_place": None,
            "birth_country": None,
            "first_name": None,
            "last_name": None,
        }

    def normalize_lineup_player(self, lineup_player_entry: dict) -> dict:
        """
        Normalize a player from /fixtures/lineups endpoint.
        
        Source payload structure:
        {
            "player": {
                "id": 10080,
                "name": "Fabio",
                "number": 1,
                "pos": "G",
                "grid": "1:1",
                "photo": None
            }
        }
        """
        if not isinstance(lineup_player_entry, dict):
            return {}

        player_data = lineup_player_entry.get("player", {})
        if not isinstance(player_data, dict):
            return {}

        player_id = player_data.get("id")
        if not player_id:
            return {}

        return {
            "provider": "api-football",
            "provider_id": str(player_id),
            "name": player_data.get("name") or "",
            "position": None,  # Lineup has pos (code), not full position
            "photo": player_data.get("photo"),
            "nationality": None,
            "height": None,
            "weight": None,
            "preferred_foot": None,
            "birth_date": None,
            "birth_place": None,
            "birth_country": None,
            "first_name": None,
            "last_name": None,
        }

    def normalize_event_player(self, event: dict) -> Optional[dict]:
        """
        Normalize a player from /fixtures/events endpoint.
        
        Source payload structure:
        {
            "player": {
                "id": 10017,
                "name": "Ignacio"
            },
            "assist": {
                "id": 123,
                "name": "Some Player"
            }
        }
        """
        if not isinstance(event, dict):
            return None

        player_data = event.get("player")
        if not isinstance(player_data, dict):
            return None

        player_id = player_data.get("id")
        if not player_id:
            return None

        return {
            "provider": "api-football",
            "provider_id": str(player_id),
            "name": player_data.get("name") or "",
            "position": None,
            "photo": None,
            "nationality": None,
            "height": None,
            "weight": None,
            "preferred_foot": None,
            "birth_date": None,
            "birth_place": None,
            "birth_country": None,
            "first_name": None,
            "last_name": None,
        }

    def normalize_event_assist(self, event: dict) -> Optional[dict]:
        """Extract assist player from event."""
        if not isinstance(event, dict):
            return None

        assist_data = event.get("assist")
        if not isinstance(assist_data, dict):
            return None

        player_id = assist_data.get("id")
        if not player_id:
            return None

        return {
            "provider": "api-football",
            "provider_id": str(player_id),
            "name": assist_data.get("name") or "",
            "position": None,
            "photo": None,
            "nationality": None,
            "height": None,
            "weight": None,
            "preferred_foot": None,
            "birth_date": None,
            "birth_place": None,
            "birth_country": None,
            "first_name": None,
            "last_name": None,
        }

    async def ensure_players_exist(
        self, db: AsyncSession, players_data: List[dict]
    ) -> Dict[str, Any]:
        """
        Ensure a list of players exist in the database.
        Idempotent: safe to call multiple times.
        
        Args:
            db: AsyncSession
            players_data: List of normalized player dicts
            
        Returns:
            {
                "success": bool,
                "created": int,
                "updated": int,
                "skipped": int,
                "errors": [...]
            }
        """
        if not players_data:
            return {"success": True, "created": 0, "updated": 0, "skipped": 0, "errors": []}

        created = 0
        updated = 0
        skipped = 0
        errors = []

        for player_data in players_data:
            try:
                provider_id = player_data.get("provider_id")
                if not provider_id:
                    skipped += 1
                    continue

                existing = await self.player_repository.get_by_provider_id(
                    db, str(provider_id), str(player_data.get("provider") or "api-football")
                )
                await self.upsert_player(db, player_data)
                if existing:
                    updated += 1
                else:
                    created += 1

            except Exception as e:
                logger.error(f"Error syncing player {player_data.get('provider_id')}: {e}")
                errors.append(str(e))

        return {
            "success": len(errors) == 0,
            "created": created,
            "updated": updated,
            "skipped": skipped,
            "errors": errors,
        }

    @staticmethod
    def _normalize_photo_url(value: Any) -> str | None:
        if not isinstance(value, str):
            return None
        photo = value.strip()
        if not photo or any(character.isspace() for character in photo):
            return None
        try:
            parsed = urlsplit(photo)
            if parsed.scheme.casefold() not in {"http", "https"} or not parsed.hostname:
                return None
            _ = parsed.port
        except ValueError:
            return None
        return photo

    async def sync_squad_player_photo(
        self,
        db: AsyncSession,
        squad_player: dict,
    ) -> dict[str, str]:
        """Persist only a valid Squad photo for an exact provider player identity."""
        normalized = self.normalize_squad_player(squad_player)
        if not normalized:
            return {"status": "skipped", "reason": "invalid_player"}

        provider = str(normalized.get("provider") or "").strip().casefold()
        provider_id = str(normalized.get("provider_id") or "").strip()
        if not provider or not provider_id.isdigit() or int(provider_id) <= 0:
            return {"status": "skipped", "reason": "invalid_player"}

        photo = self._normalize_photo_url(normalized.get("photo"))
        try:
            existing = await self.player_repository.get_by_provider_id(
                db,
                provider_id,
                provider,
            )
        except MultipleResultsFound as exc:
            raise PlayerIdentityResolutionError(
                "Multiple Player Master records share the provider identity"
            ) from exc
        if photo is None:
            reason = (
                "invalid_photo"
                if normalized.get("photo") not in (None, "")
                else "missing_photo"
            )
            if existing is not None and self._normalize_photo_url(existing.photo):
                return {"status": "preserved", "reason": reason}
            return {"status": "skipped", "reason": reason}

        try:
            resolution = await self.player_identity_resolution_service.resolve_provider_player_identity(
                db,
                provider,
                provider_id,
                player_data={**normalized, "photo": photo},
            )
        except MultipleResultsFound as exc:
            raise PlayerIdentityResolutionError(
                "Multiple Player Master records share the provider identity"
            ) from exc
        if resolution.status == "RESOLVED_EXISTING":
            try:
                existing_player_id = int(existing.player_id) if existing is not None else None
                resolved_player_id = int(resolution.local_player_id)
            except (TypeError, ValueError) as exc:
                raise PlayerIdentityResolutionError(
                    "Player identity could not be resolved safely"
                ) from exc
            if (
                resolution.evidence != "provider+provider_id exact match"
                or existing is None
                or str(getattr(existing, "provider", "")).strip().casefold() != provider
                or str(getattr(existing, "provider_id", "")).strip() != provider_id
                or existing_player_id != resolved_player_id
            ):
                raise PlayerIdentityResolutionError(
                    "Player identity was not resolved by exact provider identity"
                )
        elif resolution.status == "CREATE_NEW":
            if existing is not None:
                raise PlayerIdentityResolutionError(
                    "Player identity resolution conflicts with an existing provider identity"
                )
        else:
            raise PlayerIdentityResolutionError(
                "Player identity could not be resolved safely"
            )

        name = str(normalized.get("name") or "").strip()
        if existing is None and not name:
            return {"status": "skipped", "reason": "invalid_player"}
        if existing is not None:
            name = name or str(getattr(existing, "name", "") or "").strip()
            if self._normalize_photo_url(existing.photo) == photo:
                return {"status": "preserved", "reason": "photo_unchanged"}

        _, outcome = await self.player_repository.upsert_squad_photo(
            db,
            provider=provider,
            provider_id=provider_id,
            name=name,
            photo=photo,
        )
        if outcome == "unchanged":
            # A concurrent writer may persist this same photo after the read above.
            return {"status": "preserved", "reason": "photo_unchanged"}
        if outcome not in {"inserted", "updated"}:
            raise RuntimeError(f"Unexpected squad photo upsert outcome: {outcome!r}")
        return {"status": outcome, "reason": ""}

    async def upsert_player(
        self,
        db: AsyncSession,
        player_data: dict,
        *,
        expected_local_player_id: int | None = None,
        allow_legacy_reuse: bool = True,
    ) -> Player:
        """
        Upsert a single player by (provider, provider_id) through the shared resolver.
        """
        if not isinstance(player_data, dict):
            raise ValueError("player payload must be a dict")

        provider = str(player_data.get("provider") or "api-football").strip().casefold()
        provider_id = str(player_data.get("provider_id") or "").strip()
        if not provider or not provider_id:
            raise ValueError("provider_id is required for provider-backed player creation")

        normalized_player_data = {
            **player_data,
            "provider": provider,
            "provider_id": provider_id,
        }
        for field in (
            "name",
            "first_name",
            "last_name",
            "nationality",
            "birth_place",
            "birth_country",
            "preferred_foot",
            "position",
        ):
            value = normalized_player_data.get(field)
            if isinstance(value, str):
                normalized_player_data[field] = value.strip() or None
        for field in ("birth_date", "height", "weight"):
            value = normalized_player_data.get(field)
            if isinstance(value, str) and not value.strip():
                normalized_player_data[field] = None

        position = normalized_player_data.get("position")
        if isinstance(position, str) and position.upper() in {"G", "D", "M", "F"}:
            normalized_player_data["position"] = None
        if "photo" in normalized_player_data:
            normalized_player_data["photo"] = self._normalize_photo_url(
                normalized_player_data.get("photo")
            )

        if expected_local_player_id is not None:
            if (
                isinstance(expected_local_player_id, bool)
                or not isinstance(expected_local_player_id, int)
                or expected_local_player_id <= 0
            ):
                raise ValueError("expected local player identity is invalid")

        resolution_kwargs: dict[str, Any] = {"player_data": normalized_player_data}
        if not allow_legacy_reuse:
            resolution_kwargs["allow_legacy_reuse"] = False
        resolution = await self.player_identity_resolution_service.resolve_provider_player_identity(
            db,
            provider,
            str(provider_id),
            **resolution_kwargs,
        )

        if resolution.status == "RESOLVED_EXISTING":
            existing = await self.player_repository.get_by_provider_id(db, str(provider_id), provider)
            if existing is None:
                raise PlayerIdentityResolutionError(
                    "Resolver reported existing player but none was found for exact provider identity"
                )
            try:
                existing_player_id = int(existing.player_id)
                resolved_player_id = int(resolution.local_player_id)
            except (TypeError, ValueError) as exc:
                raise PlayerIdentityResolutionError(
                    "Resolved Player identity is invalid"
                ) from exc
            if (
                getattr(existing, "provider", None) != provider
                or str(getattr(existing, "provider_id", "")).strip() != provider_id
                or existing_player_id != resolved_player_id
                or (
                    expected_local_player_id is not None
                    and existing_player_id != expected_local_player_id
                )
            ):
                raise PlayerIdentityResolutionError(
                    "Resolved Player identity conflicts with the exact provider identity"
                )
            if normalized_player_data.get("name") is None:
                normalized_player_data["name"] = getattr(existing, "name", None)
            return await self.player_repository.upsert_one(db, normalized_player_data)

        if resolution.status == "CREATE_NEW":
            if expected_local_player_id is not None:
                raise RuntimeError(
                    f"Expected existing player for provider={provider} provider_id={provider_id}"
                )
            if normalized_player_data.get("name") is None:
                raise ValueError("name is required for new Player Master records")
            return await self.player_repository.upsert_one(db, normalized_player_data)

        raise PlayerIdentityResolutionError(
            "Player identity resolution failed: "
            f"{resolution.status} ({resolution.reason or resolution.evidence or 'unknown reason'})"
        )

    async def sync_team_squad(
        self,
        db: AsyncSession,
        team_id: int,
        snapshot: dict[str, Any] | None = None,
    ) -> Dict[str, Any]:
        """Synchronize one complete provider Squad into Player and Membership rows."""
        from datetime import datetime, timezone

        attempted_at = datetime.now(timezone.utc)
        team = await self.team_repository.get_by_id(db, team_id)
        if team is None:
            return {
                "success": False,
                "outcome": "IDENTITY_ERROR",
                "team_id": team_id,
                "error": "team_not_found",
            }

        provider = str(getattr(team, "provider", "") or "").strip().casefold()
        provider_team_id = str(getattr(team, "provider_id", "") or "").strip()
        if provider != "api-football" or not provider_team_id.isdigit() or int(provider_team_id) <= 0:
            await self.squad_sync_state_repository.record_attempt(
                db,
                team_id=team_id,
                outcome="IDENTITY_ERROR",
                attempted_at=attempted_at,
                error_code="invalid_team_identity",
            )
            return {
                "success": False,
                "outcome": "IDENTITY_ERROR",
                "team_id": team_id,
                "error": "invalid_team_identity",
            }

        try:
            if snapshot is None:
                snapshot = await self.player_provider.collect_team_squad(int(provider_team_id))
        except (DBAPIError, ResourceLockAcquisitionError) as exc:
            logger.exception(
                "PLAYER_SQUAD_COLLECTION_FAILED team_id=%s provider_team_id=%s",
                team_id,
                provider_team_id,
            )
            await self.squad_sync_state_repository.record_attempt(
                db,
                team_id=team_id,
                outcome="FAILED",
                attempted_at=attempted_at,
                error_code=type(exc).__name__,
            )
            return {
                "success": False,
                "outcome": "FAILED",
                "team_id": team_id,
                "provider_team_id": provider_team_id,
                "error": type(exc).__name__,
            }

        outcome = snapshot.get("outcome") if isinstance(snapshot, dict) else None
        if outcome not in {
            "SUCCESS_COMPLETE",
            "SUCCESS_EMPTY",
            "PARTIAL",
            "FAILED",
            "IDENTITY_ERROR",
        }:
            outcome = "PARTIAL"
        if (
            not isinstance(snapshot, dict)
            or str(snapshot.get("team_provider_id", "")) != provider_team_id
        ):
            outcome = "IDENTITY_ERROR"

        if outcome not in {"SUCCESS_COMPLETE", "SUCCESS_EMPTY"}:
            error = snapshot.get("error") if isinstance(snapshot, dict) else None
            await self.squad_sync_state_repository.record_attempt(
                db,
                team_id=team_id,
                outcome=outcome,
                attempted_at=attempted_at,
                error_code=str(error or outcome)[:100],
            )
            return {
                "success": False,
                "outcome": outcome,
                "team_id": team_id,
                "provider_team_id": provider_team_id,
                "error": error,
            }

        raw_players = snapshot.get("players")
        if not isinstance(raw_players, list):
            outcome = "PARTIAL"
            await self.squad_sync_state_repository.record_attempt(
                db,
                team_id=team_id,
                outcome=outcome,
                attempted_at=attempted_at,
                error_code="invalid_player_collection",
            )
            return {
                "success": False,
                "outcome": outcome,
                "team_id": team_id,
                "provider_team_id": provider_team_id,
                "error": "invalid_player_collection",
            }
        if (outcome == "SUCCESS_EMPTY" and raw_players) or (
            outcome == "SUCCESS_COMPLETE" and not raw_players
        ):
            outcome = "IDENTITY_ERROR"
            await self.squad_sync_state_repository.record_attempt(
                db,
                team_id=team_id,
                outcome=outcome,
                attempted_at=attempted_at,
                error_code="snapshot_outcome_mismatch",
            )
            return {
                "success": False,
                "outcome": outcome,
                "team_id": team_id,
                "provider_team_id": provider_team_id,
                "error": "snapshot_outcome_mismatch",
            }

        normalized_players = []
        seen_provider_ids: set[str] = set()
        for raw_player in raw_players:
            normalized = self.normalize_squad_player(raw_player)
            provider_player_id = str(normalized.get("provider_id") or "").strip()
            if (
                not provider_player_id.isdigit()
                or int(provider_player_id) <= 0
                or not str(normalized.get("name") or "").strip()
                or provider_player_id in seen_provider_ids
            ):
                outcome = "IDENTITY_ERROR"
                await self.squad_sync_state_repository.record_attempt(
                    db,
                    team_id=team_id,
                    outcome=outcome,
                    attempted_at=attempted_at,
                    error_code="invalid_or_duplicate_player_identity",
                )
                return {
                    "success": False,
                    "outcome": outcome,
                    "team_id": team_id,
                    "provider_team_id": provider_team_id,
                    "error": "invalid_or_duplicate_player_identity",
                }
            seen_provider_ids.add(provider_player_id)
            normalized_players.append((raw_player, normalized))

        observed_at = datetime.now(timezone.utc)
        membership_rows = []
        photo_counts = {
            "photos_inserted": 0,
            "photos_updated": 0,
            "existing_photos_preserved": 0,
            "players_skipped": 0,
            "invalid_photos": 0,
            "missing_photos": 0,
        }

        snapshot_digest = self.build_squad_snapshot_digest(
            provider_team_id,
            [normalized for _raw_player, normalized in normalized_players],
        )

        async def persist_snapshot_attempt():
            nonlocal membership_rows, photo_counts
            membership_rows = []
            photo_counts = {
                "photos_inserted": 0,
                "photos_updated": 0,
                "existing_photos_preserved": 0,
                "players_skipped": 0,
                "invalid_photos": 0,
                "missing_photos": 0,
            }
            async with db.begin_nested():
                state = await self.squad_sync_state_repository.get_or_create_for_update(
                    db,
                    team_id,
                )
                previous_digest = getattr(
                    state,
                    "last_accepted_snapshot_digest",
                    None,
                )
                previous_digest_version = getattr(
                    state,
                    "snapshot_digest_version",
                    None,
                )
                is_duplicate = (
                    previous_digest == snapshot_digest
                    and previous_digest_version == 1
                )
                is_bootstrap = previous_digest is None
                current_generation = int(
                    getattr(state, "successful_generation", 0) or 0
                )
                if is_duplicate:
                    generation = current_generation
                    advance_generation = False
                elif is_bootstrap and current_generation > 0:
                    generation = current_generation
                    advance_generation = False
                else:
                    generation = current_generation + 1
                    advance_generation = True

                for raw_player, normalized in normalized_players:
                    provider_player_id = normalized["provider_id"]
                    existing = await self.player_repository.get_by_provider_id(
                        db,
                        provider_player_id,
                        provider,
                    )
                    photo = self._normalize_photo_url(normalized.get("photo"))
                    if normalized.get("photo") not in (None, "") and photo is None:
                        photo_counts["invalid_photos"] += 1
                    elif normalized.get("photo") in (None, ""):
                        photo_counts["missing_photos"] += 1

                    player = await self.upsert_player(db, normalized)
                    if existing is None and photo is not None:
                        photo_counts["photos_inserted"] += 1
                    elif existing is not None and photo is not None and existing.photo != photo:
                        photo_counts["photos_updated"] += 1
                    elif existing is not None and photo is None and existing.photo:
                        photo_counts["existing_photos_preserved"] += 1

                    number = raw_player.get("number")
                    if isinstance(number, bool):
                        shirt_number = None
                    elif isinstance(number, int) and number >= 0:
                        shirt_number = number
                    elif isinstance(number, str) and number.strip().isdigit():
                        shirt_number = int(number.strip())
                    else:
                        shirt_number = None
                    membership_rows.append({
                        "player_id": int(player.player_id),
                        "provider_id": provider_player_id,
                        "shirt_number": shirt_number,
                    })

                membership_result = await self.membership_service.record_complete_squad(
                    db,
                    team_id=team_id,
                    provider_team_id=provider_team_id,
                    players=membership_rows,
                    generation=generation,
                    observed_at=observed_at,
                    provider=provider,
                    advance_omission_evidence=advance_generation,
                )
                state = await self.squad_sync_state_repository.record_success(
                    db,
                    team_id=team_id,
                    outcome=outcome,
                    attempted_at=attempted_at,
                    completed_at=observed_at,
                    player_count=len(membership_rows),
                    snapshot_digest=snapshot_digest,
                    snapshot_digest_version=1,
                    advance_generation=advance_generation,
                )
            return state, membership_result

        try:
            for attempt in range(3):
                try:
                    state, membership_result = await persist_snapshot_attempt()
                    break
                except Exception as exc:
                    sqlstate = _database_sqlstate(exc)
                    if (
                        sqlstate not in _RETRYABLE_SNAPSHOT_SQLSTATES
                        or attempt == 2
                    ):
                        raise
                    logger.warning(
                        "Retrying complete squad snapshot after retryable database error "
                        "sqlstate=%s retry=%s",
                        sqlstate,
                        attempt + 1,
                    )
                    await asyncio.sleep(random.uniform(0.01, 0.05) * (attempt + 1))
        except (
            MultipleResultsFound,
            PlayerIdentityResolutionError,
            PlayerMembershipIdentityConflict,
        ) as exc:
            outcome = "IDENTITY_ERROR"
            await self.squad_sync_state_repository.record_attempt(
                db,
                team_id=team_id,
                outcome=outcome,
                attempted_at=attempted_at,
                error_code=type(exc).__name__,
            )
            return {
                "success": False,
                "outcome": outcome,
                "team_id": team_id,
                "provider_team_id": provider_team_id,
                "error": str(exc),
            }

        return {
            "success": True,
            "outcome": outcome,
            "team_id": team_id,
            "provider_team_id": provider_team_id,
            "generation": state.successful_generation,
            "players_collected": len(membership_rows),
            "provider_attempt_count": (
                snapshot.get("provider_attempt_count")
                if isinstance(snapshot, dict)
                else None
            ),
            "page_count": (
                snapshot.get("page_count")
                if isinstance(snapshot, dict)
                else None
            ),
            **photo_counts,
            "memberships_created": membership_result["created"],
            "memberships_updated": membership_result["updated"],
            "memberships_closed": membership_result["closed"],
        }

    async def sync_fixture_lineups(
        self, db: AsyncSession, fixture_id: int
    ) -> Dict[str, Any]:
        """
        Sync all players from fixture lineups.
        """
        try:
            lineups_response = await self.player_provider.get_fixture_lineups(fixture_id)

            if not lineups_response or "response" not in lineups_response:
                return {"success": False, "error": "No lineups data from provider"}

            lineups = lineups_response.get("response", [])

            all_players = []
            for lineup in lineups:
                if not isinstance(lineup, dict):
                    continue

                for section_key in ("startXI", "substitutes"):
                    players_section = lineup.get(section_key, [])
                    for player_entry in players_section:
                        normalized = self.normalize_lineup_player(player_entry)
                        if normalized and normalized.get("provider_id"):
                            all_players.append(normalized)

            if not all_players:
                return {"success": True, "created": 0, "updated": 0, "message": "No players in lineups"}

            result = await self.ensure_players_exist(db, all_players)
            return result

        except Exception as e:
            logger.error(f"Error syncing lineups for fixture {fixture_id}: {e}")
            return {"success": False, "error": str(e)}

    async def sync_fixture_events(
        self, db: AsyncSession, fixture_id: int
    ) -> Dict[str, Any]:
        """
        Sync all players from fixture events.
        """
        try:
            events_response = await self.player_provider.get_fixture_events(fixture_id)

            if not events_response or "response" not in events_response:
                return {"success": False, "error": "No events data from provider"}

            events = events_response.get("response", [])

            all_players = []
            for event in events:
                if not isinstance(event, dict):
                    continue

                # Extract player
                player_normalized = self.normalize_event_player(event)
                if player_normalized and player_normalized.get("provider_id"):
                    all_players.append(player_normalized)

                # Extract assist player
                assist_normalized = self.normalize_event_assist(event)
                if assist_normalized and assist_normalized.get("provider_id"):
                    all_players.append(assist_normalized)

            if not all_players:
                return {"success": True, "created": 0, "updated": 0, "message": "No players in events"}

            # Deduplicate by provider_id
            seen = set()
            unique_players = []
            for player in all_players:
                pid = player.get("provider_id")
                if pid not in seen:
                    seen.add(pid)
                    unique_players.append(player)

            result = await self.ensure_players_exist(db, unique_players)
            return result

        except Exception as e:
            logger.error(f"Error syncing events for fixture {fixture_id}: {e}")
            return {"success": False, "error": str(e)}
