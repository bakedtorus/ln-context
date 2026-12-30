"""전량 편입(:meth:`ItemCorpusIndexer.admit_many`)의 공개 계약 — 기동 채움의 꼴.

과녁 다섯:

- **결과가 낱개 편입과 같다** — 같은 재료를 낱개로 넣은 색인과 묶음으로 넣은
  색인이 같은 답을 준다(키·경계·검색 순위). 묶음은 «어떻게»만 바꾼다.
- **임베드 텍스트가 한 글자도 안 다르다** — 캐시 키가 갈리면 웜 기동이 조용히
  콜드가 된다(이 시험이 그 조용함을 막는 자리다).
- **왕복 수가 조각 수에 걸린다** — 항목 수가 아니라. 이것이 989.7초 → 100초급의
  전부다.
- **벡터가 항목마다 제 자리에 앉는다** — 한 왕복에 여러 항목이 실리므로 자리
  밀림(off-by-slice)이 나면 «검색은 되는데 엉뚱한 항목»이 된다.
- **실패는 loud** — 임베더가 죽으면 반쯤 찬 색인을 «다 찼다»로 접지 않는다.
"""

from __future__ import annotations

from pathlib import Path
from typing import Dict, List, Tuple

import pytest
from read_stage import WindowedFakeEmbedder, fake_indexer

from lncontext.body.corpus_indexer import ItemCorpusIndexer
from lncontext.search.region_embedder import EmbeddingError
from lnsealedrecord.result_breadth import ResultBreadth

BREADTH = ResultBreadth(floor=0.3)


class RecordingEmbedder:
    """무대의 fake와 **같은 벡터**를 주되 묶음마다 요청 텍스트를 적어 둔다."""

    def __init__(self) -> None:
        self._inner = WindowedFakeEmbedder()
        self.batches: List[List[str]] = []
        self.fails = False

    def embed(self, texts: List[str]) -> List[List[float]]:
        self.batches.append(list(texts))
        if self.fails:
            raise EmbeddingError("시험용 임베더 사망")
        return self._inner.embed(texts)

    def texts(self) -> List[str]:
        return [text for batch in self.batches for text in batch]


# 조각내기 규칙(창 900·겹침 0.2 ⇒ 걸음 720)에서 **조각 수를 지정해** 재료를
# 짓는다 — 묶음의 눈금이 조각이므로 시험이 그 수를 손에 쥐어야 한다.
_WINDOW = 900
_STEP = 720


def _query(number: int) -> str:
    """그 항목의 낱말 전부 — fake 임베더가 낱말 가방이라 이것이 그 항목의 벡터다."""
    return " ".join(f"항목{number}낱말{piece}" for piece in range(6))


def _body(number: int, chunks: int) -> str:
    """*chunks* 개의 창이 나오는 길이의 본문 — 낱말은 항목마다 다르다."""
    filler = _query(number)
    target = _WINDOW - 100 if chunks == 1 else 80 + _STEP * chunks
    text = filler
    while len(text) < target:
        text = f"{text} {filler}"
    return text[:target]


def _rows(count: int, chunks_each: int = 1) -> Dict[int, Tuple[str, str]]:
    """번호 → (요지, 본문) — 항목마다 *chunks_each* 개의 조각이 나온다."""
    return {
        number: (f"요지 {number}", _body(number, chunks_each))
        for number in range(1, count + 1)
    }


def test_the_batched_fill_lands_the_same_index_as_the_one_by_one_fill(
    tmp_path: Path,
) -> None:
    rows = _rows(7, chunks_each=3)
    one_by_one = fake_indexer(tmp_path, WindowedFakeEmbedder(), name="i1")
    for item_no, (gist, body) in sorted(rows.items()):
        one_by_one.admit(item_no, gist, body)
    batched = fake_indexer(tmp_path, WindowedFakeEmbedder(), name="i2")

    admitted = batched.admit_many(rows, batch=4)

    assert admitted == len(rows)
    assert batched.covered() == one_by_one.covered()
    assert batched.covered_through() == one_by_one.covered_through()
    query = _query(3)
    assert [
        ItemCorpusIndexer.item_number_of(match)
        for match in batched.search(query, BREADTH)
    ] == [
        ItemCorpusIndexer.item_number_of(match)
        for match in one_by_one.search(query, BREADTH)
    ]


