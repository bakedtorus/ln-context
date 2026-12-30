"""local_owner_ipc — the boundary between a direct store's owner process and its clients, apart from the OS.

A direct store is owned by one process (``store.lock``); every MCP server of every worktree and session
that uses the store reaches it through that owner. What the owner and its clients say to each other is theirs
(:mod:`~lncontextservice.access.direct_owner_service`, :mod:`~lncontextservice.access.direct_owner_client`); how the
words travel between two processes on this machine, and how an owner process is started apart from the session that
starts it, is this module's alone. The upper modules depend on four names and two errors:

* :class:`LocalOwnerEndpoint` — the immutable address of one store's owner;
* :class:`LocalOwnerServerTransport` — ``mount(handlers)`` serves named doors, ``drain_and_close`` lets calls in flight
  finish, then takes the address away;
* :class:`LocalOwnerClientTransport` — ``call(door, payload, timeout_seconds)`` answers the door's reply;
* :class:`LocalOwnerLauncher` — ``launch(database_path, endpoint)`` starts an owner process that outlives its starter;
* :class:`OwnerUnreachable` — nothing answers at the endpoint (no owner, a stale address, a connection broken before
  the answer; ``sent_possibly`` says whether the request may have reached it), the one condition a client meets by
  launching an owner and asking again;
* :class:`OwnerRefused` — the owner answered with a refusal.

The adapters below are the only place that knows the platform. They stand on :mod:`lnservicepattern`'s proven local
socket ingress: an owner-only directory and socket (POSIX ``AF_UNIX`` ``0700``/``0600``, Windows
:class:`~lnservicepattern.windows_unix_socket.WindowsUnixSocket` under a private DACL), the socket path kept short —
``<runtime home>/direct/<sha256 of the resolved store directory, 16 hex>/owner.sock`` — so it stays under the
platform's ``sun_path`` bound (104 bytes on macOS), and a detached start (POSIX ``start_new_session``, Windows
``CREATE_NEW_PROCESS_GROUP | DETACHED_PROCESS``). A socket that is not this account's alone
(:class:`~lnservicepattern.local_socket_access.LocalSocketNotPrivate`) or a platform with no owner-only local socket
(:class:`~lnservicepattern.local_socket_access.LocalSocketPlatformUnsupported`) is raised as it is: it is never
«unreachable», never answered by a launch and never asked again. Another transport replaces the adapters here and
nothing above them changes.
"""

from __future__ import annotations

import hashlib
import logging
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Mapping, Optional, Protocol, Sequence

from lnservicepattern.credential_table import SCOPE_WRITE, CredentialTable, VerifiedSender
from lnservicepattern.local_service_host import LocalServiceHost
from lnservicepattern.local_socket_access import require_path_fits, require_private_directory
from lnservicepattern.service_client import ServiceCallRefused, ServiceClient, ServiceUnreachable
from lnservicepattern.service_definition import ServiceDefinition
from lnservicepattern.service_wire import REASON_DRAINING
from lnservicepattern.service_settings import (
    INGRESS_LOCAL_SOCKET,
    INTERACTION_REQUEST_REPLY,
    DoorSettings,
    IngressSettings,
    ServiceSettings,
)

logger = logging.getLogger(__name__)

# The transport's refusal while the owner's socket drains: the call reached no handler.
REASON_TRANSPORT_DRAINING = REASON_DRAINING

# Where the owners of this runtime area keep their addresses, under the runtime home (one directory per store).
DIRECT_OWNER_DIRECTORY_NAME = "direct"
OWNER_SOCKET_NAME = "owner.sock"
# The owner process's standard error, appended beside its socket (a detached process has no terminal).
OWNER_LOG_NAME = "owner.log"
# Hex digits of the store key — 16 keep the socket path short and two stores apart.
STORE_KEY_HEX = 16
OWNER_SERVICE_NAME = "ln-context-direct-owner"
# How long a closing owner lets calls in flight finish.
DRAIN_GRACE_SECONDS = 5.0
# The owner's entry module; the launcher starts it with this interpreter.
OWNER_MODULE = "lncontextservice.access.direct_owner_service"
# Windows: a process of its own group with no console, apart from the session that started it.
_WINDOWS_DETACHED = 0x00000200 | 0x00000008  # CREATE_NEW_PROCESS_GROUP | DETACHED_PROCESS

Handler = Callable[[Mapping[str, Any]], Any]


class OwnerUnreachable(Exception):
    """Nothing answered at the endpoint; ``sent_possibly`` is false when the request surely never reached an owner."""

    def __init__(self, message: str, *, sent_possibly: bool) -> None:
        super().__init__(message)
        self.sent_possibly = sent_possibly


