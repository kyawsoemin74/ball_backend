from dataclasses import dataclass, field
from typing import Any, Optional

from app.providers.base.football_api_client import (
    FootballAPIClient,
    ProviderRequestDiagnostic,
)


@dataclass(frozen=True)
class InjuryProviderResult:
    state: str
    status_code: int | None = None
    payload: dict | None = None
    records: list[dict] = field(default_factory=list)
    error_code: str | None = None
    error_message: str | None = None
    exception_type: str | None = None
    retry_after: str | None = None
    complete_snapshot: str = "unknown"
    diagnostic: ProviderRequestDiagnostic | None = None


class InjuryProvider:
    """Transport-only provider for fixture-specific API-Football injury calls."""

    def __init__(self, client: FootballAPIClient) -> None:
        self.client = client

    @staticmethod
    def _has_meaningful_errors(value: object) -> bool:
        if value is None:
            return False
        if isinstance(value, str):
            return bool(value.strip())
        if isinstance(value, dict):
            return any(InjuryProvider._has_meaningful_errors(item) for item in value.values())
        if isinstance(value, (list, tuple, set)):
            return any(InjuryProvider._has_meaningful_errors(item) for item in value)
        return bool(value)

    @staticmethod
    def _provider_error_metadata(value: object) -> dict:
        if not isinstance(value, dict):
            return {}
        errors = value.get("errors")
        if not isinstance(errors, dict):
            return {}
        first_code = None
        messages = []
        for key, error in errors.items():
            if isinstance(error, dict):
                code = error.get("code") or error.get("type")
                message = error.get("message")
                if code and first_code is None:
                    first_code = str(code)
                if message:
                    messages.append(str(message))
            elif error:
                messages.append(str(error))
                if first_code is None:
                    first_code = str(error)
        if not first_code:
            first_code = str(next(iter(errors))) if errors else None
        return {
            "error_code": first_code,
            "error_message": "; ".join(messages) if messages else None,
        }

    async def get_injuries(self, provider_fixture_id: int) -> InjuryProviderResult:
        if (
            isinstance(provider_fixture_id, bool)
            or not isinstance(provider_fixture_id, int)
            or provider_fixture_id <= 0
        ):
            raise ValueError("provider fixture ID must be positive")

        get_with_metadata = getattr(self.client, "get_with_metadata", None)
        if callable(get_with_metadata):
            result = await get_with_metadata(
                "/injuries",
                params={"fixture": provider_fixture_id},
                retries=0,
            )
            status_code = getattr(result, "status_code", None)
            payload = getattr(result, "payload", None)
            error_code = getattr(result, "error_code", None)
            error_message = getattr(result, "error_message", None)
            exception_type = getattr(result, "exception_type", None)
            retry_after = getattr(result, "retry_after", None)
            diagnostic = getattr(result, "diagnostic", None)

            if status_code == 204:
                return InjuryProviderResult(
                    state="no_content",
                    status_code=status_code,
                    payload=None,
                    records=[],
                    error_code=error_code,
                    error_message=error_message,
                    exception_type=exception_type,
                    retry_after=retry_after,
                    complete_snapshot="unknown",
                    diagnostic=diagnostic,
                )

            if exception_type or error_code == "malformed_json":
                if status_code is not None and 200 <= status_code < 300:
                    return InjuryProviderResult(
                        state="malformed_response",
                        status_code=status_code,
                        payload=payload if isinstance(payload, dict) else None,
                        records=[],
                        error_code="malformed_json",
                        error_message=error_message,
                        exception_type=exception_type,
                        retry_after=retry_after,
                        complete_snapshot="unknown",
                        diagnostic=diagnostic,
                    )

            if status_code is not None and status_code >= 400:
                provider_metadata = (
                    self._provider_error_metadata(payload)
                    if isinstance(payload, dict)
                    else {}
                )
                return InjuryProviderResult(
                    state="provider_error",
                    status_code=status_code,
                    payload=payload if isinstance(payload, dict) else None,
                    records=[],
                    error_code=error_code or provider_metadata.get("error_code"),
                    error_message=error_message or provider_metadata.get("error_message"),
                    exception_type=exception_type,
                    retry_after=retry_after,
                    complete_snapshot="unknown",
                    diagnostic=diagnostic,
                )

            if error_code or exception_type:
                return InjuryProviderResult(
                    state="provider_error",
                    status_code=status_code,
                    payload=payload if isinstance(payload, dict) else None,
                    records=[],
                    error_code=error_code,
                    error_message=error_message,
                    exception_type=exception_type,
                    retry_after=retry_after,
                    complete_snapshot="unknown",
                    diagnostic=diagnostic,
                )

            return self._classify_payload(
                payload,
                status_code=status_code,
                retry_after=retry_after,
                provider_fixture_id=provider_fixture_id,
            )

        payload = await self.client.get(
            "/injuries",
            params={"fixture": provider_fixture_id},
        )
        if payload is None:
            return InjuryProviderResult(
                state="provider_error",
                status_code=None,
                payload=None,
                records=[],
                error_code="request_failed",
                complete_snapshot="unknown",
            )
        return self._classify_payload(
            payload,
            provider_fixture_id=provider_fixture_id,
        )

    def _classify_payload(
        self,
        payload: object,
        *,
        status_code: int | None = None,
        retry_after: str | None = None,
        provider_fixture_id: int | None = None,
    ) -> InjuryProviderResult:
        if not isinstance(payload, dict):
            return InjuryProviderResult(
                state="malformed_response",
                status_code=status_code,
                payload=None,
                records=[],
                error_code="invalid_response",
                complete_snapshot="unknown",
                retry_after=retry_after,
            )

        if self._has_meaningful_errors(payload.get("errors")):
            provider_metadata = self._provider_error_metadata(payload)
            return InjuryProviderResult(
                state="provider_error",
                status_code=status_code,
                payload=payload,
                records=[],
                error_code=provider_metadata.get("error_code"),
                error_message=provider_metadata.get("error_message"),
                retry_after=retry_after,
                complete_snapshot="unknown",
            )

        if "response" not in payload:
            return InjuryProviderResult(
                state="invalid_response",
                status_code=status_code,
                payload=payload,
                records=[],
                error_code="missing_response_field",
                complete_snapshot="unknown",
                retry_after=retry_after,
            )

        response = payload.get("response")
        if not isinstance(response, list):
            return InjuryProviderResult(
                state="invalid_response",
                status_code=status_code,
                payload=payload,
                records=[],
                error_code="invalid_response_field",
                complete_snapshot="unknown",
                retry_after=retry_after,
            )

        if not response:
            return InjuryProviderResult(
                state="empty",
                status_code=status_code or 200,
                payload=payload,
                records=[],
                complete_snapshot="unknown",
                retry_after=retry_after,
            )

        records = []
        for item in response:
            if not isinstance(item, dict):
                return InjuryProviderResult(
                    state="malformed_response",
                    status_code=status_code,
                    payload=payload,
                    records=[],
                    error_code="invalid_injury_item",
                    complete_snapshot="unknown",
                    retry_after=retry_after,
                )
            fixture = item.get("fixture")
            if not isinstance(fixture, dict) or "id" not in fixture:
                return InjuryProviderResult(
                    state="invalid_response",
                    status_code=status_code,
                    payload=payload,
                    records=[],
                    error_code="missing_fixture_identity",
                    complete_snapshot="unknown",
                    retry_after=retry_after,
                )
            raw_fixture_id = fixture.get("id")
            try:
                if isinstance(raw_fixture_id, bool):
                    raise ValueError
                item_fixture_id = int(raw_fixture_id)
            except (TypeError, ValueError):
                return InjuryProviderResult(
                    state="invalid_response",
                    status_code=status_code,
                    payload=payload,
                    records=[],
                    error_code="invalid_fixture_id",
                    complete_snapshot="unknown",
                    retry_after=retry_after,
                )
            if provider_fixture_id is not None and item_fixture_id != provider_fixture_id:
                return InjuryProviderResult(
                    state="invalid_response",
                    status_code=status_code,
                    payload=payload,
                    records=[],
                    error_code="fixture_mismatch",
                    complete_snapshot="unknown",
                    retry_after=retry_after,
                )

        for item in response:
            player = item.get("player")
            if not isinstance(player, dict):
                return InjuryProviderResult(
                    state="invalid_response",
                    status_code=status_code,
                    payload=payload,
                    records=[],
                    error_code="missing_or_invalid_player",
                    complete_snapshot="unknown",
                    retry_after=retry_after,
                )
            team = item.get("team")
            if not isinstance(team, dict):
                return InjuryProviderResult(
                    state="invalid_response",
                    status_code=status_code,
                    payload=payload,
                    records=[],
                    error_code="missing_or_invalid_team",
                    complete_snapshot="unknown",
                    retry_after=retry_after,
                )
            for object_name, nested in (("player", player), ("team", team)):
                if "id" not in nested:
                    continue
                raw_id = nested.get("id")
                if raw_id is None:
                    continue
                if isinstance(raw_id, bool) or not isinstance(raw_id, (int, str)):
                    return InjuryProviderResult(
                        state="invalid_response",
                        status_code=status_code,
                        payload=payload,
                        records=[],
                        error_code=f"invalid_{object_name}_id",
                        complete_snapshot="unknown",
                        retry_after=retry_after,
                    )
                if isinstance(raw_id, str):
                    if not raw_id.strip():
                        return InjuryProviderResult(
                            state="invalid_response",
                            status_code=status_code,
                            payload=payload,
                            records=[],
                            error_code=f"invalid_{object_name}_id",
                            complete_snapshot="unknown",
                            retry_after=retry_after,
                        )
                elif raw_id <= 0:
                    return InjuryProviderResult(
                        state="invalid_response",
                        status_code=status_code,
                        payload=payload,
                        records=[],
                        error_code=f"invalid_{object_name}_id",
                        complete_snapshot="unknown",
                        retry_after=retry_after,
                    )
            records.append(item)

        return InjuryProviderResult(
            state="success",
            status_code=status_code or 200,
            payload=payload,
            records=records,
            complete_snapshot="unknown",
            retry_after=retry_after,
        )
