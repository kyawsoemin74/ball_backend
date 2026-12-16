from fastapi import APIRouter, Depends, HTTPException, Query, status, Path
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
import logging
from typing import List, Dict, Any

from app.api.deps import (
    current_active_admin,
    provider_request_context_dependency,
    provider_request_context_manual_dependency,
)
from app.cache import cache_get_json, cache_set_json, make_cache_key
from app.core.config import settings
from app.db import get_db
from app.models.league import League
from app.schemas.league import League as LeagueSchema, LeagueGroupResponse, TopScorersResponse
from app.schemas.standing import StandingResponse
from app.repositories.allowed_league_repository import AllowedLeagueRepository
from app.repositories.league_repository import LeagueRepository
from app.services.football import football_service
from app.services.resource_lock import run_with_resource_lock
from app.services.league_grouping_service import LeagueGroupingService
from app.services.league_read_service import LeagueReadService

router = APIRouter(
    dependencies=[Depends(provider_request_context_dependency)],
)
logger = logging.getLogger(__name__)


@router.get("/{league_id}/topscorers/{season}", response_model=TopScorersResponse)
async def get_league_top_scorers(
    league_id: int = Path(..., gt=0),
    season: int = Path(..., gt=0),
    db: AsyncSession = Depends(get_db),
):
    """Get top scorers for a league and season."""
    result = await football_service.get_league_top_scorers(league_id, season)
    if not result or "error" in result:
        raise HTTPException(status_code=404, detail="Top scorers not found")
    return result


@router.get("/grouped", response_model=List[LeagueGroupResponse])
async def get_grouped_leagues(db: AsyncSession = Depends(get_db)):
    """Return leagues in a frontend-friendly, ordered, grouped structure."""
    allowed_ids = await AllowedLeagueRepository().get_allowed_ids(db)
    cache_key = make_cache_key("leagues_grouped_v2")
    cached = await cache_get_json(cache_key)
    if cached is not None:
        if not allowed_ids:
            return []
        filtered = []
        for group in cached:
            filtered_leagues = [league for league in group.get("leagues", []) if league.get("league_id") in allowed_ids]
            if filtered_leagues:
                filtered.append({**group, "leagues": filtered_leagues})
        league_ids = {
            int(league["league_id"])
            for group in filtered
            for league in group["leagues"]
        }
        current_seasons = await LeagueReadService().get_current_seasons(
            db,
            league_ids,
        )
        for group in filtered:
            for league in group["leagues"]:
                league["season"] = current_seasons.get(int(league["league_id"]))
        return filtered

    leagues = await LeagueRepository().get_all_leagues(db, allowed_ids)
    current_seasons = await LeagueReadService().get_current_seasons(
        db,
        {int(league.league_id) for league in leagues},
    )
    payload = LeagueGroupingService().build_groups(leagues, current_seasons)
    await cache_set_json(cache_key, payload, settings.REDIS_TTL_LEAGUE_TEAM)
    return payload

@router.get("/{league_id}", response_model=LeagueSchema)
async def get_league_details(league_id: int, db: AsyncSession = Depends(get_db)):
    """Get league details, caching in DB and Redis"""
    cache_key = make_cache_key("league_response_v2", league_id)
    cached = await cache_get_json(cache_key)
    allowed_ids = await AllowedLeagueRepository().get_allowed_ids(db)
    if cached is not None:
        if league_id not in allowed_ids:
            raise HTTPException(status_code=404, detail="League not found")
        current_seasons = await LeagueReadService().get_current_seasons(
            db,
            {league_id},
        )
        cached["season"] = current_seasons.get(league_id)
        return cached

    league = await LeagueRepository().get_by_id(db, league_id, allowed_ids)
    if league:
        logger.info(f"League {league_id} fetched from DB")
        payload = LeagueSchema.from_orm(league).dict()
        current_seasons = await LeagueReadService().get_current_seasons(
            db,
            {int(league.league_id)},
        )
        payload["season"] = current_seasons.get(int(league.league_id))
        await cache_set_json(cache_key, payload, settings.REDIS_TTL_LEAGUE_TEAM)
        return payload

    # Fetch from API
    if league_id not in allowed_ids:
        raise HTTPException(status_code=404, detail="League not found")

    result = await football_service.get_league_details(league_id)
    if not result or "response" not in result or not result["response"]:
        raise HTTPException(status_code=404, detail="League not found")

    league_data = result["response"][0]
    upserted_league = await football_service.upsert_league(db, league_data)
    await db.commit()
    logger.info(f"League {league_id} fetched from API and cached")
    payload = LeagueSchema.from_orm(upserted_league).dict()
    current_seasons = await LeagueReadService().get_current_seasons(
        db,
        {int(upserted_league.league_id)},
    )
    payload["season"] = current_seasons.get(int(upserted_league.league_id))
    await cache_set_json(cache_key, payload, settings.REDIS_TTL_LEAGUE_TEAM)
    return payload

@router.get("/{league_id}/standing/{season}", response_model=List[StandingResponse])
async def get_league_standings(
    league_id: int = Path(..., gt=0),
    season: int = Path(..., gt=0, description="The season year"),
    db: AsyncSession = Depends(get_db)
):
    """Get league standings, ensuring fresh data."""
    allowed_ids = await AllowedLeagueRepository().get_allowed_ids(db)
    if league_id not in allowed_ids:
        raise HTTPException(status_code=404, detail="Standings not found")

    result = await football_service.get_cached_standings(db, league_id, season)
    if result is None:
        raise HTTPException(status_code=404, detail="Standings not found")
    return result

@router.post(
    "/sync",
    status_code=status.HTTP_200_OK,
    dependencies=[
        Depends(current_active_admin),
        Depends(provider_request_context_manual_dependency),
    ],
)
async def sync_all_leagues(
    db: AsyncSession = Depends(get_db)
) -> Dict[str, Any]:
    """Admin-only sync for all leagues from API-Football."""
    async def sync() -> Dict[str, Any]:
        try:
            result = await football_service.sync_all_leagues(db=db)
            if not result.get("success"):
                await db.rollback()
                return result
            await db.commit()
            return result
        except Exception:
            await db.rollback()
            raise

    locked, result = await run_with_resource_lock(db, "league", "all", sync)
    if not locked:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="League sync already in progress")
    return result


@router.post(
    "/sync/standings/{league_id}",
    status_code=status.HTTP_200_OK,
    dependencies=[
        Depends(current_active_admin),
        Depends(provider_request_context_manual_dependency),
    ],
)
async def sync_league_standings(
    league_id: int = Path(..., gt=0),
    season: int = Query(2023, gt=0, description="The season year"),
    db: AsyncSession = Depends(get_db)
) -> Dict[str, Any]:
    """Explicitly sync standings for a league and season from API-Sports"""
    async def sync() -> Dict[str, Any]:
        try:
            result = await football_service.sync_standings(db=db, league_id=league_id, season=season)
            if not result.get("success"):
                await db.rollback()
                return result
            await db.commit()
            return result
        except Exception:
            await db.rollback()
            raise

    locked, result = await run_with_resource_lock(
        db,
        "standing",
        f"{league_id}:{season}",
        sync,
    )
    if not locked:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Standings sync already in progress")
    return result