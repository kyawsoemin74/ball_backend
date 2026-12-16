import logging

from fastapi import APIRouter, Depends, HTTPException, status, Path, Query
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from typing import List, Optional, Dict, Any, Literal
from datetime import date, datetime, timezone

from app.api.deps import (
    current_active_admin,
    provider_request_context_dependency,
    provider_request_context_manual_dependency,
)
from app.cache import cache_get_json, cache_set_json, make_cache_key
from app.core.config import settings
from app.db import async_session, get_db
from app.models.league import League
from app.models.match import Match
from app.models.match_event import MatchEvent
from app.models.match_lineup import MatchLineup
from app.models.odds import Odds
from app.repositories.allowed_league_repository import AllowedLeagueRepository
from app.repositories.h2h_sync_work_repository import H2HSyncWorkRepository
from app.repositories.match_repository import MatchRepository
from app.schemas.match import (
    MatchDateAsianHandicapOdd,
    MatchDateResponse,
    MatchResponse,
    MatchStatisticsResponse,
)
from app.services.analytics_projection_service import log_projection_transaction
from app.services.cache_service import CacheService
from app.services.h2h_service import H2HTeamIdentityUnavailable
from app.services.league_structure_resolver import LeagueStructureResolver
from app.services.active_match_service import active_match_service
from app.services.resource_lock import run_with_resource_lock
from app.services.odds_sync_service import (
    CACHE_INVALIDATION_FAILED,
    CANDIDATE_READY,
    COMMIT_CONFIRMED,
    COMMIT_NOT_APPLIED,
    COMMIT_UNKNOWN,
    IDENTITY_REJECTED,
    IDENTITY_UNAVAILABLE,
    NO_DATA,
    OddsIdentityLookupError,
    OddsMatchIdentityError,
    PERSISTENCE_FAILED,
    PROVIDER_FAILED,
    RETRY_BLOCKED,
    RETRY_STATE_UNAVAILABLE,
    SUCCESS,
    VALIDATION_FAILED,
)
from app.schemas.injury import InjuryRecordResponse, InjuryResponse
from app.models.injury import MatchInjury
from app.repositories.injury_repository import InjuryRepository
from app.services.odds_reconciliation import (
    COMMIT_CONFIRMED_CACHE_PENDING,
    COMMIT_NOT_APPLIED_STATE,
    MANUAL_REVIEW,
)
from app.services.football import football_service, LIVE_STATUSES
from app.repositories.odds_repository import OddsRepository
from app.schemas.injury import InjurySyncResponse
from app.services.injury_sync_service import InjurySyncService
from app.services.injury_service import InjuryService
from app.providers.injury_provider import InjuryProvider
from app.services.base.football_client import FootballAPIClient

router = APIRouter(
    prefix="/matches",
    tags=["matches"],
    dependencies=[Depends(provider_request_context_dependency)],
)
league_structure_resolver = LeagueStructureResolver()
logger = logging.getLogger(__name__)


def _has_availability_data(payload: Any) -> bool:
    """Return True when the payload contains real cached/API data instead of an empty or error response."""
    if payload is None:
        return False

    if isinstance(payload, dict):
        if payload.get("error"):
            return False

        for key in ("response", "odds", "stats", "fixtures", "data", "items"):
            value = payload.get(key)
            if isinstance(value, list):
                return len(value) > 0
            if isinstance(value, dict):
                return bool(value)

        return bool(payload.get("cached") or payload.get("source") in {"database", "api"})

    if isinstance(payload, (list, tuple, set)):
        return len(payload) > 0

    return bool(payload)


async def _coerce_bool_result(value: Any) -> bool:
    if hasattr(value, "__await__"):
        return bool(await value)
    return bool(value)


async def _build_match_availability_flags(match: Match, db: AsyncSession) -> Dict[str, bool]:
    """Compute match detail tab availability flags from existing cached data sources."""
    flags = {
        "has_events": False,
        "has_stats": False,
        "has_lineups": False,
        "has_odds": False,
        "has_h2h": False,
        "has_standings": False,
        "has_predictions": False,
        "has_rankings": False,
        "has_news": False,
        "has_highlights": False,
        "has_comments": False,
        "is_knockout": False,
        "has_bracket": False,
    }

    events_result = await db.execute(select(MatchEvent).where(MatchEvent.match_id == match.match_id).limit(1))
    if events_result.scalar_one_or_none() is not None:
        logger.info("HAS_EVENTS_DB_HIT", extra={"match_id": match.match_id})
        flags["has_events"] = True
    else:
        logger.info("HAS_EVENTS_FALLBACK_CHECK", extra={"match_id": match.match_id})
        # Keep EventService as the single source of truth for event availability across all statuses.
        try:
            cached_or_fresh_events = await football_service.get_cached_match_events(db, match.match_id)
        except Exception:
            cached_or_fresh_events = []

        flags["has_events"] = bool(cached_or_fresh_events)
        if flags["has_events"]:
            logger.info("HAS_EVENTS_FALLBACK_TRUE", extra={"match_id": match.match_id})
        else:
            logger.info("HAS_EVENTS_FALLBACK_FALSE", extra={"match_id": match.match_id})

    try:
        stats_payload = await football_service.get_cached_statistics(db, match.match_id)
    except Exception:
        stats_payload = {}
    flags["has_stats"] = _has_availability_data(stats_payload)

    lineup_result = await db.execute(select(MatchLineup).where(MatchLineup.match_id == match.match_id).limit(1))
    flags["has_lineups"] = lineup_result.scalar_one_or_none() is not None

    flags["has_odds"] = await _coerce_bool_result(_has_odds_available(match.match_id, db))
    flags["has_h2h"] = await _has_h2h_available(match, db)

    structure = await league_structure_resolver.resolve(match, db)
    flags["has_standings"] = structure.has_standings
    if (
        not flags["has_standings"]
        and not structure.is_knockout
        and getattr(match, "status", None) in {"FT", "AET", "PEN", "PST", "CANC", "ABD", "AWD", "WO"}
        and getattr(match, "season", None) is not None
        and str(getattr(getattr(match, "league_obj", None), "season", "")) == str(match.season)
    ):
        flags["has_standings"] = True
    flags["is_knockout"] = structure.is_knockout
    flags["has_bracket"] = structure.has_bracket

    return flags


