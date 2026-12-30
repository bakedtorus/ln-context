"""The request-reply interaction pattern: one request, one reply on the same connection.

The door's handler is called with the verified sender and the request's payload; its return value is the reply, and
an exception is a ``handler_fault`` refusal logged with its traceback. Nothing is kept after the answer.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any

from lnservicepattern.credential_table import VerifiedSender
from lnservicepattern.door_answer import DoorAnswer, refusal, replied
from lnservicepattern.service_definition import RequestReplyHandler
from lnservicepattern.service_settings import DoorSettings
from lnservicepattern.service_wire import REASON_HANDLER_FAULT

logger = logging.getLogger(__name__)


class RequestReplyInteraction:
    """The request-reply doors of one service."""

    def __init__(self, service_name: str, handlers: Mapping[str, RequestReplyHandler]) -> None:
        self._service_name = service_name
        self._handlers = dict(handlers)

    def answer(self, sender: VerifiedSender, door: DoorSettings, request: Mapping[str, Any]) -> DoorAnswer:
        handler = self._handlers[door.name]
        try:
            reply = handler(sender, request.get("payload"))
        except Exception as fault:  # noqa: BLE001 — answered on this connection, logged with its traceback.
            logger.exception("request-reply handler failed — service=%s door=%s sender=%s", self._service_name,
                             door.name, sender.credential_ref)
            return refusal(REASON_HANDLER_FAULT, f"{type(fault).__name__}: {fault}")
        logger.debug("request-reply answered — service=%s door=%s sender=%s", self._service_name, door.name,
                     sender.credential_ref)
        return replied(reply)

    def stop(self) -> None:
        """Nothing runs between requests, so there is nothing to stop."""


__all__ = ["RequestReplyInteraction"]
