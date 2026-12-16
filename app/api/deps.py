"""
Dependencies for API routes.
"""
from fastapi import Request

from app.core.security import get_current_active_admin, get_current_active_user
from app.services.provider_request_context import (
    TRIGGER_MANUAL,
    TRIGGER_USER_TRIGGERED,
    async_provider_request_context,
)

current_active_user = get_current_active_user
current_active_admin = get_current_active_admin
api_key_security = get_current_active_user


def _provider_request_context_for_route(
    request: Request,
    *,
    trigger_type: str,
):
    route = request.scope.get("route")
    endpoint = getattr(route, "endpoint", None)
    origin_module = getattr(endpoint, "__module__", "UNATTRIBUTED")
    origin_function = getattr(endpoint, "__name__", "UNATTRIBUTED")
    request_id = getattr(request.state, "request_id", None)
    return async_provider_request_context(
        origin_module=origin_module,
        origin_function=origin_function,
        trigger_type=trigger_type,
        correlation_id=request_id,
        request_id=request_id,
    )


async def provider_request_context_dependency(request: Request):
    async with _provider_request_context_for_route(
        request,
        trigger_type=TRIGGER_USER_TRIGGERED,
    ):
        yield


async def provider_request_context_manual_dependency(request: Request):
    async with _provider_request_context_for_route(
        request,
        trigger_type=TRIGGER_MANUAL,
    ):
        yield
