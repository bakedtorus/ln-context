"""리랭커 연결의 검사와 vLLM /classify transport."""

from __future__ import annotations

import json
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Iterator, List

import pytest

from lncontext.search.reranker_client import (
    Reranker, RerankerFault, RerankerUnreachable, classify_payload, vllm_classify_transport,
)


def test_empty_documents_need_no_call() -> None:
    def never(query, documents):  # noqa: ANN001
        raise AssertionError("must not be called")
    assert Reranker(never).rerank("q", []) == []


def test_a_wrong_count_and_a_non_finite_score_are_faults() -> None:
    with pytest.raises(RerankerFault):
        Reranker(lambda q, d: [1.0]).rerank("q", ["a", "b"])
    with pytest.raises(RerankerFault):
        Reranker(lambda q, d: [float("nan"), 1.0]).rerank("q", ["a", "b"])


class _Classify(BaseHTTPRequestHandler):
    seen: List[dict] = []

    def do_POST(self) -> None:  # noqa: N802 — http.server의 이름
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        _Classify.seen.append(body)
        text = body["messages"][1]["content"][0]["text"]
        answer = json.dumps({"data": [{"probs": [float(len(text))]}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(answer)))
        self.end_headers()
        self.wfile.write(answer)

    def log_message(self, *args) -> None:  # noqa: ANN002
        return


@pytest.fixture
def classify_server() -> Iterator[str]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Classify)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()


def test_the_vllm_transport_sends_one_classify_per_document_in_order(classify_server: str) -> None:
    _Classify.seen.clear()
    scores = Reranker(vllm_classify_transport(classify_server)).rerank("query", ["a", "bbb", "cc"])
    assert scores == [1.0, 3.0, 2.0]
    assert len(_Classify.seen) == 3
    assert _Classify.seen[0] == classify_payload("query", _Classify.seen[0]["messages"][1]["content"][0]["text"])
    assert all(body["add_special_tokens"] is False and body["use_activation"] is False for body in _Classify.seen)


def test_a_closed_port_is_unreachable() -> None:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    with pytest.raises(RerankerUnreachable):
        Reranker(vllm_classify_transport(f"http://127.0.0.1:{port}", timeout=2)).rerank("q", ["a"])


class _Slow(BaseHTTPRequestHandler):
    """답하기 전에 1.5초 쉬는 /classify — 리랭크 한 번 전체의 시한을 재는 무대."""

    def do_POST(self) -> None:  # noqa: N802 — http.server의 이름
        self.rfile.read(int(self.headers["Content-Length"]))
        time.sleep(1.5)
        answer = json.dumps({"data": [{"probs": [1.0]}]}).encode()
        try:
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(answer)))
            self.end_headers()
            self.wfile.write(answer)
        except OSError:
            return  # 부른 쪽이 시한으로 먼저 떠났다.

    def log_message(self, *args) -> None:  # noqa: ANN002
        return


def test_one_rerank_is_bounded_by_one_deadline_not_one_per_request() -> None:
    # 동시 1로 문서 넷이면 요청마다의 시한으로는 6초를 기다린다. 한 리랭크의 시한 2초에서 끝난다.
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Slow)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        host = f"http://127.0.0.1:{server.server_address[1]}"
        started = time.monotonic()
        with pytest.raises(RerankerUnreachable):
            Reranker(vllm_classify_transport(host, timeout=2.0, concurrency=1)).rerank("q", ["a", "b", "c", "d"])
        assert time.monotonic() - started < 3.5
    finally:
        server.shutdown()
