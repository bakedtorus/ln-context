"""GraphResult — 연결관계도 한 번의 응답.

**중단 세 가지를 구분해 말한다**: 반경 소진(정상) ⊥ 경계 고갈(그래프가
반경보다 작다) ⊥ 예산 초과(어디서·얼마나 잘렸나). 한 «끝»으로 뭉치면 «더 없다»와
«더 못 봤다»가 같은 화면이 되고, 그 화면을 읽는 쪽은 없는 것을 없다고 믿는다.

담는 것: 끝점 표식들 + 간선 행들 + 중단 사유(+ 예산이면 어디서·얼마나) + 관측된
구조 위배. **요지·본문은 없다** — 위상만 답한다.
"""

from __future__ import annotations

from typing import Dict, Optional, Sequence, Tuple

from lncontext.body.graph_edge_row import GraphEdgeRow
from lncontext.body.node_mark import NodeMark
from lncontext.interface_text import (
    STOP_GRAPH_EXHAUSTED,
    STOP_NODE_MAX_REACHED,
    STOP_RADIUS_EXHAUSTED,
    STOP_REASON_TOKENS,
)

# 중단 사유 셋 — 이 어휘가 세 사정을 갈라 놓는다. 토큰의 정본은
# 카탈로그다(:mod:`lncontext.interface_text`).
RADIUS_EXHAUSTED = STOP_RADIUS_EXHAUSTED
BOUNDARY_EXHAUSTED = STOP_GRAPH_EXHAUSTED
BUDGET_EXCEEDED = STOP_NODE_MAX_REACHED

STOP_REASONS: Tuple[str, ...] = STOP_REASON_TOKENS


class GraphResult:
    """끝점 표식 + 간선 행 + 중단 사유 + 이상 표식."""

    def __init__(
        self,
        seeds: Sequence[int],
        radius: int,
        marks: Sequence[NodeMark],
        edges: Sequence[GraphEdgeRow],
        stop_reason: str,
        unexpanded: Sequence[int] = (),
        dropped: int = 0,
        anomalies: Sequence[Tuple[int, str]] = (),
    ) -> None:
        if stop_reason not in STOP_REASONS:
            raise ValueError(
                f"stop reason outside the vocabulary: {stop_reason!r} — "
                f"allowed reasons {STOP_REASONS}; the three are not merged "
                "into one end-of-walk value"
            )
        self._seeds: Tuple[int, ...] = tuple(seeds)
        self._radius = radius
        self._marks: Tuple[NodeMark, ...] = tuple(marks)
        self._edges: Tuple[GraphEdgeRow, ...] = tuple(edges)
        self._stop_reason = stop_reason
        self._unexpanded: Tuple[int, ...] = tuple(unexpanded)
        self._dropped = dropped
        self._anomalies: Tuple[Tuple[int, str], ...] = tuple(anomalies)

    def seeds(self) -> Tuple[int, ...]:
        """물어본 seed 묶음(중복 접힌 뒤)."""
        return self._seeds

    def radius(self) -> int:
        """물어본 반경 — 0이면 seed 집합 **안쪽 간선만**(prune 소비)."""
        return self._radius

    def marks(self) -> Tuple[NodeMark, ...]:
        """창에 든 노드들의 끝점 표식 — 요지는 없다(위상만)."""
        return self._marks

    def mark_of(self, item_no: int) -> Optional[NodeMark]:
        """그 번호의 표식 — 창 밖이면 ``None``."""
        index: Dict[int, NodeMark] = {
            mark.item_no: mark for mark in self._marks
        }
        return index.get(item_no)

    def numbers(self) -> Tuple[int, ...]:
        """창에 든 번호 전량."""
        return tuple(mark.item_no for mark in self._marks)

    def edges(self) -> Tuple[GraphEdgeRow, ...]:
        """간선 행 전량 — 양 끝이 모두 창 안인 것만(밖으로 새지 않는다)."""
        return self._edges

    def edges_of(self, item_no: int) -> Tuple[GraphEdgeRow, ...]:
        """그 번호에 닿는 간선들 — 방향 무관(BFS가 무방향이다)."""
        return tuple(
            edge
            for edge in self._edges
            if item_no in (edge.from_no, edge.to_no)
        )

    def stop_reason(self) -> str:
        """왜 여기서 멈췄나 — 셋 중 하나."""
        return self._stop_reason

    def unexpanded(self) -> Tuple[int, ...]:
        """예산 때문에 못 편 노드들 — «어디서» 잘렸나."""
        return self._unexpanded

    def dropped(self) -> int:
        """예산 때문에 창에 못 들인 이웃 수 — «얼마나» 잘렸나."""
        return self._dropped

    def anomalies(self) -> Tuple[Tuple[int, str], ...]:
        """관측된 구조 위배 (번호·표식) — 읽기는 쓰기의 성공을 가정하지 않는다."""
        return self._anomalies
