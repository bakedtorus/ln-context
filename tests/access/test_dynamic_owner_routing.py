"""One shared server's conversations, each through its own session at its own store's owner — over doubles.

:meth:`_Stage.serve` sends each request after the one before was answered, as a host with one conversation does. The
tests of parallel calls send without waiting (``wait=False``) and hold the calls with events, each wait bounded.
"""

from __future__ import annotations

import io
import json
import logging
import threading
from typing import Any, Callable, Dict, Iterator, List, Mapping, Optional, Tuple

import pytest

from lncontextservice.access import direct_owner_client
from lncontextservice.access.direct_owner_client import (
    CONVERSATION_UNSERVED_CODE,
    DynamicRoute,
    serve_dynamic_direct_owners,
)
from lncontextservice.access.local_owner_ipc import OwnerUnreachable
from lncontextservice.surface.tool_list_change import TOOL_LIST_CHANGED

A, B, HERE = "/a/store.sqlite3", "/b/store.sqlite3", "/here/store.sqlite3"
INITIALIZE = {"jsonrpc": "2.0", "id": 0, "method": "initialize", "params": {"clientInfo": {"name": "antigravity"}}}
WAIT_SECONDS = 10.0


class _Output(io.StringIO):
    """The host's end: it knows which requests were answered, and yields a little inside each write."""

    def __init__(self) -> None:
        super().__init__()
        self._news = threading.Condition()

    def write(self, text: str) -> int:
        for piece in (text[:7], text[7:]):
            super().write(piece)
            threading.Event().wait(0.0005)
        return len(text)

    def flush(self) -> None:
        with self._news:
            self._news.notify_all()

    def lines(self) -> List[Dict[str, Any]]:
        return [json.loads(line) for line in self.getvalue().splitlines()]

    def answered(self, identity: int) -> bool:
        return any(json.loads(line).get("id") == identity for line in self.getvalue().split("\n")[:-1])

    def wait_for(self, identity: int) -> None:
        with self._news:
            assert self._news.wait_for(lambda: self.answered(identity), WAIT_SECONDS), f"no answer to {identity}"


