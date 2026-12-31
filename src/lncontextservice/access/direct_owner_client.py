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

One server that every conversation of a host shares, started where no store is, is served by
:func:`serve_dynamic_direct_owners`: each tool call that names its conversation goes to the store of that conversation,
through an :class:`OwnerSession` of its own, and the rest is answered as above. Two conversations never share a
context, even on one store, so neither meets the other's ledger, roles or session binding. Their calls run side by
side in this server; one store's owner still runs one call at a time.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from collections import OrderedDict, deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any, Callable, Deque, Dict, List, Mapping, NamedTuple, Optional, TextIO, Tuple, Union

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
# JSON-RPC: one conversation's store could not be reached or settled; the other conversations go on.
CONVERSATION_UNSERVED_CODE = -32002
# The most conversations of one shared server that keep a context open at their owners.
MAX_DYNAMIC_SESSIONS = 64
# The most conversations of one shared server whose calls run at the same time; the others wait for a free worker.
MAX_DYNAMIC_WORKERS = 32
# How long tools/list may take in all — its conversation's running call and the owner's answer — before the default
# list answers. An owner runs one call at a time, so another conversation's long call on that store holds it too.
TOOL_LIST_TIMEOUT_SECONDS = 5.0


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

    def forward(self, message: Mapping[str, Any], *,
                timeout_seconds: Optional[float] = None) -> Tuple[Optional[Dict[str, Any]], List[str]]:
        """The owner's answer to one message (``None`` for a notification) and the notification lines it sent.

        With *timeout_seconds* the owner is asked for that long at most, and only in the context that is open: opening
        one can take far longer, so a lost context raises :class:`OwnerUnreachable` and is left to the next message.
        """
        rpc_timeout = self._rpc_timeout if timeout_seconds is None else timeout_seconds
        for attempt in (1, 2):
            context_id = self.context_id()
            if context_id is None:
                if timeout_seconds is not None:
                    raise OwnerUnreachable(f"no context is open at the owner of {self._database_path}, and a call "
                                           "with its own time limit opens none", sent_possibly=False)
                context_id = self.open()
            try:
                reply = self._transport.call(DOOR_RPC, {"context_id": context_id, "message": dict(message)},
                                             rpc_timeout)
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


@dataclass(frozen=True)
class DynamicRoute:
    """Where one tool call goes: the store of the conversation that made it, seen from *workspace_cwd*."""

    conversation_id: str
    database_path: str
    workspace_cwd: str


# A route, a ready JSON-RPC answer (a refusal), or ``None`` for a call that names no conversation known here.
CallResolution = Union[DynamicRoute, Dict[str, Any], None]
SessionOpener = Callable[[str, Optional[str]], OwnerSession]


ConversationKey = Tuple[str, str]


class _Job(NamedTuple):
    """One tool call on its way to its conversation's session, and the sessions its arrival pushed out."""

    route: DynamicRoute
    message: Mapping[str, Any]
    initialize: Optional[Mapping[str, Any]]
    evicted: "List[_Conversation]"


class _Conversation:
    """One conversation on one store: its session, the lock its calls take in turn, and the calls that wait.

    ``in_flight`` counts the calls that came and did not finish; the table's lock guards it. One worker at a time
    serves the waiting calls, in the order they came, so a busy conversation takes one worker and not all of them.
    """

    def __init__(self, key: ConversationKey) -> None:
        self.key = key
        self.lock = threading.Lock()
        self.session: Optional[OwnerSession] = None
        self.in_flight = 0
        self._queue_lock = threading.Lock()
        self._waiting: Deque[_Job] = deque()
        self._served = False

    def enqueue(self, job: _Job) -> bool:
        """Add *job*; true when no worker serves this conversation yet, so the caller has to start one."""
        with self._queue_lock:
            self._waiting.append(job)
            start, self._served = not self._served, True
            return start

    def next_job(self) -> Optional[_Job]:
        """The next call, or ``None`` — then this conversation has no worker any more."""
        with self._queue_lock:
            if self._waiting:
                return self._waiting.popleft()
            self._served = False
            return None


