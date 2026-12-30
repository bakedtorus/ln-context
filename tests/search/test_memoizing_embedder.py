"""MemoizingEmbedder + EmbeddingMemo 공개 계약 (웜 스타트 캐시).

공개 행동(`embed`)과 생성자만 시험한다(내부구조 미접근·단위시험 규약). 실제
임베더 자리에는 **호출 횟수를 세는 fake**를 넣어 *"다시 물었나"*를 관측한다 —
그것이 이 객체의 존재 이유이므로 캐시 히트는 «호출이 안 일어났다»로만 증명된다.

캐시 파일은 언제나 ``tmp_path`` 아래다(실 ``.hermes``를 시험이 안 건드린다).
벡터 값은 float16으로 **정확히** 표현되는 수(0.5·0.25…)를 써서 저장 정밀도가
비교를 흔들지 않게 한다(정밀도 자체의 근거는 probe ).
"""

import logging
from pathlib import Path
from typing import Dict, List

import pytest

from lncontext.search.embedding_memo import EmbeddingMemo
from lncontext.search.memoizing_embedder import MemoizingEmbedder
from lncontext.search.region_embedder import EmbeddingError

_GENERATION = "some-model|4d|text1"
_DIMENSION = 4


class _CountingEmbedder:
    """부른 텍스트를 모두 기록하는 fake — 벡터는 텍스트의 결정적 함수."""

    def __init__(self) -> None:
        self.calls: List[List[str]] = []

    def embed(self, texts: List[str]) -> List[List[float]]:
        self.calls.append(list(texts))
        return [_vector_of(text) for text in texts]

    def embedded(self) -> List[str]:
        return [text for call in self.calls for text in call]


class _ShiftedEmbedder(_CountingEmbedder):
    """같은 텍스트에 **다른** 벡터를 주는 fake — 세대 교체를 흉내낸다."""

    def embed(self, texts: List[str]) -> List[List[float]]:
        self.calls.append(list(texts))
        return [[-v for v in _vector_of(text)] for text in texts]


class _MiscountingEmbedder:
    """개수를 어기는 fake — 조용한 KeyError가 아니라 loud여야 한다."""

    def embed(self, texts: List[str]) -> List[List[float]]:
        return [_vector_of(texts[0])]


def _vector_of(text: str) -> List[float]:
    seed = float(len(text) % 4) * 0.5
    return [seed, 0.5, 0.25, 1.0]


def _memo(path: Path, generation: str = _GENERATION) -> EmbeddingMemo:
    return EmbeddingMemo(str(path), generation, _DIMENSION)


def _built(path: Path, inner: object, generation: str = _GENERATION):
    return MemoizingEmbedder(inner, _memo(path, generation))  # type: ignore


# ── ① 같은 텍스트를 다시 물으면 실제 임베더를 안 부른다 ──────────────────
def test_repeated_text_is_not_embedded_again(tmp_path: Path) -> None:
    inner = _CountingEmbedder()
    embedder = _built(tmp_path / "cache.sqlite", inner)

    first = embedder.embed(["가", "나"])
    second = embedder.embed(["가", "나"])

    assert second == first
    assert inner.embedded() == ["가", "나"]        # 두 번째는 호출 없음


def test_only_the_missing_texts_reach_the_embedder(tmp_path: Path) -> None:
    inner = _CountingEmbedder()
    embedder = _built(tmp_path / "cache.sqlite", inner)

    embedder.embed(["가"])
    embedder.embed(["가", "나", "가"])

    assert inner.embedded() == ["가", "나"]        # 중복도 한 번만


def test_order_and_length_follow_the_request(tmp_path: Path) -> None:
    embedder = _built(tmp_path / "cache.sqlite", _CountingEmbedder())
    embedder.embed(["나"])

    result = embedder.embed(["가", "나", "가"])

    assert result == [_vector_of("가"), _vector_of("나"), _vector_of("가")]


def test_empty_request_never_touches_the_embedder(tmp_path: Path) -> None:
    inner = _CountingEmbedder()
    assert _built(tmp_path / "cache.sqlite", inner).embed([]) == []
    assert inner.calls == []


# ── ② 프로세스 재구성(새 인스턴스) 후에도 캐시 히트 ──────────────────────
def test_a_fresh_instance_still_hits_the_cache(tmp_path: Path) -> None:
    path = tmp_path / "cache.sqlite"
    warm = _CountingEmbedder()
    first = _built(path, warm).embed(["가", "나"])

    cold = _CountingEmbedder()
    again = _built(path, cold).embed(["가", "나"])

    assert again == first
    assert cold.calls == []                       # 새 인스턴스인데 미호출


# ── ③ 세대가 다르면 옛 캐시를 버리고 다시 임베딩한다 ─────────────────────
def test_generation_change_discards_the_old_vectors(tmp_path: Path) -> None:
    path = tmp_path / "cache.sqlite"
    _built(path, _CountingEmbedder()).embed(["가"])

    inner = _ShiftedEmbedder()
    renewed = _built(path, inner, "some-model|4d|text2").embed(["가"])

    assert inner.embedded() == ["가"]              # 세대가 다르니 다시 물었다
    assert renewed == [[-v for v in _vector_of("가")]]


