from __future__ import annotations

from contextlib import asynccontextmanager, contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from functools import wraps
from typing import AsyncIterator, Iterator
from uuid import uuid4


TRIGGER_SCHEDULED = "SCHEDULED"
TRIGGER_MANUAL = "MANUAL"
TRIGGER_USER_TRIGGERED = "USER_TRIGGERED"
TRIGGER_RECOVERY = "RECOVERY"
TRIGGER_RETRY = "RETRY"
TRIGGER_OTHER = "OTHER"


@dataclass(frozen=True)
class ProviderRequestContext:
    origin_module: str
    origin_function: str
    trigger_type: str
    scheduler_job: str | None
    correlation_id: str | None
    request_id: str | None
    logical_operation_id: str

    @property
    def origin(self) -> str:
        return self.origin_module

    @property
    def operation(self) -> str:
        return self.origin_function

    @classmethod
    def unattributed(cls) -> ProviderRequestContext:
        return cls(
            origin_module="UNATTRIBUTED",
            origin_function="UNATTRIBUTED",
            trigger_type=TRIGGER_OTHER,
            scheduler_job=None,
            correlation_id=None,
            request_id=None,
            logical_operation_id=uuid4().hex,
        )


_PROVIDER_REQUEST_CONTEXT: ContextVar[ProviderRequestContext | None] = ContextVar(
    "provider_request_context",
    default=None,
)


def _new_context(
    *,
    origin_module: str,
    origin_function: str,
    trigger_type: str,
    scheduler_job: str | None = None,
    correlation_id: str | None = None,
    request_id: str | None = None,
    logical_operation_id: str | None = None,
) -> ProviderRequestContext:
    return ProviderRequestContext(
        origin_module=origin_module,
        origin_function=origin_function,
        trigger_type=trigger_type,
        scheduler_job=scheduler_job,
        correlation_id=correlation_id,
        request_id=request_id,
        logical_operation_id=logical_operation_id or uuid4().hex,
    )


def get_provider_request_context() -> ProviderRequestContext:
    context = _PROVIDER_REQUEST_CONTEXT.get()
    if context is None:
        context = ProviderRequestContext.unattributed()
        _PROVIDER_REQUEST_CONTEXT.set(context)
    return context


@contextmanager
def provider_request_context(
    *,
    origin_module: str,
    origin_function: str,
    trigger_type: str = TRIGGER_OTHER,
    scheduler_job: str | None = None,
    correlation_id: str | None = None,
    request_id: str | None = None,
    logical_operation_id: str | None = None,
) -> Iterator[ProviderRequestContext]:
    context = _new_context(
        origin_module=origin_module,
        origin_function=origin_function,
        trigger_type=trigger_type,
        scheduler_job=scheduler_job,
        correlation_id=correlation_id,
        request_id=request_id,
        logical_operation_id=logical_operation_id,
    )
    token = _PROVIDER_REQUEST_CONTEXT.set(context)
    try:
        yield context
    finally:
        _PROVIDER_REQUEST_CONTEXT.reset(token)


@asynccontextmanager
async def async_provider_request_context(
    *,
    origin_module: str,
    origin_function: str,
    trigger_type: str = TRIGGER_OTHER,
    scheduler_job: str | None = None,
    correlation_id: str | None = None,
    request_id: str | None = None,
    logical_operation_id: str | None = None,
) -> AsyncIterator[ProviderRequestContext]:
    context = _new_context(
        origin_module=origin_module,
        origin_function=origin_function,
        trigger_type=trigger_type,
        scheduler_job=scheduler_job,
        correlation_id=correlation_id,
        request_id=request_id,
        logical_operation_id=logical_operation_id,
    )
    token = _PROVIDER_REQUEST_CONTEXT.set(context)
    try:
        yield context
    finally:
        _PROVIDER_REQUEST_CONTEXT.reset(token)


def provider_request_context_for_scheduler(job_id: str):
    def decorator(func):
        @wraps(func)
        async def wrapper(*args, **kwargs):
            logical_operation_id = uuid4().hex
            async with async_provider_request_context(
                origin_module="scheduler",
                origin_function=func.__name__,
                trigger_type=TRIGGER_SCHEDULED,
                scheduler_job=job_id,
                correlation_id=logical_operation_id,
                logical_operation_id=logical_operation_id,
            ):
                return await func(*args, **kwargs)

        return wrapper

    return decorator