class _Absent:
    def __init__(self) -> None:
        self.handled: List[Any] = []

    def attach_sink(self, sink: Any) -> None:
        del sink

    def handle(self, message: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
        self.handled.append(message.get("method"))
        return None if message.get("id") is None else {"id": message["id"], "by": "absent"}


class _Session:
    def __init__(self, stage: "_Stage", database: str, cwd: Optional[str]) -> None:
        self.stage, self.database, self.cwd = stage, database, cwd
        self.name = f"context-{len(stage.sessions) + 1}"
        self.events: List[str] = []
        self.timeouts: List[Optional[float]] = []
        self.active = self.most_active = 0

    def open(self) -> str:
        self.events.append("open")
        if self.stage.fail_open.get(self.database, 0) > 0:
            self.stage.fail_open[self.database] -= 1
            raise OwnerUnreachable("did not come up", sent_possibly=False)
        return self.name

    def forward(self, message: Mapping[str, Any], *,
                timeout_seconds: Optional[float] = None) -> Tuple[Optional[Dict[str, Any]], List[str]]:
        self.timeouts.append(timeout_seconds)
        self.events.append(str(message["method"]))
        self.active += 1
        self.most_active = max(self.most_active, self.active)
        try:
            self.stage.during(self, message)
        finally:
            self.active -= 1
        if message.get("params", {}).get("break"):
            raise OwnerUnreachable("lost the context twice", sent_possibly=False)
        answer = None if message.get("id") is None else {"id": message["id"], "by": self.name}
        if answer is not None and message["method"] == "tools/list":
            answer["result"] = {"tools": []}
        return answer, [json.dumps({"note": self.name})] if message["method"] == "tools/call" else []

    def close(self) -> None:
        self.events.append("close")
        if self.stage.fail_close == self.database:
            raise PermissionError("the socket is not private")


class _Stage:
    def __init__(self) -> None:
        self.absent = _Absent()
        self.sessions: List[_Session] = []
        self.fail_open: Dict[str, int] = {}
        self.fail_close = ""
        self.here: Optional[str] = None
        self.during: Callable[[_Session, Mapping[str, Any]], None] = lambda session, message: None
        self.output = _Output()
        self.resolve: Callable[[Mapping[str, Any]], Any] = self._routed

    @staticmethod
    def _routed(message: Mapping[str, Any]) -> Any:
        route = message.get("params", {}).get("route")
        return None if route is None else DynamicRoute(route[0], route[1], f"/work/{route[0]}")

    def _session(self, database: str, cwd: Optional[str]) -> _Session:
        self.sessions.append(_Session(self, database, cwd))
        return self.sessions[-1]

    def serve(self, *messages: Any, **options: Any) -> List[Dict[str, Any]]:
        self.output = _Output()
        wait = options.pop("wait", True)

        def source() -> Iterator[str]:
            for one in messages:
                if callable(one):
                    one()
                    continue
                yield (one if isinstance(one, str) else json.dumps(one)) + "\n"
                if wait and isinstance(one, dict) and one.get("id") is not None:
                    self.output.wait_for(one["id"])

        serve_dynamic_direct_owners(self.absent, lambda: self.here, lambda message: self.resolve(message),
                                    self._session, source(), self.output, **options)  # type: ignore[arg-type]
        return self.output.lines()


def _call(identity: Optional[int], *route: str, **extra: Any) -> Dict[str, Any]:
    params: Dict[str, Any] = {"name": "get_nodes", **extra}
    if route:
        params["route"] = list(route)
    return {"jsonrpc": "2.0", "method": "tools/call", "params": params,
            **({} if identity is None else {"id": identity})}


def _answers(lines: List[Dict[str, Any]]) -> Dict[int, str]:
    return {line["id"]: line["by"] for line in lines if "by" in line}


def _changes(lines: List[Dict[str, Any]]) -> int:
    return sum(line.get("method") == TOOL_LIST_CHANGED for line in lines)


def test_each_conversation_has_its_own_session_even_on_one_store() -> None:
    stage = _Stage()
    lines = stage.serve(INITIALIZE, _call(1, "c1", A), _call(2, "c2", A), _call(3, "c3", B), _call(4, "c1", A),
                        _call(5, "c2", A))
    assert _answers(lines) == {0: "absent", 1: "context-1", 2: "context-2", 3: "context-3", 4: "context-1",
                               5: "context-2"}
    assert [(one.database, one.cwd) for one in stage.sessions] == [(A, "/work/c1"), (A, "/work/c2"), (B, "/work/c3")]


def test_one_conversation_whose_store_changed_opens_another_context_there() -> None:
    stage = _Stage()
    lines = stage.serve(_call(1, "c1", A), _call(2, "c1", B), _call(3, "c1", A))
    assert _answers(lines) == {1: "context-1", 2: "context-2", 3: "context-1"}


def test_initialize_is_answered_once_and_told_to_each_new_session_before_its_first_call() -> None:
    stage = _Stage()
    lines = stage.serve(INITIALIZE, _call(1, "c1", A), _call(2, "c1", A), _call(3, "c2", B))
    assert [line["by"] for line in lines if line.get("id") == 0] == ["absent"], "the replay's answer is not written"
    assert stage.sessions[0].events == ["open", "initialize", "tools/call", "tools/call", "close"]
    assert stage.sessions[1].events == ["open", "initialize", "tools/call", "close"]


def test_a_session_of_a_host_that_never_initialized_goes_without_the_replay() -> None:
    stage = _Stage()
    stage.serve(_call(1, "c1", A))
    assert stage.sessions[0].events == ["open", "tools/call", "close"]


def test_the_list_change_goes_out_before_the_answer_when_the_store_changes() -> None:
    stage = _Stage()
    lines = stage.serve(_call(1, "c1", A), _call(2, "c2", A), _call(3, "c3", B))
    kinds = ["change" if line.get("method") else "note" if "note" in line else line["id"] for line in lines]
    assert kinds == ["change", "note", 1, "note", 2, "change", "note", 3]


def test_the_least_recently_used_session_is_released_past_the_bound() -> None:
    stage = _Stage()
    lines = stage.serve(_call(1, "c1", A), _call(2, "c2", A), _call(3, "c1", A), _call(4, "c3", A), _call(5, "c1", A),
                        _call(6, "c2", A), max_sessions=2)
    first, second, third, again = stage.sessions
    assert _answers(lines) == {1: "context-1", 2: "context-2", 3: "context-1", 4: "context-3", 5: "context-1",
                               6: "context-4"}
    assert second.events == ["open", "tools/call", "close"], "c2 was the oldest when c3 came"
    assert [one.events.count("close") for one in (first, second, third, again)] == [1, 1, 1, 1]
    with pytest.raises(ValueError, match="max_sessions"):
        stage.serve(max_sessions=0)


def test_the_end_of_input_closes_every_session_even_when_one_does_not_close() -> None:
    stage = _Stage()
    stage.here, stage.fail_close = HERE, A
    stage.serve(_call(1, "c1", A), _call(2, "c2", B), _call(3))
    assert [one.database for one in stage.sessions] == [A, B, HERE]
    assert all(one.events[-1] == "close" for one in stage.sessions)


def test_a_broken_output_still_closes_the_sessions() -> None:
    stage = _Stage()

    class _Broken(io.StringIO):
        def write(self, text: str) -> int:
            raise BrokenPipeError("the host is gone")

    with pytest.raises(BrokenPipeError):
        serve_dynamic_direct_owners(stage.absent, lambda: None, stage.resolve, stage._session,  # type: ignore[arg-type]
                                    io.StringIO(json.dumps(_call(1, "c1", A)) + "\n"), _Broken())
    assert stage.sessions[0].events[-1] == "close"


def test_a_ready_answer_is_written_as_it_is_and_opens_nothing() -> None:
    stage = _Stage()
    stage.here = HERE
    stage.resolve = lambda message: {"id": message.get("id"), "by": "refusal"}
    assert stage.serve(_call(1), _call(None)) == [{"id": 1, "by": "refusal"}], "a notification gets no answer"
    assert stage.sessions == [] and stage.absent.handled == []


def test_a_store_that_cannot_be_served_answers_its_own_call_and_the_next_call_tries_again() -> None:
    stage = _Stage()
    stage.fail_open[A] = 1
    lines = stage.serve(_call(1, "c2", B), _call(2, "c1", A), _call(3, "c2", B), _call(4, "c1", A),
                        _call(5, "c1", A, **{"break": True}), _call(6, "c1", A))
    errors = {line["id"]: line["error"] for line in lines if "error" in line}
    assert set(errors) == {2, 5} and {one["code"] for one in errors.values()} == {CONVERSATION_UNSERVED_CODE}
    assert "did not come up" in errors[2]["data"]["detail"]
    assert _answers(lines) == {1: "context-1", 3: "context-1", 4: "context-3", 6: "context-4"}
    assert stage.sessions[1].events == ["open", "close"], "a session that did not open is not kept"


def test_a_choice_that_fails_answers_its_own_call() -> None:
    stage = _Stage()

    def resolve(message: Mapping[str, Any]) -> Any:
        if message["id"] == 1:
            raise OSError("the folder could not be read")
        return stage._routed(message)

    stage.resolve = resolve
    lines = stage.serve(_call(1), _call(2, "c1", A))
    assert lines[0]["error"]["code"] == CONVERSATION_UNSERVED_CODE and _answers(lines) == {2: "context-1"}


def test_calls_that_name_no_conversation_wait_for_the_store_here_and_then_stay_with_it() -> None:
    stage = _Stage()
    lines = stage.serve(INITIALIZE, _call(1), lambda: setattr(stage, "here", HERE), _call(2),
                        {"id": 3, "method": "tools/list"}, _call(4))
    assert _answers(lines) == {0: "absent", 1: "absent", 2: "context-1", 3: "context-1", 4: "context-1"}
    assert _changes(lines) == 1 and stage.sessions[0].cwd is None


def test_a_conversation_never_becomes_the_standing_session() -> None:
    stage = _Stage()
    lines = stage.serve(_call(1, "c1", A), _call(2), {"id": 3, "method": "ping"}, {"method": "note"})
    assert _answers(lines) == {1: "context-1", 2: "absent", 3: "absent"}
    stage = _Stage()
    stage.here = HERE
    lines = stage.serve(_call(1), _call(2, "c1", A), _call(3), {"id": 4, "method": "ping"})
    assert _answers(lines) == {1: "context-1", 2: "context-2", 3: "context-1", 4: "context-1"}


def test_a_line_that_is_no_message_is_answered_and_the_server_goes_on() -> None:
    stage = _Stage()
    lines = stage.serve("{half", "", "[]", _call(1, "c1", A))
    assert [line["error"]["code"] for line in lines if "error" in line] == [-32700, -32600]
    assert _answers(lines) == {1: "context-1"}


# ---------------------------------------------------------------- calls side by side


def _hold(stage: _Stage, conversation: str) -> Tuple[threading.Event, threading.Event]:
    """Hold the tool calls of *conversation*: (one is running, let them go)."""
    running, go = threading.Event(), threading.Event()

    def during(session: _Session, message: Mapping[str, Any]) -> None:
        if session.cwd == f"/work/{conversation}" and message["method"] == "tools/call":
            running.set()
            assert go.wait(WAIT_SECONDS), "the held call was never let go"

    stage.during = during
    return running, go


def test_a_conversation_that_waits_holds_up_no_other() -> None:
    stage = _Stage()
    running, go = _hold(stage, "c1")

    def the_other_is_answered_first() -> None:
        assert running.wait(WAIT_SECONDS)

    def let_go() -> None:
        stage.output.wait_for(2)
        stage.output.wait_for(3)
        assert not stage.output.answered(1), "the first call still waits"
        go.set()

    lines = stage.serve(_call(1, "c1", A), the_other_is_answered_first, _call(2, "c2", B), _call(3), let_go, wait=False)
    assert [line["id"] for line in lines if "id" in line][-1] == 1 and set(_answers(lines)) == {1, 2, 3}


def test_an_owner_slow_to_come_up_holds_up_no_other() -> None:
    stage = _Stage()
    opening, go = threading.Event(), threading.Event()
    inner = _Session.open

    def slow_open(session: _Session) -> str:
        if session.database == A:
            opening.set()
            assert go.wait(WAIT_SECONDS)
        return inner(session)

    def session_for(database: str, cwd: Optional[str]) -> _Session:
        made = _Session(stage, database, cwd)
        made.open = lambda: slow_open(made)  # type: ignore[method-assign]
        stage.sessions.append(made)
        return made

    stage._session = session_for  # type: ignore[method-assign]
    lines = stage.serve(_call(1, "c1", A), lambda: opening.wait(WAIT_SECONDS), _call(2, "c2", B),
                        lambda: (stage.output.wait_for(2), go.set()), wait=False)
    assert [line["id"] for line in lines if "id" in line] == [2, 1]


def test_the_calls_of_one_conversation_run_one_at_a_time_in_their_order_on_one_session() -> None:
    stage = _Stage()
    stage.during = lambda session, message: threading.Event().wait(0.002) and None
    lines = stage.serve(INITIALIZE, *[_call(number, "c1", A) for number in range(1, 21)], wait=False)
    assert [line["id"] for line in lines if "id" in line] == list(range(21))
    assert len(stage.sessions) == 1 and stage.sessions[0].most_active == 1
    assert stage.sessions[0].events[:2] == ["open", "initialize"] and stage.sessions[0].events[-1] == "close"


def test_a_busy_conversation_takes_one_worker_and_leaves_the_others_theirs() -> None:
    stage = _Stage()
    running, go = _hold(stage, "c1")
    lines = stage.serve(*[_call(number, "c1", A) for number in range(1, 9)], lambda: running.wait(WAIT_SECONDS),
                        _call(9, "c2", B), lambda: (stage.output.wait_for(9), go.set()), wait=False, max_workers=2)
    assert [line["id"] for line in lines if "id" in line] == [9, *range(1, 9)]


def test_answers_written_side_by_side_are_whole_lines() -> None:
    stage = _Stage()
    calls = [_call(number, f"c{number % 12}", A if number % 2 else B) for number in range(1, 121)]
    lines = stage.serve(*calls, wait=False)  # every line is parsed
    assert sorted(_answers(lines)) == list(range(1, 121))
    for before, line in zip(lines, lines[1:]):
        if "by" in line:
            assert before == {"note": line["by"]}, "a call's notification stands right before its answer"


def test_a_session_with_a_call_in_flight_is_not_pushed_out() -> None:
    stage = _Stage()
    running, go = _hold(stage, "c1")

    def let_go() -> None:
        for number in (2, 3, 4):
            stage.output.wait_for(number)
        held = stage.sessions[0]
        assert held.cwd == "/work/c1" and "close" not in held.events, "the oldest one is in use"
        go.set()
        stage.output.wait_for(1)

    lines = stage.serve(_call(1, "c1", A), lambda: running.wait(WAIT_SECONDS), _call(2, "c2", A),
                        lambda: stage.output.wait_for(2), _call(3, "c3", A), lambda: stage.output.wait_for(3),
                        _call(4, "c4", A), let_go, _call(5, "c4", A), wait=False, max_sessions=1)
    assert _answers(lines)[1] == "context-1" and set(_answers(lines)) == {1, 2, 3, 4, 5}
    assert all(one.events.count("close") == 1 for one in stage.sessions)


def test_the_end_of_input_waits_for_the_calls_taken_before_it_closes() -> None:
    stage = _Stage()
    stage.during = lambda session, message: threading.Event().wait(0.05) and None
    lines = stage.serve(_call(1, "c1", A), _call(2, "c1", A), _call(3, "c2", B), wait=False)
    assert set(_answers(lines)) == {1, 2, 3}
    for session in stage.sessions:
        assert session.events[-1] == "close" and session.events.count("close") == 1 and session.active == 0
    assert not [one for one in threading.enumerate() if one.name.startswith("agy-conversation")]


def test_calls_waiting_when_the_host_is_gone_are_not_run() -> None:
    stage = _Stage()

    class _Broken(_Output):
        def write(self, text: str) -> int:
            raise BrokenPipeError("the host is gone")

    source = io.StringIO("".join(json.dumps(_call(number, "c1", A)) + "\n" for number in range(1, 6)))
    with pytest.raises(BrokenPipeError):
        serve_dynamic_direct_owners(stage.absent, lambda: None, stage.resolve, stage._session,  # type: ignore[arg-type]
                                    source, _Broken())
    assert stage.sessions[0].events == ["open", "tools/call", "close"]


# ---------------------------------------------------------------- tools/list

LIST = {"jsonrpc": "2.0", "method": "tools/list"}


def test_the_tools_are_listed_by_the_session_last_announced() -> None:
    stage = _Stage()
    lines = stage.serve({**LIST, "id": 1}, _call(2, "c1", A), {**LIST, "id": 3}, _call(4, "c2", B), {**LIST, "id": 5},
                        _call(6, "c1", A), {**LIST, "id": 7})
    assert _answers(lines) == {1: "absent", 2: "context-1", 3: "context-1", 4: "context-2", 5: "context-2",
                               6: "context-1", 7: "context-1"}
    assert _changes(lines) == 3, "listing announces nothing by itself"


@pytest.mark.parametrize("fault", ["raises", "error", "nothing"])
def test_a_list_that_fails_is_answered_by_the_absent_server_and_announced_again(
        fault: str, caplog: pytest.LogCaptureFixture) -> None:
    stage = _Stage()
    broken = {"now": True}
    inner = _Session.forward

    def forward(session: _Session, message: Mapping[str, Any], timeout_seconds: Optional[float]) -> Any:
        if message["method"] == "tools/list" and broken["now"]:
            if fault == "raises":
                raise OwnerUnreachable("the owner is gone", sent_possibly=False)
            return ({"id": message["id"], "error": {"code": -32001}} if fault == "error" else None), []
        return inner(session, message, timeout_seconds=timeout_seconds)

    def session_for(database: str, cwd: Optional[str]) -> _Session:
        made = _Session(stage, database, cwd)
        made.forward = lambda message, *, timeout_seconds=None: forward(made, message, timeout_seconds)  # type: ignore[method-assign]
        stage.sessions.append(made)
        return made

    stage._session = session_for  # type: ignore[method-assign]
    with caplog.at_level(logging.WARNING, logger=direct_owner_client.__name__):
        lines = stage.serve(_call(1, "c1", A), {**LIST, "id": 2}, lambda: broken.update(now=False),
                            _call(3, "c1", A), {**LIST, "id": 4})
    assert _answers(lines) == {1: "context-1", 2: "absent", 3: "context-1", 4: "context-1"}
    assert _changes(lines) == 2, "the host is told to read the list again once the store answers"
    assert any("default words" in record.getMessage() for record in caplog.records)


def test_a_list_whose_session_is_gone_or_busy_is_answered_by_the_absent_server(
        caplog: pytest.LogCaptureFixture) -> None:
    stage = _Stage()
    with caplog.at_level(logging.WARNING, logger=direct_owner_client.__name__):
        # c1's call fails, which closes its session after it was announced.
        lines = stage.serve(_call(1, "c1", A), _call(2, "c1", A, **{"break": True}), {**LIST, "id": 3})
        assert _answers(lines) == {1: "context-1", 3: "absent"}
        stage = _Stage()
        running, go = threading.Event(), threading.Event()

        def during(session: _Session, message: Mapping[str, Any]) -> None:
            if message.get("id") == 2:
                running.set()
                assert go.wait(WAIT_SECONDS)

        stage.during = during
        lines = stage.serve(_call(1, "c1", A), lambda: stage.output.wait_for(1), _call(2, "c1", A),
                            lambda: running.wait(WAIT_SECONDS), {**LIST, "id": 3},
                            lambda: (stage.output.wait_for(3), go.set()), wait=False, list_timeout_seconds=0.05)
    assert _answers(lines) == {1: "context-1", 3: "absent", 2: "context-1"}
    said = " ".join(record.getMessage() for record in caplog.records)
    assert "its session is closed" in said and "it was busy" in said


def test_the_standing_store_lists_the_tools_once_it_is_here() -> None:
    stage = _Stage()
    stage.here = HERE
    lines = stage.serve(_call(1), _call(2, "c1", A), {**LIST, "id": 3})
    assert _answers(lines) == {1: "context-1", 2: "context-2", 3: "context-1"}


def test_the_list_gives_the_owner_what_the_lock_left_of_one_deadline() -> None:
    stage = _Stage()
    running, waiting = threading.Event(), threading.Event()

    def during(session: _Session, message: Mapping[str, Any]) -> None:
        if message.get("id") == 2:
            running.set()
            waiting.wait(0.3)  # never set: the list waits this long for the conversation's lock

    stage.during = during
    lines = stage.serve(_call(1, "c1", A), lambda: stage.output.wait_for(1), _call(2, "c1", A),
                        lambda: running.wait(WAIT_SECONDS), {**LIST, "id": 3}, wait=False, list_timeout_seconds=9.0)
    assert _answers(lines) == {1: "context-1", 2: "context-1", 3: "context-1"}
    first, second, listed = stage.sessions[0].timeouts
    assert first is None and second is None, "tool calls keep the session's own limit"
    assert listed is not None and 0 < listed < 8.9


def test_a_list_with_no_time_left_does_not_reach_the_owner() -> None:
    stage = _Stage()
    lines = stage.serve(_call(1, "c1", A), {**LIST, "id": 2}, _call(3, "c1", A), list_timeout_seconds=0.0)
    assert _answers(lines) == {1: "context-1", 2: "absent", 3: "context-1"} and _changes(lines) == 2
    assert "tools/list" not in stage.sessions[0].events
