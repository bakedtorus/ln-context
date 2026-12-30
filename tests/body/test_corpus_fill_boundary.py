"""보강이 도는 동안의 색인 계약 — 경계·우선권·중단.

배경 보강(:class:`~lncontextservice.surface.background_fill.BackgroundIndexFill`)이 서면
색인은 **여러 사건이 동시에 만지는 자리**가 된다. 여기서 무는 것은 그 자리의 계약
넷이고, 전부 **스레드 없이** 잰다 — 임베더가 조각을 태우는 그 순간에 «살아있는
사건»을 끼워 넣으면 임계구역의 순서가 그대로 재현된다(스레드로 재면 시험이
타이밍에 걸려 흔들린다).

- **경계는 안 본 것을 봤다고 말하지 않는다**: 보강이 2번대를 훑는 중에 등록된 큰
  번호가 색인에 앉아도 «N까지 봤다»의 N은 안 뛴다.
- **살아있는 사건이 도는 보강을 이긴다**: 철거된 번호를 보강이 되살리지 않고,
  새 본문을 낡은 스냅샷이 덮지 않는다.
- **중단은 «다 찼다»로 안 접힌다**: 거둠·임베더 사망 둘 다 사유가 남고 경계는 그
  자리에 선다.
- **보강 둘은 겹치지 않는다**: 겹치면 «어디까지 봤나»가 서로를 덮으므로 loud 거절.
"""

from __future__ import annotations

from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

import pytest
from read_stage import WindowedFakeEmbedder, fake_indexer

from lncontext.body.corpus_indexer import ItemCorpusIndexer
from lncontext.interface_text import FILL_STOP_ERROR, FILL_STOP_REQUESTED
from lncontext.search.region_embedder import EmbeddingError
from lnsealedrecord.result_breadth import ResultBreadth

BREADTH = ResultBreadth(floor=0.3)


class InterleavingEmbedder:
    """묶음 하나를 태우는 **그 순간** 살아있는 사건을 끼워 넣는 임베더.

    보강은 조각을 락 밖에서 태우고 락 안에서 앉힌다 — 그 사이가 등록·철거가
    들어오는 창이다. 여기서 *during* 이 도는 자리가 정확히 그 창이다.
    """

    def __init__(
        self, during: Callable[[], None], at_call: int = 1
    ) -> None:
        self._inner = WindowedFakeEmbedder()
        self._during = during
        self._at = at_call
        self._fired = False
        self.calls = 0
        self.fails_from: Optional[int] = None

    def embed(self, texts: List[str]) -> List[List[float]]:
        self.calls += 1
        if self.fails_from is not None and self.calls >= self.fails_from:
            raise EmbeddingError("시험용 임베더 사망")
        if self.calls == self._at and not self._fired:
            self._fired = True
            self._during()
        return self._inner.embed(texts)


def _words(number: int) -> str:
    return " ".join(f"항목{number}낱말{piece}" for piece in range(6))


def _rows(count: int) -> Dict[int, Tuple[str, str]]:
    """번호 1..count → (요지, 본문) — 항목마다 조각 하나."""
    return {
        number: (f"요지 {number}", _words(number))
        for number in range(1, count + 1)
    }


def _fill(
    indexer: ItemCorpusIndexer,
    count: int = 6,
    batch: int = 1,
    keep_going: Optional[Callable[[], bool]] = None,
) -> int:
    return indexer.admit_many(
        _rows(count), batch=batch, keep_going=keep_going
    )


# ------------------------------------------------------------------ 경계


def test_the_boundary_does_not_jump_to_a_number_the_fill_has_not_seen(
    tmp_path: Path,
) -> None:
    """보강 중 등록된 큰 번호가 경계를 끌어올리지 않는다.

    끌어올리면 «99까지 봤다»가 되어 3~98을 안 본 사실이 사라진다 — 그 거짓말이
    바로 recall의 «색인 경계 번호»로 나간다.
    """
    seen: Dict[str, int] = {}
    indexer: ItemCorpusIndexer

    def register_a_new_item() -> None:
        indexer.admit(99, "요지 99", _words(99))
        seen["boundary"] = indexer.covered_through()
        seen["covered"] = indexer.covered()

    indexer = fake_indexer(
        tmp_path, InterleavingEmbedder(register_a_new_item, at_call=3), name="i1"
    )
    _fill(indexer, count=6, batch=1)

    # 셋째 묶음을 태우는 순간 = 1·2번이 앉고 3번이 아직 안 앉은 자리.
    assert seen["boundary"] == 2, seen
    assert seen["covered"] == 3  # 1·2 + 방금 등록한 99
    # 완주하면 경계가 다시 «편입된 최대 번호»가 된다.
    assert indexer.covered_through() == 99
    assert indexer.covers(99)
    assert indexer.fill_halt() is None


def test_the_boundary_is_the_max_number_when_no_fill_is_running(
    tmp_path: Path,
) -> None:
    """보강이 안 도는 중의 경계 = 편입된 최대 번호(옛 계약 그대로)."""
    indexer = fake_indexer(tmp_path, WindowedFakeEmbedder(), name="i1")
    assert indexer.covered_through() == 0
    indexer.admit(4, "요지 4", _words(4))
    assert indexer.covered_through() == 4


# -------------------------------------------------------- 살아있는 사건 우선


