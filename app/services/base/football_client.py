from __future__ import annotations

import logging
import re
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha256
from inspect import isawaitable
from typing import Any, Callable, Optional
from uuid import uuid4
import json
from urllib.parse import urlsplit, urlunsplit

import httpx

from app.core.config import settings
from app.monitoring import PROVIDER_DURATION, PROVIDER_REQUESTS, PROVIDER_RETRIES
from app.providers.base.football_api_client import ProviderRequestDiagnostic
from app.services.provider_request_context import (
    ProviderRequestContext,
    get_provider_request_context,
)

logger = logging.getLogger(__name__)

_DEFAULT_ATTEMPT_OBSERVER: Callable[
    [ProviderRequestAttemptEvent],
    Any,
] | None = None

_ALLOWED_PROVIDER_PARAMETER_NAMES = {
    "fixture",
    "team",
    "league",
    "season",
    "date",
    "ids",
    "live",
    "page",
}

_URL_IN_MESSAGE = re.compile(r"https?://[^\s<>\"']+", re.IGNORECASE)
_SECRET_IN_MESSAGE = re.compile(
    r"""(?ix)
    (["']?
    (?:x-apisports-key|authorization|api[\s_-]?key|
       access[\s_-]?token|token|password|secret)
    ["']?\s*[:=]\s*)
    (?:"[^"]*"|'[^']*'|[^\s,;}]+)
    """
)
_BEARER_IN_MESSAGE = re.compile(r"(?i)\bBearer\s+\S+")


def _sanitize_endpoint(endpoint: str) -> str:
    try:
        parsed = urlsplit(endpoint)
        hostname = parsed.hostname
        port = parsed.port
    except ValueError:
        return "<invalid-endpoint>"
    if not parsed.scheme or not hostname:
        return "<invalid-endpoint>"
    if ":" in hostname and not hostname.startswith("["):
        hostname = f"[{hostname}]"
    netloc = f"{hostname}:{port}" if port is not None else hostname
    return urlunsplit((parsed.scheme, netloc, parsed.path, "", ""))


def _sanitize_exception_message(
    message: object,
    *,
    secrets: tuple[str, ...] = (),
) -> str:
    sanitized = str(message)
    for secret in secrets:
        if secret:
            sanitized = sanitized.replace(secret, "[REDACTED]")
    sanitized = _URL_IN_MESSAGE.sub("[URL]", sanitized)
    sanitized = _BEARER_IN_MESSAGE.sub("Bearer [REDACTED]", sanitized)
    sanitized = _SECRET_IN_MESSAGE.sub(r"\1[REDACTED]", sanitized)
    sanitized = " ".join(sanitized.split())
    return sanitized[:500]


def _request_diagnostic(
    *,
    endpoint: str,
    started: float,
    api_key_configured: bool,
    failure_category: str,
    http_status: int | None = None,
    exception: Exception | None = None,
    secrets: tuple[str, ...] = (),
) -> ProviderRequestDiagnostic:
    return ProviderRequestDiagnostic(
        endpoint=_sanitize_endpoint(endpoint),
        http_status=http_status,
        duration_ms=round((time.perf_counter() - started) * 1000, 3),
        api_key_configured=api_key_configured,
        failure_category=failure_category,
        exception_type=exception.__class__.__name__ if exception else None,
        exception_message=(
            _sanitize_exception_message(exception, secrets=secrets)
            if exception is not None
            else None
        ),
    )


def _log_request_failure(diagnostic: ProviderRequestDiagnostic) -> None:
    logger.warning(
        "Football API request failed category=%s endpoint=%s status_code=%s "
        "duration_ms=%s api_key_configured=%s exception_type=%s "
        "exception_message=%s",
        diagnostic.failure_category,
        diagnostic.endpoint,
        diagnostic.http_status,
        diagnostic.duration_ms,
        diagnostic.api_key_configured,
        diagnostic.exception_type,
        diagnostic.exception_message,
    )


def _provider_error_code(payload: Any) -> str | None:
    errors = payload.get("errors") if isinstance(payload, dict) else None
    if isinstance(errors, dict):
        for value in errors.values():
            if isinstance(value, dict):
                code = value.get("code") or value.get("type")
                if code:
                    return str(code)
            elif value:
                return str(value)
    return None


