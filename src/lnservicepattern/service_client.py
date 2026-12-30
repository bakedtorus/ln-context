"""The client side of the ingress and interaction patterns.

A client opens the same kind of connection the service's :class:`~lnservicepattern.service_settings.IngressSettings`
describes, presents its credential (the authenticate frame on a local socket — after checking that the socket is this
account's alone — or the Bearer header with the binding header on the network), and calls a door in the shape its
interaction takes. It writes nothing durable: a durable call keeps its request id and ``first_sent_at`` in memory for
the length of the call only.

:meth:`ServiceClient.call` sends one request-reply call and answers the reply, or raises :class:`ServiceCallRefused`.

:meth:`ServiceClient.send_durable` sends one durable request. When the connection fails, or the service answers
``processing`` or a resendable refusal (``not_accepted``, ``draining``, a storage code), it sends again with the same
request id and ``first_sent_at``, waiting as :func:`lnmpmc.backoff.next_wait` answers for the given bounds; the broker
folds the repeats into one message, so the effect is made once and every answer after the reply is that reply. When
the bounds run out it answers ``result_unknown`` with the request id: the caller then does not know the outcome and
confirms it by reading the service's state. ``request_conflict`` and ``request_expired`` are raised, never resent. On a local socket the ownership refusal
(:class:`~lnservicepattern.local_socket_access.LocalSocketNotPrivate`) and the platform refusal
(:class:`~lnservicepattern.local_socket_access.LocalSocketPlatformUnsupported`) are raised as they are by both calls,
never turned into :class:`ServiceUnreachable` and never resent.

The client imports none of the server side (listeners, mount, interactions, engine): what both sides speak is
:mod:`lnservicepattern.service_wire`, and the resend waits come from :mod:`lnmpmc.backoff` alone.
"""

from __future__ import annotations

import http.client
import json
import logging
import socket
import ssl
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from lnmpmc.backoff import BackoffBounds, next_wait
from lnservicepattern.local_socket_access import (
    LocalSocketPlatformUnsupported,
    new_stream_socket,
    require_private_socket,
)
from lnservicepattern.service_settings import INGRESS_LOCAL_SOCKET, IngressSettings
from lnservicepattern.service_wire import (
    AUTHENTICATE_METHOD,
    AUTHORIZATION_HEADER,
    BEARER_PREFIX,
    DURABLE_PROCESSING,
    ORIGIN_HEADER,
    REASON_UNAUTHORIZED,
    RESENDABLE_REASONS,
    door_path,
)

logger = logging.getLogger(__name__)

DURABLE_RESULT_UNKNOWN = "result_unknown"
_MAX_ANSWER_BYTES = 16 * 1024 * 1024


class ServiceCallRefused(Exception):
    """The service refused the call; ``reason_tag`` and ``values`` are the refusal's.

    ``sent_before`` is true when :meth:`ServiceClient.send_durable` raised it after an earlier send of the same key may
    have reached the service (it answered ``processing``, or its answer was lost): that write may have been applied
    although this send was refused (a credential renewed between two sends of one write).
    """

    def __init__(self, reason_tag: str, values: dict[str, Any], *, sent_before: bool = False) -> None:
        super().__init__(f"{reason_tag}: {values.get('detail', '')}")
        self.reason_tag = reason_tag
        self.values = values
        self.sent_before = sent_before


class ServiceUnreachable(OSError):
    """No answer came back: the connection could not be made, or broke before the answer.

    ``sent_possibly`` is false when the request surely never left this process — the connection was refused, the
    name did not resolve, the socket file was missing — and true when it may have reached the service.
    """

    def __init__(self, message: str, *, sent_possibly: bool = True) -> None:
        super().__init__(message)
        self.sent_possibly = sent_possibly


def _refused_before_sending(failure: BaseException) -> bool:
    return isinstance(failure, (ConnectionRefusedError, FileNotFoundError, socket.gaierror))


@dataclass(frozen=True)
class DurableSendOutcome:
    """``state`` is replied, failed or result_unknown; the request id is the key a caller confirms with.

    ``sent_possibly`` is false only for a result_unknown whose every attempt was refused before sending (the service
    was never reached, so the request made no effect); a caller may then say «not sent» instead of «unknown».
    """

    state: str
    request_id: str
    first_sent_at: float
    reply: Any = None
    sent_possibly: bool = True


