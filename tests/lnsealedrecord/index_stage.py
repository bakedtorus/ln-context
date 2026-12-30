"""디스크 색인 시험의 무대 — 실 파일·실 sqlite·손으로 쥔 벡터.

임베더가 없다: 이 층의 계약은 «조각과 벡터를 받아 어떻게 눕히고 어떻게 답하나»
이고, 무엇을 임베드했는지는 항목 층의 앎이다(그 층의 시험은
``tests/body/test_corpus_*`` 가 진다). 그래서 여기서는 벡터를 직접 만들어 넣고,
정답지도 같은 벡터로 손수 계산한다.

수치(차원·군집 수·퍼짐·버킷 목표·예산)는 전부 **시험이 고른 값**이다 — 값의 SSOT는
:mod:`~lncontextservice.surface.surface_settings` 이고, 여기 적힌 수는 «라우팅이 실제로
서는 가장 작은 무대»를 세우기 위한 것이다.
"""

from __future__ import annotations

from pathlib import Path
from typing import Dict, List, Sequence, Tuple

import numpy as np
import numpy.typing as npt

from lnsealedrecord.disk_region_index import DiskRegionIndex
from lnsealedrecord.document_chunk import DocumentChunk
from lnsealedrecord.index_layout import IndexLayout
from lnsealedrecord.region_match import RegionMatch
from lnsealedrecord.result_breadth import ResultBreadth
from lnsealedrecord.routing_policy import RoutingPolicy
from lnsealedrecord.vector_matrix import STORED_DTYPE, SCORING_DTYPE

# 시험 세대 — 색인 디렉터리의 이름이 된다.
GENERATION = "test-embedder|index"

_Rows = npt.NDArray[np.float32]


def stage_policy(
    bucket_target: int = 86,
    routing_threshold: int = 1_000,
    retrain_ratio: float = 0.3,
    rebuild_ratio: float = 0.3,
    budget_share: float = 0.2,
    budget_floor: int = 200,
    budget_ceiling: int = 20_000,
) -> RoutingPolicy:
    """라우팅이 **실제로 서는** 작은 무대의 값 한 벌.

    문턱을 낮추고 예산 하한을 내려, 질의가 보는 후보의 **비중**(코퍼스 대비)을
    제품 규모의 것과 같은 자리에 둔다 — 회수율은 그 비중의 함수이므로, 하한을
    제품 값으로 두면 이 규모에서는 예산이 코퍼스를 통째로 덮어 라우팅이 전수와
    같아지고 무대가 아무 말도 못 한다. 비율은 제품 값 그대로다.
    """
    return RoutingPolicy(
        bucket_target=bucket_target,
        routing_threshold=routing_threshold,
        retrain_ratio=retrain_ratio,
        rebuild_ratio=rebuild_ratio,
        budget_share=budget_share,
        budget_floor=budget_floor,
        budget_ceiling=budget_ceiling,
    )


def open_index(
    root: Path, name: str = "one", policy: RoutingPolicy | None = None
) -> DiskRegionIndex:
    """*root* 아래 *name* 자리의 색인 한 벌(같은 이름 = 같은 색인 파일)."""
    return DiskRegionIndex(
        IndexLayout.beside(
            str(root / name / "embed_cache.sqlite3"), GENERATION
        ),
        policy if policy is not None else stage_policy(),
    )


def pieces(item_no: int, count: int) -> List[DocumentChunk]:
    """그 항목의 조각 *count* 개 — 구간 표식과 원문이 항목마다 다르다."""
    return [
        DocumentChunk(f"§{order}", f"항목 {item_no} 조각 {order}")
        for order in range(count)
    ]


class ClusteredVectors:
    """군집 구조가 있는 합성 벡터 — 라우팅이 답할 수 있는 재료.

    ★**균등 난수는 재료가 아니다**: 고차원 균등 난수에는 이웃 구조가 없어 어떤
    라우팅도 회수율을 못 낸다(그 무대에서 잰 회수율은 색인이 아니라 재료를 잰
    것이다). 그래서 중심 몇 개 둘레의 좁은 구름으로 만든다.
    """

    def __init__(
        self,
        dimension: int = 64,
        clusters: int = 40,
        spread: float = 0.15,
        seed: int = 20260906,
    ) -> None:
        self._dimension = dimension
        self._spread = spread
        self._rng = np.random.default_rng(seed)
        centers = self._rng.normal(size=(clusters, dimension))
        self._centers = centers / np.linalg.norm(
            centers, axis=1, keepdims=True
        )

    def dimension(self) -> int:
        return self._dimension

    def rows(self, count: int) -> _Rows:
        """한 군집 둘레의 단위 벡터 *count* 개."""
        center = self._centers[self._rng.integers(len(self._centers))]
        drawn = center + self._spread * self._rng.normal(
            size=(count, self._dimension)
        )
        return _united(drawn)

    def query(self) -> List[float]:
        """군집 하나 둘레의 질의 벡터 한 개."""
        return [float(one) for one in self.rows(1)[0]]

    def scatter(self, count: int) -> List[float]:
        """어느 군집과도 멀 것 없는 벡터 한 개(잡음) — 대조군용."""
        del count
        drawn = self._rng.normal(size=(1, self._dimension))
        return [float(one) for one in _united(drawn)[0]]


def plant(
    index: DiskRegionIndex,
    material: ClusteredVectors,
    items: int,
    chunks_each: int = 3,
    first: int = 1,
) -> Dict[int, _Rows]:
    """항목 *items* 개를 편입하고 **넣은 벡터**를 번호별로 돌려준다.

    돌려주는 벡터가 정답지의 재료다 — 색인이 무엇을 저장했는지가 아니라 «무엇을
    넣었는지»에서 기준을 계산해야 색인의 답을 독립적으로 검증한다.
    """
    planted: Dict[int, _Rows] = {}
    for offset in range(items):
        item_no = first + offset
        rows = material.rows(chunks_each)
        index.admit(item_no, pieces(item_no, chunks_each), rows.tolist())
        planted[item_no] = rows
    return planted


def exhaustive(
    planted: Dict[int, _Rows],
    query: Sequence[float],
    breadth: ResultBreadth,
) -> List[Tuple[int, float]]:
    """메모리 전수 기준 — 항목마다 최고 조각, 점수 내림차순, 폭만큼.

    저장 형식(float16)을 **그대로 흉내낸다**: 기준이 float32 원본으로 계산되면
    «색인이 틀렸다»와 «저장 형식이 반올림했다»가 한 얼굴이 된다.
    """
    unit = _united(np.asarray([query], dtype=SCORING_DTYPE))[0]
    scored: List[Tuple[int, float]] = []
    for item_no, rows in planted.items():
        stored = np.asarray(
            rows.astype(STORED_DTYPE), dtype=SCORING_DTYPE
        )
        scored.append((item_no, float(np.max(stored @ unit))))
    scored.sort(key=lambda one: one[1], reverse=True)
    return [
        (item_no, score)
        for item_no, score in breadth.selected(
            [(one, one[1]) for one in scored]
        )
    ]


def numbers_of(matches: Sequence[RegionMatch]) -> List[int]:
    """히트가 가리키는 항목 번호들(순위 그대로)."""
    return [int(match.path()) for match in matches]


def _united(matrix: _Rows) -> _Rows:
    norms = np.linalg.norm(matrix, axis=1, keepdims=True)
    norms[norms == 0.0] = 1.0
    united: _Rows = np.asarray(matrix / norms, dtype=SCORING_DTYPE)
    return united
