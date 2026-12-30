"""direct_owner_client — an MCP server of a direct store is a thin bridge to the store's owner process.

One process owns a direct store (:mod:`~lncontextservice.access.direct_owner_service`); every MCP server of every session
and worktree that uses the store reaches it here instead of opening the file. :class:`OwnerSession` holds one
conversation context at the owner: it opens it (``context_open``), and when no owner answers it launches one through
:class:`~lncontextservice.access.local_owner_ipc.LocalOwnerLauncher` and asks again on the bounded waits of
:func:`lnmpmc.backoff.next_wait` — a start race leaves one owner, the store lock's winner, and every launcher's
client meets it. It renews the lease while it runs and releases it at the end. Each JSON-RPC line from stdio goes to the
owner (``rpc``) and its answer and notifications come back to stdout (:func:`serve_through_owner`).

What the transport raises beyond :class:`~lncontextservice.access.local_owner_ipc.OwnerUnreachable` — a socket that is
not this account's alone, a platform without an owner-only socket — goes up as it is: nothing is launched and nothing
is asked again for it. A message that may have reached an owner that then stopped answering is not sent again (a write
must not run twice): its caller gets a JSON-RPC error saying the outcome is unknown. A context the owner no longer
knows (its lease lapsed, the owner ended) is opened again and the message sent once more — it never ran.

A session started where no store is yet (:func:`serve_until_store_then_owner`) answers as the absent server does, but
never opens a store in this process: before each tool call it looks for the store again, and once a direct store is
there it moves to the owner, tells the host its tool list changed, and sends that call and every later one through it.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from typing import Any, Callable, Dict, List, Mapping, Optional, TextIO, Tuple

from lncontextservice.access.direct_owner_service import (
    DETAIL_FIELD,
    DOOR_CONTEXT_OPEN,
    DOOR_CONTEXT_RELEASE,
    DOOR_CONTEXT_RENEW,
    DOOR_RPC,
    REASON_CONTEXT_UNKNOWN,
    REASON_OWNER_CLOSING,
    REFUSED_FIELD,
    ContextRequest,
)
from lncontextservice.access.local_owner_ipc import (
    LocalOwnerClientTransport,
    LocalOwnerEndpoint,
    LocalOwnerLauncher,
    REASON_TRANSPORT_DRAINING,
    OwnerRefused,
    OwnerUnreachable,
)
from lncontextservice.surface.tool_list_change import list_changed_line
from lnmpmc.backoff import BackoffBounds, next_wait

logger = logging.getLogger(__name__)

# One forwarded message may run a long tool (a first index fill, a recovery apply).
DIRECT_RPC_TIMEOUT_SECONDS = 600.0
# The owner's bookkeeping doors answer at once.
DIRECT_CONTROL_TIMEOUT_SECONDS = 10.0
# The waits while an owner comes up: a store's first open fills its index in the background, so this is the open only.
OWNER_START_BACKOFF = BackoffBounds(initial=0.05, max=0.5, deadline=60.0)
# Launch again after this many unanswered asks (a launched owner that lost to a closing one ends at once).
RELAUNCH_EVERY = 10
# JSON-RPC: the server's own error range — the outcome of the call is not known here.
OUTCOME_UNKNOWN_CODE = -32001


class OwnerSession:
    """One conversation context at a store's owner (module doc)."""

    def __init__(self, transport: LocalOwnerClientTransport, launcher: LocalOwnerLauncher, database_path: str,
                 endpoint: LocalOwnerEndpoint, request: ContextRequest, *,
                 start_backoff: BackoffBounds = OWNER_START_BACKOFF,
                 rpc_timeout_seconds: float = DIRECT_RPC_TIMEOUT_SECONDS,
                 sleep: Callable[[float], None] = time.sleep, clock: Callable[[], float] = time.monotonic) -> None:
        self._transport = transport
        self._launcher = launcher
        self._database_path = database_path
        self._endpoint = endpoint
        self._request = request
        self._backoff = start_backoff
        self._rpc_timeout = rpc_timeout_seconds
        self._sleep = sleep
        self._clock = clock
        self._lock = threading.Lock()
        self._context_id: Optional[str] = None
        self._renew_seconds = 0.0
        self._owner_pid: Optional[int] = None
        self._launches = 0
        self._stop = threading.Event()
        self._renewer: Optional[threading.Thread] = None

    # ------------------------------------------------------------ the context

    def open(self) -> str:
        """Open a context at the owner, launching one while none answers; the context's id."""
        started = self._clock()
        attempt = 0
        while True:
            attempt += 1
            try:
                reply = self._transport.call(DOOR_CONTEXT_OPEN, self._request.payload(), DIRECT_CONTROL_TIMEOUT_SECONDS)
            except OwnerUnreachable as unreachable:
                why = str(unreachable)
            except OwnerRefused as refused_call:
                # The transport refuses while the owner's socket drains — a closing owner, as below.
                if refused_call.reason_tag != REASON_TRANSPORT_DRAINING:
                    raise
                why = "the owner's socket is draining"
            else:
                refused = reply.get(REFUSED_FIELD) if isinstance(reply, Mapping) else "malformed_answer"
                if refused is None:
                    return self._opened(reply)
                if refused != REASON_OWNER_CLOSING:
                    raise OwnerRefused(str(refused), str(reply.get(DETAIL_FIELD, "")) if isinstance(reply, Mapping)
                                       else repr(reply))
                why = "the owner is closing"
            if attempt == 1 or attempt % RELAUNCH_EVERY == 0:
                self._launches += 1
                logger.info("no owner answers for %s (%s) — launching one", self._database_path, why)
                self._launcher.launch(self._database_path, self._endpoint)
            wait = next_wait(self._backoff, attempt, self._clock() - started)
            if wait is None:
                logger.error("no owner of %s came up after %d asks over %.1fs (last: %s); its log is %s",
                             self._database_path, attempt, self._clock() - started, why, self._endpoint.log_path)
                raise OwnerUnreachable(
                    f"the owner of {self._database_path} did not come up within {self._backoff.deadline:g}s "
                    f"(last: {why}); see {self._endpoint.log_path}", sent_possibly=False)
            self._sleep(wait)

    def _opened(self, reply: Mapping[str, Any]) -> str:
        context_id = str(reply["context_id"])
        with self._lock:
            self._context_id = context_id
            self._renew_seconds = float(reply.get("renew_seconds", 0) or 0)
            self._owner_pid = int(reply["pid"]) if reply.get("pid") is not None else None
        logger.info("owner context opened — %s at pid %s (%s)", context_id, self._owner_pid, self._endpoint.address)
        if self._renewer is None and self._renew_seconds > 0:
            self._renewer = threading.Thread(target=self._renew_loop, name="direct-owner-renew", daemon=True)
            self._renewer.start()
        return context_id

    def context_id(self) -> Optional[str]:
        with self._lock:
            return self._context_id

    def owner_pid(self) -> Optional[int]:
        with self._lock:
            return self._owner_pid

    def launches(self) -> int:
        return self._launches

    # ------------------------------------------------------------ the messages

    def forward(self, message: Mapping[str, Any]) -> Tuple[Optional[Dict[str, Any]], List[str]]:
        """The owner's answer to one message (``None`` for a notification) and the notification lines it sent."""
        for attempt in (1, 2):
            context_id = self.context_id() or self.open()
            try:
                reply = self._transport.call(DOOR_RPC, {"context_id": context_id, "message": dict(message)},
                                             self._rpc_timeout)
            except OwnerRefused as refused_call:
                # A draining socket handed the message to no handler: this owner is going, so the
                # context is opened at the next one and the message sent there once.
                if refused_call.reason_tag != REASON_TRANSPORT_DRAINING or attempt == 2:
                    raise
                logger.warning("the owner's socket is draining before %r reached it — opening a context again",
                               message.get("method"))
                self._forget(context_id)
                continue
            except OwnerUnreachable as unreachable:
                if unreachable.sent_possibly:
                    logger.error("the owner stopped answering after %r may have reached it — not sent again: %s",
                                 message.get("method"), unreachable)
                    return _outcome_unknown(message, str(unreachable)), []
                logger.warning("no owner answered before %r was sent — opening a context again: %s",
                               message.get("method"), unreachable)
                self._forget(context_id)
                continue
            if isinstance(reply, Mapping) and reply.get(REFUSED_FIELD) == REASON_CONTEXT_UNKNOWN and attempt == 1:
                logger.warning("the owner no longer knows context %s — opening it again", context_id)
                self._forget(context_id)
                continue
            if not isinstance(reply, Mapping) or REFUSED_FIELD in reply:
                raise OwnerRefused(str(reply.get(REFUSED_FIELD) if isinstance(reply, Mapping) else "malformed_answer"),
                                   str(reply.get(DETAIL_FIELD, "")) if isinstance(reply, Mapping) else repr(reply))
            answer = reply.get("answer")
            notifications = [str(line) for line in reply.get("notifications", ())]
            return (dict(answer) if isinstance(answer, Mapping) else None), notifications
        raise OwnerUnreachable(f"the owner of {self._database_path} lost the context twice", sent_possibly=False)

    def _forget(self, context_id: str) -> None:
        with self._lock:
            if self._context_id == context_id:
                self._context_id = None

    # ------------------------------------------------------------ the lease

    def _renew_loop(self) -> None:
        while not self._stop.wait(self._renew_seconds):
            context_id = self.context_id()
            if context_id is None:
                continue
            try:
                reply = self._transport.call(DOOR_CONTEXT_RENEW, {"context_id": context_id},
                                             DIRECT_CONTROL_TIMEOUT_SECONDS)
            except OwnerUnreachable as unreachable:
                logger.warning("the owner did not answer the lease renewal of %s: %s", context_id, unreachable)
                continue
            if isinstance(reply, Mapping) and reply.get(REFUSED_FIELD) == REASON_CONTEXT_UNKNOWN:
                logger.warning("the owner no longer knows context %s; the next message opens one", context_id)
                self._forget(context_id)

    def close(self) -> None:
        """Stop renewing and release the context (an owner that does not answer releases it at the lease's end)."""
        self._stop.set()
        context_id = self.context_id()
        if context_id is None:
            return
        try:
            self._transport.call(DOOR_CONTEXT_RELEASE, {"context_id": context_id}, DIRECT_CONTROL_TIMEOUT_SECONDS)
            logger.info("owner context released — %s", context_id)
        except (OwnerUnreachable, OwnerRefused) as failed:
            logger.warning("owner context %s not released (its lease ends it): %s", context_id, failed)
        self._forget(context_id)


