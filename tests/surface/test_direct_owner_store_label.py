"""The direct owner's ``store_label`` door changes the project name while sessions use the store.

Over the transport's protocol alone (the doubles of test_direct_owner_boundary): a call waits its turn behind a running
tool call, a name that breaks the rule or a request of another shape is refused with nothing changed, a closing owner
refuses, and an owner built without a store's name has no such door. Then a real owner process with a real MCP server on
it: the store lock stays with the owner, the name changes, and the server goes on.
"""

from __future__ import annotations

import sqlite3
import threading
from contextlib import closing
from pathlib import Path
from typing import Any

import pytest
from direct_owner_stage import Server, owner_stage
from surface_stage import SurfaceStage
from test_direct_owner_boundary import REQUEST, _Clock, _Conversations, _ServerTransport

from lncontext.body.store_label import read_label
from lncontext.store.store_ownership import StoreAlreadyOwnedError, acquire_store
from lncontext.store.store_qualification import STORE_FILE_NAME
from lncontextservice.access.direct_owner_service import (
    DOOR_CONTEXT_OPEN,
    DOOR_RPC,
    DOOR_STATUS,
    DOOR_STORE_LABEL,
    OWNER_DOORS,
    DirectOwnerService,
)
from lncontextservice.access.local_owner_ipc import default_client_transport


@pytest.fixture
def surface(tmp_path: Path) -> Any:
    built = SurfaceStage(str(tmp_path / "p" / ".ln_context" / "store.sqlite3"))
    try:
        yield built
    finally:
        built.close()


def _owner(labels: Any, gate: threading.Event | None = None) -> tuple[DirectOwnerService, _ServerTransport, _Clock]:
    transport, clock = _ServerTransport(), _Clock()
    owner = DirectOwnerService(transport, _Conversations(gate), idle_seconds=5.0, lease_seconds=10.0,
                               renew_seconds=3.0, clock=clock, pid=lambda: 7, labels=labels)
    transport.mount(owner.handlers())
    return owner, transport, clock


def test_the_door_writes_when_absent_renames_and_reads(surface: SurfaceStage) -> None:
    _, transport, _ = _owner(surface.assembly)
    assert set(transport.handlers) == set(OWNER_DOORS)
    ask = transport.handlers[DOOR_STORE_LABEL]
    assert ask({"action": "read"})["label"] is None
    assert ask({"action": "write_if_absent", "name": "one", "set_by": "installer"})["wrote"] is True
    assert ask({"action": "write_if_absent", "name": "two", "set_by": "installer"})["label"] == "one"
    renamed = ask({"action": "rename", "name": "two", "set_by": "console"})
    assert (renamed["label"], renamed["previous_name"], renamed["set_by"]) == ("two", "one", "console")
    assert ask({"action": "read"})["label"] == "two"
    assert transport.handlers[DOOR_STATUS]({})["in_flight"] == 0


def test_a_broken_name_or_request_is_refused_and_the_name_stays(surface: SurfaceStage) -> None:
    _, transport, _ = _owner(surface.assembly)
    ask = transport.handlers[DOOR_STORE_LABEL]
    ask({"action": "rename", "name": "one", "set_by": "console"})
    broken = ask({"action": "rename", "name": "a#b", "set_by": "console"})
    assert (broken["refused"], broken["label_fault"]) == ("invalid_argument", "label_separator")
    for payload in ({}, {"action": "rename", "name": "x"}, {"action": "rename", "name": None, "set_by": "console"}):
        wrong = ask(payload)
        assert wrong["refused"] == "invalid_argument" and "label_fault" not in wrong, payload
    assert ask({"action": "read"})["label"] == "one"
    assert transport.handlers[DOOR_STATUS]({})["in_flight"] == 0


def test_a_rename_waits_for_the_tool_call_that_runs(surface: SurfaceStage) -> None:
    gate = threading.Event()
    _, transport, _ = _owner(surface.assembly, gate)
    context = transport.handlers[DOOR_CONTEXT_OPEN](REQUEST.payload())["context_id"]
    call = threading.Thread(target=transport.handlers[DOOR_RPC],
                            args=({"context_id": context, "message": {"id": 1, "method": "x"}},))
    call.start()
    answers: list[Any] = []
    rename = threading.Thread(target=lambda: answers.append(
        transport.handlers[DOOR_STORE_LABEL]({"action": "rename", "name": "one", "set_by": "console"})))
    rename.start()
    rename.join(0.3)
    assert rename.is_alive() and answers == [], "one call at a time over the shared store"
    gate.set()
    call.join(5)
    rename.join(5)
    assert answers[0]["label"] == "one"


def test_a_closing_owner_refuses_and_one_without_a_name_has_no_door(surface: SurfaceStage) -> None:
    owner, transport, clock = _owner(surface.assembly)
    owner.watch_once()
    clock.now += 10.0
    assert owner.watch_once() is True
    refused = transport.handlers[DOOR_STORE_LABEL]({"action": "rename", "name": "late", "set_by": "console"})
    assert refused["refused"] == "owner_closing"
    assert surface.assembly.read_store_label().label is None
    assert DOOR_STORE_LABEL not in _owner(None)[1].handlers


def test_a_call_keeps_an_idle_owner_from_ending(surface: SurfaceStage) -> None:
    owner, transport, clock = _owner(surface.assembly)
    owner.watch_once()
    clock.now += 4.0
    transport.handlers[DOOR_STORE_LABEL]({"action": "read"})
    clock.now += 4.0
    assert owner.watch_once() is False, "the idle time counts from the last call"


@pytest.mark.environment("posix", reason="the owner processes are found by their command lines")
def test_a_real_owner_process_renames_its_store_under_a_running_server() -> None:
    with owner_stage() as stage:
        server = Server(stage, "s")
        try:
            server.initialize()
            first = server.write_generation("first")
            owners = stage.wait_owners(1)
            database = stage.store / STORE_FILE_NAME
            with pytest.raises(StoreAlreadyOwnedError):
                acquire_store(str(database))

            answer = default_client_transport(stage.endpoint).call(
                DOOR_STORE_LABEL, {"action": "rename", "name": "새 이름", "set_by": "console"}, 10.0)

            assert answer["label"] == "새 이름" and answer["wrote"] is True
            with closing(sqlite3.connect(f"file:{database}?mode=ro", uri=True)) as connection:
                label = read_label(connection)
            assert label is not None and (label.name, label.set_by) == ("새 이름", "console")
            assert stage.owners() == owners
            assert server.read([first, server.write_generation("second")]) == ["current"] * 2
        finally:
            if server.process.poll() is None:
                server.end()
