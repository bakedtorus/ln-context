"""The settings a hosted service gives the standard patterns.

A service supplies, per ingress, its kind and address, a route name, a credential source with its scope table, and
the list of its doors with each door's required scope and interaction pattern. The ingress pattern opens what these
values describe; the service writes no listener, authentication or resend code of its own.

Every value is checked when it is built. A wrong shape is refused with :class:`ServiceSettingsError` naming the field,
never read as a default: an unknown ingress kind, a non-loopback network address without either TLS or the explicit
plain-HTTP allowance, an empty credential source, two doors with one name, a durable door without durable settings.
The local socket kind is an owner-only socket, and the network kind describes an authenticated HTTP ingress
(loopback by default, LAN only with the plain-HTTP allowance or TLS, Bearer credential, binding header and Origin
checked before any handler). The differences between those two are the fields below, not two code paths in a service.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from lnservicepattern.credential_table import SCOPE_TOKENS, CredentialTable, CredentialTableReadAtEachRequest

INGRESS_LOCAL_SOCKET = "local_socket"
INGRESS_NETWORK_HTTP = "network_http"
INGRESS_KINDS = (INGRESS_LOCAL_SOCKET, INGRESS_NETWORK_HTTP)

INTERACTION_REQUEST_REPLY = "request_reply"
INTERACTION_DURABLE_MESSAGE = "durable_message"
INTERACTIONS = (INTERACTION_REQUEST_REPLY, INTERACTION_DURABLE_MESSAGE)

LOOPBACK_HOSTS = frozenset({"127.0.0.1", "::1", "localhost"})
# One origin a browser sends: no wildcard, path or trailing slash.
_CORS_ORIGIN = re.compile(r"https?://(\[[0-9A-Fa-f:.]+\]|[A-Za-z0-9.-]+)(:[0-9]{1,5})?")
# The binding header a network ingress checks when the service names a binding; a service whose clients already send
# another header name sets ``binding_header``.
DEFAULT_BINDING_HEADER = "Ln-Service-Binding"

# How long an ingress's close waits for each of its threads (an accept loop, a connection, a server loop) to end; one
# that does not end in it is left to the process and said in the log.
INGRESS_THREAD_JOIN_SECONDS = 5.0


class ServiceSettingsError(ValueError):
    """A service's settings are malformed; the message names the field and the value refused."""


def _name(value: object, field_name: str) -> str:
    if not isinstance(value, str) or not value or "/" in value or value.strip() != value:
        raise ServiceSettingsError(f"{field_name} has to be a non-empty name without '/' or edge spaces, got {value!r}")
    return value