async def _has_odds_available(match_id: int, db: AsyncSession) -> bool:
    odds_result = await db.execute(select(Odds).where(Odds.fixture_id == match_id).limit(1))
    if odds_result.scalar_one_or_none() is not None:
        return True

    try:
        odds_payload = await football_service.get_cached_odds(db, match_id)
    except Exception:
        odds_payload = {}
    return _has_availability_data(odds_payload)


async def _has_h2h_available(match: Match, db: AsyncSession) -> bool:
    if not match.home_team_id or not match.away_team_id:
        return False

    try:
        h2h_payload = await football_service.get_normalized_h2h(db, match)
    except H2HTeamIdentityUnavailable:
        logger.warning("HAS_H2H_IDENTITY_UNAVAILABLE", extra={"match_id": match.match_id})
        return False
    return bool(h2h_payload and h2h_payload["available"])


# --- GET Routes (Specific Routes First) ---

@router.get("/live_all", response_model=List[MatchResponse])
async def get_all_live_matches(
    db: AsyncSession = Depends(get_db),
):
    """
    Return cached active live matches from the database.
    Live data is kept fresh by the background scheduler polling every 2400 seconds (40 minutes).
    """
    allowed_ids = await AllowedLeagueRepository().get_allowed_ids(db)
    cache_key = make_cache_key("live_matches")
    cached = await cache_get_json(cache_key)
    if cached is not None:
        if not allowed_ids:
            return []
        return [item for item in cached if item.get("league_id") in allowed_ids]

    live_matches = await MatchRepository().get_live_matches(db, allowed_ids)
    payload = [MatchResponse.model_validate(match).model_dump(mode="json") for match in live_matches]
    await cache_set_json(cache_key, payload, settings.REDIS_TTL_LIVE_MATCHES)
    return payload


@router.get("/", response_model=List[MatchResponse])
async def get_all_matches(
    status: Optional[str] = Query(None, description="Filter by status (e.g., FT, NS)"),
    league_id: Optional[int] = Query(None, description="Filter by league ID"),
    skip: int = Query(0, ge=0),
    limit: int = Query(100, le=500),
    db: AsyncSession = Depends(get_db)
):
    """
    ပွဲစဉ်အားလုံးကို Filter အသုံးပြု၍ ရယူရန်။
    """
    allowed_ids = await AllowedLeagueRepository().get_allowed_ids(db)
    matches = await MatchRepository().get_all_matches(db, allowed_ids=allowed_ids, status=status, league_id=league_id, skip=skip, limit=limit)
    return matches


async def _assert_match_allowed(match_id: int, db: AsyncSession) -> Match:
    allowed_ids = await AllowedLeagueRepository().get_allowed_ids(db)
    match = await MatchRepository().get_by_id(db, match_id, allowed_ids)
    if not match:
        raise HTTPException(status_code=404, detail="Match not found")
    return match


@router.get("/{match_id}", response_model=MatchResponse)
async def get_match_by_id(
    match_id: int = Path(..., description="The unique match ID of the match", gt=0),
    db: AsyncSession = Depends(get_db)
):
    """
    Match ID အသုံးပြုပြီး ပွဲစဉ်အသေးစိတ်ကို ရယူရန်။
    (Note: match_id သည် integer ဖြစ်ရပါမည်။)
    """
    match = await _assert_match_allowed(match_id, db)
    availability_flags = await _build_match_availability_flags(match, db)
    response = MatchResponse.model_validate(match)
    return response.model_copy(update=availability_flags)