def _provider_error_message(payload: Any) -> str | None:
    errors = payload.get("errors") if isinstance(payload, dict) else None
    if isinstance(errors, dict):
        values = []
        for value in errors.values():
            values.append(str(value.get("message")) if isinstance(value, dict) and value.get("message") else str(value))
        return "; ".join(values) or None
    return None


def _endpoint_identity(path: str) -> str:
    try:
        parsed = urlsplit(path)
        return parsed.path or "<invalid-endpoint>"
    except ValueError:
        return "<invalid-endpoint>"


def _normalized_parameters(params: Optional[dict]) -> dict[str, Any]:
    if not isinstance(params, dict):
        return {}
    try:
        return {
            key: value
            for key, value in params.items()
            if key in _ALLOWED_PROVIDER_PARAMETER_NAMES
        }
    except Exception:
        return {}


def _parameter_fingerprint(params: Optional[dict]) -> str:
    try:
        encoded = json.dumps(
            params or {},
            ensure_ascii=True,
            separators=(",", ":"),
            sort_keys=True,
            default=str,
        ).encode("utf-8")
    except Exception:
        return "<instrumentation-failure>"
    return sha256(encoded).hexdigest()


@dataclass
class FootballAPIResponse:
    payload: Any = None
    status_code: int | None = None
    error_code: str | None = None
    error_message: str | None = None
    exception_type: str | None = None
    retry_after: str | None = None
    diagnostic: ProviderRequestDiagnostic | None = None


@dataclass(frozen=True)
class ProviderRequestAttemptEvent:
    attempt_id: str
    logical_operation_id: str
    retry_of_attempt_id: str | None
    attempt_number: int
    provider: str
    method: str
    endpoint: str
    parameter_fingerprint: str
    normalized_parameters: dict[str, Any]
    origin_module: str
    origin_function: str
    trigger_type: str
    scheduler_job: str | None
    correlation_id: str | None
    request_id: str | None
    started_at: datetime
    duration_ms: int
    http_status: int | None
    outcome: str
    failure_category: str | None
    retryable: bool
    retry_attempted: bool
    transport_completed: bool
    retry_after: str | None

    @property
    def is_retry(self) -> bool:
        return self.attempt_number > 1


@dataclass(frozen=True)
class _HTTPAttemptExecution:
    attempt_id: str | None
    attempt_number: int
    retry_of_attempt_id: str | None
    attribution: ProviderRequestContext
    method: str
    endpoint: str
    parameter_fingerprint: str
    normalized_parameters: dict[str, Any]
    started_at: datetime
    started_perf_counter: float
    duration_ms: int
    response: httpx.Response | None
    exception: Exception | None
    retry_after: str | None