def test_the_new_generation_is_then_cached(tmp_path: Path) -> None:
    path = tmp_path / "cache.sqlite"
    _built(path, _CountingEmbedder()).embed(["가"])
    _built(path, _ShiftedEmbedder(), "some-model|4d|text2").embed(["가"])

    inner = _ShiftedEmbedder()
    assert _built(path, inner, "some-model|4d|text2").embed(["가"]) == [
        [-v for v in _vector_of("가")]
    ]
    assert inner.calls == []


def test_a_foreign_shape_is_dropped_not_mixed(tmp_path: Path) -> None:
    """차원이 다른 행(다른 모델의 프로세스가 쓴 것)은 무시하고 재임베딩."""
    path = tmp_path / "cache.sqlite"
    alien = EmbeddingMemo(str(path), _GENERATION, 2)
    alien.learn([("가", [0.5, 0.25])])

    inner = _CountingEmbedder()
    assert _built(path, inner).embed(["가"]) == [_vector_of("가")]
    assert inner.embedded() == ["가"]


# ── ④ 캐시 파일이 깨져도 loud하게 폴스루한다 ─────────────────────────────
def test_a_corrupt_cache_is_loud_and_never_blocks(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    path = tmp_path / "cache.sqlite"
    path.write_bytes(b"this is not a database, not even close" * 8)
    inner = _CountingEmbedder()

    with caplog.at_level(logging.ERROR):
        result = _built(path, inner).embed(["가"])

    assert result == [_vector_of("가")]            # 임베딩은 막히지 않는다
    assert inner.embedded() == ["가"]
    assert [r for r in caplog.records if r.levelno >= logging.ERROR]


def test_a_corrupt_cache_keeps_serving_every_later_call(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    path = tmp_path / "cache.sqlite"
    path.write_bytes(b"not a database" * 64)
    inner = _CountingEmbedder()
    embedder = _built(path, inner)

    with caplog.at_level(logging.ERROR):
        first = embedder.embed(["가"])
        second = embedder.embed(["가"])

    assert first == second == [_vector_of("가")]
    assert inner.embedded() == ["가", "가"]        # 캐시 없이 매번 다시


# ── ⑤ 캐시를 지워도 정상 동작한다 ────────────────────────────────────────
def test_deleting_the_cache_file_is_safe(tmp_path: Path) -> None:
    path = tmp_path / "cache.sqlite"
    inner = _CountingEmbedder()
    embedder = _built(path, inner)
    embedder.embed(["가"])

    for suffix in ("", "-wal", "-shm"):
        Path(str(path) + suffix).unlink(missing_ok=True)

    assert embedder.embed(["가"]) == [_vector_of("가")]
    assert inner.embedded() == ["가", "가"]        # 지웠으니 다시 물었다


def test_the_cache_refills_after_deletion(tmp_path: Path) -> None:
    path = tmp_path / "cache.sqlite"
    inner = _CountingEmbedder()
    embedder = _built(path, inner)
    embedder.embed(["가"])
    Path(str(path)).unlink()

    embedder.embed(["가"])
    embedder.embed(["가"])

    assert inner.embedded() == ["가", "가"]        # 지운 뒤 한 번만 재임베딩


# ── 감싼 임베더의 실패는 삼키지 않는다 ───────────────────────────────────
def test_a_miscounting_embedder_is_loud(tmp_path: Path) -> None:
    embedder = _built(tmp_path / "cache.sqlite", _MiscountingEmbedder())
    with pytest.raises(EmbeddingError):
        embedder.embed(["가", "나"])


def test_an_embedder_failure_propagates(tmp_path: Path) -> None:
    class _Broken:
        def embed(self, texts: List[str]) -> List[List[float]]:
            raise RuntimeError("ollama down")

    with pytest.raises(RuntimeError):
        _built(tmp_path / "cache.sqlite", _Broken()).embed(["가"])


# ── 캐시는 프로세스 간 **공유 한 벌**이다 ────────────────────────────────
def test_two_embedders_share_one_file(tmp_path: Path) -> None:
    path = tmp_path / "cache.sqlite"
    _built(path, _CountingEmbedder()).embed(["가", "나"])

    other = _CountingEmbedder()
    assert _built(path, other).embed(["나", "가"]) == [
        _vector_of("나"), _vector_of("가")
    ]
    assert other.calls == []


def test_the_memo_reports_only_what_it_knows(tmp_path: Path) -> None:
    memo = _memo(tmp_path / "cache.sqlite")
    memo.learn([("가", [0.5, 0.25, 1.0, 0.5])])

    known: Dict[str, List[float]] = memo.known(["가", "나"])

    assert known == {"가": [0.5, 0.25, 1.0, 0.5]}