@router.get(
    "/{match_id}/injuries",
    response_model=InjuryResponse,
)
async def get_match_injuries(
    match_id: int = Path(..., description="The unique local Match ID", gt=0),
    db: AsyncSession = Depends(get_db),
) -> InjuryResponse:
    match = await _assert_match_allowed(match_id, db)
    injury_repository = InjuryRepository()
    records = await injury_repository.get_by_local_match_id(
        db,
        match_id,
        provider="api-football",
        provider_fixture_id=match.provider_fixture_id,
    )
    sync_state = await injury_repository.get_sync_state(
        db,
        match_id,
        "api-football",
    )
    if (
        sync_state is not None
        and sync_state.provider_fixture_id != match.provider_fixture_id
    ):
        sync_state = None
    serialized = [
        InjuryRecordResponse.model_validate(record)
        for record in records
    ]
    return InjuryResponse(
        local_match_id=match_id,
        sync_status=sync_state.sync_status if sync_state is not None else None,
        last_success_at=sync_state.last_success_at if sync_state is not None else None,
        freshness=InjurySyncService.snapshot_freshness(match, sync_state),
        snapshot_completeness="unknown",
        records=serialized,
    )


@router.get("/date/{date_val}", response_model=List[MatchDateResponse])
async def get_matches_by_date(
    date_val: date = Path(..., description="ရက်စွဲအလိုက် ပွဲစဉ်ရှာရန် (Format: YYYY-MM-DD)"),
    db: AsyncSession = Depends(get_db)
):
    """
    သတ်မှတ်ထားသော ရက်စွဲအလိုက် ပွဲစဉ်များကို ရယူရန်။
    Myanmar Timezone (UTC+6:30) aware - returns matches for the full day in Myanmar time.
    """
    allowed_ids = await AllowedLeagueRepository().get_allowed_ids(db)
    matches = await MatchRepository().get_matches_by_date(db, date_val, allowed_ids)
    ordered_matches = MatchRepository.order_matches_for_date(matches)
    if not ordered_matches:
        return []

    date_responses = [MatchDateResponse.model_validate(match) for match in ordered_matches]
    local_match_ids = [match.match_id for match in date_responses]
    asian_handicap_rows = await OddsRepository().get_asian_handicap_for_fixtures(db, local_match_ids)
    odds_by_match_id: dict[int, list[MatchDateAsianHandicapOdd]] = {}
    for odds_row in asian_handicap_rows:
        odds_by_match_id.setdefault(odds_row.fixture_id, []).append(
            MatchDateAsianHandicapOdd(
                selection=odds_row.selection,
                myanmar_odd=odds_row.myanmar_odd,
                giving_team=getattr(odds_row, "giving_team", None),
            )
        )

    return [
        match.model_copy(
            update={"asian_handicap_odds": odds_by_match_id.get(match.match_id, [])}
        )
        for match in date_responses
    ]


@router.get("/{match_id}/events")
async def get_match_events(
    match_id: int = Path(..., gt=0),
    db: AsyncSession = Depends(get_db)
):
    """
    Get match events with smart caching and DB persistence for finished matches.
    """
    await _assert_match_allowed(match_id, db)
    result = await football_service.get_cached_match_events(db, match_id)
    if not result:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Events not found")
    return result


@router.get("/{match_id}/lineup")
async def get_match_lineup(
    match_id: int = Path(..., gt=0),
    db: AsyncSession = Depends(get_db)
):
    """
    Get match lineup for a specific match.
    """
    await _assert_match_allowed(match_id, db)
    result = await football_service.get_cached_match_lineup(db, match_id)
    if not result:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lineup not found")
    return result


@router.get("/h2h/{match_id}/{team1_id}/{team2_id}")
async def get_match_h2h_symmetric(
    match_id: int = Path(..., gt=0),
    team1_id: int = Path(..., gt=0),
    team2_id: int = Path(..., gt=0),
    db: AsyncSession = Depends(get_db)
):
    """
    Get head-to-head statistics with symmetric team key logic and smart persistence.
    """
    await _assert_match_allowed(match_id, db)
    result = await football_service.get_h2h_with_local_team_ids(
        db,
        team1_id,
        team2_id,
        match_id,
    )
    if not result:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="H2H data not found")
    return result


@router.get("/{match_id}/statistics", response_model=MatchStatisticsResponse)
async def get_match_statistics(
    match_id: int = Path(..., gt=0),
    db: AsyncSession = Depends(get_db),
):
    """
    Get normalized match statistics for a specific match using the existing cached API-Football data.
    """
    await _assert_match_allowed(match_id, db)
    result = await football_service.get_normalized_statistics(db, match_id)
    if not result or "error" in result:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Statistics not found")
    return result


@router.get("/{match_id}/odds")
async def get_match_odds(match_id: int = Path(..., gt=0), db: AsyncSession = Depends(get_db)):
    """
    Get stored betting odds for a specific match from the read-only snapshot path.
    """
    # Fallback to Service logic (DB check -> API fetch if needed)
    await _assert_match_allowed(match_id, db)
    result = await football_service.get_cached_odds(db, match_id)
    if "error" in result:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=result["error"])

    return result


@router.post("/{match_id}/heartbeat")
async def heartbeat_match(
    match_id: int = Path(..., gt=0),
    db: AsyncSession = Depends(get_db),
):
    """
    Mark a match as actively viewed and refresh the active-match TTL.
    """
    await _assert_match_allowed(match_id, db)
    ttl_seconds = await active_match_service.mark_match_active(match_id)
    return {"success": True, "match_id": match_id, "ttl_seconds": ttl_seconds}


# --- POST/Sync Routes (Grouped Together) ---