class ServiceClient:
    """One service as one credential reaches it; each call opens its own connection."""

    def __init__(self, ingress: IngressSettings, credential: str | None, *, request_timeout_seconds: float,
                 origin: str | None = None, port: int | None = None,
                 tls_context: ssl.SSLContext | None = None, sleep: Callable[[float], None] = time.sleep) -> None:
        self._ingress = ingress
        self._credential = credential
        self._timeout = request_timeout_seconds
        self._origin = origin
        self._port = port if port is not None else ingress.port
        self._tls_context = tls_context
        self._sleep = sleep

    def call(self, door: str, payload: Any) -> Any:
        answer = self._exchange(door, {"payload": payload})
        if not answer.get("ok"):
            raise self._refused(answer)
        return answer.get("reply")

    def send_durable(self, door: str, payload: Any, *, resend: BackoffBounds, request_id: str | None = None,
                     first_sent_at: float | None = None) -> DurableSendOutcome:
        key = request_id if request_id is not None else uuid.uuid4().hex
        sent_at = first_sent_at if first_sent_at is not None else time.time()
        request = {"payload": payload, "request_id": key, "first_sent_at": sent_at}
        started = time.monotonic()
        attempt = 0
        reached = False
        while True:
            attempt += 1
            why: str
            reached_before = reached
            try:
                answer = self._exchange(door, request)
            except ServiceUnreachable as unreachable:
                reached = reached or unreachable.sent_possibly
                why = f"unreachable: {unreachable}"
            else:
                reached = True
                if answer.get("ok"):
                    state = answer.get("durable_state")
                    if state != DURABLE_PROCESSING:
                        logger.debug("durable call answered — door=%s request=%s state=%s attempts=%d", door, key,
                                     state, attempt)
                        return DurableSendOutcome(str(state), key, sent_at, answer.get("reply"))
                    why = "processing"
                else:
                    refused = self._refused(answer)
                    if refused.reason_tag not in RESENDABLE_REASONS:
                        refused.sent_before = reached_before
                        if reached_before:
                            logger.warning("durable call refused after an earlier send may have reached the service — "
                                           "door=%s request=%s reason=%s attempts=%d", door, key, refused.reason_tag,
                                           attempt)
                        raise refused
                    why = refused.reason_tag
            wait = next_wait(resend, attempt, time.monotonic() - started)
            if wait is None:
                logger.warning("durable call result unknown — door=%s request=%s attempts=%d last=%s sent_possibly=%s",
                               door, key, attempt, why, reached)
                return DurableSendOutcome(DURABLE_RESULT_UNKNOWN, key, sent_at, sent_possibly=reached)
            logger.debug("durable call sent again — door=%s request=%s attempt=%d last=%s wait=%.3fs", door, key,
                         attempt, why, wait)
            self._sleep(wait)

    @staticmethod
    def _refused(answer: dict[str, Any]) -> ServiceCallRefused:
        error = answer.get("error")
        values = dict(error) if isinstance(error, dict) else {"detail": repr(answer)}
        return ServiceCallRefused(str(values.get("reason_tag", "malformed_answer")), values)

    def _exchange(self, door: str, request: dict[str, Any]) -> dict[str, Any]:
        if self._ingress.kind == INGRESS_LOCAL_SOCKET:
            return self._exchange_local(door, request)
        return self._exchange_network(door, request)

    def _exchange_local(self, door: str, request: dict[str, Any]) -> dict[str, Any]:
        path = self._ingress.socket_path
        assert path is not None
        try:
            require_private_socket(path)
            with new_stream_socket() as channel:
                channel.settimeout(self._timeout)
                channel.connect(str(path))
                reader = channel.makefile("rb")
                try:
                    if self._credential is not None:
                        authenticated = self._frame(channel, reader, {"id": 1, "method": AUTHENTICATE_METHOD,
                                                                      "credential": self._credential})
                        if not authenticated.get("ok"):
                            return authenticated
                    # no credential reaches an open local ingress with its door frame alone.
                    return self._frame(channel, reader, {"id": 2, "door": door, **request})
                finally:
                    reader.close()
        except FileNotFoundError as missing:
            raise ServiceUnreachable(f"no socket at {path}", sent_possibly=False) from missing
        except (PermissionError, LocalSocketPlatformUnsupported):
            # The ownership refusal (LocalSocketNotPrivate) and the platform refusal are raised as they are, never
            # turned into «unreachable», so send_durable does not resend on them.
            raise
        except OSError as failed:
            raise ServiceUnreachable(f"{type(failed).__name__}: {failed}",
                                     sent_possibly=not _refused_before_sending(failed)) from failed

    @staticmethod
    def _frame(channel: Any, reader: Any, frame: dict[str, Any]) -> dict[str, Any]:
        channel.sendall((json.dumps(frame, ensure_ascii=False) + "\n").encode("utf-8"))
        line = reader.readline(_MAX_ANSWER_BYTES)
        if not line:
            raise ServiceUnreachable("the connection closed before the answer")
        answer = json.loads(line.decode("utf-8"))
        if not isinstance(answer, dict):
            raise ServiceUnreachable("the answer is not a JSON object")
        return answer

    def _exchange_network(self, door: str, request: dict[str, Any]) -> dict[str, Any]:
        host = str(self._ingress.host)
        port = int(self._port or 0)
        connection: http.client.HTTPConnection
        # A client holds no certificate files: the ingress value says TLS when the service's does, and a client that
        # reaches a TLS listener by its address alone (an https endpoint) says so by giving its TLS context.
        if self._ingress.uses_tls() or self._tls_context is not None:
            connection = http.client.HTTPSConnection(host, port, timeout=self._timeout, context=self._tls_context)
        else:
            connection = http.client.HTTPConnection(host, port, timeout=self._timeout)
        if self._credential is None:
            raise ServiceCallRefused(REASON_UNAUTHORIZED, {"detail": "a network ingress needs a credential"})
        headers = {AUTHORIZATION_HEADER: BEARER_PREFIX + self._credential, "Content-Type": "application/json"}
        if self._ingress.binding_id is not None:
            headers[self._ingress.binding_header] = self._ingress.binding_id
        if self._origin is not None:
            headers[ORIGIN_HEADER] = self._origin
        body = json.dumps(request, ensure_ascii=False).encode("utf-8")
        try:
            connection.request("POST", door_path(self._ingress.route_name, door), body=body, headers=headers)
            response = connection.getresponse()
            raw = response.read(_MAX_ANSWER_BYTES)
        except (OSError, http.client.HTTPException) as failed:
            raise ServiceUnreachable(f"{type(failed).__name__}: {failed}",
                                     sent_possibly=not _refused_before_sending(failed)) from failed
        finally:
            connection.close()
        try:
            answer = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as unreadable:
            raise ServiceUnreachable(f"the answer is not JSON (HTTP {response.status})") from unreadable
        if not isinstance(answer, dict):
            raise ServiceUnreachable("the answer is not a JSON object")
        return answer


__all__ = ["DURABLE_RESULT_UNKNOWN", "DurableSendOutcome", "ServiceCallRefused", "ServiceClient",
           "ServiceUnreachable"]
