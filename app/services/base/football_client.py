import logging
import re
import time
from dataclasses import dataclass
from typing import Any, Optional
from urllib.parse import urlsplit, urlunsplit

import httpx

from app.core.config import settings
from app.monitoring import PROVIDER_DURATION, PROVIDER_REQUESTS, PROVIDER_RETRIES
from app.providers.base.football_api_client import ProviderRequestDiagnostic

logger = logging.getLogger(__name__)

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


@dataclass
class FootballAPIResponse:
    payload: Any = None
    status_code: int | None = None
    error_code: str | None = None
    error_message: str | None = None
    exception_type: str | None = None
    retry_after: str | None = None
    diagnostic: ProviderRequestDiagnostic | None = None


class FootballAPIClient:
    """Centralized API-Football HTTP client with shared error handling."""

    def __init__(self) -> None:
        self.base_url = settings.FOOTBALL_API_BASE_URL
        self.api_key = settings.FOOTBALL_API_KEY
        self.headers = {
            "x-apisports-key": self.api_key,
            "Content-Type": "application/json",
        }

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

        for attempt in range(retries + 1):
            started = time.perf_counter()
            try:
                async with httpx.AsyncClient(timeout=timeout) as client:
                    response = await client.request(method, endpoint, headers=self.headers, params=params)
                    response.raise_for_status()
                    payload = response.json()
                    PROVIDER_REQUESTS.labels(method.upper(), metric_path, "success").inc()
                    PROVIDER_DURATION.labels(method.upper(), metric_path).observe(time.perf_counter() - started)
                    return payload
            except Exception as exc:
                category = "timeout" if isinstance(exc, httpx.TimeoutException) else "provider_error"
                if isinstance(exc, httpx.HTTPStatusError):
                    category = "rate_limit" if exc.response.status_code == 429 else "http_error"
                logger.warning("Football API request failed (attempt %s/%s): %s", attempt + 1, retries + 1, exc)
                if attempt == retries:
                    PROVIDER_REQUESTS.labels(method.upper(), metric_path, category).inc()
                    PROVIDER_DURATION.labels(method.upper(), metric_path).observe(time.perf_counter() - started)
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

        for attempt in range(retries + 1):
            started = time.perf_counter()
            try:
                async with httpx.AsyncClient(timeout=timeout) as client:
                    response = await client.request(method, endpoint, headers=self.headers, params=params)
                    try:
                        payload = response.json()
                    except ValueError as exc:
                        diagnostic = _request_diagnostic(
                            endpoint=endpoint,
                            started=started,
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
                        if attempt < retries and response.status_code >= 500:
                            PROVIDER_RETRIES.labels(method.upper(), metric_path).inc()
                            continue
                        category = "rate_limit" if response.status_code == 429 else "http_error"
                        PROVIDER_REQUESTS.labels(method.upper(), metric_path, category).inc()
                        PROVIDER_DURATION.labels(method.upper(), metric_path).observe(time.perf_counter() - started)
                        diagnostic = _request_diagnostic(
                            endpoint=endpoint,
                            started=started,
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
                    PROVIDER_REQUESTS.labels(method.upper(), metric_path, "success").inc()
                    PROVIDER_DURATION.labels(method.upper(), metric_path).observe(time.perf_counter() - started)
                    return FootballAPIResponse(
                        payload=payload,
                        status_code=response.status_code,
                        error_code=_provider_error_code(payload),
                        error_message=_provider_error_message(payload),
                        retry_after=response.headers.get("Retry-After"),
                    )
            except Exception as exc:
                category = "timeout" if isinstance(exc, httpx.TimeoutException) else "provider_error"
                if attempt == retries:
                    PROVIDER_REQUESTS.labels(method.upper(), metric_path, category).inc()
                    PROVIDER_DURATION.labels(method.upper(), metric_path).observe(time.perf_counter() - started)
                    diagnostic = _request_diagnostic(
                        endpoint=endpoint,
                        started=started,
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