@router.post(
    "/{match_id}/sync/injuries",
    response_model=InjurySyncResponse,
    dependencies=[
        Depends(current_active_admin),
        Depends(provider_request_context_manual_dependency),
    ],
)
async def sync_match_injuries(
    match_id: int = Path(..., description="The unique local Match ID", gt=0),
    db: AsyncSession = Depends(get_db),
) -> InjurySyncResponse:
    match = await _assert_match_allowed(match_id, db)
    if match is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Match not found",
        )

    injury_provider = InjuryProvider(FootballAPIClient())
    injury_service = InjuryService(injury_provider)
    sync_service = InjurySyncService(injury_service)

    try:
        result = await sync_service.sync_initial_ingestion(db, match_id)
        if result.state in {
            "already_completed",
            "success",
            "success_empty",
            "provider_error",
            "invalid_response",
            "identity_error",
            "not_eligible",
            "match_not_found",
        }:
            await db.commit()
        else:
            await db.rollback()
    except Exception:
        await db.rollback()
        raise

    if result.state in {
        "success",
        "success_empty",
        "already_completed",
        "provider_error",
        "invalid_response",
        "identity_error",
        "not_eligible",
    }:
        try:
            await CacheService().delete(make_cache_key("match", match_id, "injuries"))
        except Exception:
            logger.exception("INJURY_CACHE_INVALIDATION_FAILED match_id=%s", match_id)

    response_payload = InjurySyncResponse(
        local_match_id=result.local_match_id,
        provider_fixture_id=result.provider_fixture_id,
        state=result.state,
        sync_status=result.sync_status,
        records_created=result.records_created,
        provider_state=result.provider_state,
        next_eligible_at=result.next_eligible_at,
        freshness=result.freshness,
        snapshot_completeness=result.complete_snapshot,
        error_code=result.error_code,
        error_message=result.error_message,
    )

    if result.state in {"provider_error", "invalid_response"}:
        return JSONResponse(
            status_code=status.HTTP_502_BAD_GATEWAY,
            content=response_payload.model_dump(mode="json"),
        )
    if result.state == "persistence_error":
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=response_payload.model_dump(mode="json"),
        )
    if result.state in {
        "identity_error",
        "match_not_found",
        "not_eligible",
        "stale_claim",
    }:
        http_status = (
            status.HTTP_404_NOT_FOUND
            if result.state == "match_not_found"
            else status.HTTP_409_CONFLICT
        )
        return JSONResponse(
            status_code=http_status,
            content=response_payload.model_dump(mode="json"),
        )
    if result.state in {"lock_conflict", "retry_scheduled"}:
        return JSONResponse(
            status_code=(
                status.HTTP_409_CONFLICT
                if result.state == "lock_conflict"
                else status.HTTP_200_OK
            ),
            content=response_payload.model_dump(mode="json"),
        )
    if result.state not in {
        "success",
        "already_completed",
        "success_empty",
    }:
        return JSONResponse(
            status_code=status.HTTP_502_BAD_GATEWAY,
            content=response_payload.model_dump(mode="json"),
        )

    return response_payload


@router.post(
    "/sync/{match_id}/h2h",
    status_code=status.HTTP_200_OK,
    dependencies=[
        Depends(current_active_admin),
        Depends(provider_request_context_manual_dependency),
    ],
)
async def refresh_h2h_route(
    match_id: int = Path(..., gt=0),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """Explicitly refresh and publish H2H for the canonical local match identity."""
    match = await _assert_match_allowed(match_id, db)
    home_team_id = getattr(match, "home_team_id", None)
    away_team_id = getattr(match, "away_team_id", None)
    if home_team_id is None or away_team_id is None or int(home_team_id) == int(away_team_id):
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="H2H requires a match with two distinct teams")

    async def refresh() -> dict:
        result = await football_service.refresh_h2h(db=db, match_id=match_id)
        if "error" in result:
            await db.rollback()
            raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail="H2H provider refresh failed")

        outcome_data = result.get("data")
        outcome_count = len(outcome_data) if isinstance(outcome_data, list) else 1
        team_ids = sorted((int(home_team_id), int(away_team_id)))
        completed_at = datetime.now(timezone.utc)
        sibling_ids = await H2HSyncWorkRepository().complete_manual(
            db,
            local_match_id=match_id,
            pair_key=f"{team_ids[0]}-{team_ids[1]}",
            match_time=getattr(match, "match_time", None) or completed_at,
            now=completed_at,
            outcome_count=outcome_count,
        )
        await db.commit()
        analytics = result.get("analytics")
        if analytics:
            log_projection_transaction(analytics, "committed")
            analytics = dict(analytics)
            analytics["transaction_outcome"] = "committed"
        for cache_match_id in dict.fromkeys([match_id, *sibling_ids]):
            try:
                await CacheService().delete(
                    make_cache_key("match", "h2h", str(cache_match_id))
                )
            except Exception:
                logger.exception(
                    "H2H refresh cache invalidation failed",
                    extra={"match_id": cache_match_id},
                )
        return {"success": True, "updated": result.get("updated", False), "analytics": analytics}

    async def refresh_with_pair_lock() -> dict:
        pair_locked, result = await run_with_resource_lock(
            db,
            "h2h_pair",
            f"{min(int(home_team_id), int(away_team_id))}-{max(int(home_team_id), int(away_team_id))}",
            refresh,
        )
        if not pair_locked:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="H2H pair refresh already in progress")
        return result

    try:
        locked, result = await run_with_resource_lock(
            db,
            "h2h",
            str(match_id),
            refresh_with_pair_lock,
        )
    except HTTPException:
        raise
    except ValueError as exc:
        await db.rollback()
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
    except Exception:
        await db.rollback()
        raise
    if not locked:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="H2H refresh already in progress")
    return result