def _outcome_unknown(message: Mapping[str, Any], why: str) -> Optional[Dict[str, Any]]:
    identity = message.get("id")
    if identity is None:
        return None
    return {"jsonrpc": "2.0", "id": identity,
            "error": {"code": OUTCOME_UNKNOWN_CODE,
                      "message": "the store's owner stopped answering after this call may have reached it; whether it "
                                 "ran is not known — read the store before calling it again",
                      "data": {"detail": why}}}


def _parsed(line: str) -> Tuple[Optional[Mapping[str, Any]], Optional[Dict[str, Any]]]:
    """The message of one line, or the JSON-RPC error to answer it with (the same answers the stdio server gives)."""
    try:
        message = json.loads(line)
    except ValueError as bad:
        logger.error("JSON could not be read — %s", bad)
        return None, {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": f"JSON parse error: {bad}"}}
    if not isinstance(message, Mapping):
        return None, {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "request has to be an object"}}
    return message, None


def _write(sink: TextIO, lines: List[str], answer: Optional[Mapping[str, Any]]) -> None:
    for line in lines:
        sink.write(line.rstrip("\n") + "\n")
    if answer is not None:
        sink.write(json.dumps(answer, ensure_ascii=False) + "\n")
    sink.flush()


def serve_through_owner(session: OwnerSession, source: TextIO, sink: TextIO) -> None:
    """Relay each stdio line to the owner and its answer back, until EOF; then release the context."""
    try:
        for line in source:
            if line.strip():
                _relay(session, line, sink)
    finally:
        session.close()


