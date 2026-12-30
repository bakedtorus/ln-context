"""라우팅 판 — 회수율과 판 세우기의 계약.

동작설계의 검증 둘째: **합성 군집 벡터에서 판을 세운 뒤 예산 규칙의 recall@10이
전수 대비 0.95 이상.** 전수 경로가 이미 «정확»으로 고정돼 있으므로
(``test_disk_region_index``), 여기서 재는 것은 라우팅이 그 정확을 얼마나 지키느냐다.
실 분포에서의 같은 물음은 ``test_index_real_corpus`` 가 진다 — 합성만으로는 실
분포에서 샌다.

★**작은 무대가 제품에 대해 말하려면 후보의 비중이 같아야 한다**: 회수율은 «전체의
몇 분의 몇을 보느냐»의 함수다. 예산 규칙은 그 비중을 **직접** 쥐므로(비율이 곧
비중이다) 무대는 비율을 제품 값으로 둔 채 예산 하한만 규모에 맞춰 내린다 — 제품
하한을 그대로 두면 이 규모에서는 예산이 코퍼스를 덮어 라우팅이 전수와 같아진다.

★**큰 무대는 잠긴다**: 설계가 든 5만 행 무대는 이 기계에서 ~10초라 게이트의 매
실행에 실을 수 없다. ``LN_CONTEXT_SLOW_TESTS`` 를 세우면 돈다 — 없앤 것이 아니라
**문을 달아 둔 것**이다(조용히 안 도는 시험을 만들지 않는다).
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import List, Tuple

import pytest
from index_stage import (
    ClusteredVectors,
    numbers_of,
    open_index,
    plant,
    stage_policy,
)

from lnsealedrecord.disk_region_index import DiskRegionIndex
from lnsealedrecord.index_ledger import NO_EPOCH
from lnsealedrecord.result_breadth import ResultBreadth

BREADTH = ResultBreadth(cap=10)
# 설계가 요구한 바닥 — 이 아래로 내려가면 라우팅이 «정확»을 못 지킨 것이다.
RECALL_FLOOR = 0.95
SLOW_TESTS = "LN_CONTEXT_SLOW_TESTS"


def _recall_at_ten(
    index: DiskRegionIndex,
    material: ClusteredVectors,
    queries: int = 100,
) -> Tuple[float, int]:
    """전수 답을 먼저 받아 두고, 판을 세운 뒤 같은 질의로 재어 겹침 비율.

    같은 색인에서 두 경로를 재는 것이 요점이다 — 다른 색인이면 «벡터가 다른가»와
    «라우팅이 놓쳤나»가 갈리지 않는다.
    """
    asked: List[List[float]] = [material.query() for _ in range(queries)]
    before = [numbers_of(index.search(one, BREADTH)) for one in asked]
    assert index.epoch_number() == NO_EPOCH
    assert index.train() is True
    after = [numbers_of(index.search(one, BREADTH)) for one in asked]
    hit = sum(
        len(set(left) & set(right)) for left, right in zip(before, after)
    )
    total = sum(len(one) for one in before)
    return hit / total, index.epoch_number()


def test_routing_keeps_the_exhaustive_top_ten(tmp_path: Path) -> None:
    """예산 규칙의 recall@10 ≥ 0.95 — 라우팅이 정확을 지킨다."""
    material = ClusteredVectors()
    index = open_index(tmp_path)
    plant(index, material, items=2_000, chunks_each=3)

    recall, epoch = _recall_at_ten(index, material)

    assert epoch == 1
    assert recall >= RECALL_FLOOR, recall


@pytest.mark.skipif(
    not os.environ.get(SLOW_TESTS),
    reason=f"큰 무대(5만 행)는 {SLOW_TESTS} 를 세울 때만 돈다",
)
def test_routing_keeps_the_top_ten_at_the_designed_scale(
    tmp_path: Path,
) -> None:
    """설계가 든 5만 행 무대 — **제품 버킷 목표 그대로**."""
    material = ClusteredVectors(clusters=200)
    index = open_index(tmp_path, policy=stage_policy(bucket_target=720))
    plant(index, material, items=16_667, chunks_each=3)

    recall, _ = _recall_at_ten(index, material)

    assert recall >= RECALL_FLOOR, recall


def test_a_new_row_sits_in_the_current_plate_without_retraining(
    tmp_path: Path,
) -> None:
    """새 조각은 현재 판의 가장 가까운 중심에 앉는다 — 판을 다시 안 세운다."""
    material = ClusteredVectors()
    index = open_index(tmp_path)
    plant(index, material, items=1_200)
    assert index.train() is True
    epoch = index.epoch_number()

    planted = plant(index, material, items=1, first=9_001)
    query = [float(one) for one in planted[9_001][0]]

    assert index.epoch_number() == epoch          # 판은 그대로다
    assert numbers_of(index.search(query, ResultBreadth(cap=1))) == [9_001]


def test_no_plate_stands_below_the_routing_threshold(tmp_path: Path) -> None:
    """문턱 아래에서는 판을 아예 안 세운다 — 전수가 정확하고 빠르다."""
    index = open_index(tmp_path, policy=stage_policy(routing_threshold=10_000))
    plant(index, ClusteredVectors(), items=100)

    assert index.wants_training() is False
    assert index.epoch_number() == NO_EPOCH


def test_the_plate_is_rebuilt_when_the_rows_grow_past_the_ratio(
    tmp_path: Path,
) -> None:
    """판을 세운 뒤 늘어난 행이 그때 행 수의 비율을 넘으면 다시 세운다."""
    material = ClusteredVectors()
    index = open_index(tmp_path, policy=stage_policy(retrain_ratio=0.3))
    plant(index, material, items=400)                    # 1,200행
    assert index.train() is True
    assert index.wants_training() is False

    plant(index, material, items=200, first=1_001)       # +600행 = 50%

    assert index.wants_training() is True
    assert index.train() is True
    assert index.epoch_number() == 2