class _ConversationSessions:
    """The conversations of a shared server and their open owner sessions, least recently used first.

    The key is the conversation and the store: two conversations on one store have two contexts, and one conversation
    whose store changed has another context there. The table's lock is held for the bookkeeping only, never while an
    owner is asked; a conversation's own lock is held then. A conversation with a call in flight is never pushed out,
    so the table can stand above its bound until such calls finish.
    """

    def __init__(self, session_for: SessionOpener, max_sessions: int) -> None:
        if max_sessions < 1:
            raise ValueError(f"max_sessions has to be at least 1, not {max_sessions}")
        self._session_for = session_for
        self._max = max_sessions
        self._lock = threading.Lock()
        self._table: "OrderedDict[ConversationKey, _Conversation]" = OrderedDict()

    def take(self, route: DynamicRoute) -> Tuple[_Conversation, List[_Conversation]]:
        """The route's conversation with one more call in flight, and those pushed out (the caller closes them)."""
        key = (route.conversation_id, route.database_path)
        with self._lock:
            conversation = self._table.setdefault(key, _Conversation(key))
            self._table.move_to_end(key)
            conversation.in_flight += 1
            return conversation, self._pushed_out()

    def take_open(self, key: ConversationKey) -> Optional[_Conversation]:
        """The conversation at *key* with one more call in flight, when it has an open session."""
        with self._lock:
            conversation = self._table.get(key)
            if conversation is None or conversation.session is None:
                return None
            conversation.in_flight += 1
            return conversation

    def release(self, conversation: _Conversation) -> List[_Conversation]:
        """One call of *conversation* finished; those pushed out now (the caller closes them)."""
        with self._lock:
            conversation.in_flight -= 1
            if conversation.in_flight == 0 and conversation.session is None:
                self._table.pop(conversation.key, None)
            return self._pushed_out()

    def _pushed_out(self) -> List[_Conversation]:
        """Take the idle conversations past the bound out of the table, the oldest first (the caller holds the lock)."""
        excess = len(self._table) - self._max
        idle = [one for one in self._table.values() if one.in_flight == 0][:max(excess, 0)]
        for one in idle:
            del self._table[one.key]
            logger.info("conversation %s on %s is released — more than %d are open", *one.key, self._max)
        return idle

    def forward(self, conversation: _Conversation, job: _Job) -> Tuple[Optional[Dict[str, Any]], List[str]]:
        """The owner's answer to the job; a new session is opened and told the host's ``initialize`` first.

        After a failure the session is closed and forgotten, and the conversation's next call opens another.
        """
        with conversation.lock:
            session = conversation.session
            try:
                if session is None:
                    session = self._session_for(job.route.database_path, job.route.workspace_cwd)
                    session.open()
                    if job.initialize is not None:
                        session.forward(job.initialize)  # the host has its answer already, from the absent server
                    conversation.session = session
                    logger.info("conversation %s is served by the owner of %s", *conversation.key)
                return session.forward(job.message)
            except BaseException:
                conversation.session = None
                if session is not None:
                    _close_quietly(session, conversation.key)
                raise

    def close(self) -> None:
        """Close every session. No call may be in flight any more."""
        with self._lock:
            left = list(self._table.values())
            self._table.clear()
        _close_all(left)


def _close_all(conversations: List[_Conversation]) -> None:
    for one in conversations:
        if one.session is not None:
            _close_quietly(one.session, one.key)


def _close_quietly(session: OwnerSession, key: Tuple[str, str]) -> None:
    """Close one session; a failure is logged so that the others are still closed."""
    try:
        session.close()
    except Exception:  # noqa: BLE001 — the lease ends what could not be released
        logger.exception("the owner session of conversation %s on %s did not close cleanly", *key)


def _unserved(message: Mapping[str, Any], why: BaseException) -> Optional[Dict[str, Any]]:
    identity = message.get("id")
    if identity is None:
        return None
    return {"jsonrpc": "2.0", "id": identity,
            "error": {"code": CONVERSATION_UNSERVED_CODE,
                      "message": "the ln-context store of this conversation could not serve the call; other "
                                 "conversations are not affected. See detail; before repeating a write, read the store "
                                 "to see whether it ran",
                      "data": {"detail": f"{type(why).__name__}: {why}"}}}


class _SerializedOutput:
    """The host's one output, written by several threads: a message and what goes before it are never torn apart.

    The first write that fails is kept in ``failure``: the host is gone, so nothing more is written or run for it.
    """

    def __init__(self, sink: TextIO) -> None:
        self._sink = sink
        self.lock = threading.RLock()
        self.failure: Optional[Exception] = None

    def send(self, lines: List[str], answer: Optional[Mapping[str, Any]]) -> None:
        with self.lock:
            if self.failure is not None:
                raise self.failure
            try:
                _write(self._sink, lines, answer)
            except Exception as failed:
                self.failure = failed
                raise

    # What the absent server is given as its sink: it writes whole lines.
    def write(self, text: str) -> int:
        self.send([text], None)
        return len(text)

    def flush(self) -> None:
        """Every :meth:`send` flushes."""


