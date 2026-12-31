"""The loopback names of an endpoint, the predicate on them, and the one open function every urllib request of this
repository goes through.

A loopback endpoint means «this machine». The places that decide on that meaning see the same set.

:func:`open_url_bypassing_proxy_if_loopback` opens a request to a loopback endpoint through an opener with an empty
  ``ProxyHandler``, so the environment's ``http_proxy`` never carries it off the machine; any other endpoint is opened
  through an opener that follows the environment's proxy settings. Neither follows a redirect: an HTTP 3xx answer is an
  ``HTTPError``, so nothing is sent to an address the settings do not name. Both take the TLS context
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

# What :func:`url_without_userinfo` says in the place of a URL it cannot take the userinfo out of.
UNPARSABLE_URL = "<unparsable url>"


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


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Follows no redirect: ``build_opener`` puts it in the place of the default handler, and the 3xx answer it leaves
    alone is raised as an ``HTTPError`` like any other refused status. It answers before the default handler parses the
    ``Location``, whose ``ValueError`` on a malformed address would read as a server that is not there."""

    def http_error_302(self, req: urllib.request.Request, fp: Any, code: int, msg: str, headers: Any) -> None:
        given = headers.get("Location", "") or headers.get("URI", "")
        logger.warning("%s answered HTTP %d with a redirect to %s, which is not followed: set the address of the server "
                       "itself", url_without_userinfo(req.full_url), code, url_without_userinfo(given))
        return None

    http_error_301 = http_error_303 = http_error_307 = http_error_308 = http_error_302


def open_url_bypassing_proxy_if_loopback(target: Union[str, urllib.request.Request], timeout: float, *,
                                         ssl_context: Optional[ssl.SSLContext] = None) -> Any:
    """Open *target* (a URL or a :class:`urllib.request.Request`) and return the response, as ``urlopen`` does.

    A loopback endpoint is opened with an empty ``ProxyHandler``; any other with the default one, which reads the
    environment's proxy settings at each call. An https endpoint is checked with *ssl_context* on either path, with
    Python's default context when it is ``None``. A redirect (HTTP 301, 302, 303, 307, 308) is not followed on either
    path and raises ``HTTPError`` with its status.
    Both are ``OpenerDirector.open`` underneath, so a failure raises the same exception types ``urlopen`` raises
    (``HTTPError``, ``URLError``, ``http.client.HTTPException``, ``OSError``, ``TimeoutError``, ``ValueError``) and
    each caller keeps its own classification of them. The chosen path is one debug line.
    """
    url = target.full_url if isinstance(target, urllib.request.Request) else target
    if is_loopback_endpoint(url):
        logger.debug("request to %s: loopback endpoint, opened without a proxy", url_without_userinfo(url))
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirectHandler(),
                                             urllib.request.HTTPSHandler(context=ssl_context))
        return opener.open(target, timeout=timeout)
    logger.debug("request to %s: not loopback, the environment's proxy settings apply", url_without_userinfo(url))
    opener = urllib.request.build_opener(_NoRedirectHandler(), urllib.request.HTTPSHandler(context=ssl_context))
    return opener.open(target, timeout=timeout)


def url_without_userinfo(url: str) -> str:
    """*url* as a log line or an error names it: scheme, host, port and path — never userinfo or a query.

    A URL whose userinfo may have been read as another part is :data:`UNPARSABLE_URL`, with nothing of it repeated: one
    with a line break, an ``@`` in the path (``http:/user:word@h/p``), a scheme but no host, or a port that is no port
    number (``http://user:wo/rd@h/p``). A relative path keeps its path.
    """
    if not url.strip() or "\r" in url or "\n" in url:
        return UNPARSABLE_URL
    try:
        parts = urlsplit(url.strip())
        parts.port  # noqa: B018 — reading it is what raises ValueError on a port that is not a number
    except ValueError:
        return UNPARSABLE_URL
    if (parts.scheme and not parts.netloc) or "@" in parts.path:
        return UNPARSABLE_URL
    return f"{parts.scheme}://{parts.netloc.rpartition('@')[2]}{parts.path}"


__all__ = ["LOOPBACK_HOSTS", "build_tls_context", "endpoint_host", "is_loopback_endpoint", "is_loopback_host",
           "open_url_bypassing_proxy_if_loopback", "url_without_userinfo"]
