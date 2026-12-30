"""The one seam from a door's interaction kind to that kind's implementation.

The ingress side (:mod:`lnservicepattern.local_service_host`, :mod:`lnservicepattern.service_mount`) never imports an
interaction implementation at its module head. When a service is mounted, :func:`open_service_interactions` opens one
implementation per interaction kind its doors use: ``request_reply`` → :mod:`lnservicepattern.request_reply_interaction`,
``durable_message`` → :mod:`lnservicepattern.durable_message_engine`, imported here only when the service has a
durable door. So a host that mounts only request-reply services never loads the durable message engine or lnmpmc's
broker, and the durable message module can be taken out without the ingress failing to import.

Each implementation answers ``answer(sender, door, request)`` with a door answer and ends with ``stop``.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping
from typing import TYPE_CHECKING, Any, Protocol

from lnservicepattern.credential_table import VerifiedSender
from lnservicepattern.door_answer import DoorAnswer
from lnservicepattern.service_definition import ServiceDefinition
from lnservicepattern.service_settings import (
    INTERACTION_DURABLE_MESSAGE,
    INTERACTION_REQUEST_REPLY,
    DoorSettings,
)

if TYPE_CHECKING:
    from lnservicepattern.durable_message_engine import DurableMessageEngine

logger = logging.getLogger(__name__)


class DoorInteraction(Protocol):
    """One interaction kind's implementation for one service."""

    def answer(self, sender: VerifiedSender, door: DoorSettings, request: Mapping[str, Any]) -> DoorAnswer: ...

    def stop(self) -> None: ...


class ServiceInteractions:
    """The interaction implementations one mounted service uses, by interaction kind."""

    def __init__(self, service_name: str, by_kind: Mapping[str, DoorInteraction],
                 durable_engine: DurableMessageEngine | None) -> None:
        self._service_name = service_name
        self._by_kind = dict(by_kind)
        self._durable_engine = durable_engine

    @property
    def durable_engine(self) -> DurableMessageEngine | None:
        """The service's durable message engine, or ``None`` when it has no durable door."""
        return self._durable_engine

    def answer(self, sender: VerifiedSender, door: DoorSettings, request: Mapping[str, Any]) -> DoorAnswer:
        return self._by_kind[door.interaction].answer(sender, door, request)

    def stop(self) -> None:
        for kind, interaction in self._by_kind.items():
            interaction.stop()
            logger.debug("interaction stopped — service=%s kind=%s", self._service_name, kind)


def open_service_interactions(definition: ServiceDefinition, *, previous_owner_fenced: bool,
                              engine_clock: Callable[[], float] | None = None) -> ServiceInteractions:
    """Open the implementation of every interaction kind the service's doors use; a durable engine is started."""
    settings = definition.settings
    kinds = {door.interaction for door in settings.doors}
    by_kind: dict[str, DoorInteraction] = {}
    engine: DurableMessageEngine | None = None
    if INTERACTION_REQUEST_REPLY in kinds:
        from lnservicepattern.request_reply_interaction import RequestReplyInteraction
        by_kind[INTERACTION_REQUEST_REPLY] = RequestReplyInteraction(settings.service_name,
                                                                     definition.request_reply_handlers)
    if INTERACTION_DURABLE_MESSAGE in kinds:
        from lnservicepattern.durable_message_engine import (
            open_durable_message_interaction,
        )
        durable = open_durable_message_interaction(definition, previous_owner_fenced=previous_owner_fenced,
                                                   clock=engine_clock)
        by_kind[INTERACTION_DURABLE_MESSAGE] = durable
        engine = durable.engine
    logger.debug("interactions opened — service=%s kinds=%s", settings.service_name, sorted(by_kind))
    return ServiceInteractions(settings.service_name, by_kind, engine)


__all__ = ["DoorInteraction", "ServiceInteractions", "open_service_interactions"]