class _DynamicRouter:
    """The calls of a shared server's conversations, each conversation served by a worker of its own (see
    :func:`serve_dynamic_direct_owners`)."""

    def __init__(self, absent_server: Any, conversations: _ConversationSessions, output: _SerializedOutput,
                 executor: ThreadPoolExecutor, list_timeout_seconds: float) -> None:
        self._absent = absent_server
        self._list_timeout = list_timeout_seconds
        self._conversations = conversations
        self._output = output
        self._executor = executor
        # The store the host was last told its tool list belongs to, and the conversation that lists its tools. Both
        # change only under the output's lock, so they follow the order the host reads.
        self._announced_store: Optional[str] = None
        self._listing_key: Optional[ConversationKey] = None

    def dispatch(self, route: DynamicRoute, message: Mapping[str, Any],
                 initialize: Optional[Mapping[str, Any]]) -> None:
        """Hand one tool call to its conversation and return at once."""
        conversation, evicted = self._conversations.take(route)
        if conversation.enqueue(_Job(route, message, initialize, evicted)):
            self._executor.submit(self._serve_waiting, conversation)

    def announce(self, database_path: str, answer: Optional[Mapping[str, Any]], notifications: List[str],
                 key: Optional[ConversationKey] = None) -> None:
        """Write an answer from *database_path*, after a tool list change when the host last heard of another store."""
        with self._output.lock:
            if self._announced_store != database_path:
                notifications = [list_changed_line(), *notifications]
            self._announced_store, self._listing_key = database_path, key
            self._output.send(notifications, answer)

    def list_tools(self, message: Mapping[str, Any]) -> None:
        """Answer ``tools/list`` in the words of the store last announced, or as the absent server when none can."""
        with self._output.lock:
            key = self._listing_key
        if key is None:
            self._output.send([], self._absent.handle(message))
            return
        conversation = self._conversations.take_open(key)
        if conversation is None:
            self._list_as_absent(message, key, "its session is closed")
            return
        self._executor.submit(self._list_from, conversation, message)

    def _serve_waiting(self, conversation: _Conversation) -> None:
        while (job := conversation.next_job()) is not None:
            try:
                self._serve(conversation, job)
            except Exception:  # noqa: BLE001 — a worker's end would leave the waiting calls unserved
                logger.exception("the answer to a call of conversation %s was not delivered", conversation.key[0])

    def _serve(self, conversation: _Conversation, job: _Job) -> None:
        evicted = list(job.evicted)
        failure: Optional[Exception] = None
        answer: Optional[Dict[str, Any]] = None
        notifications: List[str] = []
        try:
            try:
                if self._output.failure is not None:
                    logger.warning("a call of conversation %s is not run — its answer could not be written",
                                   conversation.key[0])
                    return
                answer, notifications = self._conversations.forward(conversation, job)
            except Exception as failed:  # noqa: BLE001 — one conversation's fault does not end the others
                logger.exception("conversation %s could not be served by the owner of %s", *conversation.key)
                failure = failed
            finally:
                evicted += self._conversations.release(conversation)
            if failure is not None:
                self._output.send([], _unserved(job.message, failure))
            else:
                self.announce(job.route.database_path, answer, notifications, conversation.key)
        finally:
            _close_all(evicted)

    def _list_from(self, conversation: _Conversation, message: Mapping[str, Any]) -> None:
        """Ask the conversation's session for the list; its lock and the owner's answer share one deadline."""
        deadline = time.monotonic() + self._list_timeout
        evicted: List[_Conversation] = []
        try:
            why = ""
            answer: Optional[Dict[str, Any]] = None
            notifications: List[str] = []
            try:
                if not conversation.lock.acquire(timeout=max(self._list_timeout, 0.0)):
                    why = f"it was busy for {self._list_timeout:g}s"
                else:
                    try:
                        remaining = deadline - time.monotonic()
                        if conversation.session is None:
                            why = "its session is closed"
                        elif remaining <= 0:
                            why = f"it was busy for {self._list_timeout:g}s"
                        else:
                            answer, notifications = conversation.session.forward(message, timeout_seconds=remaining)
                    finally:
                        conversation.lock.release()
            except Exception as failed:  # noqa: BLE001 — the list has another answer
                why = f"{type(failed).__name__}: {failed}"
            finally:
                evicted = self._conversations.release(conversation)
            if not why and message.get("id") is not None and (answer is None or "result" not in answer):
                why = f"it answered {answer!r}"
            if why:
                self._list_as_absent(message, conversation.key, why)
            else:
                self._output.send(notifications, answer)
        except Exception:  # noqa: BLE001 — a worker's exception is seen by nobody
            logger.exception("the answer to tools/list was not delivered")
        finally:
            _close_all(evicted)

    def _list_as_absent(self, message: Mapping[str, Any], key: ConversationKey, why: str) -> None:
        """The default list. The announcement is taken back, so the store's next answer announces its list again."""
        logger.warning("tools/list is answered in the default words — conversation %s on %s could not list: %s",
                       *key, why)
        answer = self._absent.handle(message)
        with self._output.lock:
            if self._listing_key == key:
                self._announced_store = self._listing_key = None
            self._output.send([], answer)


