"""임베딩 transport가 모델의 창을 요청마다 싣는다.

ollama는 임베딩 입력을 한 batch에 다 넣어야 하므로 ``num_batch`` 기본값이 곧 창이 되고, 싣지 않으면 그 뒤를
말없이 잘라 버린다. 그래서 transport는 ``options`` 의 ``num_ctx``·``num_batch`` 로 창을 싣는다.

* 이 기계의 받는 쪽 하나에 실 HTTP 경로로 보내, 받은 요청 본문의 ``options`` 두 칸이 창 값인지 본다.
* 창이 0이거나 정수가 아니면 짓는 자리에서 거절된다 — 방어가 막는 입력을 시험이 직접 넣는다.
* src에서 transport를 짓는 자리는 모두 정본 상수를 넘긴다 — 다른 수를 적는 자리가 생기면 게이트가 떨어진다.
"""

from __future__ import annotations

import ast
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Iterator, List, Tuple

import pytest

from lncontext.body.corpus_assembly import EMBED_CONTEXT_WINDOW_TOKENS
from lncontext.search.region_embedder import ollama_embed_transport

SRC = Path(__file__).resolve().parents[2] / "src"


def _handler(bodies: List[dict]):
    class Embed(BaseHTTPRequestHandler):
        def do_POST(self) -> None:  # noqa: N802 — http.server의 이름
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            bodies.append(body)
            answer = json.dumps({"embeddings": [[1.0, 0.0] for _ in body["input"]]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(answer)))
            self.end_headers()
            self.wfile.write(answer)

        def log_message(self, *_: object) -> None:
            return None

    return Embed


@pytest.fixture
def receiver() -> Iterator[Tuple[str, List[dict]]]:
    bodies: List[dict] = []
    server = ThreadingHTTPServer(("127.0.0.1", 0), _handler(bodies))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}", bodies
    finally:
        server.shutdown()
        server.server_close()


def test_the_request_carries_the_window_as_num_ctx_and_num_batch(receiver: Tuple[str, List[dict]]) -> None:
    host, bodies = receiver
    vectors = ollama_embed_transport(host, EMBED_CONTEXT_WINDOW_TOKENS, timeout=10.0)("model-x", ["가", "나"])
    assert vectors == [[1.0, 0.0], [1.0, 0.0]]
    assert len(bodies) == 1
    assert bodies[0]["options"] == {"num_ctx": EMBED_CONTEXT_WINDOW_TOKENS, "num_batch": EMBED_CONTEXT_WINDOW_TOKENS}
    assert bodies[0]["truncate"] is True
    assert bodies[0]["input"] == ["가", "나"]


def test_the_window_is_8192_tokens() -> None:
    assert EMBED_CONTEXT_WINDOW_TOKENS == 8192


@pytest.mark.parametrize("window", [0, -1, "8192", 8192.0, True])
def test_a_window_that_is_not_a_positive_integer_is_refused_where_the_transport_is_built(window: object) -> None:
    with pytest.raises(ValueError, match="context_window_tokens must be a positive integer"):
        ollama_embed_transport("http://127.0.0.1:1", window)  # type: ignore[arg-type]


def test_every_src_transport_is_built_with_the_canonical_window() -> None:
    sites: List[str] = []
    for path in SRC.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "ollama_embed_transport":
                window = node.args[1] if len(node.args) > 1 else None
                named = isinstance(window, ast.Name) and window.id == "EMBED_CONTEXT_WINDOW_TOKENS"
                sites.append(f"{path.relative_to(SRC)}:{node.lineno}:{'ok' if named else 'other'}")
    assert sites, "no site builds the transport"
    assert all(site.endswith(":ok") for site in sites), sites
