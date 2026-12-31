"""The direct owner and its client over the OS boundary's protocols alone — no socket, no process.

The owner service (:class:`~lncontextservice.access.direct_owner_service.DirectOwnerService`) and the client session
(:class:`~lncontextservice.access.direct_owner_client.OwnerSession`) see the transport only through
:mod:`~lncontextservice.access.local_owner_ipc`'s protocols, so doubles stand in for every one of them here:

* the owner opens, answers, renews and releases contexts, refuses an unknown one, serializes calls over its one store,
  releases a lapsed lease, and once idle refuses new contexts (``owner_closing``) and closes;
* the client launches an owner when none answers and asks again on bounded waits, launches again past a closing owner,
  gives up loudly at the deadline, reopens a context the owner no longer knows and sends that message once more, never
  resends a message that may have reached an owner, and lets a refusal of the socket's privacy through at once with no
  launch;
* the endpoint keeps the socket path short and refuses a runtime home too long for the platform's socket;
* the socket adapter refuses a socket that is not this account's alone with ``LocalSocketNotPrivate`` itself.
"""

from __future__ import annotations

import os
import socket
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Tuple

import pytest

from lncontextservice.access.direct_owner_client import (
    DIRECT_RPC_TIMEOUT_SECONDS,
    OUTCOME_UNKNOWN_CODE,
    OwnerSession,
)
from lncontextservice.access.direct_owner_service import (
    DOOR_CONTEXT_OPEN,
    DOOR_CONTEXT_RELEASE,
    DOOR_CONTEXT_RENEW,
    DOOR_RPC,
    DOOR_STATUS,
    REASON_CONTEXT_UNKNOWN,
    REASON_OWNER_CLOSING,
    ContextRequest,
    DirectOwnerService,
)
from lncontextservice.access.local_owner_ipc import (
    LocalOwnerEndpoint,
    OwnerUnreachable,
    SocketClientTransport,
    endpoint_for,
    store_key_of,
)
from lnmpmc.backoff import BackoffBounds
from short_temp_parent import short_temp_parent
from lnservicepattern.local_socket_access import SUN_PATH_BYTES, LocalSocketNotPrivate

REQUEST = ContextRequest("/work/project")


# ---------------------------------------------------------------- the owner's doubles


class _Clock:
    def __init__(self) -> None:
        self.now = 100.0

    def __call__(self) -> float:
        return self.now


class _ServerTransport:
    def __init__(self) -> None:
        self.handlers: Dict[str, Any] = {}
        self.closed = False

    def mount(self, handlers: Mapping[str, Any]) -> None:
        self.handlers = dict(handlers)

    def drain_and_close(self) -> None:
        self.closed = True


class _Conversation:
    def __init__(self, gate: Optional[threading.Event] = None) -> None:
        self.handled: List[Mapping[str, Any]] = []
        self.closed = False
        self._gate = gate
        self.active = 0
        self.most_active = 0

    def handle(self, message: Mapping[str, Any]) -> Tuple[Optional[Dict[str, Any]], List[str]]:
        self.active += 1
        self.most_active = max(self.most_active, self.active)
        try:
            if self._gate is not None:
                self._gate.wait(5)
            self.handled.append(message)
            return {"jsonrpc": "2.0", "id": message.get("id"), "result": {"echo": message.get("method")}}, ["note"]
        finally:
            self.active -= 1

    def close(self) -> None:
        self.closed = True


class _Conversations:
    def __init__(self, gate: Optional[threading.Event] = None) -> None:
        self.opened: Dict[str, _Conversation] = {}
        self.requests: List[ContextRequest] = []
        self._gate = gate
        self.shared = _Conversation(gate)  # one conversation object measures serialization across contexts

    def open(self, context_id: str, request: ContextRequest) -> _Conversation:
        self.requests.append(request)
        self.opened[context_id] = self.shared if self._gate is not None else _Conversation()
        return self.opened[context_id]