@router.post(
    "/sync/{match_id}/odds",
    status_code=status.HTTP_200_OK,
    dependencies=[
        Depends(current_active_admin),
        Depends(provider_request_context_manual_dependency),
    ],
)
async def sync_match_odds_route(
    match_id: int = Path(..., gt=0),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """Synchronize the current Odds snapshot for a canonical local Match."""
    match = await _assert_match_allowed(match_id, db)
    provider_fixture_id = match.provider_fixture_id
    cache_key = make_cache_key("match", match_id, "odds")

    async def sync() -> Dict[str, Any]:
        try:
            retry_state = football_service.odds_sync_service
            eligibility = await retry_state.check_retry_eligibility(db, match_id)
            if eligibility.get("reason") == COMMIT_UNKNOWN:
                await db.rollback()
                return {
                    "status": RETRY_BLOCKED,
                    "success": False,
                    "reason": COMMIT_UNKNOWN,
                }
            if eligibility.get("cache_invalidation_pending"):
                try:
                    async with async_session() as verification_db:
                        state = await retry_state.retry_state_repository.get_by_match_id(
                            verification_db,
                            match_id,
                        )
                        if state is None or not state.attempt_id:
                            raise RuntimeError("Odds cache recovery has no durable attempt evidence")
                        decision = await retry_state.reconcile_refresh_attempt(
                            verification_db,
                            state,
                        )
                        now = datetime.now(timezone.utc)
                        if decision["state"] == COMMIT_CONFIRMED_CACHE_PENDING:
                            reconciliation_state = COMMIT_CONFIRMED_CACHE_PENDING
                            classification = None
                            next_eligible_at = None
                        elif decision["state"] == COMMIT_NOT_APPLIED_STATE:
                            reconciliation_state = COMMIT_NOT_APPLIED_STATE
                            classification = COMMIT_NOT_APPLIED
                            next_eligible_at = retry_state.next_scheduler_attempt(now)
                        else:
                            reconciliation_state = MANUAL_REVIEW
                            classification = COMMIT_UNKNOWN
                            next_eligible_at = None
                        reconciled = await retry_state.retry_state_repository.resolve_reconciliation(
                            verification_db,
                            match_id,
                            attempt_id=state.attempt_id,
                            reconciliation_state=reconciliation_state,
                            reconciled_at=now,
                            next_eligible_at=next_eligible_at,
                            classification=classification,
                            error=decision.get("reason")
                            if reconciliation_state == MANUAL_REVIEW
                            else None,
                        )
                        if not reconciled:
                            raise RuntimeError("Odds refresh attempt changed during cache recovery")
                        await verification_db.commit()
                    if reconciliation_state != COMMIT_CONFIRMED_CACHE_PENDING:
                        await db.rollback()
                        return {
                            "status": RETRY_BLOCKED,
                            "success": False,
                            "reason": classification or decision.get("reason"),
                        }
                except Exception as exc:
                    await db.rollback()
                    logger.exception(
                        "Odds cache recovery verification failed",
                        extra={"match_id": match_id, "failure_type": exc.__class__.__name__},
                    )
                    retry_state.mark_retry_state_unavailable(match_id, exc)
                    return {
                        "status": RETRY_STATE_UNAVAILABLE,
                        "success": False,
                        "reason": "CACHE_RECOVERY_VERIFICATION_FAILED",
                    }
                try:
                    cache_invalidated = await CacheService().delete(cache_key)
                except Exception:
                    logger.exception("Odds cache recovery failed", extra={"match_id": match_id})
                    cache_invalidated = False
                if not cache_invalidated:
                    await db.rollback()
                    return {
                        "status": CACHE_INVALIDATION_FAILED,
                        "success": False,
                        "reason": "CACHE_RECOVERY_REQUIRED",
                    }
                try:
                    await retry_state.retry_state_repository.clear_cache_invalidation_pending(db, match_id)
                    await db.commit()
                except Exception as exc:
                    await db.rollback()
                    retry_state.mark_retry_state_unavailable(match_id, exc)
                    return {
                        "status": RETRY_STATE_UNAVAILABLE,
                        "success": False,
                        "reason": "CACHE_RECOVERY_STATE_CLEAR_FAILED",
                    }
                return {
                    "status": "CACHE_RECOVERED",
                    "success": False,
                    "cache_invalidated": True,
                }

            if not eligibility.get("eligible"):
                await db.rollback()
                return {
                    "status": eligibility.get("status", RETRY_BLOCKED),
                    "success": False,
                    "reason": eligibility.get("reason", "RETRY_BLOCKED"),
                    "next_eligible_at": eligibility.get("next_eligible_at"),
                }

            try:
                async with async_session() as attempt_db:
                    attempt_id = await retry_state.prepare_refresh_attempt(
                        attempt_db,
                        match_id,
                        provider_fixture_id,
                    )
                    await attempt_db.commit()
            except OddsIdentityLookupError as exc:
                await db.rollback()
                logger.exception(
                    "ODDS_MATCH_IDENTITY_LOOKUP_FAILED",
                    extra={"local_match_id": match_id, "failure_type": exc.__class__.__name__},
                )
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail="Odds Match identity unavailable",
                ) from exc
            except OddsMatchIdentityError as exc:
                await db.rollback()
                logger.warning(
                    "ODDS_MATCH_IDENTITY_REJECTED",
                    extra={
                        "local_match_id": match_id,
                        "provider_fixture_id": provider_fixture_id,
                        "reason": exc.reason,
                    },
                )
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail={"status": IDENTITY_REJECTED, "reason": exc.reason},
                ) from exc
            except Exception as exc:
                logger.exception(
                    "ODDS_ATTEMPT_EVIDENCE_WRITE_FAILED",
                    extra={"match_id": match_id, "failure_type": exc.__class__.__name__},
                )
                retry_state.mark_retry_state_unavailable(match_id, exc)
                return {
                    "status": RETRY_STATE_UNAVAILABLE,
                    "success": False,
                    "reason": "ATTEMPT_EVIDENCE_WRITE_FAILED",
                }

            result = await retry_state.refresh_odds(
                db,
                provider_fixture_id,
                cache_key,
                1800,
                local_match_id=match_id,
                attempt_id=attempt_id,
            )
            if result.get("status") != CANDIDATE_READY:
                await db.rollback()
                try:
                    async with async_session() as attempt_db:
                        await retry_state.resolve_attempt_without_candidate(
                            attempt_db,
                            match_id,
                            attempt_id,
                            str(result.get("status", "REFRESH_FAILED")),
                        )
                        await attempt_db.commit()
                except Exception as exc:
                    logger.exception(
                        "ODDS_ATTEMPT_RESOLUTION_FAILED",
                        extra={"match_id": match_id, "failure_type": exc.__class__.__name__},
                    )
                    retry_state.mark_retry_state_unavailable(match_id, exc)
                    return {
                        "status": RETRY_STATE_UNAVAILABLE,
                        "success": False,
                        "reason": "ATTEMPT_RESOLUTION_FAILED",
                    }
                return result

            try:
                candidate_timestamp = result["_transaction_context"]["persistence_rows"][0]["last_updated"]
                await retry_state.retry_state_repository.mark_success_pending_cache(
                    db,
                    match_id,
                    candidate_timestamp,
                )
            except Exception as exc:
                await db.rollback()
                retry_state.mark_retry_state_unavailable(match_id, exc)
                return {
                    "status": RETRY_STATE_UNAVAILABLE,
                    "success": False,
                    "reason": "RETRY_STATE_SUCCESS_WRITE_FAILED",
                }

            try:
                await db.commit()
            except Exception as exc:
                try:
                    await db.rollback()
                except Exception:
                    logger.warning("Odds commit session reset failed", extra={"match_id": match_id})
                context = result.get("_transaction_context", {})
                try:
                    async with async_session() as verification_db:
                        verification = await football_service.odds_sync_service.verify_commit_unknown(
                            verification_db,
                            match_id,
                            provider_fixture_id,
                            context.get("persistence_rows", []),
                        )
                except Exception:
                    logger.exception(
                        "Odds commit verification failed",
                        extra={"match_id": match_id, "failure_type": exc.__class__.__name__},
                    )
                    verification = {"state": COMMIT_UNKNOWN}

                if verification.get("state") == COMMIT_CONFIRMED:
                    result.update({"status": SUCCESS, "success": True, "commit_state": COMMIT_CONFIRMED})
                elif verification.get("state") == COMMIT_NOT_APPLIED:
                    result.update({"status": COMMIT_NOT_APPLIED, "success": False, "commit_state": COMMIT_NOT_APPLIED})
                else:
                    result.update({"status": COMMIT_UNKNOWN, "success": False, "commit_state": COMMIT_UNKNOWN})
            else:
                result.update({"status": SUCCESS, "success": True, "commit_state": COMMIT_CONFIRMED})

            if result.get("status") != SUCCESS:
                return result

            try:
                cache_invalidated = await CacheService().delete(cache_key)
            except Exception:
                logger.exception("Odds refresh cache invalidation failed", extra={"match_id": match_id})
                cache_invalidated = False
            return {
                "status": SUCCESS,
                "success": True,
                "result": result,
                "cache_invalidated": cache_invalidated,
                "cache_state": "CACHE_INVALIDATED" if cache_invalidated else CACHE_INVALIDATION_FAILED,
            }
        except HTTPException:
            raise
        except OddsIdentityLookupError as exc:
            await db.rollback()
            logger.exception(
                "ODDS_MATCH_IDENTITY_LOOKUP_FAILED",
                extra={"local_match_id": match_id, "failure_type": exc.__class__.__name__},
            )
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Odds Match identity unavailable",
            ) from exc
        except Exception:
            await db.rollback()
            logger.exception("Odds refresh failed", extra={"match_id": match_id})
            raise

    try:
        locked, result = await run_with_resource_lock(db, "odds", str(match_id), sync)
    except HTTPException:
        raise
    except Exception:
        await db.rollback()
        raise
    if not locked:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Odds refresh already in progress")

    if result.get("status") == SUCCESS:
        if result.get("cache_invalidated"):
            async def clear_pending() -> None:
                await football_service.odds_sync_service.retry_state_repository.clear_cache_invalidation_pending(
                    db,
                    match_id,
                )
                await db.commit()

            try:
                clear_locked, _ = await run_with_resource_lock(db, "odds", str(match_id), clear_pending)
                if not clear_locked:
                    result["cache_state"] = "CACHE_RECOVERY_PENDING"
            except Exception as exc:
                await db.rollback()
                football_service.odds_sync_service.mark_retry_state_unavailable(match_id, exc)
                result["cache_state"] = "CACHE_RECOVERY_PENDING"
        return {
            "success": True,
            "result": result,
            "cache_invalidated": result.get("cache_invalidated", False),
            "cache_state": result.get("cache_state"),
        }

    if result.get("status") == "CACHE_RECOVERED":
        return {
            "success": True,
            "refreshed": False,
            "cache_invalidated": True,
            "status": "CACHE_RECOVERED",
        }
    if result.get("status") == RETRY_BLOCKED:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=jsonable_encoder(result),
        )
    if result.get("status") == RETRY_STATE_UNAVAILABLE:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=result)
    if result.get("status") == IDENTITY_REJECTED:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=jsonable_encoder(result),
        )
    if result.get("status") == IDENTITY_UNAVAILABLE:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Odds Match identity unavailable",
        )

    if result.get("status") in {
        NO_DATA,
        VALIDATION_FAILED,
        PROVIDER_FAILED,
        PERSISTENCE_FAILED,
        COMMIT_NOT_APPLIED,
        COMMIT_UNKNOWN,
    }:
        state_update = {}
        try:
            state_update = football_service.odds_sync_service.retry_state_update(result)

            async def persist_failure() -> None:
                await football_service.odds_sync_service.retry_state_repository.record_failure(
                    db,
                    match_id,
                    **state_update,
                )
                await db.commit()

            persisted, _ = await run_with_resource_lock(db, "odds", str(match_id), persist_failure)
            if not persisted:
                raise RuntimeError("Odds retry-state lock unavailable")
            football_service.odds_sync_service.mark_retry_state_persisted(match_id)
        except Exception as exc:
            await db.rollback()
            football_service.odds_sync_service.mark_retry_state_unavailable(
                match_id,
                exc,
                state_update.get("provider_cooldown_until"),
            )
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail={"status": RETRY_STATE_UNAVAILABLE, "durable_deferral": False},
            ) from exc

    if result.get("status") == COMMIT_UNKNOWN:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=result)
    raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=result)

