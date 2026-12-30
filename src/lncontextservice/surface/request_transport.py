"""Authenticated request metadata and evidence-only recovery.

The owner supplies the body port and authenticated scope. Context-local binding
is captured by the surface before enqueueing; it never depends on propagation
to the writer thread. Unsupported clients keep the legacy contract.

The metadata carries the sender's first-send time (``first_sent_at``).
:meth:`RequestTransport.bind` refuses a request first sent past the
resend window with ``operation_expired`` before any receipt lookup, whether or
not its receipt still exists, so a retired receipt never turns into a second
execution; a first-send time too far ahead of this clock is refused as invalid.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import asdict
import logging
import time
from typing import Any, Callable

from lncontextservice.access.operation_retention import (
    DEFAULT_OPERATION_RETENTION_SECONDS,
    FIRST_SENT_EXPIRED,
    FIRST_SENT_FUTURE,
    FirstSentInvalid,
    first_sent_verdict,
    parse_first_sent,
)

from lncontextservice.access.request_wire import (
    ERROR_OPERATION_EXPIRED,
    RECEIPT_TOOLS as RECEIPT_TOOLS,
    REQUEST_META as REQUEST_META,
    request_digest as request_digest,
)
from lncontext.body.body_context import BodyContext
from lncontext.body.request_form import FormRequest, RequestBinding
from lncontext.body.request_outcome import (
    RequestEvidenceError,
    RequestIdentity,
    RequestOutcome,
)

logger = logging.getLogger(__name__)

# The receipt key fields plus the first-send time — the whole metadata shape.
REQUEST_KEY_FIELDS = frozenset({"store_id", "incarnation", "request_id", "request_digest"})
REQUEST_FIELDS = REQUEST_KEY_FIELDS | {"first_sent_at"}

_active: ContextVar[FormRequest | None] = ContextVar("lncontext_request", default=None)


def current_request() -> FormRequest | None:
    return _active.get()


@contextmanager
def requesting(request: FormRequest | None) -> Iterator[None]:
    token = _active.set(request)
    try:
        yield
    finally:
        _active.reset(token)


def evidence(identity: RequestIdentity, outcome: RequestOutcome | None) -> dict[str, Any]:
    result: dict[str, Any] = {
        "state": "absent_receipt" if outcome is None else "confirmed",
        "identity": asdict(identity),
        "original_response_restored": False,
    }
    if outcome is not None:
        result["outcome"] = asdict(outcome)
    return result


def replayed_response(identity: RequestIdentity, outcome: RequestOutcome) -> dict[str, Any]:
    """The minimal answer of a request whose key is already recorded.

    It carries the receipt's evidence and says the original response was not restored; it is what a settled
    request answers instead of running again, whether the form found the receipt or the consumer did first.
    """
    return {"ok": outcome.kind == "committed", "result": {
        "request_evidence": evidence(identity, outcome),
    }}


class RequestTransport:
    def __init__(self, body: BodyContext, authorized_scope: str,
                 retention_seconds: float = DEFAULT_OPERATION_RETENTION_SECONDS,
                 clock: Callable[[], float] = time.time) -> None:
        if not authorized_scope.strip():
            raise ValueError("an authenticated scope is required")
        if retention_seconds <= 0:
            raise ValueError("a positive resend window is required")
        self._body = body
        self._scope = authorized_scope
        self._retention = float(retention_seconds)
        self._clock = clock

    def coordinates(self) -> dict[str, str]:
        return asdict(self._body.store_identity())

    def bind(self, metadata: Any, method: str,
             arguments: Mapping[str, Any] | None = None) -> FormRequest:
        if method not in RECEIPT_TOOLS:
            raise RequestEvidenceError("request_method_unsupported")
        if (not isinstance(metadata, Mapping) or set(metadata) != REQUEST_FIELDS
                or any(not isinstance(metadata[key], str) or not metadata[key].strip()
                       for key in REQUEST_KEY_FIELDS)):
            raise RequestEvidenceError("request_metadata_invalid")
        try:
            first_sent_at = parse_first_sent(metadata["first_sent_at"])
        except FirstSentInvalid as invalid:
            raise RequestEvidenceError("request_metadata_invalid") from invalid
        now = self._clock()
        verdict = first_sent_verdict(first_sent_at, now, self._retention)
        if verdict == FIRST_SENT_EXPIRED:
            logger.warning(
                "request %r first sent at %.3f is past the resend window of %.0fs "
                "(now %.3f) — refused before receipt lookup",
                metadata["request_id"], first_sent_at, self._retention, now,
            )
            raise RequestEvidenceError(ERROR_OPERATION_EXPIRED)
        if verdict == FIRST_SENT_FUTURE:
            logger.warning(
                "request %r first sent at %.3f is ahead of this clock (now %.3f) "
                "beyond the allowed skew — refused", metadata["request_id"],
                first_sent_at, now,
            )
            raise RequestEvidenceError("request_metadata_invalid")
        current = self._body.store_identity()
        identity = RequestIdentity(metadata["store_id"], metadata["incarnation"],
                                   self._scope, metadata["request_id"], method,
                                   metadata["request_digest"])
        if (identity.store_id, identity.incarnation) != (current.store_id, current.incarnation):
            raise RequestEvidenceError("request_store_mismatch")
        if arguments is not None:
            try:
                digest = request_digest(method, arguments)
            except (ValueError, TypeError) as invalid:
                raise RequestEvidenceError("request_metadata_invalid") from invalid
            if identity.request_digest != digest:
                raise RequestEvidenceError("request_digest_mismatch")
        return FormRequest(identity, RequestBinding(current.store_id, current.incarnation,
                                                    self._scope), first_sent_at)

    def scope(self) -> str:
        """The authenticated scope this transport binds receipts to."""
        return self._scope

    def recorded(self, request_id: str) -> dict[str, Any] | None:
        """The minimal answer of *request_id* in this scope when its receipt stands, else ``None``.

        Read only and keyed by the request id alone: the consumer that keys the request asks this
        before running a redelivered message and when the durable pattern settles one past its attempt limit.
        """
        current = self._body.store_identity()
        found = self._body.request_outcomes(
            store_id=current.store_id, incarnation=current.incarnation,
            authorized_scope=self._scope,
        ).inspect_recorded(request_id)
        if found is None:
            logger.debug("no receipt for request %r in scope %r", request_id, self._scope)
            return None
        identity, outcome = found
        logger.debug("receipt found for request %r in scope %r — %s", request_id, self._scope, outcome.kind)
        return replayed_response(identity, outcome)

    def inspect(self, metadata: Any, method: str) -> dict[str, Any]:
        request = self.bind(metadata, method)
        outcome = self._body.request_outcomes(
            store_id=request.binding.store_id, incarnation=request.binding.incarnation,
            authorized_scope=self._scope,
        ).inspect(request.identity)
        return evidence(request.identity, outcome)