def _owner(**kwargs: Any) -> Tuple[DirectOwnerService, _ServerTransport, _Conversations, _Clock]:
    transport, conversations, clock = _ServerTransport(), _Conversations(kwargs.pop("gate", None)), _Clock()
    owner = DirectOwnerService(transport, conversations, idle_seconds=kwargs.pop("idle_seconds", 5.0),
                               lease_seconds=10.0, renew_seconds=3.0, clock=clock, pid=lambda: 4242)
    transport.mount(owner.handlers())
    return owner, transport, conversations, clock


def test_the_owner_opens_answers_renews_and_releases_a_context() -> None:
    owner, transport, conversations, _ = _owner()
    opened = transport.handlers[DOOR_CONTEXT_OPEN](REQUEST.payload())
    context = opened["context_id"]
    assert (opened["lease_seconds"], opened["renew_seconds"], opened["pid"]) == (10.0, 3.0, 4242)
    assert conversations.requests == [REQUEST]
    answered = transport.handlers[DOOR_RPC]({"context_id": context, "message": {"id": 7, "method": "tools/list"}})
    assert answered == {"answer": {"jsonrpc": "2.0", "id": 7, "result": {"echo": "tools/list"}}, "notifications": ["note"]}
    assert transport.handlers[DOOR_CONTEXT_RENEW]({"context_id": context})["renewed"] is True
    assert transport.handlers[DOOR_STATUS]({}) == {"pid": 4242, "contexts": 1, "in_flight": 0, "closing": False}
    assert transport.handlers[DOOR_CONTEXT_RELEASE]({"context_id": context}) == {"released": True}
    assert conversations.opened[context].closed is True
    assert transport.handlers[DOOR_CONTEXT_RELEASE]({"context_id": context}) == {"released": False}


def test_the_owner_refuses_an_unknown_context_and_a_malformed_request() -> None:
    owner, transport, _, _ = _owner()
    assert transport.handlers[DOOR_RPC]({"context_id": "gone", "message": {"id": 1}})["refused"] == REASON_CONTEXT_UNKNOWN
    assert transport.handlers[DOOR_CONTEXT_RENEW]({"context_id": "gone"})["refused"] == REASON_CONTEXT_UNKNOWN
    assert transport.handlers[DOOR_CONTEXT_OPEN]({"cwd": ""})["refused"] == "invalid_argument"
    assert transport.handlers[DOOR_RPC]({"context_id": 3})["refused"] == "invalid_argument"


def test_the_owner_serializes_calls_from_many_contexts() -> None:
    gate = threading.Event()
    owner, transport, conversations, _ = _owner(gate=gate)
    contexts = [transport.handlers[DOOR_CONTEXT_OPEN](REQUEST.payload())["context_id"] for _ in range(3)]
    threads = [threading.Thread(target=transport.handlers[DOOR_RPC], args=({"context_id": one, "message": {"id": 1}},))
               for one in contexts]
    for thread in threads:
        thread.start()
    time.sleep(0.2)
    assert transport.handlers[DOOR_STATUS]({})["in_flight"] == 3
    gate.set()
    for thread in threads:
        thread.join(5)
    assert conversations.shared.most_active == 1 and len(conversations.shared.handled) == 3


def test_a_lapsed_lease_is_released_by_the_owner() -> None:
    owner, transport, conversations, clock = _owner(idle_seconds=50.0)
    context = transport.handlers[DOOR_CONTEXT_OPEN](REQUEST.payload())["context_id"]
    clock.now += 9.0
    assert owner.watch_once() is False and conversations.opened[context].closed is False
    clock.now += 2.0
    owner.watch_once()
    assert conversations.opened[context].closed is True
    assert transport.handlers[DOOR_RPC]({"context_id": context, "message": {"id": 1}})["refused"] == REASON_CONTEXT_UNKNOWN


