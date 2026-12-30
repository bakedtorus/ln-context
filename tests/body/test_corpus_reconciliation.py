"""화해 — 색인이 살아 남으므로 기동의 일은 «대조»다.

옛 기동은 «전량 다시 임베드»였고 그 비용이 콜드 104초였다. 색인이 저장소 옆의
파일 한 벌이 된 뒤 기동에 남는 일은 장부와 검색 가능 현행의 대조뿐이다:

- **장부에 없는 항목만** 임베드해 덧붙인다.
- **내용 지문이 현행 본문의 조각과 다른 항목**도 «없는 것»으로 친다.
- **검색 가능 현행에 없는 장부 행**은 끈다.

★따라잡기(:meth:`ItemCorpusIndexer.absorb`)는 같은 대조를 **좁게** 한다: 표면
진입마다 도는 자리라 장부를 통째로 안 훑고, 배경 화해가 도는 중에도 불리므로
화해 계획을 안 건드린다(건드리면 «보강 둘이 겹쳤다»로 크게 멈춘다).
"""

from __future__ import annotations

from pathlib import Path
from typing import Dict, List, Tuple

from read_stage import WindowedFakeEmbedder, fake_indexer

from lncontext.body.corpus_indexer import ItemCorpusIndexer
from lnsealedrecord.result_breadth import ResultBreadth

BREADTH = ResultBreadth(floor=0.3)


class CountingEmbedder:
    """무대의 fake와 같은 벡터를 주되 **왕복 수**를 센다."""

    def __init__(self) -> None:
        self._inner = WindowedFakeEmbedder()
        self.batches = 0
        self.texts = 0

    def embed(self, texts: List[str]) -> List[List[float]]:
        self.batches += 1
        self.texts += len(texts)
        return self._inner.embed(texts)


def _rows(count: int, mark: str = "본문") -> Dict[int, Tuple[str, str]]:
    return {
        number: (f"요지 {number}", f"항목{number} {mark} 낱말")
        for number in range(1, count + 1)
    }


def test_a_warm_reconciliation_never_calls_the_embedder(
    tmp_path: Path,
) -> None:
    """★색인이 살아 있으면 화해는 **대조뿐**이다 — 콜드 104초가 사라지는 자리."""
    embedder = CountingEmbedder()
    indexer = fake_indexer(tmp_path, embedder)
    rows = _rows(5)
    assert indexer.reconcile(rows) == 5
    cold = embedder.batches

    assert indexer.reconcile(rows) == 0

    assert cold > 0
    assert embedder.batches == cold      # 왕복이 하나도 안 늘었다
    assert indexer.covered() == 5


def test_only_the_missing_items_are_embedded(tmp_path: Path) -> None:
    """장부에 없는 자리만 태운다 — 나머지는 지문 대조로 끝난다."""
    embedder = CountingEmbedder()
    indexer = fake_indexer(tmp_path, embedder)
    indexer.reconcile(_rows(4))
    seen = embedder.texts

    admitted = indexer.reconcile(_rows(6))

    assert admitted == 2
    assert embedder.texts == seen + 2    # 새 항목 둘의 조각만
    assert indexer.covered() == 6


def test_a_changed_body_counts_as_absent(tmp_path: Path) -> None:
    """내용 지문이 다르면 «없는 것»이다 — 그래야 낡은 본문이 안 남는다."""
    indexer = fake_indexer(tmp_path)
    indexer.reconcile(_rows(3))
    assert 2 in {
        ItemCorpusIndexer.item_number_of(hit)
        for hit in indexer.search("항목2 본문 낱말", BREADTH)
    }

    changed = dict(_rows(3))
    changed[2] = ("요지 2", "항목2 갈아낀글월 낱말")
    assert indexer.reconcile(changed) == 1

    # 답이 가리키는 조각이 **새 본문의 것**이다 — 옛 조각이 남았으면 그 지문이
    # 나온다(그것이 «옛 본문이 정본으로 검색되는 창»이다).
    fresh = indexer.pieces_of(*changed[2])[0].content_hash()
    hits = [
        hit
        for hit in indexer.search("항목2 갈아낀글월 낱말", BREADTH)
        if ItemCorpusIndexer.item_number_of(hit) == 2
    ]
    assert [hit.content_hash() for hit in hits] == [fresh]


def test_an_item_that_left_the_corpus_is_turned_off(tmp_path: Path) -> None:
    """검색 가능 현행에 없는 장부 행은 끈다 — 기동 화해의 나머지 절반."""
    indexer = fake_indexer(tmp_path)
    indexer.reconcile(_rows(5))

    smaller = {number: row for number, row in _rows(5).items() if number != 3}
    indexer.reconcile(smaller)

    assert indexer.covers(3) is False
    assert indexer.covered() == 4


def test_a_catch_up_never_turns_a_row_off(tmp_path: Path) -> None:
    """따라잡기의 재료는 «건드려진 번호»라 전량이 아니다 — 끄지 않는다."""
    indexer = fake_indexer(tmp_path)
    indexer.reconcile(_rows(5))

    assert indexer.absorb({7: ("요지 7", "항목7 본문 낱말")}) == 1

    assert indexer.covers(7) is True
    assert indexer.covered() == 6       # 1~5는 그대로 산다


def test_a_catch_up_with_nothing_new_costs_no_round_trip(
    tmp_path: Path,
) -> None:
    """표면 진입마다 도는 자리라 «같으면 안 부른다»가 곧 진입 비용이다."""
    embedder = CountingEmbedder()
    indexer = fake_indexer(tmp_path, embedder)
    rows = _rows(4)
    indexer.reconcile(rows)
    seen = embedder.batches

    assert indexer.absorb(rows) == 0

    assert embedder.batches == seen


def test_a_catch_up_runs_while_a_fill_is_still_pending(
    tmp_path: Path,
) -> None:
    """★화해 계획을 안 건드린다 — 건드리면 «보강 둘이 겹쳤다»로 멈춘다.

    배경 화해가 도는 중에도 표면 진입은 계속 오므로, 따라잡기가 계획을 등록하면
    표면 호출이 그 자리에서 죽는다.
    """
    indexer = fake_indexer(tmp_path)
    stopped: List[bool] = [True, False]
    indexer.admit_many(_rows(4), batch=1, keep_going=lambda: stopped.pop(0))
    assert indexer.fill_halt() is not None
    boundary = indexer.covered_through()

    assert indexer.absorb({9: ("요지 9", "항목9 본문 낱말")}) == 1

    assert indexer.covers(9) is True
    # 경계는 그대로 멈춰 있다 — 따라잡기가 «다 봤다»로 접지 않는다.
    assert indexer.covered_through() == boundary
