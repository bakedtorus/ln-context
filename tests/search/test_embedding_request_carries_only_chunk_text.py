"""임베딩 요청은 조각 텍스트만 싣는다 — 번호와 프로젝트 id의 대조.

공유 임베딩은 평문 자리다. 그 서비스가 받는 것은 조각 텍스트뿐이어야 하고, node 번호와 프로젝트 id는 요청의 본문에도
머리에도 경로에도 없어야 한다. 실 HTTP 경로(:func:`ollama_embed_transport`)를 이 기계의 받는 쪽 하나에 대고, 편입
(:meth:`ItemCorpusIndexer.admit`)이 보내는 요청을 그대로 받아 적어 잰다. 대조군은 같은 번호와 id를 조각 텍스트에 일부러
넣은 편입이다 — 그때는 받은 바이트에 그 값이 보여야 이 측정이 «안 보인다»를 말할 수 있다.
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Dict, Iterator, List, Tuple

import pytest

from lncontext.body.corpus_indexer import ItemCorpusIndexer
from lncontext.body.schema import install_schema
from lncontext.body.store_identity import StoreIdentity
from lncontext.body.corpus_assembly import EMBED_CONTEXT_WINDOW_TOKENS
from lncontext.search.region_embedder import RegionEmbedder, ollama_embed_transport
from lncontext.store.sqlite_database import open_database
from lnsealedrecord.routing_policy import RoutingPolicy

MODEL = "some-embedding:278m"
DIMENSION = 4
NODE_NO = 905_417


class _Recorded:
    def __init__(self) -> None:
        self.requests: List[Tuple[str, Dict[str, str], bytes]] = []


def _handler(recorded: _Recorded):
    class Embed(BaseHTTPRequestHandler):
        def do_POST(self) -> None:  # noqa: N802 — http.server의 이름
            body = self.rfile.read(int(self.headers["Content-Length"]))
            recorded.requests.append((self.path, dict(self.headers.items()), body))
            texts = json.loads(body)["input"]
            answer = json.dumps({"embeddings": [[1.0, 0.5, 0.25, float(len(text))] for text in texts]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(answer)))
            self.end_headers()
            self.wfile.write(answer)

        def log_message(self, *_: object) -> None:
            return None

    return Embed


@pytest.fixture
def receiver() -> Iterator[Tuple[str, _Recorded]]:
    recorded = _Recorded()
    server = ThreadingHTTPServer(("127.0.0.1", 0), _handler(recorded))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}", recorded
    finally:
        server.shutdown()
        server.server_close()


def _project_id(tmp_path: Path) -> str:
    """이 무대의 프로젝트 id — 저장소의 정체성 값을 쓴다."""
    connection = open_database(str(tmp_path / "store.sqlite3"))
    install_schema(connection)
    connection.commit()
    store_id = StoreIdentity.read(connection).store_id
    connection.close()
    return store_id


def _indexer(tmp_path: Path, host: str) -> ItemCorpusIndexer:
    return ItemCorpusIndexer.beside(
        RegionEmbedder(MODEL, DIMENSION, ollama_embed_transport(host, EMBED_CONTEXT_WINDOW_TOKENS)),
        str(tmp_path / "index" / "embed_cache.sqlite3"),
        "request-body-test",
        RoutingPolicy(
            bucket_target=720, routing_threshold=20_000, retrain_ratio=0.3, rebuild_ratio=0.3,
            budget_share=0.2, budget_floor=4_000, budget_ceiling=20_000,
        ),
    )


def test_an_admitted_node_sends_its_chunk_text_and_nothing_else(tmp_path: Path, receiver) -> None:
    host, recorded = receiver
    project_id = _project_id(tmp_path)
    indexer = _indexer(tmp_path, host)
    gist, body = "임베딩 요청의 꼴", "요청은 조각 텍스트만 싣는다. 링크는 TLS이고 저장은 그 서비스의 정책이다."

    indexer.admit(NODE_NO, gist, body)

    assert len(recorded.requests) == 1
    path, headers, sent = recorded.requests[0]
    payload = json.loads(sent)
    chunks = [chunk.text() for chunk in indexer.pieces_of(gist, body)]
    # truncate true is the decided cut past the encoder window, and the window rides as options
    # flags and the model's window, not values of the node.
    window = {"num_ctx": EMBED_CONTEXT_WINDOW_TOKENS, "num_batch": EMBED_CONTEXT_WINDOW_TOKENS}
    assert payload == {"model": MODEL, "input": chunks, "truncate": True, "options": window}, \
        "the body carries the model, the chunk texts, the stated truncation and the window only"
    seen = path + json.dumps(headers) + sent.decode("utf-8")
    assert str(NODE_NO) not in seen
    assert project_id not in seen


def test_the_contrast_the_same_values_show_when_they_are_in_the_text(tmp_path: Path, receiver) -> None:
    """대조군 — 값이 조각 텍스트에 들면 받은 쪽에 보인다. 위 시험의 «없다»는 이 측정이 볼 수 있는 자리에서의 없음이다."""
    host, recorded = receiver
    project_id = _project_id(tmp_path)
    indexer = _indexer(tmp_path, host)

    indexer.admit(NODE_NO, f"번호 {NODE_NO}", f"프로젝트 {project_id}")

    sent = recorded.requests[0][2].decode("utf-8")
    assert str(NODE_NO) in sent and project_id in sent