def test_an_idle_owner_refuses_new_contexts_and_closes() -> None:
    owner, transport, conversations, clock = _owner(idle_seconds=5.0)
    context = transport.handlers[DOOR_CONTEXT_OPEN](REQUEST.payload())["context_id"]
    clock.now += 100.0
    assert owner.watch_once() is False, "an open context keeps the owner (its lease is renewed by its client)"
    transport.handlers[DOOR_CONTEXT_RENEW]({"context_id": context})
    transport.handlers[DOOR_CONTEXT_RELEASE]({"context_id": context})
    assert owner.watch_once() is False  # the idle time starts now
    clock.now += 4.9
    assert owner.watch_once() is False
    clock.now += 0.2
    assert owner.watch_once() is True
    assert transport.handlers[DOOR_CONTEXT_OPEN](REQUEST.payload())["refused"] == REASON_OWNER_CLOSING


def test_run_mounts_closes_and_closes_the_contexts_left() -> None:
    transport, conversations = _ServerTransport(), _Conversations()
    owner = DirectOwnerService(transport, conversations, idle_seconds=0.3, lease_seconds=10.0, renew_seconds=3.0)
    runner = threading.Thread(target=owner.run)
    runner.start()
    deadline = time.monotonic() + 5
    while not transport.handlers and time.monotonic() < deadline:
        time.sleep(0.01)
    context = transport.handlers[DOOR_CONTEXT_OPEN](REQUEST.payload())["context_id"]
    owner.stop()
    runner.join(5)
    assert not runner.is_alive() and transport.closed is True
    assert conversations.opened[context].closed is True


# ---------------------------------------------------------------- the client's doubles


class _ClientTransport:
    """Answers each door from a script: an exception to raise or a reply to return, in order."""

    def __init__(self, script: Dict[str, List[Any]]) -> None:
        self.script = {door: list(answers) for door, answers in script.items()}
        self.calls: List[Tuple[str, Mapping[str, Any]]] = []
        self.timeouts: List[float] = []

    def call(self, door: str, payload: Mapping[str, Any], timeout_seconds: float) -> Any:
        self.calls.append((door, payload))
        self.timeouts.append(timeout_seconds)
        answers = self.script.get(door, [])
        answer = answers.pop(0) if len(answers) > 1 else (answers[0] if answers else {})
        if isinstance(answer, BaseException):
            raise answer
        return answer


class _Launcher:
    def __init__(self) -> None:
        self.launched: List[str] = []

    def launch(self, database_path: str, endpoint: LocalOwnerEndpoint) -> None:
        self.launched.append(database_path)


ENDPOINT = LocalOwnerEndpoint(Path("/store"), "0" * 16, Path("/srv/x/owner.sock"))
OPENED = {"context_id": "ctx-1", "lease_seconds": 10.0, "renew_seconds": 0, "pid": 77}


def _session(transport: _ClientTransport, launcher: _Launcher, deadline: float = 5.0) -> OwnerSession:
    return OwnerSession(transport, launcher, "/store/store.sqlite3", ENDPOINT, REQUEST,
                        start_backoff=BackoffBounds(initial=0.0, max=0.0, deadline=deadline), sleep=lambda _: None)


def test_the_client_launches_an_owner_when_none_answers_and_opens_its_context() -> None:
    unreachable = OwnerUnreachable("no socket", sent_possibly=False)
    transport = _ClientTransport({DOOR_CONTEXT_OPEN: [unreachable, unreachable, OPENED]})
    launcher = _Launcher()
    session = _session(transport, launcher)
    assert session.open() == "ctx-1" and session.owner_pid() == 77
    assert launcher.launched == ["/store/store.sqlite3"], "one launch for one unanswered streak"
    assert [door for door, _ in transport.calls] == [DOOR_CONTEXT_OPEN] * 3
    assert transport.calls[0][1] == REQUEST.payload()


