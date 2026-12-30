"""One mounted service: the door table, the scope check and the interaction dispatch.

Both ingress kinds come here after their own gate (the local socket's authenticate frame; the network ingress's Bearer
credential, binding header and Origin) with the verified sender, the door name and the request object. In order:

1. a draining service refuses a new request with ``draining`` (requests already in flight finish);
2. an unknown door is ``door_unknown``;
3. a credential whose scope is below the door's is ``scope_insufficient`` with ``scope_required`` and ``scope_held``
   — the handler is not called and nothing is accepted;
4. the door goes to the implementation of its interaction kind through the one seam
   (:mod:`lnservicepattern.interaction_seam`): a request-reply door's handler answers, a durable door goes to the
   service's durable message engine. This module imports neither implementation.

The sender is the verified one; a ``sender`` or ``credential_ref`` field in the request body is never read.

A request is in flight until its answer is written: :meth:`ServiceMount.call` hands the answer to the
ingress's ``deliver`` function inside the in-flight count, so a drain that sees no request in flight never closes a
connection whose answer is still to be written.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable, Mapping
from typing import TYPE_CHECKING, Any

from lnservicepattern.credential_table import IssuedCredentialTable, VerifiedSender, scope_allows
from lnservicepattern.door_answer import DoorAnswer, refusal
from lnservicepattern.interaction_seam import ServiceInteractions
from lnservicepattern.service_definition import ServiceDefinition
from lnservicepattern.service_settings import ServiceSettings
from lnservicepattern.static_page import StaticPage
from lnservicepattern.service_wire import (
    REASON_DOOR_UNKNOWN,
    REASON_DRAINING,
    REASON_SCOPE_INSUFFICIENT,
)

if TYPE_CHECKING:
    from lnservicepattern.durable_message_engine import DurableMessageEngine

logger = logging.getLogger(__name__)


class ServiceMount:
    """A service as one listener serves it; counts its requests in flight so a drain can wait for them."""

    def __init__(self, definition: ServiceDefinition, interactions: ServiceInteractions) -> None:
        self._definition = definition
        self._interactions = interactions
        self._issued = IssuedCredentialTable()
        self._lock = threading.Condition()
        self._in_flight = 0
        self._draining = False

    @property
    def settings(self) -> ServiceSettings:
        return self._definition.settings

    @property
    def static_page(self) -> StaticPage | None:
        """The page served at the route without a credential, or ``None``."""
        return self._definition.static_page

    @property
    def interactions(self) -> ServiceInteractions:
        return self._interactions

    @property
    def engine(self) -> DurableMessageEngine | None:
        """The service's durable message engine, or ``None`` when it has no durable door."""
        return self._interactions.durable_engine

    @property
    def issued_credentials(self) -> IssuedCredentialTable:
        """The credentials issued while the service runs (connection grants)."""
        return self._issued

    def authenticate(self, presented: object) -> VerifiedSender | None:
        """The sender of *presented*: a credential of the service's settings, else one issued while it runs."""
        verified = self.settings.credentials.authenticate(presented)
        if verified is not None:
            return verified
        return self._issued.authenticate(presented)

    def is_draining(self) -> bool:
        with self._lock:
            return self._draining

    def mark_draining(self) -> None:
        with self._lock:
            self._draining = True
        logger.info("service draining — service=%s; new requests are refused", self.settings.service_name)

    def wait_idle(self, grace_seconds: float) -> int:
        """Wait up to *grace_seconds* for the requests in flight; answers how many were left."""
        deadline = time.monotonic() + grace_seconds
        with self._lock:
            while self._in_flight:
                left = deadline - time.monotonic()
                if left <= 0:
                    break
                self._lock.wait(left)
            return self._in_flight

    def call(self, sender: VerifiedSender, door_name: object, request: Mapping[str, Any],
             deliver: Callable[[DoorAnswer], None]) -> None:
        """Answer one authenticated request (steps 1-4 of the module doc) through *deliver*, the ingress's answer write.

        The request counts as in flight until *deliver* returns or raises; its ``OSError`` (the peer is
        gone) goes up to the ingress, which drops that connection. A refusal while draining is delivered uncounted.
        """
        with self._lock:
            draining = self._draining
            if draining:
                logger.debug("request refused while draining — service=%s door=%s", self.settings.service_name,
                             door_name)
            else:
                self._in_flight += 1
        if draining:
            deliver(refusal(REASON_DRAINING, "the service is draining; send again after it restarts"))
            return
        try:
            deliver(self._dispatch(sender, door_name, request))
        finally:
            with self._lock:
                self._in_flight -= 1
                self._lock.notify_all()

    def _dispatch(self, sender: VerifiedSender, door_name: object, request: Mapping[str, Any]) -> DoorAnswer:
        service = self.settings.service_name
        door = self.settings.door(door_name) if isinstance(door_name, str) else None
        if door is None:
            return refusal(REASON_DOOR_UNKNOWN, f"service {service!r} has no door {door_name!r}")
        if not scope_allows(sender.scope, door.required_scope):
            logger.warning("scope refused — service=%s door=%s needs %s; credential %s holds %s (handler not called)",
                           service, door.name, door.required_scope, sender.credential_ref, sender.scope)
            return refusal(REASON_SCOPE_INSUFFICIENT, f"door {door.name!r} needs the {door.required_scope} scope",
                           scope_required=door.required_scope, scope_held=sender.scope)
        return self._interactions.answer(sender, door, request)


__all__ = ["ServiceMount"]
