"""RegionEmbedder 공개 계약 — 주입 transport로 검증·loud 정책 시험.

모델 I/O는 주입 transport라 ollama 없이 공개 행동(embed/dimension)만 시험한다
(fake transport 주입). rule13: 개수·차원·zero-norm 이상은 조용한 폴백이 아니라
``EmbeddingError``로 loud. ollama transport는 요청을 여는 함수의 mock으로 파싱 loud와
**실패의 번역 두 갈래**(못 닿음 · 모델 부재)를 확인한다 — 실 네트워크 없이.
"""

import email.message
import io
import urllib.error
from typing import Any, List

import pytest

from lncontext.body.corpus_assembly import EMBED_CONTEXT_WINDOW_TOKENS
from lncontext.search import endpoint_connection
from lncontext.search.region_embedder import (
    EmbeddingError,
    RegionEmbedder,
    model_pull_command,
    ollama_embed_transport,
)

HOST = "http://그기계:11434"
# 전송이 요청을 여는 함수의 이름 — endpoint_connection 이 lnportableio 에서 들여온다.
OPEN = "open_url_bypassing_proxy_if_loopback"


def _fixed_transport(vectors: List[List[float]]):
    calls: List[tuple[str, List[str]]] = []

    def transport(model: str, texts: List[str]) -> List[List[float]]:
        calls.append((model, texts))
        return vectors

    transport.calls = calls  # type: ignore[attr-defined]
    return transport


def test_embed_returns_transport_vectors() -> None:
    tp = _fixed_transport([[1.0, 2.0, 3.0], [4.0, 5.0, 6.0]])
    emb = RegionEmbedder("some-model", 3, tp)
    assert emb.embed(["a", "b"]) == [[1.0, 2.0, 3.0], [4.0, 5.0, 6.0]]


def test_empty_input_empty_output_no_transport_call() -> None:
    tp = _fixed_transport([[9.0]])
    assert RegionEmbedder("some-model", 1, tp).embed([]) == []
    assert tp.calls == []  # type: ignore[attr-defined]  # 빈 입력=호출 안 함


def test_transport_receives_model_and_texts() -> None:
    tp = _fixed_transport([[1.0]])
    RegionEmbedder("some-model:278m", 1, tp).embed(["hello"])
    assert tp.calls == [("some-model:278m", ["hello"])]  # type: ignore


def test_dimension_is_reported() -> None:
    emb = RegionEmbedder("some-model", 768, _fixed_transport([]))
    assert emb.dimension() == 768


def test_wrong_count_is_loud() -> None:
    tp = _fixed_transport([[1.0, 2.0]])  # 1개
    with pytest.raises(EmbeddingError):
        RegionEmbedder("some-model", 2, tp).embed(["a", "b"])  # 2개 기대


def test_wrong_dimension_is_loud() -> None:
    tp = _fixed_transport([[1.0, 2.0]])  # dim 2
    with pytest.raises(EmbeddingError):
        RegionEmbedder("some-model", 3, tp).embed(["a"])  # dim 3 기대


def test_zero_norm_vector_is_loud() -> None:
    tp = _fixed_transport([[0.0, 0.0, 0.0]])  # 붕괴 벡터
    with pytest.raises(EmbeddingError):
        RegionEmbedder("some-model", 3, tp).embed(["a"])


def test_nonzero_with_some_zeros_is_ok() -> None:
    tp = _fixed_transport([[0.0, 0.1, 0.0]])  # 일부 0=정상
    assert RegionEmbedder("some-model", 3, tp).embed(["a"]) == [[0.0, 0.1, 0.0]]


# --- ollama transport: 요청을 여는 함수의 mock으로 파싱 loud 경로만 (IO seam) ---


class _FakeResp:
    def __init__(self, body: bytes) -> None:
        self._body = body

    def __enter__(self) -> "_FakeResp":
        return self

    def __exit__(self, *args: object) -> bool:
        return False

    def read(self) -> bytes:
        return self._body


def test_ollama_transport_parses_embeddings(monkeypatch) -> None:
    monkeypatch.setattr(
        endpoint_connection, OPEN,
        lambda *a, **k: _FakeResp(b'{"embeddings": [[1.0, 2.0]]}'),
    )
    tp = ollama_embed_transport(HOST, EMBED_CONTEXT_WINDOW_TOKENS)
    assert tp("some-model", ["a"]) == [[1.0, 2.0]]