def _relay(session: OwnerSession, line: str, sink: TextIO) -> None:
    message, error = _parsed(line)
    if message is None:
        _write(sink, [], error)
        return
    answer, notifications = session.forward(message)
    _write(sink, notifications, answer)


def serve_until_store_then_owner(absent_server: Any, find_store: Callable[[], Optional[str]],
                                 session_for: Callable[[str], OwnerSession], source: TextIO, sink: TextIO) -> None:
    """Answer as *absent_server* until a direct store is found before a tool call, then through its owner.

    *find_store* answers the database path of the direct store found now, or ``None``. *absent_server* never opens a
    store (its pending store does not open); the switch tells the host its tool list changed before the call's answer.
    """
    absent_server.attach_sink(sink)
    session: Optional[OwnerSession] = None
    try:
        for line in source:
            if not line.strip():
                continue
            if session is not None:
                _relay(session, line, sink)
                continue
            message, error = _parsed(line)
            if message is None:
                _write(sink, [], error)
                continue
            if message.get("method") == "tools/call":
                database_path = find_store()
                if database_path is not None:
                    session = session_for(database_path)
                    session.open()
                    logger.info("the store %s is here now — this server answers through its owner", database_path)
                    answer, notifications = session.forward(message)
                    _write(sink, [list_changed_line(), *notifications], answer)
                    continue
            _write(sink, [], absent_server.handle(message))
    finally:
        if session is not None:
            session.close()


__all__ = [
    "DIRECT_CONTROL_TIMEOUT_SECONDS",
    "DIRECT_RPC_TIMEOUT_SECONDS",
    "OUTCOME_UNKNOWN_CODE",
    "OWNER_START_BACKOFF",
    "OwnerSession",
    "serve_through_owner",
    "serve_until_store_then_owner",
]
