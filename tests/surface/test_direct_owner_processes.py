"""Real processes on one direct store: many MCP servers, one owner, no refusal.

Every server here is ``python -m lncontextservice.surface.mcp_server`` in its own OS process, in the same project; the
store's owner is the ``direct_owner_service`` process the first of them launched. What is checked:

1. three servers started at once all answer, write and read each other's writes — the start race leaves exactly one
   owner process alive, and no server meets ``StoreAlreadyOwnedError``;
2. the first server ends and the owner stays: the other two go on writing and reading through it;
3. the owner ends by itself once its last context is released and it was idle for its idle time, letting the store
   lock go; the next client launches a new owner and is served (driven through the client session with a short idle);
4. an owner slow to come up is launched again, and the launches still leave one owner, the store lock's winner.

The runtime home is a short directory under ``/tmp`` so the owner's socket path stays under the platform's bound; the
embedding server is a local fake.
"""

from __future__ import annotations

import threading
from typing import Callable, Iterator, List

import pytest
from direct_owner_stage import Server, Stage, owner_stage

from lncontext.store.store_ownership import StoreAlreadyOwnedError, acquire_store
from lncontext.store.store_qualification import STORE_FILE_NAME
from lncontextservice.access.direct_owner_client import OwnerSession
from lncontextservice.access.direct_owner_service import ContextRequest
from lncontextservice.access.local_owner_ipc import (
    DetachedProcessLauncher,
    LocalOwnerEndpoint,
    default_client_transport,
)

pytestmark = pytest.mark.environment("posix", reason="the owner processes are found by their command lines")


@pytest.fixture
def stage() -> Iterator[Stage]:
    with owner_stage() as made:
        yield made


def test_three_servers_started_at_once_share_one_owner_and_see_each_others_writes(stage: Stage) -> None:
    servers = [Server(stage, f"s{index}") for index in range(3)]
    try:
        starters = [threading.Thread(target=server.initialize) for server in servers]
        for starter in starters:
            starter.start()
        for starter in starters:
            starter.join(120)
        owners = stage.wait_owners(1)
        assert len(owners) == 1, f"one owner survives the start race, found {owners}"
        written = [server.write_generation(server.name) for server in servers]
        assert len(set(written)) == 3
        for server in servers:
            assert server.read(written) == ["current"] * 3
        assert stage.owners() == owners
    finally:
        for server in servers:
            if server.process.poll() is None:
                server.end()


def test_the_owner_outlives_the_first_server_and_the_others_go_on(stage: Stage) -> None:
    servers = [Server(stage, f"s{index}") for index in range(3)]
    try:
        for server in servers:
            server.initialize()
        first = servers[0].write_generation("first")
        owners = stage.wait_owners(1)
        assert servers[0].end() == 0
        assert stage.owners() == owners, "the owner is not the first server's child: it stays"
        later = [server.write_generation(server.name) for server in servers[1:]]
        for server in servers[1:]:
            assert server.read([first, *later]) == ["current"] * 3
        assert stage.owners() == owners
    finally:
        for server in servers:
            if server.process.poll() is None:
                server.end()


def test_an_idle_owner_ends_lets_the_store_go_and_a_new_client_starts_another(
        stage: Stage, monkeypatch: pytest.MonkeyPatch) -> None:
    for name, value in stage.environment.items():
        monkeypatch.setenv(name, value)
    monkeypatch.chdir(stage.project)
    database = str(stage.store / STORE_FILE_NAME)
    request = ContextRequest(str(stage.project))

    def session() -> OwnerSession:
        return OwnerSession(default_client_transport(stage.endpoint),
                            DetachedProcessLauncher(stage.project, idle_seconds=1.0), database, stage.endpoint, request)

    first = session()
    answer, _ = first.forward({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    assert answer is not None and answer["result"]["tools"]
    owners = stage.wait_owners(1)
    assert len(owners) == 1 and first.owner_pid() == owners[0]
    with pytest.raises(StoreAlreadyOwnedError):
        acquire_store(database)
    first.close()
    assert stage.wait_owners(0, 20.0) == [], "the owner ended after its idle time"
    acquire_store(database).release()  # the store lock was let go
    assert not stage.endpoint.address.exists(), "the owner took its socket away"
    second = session()
    answer, _ = second.forward({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    assert answer is not None and answer["result"]["tools"]
    renewed = stage.wait_owners(1)
    # A slow start may be launched again (RELAUNCH_EVERY): the count is not the contract, the one new owner is.
    assert second.launches() >= 1
    assert len(renewed) == 1 and renewed != owners and second.owner_pid() == renewed[0]
    second.close()
    assert stage.wait_owners(0, 20.0) == []


class _LateFirstLauncher(DetachedProcessLauncher):
    """The first owner comes up only when the session has already launched again: both start together."""

    _held: List[Callable[[], None]] = []

    def launch(self, database_path: str, endpoint: LocalOwnerEndpoint) -> None:
        start = super().launch
        if not self._held:
            self._held = [lambda: start(database_path, endpoint)]
            return
        self._held[0]()
        start(database_path, endpoint)


def test_an_owner_slow_to_come_up_is_launched_again_and_one_owner_survives(
        stage: Stage, monkeypatch: pytest.MonkeyPatch) -> None:
    for name, value in stage.environment.items():
        monkeypatch.setenv(name, value)
    monkeypatch.chdir(stage.project)
    session = OwnerSession(default_client_transport(stage.endpoint), _LateFirstLauncher(stage.project, idle_seconds=1.0),
                           str(stage.store / STORE_FILE_NAME), stage.endpoint, ContextRequest(str(stage.project)))
    answer, _ = session.forward({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    assert answer is not None and answer["result"]["tools"]
    assert session.launches() >= 2, "the unanswered first launch was followed by another"
    owners = stage.wait_owners(1)
    assert len(owners) == 1 and session.owner_pid() == owners[0], "the store lock left one owner, and it serves"
    session.close()
    assert stage.wait_owners(0, 20.0) == []
