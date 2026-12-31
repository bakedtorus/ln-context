"""direct_owner_service — the one process that owns a direct store and serves every session of it.

A direct store has one owner process (``store.lock``). Several sessions and worktrees still use one
store at once: each of their MCP servers is a client of this owner (:mod:`~lncontextservice.access.direct_owner_client`).
The owner takes the store lock, opens the store's :class:`~lncontextservice.surface.service_assembly.ServiceAssembly`
once, and serves six doors over :class:`~lncontextservice.access.local_owner_ipc.LocalOwnerServerTransport`:

* ``context_open`` — a client's connection becomes a conversation context: its own ledger, role slot, session binding
  and caller attribution over the shared assembly (what one stdio server holds for its process). The answer names the
  context and its lease.
* ``rpc`` — one JSON-RPC message of that context through its :class:`~lncontextservice.surface.mcp_server.McpServer`;
  the answer and the notifications the server sent meanwhile (a tool list change) come back together.
* ``context_renew`` / ``context_release`` — the lease is renewed by the client and released when it ends; a lease
  that lapses (a client that died) is released by the owner.
* ``status`` — the owner's pid and its contexts (a test's and an operator's look).
* ``store_label`` — the store's project name read, written when absent or renamed while sessions use the store
  (:mod:`~lncontextservice.surface.store_label_answers`). It needs no context. An owner from before this
  door has no such door, which its caller reads as «end the sessions first». It waits for a running call
  :data:`LABEL_LOCK_WAIT_SECONDS` at most and then refuses ``owner_busy`` having done nothing: its caller stops
  waiting too, and a request nobody waits for must not change the name later.

Calls are serialized, one at a time over the shared assembly (the contract of one stdio server); each context answers with its own ledger. When no context is open
and no call is in flight for :data:`DIRECT_OWNER_IDLE_SECONDS`, the owner refuses new contexts (``owner_closing``),
drains, stops the assembly, takes its socket away and lets the store lock go. An owner started while another holds
the store lock lost a start race: it logs that and ends with :data:`EXIT_ALREADY_OWNED` (0), touching nothing.

The service logic (:class:`DirectOwnerService`) knows the transport only by its protocol and the conversations only by
:class:`ConversationFactory`; the platform and the MCP wiring stand outside it.
"""

from __future__ import annotations

import argparse
import io
import logging
import signal
import sys
import threading
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Protocol, Sequence, Tuple

from lncontext.body.store_label import LabelRefused
from lncontextservice.access.local_owner_ipc import (
    Handler,
    LocalOwnerEndpoint,
    LocalOwnerServerTransport,
    default_server_transport,
    environment_pid,
    store_key_of,
)
from lncontextservice.surface.store_label_answers import (
    FIELD_LABEL_FAULT,
    StoreLabelRequestInvalid,
    StoreLabels,
    store_label_answer,
)

logger = logging.getLogger(__name__)

# How long an owner with no context and no call in flight stays before it ends.
DIRECT_OWNER_IDLE_SECONDS = 30.0
# A context's lease, and how often its client renews it — a client that died is released after the lease.
DIRECT_CONTEXT_LEASE_SECONDS = 120.0
DIRECT_CONTEXT_RENEW_SECONDS = 30.0
# How often the owner looks at its leases and its idleness.
WATCH_SLICE_SECONDS = 0.2
# How long ``store_label`` waits for the call that runs — well inside its caller's own wait
# (``direct_owner_client.DIRECT_CONTROL_TIMEOUT_SECONDS``), so the refusal reaches a caller that still listens.
LABEL_LOCK_WAIT_SECONDS = 2.0
# The exit code of an owner that found the store already owned: the race's loser has nothing to report.
EXIT_ALREADY_OWNED = 0

DOOR_CONTEXT_OPEN = "context_open"
DOOR_CONTEXT_RENEW = "context_renew"
DOOR_CONTEXT_RELEASE = "context_release"
DOOR_RPC = "rpc"
DOOR_STATUS = "status"
DOOR_STORE_LABEL = "store_label"
OWNER_DOORS = (DOOR_CONTEXT_OPEN, DOOR_CONTEXT_RENEW, DOOR_CONTEXT_RELEASE, DOOR_RPC, DOOR_STATUS, DOOR_STORE_LABEL)

