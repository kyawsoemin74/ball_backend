import logging
from datetime import datetime, timedelta, timezone
from math import ceil
from uuid import uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from app.cache import cache_delete, make_cache_key
from app.core.config import settings
from app.db import async_session
from app.providers.player_provider import PlayerProvider
from app.repositories.team_repository import TeamRepository
from app.repositories.team_squad_sync_state_repository import TeamSquadSyncStateRepository
from app.services.base.football_client import FootballAPIClient
from app.services.player_sync_service import PlayerSyncService
from app.services.resource_lock import run_with_resource_lock
from app.monitoring import (
    SQUAD_AUTO_SYNC_ELIGIBLE,
    SQUAD_AUTO_SYNC_BACKLOG,
    SQUAD_AUTO_SYNC_OVERDUE,
    SQUAD_AUTO_SYNC_NEVER_SYNCED,
    SQUAD_AUTO_SYNC_RETRY_WAITING,
    SQUAD_AUTO_SYNC_RUNNING,
    SQUAD_AUTO_SYNC_SHORTFALL,
    SQUAD_AUTO_SYNC_COMPLETE,
    SQUAD_AUTO_SYNC_FAILED,
    SQUAD_AUTO_SYNC_PROVIDER_ATTEMPTS,
    SQUAD_AUTO_SYNC_HTTP_429,
    SQUAD_AUTO_SYNC_STALE_CLAIMS,
    SQUAD_AUTO_SYNC_DAILY_REMAINING,
)


logger = logging.getLogger(__name__)