@router.post(
    "/sync/{match_id}/lineup",
    status_code=status.HTTP_200_OK,
    dependencies=[
        Depends(current_active_admin),
        Depends(provider_request_context_manual_dependency),
    ],
)
async def sync_match_lineup_route(
    match_id: int = Path(..., gt=0),
    db: AsyncSession = Depends(get_db)
) -> Dict[str, Any]:
    """
    Sync lineup for a specific match from the API and persist it to the database.
    """
    async def sync() -> Dict[str, Any]:
        try:
            result = await football_service.sync_match_lineup(db=db, match_id=match_id)
            if not result.get("success"):
                await db.rollback()
                return result
            await db.commit()
        except Exception:
            await db.rollback()
            raise

        try:
            await CacheService().delete(make_cache_key("lineup", match_id))
        except Exception:
            logger.exception("LINEUP_CACHE_INVALIDATION_PENDING", extra={"match_id": match_id})
        return result

    locked, result = await run_with_resource_lock(db, "lineup", match_id, sync)
    if not locked:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Lineup sync already in progress")
    return result


@router.post(
    "/sync/{match_id}/events",
    status_code=status.HTTP_200_OK,
    dependencies=[
        Depends(current_active_admin),
        Depends(provider_request_context_manual_dependency),
    ],
)
async def sync_match_events(
    match_id: int = Path(..., gt=0),
    operation: Literal["HISTORICAL_BACKFILL"] = Query(...),
    db: AsyncSession = Depends(get_db)
) -> Dict[str, Any]:
    """
    Backfill the first Event snapshot for a finished historical Match.

    Existing Event snapshots are never replaced by this workflow. Historical
    repair is intentionally unsupported.
    """
    async def sync() -> Dict[str, Any]:
        match_result = await db.execute(
            select(Match).where(Match.local_match_id == match_id)
        )
        match = match_result.scalar_one_or_none()
        if match is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Match not found")
        if str(match.status or "").strip().upper() not in {"FT", "AET", "PEN"}:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Historical Event backfill requires a finished Match (FT, AET, or PEN).",
            )
        if match.match_time.tzinfo is None or match.match_time.utcoffset() is None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Historical Event backfill requires a timezone-aware Match time.",
            )
        if match.match_time.astimezone(timezone.utc) >= datetime.now(timezone.utc):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Historical Event backfill is only available after the scheduled Match time.",
            )
        existing_events = await football_service.event_service.event_repository.get_by_match_id(
            db,
            match_id,
        )
        if existing_events:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Historical Event repair is not supported by this endpoint; Event rows already exist.",
            )

        try:
            result = await football_service.sync_match_events(db=db, match_id=match_id)
            if not result.get("success"):
                await db.rollback()
                return {**result, "operation": operation}
            await db.commit()
        except Exception:
            await db.rollback()
            raise
        try:
            invalidated = await CacheService().delete(make_cache_key("match", match_id, "events"))
            if not invalidated:
                logger.error("HISTORICAL_EVENT_BACKFILL_CACHE_INVALIDATION_FAILED match_id=%s", match_id)
        except Exception:
            logger.exception("HISTORICAL_EVENT_BACKFILL_CACHE_INVALIDATION_FAILED match_id=%s", match_id)
        return {**result, "operation": operation}

    locked, result = await run_with_resource_lock(db, "events", match_id, sync)
    if not locked:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Event sync already in progress")
    return result


