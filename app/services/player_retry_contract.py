from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime


@dataclass(frozen=True)
class FailureClassification:
    failure_class: str
    retryable: bool
    terminal: bool
    manual_recovery_required: bool
    retry_owner: str
    provider_request: bool = True


@dataclass(frozen=True)
class RetryPolicy:
    base_delays: tuple[timedelta, ...]
    maximum_attempts: int
    maximum_backoff: timedelta | None = None

    def __post_init__(self) -> None:
        if isinstance(self.maximum_attempts, bool) or self.maximum_attempts < 0:
            raise ValueError("maximum_attempts must be a non-negative integer")
        if any(delay.total_seconds() < 0 for delay in self.base_delays):
            raise ValueError("base_delays cannot contain negative durations")
        if self.maximum_backoff is not None and self.maximum_backoff.total_seconds() < 0:
            raise ValueError("maximum_backoff cannot be negative")


@dataclass(frozen=True)
class RetryDecision:
    retryable: bool
    exhausted: bool
    next_eligible_at: datetime | None
    failure_class: str
    reason: str


PERMANENT_HTTP_CLASSES = {
    400: "PERMANENT_INVALID_REQUEST",
    401: "PERMANENT_AUTHORIZATION",
    403: "PERMANENT_AUTHORIZATION",
}

TEMPORARY_HTTP_CLASSES = {
    429: "TEMPORARY_PROVIDER_RATE_LIMIT",
    500: "TEMPORARY_PROVIDER_5XX",
    502: "TEMPORARY_PROVIDER_5XX",
    503: "TEMPORARY_PROVIDER_5XX",
    504: "TEMPORARY_PROVIDER_5XX",
}


def classify_http_failure(
    *,
    http_status: int | None,
    exception_type: str | None = None,
    malformed_payload: bool = False,
    not_found_is_recoverable: bool = False,
) -> FailureClassification:
    if malformed_payload:
        return FailureClassification(
            "INVALID_PROVIDER_RESPONSE",
            True,
            False,
            False,
            "domain",
            provider_request=True,
        )

    if isinstance(http_status, int):
        if http_status in PERMANENT_HTTP_CLASSES:
            failure_class = PERMANENT_HTTP_CLASSES[http_status]
            return FailureClassification(
                failure_class,
                False,
                True,
                True,
                "domain",
                provider_request=True,
            )
        if http_status in TEMPORARY_HTTP_CLASSES:
            return FailureClassification(
                TEMPORARY_HTTP_CLASSES[http_status],
                True,
                False,
                False,
                "domain",
                provider_request=True,
            )
        if http_status == 404:
            return FailureClassification(
                "CONDITIONAL_NOT_FOUND",
                not_found_is_recoverable,
                not not_found_is_recoverable,
                not not_found_is_recoverable,
                "domain",
                provider_request=True,
            )
        if 500 <= http_status <= 599:
            return FailureClassification(
                "TEMPORARY_PROVIDER_5XX",
                True,
                False,
                False,
                "domain",
                provider_request=True,
            )
        if 400 <= http_status <= 499:
            return FailureClassification(
                "PERMANENT_CLIENT_ERROR",
                False,
                True,
                True,
                "domain",
                provider_request=True,
            )

    normalized_exception = (exception_type or "").strip().casefold()
    if normalized_exception in {"timeoutexception", "timeout"}:
        return FailureClassification(
            "TEMPORARY_PROVIDER_TIMEOUT",
            True,
            False,
            False,
            "domain",
            provider_request=True,
        )
    if normalized_exception:
        return FailureClassification(
            "TEMPORARY_PROVIDER_NETWORK",
            True,
            False,
            False,
            "domain",
            provider_request=True,
        )
    return FailureClassification(
        "TEMPORARY_PROVIDER_UNAVAILABLE",
        True,
        False,
        False,
        "domain",
        provider_request=True,
    )