REFUSED_FIELD = "refused"
DETAIL_FIELD = "detail"
REASON_CONTEXT_UNKNOWN = "context_unknown"
REASON_OWNER_CLOSING = "owner_closing"
REASON_OWNER_BUSY = "owner_busy"
REASON_INVALID_ARGUMENT = "invalid_argument"


@dataclass(frozen=True)
class ContextRequest:
    """What a client says about its connection: the place its session stands in."""

    cwd: str

    @classmethod
    def of(cls, payload: Mapping[str, Any]) -> "ContextRequest":
        cwd = payload.get("cwd")
        if not isinstance(cwd, str) or not cwd:
            raise ValueError("cwd has to be the client's working directory")
        return cls(cwd)

    def payload(self) -> Dict[str, Any]:
        return {"cwd": self.cwd}


class Conversation(Protocol):
    def handle(self, message: Mapping[str, Any]) -> Tuple[Optional[Dict[str, Any]], List[str]]:
        """The answer to one JSON-RPC message (``None`` for a notification) and the lines the server sent meanwhile."""
        ...

    def close(self) -> None: ...


class ConversationFactory(Protocol):
    def open(self, context_id: str, request: ContextRequest) -> Conversation: ...


@dataclass
class _Context:
    conversation: Conversation
    deadline: float
    calls: int = 0


