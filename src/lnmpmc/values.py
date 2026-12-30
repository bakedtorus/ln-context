"""Publication values and versioned request fingerprint.

``first_sent_at`` is send metadata, not content: the sender sets it once, when it first creates the
request id, and keeps it on every resend. It is not part of the request digest (digest version 1 is
unchanged), so a resend compares equal to the first send whatever clock read it. The broker validates it
(:meth:`lnmpmc.Broker.check_request_age`).
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any


class BrokerRefusal(Exception):
    """Machine-readable refusal; unknown publication retains the original key."""

    def __init__(self, code: str, request_id: str = "") -> None:
        super().__init__(code)
        self.code = code
        self.request_id = request_id


def nonempty(value: str) -> None:
    if not isinstance(value, str) or not value:
        raise BrokerRefusal("invalid_request")


@dataclass(frozen=True, order=True)
class BrokerAddress:
    broker_id: str
    address_id: str

    def __post_init__(self) -> None:
        nonempty(self.broker_id)
        nonempty(self.address_id)


@dataclass(frozen=True)
class PublishLimits:
    """Explicit acceptance budgets, without deployment defaults."""

    max_messages: int
    max_payload_bytes: int
    max_pending_per_address: int

    def __post_init__(self) -> None:
        for value in (self.max_messages, self.max_payload_bytes, self.max_pending_per_address):
            if type(value) is not int or value < 1:
                raise BrokerRefusal("invalid_limits")


@dataclass(frozen=True)
class PublishRequest:
    request_id: str
    recipients: tuple[BrokerAddress, ...]
    kind: str
    payload: Any
    correlation_id: str | None = None
    causation: Any = None
    first_sent_at: float = field(kw_only=True)

    def canonical(self) -> tuple[tuple[BrokerAddress, ...], str, str]:
        nonempty(self.request_id)
        nonempty(self.kind)
        if self.correlation_id is not None:
            nonempty(self.correlation_id)
        if not self.recipients or any(not isinstance(r, BrokerAddress) for r in self.recipients):
            raise BrokerRefusal("invalid_request", self.request_id)
        recipients = tuple(sorted(set(self.recipients)))
        try:
            _json_value(self.payload)
            _json_value(self.causation)
            canonical = json.dumps({
                "version": 1, "recipients": [[r.broker_id, r.address_id] for r in recipients],
                "kind": self.kind, "payload": self.payload,
                "correlation_id": self.correlation_id, "causation": self.causation,
            }, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
            digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        except (ValueError, TypeError, UnicodeError, RecursionError) as failed:
            raise BrokerRefusal("invalid_request", self.request_id) from failed
        return recipients, canonical, digest


def _json_value(value: Any) -> None:
    if type(value) in (str, int, float, bool, type(None)):
        return
    if type(value) is list:
        for item in value:
            _json_value(item)
        return
    if type(value) is dict and all(type(key) is str for key in value):
        for item in value.values():
            _json_value(item)
        return
    raise BrokerRefusal("invalid_request")


@dataclass(frozen=True)
class DeliveryReceipt:
    delivery_id: str
    recipient: BrokerAddress
    queue_seq: int
    state: str


@dataclass(frozen=True)
class PublishReceipt:
    message_id: str
    deliveries: tuple[DeliveryReceipt, ...]
    replayed: bool