def serve_dynamic_direct_owners(absent_server: Any, find_store: Callable[[], Optional[str]],
                                resolve_call: Callable[[Mapping[str, Any]], CallResolution],
                                session_for: SessionOpener, source: TextIO, sink: TextIO, *,
                                max_sessions: int = MAX_DYNAMIC_SESSIONS,
                                max_workers: int = MAX_DYNAMIC_WORKERS,
                                list_timeout_seconds: float = TOOL_LIST_TIMEOUT_SECONDS) -> None:
    """Serve the conversations of one shared server, each through its own session at its own store's owner.

    *resolve_call* judges each tool call: a :class:`DynamicRoute` goes to that conversation's session, a ready answer
    is written as it is, and ``None`` leaves the call to the way of :func:`serve_until_store_then_owner` — the store
    *find_store* finds where this process stands, then its owner for good, else *absent_server*. A conversation's
    session never becomes that standing one. ``initialize`` is answered by *absent_server* and told once to each new
    conversation session, whose answer is not written. *session_for* takes the database path and the folder the
    conversation works in (``None``: where this process stands); worker threads call it.

    The calls of different conversations run side by side on at most *max_workers* threads, so one that waits, or
    whose owner is slow to come up, holds up no other; the calls of one conversation run in the order they came. This
    thread only reads, judges and answers what names no conversation. ``tools/list`` is answered by the session last
    announced to the host, or by *absent_server* when that takes longer than *list_timeout_seconds* or fails. A store that cannot be served answers its own call with an error.

    At the end of input every call taken is finished first, and then every session is closed.
    """
    conversations = _ConversationSessions(session_for, max_sessions)
    output = _SerializedOutput(sink)
    absent_server.attach_sink(output)
    initialize: Optional[Mapping[str, Any]] = None
    cwd_session: Optional[OwnerSession] = None
    executor = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="agy-conversation")
    router = _DynamicRouter(absent_server, conversations, output, executor, list_timeout_seconds)
    try:
        for line in source:
            if output.failure is not None:
                break
            if not line.strip():
                continue
            message, error = _parsed(line)
            if message is None:
                output.send([], error)
                continue
            method = message.get("method")
            if method == "initialize" and initialize is None:
                initialize = message
            if method == "tools/call":
                try:
                    resolved = resolve_call(message)
                except Exception as failed:  # noqa: BLE001 — one conversation's fault does not end the others
                    logger.exception("the store of a conversation could not be settled")
                    output.send([], _unserved(message, failed))
                    continue
                if isinstance(resolved, DynamicRoute):
                    router.dispatch(resolved, message, initialize)
                    continue
                if resolved is not None:
                    output.send([], resolved if message.get("id") is not None else None)
                    continue
                if cwd_session is None:
                    database_path = find_store()
                    if database_path is not None:
                        cwd_session = session_for(database_path, None)
                        cwd_session.open()
                        logger.info("the store %s is here now — calls that name no conversation go through its owner",
                                    database_path)
                        answer, notifications = cwd_session.forward(message)
                        router.announce(database_path, answer, notifications)
                        continue
            if cwd_session is not None:
                answer, notifications = cwd_session.forward(message)
                output.send(notifications, answer)
            elif method == "tools/list":
                router.list_tools(message)
            else:
                output.send([], absent_server.handle(message))
    finally:
        try:
            executor.shutdown(wait=True)
        finally:
            try:
                conversations.close()
            finally:
                if cwd_session is not None:
                    cwd_session.close()
    if output.failure is not None:
        raise output.failure


__all__ = [
    "CONVERSATION_UNSERVED_CODE",
    "CallResolution",
    "DIRECT_CONTROL_TIMEOUT_SECONDS",
    "DIRECT_RPC_TIMEOUT_SECONDS",
    "DynamicRoute",
    "MAX_DYNAMIC_SESSIONS",
    "MAX_DYNAMIC_WORKERS",
    "TOOL_LIST_TIMEOUT_SECONDS",
    "OUTCOME_UNKNOWN_CODE",
    "OWNER_START_BACKOFF",
    "OwnerSession",
    "serve_dynamic_direct_owners",
    "serve_through_owner",
    "serve_until_store_then_owner",
]