class OwnerRefused(Exception):
    """The owner answered the call with a refusal; ``reason_tag`` and ``detail`` are its.

    :data:`REASON_TRANSPORT_DRAINING` is the transport's own refusal while the owner's socket drains: the call reached
    no handler, and a new owner takes the store once this one has gone.
    """

    def __init__(self, reason_tag: str, detail: str = "") -> None:
        super().__init__(f"{reason_tag}: {detail}" if detail else reason_tag)
        self.reason_tag = reason_tag
        self.detail = detail


@dataclass(frozen=True)
class LocalOwnerEndpoint:
    """The address of one store's owner: the store it stands for, its key and the transport's address."""

    store_directory: Path
    store_key: str
    address: Path

    @property
    def directory(self) -> Path:
        """The owner-only directory the address and the owner's log live in."""
        return self.address.parent

    @property
    def log_path(self) -> Path:
        return self.directory / OWNER_LOG_NAME


class LocalOwnerServerTransport(Protocol):
    def mount(self, handlers: Mapping[str, Handler]) -> None:
        """Serve each named door with its handler: one mapping in, the reply out."""
        ...

    def drain_and_close(self) -> None:
        """Refuse new calls, let calls in flight finish, take the address away."""
        ...


class LocalOwnerClientTransport(Protocol):
    def call(self, door: str, payload: Mapping[str, Any], timeout_seconds: float) -> Any:
        """The door's reply; :class:`OwnerUnreachable` or :class:`OwnerRefused`, and the platform's refusals as raised."""
        ...


class LocalOwnerLauncher(Protocol):
    def launch(self, database_path: str, endpoint: LocalOwnerEndpoint) -> None:
        """Start an owner process for the store that outlives the caller (a loser of the store lock ends by itself)."""
        ...


def store_key_of(store_directory: Path) -> str:
    """The short key of a store: the first hex digits of the SHA-256 of its resolved directory."""
    resolved = str(Path(store_directory).resolve())
    return hashlib.sha256(resolved.encode("utf-8")).hexdigest()[:STORE_KEY_HEX]


def endpoint_for(store_directory: Path, runtime_root: Path) -> LocalOwnerEndpoint:
    """The owner endpoint of the store in *store_directory* under the runtime home *runtime_root*.

    A path the platform's socket cannot carry is refused here (``ValueError`` naming its length), not shortened.
    """
    key = store_key_of(store_directory)
    address = Path(runtime_root) / DIRECT_OWNER_DIRECTORY_NAME / key / OWNER_SOCKET_NAME
    require_path_fits(address)
    return LocalOwnerEndpoint(Path(store_directory).resolve(), key, address)


# ---------------------------------------------------------------- the local socket adapters


def _owner_only_directory(directory: Path) -> None:
    """Create the endpoint's directory owner-only (and its parent), then check it is this account's alone."""
    if sys.platform == "win32":
        from lnservicepattern.windows_security import private_directory

        private_directory(directory)
    else:
        for place in (directory.parent, directory):
            try:
                place.mkdir(mode=0o700, parents=True)
            except FileExistsError:
                pass
    require_private_directory(directory)


class SocketServerTransport:
    """The owner side on the local socket ingress of :mod:`lnservicepattern` (an open local service, no credential)."""

    def __init__(self, endpoint: LocalOwnerEndpoint, grace_seconds: float = DRAIN_GRACE_SECONDS) -> None:
        self._endpoint = endpoint
        self._grace = grace_seconds
        self._host: Optional[LocalServiceHost] = None

    def mount(self, handlers: Mapping[str, Handler]) -> None:
        if self._host is not None:
            raise RuntimeError(f"the owner transport at {self._endpoint.address} is already mounted")
        _owner_only_directory(self._endpoint.directory)
        settings = ServiceSettings(
            OWNER_SERVICE_NAME,
            IngressSettings(INGRESS_LOCAL_SOCKET, OWNER_SERVICE_NAME, socket_path=self._endpoint.address),
            CredentialTable({}),
            tuple(DoorSettings(door, SCOPE_WRITE, INTERACTION_REQUEST_REPLY) for door in handlers),
            open_local=True,
        )
        bound = {door: _socket_handler(door, handler) for door, handler in handlers.items()}
        # One local service, without the network listener: the lightweight direct edition carries this.
        host = LocalServiceHost()
        # The caller holds the store lock: no other owner of this store lives, so a socket left at the path is stale.
        host.mount(ServiceDefinition(settings, request_reply_handlers=bound), previous_owner_fenced=True)
        self._host = host
        logger.info("direct owner transport mounted — %s (%d doors)", self._endpoint.address, len(bound))

    def drain_and_close(self) -> None:
        host, self._host = self._host, None
        if host is None:
            return
        left = host.drain(grace_seconds=self._grace)
        logger.info("direct owner transport closed — %s (calls left at close: %s)", self._endpoint.address, left)


