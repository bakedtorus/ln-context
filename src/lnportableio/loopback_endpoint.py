"""The loopback names of an endpoint, the predicate on them, and the one open function every urllib request of this
repository goes through.

A loopback endpoint means «this machine». The places that decide on that meaning see the same set.

:func:`open_url_bypassing_proxy_if_loopback` opens a request to a loopback endpoint through an opener with an empty
  ``ProxyHandler``, so the environment's ``http_proxy`` never carries it off the machine; any other endpoint is opened
  by ``urllib.request.urlopen`` as before and follows the environment's proxy settings. The
  embedding transport, the reranker's request and the managed embedding runtime's status read all open through it, and no
  other module under ``src`` calls ``urllib.request.urlopen``.

Module boundary: a leaf of the standard library, every value an explicit argument; nothing here imports
anything of this repository.
"""

from __future__ import annotations

import logging
import urllib.request
from typing import Any, Union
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


def open_url_bypassing_proxy_if_loopback(target: Union[str, urllib.request.Request], timeout: float) -> Any:
    """Open *target* (a URL or a :class:`urllib.request.Request`) and return the response, as ``urlopen`` does.

    A loopback endpoint is opened by ``build_opener(ProxyHandler({})).open``; any other by ``urllib.request.urlopen``,
    read when called, so its proxy settings and behaviour are the ones the environment gives.
    Both are ``OpenerDirector.open`` underneath, so a failure raises the same exception types ``urlopen`` raises
    (``HTTPError``, ``URLError``, ``http.client.HTTPException``, ``OSError``, ``TimeoutError``, ``ValueError``) and
    each caller keeps its own classification of them. The chosen path is one debug line.
    """
    url = target.full_url if isinstance(target, urllib.request.Request) else target
    if is_loopback_endpoint(url):
        logger.debug("request to %s: loopback endpoint, opened without a proxy", _logged_url(url))
        return urllib.request.build_opener(urllib.request.ProxyHandler({})).open(target, timeout=timeout)
    logger.debug("request to %s: not loopback, the environment's proxy settings apply", _logged_url(url))
    return urllib.request.urlopen(target, timeout=timeout)


def _logged_url(url: str) -> str:
    """*url* as the debug line names it: scheme, host, port and path — never userinfo or a query."""
    try:
        parts = urlsplit(url.strip())
    except ValueError:
        return "<unparsable url>"
    return f"{parts.scheme}://{parts.netloc.rpartition('@')[2]}{parts.path}"


__all__ = ["LOOPBACK_HOSTS", "endpoint_host", "is_loopback_endpoint", "is_loopback_host",
           "open_url_bypassing_proxy_if_loopback"]