def _positive_seconds(value: object, field_name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
        raise ServiceSettingsError(f"{field_name} has to be a finite positive number of seconds, got {value!r}")
    return float(value)


def _positive_int(value: object, field_name: str) -> int:
    if type(value) is not int or value < 1:
        raise ServiceSettingsError(f"{field_name} has to be a positive integer, got {value!r}")
    return value


@dataclass(frozen=True)
class IngressSettings:
    """Where and how one service is reached — the server side and the client side read the same value.

    ``local_socket`` needs ``socket_path``; ``network_http`` needs ``host`` and ``port`` (port 0 asks the system for a
    free port, which the mounted listener then reports). ``route_name`` is the service's path on a network listener
    (``/<route_name>/<door>``) and its name on a local socket.
    """

    kind: str
    route_name: str
    socket_path: Path | None = None
    host: str | None = None
    port: int | None = None
    allow_plain_http: bool = False
    tls_certfile: str | None = None
    tls_keyfile: str | None = None
    binding_id: str | None = None
    binding_header: str = DEFAULT_BINDING_HEADER
    allowed_origins: tuple[str, ...] = ()
    # a browser page of the same listener may call its doors — an Origin equal to the request's own
    # scheme, Host and port is accepted beside the listed and loopback ones; the bearer credential is judged apart.
    allow_same_origin: bool = False
    # a browser page of another origin calls the doors with fetch; an Origin listed here is accepted, and
    # every answer to it — and the OPTIONS preflight — carries the CORS allow headers.
    cors_origins: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.kind not in INGRESS_KINDS:
            raise ServiceSettingsError(f"ingress kind has to be one of {INGRESS_KINDS}, got {self.kind!r}")
        _name(self.route_name, "route_name")
        if self.kind == INGRESS_LOCAL_SOCKET:
            if not isinstance(self.socket_path, Path) or not self.socket_path.is_absolute():
                raise ServiceSettingsError(f"a local_socket ingress needs an absolute socket_path, got {self.socket_path!r}")
            if self.host is not None or self.port is not None:
                raise ServiceSettingsError("a local_socket ingress takes no host or port")
            if self.cors_origins != ():
                raise ServiceSettingsError("a local_socket ingress takes no cors_origins; a browser does not reach it")
            return
        if not isinstance(self.host, str) or not self.host:
            raise ServiceSettingsError(f"a network_http ingress needs a host, got {self.host!r}")
        if type(self.port) is not int or not 0 <= self.port <= 65535:
            raise ServiceSettingsError(f"a network_http ingress needs a port in 0..65535, got {self.port!r}")
        if self.socket_path is not None:
            raise ServiceSettingsError("a network_http ingress takes no socket_path")
        if (self.tls_certfile is None) != (self.tls_keyfile is None):
            raise ServiceSettingsError("tls_certfile and tls_keyfile are given together or not at all")
        if not self.is_loopback() and not self.allow_plain_http and self.tls_certfile is None:
            raise ServiceSettingsError(
                f"host {self.host!r} is not loopback; a network ingress there needs tls_certfile+tls_keyfile or the "
                "explicit allow_plain_http (a host-only network guarded by the bearer credential alone)")
        if self.binding_id is not None:
            _name(self.binding_id, "binding_id")
        if not isinstance(self.binding_header, str) or not self.binding_header:
            raise ServiceSettingsError(f"binding_header has to be a header name, got {self.binding_header!r}")
        if not isinstance(self.allowed_origins, tuple) or any(not isinstance(o, str) for o in self.allowed_origins):
            raise ServiceSettingsError("allowed_origins has to be a tuple of origin strings")
        if not isinstance(self.allow_same_origin, bool):
            raise ServiceSettingsError(f"allow_same_origin has to be true or false, got {self.allow_same_origin!r}")
        if not isinstance(self.cors_origins, tuple):
            raise ServiceSettingsError("cors_origins has to be a tuple of origin strings")
        for origin in self.cors_origins:
            if not isinstance(origin, str) or not _CORS_ORIGIN.fullmatch(origin):
                raise ServiceSettingsError(f"a cors origin is scheme://host or scheme://host:port with scheme http or "
                                           f"https, no path and no trailing /; got {origin!r}")

    def is_loopback(self) -> bool:
        return self.host in LOOPBACK_HOSTS

    def uses_tls(self) -> bool:
        return self.tls_certfile is not None

    def listener_key(self) -> tuple[str, ...]:
        """The place a listener holds: the socket file, or the host and port (the route is not part of it)."""
        if self.kind == INGRESS_LOCAL_SOCKET:
            assert self.socket_path is not None
            return (INGRESS_LOCAL_SOCKET, str(self.socket_path.resolve(strict=False)))
        return (INGRESS_NETWORK_HTTP, str(self.host), str(self.port))

    def listener_terms(self) -> tuple[object, ...]:
        """What every service sharing one network listener has to agree on: the transport security of the socket."""
        return (self.allow_plain_http, self.tls_certfile, self.tls_keyfile)


@dataclass(frozen=True)
class DoorSettings:
    """One door: its name, the scope a credential needs to call it, and its interaction pattern.

    *max_body_bytes* is the largest request body the network listener reads for this door (the web chat's
    upload); ``None`` keeps the listener's own bound. *max_body_bytes_now* is that bound asked at each request instead
    (a setting edited while the listener runs) — one of the two at most; :meth:`body_limit`
    answers whichever stands."""

    name: str
    required_scope: str
    interaction: str
    max_body_bytes: int | None = None
    max_body_bytes_now: Callable[[], int] | None = field(default=None, compare=False)

    def body_limit(self) -> int | None:
        """The largest body this door takes now: the function's answer, else the fixed bound, else ``None``. A
        function that answers no positive integer is :class:`ServiceSettingsError` — the caller refuses the request."""
        if self.max_body_bytes_now is None:
            return self.max_body_bytes
        limit = self.max_body_bytes_now()
        if type(limit) is not int or limit < 1:
            raise ServiceSettingsError(f"door {self.name!r} max_body_bytes_now answered {limit!r}, not a positive "
                                       "integer")
        return limit

    def __post_init__(self) -> None:
        _name(self.name, "door name")
        if self.max_body_bytes is not None and (type(self.max_body_bytes) is not int or self.max_body_bytes < 1):
            raise ServiceSettingsError(f"door {self.name!r} max_body_bytes has to be a positive integer or None, "
                                       f"got {self.max_body_bytes!r}")
        if self.max_body_bytes_now is not None and (self.max_body_bytes is not None
                                                    or not callable(self.max_body_bytes_now)):
            raise ServiceSettingsError(f"door {self.name!r} takes max_body_bytes or a callable max_body_bytes_now, "
                                       "not both")
        if self.required_scope not in SCOPE_TOKENS:
            raise ServiceSettingsError(f"door {self.name!r} required_scope has to be one of {SCOPE_TOKENS}, "
                                       f"got {self.required_scope!r}")
        if self.interaction not in INTERACTIONS:
            raise ServiceSettingsError(f"door {self.name!r} interaction has to be one of {INTERACTIONS}, "
                                       f"got {self.interaction!r}")


@dataclass(frozen=True)
class DurableMessageSettings:
    """The operating values of one service's durable message pattern.

    ``ledger_path`` is the lnmpmc ledger file the pattern publishes to and claims from. ``reply_wait_seconds`` bounds how
    long one connection waits for the reply before answering «accepted, processing». A message whose handler raised is
    retried ``max_attempts`` times ``retry_backoff_seconds`` apart and then becomes a dead letter whose reply is
    «processing failed». A request id lives ``message_identity_retention_seconds`` from its first send; its reply is
    retired with its identity, every ``identity_retirement_interval_seconds``.
    """

    ledger_path: Path
    message_identity_retention_seconds: float
    reply_wait_seconds: float
    max_attempts: int
    retry_backoff_seconds: float
    claim_timeout_seconds: float
    identity_retirement_interval_seconds: float
    max_messages: int
    max_payload_bytes: int
    max_pending_messages: int

    def __post_init__(self) -> None:
        if not isinstance(self.ledger_path, Path) or not self.ledger_path.is_absolute():
            raise ServiceSettingsError(f"ledger_path has to be an absolute path, got {self.ledger_path!r}")
        for field_name in ("message_identity_retention_seconds", "reply_wait_seconds", "claim_timeout_seconds",
                           "identity_retirement_interval_seconds"):
            _positive_seconds(getattr(self, field_name), field_name)
        backoff = self.retry_backoff_seconds
        if isinstance(backoff, bool) or not isinstance(backoff, (int, float)) or not math.isfinite(backoff) or backoff < 0:
            raise ServiceSettingsError(f"retry_backoff_seconds has to be a finite non-negative number, got {backoff!r}")
        for field_name in ("max_attempts", "max_messages", "max_payload_bytes", "max_pending_messages"):
            _positive_int(getattr(self, field_name), field_name)


@dataclass(frozen=True)
class ServiceSettings:
    """Everything the patterns need to stand one service up, apart from its handlers."""

    service_name: str
    ingress: IngressSettings
    credentials: CredentialTable | CredentialTableReadAtEachRequest
    doors: tuple[DoorSettings, ...]
    durable: DurableMessageSettings | None = None
    # every sender of this service is issued while it runs (the mount's issued table), so an empty
    # table of settings credentials is its declared source rather than a missing one.
    credentials_issued_at_run: bool = False
    # an open local ingress takes door frames without an authenticate frame; the owner-only socket is
    # its gate and every such frame's sender is OPEN_LOCAL_SENDER. Only the local socket kind may be open.
    open_local: bool = False

    def __post_init__(self) -> None:
        _name(self.service_name, "service_name")
        if not isinstance(self.ingress, IngressSettings):
            raise ServiceSettingsError("ingress has to be an IngressSettings value")
        if not isinstance(self.credentials, (CredentialTable, CredentialTableReadAtEachRequest)):
            raise ServiceSettingsError(f"service {self.service_name!r} credentials have to be a CredentialTable")
        if not isinstance(self.credentials_issued_at_run, bool):
            raise ServiceSettingsError(f"credentials_issued_at_run has to be true or false, got "
                                       f"{self.credentials_issued_at_run!r}")
        if not isinstance(self.open_local, bool):
            raise ServiceSettingsError(f"open_local has to be true or false, got {self.open_local!r}")
        if self.open_local and self.ingress.kind != INGRESS_LOCAL_SOCKET:
            raise ServiceSettingsError(f"service {self.service_name!r} is open_local but its ingress is "
                                       f"{self.ingress.kind!r}: only a local socket, owner-only, may be open")
        if not len(self.credentials) and not self.credentials_issued_at_run and not self.open_local:
            raise ServiceSettingsError(f"service {self.service_name!r} has no credential source: an ingress without "
                                       "credentials would let nobody in or everybody in")
        if not isinstance(self.doors, tuple) or not self.doors or any(not isinstance(d, DoorSettings) for d in self.doors):
            raise ServiceSettingsError(f"service {self.service_name!r} needs a non-empty tuple of DoorSettings")
        names = [door.name for door in self.doors]
        repeated = sorted({name for name in names if names.count(name) > 1})
        if repeated:
            raise ServiceSettingsError(f"service {self.service_name!r} names doors twice: {repeated}")
        durable_doors = [d.name for d in self.doors if d.interaction == INTERACTION_DURABLE_MESSAGE]
        if durable_doors and self.durable is None:
            raise ServiceSettingsError(f"service {self.service_name!r} has durable doors {durable_doors} but no "
                                       "durable message settings")

    def door(self, name: str) -> DoorSettings | None:
        for door in self.doors:
            if door.name == name:
                return door
        return None


__all__ = [
    "DEFAULT_BINDING_HEADER",
    "INGRESS_KINDS",
    "INGRESS_THREAD_JOIN_SECONDS",
    "INGRESS_LOCAL_SOCKET",
    "INGRESS_NETWORK_HTTP",
    "INTERACTIONS",
    "INTERACTION_DURABLE_MESSAGE",
    "INTERACTION_REQUEST_REPLY",
    "LOOPBACK_HOSTS",
    "DoorSettings",
    "DurableMessageSettings",
    "IngressSettings",
    "ServiceSettings",
    "ServiceSettingsError",
]
