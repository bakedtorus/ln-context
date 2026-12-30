"""One local socket service mounted and drained.

* a mounted service answers its door over its local socket and a drain closes the socket and answers 0 left;
* a slow call in flight finishes inside the drain grace while a new call is refused;
* a service on a network ingress, and a second mount on one host, are refused before anything opens.
"""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

import pytest

from lnservicepattern.credential_table import SCOPE_WRITE, CredentialTable, VerifiedSender
from lnservicepattern.local_service_host import LocalServiceHost
from lnservicepattern.service_client import ServiceClient, ServiceUnreachable
from lnservicepattern.service_definition import ServiceDefinition
from lnservicepattern.service_settings import (
    INGRESS_LOCAL_SOCKET,
    INGRESS_NETWORK_HTTP,
    INTERACTION_REQUEST_REPLY,
    DoorSettings,
    IngressSettings,
    ServiceSettings,
)

pytestmark = pytest.mark.environment("unix_socket", reason="the service listens on a local socket")

NAME = "local-host-test"


def _definition(socket_path: Path, handler: Any) -> ServiceDefinition:
    settings = ServiceSettings(
        NAME, IngressSettings(INGRESS_LOCAL_SOCKET, NAME, socket_path=socket_path), CredentialTable({}),
        (DoorSettings("echo", SCOPE_WRITE, INTERACTION_REQUEST_REPLY),), open_local=True)
    return ServiceDefinition(settings, request_reply_handlers={"echo": handler})


def _client(socket_path: Path) -> ServiceClient:
    return ServiceClient(IngressSettings(INGRESS_LOCAL_SOCKET, NAME, socket_path=socket_path), None,
                         request_timeout_seconds=10.0)


def test_a_mounted_service_answers_and_a_drain_closes_its_socket(short_root: Path) -> None:
    socket_path = short_root / "h.sock"
    host = LocalServiceHost()
    host.mount(_definition(socket_path, lambda sender, payload: {"echo": payload["word"]}),
               previous_owner_fenced=True)
    assert _client(socket_path).call("echo", {"word": "hello"}) == {"echo": "hello"}
    assert host.drain(grace_seconds=5.0) == 0
    assert not socket_path.exists()
    with pytest.raises(ServiceUnreachable):
        _client(socket_path).call("echo", {"word": "late"})
    assert host.drain(grace_seconds=5.0) == 0  # a second drain has nothing to drain


def test_a_call_in_flight_finishes_inside_the_drain_grace(short_root: Path) -> None:
    socket_path = short_root / "s.sock"
    entered, release = threading.Event(), threading.Event()

    def slow(sender: VerifiedSender, payload: Any) -> Any:
        entered.set()
        release.wait(timeout=10)
        return {"done": True}

    host = LocalServiceHost()
    host.mount(_definition(socket_path, slow), previous_owner_fenced=True)
    answers: list[Any] = []
    caller = threading.Thread(target=lambda: answers.append(_client(socket_path).call("echo", {})))
    caller.start()
    assert entered.wait(timeout=10)
    drained: list[int] = []
    drainer = threading.Thread(target=lambda: drained.append(host.drain(grace_seconds=10.0)))
    drainer.start()
    release.set()
    caller.join(timeout=20)
    drainer.join(timeout=20)
    assert answers == [{"done": True}] and drained == [0]


def test_a_network_service_and_a_second_mount_are_refused(short_root: Path) -> None:
    network = ServiceSettings(NAME, IngressSettings(INGRESS_NETWORK_HTTP, NAME, host="127.0.0.1", port=0),
                              CredentialTable({"writer": ("a-test-token-0123456789", SCOPE_WRITE)}),
                              (DoorSettings("echo", SCOPE_WRITE, INTERACTION_REQUEST_REPLY),))
    with pytest.raises(ValueError, match="not on a local socket"):
        LocalServiceHost().mount(ServiceDefinition(network, request_reply_handlers={"echo": lambda s, p: p}),
                                 previous_owner_fenced=True)
    host = LocalServiceHost()
    host.mount(_definition(short_root / "a.sock", lambda s, p: p), previous_owner_fenced=True)
    try:
        with pytest.raises(RuntimeError, match="already mounted"):
            host.mount(_definition(short_root / "b.sock", lambda s, p: p), previous_owner_fenced=True)
        assert not (short_root / "b.sock").exists()
    finally:
        host.drain(grace_seconds=5.0)
