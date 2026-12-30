"""ReplySealing — how a service keeps the durable replies that carry text sealed.

A service hands one in its :class:`~lnservicepattern.service_definition.ServiceDefinition`; the durable reply ledger
(:mod:`lnservicepattern.durable_reply_ledger`) asks it, for each reply, whether to seal it, lays the sealed octets in
:data:`SEALED_REPLY_TABLE` beside the plain table, and asks it to open them when the reply is answered. This module
names the protocol and the table only, so a host of request-reply doors that imports the definition loads no durable
engine.
"""

from __future__ import annotations

from typing import Any, Protocol

SEALED_REPLY_TABLE = "lnservice_durable_reply_sealed"


class ReplySealing(Protocol):
    """:meth:`seal_reply` answers the sealed octets of *body*, or ``None`` when this reply stays plain.
    :meth:`open_reply` answers the body back from the octets :meth:`seal_reply` gave for the same message id and
    outcome. Both may raise; the ledger lets the error go up."""

    def seal_reply(self, message_id: str, outcome: str, body: Any) -> bytes | None: ...

    def open_reply(self, message_id: str, outcome: str, sealed: bytes) -> Any: ...


__all__ = ["ReplySealing", "SEALED_REPLY_TABLE"]
