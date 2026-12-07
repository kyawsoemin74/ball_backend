import logging
from typing import Optional

from app.providers.base.football_api_client import FootballAPIClient


logger = logging.getLogger(__name__)


class PlayerProvider:
    """Transport-only provider for player-related API-Football calls."""

    def __init__(self, client: FootballAPIClient) -> None:
        self.client = client

    async def get_player(self, player_id: int) -> Optional[dict]:
        """Get player details by API-Football player ID."""
        return await self.client.get("/players", params={"id": player_id})

    async def get_team_squad(self, team_id: int) -> Optional[dict]:
        """Get team squad - contains player data with rich profile info."""
        return await self.client.get("/players/squads", params={"team": team_id})

    async def collect_team_squad(self, team_id: int) -> dict:
        """Collect and validate a complete Squad snapshot without persistence."""
        team_provider_id = str(team_id).strip()
        if not team_provider_id.isdigit() or int(team_provider_id) <= 0:
            return self._snapshot_result(
                team_provider_id,
                "IDENTITY_ERROR",
                error="invalid requested Team identity",
            )

        pages: list[dict] = []
        requests = 0
        provider_attempt_count = 0
        http_status: int | None = None
        retry_after: str | None = None
        expected_total: int | None = None
        page = 1
        while True:
            try:
                params = (
                    {"team": int(team_provider_id)}
                    if page == 1
                    else {"team": int(team_provider_id), "page": page}
                )
                get_with_metadata = getattr(self.client, "get_with_metadata", None)
                if callable(get_with_metadata):
                    metadata = await get_with_metadata(
                        "/players/squads",
                        params=params,
                        retries=0,
                    )
                    http_status = getattr(metadata, "status_code", None)
                    retry_after = getattr(metadata, "retry_after", None)
                    payload = getattr(metadata, "payload", None)
                    provider_attempt_count += 1
                    if isinstance(http_status, int) and http_status >= 400:
                        requests += 1
                        return self._snapshot_result(
                            team_provider_id,
                            "FAILED",
                            requests=requests,
                            provider_attempt_count=provider_attempt_count,
                            page_count=page,
                            http_status=http_status,
                            retry_after=retry_after,
                            error=(
                                getattr(metadata, "error_code", None)
                                or getattr(metadata, "error_message", None)
                                or f"http_{http_status}"
                            ),
                        )
                else:
                    payload = (
                        await self.get_team_squad(int(team_provider_id))
                        if page == 1
                        else await self.client.get(
                            "/players/squads",
                            params={"team": int(team_provider_id), "page": page},
                        )
                    )
                    provider_attempt_count += 1
            except Exception as exc:
                logger.exception(
                    "PLAYER_SQUAD_PROVIDER_REQUEST_FAILED team_provider_id=%s page=%s",
                    team_provider_id,
                    page,
                )
                provider_attempt_count += 1
                return self._snapshot_result(
                    team_provider_id,
                    "FAILED",
                    requests=requests,
                    provider_attempt_count=provider_attempt_count,
                    page_count=page,
                    http_status=http_status,
                    retry_after=retry_after,
                    error=type(exc).__name__,
                )
            requests += 1

            if payload is None:
                return self._snapshot_result(
                    team_provider_id,
                    "FAILED",
                    requests=requests,
                    provider_attempt_count=provider_attempt_count,
                    page_count=page,
                    http_status=http_status,
                    retry_after=retry_after,
                    error="provider request returned no payload",
                )
            if not isinstance(payload, dict):
                return self._snapshot_result(
                    team_provider_id,
                    "PARTIAL",
                    requests=requests,
                    error="provider response is not an object",
                )
            if self._has_provider_errors(payload.get("errors")):
                return self._snapshot_result(
                    team_provider_id,
                    "FAILED",
                    requests=requests,
                    error="provider returned errors",
                )
            if not isinstance(payload.get("response"), list):
                return self._snapshot_result(
                    team_provider_id,
                    "PARTIAL",
                    requests=requests,
                    error="provider response is missing a response list",
                )
            for item in payload["response"]:
                if not isinstance(item, dict) or not isinstance(item.get("players"), list):
                    return self._snapshot_result(
                        team_provider_id,
                        "PARTIAL",
                        requests=requests,
                        error="provider Squad entry is malformed",
                    )
                team = item.get("team")
                if not isinstance(team, dict):
                    return self._snapshot_result(
                        team_provider_id,
                        "IDENTITY_ERROR",
                        requests=requests,
                        error="provider Squad entry has no Team identity",
                    )
                if str(team.get("id") or "").strip() != team_provider_id:
                    return self._snapshot_result(
                        team_provider_id,
                        "IDENTITY_ERROR",
                        requests=requests,
                        error="provider response Team does not match the requested Team",
                    )

            paging = payload.get("paging")
            if not isinstance(paging, dict):
                return self._snapshot_result(
                    team_provider_id,
                    "PARTIAL",
                    requests=requests,
                    error="provider response is missing pagination metadata",
                )
            current = paging.get("current")
            total = paging.get("total")
            if (
                isinstance(current, bool)
                or not isinstance(current, int)
                or isinstance(total, bool)
                or not isinstance(total, int)
                or current != page
                or total < 1
                or current > total
            ):
                return self._snapshot_result(
                    team_provider_id,
                    "PARTIAL",
                    requests=requests,
                    error="provider pagination metadata is invalid",
                )
            if expected_total is None:
                expected_total = total
            elif total != expected_total:
                return self._snapshot_result(
                    team_provider_id,
                    "PARTIAL",
                    requests=requests,
                    error="provider pagination total changed during collection",
                )

            pages.append(payload)
            if page == expected_total:
                break
            page += 1

        players: dict[str, dict] = {}
        for payload in pages:
            for item in payload["response"]:
                if not isinstance(item, dict) or not isinstance(item.get("players"), list):
                    return self._snapshot_result(
                        team_provider_id,
                        "PARTIAL",
                        requests=requests,
                        error="provider Squad entry is malformed",
                    )
                team = item.get("team")
                if not isinstance(team, dict):
                    return self._snapshot_result(
                        team_provider_id,
                        "IDENTITY_ERROR",
                        requests=requests,
                        error="provider Squad entry has no Team identity",
                    )
                response_team_id = team.get("id")
                if str(response_team_id or "").strip() != team_provider_id:
                    return self._snapshot_result(
                        team_provider_id,
                        "IDENTITY_ERROR",
                        requests=requests,
                        error="provider response Team does not match the requested Team",
                    )

                for player in item["players"]:
                    if not isinstance(player, dict):
                        return self._snapshot_result(
                            team_provider_id,
                            "PARTIAL",
                            requests=requests,
                            error="provider Player entry is malformed",
                        )
                    player_id = player.get("id")
                    provider_player_id = str(player_id or "").strip()
                    name = player.get("name")
                    if (
                        not provider_player_id.isdigit()
                        or int(provider_player_id) <= 0
                        or not isinstance(name, str)
                        or not name.strip()
                    ):
                        return self._snapshot_result(
                            team_provider_id,
                            "IDENTITY_ERROR",
                            requests=requests,
                            error="provider Player identity is invalid",
                        )
                    existing = players.get(provider_player_id)
                    if existing is not None:
                        if existing.get("name", "").strip() != name.strip():
                            return self._snapshot_result(
                                team_provider_id,
                                "IDENTITY_ERROR",
                                requests=requests,
                                error="duplicate provider Player identity has conflicting names",
                            )
                        continue
                    players[provider_player_id] = player

        outcome = "SUCCESS_COMPLETE" if players else "SUCCESS_EMPTY"
        result = self._snapshot_result(
            team_provider_id,
            outcome,
            requests=requests,
            provider_attempt_count=provider_attempt_count,
            page_count=expected_total,
            players=list(players.values()),
        )
        return result

    @staticmethod
    def _has_provider_errors(errors: object) -> bool:
        if errors is None:
            return False
        if isinstance(errors, dict):
            return any(value not in (None, "", [], {}) for value in errors.values())
        if isinstance(errors, (list, tuple, set, str)):
            return bool(errors)
        return bool(errors)

    @staticmethod
    def _snapshot_result(
        team_provider_id: str,
        outcome: str,
        *,
        requests: int = 0,
        players: list[dict] | None = None,
        error: str | None = None,
        provider_attempt_count: int = 0,
        page_count: int | None = None,
        http_status: int | None = None,
        retry_after: str | None = None,
    ) -> dict:
        return {
            "provider": "api-football",
            "team_provider_id": team_provider_id,
            "players": players or [],
            "outcome": outcome,
            "provider_attempt_count": provider_attempt_count,
            "page_count": page_count,
            "http_status": http_status,
            "retry_after": retry_after,
            "provider_request_status": (
                "SUCCESS" if outcome in {"SUCCESS_COMPLETE", "SUCCESS_EMPTY"} else outcome
            ),
            "pagination": {"requests": requests},
            "error": error,
        }

    async def get_fixture_lineups(self, fixture_id: int) -> Optional[dict]:
        """Get fixture lineups - contains player data with position/number info."""
        return await self.client.get("/fixtures/lineups", params={"fixture": fixture_id})

    async def get_fixture_events(self, fixture_id: int) -> Optional[dict]:
        """Get fixture events - contains scorer/assist player data."""
        return await self.client.get("/fixtures/events", params={"fixture": fixture_id})

    async def get_league_top_scorers(self, league_id: int, season: int) -> Optional[dict]:
        """Get top scorers for a league/season - contains player data with stats."""
        return await self.client.get("/players/topscorers", params={"league": league_id, "season": season})