class DirectOwnerService:
    """The owner's contexts, leases, serialized calls and idle end over one transport (module doc)."""

    def __init__(self, transport: LocalOwnerServerTransport, conversations: ConversationFactory, *,
                 idle_seconds: float = DIRECT_OWNER_IDLE_SECONDS,
                 lease_seconds: float = DIRECT_CONTEXT_LEASE_SECONDS,
                 renew_seconds: float = DIRECT_CONTEXT_RENEW_SECONDS,
                 clock: Callable[[], float] = time.monotonic, pid: Callable[[], int] = environment_pid,
                 labels: Optional[StoreLabels] = None,
                 label_wait_seconds: float = LABEL_LOCK_WAIT_SECONDS) -> None:
        """*labels* is the store's name behind the ``store_label`` door; without it that door is not mounted. That door
        waits *label_wait_seconds* for a running call."""
        if idle_seconds <= 0 or lease_seconds <= 0 or not 0 < renew_seconds < lease_seconds:
            raise ValueError(f"idle {idle_seconds}s, lease {lease_seconds}s and renew {renew_seconds}s have to be "
                             "positive with the renewal inside the lease")
        if label_wait_seconds <= 0:
            raise ValueError(f"the store_label door's wait has to be positive, not {label_wait_seconds}s")
        self._transport = transport
        self._conversations = conversations
        self._idle_seconds = idle_seconds
        self._lease_seconds = lease_seconds
        self._renew_seconds = renew_seconds
        self._clock = clock
        self._pid = pid
        self._labels = labels
        self._label_wait_seconds = label_wait_seconds
        self._state = threading.Lock()
        self._calls = threading.Lock()  # one call at a time over the shared assembly
        self._contexts: Dict[str, _Context] = {}
        self._in_flight = 0
        self._closing = False
        self._idle_since: Optional[float] = None
        self._stop = threading.Event()

    # ------------------------------------------------------------ the doors

    def handlers(self) -> Dict[str, Handler]:
        doors: Dict[str, Handler] = {
            DOOR_CONTEXT_OPEN: self._opened, DOOR_CONTEXT_RENEW: self._renewed,
            DOOR_CONTEXT_RELEASE: self._released, DOOR_RPC: self._answered, DOOR_STATUS: self._status}
        if self._labels is not None:
            doors[DOOR_STORE_LABEL] = self._labelled
        return doors

    def _opened(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        try:
            request = ContextRequest.of(payload)
        except ValueError as wrong:
            return _refusal(REASON_INVALID_ARGUMENT, str(wrong))
        with self._state:
            if self._closing:
                return _refusal(REASON_OWNER_CLOSING, "this owner is closing; start another and ask again")
            self._in_flight += 1
            self._idle_since = None
        try:
            context_id = uuid.uuid4().hex
            with self._calls:
                conversation = self._conversations.open(context_id, request)
            with self._state:
                # The owner may have begun closing while this context opened: a context registered now
                # would outlive the close, so it is closed here and the client asks the next owner.
                closing = self._closing
                if not closing:
                    self._contexts[context_id] = _Context(conversation, self._clock() + self._lease_seconds)
            if closing:
                self._close_context(context_id, _Context(conversation, 0.0), "opened while the owner closed")
                return _refusal(REASON_OWNER_CLOSING, "this owner closed while the context opened; start another and "
                                                      "ask again")
            logger.info("direct owner context opened — %s cwd=%s", context_id, request.cwd)
            return {"context_id": context_id, "lease_seconds": self._lease_seconds,
                    "renew_seconds": self._renew_seconds, "pid": self._pid()}
        finally:
            self._leave_call()

    def _answered(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        context_id = payload.get("context_id")
        message = payload.get("message")
        if not isinstance(context_id, str) or not isinstance(message, Mapping):
            return _refusal(REASON_INVALID_ARGUMENT, "rpc takes context_id and one JSON-RPC message object")
        with self._state:
            context = self._contexts.get(context_id)
            if context is None:
                return _refusal(REASON_CONTEXT_UNKNOWN, f"no context {context_id} here (released, lapsed or another owner)")
            context.calls += 1
            context.deadline = self._clock() + self._lease_seconds
            self._in_flight += 1
            self._idle_since = None
        try:
            with self._calls:
                answer, notifications = context.conversation.handle(message)
            return {"answer": answer, "notifications": notifications}
        finally:
            with self._state:
                context.calls -= 1
                context.deadline = self._clock() + self._lease_seconds
            self._leave_call()

    def _renewed(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        context_id = payload.get("context_id")
        with self._state:
            context = self._contexts.get(context_id) if isinstance(context_id, str) else None
            if context is None:
                return _refusal(REASON_CONTEXT_UNKNOWN, f"no context {context_id} here")
            context.deadline = self._clock() + self._lease_seconds
        return {"renewed": True, "lease_seconds": self._lease_seconds}

    def _released(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        context_id = payload.get("context_id")
        with self._state:
            context = self._contexts.pop(context_id, None) if isinstance(context_id, str) else None
        if context is None:
            return {"released": False}
        self._close_context(str(context_id), context, "released by its client")
        return {"released": True}

    def _status(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        with self._state:
            return {"pid": self._pid(), "contexts": len(self._contexts), "in_flight": self._in_flight,
                    "closing": self._closing}

    def _labelled(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        assert self._labels is not None  # the door is mounted only with it
        with self._state:
            if self._closing:
                return _refusal(REASON_OWNER_CLOSING, "this owner is closing; the store is free once it has gone")
            self._in_flight += 1
            self._idle_since = None
        try:
            if not self._calls.acquire(timeout=self._label_wait_seconds):
                logger.warning("direct owner store label refused — another call ran for %.1fs why=%s",
                               self._label_wait_seconds, REASON_OWNER_BUSY)
                return _refusal(REASON_OWNER_BUSY, "this owner is busy with another call; try again in a moment")
            try:
                answer = store_label_answer(self._labels, payload)
            finally:
                self._calls.release()
        except LabelRefused as broken:
            return {**_refusal(REASON_INVALID_ARGUMENT, str(broken)), FIELD_LABEL_FAULT: broken.reason_tag}
        except StoreLabelRequestInvalid as wrong:
            return _refusal(REASON_INVALID_ARGUMENT, str(wrong))
        finally:
            self._leave_call()
        logger.info("direct owner store label — %s", answer)
        return answer

    # ------------------------------------------------------------ the life

    def run(self) -> None:
        """Serve until idle (or :meth:`stop`), then close: drain, close the contexts. The caller owns the store."""
        self._transport.mount(self.handlers())
        with self._state:
            self._idle_since = self._clock()
        logger.info("direct owner serving — idle end after %.1fs, lease %.1fs", self._idle_seconds, self._lease_seconds)
        try:
            while not self._stop.wait(WATCH_SLICE_SECONDS):
                self._reap()
                if self._idle_ended():
                    logger.info("direct owner idle for %.1fs with no context — closing", self._idle_seconds)
                    break
        finally:
            self._close()

    def stop(self) -> None:
        self._stop.set()

    def watch_once(self) -> bool:
        """One look at the leases and the idleness; true when the owner should close (the tests' step)."""
        self._reap()
        return self._idle_ended()

    def _reap(self) -> None:
        now = self._clock()
        with self._state:
            lapsed = [(key, context) for key, context in self._contexts.items()
                      if context.deadline <= now and context.calls == 0]
            for key, _ in lapsed:
                del self._contexts[key]
        for key, context in lapsed:
            self._close_context(key, context, "its lease lapsed")

    def _idle_ended(self) -> bool:
        with self._state:
            if self._contexts or self._in_flight:
                self._idle_since = None
                return False
            if self._idle_since is None:
                self._idle_since = self._clock()
                return False
            if self._clock() - self._idle_since < self._idle_seconds:
                return False
            # Decide under the same lock a new context would take: from here every open is refused.
            self._closing = True
            return True

    def _close(self) -> None:
        with self._state:
            self._closing = True
            left = self._take_contexts()
        self._transport.drain_and_close()
        # The drain ended every call in flight; a context one of them registered is taken now too.
        with self._state:
            left += self._take_contexts()
        for key, context in left:
            self._close_context(key, context, "the owner closed")
        logger.info("direct owner closed — %d contexts closed at the end", len(left))

    def _take_contexts(self) -> List[Tuple[str, _Context]]:
        """Every context, removed from the table (the caller holds the state lock)."""
        taken = list(self._contexts.items())
        self._contexts.clear()
        return taken

    def _close_context(self, context_id: str, context: _Context, why: str) -> None:
        try:
            with self._calls:
                context.conversation.close()
        except Exception:  # noqa: BLE001 — one context's close does not keep the others open
            logger.exception("direct owner context %s did not close cleanly (%s)", context_id, why)
            return
        logger.info("direct owner context closed — %s (%s)", context_id, why)

    def _leave_call(self) -> None:
        with self._state:
            self._in_flight -= 1


def _refusal(reason: str, detail: str) -> Dict[str, Any]:
    logger.warning("direct owner refused — %s: %s", reason, detail)
    return {REFUSED_FIELD: reason, DETAIL_FIELD: detail}


# ---------------------------------------------------------------- the MCP conversations over one assembly


class _LineSink(io.StringIO):
    """Where a context's McpServer writes its notifications between two calls; taken with each answer."""

    def take(self) -> List[str]:
        lines = [line for line in self.getvalue().splitlines() if line.strip()]
        self.seek(0)
        self.truncate(0)
        return lines


class McpConversation:
    """One context's :class:`~lncontextservice.surface.mcp_server.McpServer` over the shared assembly."""

    def __init__(self, server: Any, sink: _LineSink, close: Callable[[], None]) -> None:
        self._server = server
        self._sink = sink
        self._close = close

    def handle(self, message: Mapping[str, Any]) -> Tuple[Optional[Dict[str, Any]], List[str]]:
        answer = self._server.handle(message)
        return answer, self._sink.take()

    def close(self) -> None:
        self._close()


class AssemblyConversations:
    """Builds each context's server the way one stdio server builds its own (``mcp_server.main``)."""

    def __init__(self, assembly: Any, fault_log: Any, manual_transport: str, home: Path) -> None:
        self._assembly = assembly
        self._fault_log = fault_log
        self._manual_transport = manual_transport
        self._home = home

    def open(self, context_id: str, request: ContextRequest) -> Conversation:
        from lncontextservice.surface.mcp_server import (
            build_conversation_server,
            direct_attribution,
            hook_wiring_check_here,
            release_context,
        )

        place = Path(request.cwd)
        attribution = direct_attribution(self._assembly, context_id)
        sink = _LineSink()
        server = build_conversation_server(self._assembly, context_id, self._fault_log, self._manual_transport,
                                           attribution=attribution, hook_check=hook_wiring_check_here(place, self._home))
        server.attach_sink(sink)

        def close() -> None:
            release_context(self._assembly, context_id)

        return McpConversation(server, sink, close)


# ---------------------------------------------------------------- the entry


def _arguments(argv: Sequence[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m lncontextservice.access.direct_owner_service",
                                     description="Own one direct ln-context store and serve its sessions.")
    parser.add_argument("--database", required=True, help="the store file")
    parser.add_argument("--socket", required=True, help="the owner's address (its local socket path)")
    parser.add_argument("--idle-seconds", type=float, default=DIRECT_OWNER_IDLE_SECONDS)
    parser.add_argument("--log-level", default="INFO")
    return parser.parse_args(list(argv))


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Own the store and serve it; :data:`EXIT_ALREADY_OWNED` when another owner has it (module doc)."""
    from lncontext.store.store_discovery import ORIGIN_HERE, StoreResolution
    from lncontext.store.store_ownership import StoreAlreadyOwnedError, acquire_store
    from lncontextservice.confrontation_policy import global_policy_path as global_confrontation_policy_path
    from lncontextservice.designer_asking_policy import global_policy_path
    from lncontextservice.search_settings import (
        embed_connection_reader,
        managed_ollama_directory_if_set,
        required_embed_connection,
        reranker_following,
    )
    from lncontextservice.surface.server_environment import (
        manual_transport_from_environment,
        process_environment,
        profile_home_from_environment,
        settings_from_environment,
    )
    from lncontextservice.surface.store_opening import open_store
    from lnportableio.file_lock import reconfigure_stdio_utf8

    arguments = _arguments(sys.argv[1:] if argv is None else argv)
    reconfigure_stdio_utf8()
    logging.basicConfig(stream=sys.stderr, level=arguments.log_level.upper(),
                        format="%(asctime)s %(levelname)s %(name)s — %(message)s")
    database = Path(arguments.database)
    endpoint = LocalOwnerEndpoint(database.parent.resolve(), store_key_of(database.parent), Path(arguments.socket))
    try:
        hold = acquire_store(str(database))
    except StoreAlreadyOwnedError as owned:
        logger.info("direct owner not started — another owner has the store (a start race lost): %s", owned)
        return EXIT_ALREADY_OWNED
    try:
        # The owner reads what a stdio server reads, from the environment its starter gave it (mcp_server.main).
        profile_home = profile_home_from_environment()
        environ = process_environment()
        required_embed_connection(profile_home, environ)
        resolution = StoreResolution.discovered(database.parent, ORIGIN_HERE, str(database.parent))
        opened = open_store(
            resolution, settings_from_environment(), embed_connection_reader(profile_home, environ),
            managed_ollama_directory_if_set(profile_home), global_policy_path(profile_home),
            global_confrontation_policy=global_confrontation_policy_path(profile_home),
            reranker=reranker_following(profile_home, environ),
        )
        try:
            service = DirectOwnerService(
                default_server_transport(endpoint),
                AssemblyConversations(opened.assembly, opened.fault_log, manual_transport_from_environment(),
                                      Path.home()),
                idle_seconds=arguments.idle_seconds, labels=opened.assembly)
            # A termination request closes the owner as its idle end does: drain, close the contexts, let the store go.
            signal.signal(signal.SIGTERM, lambda number, frame: service.stop())
            service.run()
        finally:
            opened.assembly.stop()
    finally:
        hold.release()
    logger.info("direct owner ended — store %s", database)
    return 0


__all__ = [
    "AssemblyConversations",
    "ContextRequest",
    "Conversation",
    "ConversationFactory",
    "DIRECT_CONTEXT_LEASE_SECONDS",
    "DIRECT_CONTEXT_RENEW_SECONDS",
    "DIRECT_OWNER_IDLE_SECONDS",
    "DOOR_CONTEXT_OPEN",
    "DOOR_CONTEXT_RELEASE",
    "DOOR_CONTEXT_RENEW",
    "DOOR_RPC",
    "DOOR_STATUS",
    "DOOR_STORE_LABEL",
    "DirectOwnerService",
    "EXIT_ALREADY_OWNED",
    "McpConversation",
    "OWNER_DOORS",
    "REASON_CONTEXT_UNKNOWN",
    "REASON_OWNER_CLOSING",
    "main",
]


if __name__ == "__main__":
    raise SystemExit(main())