def test_the_batched_fill_embeds_exactly_the_texts_the_single_path_embeds(
    tmp_path: Path,
) -> None:
    """캐시 키의 동일성 — 갈리면 웜 기동이 조용히 콜드가 된다."""
    rows = _rows(5, chunks_each=2)
    single = RecordingEmbedder()
    one_by_one = fake_indexer(tmp_path, single, name="i1")
    for item_no, (gist, body) in sorted(rows.items()):
        one_by_one.admit(item_no, gist, body)
    batched_embedder = RecordingEmbedder()

    fake_indexer(tmp_path, batched_embedder, name="i2").admit_many(
        rows, batch=3
    )

    assert batched_embedder.texts() == single.texts()


def test_the_round_trips_follow_the_chunk_count_not_the_item_count(
    tmp_path: Path,
) -> None:
    """왕복 수 = ⌈조각/묶음⌉ 급 — 항목마다 한 번이 아니다(989.7초의 원인)."""
    rows = _rows(12, chunks_each=1)
    embedder = RecordingEmbedder()

    fake_indexer(tmp_path, embedder, name="i1").admit_many(rows, batch=4)

    assert len(embedder.batches) == 3
    assert [len(batch) for batch in embedder.batches] == [4, 4, 4]


def test_an_item_is_never_split_across_two_round_trips(tmp_path: Path) -> None:
    """묶음은 조각으로 세되 항목은 쪼개지 않는다 — 앉히기가 항목 단위 교체다."""
    rows = _rows(3, chunks_each=5)
    embedder = RecordingEmbedder()

    fake_indexer(tmp_path, embedder, name="i1").admit_many(rows, batch=2)

    assert len(embedder.batches) == 3           # 항목마다 하나(5 ≥ 2).
    assert [len(batch) for batch in embedder.batches] == [5, 5, 5]


def test_each_item_gets_its_own_vectors_inside_a_shared_round_trip(
    tmp_path: Path,
) -> None:
    """자리 밀림이 나면 «검색은 되는데 엉뚱한 항목»이 된다."""
    rows = _rows(6, chunks_each=2)
    indexer = fake_indexer(tmp_path, WindowedFakeEmbedder(), name="i1")

    indexer.admit_many(rows, batch=48)          # 전부 한 왕복.

    for item_no in rows:
        found = indexer.search(_query(item_no), BREADTH)
        assert ItemCorpusIndexer.item_number_of(found[0]) == item_no


def test_an_empty_item_is_not_admitted_but_its_batch_mates_are(
    tmp_path: Path,
) -> None:
    rows: Dict[int, Tuple[str, str]] = {1: ("요지 1", "본문 하나"),
                                        2: ("", ""),
                                        3: ("요지 3", "본문 셋")}
    indexer = fake_indexer(tmp_path, WindowedFakeEmbedder(), name="i1")

    admitted = indexer.admit_many(rows, batch=48)

    assert admitted == 2
    assert indexer.covers(2) is False
    assert indexer.covers(1) is True and indexer.covers(3) is True
    assert indexer.covered_through() == 3


def test_a_dead_embedder_is_raised_not_swallowed(tmp_path: Path) -> None:
    embedder = RecordingEmbedder()
    embedder.fails = True
    indexer = fake_indexer(tmp_path, embedder, name="i1")

    with pytest.raises(EmbeddingError):
        indexer.admit_many(_rows(4), batch=2)

    assert indexer.covered() == 0               # 반쯤 찬 채로 «다 찼다» 없음.


def test_a_batch_size_below_one_is_refused_loudly(tmp_path: Path) -> None:
    indexer = fake_indexer(tmp_path, WindowedFakeEmbedder(), name="i1")

    with pytest.raises(ValueError) as raised:
        indexer.admit_many(_rows(2), batch=0)

    assert "batch size" in str(raised.value)


def test_the_fill_seams_are_the_ones_the_index_itself_uses(
    tmp_path: Path,
) -> None:
    """조각내기·임베드텍스트를 밖에서 다시 구현하지 않게 여는 문 둘."""
    indexer = fake_indexer(tmp_path, WindowedFakeEmbedder(), name="i1")

    # 글 꼴의 정본은 embedding_prompts다.
    assert ItemCorpusIndexer.embed_text("요지", "본문") == "title: 요지 | text: 본문"
    assert ItemCorpusIndexer.embed_text("", "본문") == "title: none | text: 본문"
    assert ItemCorpusIndexer.embed_text("", "  ") == ""
    pieces = indexer.pieces_of("", "## 절 하나\n" + "가" * 1_500)
    assert [piece.text() for piece in pieces] != []
    assert all(len(piece.text()) <= 900 for piece in pieces)


def test_an_empty_corpus_costs_no_round_trip(tmp_path: Path) -> None:
    embedder = RecordingEmbedder()

    assert fake_indexer(tmp_path, embedder, name="i1").admit_many({}) == 0
    assert embedder.batches == []
