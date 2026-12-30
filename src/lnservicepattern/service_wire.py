"""What the server side and the client side of the service patterns both speak.

One answer is a JSON object. ``{"ok": true, "reply": ...}`` is a request-reply result. A durable door answers
``{"ok": true, "durable_state": ..., "request_id": ...}`` with ``durable_state`` one of :data:`DURABLE_REPLIED`,
:data:`DURABLE_FAILED` (both with ``reply``) or :data:`DURABLE_PROCESSING` (accepted, no reply yet within the wait). A
refusal is ``{"ok": false, "error": {"reason_tag": ..., "detail": ...}}`` and may carry more values. The values are
values, not sentences for the caller to act on.

The reasons in :data:`RESENDABLE_REASONS` mean the durable request may be sent again with the same key;
``request_conflict`` and ``request_expired`` mean it may not (the key was used for another body, or its retention
passed).

A local socket connection's first frame is ``{"id", "method": AUTHENTICATE_METHOD, "credential"}``; every later frame is
``{"id", "door", "payload"}`` plus ``request_id`` and ``first_sent_at`` for a durable door. A network call is
``POST`` to :func:`door_path` with the credential in :data:`AUTHORIZATION_HEADER` after :data:`BEARER_PREFIX`, the
service's binding header when it names a binding, and :data:`ORIGIN_HEADER` when the caller is a browser page.

Standard library only, and nothing else of this package: the client imports this module without loading the server
side (listeners, mount, engine) or lnmpmc's broker.
"""

from __future__ import annotations

DURABLE_REPLIED = "replied"
DURABLE_FAILED = "failed"
DURABLE_PROCESSING = "processing"

REASON_UNAUTHORIZED = "unauthorized"
REASON_BINDING_MISMATCH = "binding_mismatch"
REASON_ORIGIN_REFUSED = "origin_refused"
REASON_ROUTE_UNKNOWN = "route_unknown"
REASON_DOOR_UNKNOWN = "door_unknown"
REASON_SCOPE_INSUFFICIENT = "scope_insufficient"
REASON_BAD_REQUEST = "bad_request"
REASON_BODY_TOO_LARGE = "body_too_large"
REASON_DRAINING = "draining"
REASON_HANDLER_FAULT = "handler_fault"
REASON_NOT_ACCEPTED = "not_accepted"
REASON_REQUEST_CONFLICT = "request_conflict"
REASON_REQUEST_EXPIRED = "request_expired"
REASON_PROCESSING_FAILED = "processing_failed"
# A static page has no file of that name.
REASON_FILE_UNKNOWN = "file_unknown"

# Refusals after which the same durable request may be sent again with the same key.
RESENDABLE_REASONS = frozenset({REASON_NOT_ACCEPTED, REASON_DRAINING, "storage_busy", "publish_unknown",
                                "storage_unavailable"})

AUTHENTICATE_METHOD = "authenticate"
BEARER_PREFIX = "Bearer "
AUTHORIZATION_HEADER = "Authorization"
ORIGIN_HEADER = "Origin"


def door_path(route_name: str, door: str) -> str:
    """The HTTP path of *door* under *route_name*: ``/<route_name>/<door>``."""
    return f"/{route_name}/{door}"


__all__ = [
    "AUTHENTICATE_METHOD",
    "AUTHORIZATION_HEADER",
    "BEARER_PREFIX",
    "DURABLE_FAILED",
    "DURABLE_PROCESSING",
    "DURABLE_REPLIED",
    "ORIGIN_HEADER",
    "REASON_BAD_REQUEST",
    "REASON_BINDING_MISMATCH",
    "REASON_BODY_TOO_LARGE",
    "REASON_DOOR_UNKNOWN",
    "REASON_DRAINING",
    "REASON_FILE_UNKNOWN",
    "REASON_HANDLER_FAULT",
    "REASON_NOT_ACCEPTED",
    "REASON_ORIGIN_REFUSED",
    "REASON_PROCESSING_FAILED",
    "REASON_REQUEST_CONFLICT",
    "REASON_REQUEST_EXPIRED",
    "REASON_ROUTE_UNKNOWN",
    "REASON_SCOPE_INSUFFICIENT",
    "REASON_UNAUTHORIZED",
    "RESENDABLE_REASONS",
    "door_path",
]