def test_ollama_transport_missing_embeddings_is_loud(monkeypatch) -> None:
    monkeypatch.setattr(
        endpoint_connection, OPEN,
        lambda *a, **k: _FakeResp(b'{"oops": true}'),
    )
    with pytest.raises(EmbeddingError):
        ollama_embed_transport(HOST, EMBED_CONTEXT_WINDOW_TOKENS)("some-model", ["a"])


def test_the_transport_has_no_default_host() -> None:
    """접속처는 배선의 자리표다 — 기본 인자로 박아 두지 않는다.

    박아 두면 그 주소가 어느 설정 파일에도 안 나타나는 암묵 전제가 되고, 다른
    자리의 ollama를 쓰는 기계에서 «왜 안 붙나»가 코드를 열어야 답해진다.
    """
    with pytest.raises(TypeError):
        ollama_embed_transport()  # type: ignore[call-arg]


# --- 실패의 번역 두 갈래: 못 닿음 ⊥ 모델 부재 (실 네트워크 없음) ---


def _raising(failure: BaseException):
    def refused(*args: Any, **kwargs: Any) -> Any:
        raise failure

    return refused


def _http_error(code: int, body: bytes) -> urllib.error.HTTPError:
    return urllib.error.HTTPError(
        "http://그기계:11434/api/embed",
        code,
        "Not Found",
        email.message.Message(),
        io.BytesIO(body),
    )


def test_an_unreachable_server_is_translated_with_the_actual_host(
    monkeypatch,
) -> None:
    """연결 거부는 raw URLError가 아니라 **어디를 두드렸나**를 실은 문장이다."""
    monkeypatch.setattr(
        endpoint_connection, OPEN,
        _raising(urllib.error.URLError(ConnectionRefusedError(61, "거부"))),
    )
    with pytest.raises(EmbeddingError) as raised:
        ollama_embed_transport(HOST, EMBED_CONTEXT_WINDOW_TOKENS)("some-embedding:278m", ["a"])
    spoken = str(raised.value)
    assert "could not reach" in spoken
    assert HOST in spoken  # 실제 접속처 — 처방이 겨눌 자리
    assert "ollama serve" in spoken  # 처방(서빙 확인)


def test_a_read_timeout_is_the_same_unreachable_translation(
    monkeypatch,
) -> None:
    """읽는 중의 시간 초과는 URLError를 안 거쳐 온다 — 같은 병·같은 문면."""
    monkeypatch.setattr(
        endpoint_connection, OPEN, _raising(TimeoutError("timed out"))
    )
    with pytest.raises(EmbeddingError) as raised:
        ollama_embed_transport(HOST, EMBED_CONTEXT_WINDOW_TOKENS)("some-embedding:278m", ["a"])
    assert "could not reach" in str(raised.value)


def test_an_absent_model_is_translated_with_the_pull_command(
    monkeypatch,
) -> None:
    """404는 «서버는 살아 있고 모델만 없다» — 처방은 채우는 명령이다."""
    monkeypatch.setattr(
        endpoint_connection, OPEN,
        _raising(_http_error(404, b'{"error":"model not found"}')),
    )
    with pytest.raises(EmbeddingError) as raised:
        ollama_embed_transport(HOST, EMBED_CONTEXT_WINDOW_TOKENS)("some-embedding:278m", ["a"])
    spoken = str(raised.value)
    assert "some-embedding:278m" in spoken
    assert model_pull_command("some-embedding:278m") in spoken
    assert "could not reach" not in spoken  # 못 닿은 것과 갈린다


def test_the_pull_command_reads_the_model_it_is_given() -> None:
    """처방 문면의 조립 자리는 하나다 — 번역과 도움말이 같은 것을 읽는다."""
    assert model_pull_command("어떤모델:1b") == "ollama pull 어떤모델:1b"


def test_other_http_failures_are_not_dressed_as_a_prescription(
    monkeypatch,
) -> None:
    """모르는 병에 아는 척하는 처방을 붙이지 않는다 — 그대로 올라간다."""
    monkeypatch.setattr(
        endpoint_connection, OPEN, _raising(_http_error(500, b"boom"))
    )
    with pytest.raises(urllib.error.HTTPError):
        ollama_embed_transport(HOST, EMBED_CONTEXT_WINDOW_TOKENS)("some-embedding:278m", ["a"])