@router.post(
    "/sync/{match_id}/statistics",
    status_code=status.HTTP_200_OK,
    dependencies=[
        Depends(current_active_admin),
        Depends(provider_request_context_manual_dependency),
    ],
)
async def sync_match_statistics_route(
    match_id: int = Path(..., gt=0),
    db: AsyncSession = Depends(get_db)
) -> Dict[str, Any]:
    """
    Sync statistics for a specific match from the API and persist them to the database.
    """
    async def sync() -> Dict[str, Any]:
        try:
            result = await football_service.sync_match_statistics(db=db, match_id=match_id)
            if not result.get("success"):
                await db.rollback()
                return result
            await db.commit()
        except Exception:
            await db.rollback()
            raise
        try:
            await CacheService().delete(make_cache_key("match", match_id, "statistics"))
        except Exception:
            pass
        return result

    locked, result = await run_with_resource_lock(db, "statistics", match_id, sync)
    if not locked:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Statistics sync already in progress")
    return result


@router.post(
    "/sync/season",
    status_code=status.HTTP_200_OK,
    dependencies=[
        Depends(current_active_admin),
        Depends(provider_request_context_manual_dependency),
    ],
)
async def sync_full_season(
    league_id: int = Query(39, description="The league ID to sync"),
    season: int = Query(2026, description="The season year"),
    db: AsyncSession = Depends(get_db)
) -> Dict[str, Any]:
    """
    သတ်မှတ်ထားသော League နှင့် Season တစ်ခုလုံးအတွက် ပွဲစဉ်များကို Sync လုပ်ရန်။
    """
    async def sync() -> Dict[str, Any]:
        try:
            result = await football_service.sync_full_season(db=db, league=league_id, season=season)
            if not result.get("success"):
                await db.rollback()
                if result.get("error_code") == "LEAGUE_IDENTITY_UNRESOLVED" or str(
                    result.get("state", "")
                ).startswith("IDENTITY_RESOLUTION"):
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail=result,
                    )
                return result
            await db.commit()
            await football_service.apply_active_match_updates(result.get("active_match_updates"))
            try:
                await CacheService().delete(make_cache_key("live_matches"))
            except Exception:
                logger.exception("Fixture sync cache invalidation failed")
            if "final_lineup_candidates" in result:
                await football_service.finalize_pending_lineups(result.get("final_lineup_candidates", []))
            return result
        except Exception:
            await db.rollback()
            raise

    locked, result = await run_with_resource_lock(db, "fixture_query", "global", sync)
    if not locked:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Fixture sync already in progress")
    return result


