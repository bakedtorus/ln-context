"""EndpointConnection — how one search server (the embedding server or the reranker) is reached: its address, the API key
and the header that carries it, the CA bundle its certificate is checked against, and where these were configured.

The opener resolves the settings and hands the value over; the transports only read it. A transport also takes a plain
address, which :func:`as_connection` reads as a connection without a key or a bundle.

The API key never leaves this value but in the request header: ``repr`` and ``str`` mask it, and the texts built here
(:func:`refused_credentials_text`, :func:`untrusted_certificate_hint`) name the settings to check, never a value.
:func:`open_authenticated` puts the header on the request as an unredirected one: the opener follows no redirect,
and were one followed, ``urllib`` would still not carry the key to another address.

Module boundary: :mod:`lnportableio` and the standard library; no settings file and no environment is read here.
"""

from __future__ import annotations

import re
import ssl
import urllib.request
from dataclasses import dataclass
from typing import Any, Dict, Optional, Union

from lnportableio.loopback_endpoint import (
    build_tls_context,
    open_url_bypassing_proxy_if_loopback,
    url_without_userinfo,
)

# What the HTTP statuses of refused credentials are: no valid key (401), a key without the right (403).
REFUSED_CREDENTIALS_STATUSES = frozenset({401, 403})

MASKED_KEY = "***"
# Printable ASCII on one line. Anything else http.client would refuse with an error that spells the header value out.
_SENDABLE_KEY = re.compile(r"[\x21-\x7e](?:[\x20-\x7e]*[\x21-\x7e])?")


def is_sendable_api_key(api_key: str) -> bool:
    """Whether *api_key* can stand in an HTTP header: printable ASCII, one line, no blank at either end."""
    return _SENDABLE_KEY.fullmatch(api_key) is not None


@dataclass(frozen=True, repr=False)
class EndpointConnection:
    """The connection of one search server; two are equal when every field is, the API key included."""

    host: str
    api_key: Optional[str] = None
    # The header that carries the key as it is; None sends ``Authorization: Bearer <key>``.
    api_key_header: Optional[str] = None
    # A PEM file of the CAs that may sign the server's certificate; None checks against the system's CAs.
    ca_bundle: Optional[str] = None
    # Where the values were configured, as an error names it (a file, or an entry of a file).
    config_source: str = ""

    def __post_init__(self) -> None:
        if self.api_key is not None and not is_sendable_api_key(self.api_key):
            raise ValueError("the API key cannot be sent in an HTTP header: it must be one line of printable ASCII "
                             f"(configured in {self.source_text()})")

    def __repr__(self) -> str:
        key = None if self.api_key is None else MASKED_KEY
        return (f"EndpointConnection(host={url_without_userinfo(self.host)!r}, api_key={key!r}, "
                f"api_key_header={self.api_key_header!r}, ca_bundle={self.ca_bundle!r}, "
                f"config_source={self.config_source!r})")

    def source_text(self) -> str:
        """Where to look, as an error says it."""
        return self.config_source or "the search settings"


# What a transport takes: a whole connection, or an address alone.
Endpoint = Union[str, EndpointConnection]


def as_connection(endpoint: Endpoint) -> EndpointConnection:
    """*endpoint* as a connection; an address alone has no key and no bundle."""
    return endpoint if isinstance(endpoint, EndpointConnection) else EndpointConnection(endpoint)


def auth_headers(connection: EndpointConnection) -> Dict[str, str]:
    """The header that carries the key of *connection*; empty without a key."""
    if connection.api_key is None:
        return {}
    if connection.api_key_header is None:
        return {"Authorization": f"Bearer {connection.api_key}"}
    return {connection.api_key_header: connection.api_key}


def tls_context_of(connection: EndpointConnection, prefix: str) -> Optional[ssl.SSLContext]:
    """The TLS context of the CA bundle *connection* names (:func:`~lnportableio.loopback_endpoint.build_tls_context`);
    an unusable bundle is a :class:`ValueError` naming the file, the setting (*prefix* is ``embed`` or ``rerank``) and
    its place."""
    try:
        return build_tls_context(connection.ca_bundle)
    except ValueError as refused:
        raise ValueError(f"{refused}; it is {prefix}_ca_bundle in {connection.source_text()}") from refused


def open_authenticated(request: urllib.request.Request, connection: EndpointConnection, timeout: float,
                       ssl_context: Optional[ssl.SSLContext]) -> Any:
    """Open *request* with the key of *connection* and return the response; a redirect does not carry the key on."""
    for name, value in auth_headers(connection).items():
        request.add_unredirected_header(name, value)
    if ssl_context is None:
        return open_url_bypassing_proxy_if_loopback(request, timeout=timeout)
    return open_url_bypassing_proxy_if_loopback(request, timeout=timeout, ssl_context=ssl_context)


def refused_credentials_text(server: str, url: str, status: int, connection: EndpointConnection, prefix: str) -> str:
    """What to say when *server* answered *status* (401 or 403); *prefix* is ``embed`` or ``rerank``, the settings'."""
    sent = "refused the API key" if connection.api_key is not None else "asks for an API key and none is set"
    return (f"{server} at {url_without_userinfo(url)} {sent} (HTTP {status}). Check {prefix}_api_key_env or "
            f"{prefix}_api_key_file, and {prefix}_api_key_header, in {connection.source_text()}.")


def untrusted_certificate_hint(reason: object, connection: EndpointConnection, prefix: str) -> str:
    """The sentence to add when *reason* is a certificate that did not verify; empty for every other failure."""
    if not isinstance(reason, ssl.SSLCertVerificationError):
        return ""
    if connection.ca_bundle is None:
        return (f" The server's certificate is not signed by a CA this machine trusts: set {prefix}_ca_bundle in "
                f"{connection.source_text()} to the PEM file of its CA.")
    return (f" The server's certificate did not verify against {connection.ca_bundle} ({prefix}_ca_bundle in "
            f"{connection.source_text()}): check that the file holds its CA and that the address is a name the "
            "certificate carries.")


__all__ = ["Endpoint", "EndpointConnection", "MASKED_KEY", "REFUSED_CREDENTIALS_STATUSES", "as_connection",
           "auth_headers", "is_sendable_api_key", "open_authenticated", "refused_credentials_text",
           "tls_context_of", "untrusted_certificate_hint"]
