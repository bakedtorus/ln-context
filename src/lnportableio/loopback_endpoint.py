"""The loopback names of an endpoint, the predicate on them, and the one open function every urllib request of this
repository goes through.

A loopback endpoint means «this machine». The places that decide on that meaning see the same set.

:func:`open_url_bypassing_proxy_if_loopback` opens a request to a loopback endpoint through an opener with an empty
  ``ProxyHandler``, so the environment's ``http_proxy`` never carries it off the machine; any other endpoint is opened
  by ``urllib.request.urlopen`` as before and follows the environment's proxy settings. Both take the TLS context
  :func:`build_tls_context` makes of a CA bundle; without one Python's default context checks against the system's CAs.
  No path here turns the certificate or the host name check off. The
  embedding transport, the reranker's request and the managed embedding runtime's status read all open through it, and no
  other module under ``src`` calls ``urllib.request.urlopen``.

Module boundary: a leaf of the standard library, every value an explicit argument; nothing here imports
anything of this repository.
"""

from __future__ import annotations

import logging
import ssl
import urllib.request
from typing import Any, Optional, Union
from urllib.parse import urlsplit

logger = logging.getLogger(__name__)

# The loopback host names, compared with an endpoint's host as urlsplit lowers it.
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "::1", "localhost"})


def is_loopback_host(host: str | None) -> bool:
    """Whether *host* (an endpoint's host name as :func:`urllib.parse.urlsplit` gives it) names this machine."""
    return host is not None and host.lower() in LOOPBACK_HOSTS


def endpoint_host(endpoint: str) -> str | None:
    """The host name of *endpoint*, lowered; ``None`` when it has none or it does not parse."""
    try:
        return urlsplit(endpoint.strip()).hostname
    except ValueError:
        return None


def is_loopback_endpoint(endpoint: str) -> bool:
    """Whether the host of *endpoint* (a URL such as ``http://127.0.0.1:11434``) is a loopback name."""
    return is_loopback_host(endpoint_host(endpoint))


def build_tls_context(ca_bundle: Optional[str]) -> Optional[ssl.SSLContext]:
    """The TLS context that trusts the CAs of the PEM file *ca_bundle* and no others; ``None`` without a bundle, which
    leaves the default context and the system's CAs.

    A file that is missing, unreadable or holds no certificate is a :class:`ValueError` naming the file and the remedy.
    """
    if ca_bundle is None:
        return None
    try:
        return ssl.create_default_context(cafile=ca_bundle)
    except OSError as refused:  # FileNotFoundError and ssl.SSLError are OSErrors
        raise ValueError(f"the CA bundle {ca_bundle} cannot be used ({type(refused).__name__}: {refused}): check that "
                         "the file exists, is readable and holds the CA certificates in PEM form "
                         "(-----BEGIN CERTIFICATE-----)") from refused


def open_url_bypassing_proxy_if_loopback(target: Union[str, urllib.request.Request], timeout: float, *,
                                         ssl_context: Optional[ssl.SSLContext] = None) -> Any:
    """Open *target* (a URL or a :class:`urllib.request.Request`) and return the response, as ``urlopen`` does.

    A loopback endpoint is opened by ``build_opener(ProxyHandler({})).open``; any other by ``urllib.request.urlopen``,
    read when called, so its proxy settings and behaviour are the ones the environment gives. An https endpoint is
    checked with *ssl_context* on either path, with Python's default context when it is ``None``.
    Both are ``OpenerDirector.open`` underneath, so a failure raises the same exception types ``urlopen`` raises
    (``HTTPError``, ``URLError``, ``http.client.HTTPException``, ``OSError``, ``TimeoutError``, ``ValueError``) and
    each caller keeps its own classification of them. The chosen path is one debug line.
    """
    url = target.full_url if isinstance(target, urllib.request.Request) else target
    if is_loopback_endpoint(url):
        logger.debug("request to %s: loopback endpoint, opened without a proxy", url_without_userinfo(url))
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}),
                                             urllib.request.HTTPSHandler(context=ssl_context))
        return opener.open(target, timeout=timeout)
    logger.debug("request to %s: not loopback, the environment's proxy settings apply", url_without_userinfo(url))
    if ssl_context is None:
        return urllib.request.urlopen(target, timeout=timeout)
    return urllib.request.urlopen(target, timeout=timeout, context=ssl_context)


def url_without_userinfo(url: str) -> str:
    """*url* as a log line or an error names it: scheme, host, port and path — never userinfo or a query."""
    try:
        parts = urlsplit(url.strip())
    except ValueError:
        return "<unparsable url>"
    return f"{parts.scheme}://{parts.netloc.rpartition('@')[2]}{parts.path}"


__all__ = ["LOOPBACK_HOSTS", "build_tls_context", "endpoint_host", "is_loopback_endpoint", "is_loopback_host",
           "open_url_bypassing_proxy_if_loopback", "url_without_userinfo"]