def classify_database_failure(
    *,
    category: str,
    ambiguous_commit: bool = False,
) -> FailureClassification:
    normalized = category.strip().casefold()
    if ambiguous_commit:
        return FailureClassification(
            "DB_COMMIT_AMBIGUOUS",
            False,
            False,
            True,
            "sync_service",
            provider_request=False,
        )
    if normalized in {
        "connection",
        "timeout",
        "deadlock",
        "serialization",
        "commit_failed",
    }:
        return FailureClassification(
            "DATABASE_TRANSIENT"
            if normalized in {"connection", "timeout"}
            else "DATABASE_TRANSIENT_CONFLICT",
            True,
            False,
            False,
            "sync_service",
            provider_request=False,
        )
    if normalized in {"flush", "constraint", "integrity"}:
        return FailureClassification(
            "DATABASE_INTEGRITY_CONFLICT",
            False,
            True,
            True,
            "sync_service",
            provider_request=False,
        )
    return FailureClassification(
        "DATABASE_UNKNOWN",
        False,
        True,
        True,
        "sync_service",
        provider_request=False,
    )


def parse_retry_after(
    value: str | None,
    *,
    now: datetime,
) -> datetime | None:
    if value is None:
        return None
    stripped = value.strip()
    if not stripped:
        return None

    now_utc = _as_utc(now)
    try:
        seconds = int(stripped)
        if seconds >= 0:
            return now_utc + timedelta(seconds=seconds)
    except (TypeError, ValueError):
        pass

    try:
        parsed = parsedate_to_datetime(stripped)
    except (TypeError, ValueError, OverflowError):
        return None
    if parsed is None:
        return None
    parsed_utc = _as_utc(parsed)
    return parsed_utc if parsed_utc > now_utc else now_utc


def calculate_retry_delay(
    policy: RetryPolicy,
    *,
    attempt_number: int,
) -> timedelta:
    if isinstance(attempt_number, bool) or attempt_number < 0:
        raise ValueError("attempt_number must be a non-negative integer")
    if not policy.base_delays:
        raise ValueError("base_delays must contain at least one duration")

    index = min(max(attempt_number, 0), len(policy.base_delays) - 1)
    delay = policy.base_delays[index]
    if policy.maximum_backoff is not None:
        delay = min(delay, policy.maximum_backoff)
    return delay


def calculate_retry_decision(
    *,
    classification: FailureClassification,
    policy: RetryPolicy,
    now: datetime,
    attempt_number: int,
    retry_after: str | None = None,
) -> RetryDecision:
    if isinstance(attempt_number, bool) or attempt_number < 0:
        raise ValueError("attempt_number must be a non-negative integer")
    if not classification.retryable:
        return RetryDecision(
            retryable=False,
            exhausted=classification.terminal,
            next_eligible_at=None,
            failure_class=classification.failure_class,
            reason="non_retryable_failure",
        )

    if attempt_number >= policy.maximum_attempts:
        return RetryDecision(
            retryable=False,
            exhausted=True,
            next_eligible_at=None,
            failure_class=classification.failure_class,
            reason="maximum_attempts_exceeded",
        )

    now_utc = _as_utc(now)
    backoff = calculate_retry_delay(policy, attempt_number=attempt_number)
    next_eligible = now_utc + backoff
    provider_next_eligible = (
        parse_retry_after(retry_after, now=now_utc)
        if classification.failure_class == "TEMPORARY_PROVIDER_RATE_LIMIT"
        else None
    )
    if provider_next_eligible is not None:
        next_eligible = max(next_eligible, provider_next_eligible)

    return RetryDecision(
        retryable=True,
        exhausted=False,
        next_eligible_at=next_eligible,
        failure_class=classification.failure_class,
        reason="retry_scheduled",
    )


@dataclass(frozen=True)
class WorkerExecutionOutcome:
    provider_attempt_count: int
    business_attempt_count: int
    committed: bool | None
    stale_claim_rejected: bool = False
    correlation_id: str | None = None

    def __post_init__(self) -> None:
        if isinstance(self.provider_attempt_count, bool) or self.provider_attempt_count < 0:
            raise ValueError("provider_attempt_count must be a non-negative integer")
        if isinstance(self.business_attempt_count, bool) or self.business_attempt_count < 0:
            raise ValueError("business_attempt_count must be a non-negative integer")


def verify_retry_after_commit(
    outcome: WorkerExecutionOutcome,
) -> str:
    if outcome.stale_claim_rejected:
        return "STALE_CLAIM_REJECTED"
    if outcome.committed is True:
        return "COMMITTED_VERIFIED"
    if outcome.committed is False:
        return "COMMIT_CONFIRMED_FAILED"
    return "COMMIT_OUTCOME_UNKNOWN_VERIFY"


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)
