"""GraphView — 연결관계도.

seed 묶음 + 반경 + 예산으로 **무방향 BFS**를 돌려 위상만 답한다(잠정 —
병립이 같은 부모 한정이라 옆으로 한 칸이라 싸다). 요지·본문은 싣지 않는다.

규율 넷이 이 표면의 전부다:

- **visited = 다이아몬드 접기 + 구조 위배 관측**. 현재-축 순환을 만나면
  loud 로그 + 이상 표식 — 읽기는 쓰기의 성공을 가정하지 않는다.
- **삭제된 끝점은 표식만·확장 기점 아님** ⊥ **물러난 노드는 정상 확장**.
  후자가 물러난 몸체의 **주 도달로**다 — 여기서 숨기면 «현행에 공존»이
  표면에서 거짓이 된다.
- **중단 세 가지를 구분** — 반경 소진 ⊥ 경계 고갈 ⊥ 예산 초과.
- **밖으로 새 항목을 데려오지 않는다**: 간선 행은 **양 끝이 모두 창 안**인
  것만이다. 그래서 ``radius=0`` 이 곧 «S 안쪽 간선만»이 되고, 그게 prune 소비의
  질의다(:mod:`~lncontext.body.prune_material`).

★**간선 수집은 창이 닫힌 뒤 한 번 더 돈다**: 마지막 반경의 노드도 자기 간선을
내야 그 층 안쪽의 간선이 빠지지 않는다(``radius=0`` 이면 *모든* 노드가 그
경우다). 그 수집은 노드를 늘리지 않으므로 반경 의미를 깨지 않는다.

★**대체 간선의 «from» 쪽 조회가 2a에 없다**(``EdgeStore.superseded_by`` 는 to
쪽만 준다). 새 부품을 그 자리에 세우는 대신 **형제 스캔**으로 채운다 — 병립은
«같은 현재 부모»가 성립 조건이라(R21) 대체 대상은 언제나 현재 형제 안에
있다. 규율이 지켜진 저장소에서 이 스캔은 완전하고, 규율이 깨진 간선(부모를 건너뛴
대체)은 **관측되지 않는다** — 조용한 누락이라 보고 대상이다(2a 조회 부재).
"""

from __future__ import annotations

import logging
from typing import Dict, List, Optional, Sequence, Tuple

from lncontext.body.body_context import BodyContext
from lncontext.body.graph_edge_row import (
    CITATION,
    DERIVATION,
    PARALLEL,
    RELATED,
    GraphEdgeRow,
)
from lncontext.body.graph_result import (
    BOUNDARY_EXHAUSTED,
    BUDGET_EXCEEDED,
    RADIUS_EXHAUSTED,
    GraphResult,
)
from lncontext.body.node_mark import NodeMark
from lncontext.body.parallel_edge import ParallelEdge
from lncontext.body.tree_status import ANOMALY_CYCLE
from lncontext.body.read_rejection import ReadRejection
from lncontext.body.write_checks import fix_argument
from lncontext.interface_text import (
    NODE_STATE_ABSENT,
    TOOL_GET_LINKS_AROUND_NODES,
)

logger = logging.getLogger(__name__)

SURFACE = TOOL_GET_LINKS_AROUND_NODES

# 거절이 가리키는 «고칠 자리» — seed 묶음을 나르는 인자의 이름.
SEED_ARGUMENT = "seed_nos"


