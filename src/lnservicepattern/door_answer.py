"""The answer one door call returns on the server side, the same on both ingress kinds.

The shape of an answer and its words are the shared wire module's (:mod:`lnservicepattern.service_wire`); this module
builds answers and gives each refusal the HTTP status the network ingress sends it with (:data:`HTTP_STATUS_BY_REASON`).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from lnservicepattern.service_wire import (
    DURABLE_PROCESSING,
    REASON_BAD_REQUEST,
    REASON_BINDING_MISMATCH,
    REASON_BODY_TOO_LARGE,
    REASON_DOOR_UNKNOWN,
    REASON_DRAINING,
    REASON_FILE_UNKNOWN,
    REASON_HANDLER_FAULT,
    REASON_NOT_ACCEPTED,
    REASON_ORIGIN_REFUSED,
    REASON_REQUEST_CONFLICT,
    REASON_REQUEST_EXPIRED,
    REASON_ROUTE_UNKNOWN,
    REASON_SCOPE_INSUFFICIENT,
    REASON_UNAUTHORIZED,
)

HTTP_STATUS_BY_REASON = {
    REASON_UNAUTHORIZED: 401,
    REASON_BINDING_MISMATCH: 403,
    REASON_ORIGIN_REFUSED: 403,
    REASON_SCOPE_INSUFFICIENT: 403,
    REASON_ROUTE_UNKNOWN: 404,
    REASON_DOOR_UNKNOWN: 404,
    REASON_FILE_UNKNOWN: 404,
    REASON_BAD_REQUEST: 400,
    REASON_BODY_TOO_LARGE: 413,
    "invalid_request": 400,
    REASON_REQUEST_CONFLICT: 409,
    REASON_REQUEST_EXPIRED: 409,
    REASON_DRAINING: 503,
    REASON_NOT_ACCEPTED: 503,
    "storage_busy": 503,
    "storage_unavailable": 503,
    "publish_unknown": 503,
    REASON_HANDLER_FAULT: 500,
}


@dataclass(frozen=True)
class DoorAnswer:
    """One answer and, for the network ingress, its HTTP status."""

    body: dict[str, Any]
    http_status: int = 200

    @property
    def ok(self) -> bool:
        return bool(self.body.get("ok"))


def refusal(reason_tag: str, detail: str, **values: Any) -> DoorAnswer:
    error: dict[str, Any] = {"reason_tag": reason_tag, "detail": detail, **values}
    return DoorAnswer({"ok": False, "error": error}, HTTP_STATUS_BY_REASON.get(reason_tag, 500))


def replied(reply: Any) -> DoorAnswer:
    return DoorAnswer({"ok": True, "reply": reply})


def durable_answer(state: str, request_id: str, reply: Any = None) -> DoorAnswer:
    body: dict[str, Any] = {"ok": True, "durable_state": state, "request_id": request_id}
    if state != DURABLE_PROCESSING:
        body["reply"] = reply
    return DoorAnswer(body)


__all__ = ["HTTP_STATUS_BY_REASON", "DoorAnswer", "durable_answer", "refusal", "replied"]
