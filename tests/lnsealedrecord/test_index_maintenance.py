"""유지보수 방아쇠 — 배경에서 판을 세우고 재구축한다.

동작설계의 검증 여섯째 앞쪽: **배경 판 세우기 뒤에도 답이 같다.** 유지보수는
«무엇을 답하나»를 바꾸지 않는다 — 바꾸는 것은 «얼마나 많은 행을 재나»뿐이고, 그
사실이 깨지면 회수율의 손실이 조용한 오답으로 나간다.

★**방아쇠는 죽지 않는다**: 유지보수가 실패해도 색인은 그
전의 판으로 계속 답해야 하므로, 방아쇠는 예외를 배경 스레드로 올리는 대신 크게
로그하고 **무슨 일이 있었나를 문장으로** 돌려준다.
"""

from __future__ import annotations

from pathlib import Path
from index_stage import (
    ClusteredVectors,
    numbers_of,
    open_index,
    plant,
    stage_policy,
)

from lnsealedrecord.disk_region_index import DiskRegionIndex
from lnsealedrecord.index_ledger import NO_EPOCH
from lnsealedrecord.index_maintenance import IndexMaintenance
from lnsealedrecord.result_breadth import ResultBreadth

BREADTH = ResultBreadth(cap=10)


def test_a_quiet_index_asks_for_nothing(tmp_path: Path) -> None:
    """조건이 안 서면 방아쇠는 조용하다 — «할 일 없음»도 소음이다."""
    index = open_index(tmp_path, policy=stage_policy(routing_threshold=10_000))
    plant(index, ClusteredVectors(), items=20)

    assert IndexMaintenance(index).consider() == ()
    assert index.epoch_number() == NO_EPOCH


def test_the_trigger_stands_the_plate_and_the_answer_stays(
    tmp_path: Path,
) -> None:
    """판을 세운 뒤에도 답이 같다 — 유지보수는 «무엇을»이 아니라 «얼마나»다."""
    material = ClusteredVectors()
    index = open_index(tmp_path)
    plant(index, material, items=1_000)
    query = material.query()
    before = numbers_of(index.search(query, BREADTH))

    said = IndexMaintenance(index).consider()

    assert any("routing epoch" in one for one in said), said
    assert index.epoch_number() == 1
    assert numbers_of(index.search(query, BREADTH)) == before


def test_the_trigger_rebuilds_when_the_dead_rows_pile_up(
    tmp_path: Path,
) -> None:
    """죽은 행이 문턱을 넘으면 재구축이 먼저 돈다 — 그 뒤가 학습의 참값이다."""
    material = ClusteredVectors()
    index = open_index(
        tmp_path,
        policy=stage_policy(routing_threshold=100_000, rebuild_ratio=0.3),
    )
    plant(index, material, items=100)
    query = material.query()
    for item_no in range(1, 51):
        index.retract(item_no)
    before = numbers_of(index.search(query, BREADTH))

    said = IndexMaintenance(index).consider()

    assert any("index rebuild" in one for one in said), said
    assert index.row_totals() == (150, 150)
    assert numbers_of(index.search(query, BREADTH)) == before


def test_a_failing_step_is_reported_not_raised(tmp_path: Path) -> None:
    """실패는 배경 스레드를 죽이지 않고 문장으로 나온다."""
    index = _refusing(tmp_path)
    said = IndexMaintenance(index).consider()

    assert any(
        "failed" in one and "중심을 못 세운다" in one for one in said
    )


def _refusing(root: Path) -> DiskRegionIndex:
    """학습에서 죽는 색인 한 벌 — 무대의 재료는 정상이다."""
    index = open_index(root)
    plant(index, ClusteredVectors(), items=20)

    def dies() -> bool:
        raise RuntimeError("중심을 못 세운다")

    index.wants_training = lambda: True     # type: ignore[method-assign]
    index.train = dies                      # type: ignore[method-assign]
    return index


def test_the_trigger_leaves_the_index_answering_after_a_failure(
    tmp_path: Path,
) -> None:
    """실패 뒤에도 색인은 그 전의 판으로 계속 답한다."""
    material = ClusteredVectors()
    index = _refusing(tmp_path)
    query = material.query()

    IndexMaintenance(index).consider()

    assert len(index.search(query, BREADTH)) > 0