class SquadAutoSyncService:
    def __init__(
        self,
        *,
        team_repository: TeamRepository | None = None,
        squad_state_repository: TeamSquadSyncStateRepository | None = None,
        player_sync_service: PlayerSyncService | None = None,
        player_provider: PlayerProvider | None = None,
    ) -> None:
        self.team_repository = team_repository or TeamRepository()
        self.squad_state_repository = (
            squad_state_repository or TeamSquadSyncStateRepository()
        )
        client = FootballAPIClient()
        self.player_provider = player_provider or PlayerProvider(client)
        self.player_sync_service = player_sync_service or PlayerSyncService(
            player_provider=self.player_provider,
            client=getattr(self.player_provider, "client", None),
        )

    @staticmethod
    def _retry_delay(retry_count: int) -> timedelta:
        base_seconds = max(1, int(settings.SQUAD_AUTO_SYNC_BASE_RETRY_SECONDS))
        max_seconds = max(base_seconds, int(settings.SQUAD_AUTO_SYNC_MAX_RETRY_SECONDS))
        delay_seconds = min(max_seconds, base_seconds * (2 ** max(0, retry_count - 1)))
        return timedelta(seconds=delay_seconds)

    @staticmethod
    def _retry_after_seconds(snapshot: dict) -> timedelta | None:
        value = snapshot.get("retry_after")
        if value is None:
            return None
        try:
            seconds = int(str(value).strip())
            if seconds >= 0:
                return timedelta(seconds=seconds)
        except (TypeError, ValueError):
            return None
        return None

    @staticmethod
    def _utc_day_start(now: datetime) -> datetime:
        return now.astimezone(timezone.utc).replace(
            hour=0,
            minute=0,
            second=0,
            microsecond=0,
        )

    async def get_remaining_daily_capacity(
        self,
        *,
        candidates: list[tuple[object, object | None]],
        summary: dict,
        now: datetime,
    ) -> int:
        day_start = self._utc_day_start(now)
        completed_today: set[int] = set()
        for team, state in candidates:
            if state is None:
                continue
            if int(getattr(state, "successful_generation", 0) or 0) <= 0:
                continue
            last_complete = getattr(state, "last_complete_at", None)
            if not isinstance(last_complete, datetime):
                continue
            if last_complete.tzinfo is None:
                last_complete = last_complete.replace(tzinfo=timezone.utc)
            if last_complete.astimezone(timezone.utc) >= day_start:
                completed_today.add(int(team.team_id))

        effective_target_remaining = max(
            0,
            int(summary["effective_daily_target"])
            - len(completed_today),
        )
        operational_remaining = max(
            0,
            int(summary["operational_daily_capacity"])
            - len(completed_today),
        )
        return max(
            0,
            min(effective_target_remaining, operational_remaining),
        )

    async def get_capacity_and_backlog(
        self,
        db: AsyncSession,
        *,
        now: datetime | None = None,
    ) -> dict:
        now = now or datetime.now(timezone.utc)
        refresh_days = max(1, int(settings.SQUAD_AUTO_SYNC_REFRESH_DAYS))
        refresh_window = timedelta(days=refresh_days)
        candidates = await self.team_repository.list_squad_auto_sync_candidates(db)

        never_synced: list[int] = []
        overdue: list[int] = []
        due: list[int] = []
        retry_due: list[int] = []
        retry_waiting: list[int] = []
        running: list[int] = []
        failed: list[int] = []
        fresh: list[int] = []

        for team, state in candidates:
            if state is not None and state.sync_status in {
                "CLAIMED",
                "RUNNING",
                "COMMITTING",
            }:
                running.append(team.team_id)
                continue

            if state is not None and state.sync_status in {"FAILED", "EXHAUSTED"}:
                failed.append(team.team_id)
                continue

            if state is None or int(state.successful_generation or 0) <= 0:
                never_synced.append(team.team_id)
                continue

            last_complete = getattr(state, "last_complete_at", None)
            if last_complete is None:
                never_synced.append(team.team_id)
                continue

            if state.sync_status == "RETRY_WAIT":
                next_retry = getattr(state, "next_retry_at", None)
                if next_retry is None or next_retry <= now:
                    retry_due.append(team.team_id)
                else:
                    retry_waiting.append(team.team_id)
                continue

            age = now - last_complete
            if age > refresh_window:
                overdue.append(team.team_id)
            elif age >= refresh_window:
                due.append(team.team_id)
            else:
                fresh.append(team.team_id)

        eligible_count = len(candidates)
        steady_target = (eligible_count + refresh_days - 1) // refresh_days
        catch_up_debt = len(set(never_synced + overdue))
        catch_up_target = (
            (catch_up_debt + max(1, int(settings.SQUAD_AUTO_SYNC_CATCH_UP_DAYS)) - 1)
            // max(1, int(settings.SQUAD_AUTO_SYNC_CATCH_UP_DAYS))
        )
        effective_target = max(steady_target, catch_up_target)
        operational_capacity = max(
            0,
            int(settings.SQUAD_AUTO_SYNC_OPERATIONAL_DAILY_CAPACITY),
        )

        backlog_count = len(set(
            never_synced + overdue + due + retry_due
        ))

        return {
            "eligible_count": eligible_count,
            "never_synced": never_synced,
            "overdue": overdue,
            "due": due,
            "retry_due": retry_due,
            "retry_waiting": retry_waiting,
            "running": running,
            "failed": failed,
            "fresh": fresh,
            "steady_daily_target": steady_target,
            "catch_up_debt": catch_up_debt,
            "catch_up_target": catch_up_target,
            "effective_daily_target": effective_target,
            "operational_daily_capacity": operational_capacity,
            "capacity_shortfall": max(0, effective_target - operational_capacity),
            "backlog_count": backlog_count,
            "refresh_cycle_achievable": operational_capacity >= effective_target,
            "projected_cycle_days": (
                (eligible_count + operational_capacity - 1) // operational_capacity
                if operational_capacity > 0
                else None
            ),
        }

    def _select_batch(
        self,
        candidates: list[tuple[object, object | None]],
        summary: dict,
        batch_limit: int,
    ) -> list[int]:
        category_ids = (
            summary["overdue"]
            + summary["never_synced"]
            + summary["due"]
            + summary["retry_due"]
        )
        selected_set: set[int] = set()
        selected: list[int] = []

        overdue_set = set(summary["overdue"])
        never_set = set(summary["never_synced"])
        due_set = set(summary["due"])
        retry_set = set(summary["retry_due"])

        retry_slot_limit = min(
            batch_limit,
            max(
                0,
                ceil(batch_limit * float(settings.SQUAD_AUTO_SYNC_RETRY_SHARE)),
            ),
        )
        retry_slots = 0

        candidate_map = {
            int(team.team_id): team
            for team, _state in candidates
        }

        for team_id in sorted(overdue_set, key=lambda value: value):
            if len(selected) >= batch_limit:
                break
            if team_id in candidate_map:
                selected.append(team_id)
                selected_set.add(team_id)

        for team_id in sorted(never_set, key=lambda value: value):
            if len(selected) >= batch_limit:
                break
            if team_id not in selected_set:
                selected.append(team_id)
                selected_set.add(team_id)

        for team_id in sorted(due_set, key=lambda value: value):
            if len(selected) >= batch_limit:
                break
            if team_id not in selected_set:
                selected.append(team_id)
                selected_set.add(team_id)

        for team_id in sorted(retry_set, key=lambda value: value):
            if len(selected) >= batch_limit:
                break
            if retry_slots >= retry_slot_limit:
                break
            if team_id in candidate_map and team_id not in selected_set:
                selected.append(team_id)
                selected_set.add(team_id)
                retry_slots += 1

        remaining = [
            team_id
            for team_id in sorted(category_ids)
            if team_id not in selected_set
            and team_id not in retry_set
        ]
        for team_id in remaining:
            if len(selected) >= batch_limit:
                break
            selected.append(team_id)
            selected_set.add(team_id)

        return selected

    async def _mark_running(
        self,
        *,
        team_id: int,
        owner: str,
        claim_token,
    ) -> bool:
        async with async_session() as db:
            marked = await self.squad_state_repository.mark_running(
                db,
                team_id=team_id,
                owner=owner,
                claim_token=claim_token,
            )
            await db.commit()
            return marked

    @staticmethod
    def _classify_provider_failure(snapshot: dict) -> tuple[bool, str]:
        outcome = str(snapshot.get("outcome") or "FAILED")
        http_status = snapshot.get("http_status")
        error_code = str(snapshot.get("error") or outcome).strip().lower()

        if http_status == 429:
            return True, "HTTP_429"
        if isinstance(http_status, int) and 400 <= http_status < 500:
            return False, "HTTP_4XX"
        if isinstance(http_status, int) and http_status >= 500:
            return True, "HTTP_5XX"
        if outcome == "IDENTITY_ERROR":
            return False, "IDENTITY_ERROR"
        if outcome == "PARTIAL":
            return True, "PARTIAL"
        if outcome == "FAILED" and error_code in {
            "missing_api_key",
            "invalid_api_key",
            "authentication_error",
            "configuration_error",
        }:
            return False, "PROVIDER_ERROR"
        if outcome == "FAILED":
            return True, "PROVIDER_ERROR"
        return True, "UNKNOWN"

    async def _record_provider_failure(
        self,
        *,
        team_id: int,
        snapshot: dict,
        now: datetime,
        owner: str,
        claim_token,
        expected_generation: int,
    ) -> dict:
        outcome = str(snapshot.get("outcome") or "FAILED")
        retryable, error_category = self._classify_provider_failure(snapshot)
        http_status = snapshot.get("http_status")

        if error_category == "HTTP_429":
            SQUAD_AUTO_SYNC_HTTP_429.inc()

        SQUAD_AUTO_SYNC_FAILED.labels(
            error_category
        ).inc()

        async with async_session() as db:
            valid = await self.squad_state_repository.validate_claim(
                db,
                team_id=team_id,
                owner=owner,
                claim_token=claim_token,
                now=now,
                expected_generation=expected_generation,
            )
            if valid is None:
                await db.rollback()
                return {
                    "team_id": team_id,
                    "success": False,
                    "outcome": "STALE_CLAIM",
                }
            state = await self.squad_state_repository.get_by_team_id(db, team_id)
            retry_count = int(getattr(state, "retry_count", 0) or 0) if state else 0

            if retryable:
                retry_count += 1
                if retry_count > int(settings.SQUAD_AUTO_SYNC_MAX_RETRIES):
                    sync_status = "EXHAUSTED"
                    next_retry_at = None
                else:
                    sync_status = "RETRY_WAIT"
                    if http_status == 429:
                        retry_delay = self._retry_after_seconds(snapshot)
                    else:
                        retry_delay = None
                    if retry_delay is None:
                        retry_delay = self._retry_delay(retry_count)
                    next_retry_at = now + retry_delay
            else:
                sync_status = "FAILED"
                next_retry_at = None

            await self.squad_state_repository.record_attempt(
                db,
                team_id=team_id,
                outcome=outcome,
                attempted_at=now,
                error_code=str(snapshot.get("error") or outcome)[:100],
                sync_status=sync_status,
                next_retry_at=next_retry_at,
                retry_count=retry_count,
                error_category=(
                    error_category
                ),
                provider_attempt_count=(
                    snapshot.get("provider_attempt_count")
                    if isinstance(snapshot.get("provider_attempt_count"), int)
                    else None
                ),
                page_count=snapshot.get("page_count"),
            )
            await db.commit()

        return {
            "team_id": team_id,
            "success": False,
            "outcome": outcome,
            "sync_status": sync_status,
            "next_retry_at": next_retry_at,
        }

    async def run_batch(self) -> dict:
        if not settings.SQUAD_AUTO_SYNC_ENABLED:
            return {
                "success": True,
                "enabled": False,
                "processed": 0,
                "skipped": "disabled",
            }

        owner = f"squad-auto-sync:{uuid4()}"
        now = datetime.now(timezone.utc)
        batch_results: list[dict] = []

        async with async_session() as db:
            recovered = await self.squad_state_repository.recover_expired_leases(db, now=now)
            if recovered:
                SQUAD_AUTO_SYNC_STALE_CLAIMS.inc(recovered)
            await db.commit()

        async with async_session() as db:
            summary = await self.get_capacity_and_backlog(db, now=now)
            candidates = await self.team_repository.list_squad_auto_sync_candidates(db)
            SQUAD_AUTO_SYNC_ELIGIBLE.set(summary["eligible_count"])
            SQUAD_AUTO_SYNC_BACKLOG.set(summary["backlog_count"])
            SQUAD_AUTO_SYNC_OVERDUE.set(len(summary["overdue"]))
            SQUAD_AUTO_SYNC_NEVER_SYNCED.set(len(summary["never_synced"]))
            SQUAD_AUTO_SYNC_RETRY_WAITING.set(len(summary["retry_waiting"]))
            SQUAD_AUTO_SYNC_RUNNING.set(len(summary["running"]))
            SQUAD_AUTO_SYNC_SHORTFALL.set(summary["capacity_shortfall"])

        remaining_daily_capacity = await self.get_remaining_daily_capacity(
            candidates=candidates,
            summary=summary,
            now=now,
        )
        SQUAD_AUTO_SYNC_DAILY_REMAINING.set(remaining_daily_capacity)
        batch_limit = max(0, int(settings.SQUAD_AUTO_SYNC_BATCH_SIZE))
        batch_limit = min(batch_limit, summary["backlog_count"], remaining_daily_capacity)
        if batch_limit <= 0:
            return {
                "success": True,
                "enabled": True,
                "processed": 0,
                "summary": summary,
                "remaining_daily_capacity": remaining_daily_capacity,
            }

        selected = self._select_batch(candidates, summary, batch_limit)

        for team_id in selected:
            claim_token = uuid4()
            try:
                async with async_session() as db:
                    claimed = await self.squad_state_repository.claim_team(
                        db,
                        team_id=team_id,
                        owner=owner,
                        claim_token=claim_token,
                        now=now,
                        lease_seconds=int(settings.SQUAD_AUTO_SYNC_LEASE_SECONDS),
                    )
                    await db.commit()
            except Exception as exc:
                batch_results.append({
                    "team_id": team_id,
                    "success": False,
                    "outcome": "FAILED",
                    "error": type(exc).__name__,
                })
                continue
            if claimed is None:
                continue
            claimed_generation = int(claimed.successful_generation or 0)

            try:
                marked = await self._mark_running(
                    team_id=team_id,
                    owner=owner,
                    claim_token=claim_token,
                )
            except Exception as exc:
                batch_results.append({
                    "team_id": team_id,
                    "success": False,
                    "outcome": "FAILED",
                    "error": type(exc).__name__,
                })
                continue
            if not marked:
                continue

            try:
                team = await self._get_team(team_id)
            except Exception as exc:
                batch_results.append({
                    "team_id": team_id,
                    "success": False,
                    "outcome": "FAILED",
                    "error": type(exc).__name__,
                })
                continue
            if team is None:
                batch_results.append({
                    "team_id": team_id,
                    "success": False,
                    "outcome": "IDENTITY_ERROR",
                })
                continue

            provider_team_id = str(getattr(team, "provider_id", "") or "").strip()
            try:
                snapshot = await self.player_provider.collect_team_squad(
                    int(provider_team_id)
                )
            except Exception as exc:
                snapshot = {
                    "provider": "api-football",
                    "team_provider_id": provider_team_id,
                    "players": [],
                    "outcome": "FAILED",
                    "provider_request_status": "FAILED",
                    "provider_attempt_count": 1,
                    "page_count": 1,
                    "http_status": None,
                    "retry_after": None,
                    "error": type(exc).__name__,
                }

            provider_attempt_count = snapshot.get("provider_attempt_count")
            if isinstance(provider_attempt_count, int):
                SQUAD_AUTO_SYNC_PROVIDER_ATTEMPTS.inc(provider_attempt_count)
            outcome = snapshot.get("outcome")
            if outcome not in {"SUCCESS_COMPLETE", "SUCCESS_EMPTY"}:
                try:
                    failure = await self._record_provider_failure(
                        team_id=team_id,
                        snapshot=snapshot,
                        now=datetime.now(timezone.utc),
                        owner=owner,
                        claim_token=claim_token,
                        expected_generation=claimed_generation,
                    )
                    batch_results.append(failure)
                except Exception as exc:
                    batch_results.append({
                        "team_id": team_id,
                        "success": False,
                        "outcome": "FAILED",
                        "error": type(exc).__name__,
                    })
                continue

            async with async_session() as db:
                async def persist_snapshot() -> dict:
                    valid = await self.squad_state_repository.validate_claim(
                        db,
                        team_id=team_id,
                        owner=owner,
                        claim_token=claim_token,
                        now=datetime.now(timezone.utc),
                        expected_generation=claimed_generation,
                    )
                    if valid is None:
                        await db.rollback()
                        return {
                            "success": False,
                            "outcome": "STALE_CLAIM",
                            "team_id": team_id,
                        }
                    eligible = await self.team_repository.is_squad_auto_sync_eligible(
                        db,
                        team_id,
                    )
                    if not eligible:
                        valid.sync_status = "PENDING"
                        valid.next_retry_at = None
                        valid.lease_owner = None
                        valid.lease_expires_at = None
                        valid.claim_token = None
                        await db.commit()
                        return {
                            "success": False,
                            "outcome": "INELIGIBLE",
                            "team_id": team_id,
                        }

                    valid.sync_status = "COMMITTING"
                    result = await self.player_sync_service.sync_team_squad(
                        db,
                        team_id,
                        snapshot=snapshot,
                    )
                    await db.commit()
                    if result.get("success"):
                        SQUAD_AUTO_SYNC_COMPLETE.inc()
                        try:
                            await cache_delete(make_cache_key("team", team_id, "squad"))
                        except Exception:
                            logger.exception(
                                "SQUAD_AUTO_SYNC_CACHE_INVALIDATION_FAILED",
                                extra={"team_id": team_id},
                            )
                    return result

                try:
                    locked, result = await run_with_resource_lock(
                        db,
                        "player_squad_photo",
                        team_id,
                        persist_snapshot,
                    )
                except Exception as exc:
                    await db.rollback()
                    batch_results.append({
                        "team_id": team_id,
                        "success": False,
                        "outcome": "FAILED",
                        "error": type(exc).__name__,
                    })
                    continue

                if not locked:
                    await db.rollback()
                    async with async_session() as release_db:
                        state = await self.squad_state_repository.get_by_team_id(
                            release_db,
                            team_id,
                        )
                        if state is not None and state.claim_token == str(claim_token):
                            state.sync_status = "PENDING"
                            state.lease_owner = None
                            state.lease_expires_at = None
                            state.claim_token = None
                        await release_db.commit()
                    batch_results.append({
                        "team_id": team_id,
                        "success": False,
                        "outcome": "TEAM_LOCK_CONFLICT",
                    })
                    continue

                batch_results.append(result)

        return {
            "success": all(
                isinstance(result, dict) and bool(result.get("success"))
                for result in batch_results
            ) if batch_results else True,
            "enabled": True,
            "processed": len(batch_results),
            "summary": summary,
            "remaining_daily_capacity": remaining_daily_capacity,
            "results": batch_results,
        }

    async def _get_team(self, team_id: int):
        async with async_session() as db:
            eligible = await self.team_repository.is_squad_auto_sync_eligible(
                db,
                team_id,
            )
            if not eligible:
                return None
            return await self.team_repository.get_by_id(db, team_id)