def test_the_fill_does_not_resurrect_an_item_retracted_mid_fill(
    tmp_path: Path,
) -> None:
    """보강 중 물러난 번호를 낡은 스냅샷이 되살리지 않는다."""
    indexer: ItemCorpusIndexer

    def withdraw_the_fourth() -> None:
        indexer.retract(4)

    indexer = fake_indexer(
        tmp_path, InterleavingEmbedder(withdraw_the_fourth, at_call=4), name="i1"
    )
    _fill(indexer, count=6, batch=1)

    assert not indexer.covers(4), "철거된 번호가 보강으로 되살아났다"
    assert indexer.covers(3) and indexer.covers(5)
    assert indexer.covered() == 5


def test_a_retraction_before_the_fill_registers_its_plan_still_wins(
    tmp_path: Path,
) -> None:
    """보강이 재료를 뜬 **뒤·계획 등록 전**에 낀 철거도 이긴다.

    배경 보강의 재료(rows)는 자기 연결의 스냅샷이라, 그 스냅샷과 계획 등록
    사이의 틈에 낀 철거가 표시 없이 지나가면 낡은 스냅샷이 물러난 몸체를
    되살린다 — 표시가 «계획에 있을 때만» 남던 회귀가 정확히 그 창이었다.
    """
    indexer = fake_indexer(tmp_path, WindowedFakeEmbedder(), name="i1")
    snapshot = _rows(6)  # 재료는 이미 떠 있다(4번 포함)
    indexer.retract(4)   # 그 틈의 살아있는 사건 — 계획 등록 전

    indexer.admit_many(snapshot, batch=1)

    assert not indexer.covers(4), "계획 등록 전의 철거를 낡은 스냅샷이 되살렸다"
    assert indexer.covers(3) and indexer.covers(6)
    assert indexer.covered() == 5


def test_a_live_registration_is_not_overwritten_by_the_stale_snapshot(
    tmp_path: Path,
) -> None:
    """보강 중 새로 등록된 본문을 스냅샷의 옛 본문이 덮지 않는다."""
    indexer: ItemCorpusIndexer
    fresh = "완전히새로운낱말 " * 6

    def rewrite_the_fourth() -> None:
        indexer.admit(4, "요지 4", fresh)

    indexer = fake_indexer(
        tmp_path, InterleavingEmbedder(rewrite_the_fourth, at_call=4), name="i1"
    )
    _fill(indexer, count=6, batch=1)

    hit = [
        ItemCorpusIndexer.item_number_of(match)
        for match in indexer.search("완전히새로운낱말", BREADTH)
    ]
    assert 4 in hit, "낡은 스냅샷이 새 본문을 덮었다"
    stale = [
        ItemCorpusIndexer.item_number_of(match)
        for match in indexer.search(_words(4), BREADTH)
    ]
    assert 4 not in stale


# ------------------------------------------------------------------ 중단


def test_a_cancelled_fill_says_so_and_leaves_the_boundary_where_it_stopped(
    tmp_path: Path,
) -> None:
    """거둠 = 멈춘 자리 + 사유. «다 찼다»로 세지 않는다."""
    indexer = fake_indexer(tmp_path, WindowedFakeEmbedder(), name="i1")
    groups = {"left": 2}

    def keep_going() -> bool:
        groups["left"] -= 1
        return groups["left"] >= 0

    admitted = _fill(indexer, count=6, batch=1, keep_going=keep_going)

    assert admitted == 2
    assert indexer.covered_through() == 2
    assert indexer.fill_halt() == FILL_STOP_REQUESTED
    # 거둠에는 예외 문면이 없다 — 상세 칸은 예외 갈래만의 것이다.
    assert indexer.fill_halt_detail() == ""


def test_a_dead_embedder_stops_the_fill_loudly_and_leaves_the_reason(
    tmp_path: Path,
) -> None:
    """임베더 사망 = 예외 그대로 + 사유 잔존 + 경계는 마지막 묶음 자리."""
    embedder = InterleavingEmbedder(lambda: None, at_call=0)
    embedder.fails_from = 3
    indexer = fake_indexer(tmp_path, embedder, name="i1")

    with pytest.raises(EmbeddingError):
        _fill(indexer, count=6, batch=1)

    assert indexer.covered_through() == 2
    assert indexer.fill_halt() == FILL_STOP_ERROR
    assert "EmbeddingError" in indexer.fill_halt_detail()


def test_a_halted_fill_may_be_started_again(tmp_path: Path) -> None:
    """중단의 해소는 다시 채우는 것뿐이다 — 재시작이 막혀 있지 않다."""
    indexer = fake_indexer(tmp_path, WindowedFakeEmbedder(), name="i1")
    _fill(indexer, count=6, batch=1, keep_going=lambda: False)
    assert indexer.fill_halt() is not None

    assert _fill(indexer, count=6, batch=1) == 6
    assert indexer.fill_halt() is None
    assert indexer.covered_through() == 6


def test_two_fills_at_once_are_refused_loudly(tmp_path: Path) -> None:
    """보강 둘이 겹치면 계획이 서로를 덮는다 — 조용히 이기지 않고 거절한다."""
    indexer: ItemCorpusIndexer
    refusal: Dict[str, str] = {}

    def start_a_second_fill() -> None:
        with pytest.raises(RuntimeError) as raised:
            indexer.admit_many(_rows(3), batch=1)
        refusal["why"] = str(raised.value)

    indexer = fake_indexer(
        tmp_path, InterleavingEmbedder(start_a_second_fill, at_call=2), name="i1"
    )
    _fill(indexer, count=4, batch=1)

    assert "already running" in refusal["why"]
    assert indexer.covered() == 4