def _socket_handler(door: str, handler: Handler) -> Callable[[VerifiedSender, Any], Any]:
    def handle(sender: VerifiedSender, payload: Any) -> Any:
        if not isinstance(payload, Mapping):
            return {"refused": "invalid_argument", "detail": f"{door} takes an object"}
        return handler(payload)

    return handle


class SocketClientTransport:
    """The client side on the same ingress; each call opens its own connection."""

    def __init__(self, endpoint: LocalOwnerEndpoint) -> None:
        self._endpoint = endpoint

    def call(self, door: str, payload: Mapping[str, Any], timeout_seconds: float) -> Any:
        client = ServiceClient(
            IngressSettings(INGRESS_LOCAL_SOCKET, OWNER_SERVICE_NAME, socket_path=self._endpoint.address), None,
            request_timeout_seconds=timeout_seconds)
        try:
            return client.call(door, dict(payload))
        except ServiceUnreachable as unreachable:
            # The ownership and platform refusals are not ServiceUnreachable: they pass through as they are.
            raise OwnerUnreachable(f"no owner answered at {self._endpoint.address}: {unreachable}",
                                   sent_possibly=unreachable.sent_possibly) from unreachable
        except ServiceCallRefused as refused:
            raise OwnerRefused(refused.reason_tag, str(refused.values.get("detail", ""))) from refused


class DetachedProcessLauncher:
    """Start ``python -m lncontextservice.access.direct_owner_service`` apart from the starting session.

    The owner runs with this interpreter and environment in *working_directory*, its standard input and output closed
    and its standard error appended to the endpoint's log. *idle_seconds* is passed on when given (a test's short
    idle); otherwise the owner keeps its own default.
    """

    def __init__(self, working_directory: Path, *, idle_seconds: Optional[float] = None,
                 extra_arguments: Sequence[str] = (), interpreter: str = sys.executable) -> None:
        self._cwd = Path(working_directory)
        self._idle = idle_seconds
        self._extra = tuple(extra_arguments)
        self._interpreter = interpreter

    def launch(self, database_path: str, endpoint: LocalOwnerEndpoint) -> None:
        from lncontextservice.surface.server_environment import process_environment

        _owner_only_directory(endpoint.directory)
        command = [self._interpreter, "-m", OWNER_MODULE, "--database", str(database_path),
                   "--socket", str(endpoint.address), *self._extra]
        if self._idle is not None:
            command += ["--idle-seconds", repr(float(self._idle))]
        detach: dict = ({"creationflags": _WINDOWS_DETACHED} if sys.platform == "win32"
                        else {"start_new_session": True})
        with open(endpoint.log_path, "ab") as log:
            process = subprocess.Popen(command, cwd=str(self._cwd), stdin=subprocess.DEVNULL,
                                       stdout=subprocess.DEVNULL, stderr=log, close_fds=True,
                                       env=dict(process_environment()), **detach)
        logger.info("direct owner launched — pid=%d store=%s socket=%s log=%s", process.pid, database_path,
                    endpoint.address, endpoint.log_path)


def default_server_transport(endpoint: LocalOwnerEndpoint) -> LocalOwnerServerTransport:
    return SocketServerTransport(endpoint)


def default_client_transport(endpoint: LocalOwnerEndpoint) -> LocalOwnerClientTransport:
    return SocketClientTransport(endpoint)


def default_launcher(working_directory: Path, *, idle_seconds: Optional[float] = None) -> LocalOwnerLauncher:
    return DetachedProcessLauncher(working_directory, idle_seconds=idle_seconds)


def environment_pid() -> int:
    """This process's id — what an owner reports in its status (kept here beside the other OS reads)."""
    return os.getpid()


__all__ = [
    "DIRECT_OWNER_DIRECTORY_NAME",
    "DetachedProcessLauncher",
    "LocalOwnerClientTransport",
    "LocalOwnerEndpoint",
    "LocalOwnerLauncher",
    "LocalOwnerServerTransport",
    "OWNER_LOG_NAME",
    "OWNER_SOCKET_NAME",
    "OwnerRefused",
    "OwnerUnreachable",
    "REASON_TRANSPORT_DRAINING",
    "SocketClientTransport",
    "SocketServerTransport",
    "default_client_transport",
    "default_launcher",
    "default_server_transport",
    "endpoint_for",
    "environment_pid",
    "store_key_of",
]
