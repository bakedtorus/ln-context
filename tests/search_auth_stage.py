"""search_auth_stage — a loopback embedding server and reranker that ask for an API key, over http or https.

:func:`search_server` runs one server that answers ollama's ``/api/embed`` and vLLM's ``/classify``. It keeps the headers
of every request, refuses a request whose key header is not the one it expects with the status the test sets, and can
answer every request, GET or POST, with a redirect of the status the test sets to another address. Over https it shows ``fixtures/tls/test_server.pem``, which
:data:`TEST_CA` signed and :data:`UNRELATED_CA` did not; the certificate names ``localhost`` and ``127.0.0.1``.
"""

from __future__ import annotations

import json
import ssl
import threading
from contextlib import contextmanager
from email.message import Message
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Iterator, List, Optional, Tuple
from urllib.parse import urlsplit

from lncontext.body.corpus_assembly import MEASURED_DIMENSION

TLS_FIXTURES = Path(__file__).resolve().parent / "fixtures" / "tls"
TEST_CA = str(TLS_FIXTURES / "test_ca.pem")
UNRELATED_CA = str(TLS_FIXTURES / "unrelated_ca.pem")
TEST_SERVER = str(TLS_FIXTURES / "test_server.pem")


class SearchServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, expected: Optional[Tuple[str, str]], refusal: int, tls: bool) -> None:
        super().__init__(("127.0.0.1", 0), _Answer)
        self.expected = expected
        self.refusal = refusal
        self.redirect_to: Optional[str] = None
        self.redirect_status = 302
        self.seen: List[Tuple[str, Message]] = []
        self.scheme = "https" if tls else "http"
        if tls:
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.load_cert_chain(TEST_SERVER)
            self.socket = context.wrap_socket(self.socket, server_side=True)

    @property
    def url(self) -> str:
        return f"{self.scheme}://127.0.0.1:{self.server_address[1]}"

    def handle_error(self, request: Any, client_address: Any) -> None:
        """A client that refuses the certificate leaves during the handshake; that is the case under test."""


class _Answer(BaseHTTPRequestHandler):
    server: SearchServer

    def do_GET(self) -> None:  # noqa: N802 — the name http.server calls
        self.server.seen.append((self.path, self.headers))
        if not self._redirected():
            self._say(200, {"embeddings": []})

    def do_POST(self) -> None:  # noqa: N802
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.seen.append((self.path, self.headers))
        if self._redirected():
            return
        if self.server.expected is not None and self.headers[self.server.expected[0]] != self.server.expected[1]:
            self._say(self.server.refusal, {"error": "refused"})
        elif self.path == "/classify":
            self._say(200, {"data": [{"probs": [1.0]}]})
        else:
            self._say(200, {"embeddings": [[1.0] + [0.0] * (MEASURED_DIMENSION - 1) for _ in body["input"]]})

    def _redirected(self) -> bool:
        if self.server.redirect_to is None:
            return False
        self.send_response(self.server.redirect_status)
        # A proxy is asked for the whole URL; the path alone is what moves to the other address.
        self.send_header("Location", self.server.redirect_to + urlsplit(self.path).path)
        self.send_header("Content-Length", "0")
        self.end_headers()
        return True

    def _say(self, status: int, document: Any) -> None:
        raw = json.dumps(document).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, *_: object) -> None:
        return None


@contextmanager
def search_server(expected: Optional[Tuple[str, str]] = None, *, refusal: int = 401,
                  tls: bool = False) -> Iterator[SearchServer]:
    """A running :class:`SearchServer`; *expected* is the header and the value a request must carry."""
    server = SearchServer(expected, refusal, tls)
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


__all__ = ["SearchServer", "TEST_CA", "TEST_SERVER", "UNRELATED_CA", "search_server"]