@router.post(
    "/sync/{date_val}",
    status_code=status.HTTP_200_OK,
    dependencies=[
        Depends(current_active_admin),
        Depends(provider_request_context_manual_dependency),
    ],
)
async def sync_daily_matches(
    date_val: date = Path(..., description="The date to sync (YYYY-MM-DD)"),
    db: AsyncSession = Depends(get_db)
) -> Dict[str, Any]:
    """
    သတ်မှတ်ထားသော ရက်စဉ်အတွက် ပွဲစဉ်များကို API မှ ဆွဲယူပြီး Database တွင် သိမ်းဆည်းရန်။
    """
    async def sync() -> Dict[str, Any]:
        try:
            result = await football_service.sync_daily_fixtures(db=db, target_date=date_val.isoformat())
            if not result.get("success"):
                await db.rollback()
                return result
            await db.commit()
            await football_service.apply_active_match_updates(result.get("active_match_updates"))
            try:
                await CacheService().delete(make_cache_key("live_matches"))
            except Exception:
                logger.exception("Fixture sync cache invalidation failed")
            if "final_lineup_candidates" in result:
                await football_service.finalize_pending_lineups(result.get("final_lineup_candidates", []))
            return result
        except Exception:
            await db.rollback()
            raise

    locked, result = await run_with_resource_lock(db, "fixture_query", "global", sync)
    if not locked:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Fixture sync already in progress")
    return result
