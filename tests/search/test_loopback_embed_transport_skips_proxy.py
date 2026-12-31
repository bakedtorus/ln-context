"""loopback 접속처로 가는 임베딩 요청은 환경의 프록시를 쓰지 않는다.

무대: 환경의 프록시 변수를 모두 비우고 ``http_proxy`` 만 이 기계의 가짜 프록시 소켓에 세운다. 그 소켓은 받아들인
연결을 세고, 받은 요청에 가짜 ollama의 ``/api/embed`` 답을 돌려준다. 접속처 쪽도 같은 답을 하는 가짜 ollama다.

* loopback 접속처(127.0.0.1, localhost)로 :func:`ollama_embed_transport` 가 낸 요청은 접속처에 닿고 프록시는 0번
  연결을 받는다;
* 대조 1 — 같은 무대에서 기본 opener(``urllib.request.urlopen``)로 같은 loopback 접속처를 부르면 프록시가 연결을
  받는다. 이것이 서야 위의 0이 «이 무대가 새는 길을 잡는다»를 말한다;
* 대조 2 — loopback이 아닌 http 접속처는 지금처럼 프록시를 지난다(프록시가 그 접속처의 절대 URL로 요청을 받는다);

전송이 고른 길은 그 잎의 공개 open 함수가 고르고 로그로 남긴다. 두 길 모두 리디렉션을 따라가지 않는다는 시험은
``tests/lnportableio/test_loopback_tls_context.py`` 에 있다.
"""

from __future__ import annotations

import json
import logging
import threading
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Iterator, List, Tuple

import pytest

from lncontext.body.corpus_assembly import EMBED_CONTEXT_WINDOW_TOKENS
from lncontext.search.region_embedder import ollama_embed_transport

MODEL = "some-embedding:278m"
REMOTE_HOST = "embed.example.invalid"
_PROXY_VARIABLES = ("http_proxy", "HTTP_PROXY", "https_proxy", "HTTPS_PROXY", "all_proxy", "ALL_PROXY",
                    "no_proxy", "NO_PROXY")


class _CountingServer(ThreadingHTTPServer):
    """받아들인 연결을 세고 받은 요청의 경로를 적는 HTTP 서버 — 가짜 프록시와 가짜 ollama가 같이 쓴다."""

    daemon_threads = True

    def __init__(self) -> None:
        self.connections = 0
        self.paths: List[str] = []
        self.lock = threading.Lock()
        super().__init__(("127.0.0.1", 0), _EmbedAnswer)

    def get_request(self):  # type: ignore[no-untyped-def]
        accepted = super().get_request()
        with self.lock:
            self.connections += 1
        return accepted


class _EmbedAnswer(BaseHTTPRequestHandler):
    def do_POST(self) -> None:  # noqa: N802 — http.server의 이름
        body = self.rfile.read(int(self.headers["Content-Length"]))
        server = self.server
        assert isinstance(server, _CountingServer)
        with server.lock:
            server.paths.append(self.path)
        texts = json.loads(body)["input"]
        answer = json.dumps({"embeddings": [[1.0, float(len(text))] for text in texts]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(answer)))
        self.end_headers()
        self.wfile.write(answer)

    def log_message(self, *_: object) -> None:
        return None


def _serving() -> Tuple[_CountingServer, threading.Thread]:
    server = _CountingServer()
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread


@pytest.fixture
def stage(monkeypatch: pytest.MonkeyPatch) -> Iterator[Tuple[_CountingServer, _CountingServer]]:
    """(가짜 프록시, 가짜 ollama) — 환경의 프록시 변수는 ``http_proxy`` 하나만 그 프록시를 가리킨다."""
    proxy, proxy_thread = _serving()
    ollama, ollama_thread = _serving()
    for name in _PROXY_VARIABLES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("http_proxy", f"http://127.0.0.1:{proxy.server_address[1]}")
    # 대조가 부르는 urlopen은 처음 부를 때 기본 opener를 지어 두고, 그 ProxyHandler는 그때의 환경을 읽는다 — 무대마다 새로 짓게 한다.
    urllib.request.install_opener(None)
    try:
        yield proxy, ollama
    finally:
        urllib.request.install_opener(None)
        for server, thread in ((proxy, proxy_thread), (ollama, ollama_thread)):
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)


@pytest.mark.parametrize("name", ["127.0.0.1", "localhost"])
def test_a_loopback_endpoint_request_reaches_the_endpoint_and_never_the_proxy(stage, name: str) -> None:
    proxy, ollama = stage
    transport = ollama_embed_transport(f"http://{name}:{ollama.server_address[1]}", EMBED_CONTEXT_WINDOW_TOKENS, timeout=10.0)
    assert transport(MODEL, ["조각 하나", "둘"]) == [[1.0, 5.0], [1.0, 1.0]]
    assert ollama.paths == ["/api/embed"]
    assert proxy.connections == 0 and proxy.paths == []


def test_control_the_default_opener_sends_the_same_loopback_request_to_the_proxy(stage) -> None:
    """이 무대에서 기본 opener는 loopback 접속처도 프록시로 보낸다 — 위의 0이 측정이 되는 대조."""
    proxy, ollama = stage
    url = f"http://127.0.0.1:{ollama.server_address[1]}/api/embed"
    request = urllib.request.Request(url, data=json.dumps({"model": MODEL, "input": ["a"]}).encode(),
                                     headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=10.0) as answer:
        assert json.loads(answer.read()) == {"embeddings": [[1.0, 1.0]]}
    assert proxy.connections == 1 and proxy.paths == [url]
    assert ollama.connections == 0


def test_control_a_non_loopback_http_endpoint_still_goes_through_the_proxy(stage) -> None:
    proxy, ollama = stage
    endpoint = f"http://{REMOTE_HOST}:11434"
    assert ollama_embed_transport(endpoint, EMBED_CONTEXT_WINDOW_TOKENS, timeout=10.0)(MODEL, ["a"]) == [[1.0, 1.0]]
    assert proxy.connections == 1 and proxy.paths == [endpoint + "/api/embed"]
    assert ollama.connections == 0


def test_the_transport_logs_the_path_it_chose(stage, caplog: pytest.LogCaptureFixture) -> None:
    """고른 길은 요청을 여는 잎의 debug 로그 한 줄이다 — 요청마다, 연 주소와 함께."""
    proxy, ollama = stage
    loopback = f"http://127.0.0.1:{ollama.server_address[1]}"
    remote = f"http://{REMOTE_HOST}:11434"
    with caplog.at_level(logging.DEBUG, logger="lnportableio.loopback_endpoint"):
        ollama_embed_transport(loopback, EMBED_CONTEXT_WINDOW_TOKENS, timeout=10.0)(MODEL, ["a"])
        ollama_embed_transport(remote, EMBED_CONTEXT_WINDOW_TOKENS, timeout=10.0)(MODEL, ["a"])
    lines = [record.getMessage() for record in caplog.records
             if record.levelno == logging.DEBUG and record.name == "lnportableio.loopback_endpoint"]
    assert lines == [f"request to {loopback}/api/embed: loopback endpoint, opened without a proxy",
                     f"request to {remote}/api/embed: not loopback, the environment's proxy settings apply"]


def _url(host: str) -> str:
    return f"http://[{host}]:11434" if ":" in host else f"http://{host}:11434"
