"""Antigravity sends the conversation UUID with every MCP tool call."""

from collections.abc import Callable, Mapping
from uuid import UUID

from lncontextservice.caller_names import AGY_NAMESPACE
from lncontextservice.surface.call_attribution import CallerResolution, namespace_of


def resolve_agy_caller(metadata: object, bound_session: Callable[[], str]) -> CallerResolution | None:
    if not isinstance(metadata, Mapping):
        return None
    value = metadata.get("antigravity.google/conversation_id")
    if not isinstance(value, str) or namespace_of(bound_session()) not in ("", AGY_NAMESPACE):
        return None
    try:
        canonical = str(UUID(value))
    except ValueError:
        return None
    if value != canonical:
        return None
    return CallerResolution(caller_key=f"{AGY_NAMESPACE}:{value}")