def test_the_client_launches_again_past_a_closing_owner() -> None:
    closing = {"refused": REASON_OWNER_CLOSING, "detail": "closing"}
    transport = _ClientTransport({DOOR_CONTEXT_OPEN: [closing] * 10 + [OPENED]})
    launcher = _Launcher()
    assert _session(transport, launcher).open() == "ctx-1"
    assert len(launcher.launched) == 2  # the first ask and the tenth


def test_the_client_gives_up_loudly_when_no_owner_comes_up() -> None:
    transport = _ClientTransport({DOOR_CONTEXT_OPEN: [OwnerUnreachable("no socket", sent_possibly=False)]})
    clock = iter(float(second) for second in range(1000))
    session = OwnerSession(transport, _Launcher(), "/store/store.sqlite3", ENDPOINT, REQUEST,
                           start_backoff=BackoffBounds(initial=1.0, max=1.0, deadline=3.0), sleep=lambda _: None,
                           clock=lambda: next(clock))
    with pytest.raises(OwnerUnreachable, match="did not come up within 3s"):
        session.open()


def test_a_private_socket_refusal_is_raised_at_once_with_no_launch() -> None:
    transport = _ClientTransport({DOOR_CONTEXT_OPEN: [LocalSocketNotPrivate("/srv/x/owner.sock is not private")]})
    launcher = _Launcher()
    with pytest.raises(LocalSocketNotPrivate):
        _session(transport, launcher).open()
    assert launcher.launched == [] and len(transport.calls) == 1


def test_a_context_the_owner_no_longer_knows_is_opened_again_and_the_message_sent_once_more() -> None:
    reply = {"answer": {"jsonrpc": "2.0", "id": 4, "result": {}}, "notifications": ["n"]}
    transport = _ClientTransport({
        DOOR_CONTEXT_OPEN: [OPENED, dict(OPENED, context_id="ctx-2")],
        DOOR_RPC: [{"refused": REASON_CONTEXT_UNKNOWN, "detail": "lapsed"}, reply],
    })
    session = _session(transport, _Launcher())
    assert session.forward({"jsonrpc": "2.0", "id": 4, "method": "tools/list"}) == (reply["answer"], ["n"])
    sent = [payload["context_id"] for door, payload in transport.calls if door == DOOR_RPC]
    assert sent == ["ctx-1", "ctx-2"]


def test_a_message_that_may_have_reached_an_owner_is_not_sent_again() -> None:
    transport = _ClientTransport({
        DOOR_CONTEXT_OPEN: [OPENED],
        DOOR_RPC: [OwnerUnreachable("broken after send", sent_possibly=True)],
    })
    session = _session(transport, _Launcher())
    answer, notifications = session.forward({"jsonrpc": "2.0", "id": 9, "method": "tools/call"})
    assert answer is not None and answer["error"]["code"] == OUTCOME_UNKNOWN_CODE and notifications == []
    assert [door for door, _ in transport.calls].count(DOOR_RPC) == 1


def test_a_message_that_never_left_is_sent_again_after_the_owner_is_back() -> None:
    reply = {"answer": {"jsonrpc": "2.0", "id": 5, "result": {}}, "notifications": []}
    transport = _ClientTransport({
        DOOR_CONTEXT_OPEN: [OPENED, dict(OPENED, context_id="ctx-2")],
        DOOR_RPC: [OwnerUnreachable("refused before send", sent_possibly=False), reply],
    })
    session = _session(transport, _Launcher())
    assert session.forward({"jsonrpc": "2.0", "id": 5, "method": "tools/call"})[0] == reply["answer"]