class FootballAPIClient:
    """Centralized API-Football HTTP client with shared error handling."""

    def __init__(
        self,
        *,
        attempt_observer: Callable[[ProviderRequestAttemptEvent], Any] | None = None,
    ) -> None:
        self.base_url = settings.FOOTBALL_API_BASE_URL
        self.api_key = settings.FOOTBALL_API_KEY
        self.headers = {
            "x-apisports-key": self.api_key,
            "Content-Type": "application/json",
        }
        self._attempt_observer = attempt_observer

    def set_attempt_observer(
        self,
        observer: Callable[[ProviderRequestAttemptEvent], Any] | None,
    ) -> None:
        self._attempt_observer = observer

    async def request(
        self,
        method: str,
        path: str,
        params: Optional[dict] = None,
        timeout: float = 30.0,
        retries: int = 2,
    ) -> Optional[dict]:
        if not self.api_key:
            raise ValueError("FOOTBALL_API_KEY not set in environment variables")

        endpoint = path if path.startswith("http") else f"{self.base_url}{path}"
        metric_path = path.split("?", 1)[0][:80]

        previous_attempt_id = None
        for attempt in range(retries + 1):
            execution = await self._execute_http_attempt(
                method=method,
                endpoint=endpoint,
                params=params,
                timeout=timeout,
                attempt_number=attempt + 1,
                retry_of_attempt_id=previous_attempt_id,
            )
            previous_attempt_id = execution.attempt_id
            try:
                if execution.exception is not None:
                    raise execution.exception
                response = execution.response
                if response is None:
                    raise RuntimeError("Provider HTTP attempt returned no response")
                response.raise_for_status()
                payload = response.json()
                await self._emit_attempt_event(
                    execution,
                    outcome="HTTP_SUCCESS",
                    failure_category=None,
                    retryable=False,
                    retry_attempted=False,
                )
                PROVIDER_REQUESTS.labels(method.upper(), metric_path, "success").inc()
                PROVIDER_DURATION.labels(method.upper(), metric_path).observe(
                    execution.duration_ms / 1000
                )
                return payload
            except Exception as exc:
                category = "timeout" if isinstance(exc, httpx.TimeoutException) else "provider_error"
                if isinstance(exc, httpx.HTTPStatusError):
                    category = "rate_limit" if exc.response.status_code == 429 else "http_error"
                if (
                    execution.response is not None
                    and execution.response.status_code >= 400
                ):
                    response_status = execution.response.status_code
                    outcome = "HTTP_ERROR"
                    failure_category = (
                        "rate_limit"
                        if response_status == 429
                        else "http_error"
                    )
                    retryable = True
                elif isinstance(exc, ValueError):
                    outcome = "INVALID_RESPONSE"
                    failure_category = "malformed_json"
                    retryable = True
                elif isinstance(exc, httpx.TimeoutException):
                    outcome = "TIMEOUT"
                    failure_category = "timeout"
                    retryable = True
                elif isinstance(exc, (httpx.ConnectError, httpx.NetworkError)):
                    outcome = "TRANSPORT_ERROR"
                    failure_category = "transport_error"
                    retryable = True
                else:
                    outcome = "TRANSPORT_ERROR"
                    failure_category = "provider_error"
                    retryable = True
                retry_attempted = attempt < retries
                await self._emit_attempt_event(
                    execution,
                    outcome=outcome,
                    failure_category=failure_category,
                    retryable=retryable,
                    retry_attempted=retry_attempted,
                )
                logger.warning("Football API request failed (attempt %s/%s): %s", attempt + 1, retries + 1, exc)
                if attempt == retries:
                    PROVIDER_REQUESTS.labels(method.upper(), metric_path, category).inc()
                    PROVIDER_DURATION.labels(method.upper(), metric_path).observe(
                        execution.duration_ms / 1000
                    )
                    logger.error("Football API request failed for %s %s: %s", method.upper(), endpoint, exc)
                    return None
                PROVIDER_RETRIES.labels(method.upper(), metric_path).inc()

    async def get(self, path: str, params: Optional[dict] = None, timeout: float = 30.0) -> Optional[dict]:
        return await self.request("GET", path, params=params, timeout=timeout)

    async def request_with_metadata(
        self,
        method: str,
        path: str,
        params: Optional[dict] = None,
        timeout: float = 30.0,
        retries: int = 2,
    ) -> FootballAPIResponse:
        endpoint = path if path.startswith("http") else f"{self.base_url}{path}"
        metric_path = path.split("?", 1)[0][:80]
        if not self.api_key:
            started = time.perf_counter()
            diagnostic = _request_diagnostic(
                endpoint=endpoint,
                started=started,
                api_key_configured=False,
                failure_category="missing_api_key",
                exception=ValueError("FOOTBALL_API_KEY not set in environment variables"),
            )
            _log_request_failure(diagnostic)
            return FootballAPIResponse(
                error_code="missing_api_key",
                error_message="FOOTBALL_API_KEY not set in environment variables",
                exception_type="ValueError",
                diagnostic=diagnostic,
            )

        previous_attempt_id = None
        for attempt in range(retries + 1):
            execution = await self._execute_http_attempt(
                method=method,
                endpoint=endpoint,
                params=params,
                timeout=timeout,
                attempt_number=attempt + 1,
                retry_of_attempt_id=previous_attempt_id,
            )
            previous_attempt_id = execution.attempt_id
            try:
                if execution.exception is not None:
                    raise execution.exception
                response = execution.response
                if response is None:
                    raise RuntimeError("Provider HTTP attempt returned no response")
                try:
                    payload = response.json()
                except ValueError as exc:
                    await self._emit_attempt_event(
                        execution,
                        outcome="INVALID_RESPONSE",
                        failure_category="malformed_json",
                        retryable=False,
                        retry_attempted=False,
                    )
                    diagnostic = _request_diagnostic(
                        endpoint=endpoint,
                        started=execution.started_perf_counter,
                        api_key_configured=True,
                        failure_category="malformed_json",
                        http_status=response.status_code,
                        exception=exc,
                        secrets=(self.api_key,),
                    )
                    _log_request_failure(diagnostic)
                    return FootballAPIResponse(
                        status_code=response.status_code,
                        error_code="malformed_json",
                        error_message=diagnostic.exception_message,
                        exception_type=exc.__class__.__name__,
                        retry_after=response.headers.get("Retry-After"),
                        diagnostic=diagnostic,
                    )
                if response.status_code >= 400:
                    retryable = response.status_code >= 500
                    retry_attempted = retryable and attempt < retries
                    category = "rate_limit" if response.status_code == 429 else "http_error"
                    await self._emit_attempt_event(
                        execution,
                        outcome="HTTP_ERROR",
                        failure_category=category,
                        retryable=retryable,
                        retry_attempted=retry_attempted,
                    )
                    if retry_attempted:
                        PROVIDER_RETRIES.labels(method.upper(), metric_path).inc()
                        continue
                    PROVIDER_REQUESTS.labels(method.upper(), metric_path, category).inc()
                    PROVIDER_DURATION.labels(method.upper(), metric_path).observe(
                        execution.duration_ms / 1000
                    )
                    diagnostic = _request_diagnostic(
                        endpoint=endpoint,
                        started=execution.started_perf_counter,
                        api_key_configured=True,
                        failure_category=category,
                        http_status=response.status_code,
                    )
                    _log_request_failure(diagnostic)
                    return FootballAPIResponse(
                        payload=payload,
                        status_code=response.status_code,
                        error_code=_provider_error_code(payload),
                        error_message=_provider_error_message(payload),
                        retry_after=response.headers.get("Retry-After"),
                        diagnostic=diagnostic,
                    )
                await self._emit_attempt_event(
                    execution,
                    outcome="HTTP_SUCCESS",
                    failure_category=None,
                    retryable=False,
                    retry_attempted=False,
                )
                PROVIDER_REQUESTS.labels(method.upper(), metric_path, "success").inc()
                PROVIDER_DURATION.labels(method.upper(), metric_path).observe(
                    execution.duration_ms / 1000
                )
                return FootballAPIResponse(
                    payload=payload,
                    status_code=response.status_code,
                    error_code=_provider_error_code(payload),
                    error_message=_provider_error_message(payload),
                    retry_after=response.headers.get("Retry-After"),
                )
            except Exception as exc:
                category = "timeout" if isinstance(exc, httpx.TimeoutException) else "provider_error"
                if isinstance(exc, httpx.TimeoutException):
                    outcome = "TIMEOUT"
                    failure_category = "timeout"
                elif isinstance(exc, (httpx.ConnectError, httpx.NetworkError)):
                    outcome = "TRANSPORT_ERROR"
                    failure_category = "transport_error"
                else:
                    outcome = "TRANSPORT_ERROR"
                    failure_category = "provider_error"
                retry_attempted = attempt < retries
                await self._emit_attempt_event(
                    execution,
                    outcome=outcome,
                    failure_category=failure_category,
                    retryable=True,
                    retry_attempted=retry_attempted,
                )
                if attempt == retries:
                    PROVIDER_REQUESTS.labels(method.upper(), metric_path, category).inc()
                    PROVIDER_DURATION.labels(method.upper(), metric_path).observe(
                        execution.duration_ms / 1000
                    )
                    diagnostic = _request_diagnostic(
                        endpoint=endpoint,
                        started=execution.started_perf_counter,
                        api_key_configured=True,
                        failure_category=(
                            "timeout"
                            if isinstance(exc, httpx.TimeoutException)
                            else "transport_error"
                        ),
                        exception=exc,
                        secrets=(self.api_key,),
                    )
                    _log_request_failure(diagnostic)
                    return FootballAPIResponse(
                        error_message=diagnostic.exception_message,
                        exception_type=exc.__class__.__name__,
                        diagnostic=diagnostic,
                    )
                PROVIDER_RETRIES.labels(method.upper(), metric_path).inc()
        return FootballAPIResponse(error_code="request_failed")

    async def _execute_http_attempt(
        self,
        *,
        method: str,
        endpoint: str,
        params: Optional[dict],
        timeout: float,
        attempt_number: int,
        retry_of_attempt_id: str | None,
    ) -> _HTTPAttemptExecution:
        attribution = self._get_request_attribution()
        attempt_id = self._safe_attempt_id()
        endpoint_identity = _endpoint_identity(endpoint)
        normalized_parameters = _normalized_parameters(params)
        parameter_fingerprint = _parameter_fingerprint(params)
        started_at = datetime.now(timezone.utc)
        started_perf_counter = time.perf_counter()
        response = None
        exception = None
        try:
            async with httpx.AsyncClient(timeout=timeout) as client:
                response = await client.request(
                    method,
                    endpoint,
                    headers=self.headers,
                    params=params,
                )
        except Exception as exc:
            exception = exc
        duration_ms = int(
            round((time.perf_counter() - started_perf_counter) * 1000)
        )
        try:
            retry_after = (
                response.headers.get("Retry-After")
                if response is not None
                else None
            )
        except Exception:
            retry_after = None
        return _HTTPAttemptExecution(
            attempt_id=attempt_id,
            attempt_number=attempt_number,
            retry_of_attempt_id=retry_of_attempt_id,
            attribution=attribution,
            method=method.upper(),
            endpoint=endpoint_identity,
            parameter_fingerprint=parameter_fingerprint,
            normalized_parameters=normalized_parameters,
            started_at=started_at,
            started_perf_counter=started_perf_counter,
            duration_ms=duration_ms,
            response=response,
            exception=exception,
            retry_after=retry_after,
        )

    @staticmethod
    def _get_request_attribution() -> ProviderRequestContext:
        try:
            return get_provider_request_context()
        except Exception:
            return ProviderRequestContext.unattributed()

    @staticmethod
    def _safe_attempt_id() -> str | None:
        try:
            return uuid4().hex
        except Exception:
            return None

    async def _emit_attempt_event(
        self,
        execution: _HTTPAttemptExecution,
        *,
        outcome: str,
        failure_category: str | None,
        retryable: bool,
        retry_attempted: bool,
    ) -> None:
        observer = self._attempt_observer or get_default_attempt_observer()
        if observer is None or execution.attempt_id is None:
            return
        try:
            event = ProviderRequestAttemptEvent(
                attempt_id=execution.attempt_id,
                logical_operation_id=execution.attribution.logical_operation_id,
                retry_of_attempt_id=execution.retry_of_attempt_id,
                attempt_number=execution.attempt_number,
                provider="api-football",
                method=execution.method,
                endpoint=execution.endpoint,
                parameter_fingerprint=execution.parameter_fingerprint,
                normalized_parameters=execution.normalized_parameters,
                origin_module=execution.attribution.origin_module,
                origin_function=execution.attribution.origin_function,
                trigger_type=execution.attribution.trigger_type,
                scheduler_job=execution.attribution.scheduler_job,
                correlation_id=execution.attribution.correlation_id,
                request_id=execution.attribution.request_id,
                started_at=execution.started_at,
                duration_ms=execution.duration_ms,
                http_status=(
                    execution.response.status_code
                    if execution.response is not None
                    else None
                ),
                outcome=outcome,
                failure_category=failure_category,
                retryable=retryable,
                retry_attempted=retry_attempted,
                transport_completed=execution.response is not None,
                retry_after=execution.retry_after,
            )
            result = observer(event)
            if isawaitable(result):
                await result
        except Exception as exc:
            logger.warning(
                "Provider attempt instrumentation failed category=%s",
                exc.__class__.__name__,
            )

    async def get_with_metadata(
        self,
        path: str,
        params: Optional[dict] = None,
        timeout: float = 30.0,
        retries: int = 2,
    ) -> FootballAPIResponse:
        return await self.request_with_metadata("GET", path, params=params, timeout=timeout, retries=retries)

    async def post(self, path: str, params: Optional[dict] = None, timeout: float = 30.0) -> Optional[dict]:
        return await self.request("POST", path, params=params, timeout=timeout)


def configure_default_attempt_observer(
    observer: Callable[[ProviderRequestAttemptEvent], Any] | None,
) -> None:
    global _DEFAULT_ATTEMPT_OBSERVER
    _DEFAULT_ATTEMPT_OBSERVER = observer


def get_default_attempt_observer() -> Callable[
    [ProviderRequestAttemptEvent],
    Any,
] | None:
    return _DEFAULT_ATTEMPT_OBSERVER