class GraphView:
    """seed + 반경 + 예산 → 끝점 표식과 간선 행. 위상만 답한다."""

    def __init__(self, ctx: BodyContext) -> None:
        self._items = ctx.items()
        self._edges = ctx.edges()
        self._projection = ctx.projection()

    def build(
        self,
        seeds: Sequence[int],
        radius: int,
        node_budget: Optional[int] = None,
    ) -> GraphResult:
        """창 하나. *radius* 0이면 seed 집합 안쪽 간선만(prune 소비).

        *node_budget* 은 **확장분에** 걸린다 — seed는 물어본 것 그 자체라
        자르지 않는다(자르면 «무엇을 물었나»가 조용히 달라진다). 잘린 자리는
        중단 사유 «예산 초과»가 어디서·얼마나로 말한다.
        """
        if radius < 0:
            raise ValueError(
                f"radius cannot be negative: {radius} — pass 0 for the edges "
                "inside the seed set"
            )
        if node_budget is not None and node_budget < 1:
            raise ValueError(
                f"node_budget has to be 1 or more: {node_budget} — pass None "
                "for no node limit"
            )
        window = self._seeds_checked(seeds)

        marks: Dict[int, NodeMark] = {}
        visited: Dict[int, int] = {}
        for seed in window:
            visited[seed] = 0
            self._mark(seed, marks)
        incident: Dict[int, Tuple[GraphEdgeRow, ...]] = {}
        unexpanded: List[int] = []
        dropped = 0
        budget_hit = False
        frontier: List[int] = list(window)
        hop = 0
        ran_dry = False

        while hop < radius:
            if not frontier:
                ran_dry = True  # 그래프가 반경보다 작다 — 경계 고갈.
                break
            following: List[int] = []
            for node in frontier:
                if not marks[node].is_expandable():
                    continue  # 삭제된 끝점은 확장 기점이 아니다.
                rows = self._incident_edges(node, marks)
                incident[node] = rows
                for neighbour in self._other_ends(rows, node):
                    if neighbour in visited:
                        continue  # 다이아몬드 접기.
                    if node_budget is not None and len(visited) >= node_budget:
                        budget_hit = True
                        dropped += 1
                        if node not in unexpanded:
                            unexpanded.append(node)
                        continue
                    visited[neighbour] = hop + 1
                    self._mark(neighbour, marks)
                    following.append(neighbour)
            frontier = following
            hop += 1

        for node in visited:
            if node in incident or not marks[node].is_expandable():
                continue
            incident[node] = self._incident_edges(node, marks)

        rows = self._inside(incident, visited)
        stop = (
            BUDGET_EXCEEDED
            if budget_hit
            else BOUNDARY_EXHAUSTED
            if ran_dry
            else RADIUS_EXHAUSTED
        )
        result = GraphResult(
            seeds=window,
            radius=radius,
            marks=[marks[node] for node in visited],
            edges=rows,
            stop_reason=stop,
            unexpanded=unexpanded,
            dropped=dropped,
            anomalies=self._cycles(rows),
        )
        logger.debug(
            "links around nodes — seeds %d, radius %d, nodes %d, "
            "edges %d, stop %s",
            len(window),
            radius,
            len(visited),
            len(rows),
            stop,
        )
        return result

    # ------------------------------------------------------------------ 내부

    def _seeds_checked(self, seeds: Sequence[int]) -> Tuple[int, ...]:
        """중복 접기 + 부재 loud 거절(어느 번호가 없는지 전량 동반)."""
        window: List[int] = []
        for seed in seeds:
            if seed not in window:
                window.append(seed)
        # 빈 목록은 여기 안 온다 — «최소 원소 1»은 선언이 지고 광고한다.
        missing = tuple(
            seed for seed in window if self._items.head(seed) is None
        )
        if missing:
            raise ReadRejection(
                SURFACE,
                fix_argument(
                    "seeds_absent",
                    SEED_ARGUMENT,
                    node_no=missing[0],
                    node_state=NODE_STATE_ABSENT,
                    actual=list(missing),
                ),
            )
        return tuple(window)

    def _mark(self, item_no: int, marks: Dict[int, NodeMark]) -> NodeMark:
        """끝점 표식 — 한 번 계산해 창 안에서 재사용한다."""
        found = marks.get(item_no)
        if found is not None:
            return found
        head = self._items.head(item_no)
        if head is None:
            logger.error(
                "structural violation — an edge points at node %d, which "
                "has no revision column",
                item_no,
            )
        deleted = head is not None and head.is_deletion()
        successor = None if deleted else self._projection.successor_of(item_no)
        mark = NodeMark(
            item_no=item_no,
            is_deleted=deleted,
            is_withdrawn=successor is not None,
            successor_no=successor,
        )
        marks[item_no] = mark
        return mark

    def _incident_edges(
        self, item_no: int, marks: Dict[int, NodeMark]
    ) -> Tuple[GraphEdgeRow, ...]:
        """이 노드에 닿는 간선 전량(세 종류와 related 연결·양 방향) — 위상만."""
        rows: List[GraphEdgeRow] = []
        pair = self._edges.derivation_of(item_no)
        if pair is not None:
            rows.append(
                GraphEdgeRow(
                    from_no=pair.item_no,
                    to_no=pair.current_parent,
                    kind=DERIVATION,
                    from_mark=self._mark(pair.item_no, marks),
                    to_mark=self._mark(pair.current_parent, marks),
                    born_parent=pair.born_parent,
                    has_migrated=pair.has_migrated(),
                )
            )
        for child in self._edges.children_current(item_no):
            child_pair = self._edges.derivation_of(child)
            if child_pair is None:  # children_current가 준 것이니 있어야 한다.
                logger.error(
                    "structural violation — node %d has a current child %d "
                    "with no derivation row",
                    item_no,
                    child,
                )
                continue
            rows.append(
                GraphEdgeRow(
                    from_no=child,
                    to_no=child_pair.current_parent,
                    kind=DERIVATION,
                    from_mark=self._mark(child, marks),
                    to_mark=self._mark(child_pair.current_parent, marks),
                    born_parent=child_pair.born_parent,
                    has_migrated=child_pair.has_migrated(),
                )
            )
        for citation in (
            self._edges.citations_from(item_no)
            + self._edges.citations_to(item_no)
        ):
            rows.append(
                GraphEdgeRow(
                    from_no=citation.from_no,
                    to_no=citation.to_no,
                    kind=CITATION,
                    from_mark=self._mark(citation.from_no, marks),
                    to_mark=self._mark(citation.to_no, marks),
                )
            )
        # related 연결 — 방향이 없는 이웃이라 BFS가 근거 인용처럼 넓혀 간다.
        for link in self._edges.related_links_of(item_no):
            rows.append(
                GraphEdgeRow(
                    from_no=link.from_no,
                    to_no=link.to_no,
                    kind=RELATED,
                    from_mark=self._mark(link.from_no, marks),
                    to_mark=self._mark(link.to_no, marks),
                )
            )
        successor_edge = self._edges.superseded_by(item_no)
        parallels: List[ParallelEdge] = (
            [] if successor_edge is None else [successor_edge]
        )
        parallels.extend(self._edges.complements_of(item_no))
        parallels.extend(self._supersessions_from(item_no))
        for edge in parallels:
            rows.append(
                GraphEdgeRow(
                    from_no=edge.from_no,
                    to_no=edge.to_no,
                    kind=PARALLEL,
                    from_mark=self._mark(edge.from_no, marks),
                    to_mark=self._mark(edge.to_no, marks),
                    attr=edge.attr,
                    ground_knot_no=edge.ground_knot,
                    ground_disposition=None
                    if edge.ground_knot is None
                    else self._projection.disposition_of(edge.ground_knot),
                )
            )
        return tuple(rows)

    def _supersessions_from(self, item_no: int) -> Tuple[ParallelEdge, ...]:
        """이 노드가 **대체한** 간선들 — 형제 스캔으로 찾는다(위 도크 참조)."""
        pair = self._edges.derivation_of(item_no)
        if pair is None:
            return ()
        found: List[ParallelEdge] = []
        for sibling in self._edges.children_current(pair.current_parent):
            if sibling == item_no:
                continue
            edge = self._edges.superseded_by(sibling)
            if edge is not None and edge.from_no == item_no:
                found.append(edge)
        return tuple(found)

    @staticmethod
    def _other_ends(
        rows: Sequence[GraphEdgeRow], item_no: int
    ) -> Tuple[int, ...]:
        """간선들이 데려오는 이웃 번호(중복 접기·자기 제외)."""
        ends: List[int] = []
        for row in rows:
            for end in (row.from_no, row.to_no):
                if end != item_no and end not in ends:
                    ends.append(end)
        return tuple(ends)

    @staticmethod
    def _inside(
        incident: Dict[int, Tuple[GraphEdgeRow, ...]],
        visited: Dict[int, int],
    ) -> Tuple[GraphEdgeRow, ...]:
        """양 끝이 모두 창 안인 간선만 — 중복은 좌표로 접는다."""
        kept: List[GraphEdgeRow] = []
        seen: List[Tuple[str, int, int, Optional[str]]] = []
        for rows in incident.values():
            for row in rows:
                if row.from_no not in visited or row.to_no not in visited:
                    continue
                if row.key() in seen:
                    continue
                seen.append(row.key())
                kept.append(row)
        return tuple(kept)

    @staticmethod
    def _cycles(
        rows: Sequence[GraphEdgeRow],
    ) -> Tuple[Tuple[int, str], ...]:
        """관측된 간선 안에서 현재-축 순환 찾기 — 조용히 넘기지 않는다."""
        upward: Dict[int, int] = {
            row.from_no: row.to_no for row in rows if row.kind == DERIVATION
        }
        found: List[Tuple[int, str]] = []
        for start in upward:
            cursor: Optional[int] = upward.get(start)
            steps = 0
            while cursor is not None and steps <= len(upward):
                if cursor == start:
                    logger.error(
                        "structural violation — node %d sits in a cycle on "
                        "the current-parent axis (observed while walking "
                        "links)",
                        start,
                    )
                    found.append((start, ANOMALY_CYCLE))
                    break
                cursor = upward.get(cursor)
                steps += 1
        return tuple(found)
