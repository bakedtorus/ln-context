"""Independent messaging primitives: durable messages between processes, memory channels between threads.

The package head imports no submodule eagerly: ``from lnmpmc import Broker`` loads ``lnmpmc.broker`` on
first use through :func:`__getattr__`, so a caller that needs only a pure module such as :mod:`lnmpmc.backoff` (the
service pattern's client computes its resend waits with it) does not load the broker, the claims or the retention
with it. The public names are the same as before; type checkers read them from the imports below.
"""

from __future__ import annotations

import importlib
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from lnmpmc.backoff import BackoffBounds
    from lnmpmc.broker import Broker
    from lnmpmc.memory_channel import (
        ChannelClosed,
        MemoryChannel,
        ReceiveTimedOut,
        ReplyAlreadyFilled,
        ReplySlot,
        ReplyTimedOut,
    )
    from lnmpmc.claims import (
        ClaimResult,
        ClaimToken,
        DeadLetterTransition,
        DeliveryQueue,
        MessageEnvelope,
        RetryPolicy,
    )
    from lnmpmc.retention import reclaim_settled_payloads, retire_message_identities
    from lnmpmc.streams import (
        EventStreams,
        StreamEvent,
        StreamLimits,
        StreamPage,
        StreamPolicy,
    )
    from lnmpmc.transaction import BrokerTransaction
    from lnmpmc.values import (
        BrokerAddress,
        BrokerRefusal,
        PublishLimits,
        PublishReceipt,
        PublishRequest,
    )

# Each public name and the submodule that defines it.
_MODULE_OF_NAME = {
    "BackoffBounds": "lnmpmc.backoff",
    "Broker": "lnmpmc.broker",
    "ClaimResult": "lnmpmc.claims",
    "ClaimToken": "lnmpmc.claims",
    "DeadLetterTransition": "lnmpmc.claims",
    "DeliveryQueue": "lnmpmc.claims",
    "MessageEnvelope": "lnmpmc.claims",
    "RetryPolicy": "lnmpmc.claims",
    "ChannelClosed": "lnmpmc.memory_channel",
    "MemoryChannel": "lnmpmc.memory_channel",
    "ReceiveTimedOut": "lnmpmc.memory_channel",
    "ReplyAlreadyFilled": "lnmpmc.memory_channel",
    "ReplySlot": "lnmpmc.memory_channel",
    "ReplyTimedOut": "lnmpmc.memory_channel",
    "reclaim_settled_payloads": "lnmpmc.retention",
    "retire_message_identities": "lnmpmc.retention",
    "EventStreams": "lnmpmc.streams",
    "StreamEvent": "lnmpmc.streams",
    "StreamLimits": "lnmpmc.streams",
    "StreamPage": "lnmpmc.streams",
    "StreamPolicy": "lnmpmc.streams",
    "BrokerTransaction": "lnmpmc.transaction",
    "BrokerAddress": "lnmpmc.values",
    "BrokerRefusal": "lnmpmc.values",
    "PublishLimits": "lnmpmc.values",
    "PublishReceipt": "lnmpmc.values",
    "PublishRequest": "lnmpmc.values",
}


def __getattr__(name: str) -> Any:
    """Load a public name's submodule on first use; a submodule name loads that submodule."""
    module_name = _MODULE_OF_NAME.get(name)
    if module_name is not None:
        value = getattr(importlib.import_module(module_name), name)
        globals()[name] = value
        return value
    try:
        return importlib.import_module(f"{__name__}.{name}")
    except ModuleNotFoundError as missing:
        if missing.name != f"{__name__}.{name}":
            raise
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}") from None


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(_MODULE_OF_NAME))


__all__ = [
    "BackoffBounds",
    "Broker",
    "BrokerAddress",
    "BrokerRefusal",
    "BrokerTransaction",
    "ChannelClosed",
    "ClaimResult",
    "ClaimToken",
    "DeadLetterTransition",
    "DeliveryQueue",
    "EventStreams",
    "MemoryChannel",
    "MessageEnvelope",
    "PublishLimits",
    "PublishReceipt",
    "PublishRequest",
    "ReceiveTimedOut",
    "ReplyAlreadyFilled",
    "ReplySlot",
    "ReplyTimedOut",
    "RetryPolicy",
    "StreamEvent",
    "StreamLimits",
    "StreamPage",
    "StreamPolicy",
    "reclaim_settled_payloads",
    "retire_message_identities",
]
