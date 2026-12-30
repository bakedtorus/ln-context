"""A service as the patterns see it: its settings and one handler per door.

A request-reply handler takes the verified sender and the request payload and returns the reply payload (any JSON
value); an exception is answered as ``handler_fault`` on that connection.

A durable message handler takes a :class:`DurableMessage` and returns a :class:`DurableReply`. Its contract is the one
the durable message pattern lays on every consumer: it records ``message_key`` in the same
transaction as its effect, and when the key is already recorded it makes no effect and returns the reply it recorded.
A reply with ``failed`` set is the answer as it stands. An exception means the handler's transaction did not commit,
so no effect was made; the message is retried.

Every durable door also gives a recorded reply lookup: it takes a message key and returns the reply
recorded with that key's effect, or ``None`` when the key has no record. It only reads and makes no effect. Since the
handler records the key in the effect's transaction, ``None`` settles that the key made no effect. Before a message
past its attempt limit is settled, the engine asks the lookup: a recorded reply is the answer, ``None`` is «processing
failed».

A service may also hand a :class:`~lnservicepattern.reply_sealing.ReplySealing`: the engine then
records the replies it seals in the sealed reply table and opens them when it answers. Without one every reply is kept
plain, as before.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from lnservicepattern.credential_table import VerifiedSender
from lnservicepattern.reply_sealing import ReplySealing
from lnservicepattern.service_settings import (
    INGRESS_NETWORK_HTTP,
    INTERACTION_DURABLE_MESSAGE,
    INTERACTION_REQUEST_REPLY,
    ServiceSettings,
    ServiceSettingsError,
)
from lnservicepattern.static_page import StaticPage


@dataclass(frozen=True)
class DurableMessage:
    """One delivery of a durable message to its handler.

    ``message_key`` is the sender's broker address and the request id joined by ``/``: unique per sender, the same on
    every redelivery and every resend of that request. ``first_sent_at`` is the sender's first-send time the broker
    accepted with the message (the age the key's retention runs from); a consumer that keeps the key for
    the same window reads it here rather than from the payload.
    """

    message_key: str
    message_id: str
    door: str
    sender_ref: str
    request_id: str
    payload: Any
    first_sent_at: float | None = None


@dataclass(frozen=True)
class DurableReply:
    """What a durable handler answers; ``failed`` marks a refusal the handler decided, kept as the answer."""

    body: Any
    failed: bool = False


RequestReplyHandler = Callable[[VerifiedSender, Any], Any]
DurableMessageHandler = Callable[[DurableMessage], DurableReply]
RecordedReplyLookup = Callable[[str], DurableReply | None]


@dataclass(frozen=True)
class ServiceDefinition:
    """Settings plus handlers; every door has exactly the handler kind its interaction names.

    A durable door has a handler in ``durable_handlers`` and a recorded reply lookup in ``recorded_reply_lookups``.
    ``static_page`` is the page a network ingress serves at the route without a credential.
    """

    settings: ServiceSettings
    request_reply_handlers: Mapping[str, RequestReplyHandler] = field(default_factory=dict)
    durable_handlers: Mapping[str, DurableMessageHandler] = field(default_factory=dict)
    recorded_reply_lookups: Mapping[str, RecordedReplyLookup] = field(default_factory=dict)
    static_page: StaticPage | None = None
    reply_sealing: ReplySealing | None = None

    def __post_init__(self) -> None:
        name = self.settings.service_name
        if self.static_page is not None and (not isinstance(self.static_page, StaticPage)
                                             or self.settings.ingress.kind != INGRESS_NETWORK_HTTP):
            raise ServiceSettingsError(f"service {name!r} static_page has to be a StaticPage on a network_http "
                                       "ingress")
        wanted_reply = {d.name for d in self.settings.doors if d.interaction == INTERACTION_REQUEST_REPLY}
        wanted_durable = {d.name for d in self.settings.doors if d.interaction == INTERACTION_DURABLE_MESSAGE}
        for kind, wanted, given in (("request-reply handlers", wanted_reply, set(self.request_reply_handlers)),
                                    ("durable message handlers", wanted_durable, set(self.durable_handlers)),
                                    ("recorded reply lookups", wanted_durable, set(self.recorded_reply_lookups))):
            if wanted != given:
                raise ServiceSettingsError(
                    f"service {name!r} {kind} do not match its doors: missing {sorted(wanted - given)}, "
                    f"without a door {sorted(given - wanted)}")
        for door, handler in (*self.request_reply_handlers.items(), *self.durable_handlers.items(),
                              *self.recorded_reply_lookups.items()):
            if not callable(handler):
                raise ServiceSettingsError(f"service {name!r} handler or lookup for door {door!r} is not callable")


__all__ = ["DurableMessage", "DurableMessageHandler", "DurableReply", "RecordedReplyLookup", "RequestReplyHandler",
           "ServiceDefinition"]
