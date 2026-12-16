import logging
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Path, status
from pydantic import BaseModel
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import (
    current_active_admin,
    provider_request_context_manual_dependency,
)
from app.cache import cache_delete, make_cache_key
from app.db import get_db
from app.providers.player_provider import PlayerProvider
from app.services.football import football_service
from app.services.player_sync_service import (
    PlayerIdentityResolutionError,
    PlayerSyncService,
)
from app.services.resource_lock import (
    ResourceLockAcquisitionError,
    run_with_resource_lock,
)

router = APIRouter(
    dependencies=[Depends(provider_request_context_manual_dependency)],
)
logger = logging.getLogger(__name__)


class SquadPhotoSyncResponse(BaseModel):
    success: bool
    team_id: int
    provider_team_id: str
    outcome: str | None = None
    generation: int | None = None
    players_collected: int = 0
    photos_inserted: int = 0
    photos_updated: int = 0
    existing_photos_preserved: int = 0
    players_skipped: int = 0
    invalid_photos: int = 0
    missing_photos: int = 0
    memberships_created: int = 0
    memberships_updated: int = 0
    memberships_closed: int = 0
    error: str | None = None


def build_player_sync_service() -> PlayerSyncService:
    player_provider = PlayerProvider(football_service.client)
    return PlayerSyncService(
        player_provider=player_provider,
        client=football_service.client,
    )


@router.post(
    "/players/squad-photos/sync/{team_id}",
    response_model=SquadPhotoSyncResponse,
    response_model_exclude_unset=True,
)
async def sync_team_squad_photos(
    team_id: int = Path(..., gt=0),
    db: AsyncSession = Depends(get_db),
    _admin=Depends(current_active_admin),
) -> dict[str, Any]:
    """Sync one complete Squad into Player Master and current Membership."""
    service = build_player_sync_service()

    async def sync() -> dict[str, Any]:
        try:
            result = await service.sync_team_squad(db, team_id)
            await db.commit()
            if result.get("outcome") in {"SUCCESS_COMPLETE", "SUCCESS_EMPTY"}:
                cache_key = make_cache_key("team", team_id, "squad")
                try:
                    deleted = await cache_delete(cache_key)
                except Exception:
                    deleted = False
                    logger.exception(
                        "SQUAD_CACHE_INVALIDATION_FAILED",
                        extra={"team_id": team_id, "cache_key": cache_key},
                    )
                if not deleted:
                    logger.warning(
                        "SQUAD_CACHE_INVALIDATION_FAILED",
                        extra={"team_id": team_id, "cache_key": cache_key},
                    )
            return result
        except Exception:
            await db.rollback()
            raise

    try:
        locked, result = await run_with_resource_lock(
            db,
            "player_squad_photo",
            team_id,
            sync,
        )
    except ResourceLockAcquisitionError:
        await db.rollback()
        raise
    except LookupError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc
    except PlayerIdentityResolutionError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    except ConnectionError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    except IntegrityError as exc:
        logger.exception("Squad photo sync identity conflict", extra={"team_id": team_id})
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Squad photo sync encountered a database identity conflict",
        ) from exc
    except SQLAlchemyError as exc:
        logger.exception("Squad photo sync database failure", extra={"team_id": team_id})
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Squad photo sync database operation failed",
        ) from exc
    except Exception as exc:
        logger.exception("Squad photo sync failed", extra={"team_id": team_id})
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Squad photo sync failed",
        ) from exc

    if not locked:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Squad photo sync already in progress",
        )
    if not result.get("success"):
        outcome = result.get("outcome")
        if result.get("error") == "team_not_found":
            raise HTTPException(status_code=404, detail="Team not found")
        if outcome == "IDENTITY_ERROR":
            raise HTTPException(
                status_code=409,
                detail=result.get("error") or "Squad identity conflict",
            )
        if outcome == "PARTIAL":
            raise HTTPException(
                status_code=502,
                detail=result.get("error") or "Squad provider response was incomplete",
            )
        raise HTTPException(
            status_code=503,
            detail=result.get("error") or "Squad synchronization failed",
        )
    return result