def test_a_message_with_its_own_time_limit_asks_that_long_and_others_the_session_s_limit() -> None:
    reply = {"answer": {"jsonrpc": "2.0", "id": 5, "result": {}}, "notifications": []}
    transport = _ClientTransport({DOOR_CONTEXT_OPEN: [OPENED], DOOR_RPC: [reply]})
    session = _session(transport, _Launcher())
    message = {"jsonrpc": "2.0", "id": 5, "method": "tools/list"}
    session.forward(message)
    session.forward(message, timeout_seconds=1.5)
    session.forward(message)
    asked = [seconds for (door, _), seconds in zip(transport.calls, transport.timeouts) if door == DOOR_RPC]
    assert asked == [DIRECT_RPC_TIMEOUT_SECONDS, 1.5, DIRECT_RPC_TIMEOUT_SECONDS]


@pytest.mark.parametrize("lost", [{"refused": REASON_CONTEXT_UNKNOWN, "detail": "lapsed"},
                                  OwnerUnreachable("no socket", sent_possibly=False)])
def test_a_message_with_its_own_time_limit_opens_no_context_and_leaves_that_to_the_next(lost: Any) -> None:
    reply = {"answer": {"jsonrpc": "2.0", "id": 5, "result": {}}, "notifications": []}
    transport = _ClientTransport({
        DOOR_CONTEXT_OPEN: [OPENED, dict(OPENED, context_id="ctx-2")], DOOR_RPC: [lost, reply]})
    launcher = _Launcher()
    session = _session(transport, launcher)
    session.open()
    message = {"jsonrpc": "2.0", "id": 5, "method": "tools/list"}
    with pytest.raises(OwnerUnreachable, match="opens none"):
        session.forward(message, timeout_seconds=1.5)
    assert [door for door, _ in transport.calls] == [DOOR_CONTEXT_OPEN, DOOR_RPC] and launcher.launched == []
    assert session.forward(message)[0] == reply["answer"] and session.context_id() == "ctx-2"


def test_close_releases_the_context() -> None:
    transport = _ClientTransport({DOOR_CONTEXT_OPEN: [OPENED], DOOR_CONTEXT_RELEASE: [{"released": True}]})
    session = _session(transport, _Launcher())
    session.open()
    session.close()
    assert transport.calls[-1] == (DOOR_CONTEXT_RELEASE, {"context_id": "ctx-1"})
    assert session.context_id() is None


# ---------------------------------------------------------------- the endpoint and the socket adapter


def test_the_endpoint_is_short_and_keyed_by_the_resolved_store(tmp_path: Path) -> None:
    store = tmp_path / "project" / ".ln_context"
    store.mkdir(parents=True)
    endpoint = endpoint_for(store, Path("/srv/rt"))
    assert endpoint.address == Path("/srv/rt/direct") / store_key_of(store) / "owner.sock"
    assert len(store_key_of(store)) == 16 and store_key_of(store) == store_key_of(tmp_path / "project/./.ln_context")
    assert len(os.fsencode(str(endpoint.address))) < SUN_PATH_BYTES
    assert endpoint.log_path == endpoint.directory / "owner.log"


def test_a_runtime_home_too_long_for_the_socket_is_refused(tmp_path: Path) -> None:
    long_root = Path("/srv") / ("r" * SUN_PATH_BYTES)
    with pytest.raises(ValueError, match="bytes; it has to be under"):
        endpoint_for(tmp_path, long_root)


@pytest.mark.environment("posix", reason="an AF_UNIX socket file with open modes")
def test_the_socket_adapter_refuses_a_socket_that_is_not_private() -> None:
    import tempfile

    directory = Path(tempfile.mkdtemp(prefix="lno-", dir=short_temp_parent()))
    try:
        directory.chmod(0o755)
        address = directory / "owner.sock"
        listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        listener.bind(str(address))
        address.chmod(0o666)
        try:
            endpoint = LocalOwnerEndpoint(directory, "0" * 16, address)
            with pytest.raises(LocalSocketNotPrivate):
                SocketClientTransport(endpoint).call(DOOR_STATUS, {}, 1.0)
        finally:
            listener.close()
    finally:
        for child in directory.iterdir():
            child.unlink()
        directory.rmdir()
