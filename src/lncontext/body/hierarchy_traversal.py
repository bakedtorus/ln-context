"""HierarchyTraversal — 계층구조 한 질의의 **지연 열거**.

열거는 :class:`~lncontext.body.hierarchy_view.HierarchyView` 가 정한 기점 아래를
너비 우선으로 돌고(자식은 번호순), 노드마다 걸음 하나(:class:`HierarchyStep`)를
**순회 위치**와 함께 낸다. 위치는 그 걸음이 열거 순서의 몇 번째인가이고, 같은
트리 세대·같은 질의에서 언제나 같은 노드를 가리킨다 — 재개 좌표가 기대는 유일한
사실이 이것이다(노드 상한도 열거 순서로 먹으므로 위치와 함께 결정적이다).

★**지연이라 페이지가 싸다**: 걸음은 부르는 쪽이 당길 때만 돈다. 재개 위치 앞의
걸음은 트리 모양(자식 목록·표의 행)만 보고 행을 조립하지 않으며, 페이지가 차면
부르는 쪽이 당기기를 멈추므로 뒤쪽은 걷지 않는다. 앞쪽을 다시 걷는 비용은 남는다
(재개 좌표가 대기열을 싣지 않는다) — 측정되면 고도화할 자리다.

★**차례 세우기(층 절 순서 → 절 안 번호 내림차순)는 한 페이지 안에서만 돈다**
(:meth:`HierarchyTraversal.report`): 페이지를 이으면 열거 순서가 되고, 각 페이지
안은 종전의 차례다. 페이지가 하나면(커서 없는 전량) 종전 답과 같다.

★**표에 행이 없는 현행 노드**는 종전처럼 loud error + 그 자리 재구축 한 번이다.
재구축 뒤에는 이미 낸 위치를 건너뛴다 — 결손이 드러나는 것은 그 노드의 부모를
처리할 때이고 걸음은 처리 **뒤에** 나가므로, 이미 낸 위치의 노드는 재구축 전과
같다.
"""

from __future__ import annotations

import logging
from collections import deque
from dataclasses import dataclass
from typing import (
    TYPE_CHECKING,
    Deque,
    Dict,
    Iterator,
    List,
    Optional,
    Sequence,
    Tuple,
)

from lncontext.body.hierarchy_report import HierarchyReport
from lncontext.body.hierarchy_row import HierarchyRow
from lncontext.body.schema import ROOT_ITEM_NO
from lncontext.body.tree_state_gate import TreeStateRowMissing
from lncontext.body.tree_state_reading import TreeStateReading
from lncontext.body.tree_state_row import TreeStateRow
from lncontext.interface_text import CLOSE_BASIS_FOLLOWUP
from lncontext.body.tree_status import (
    ANOMALY_CYCLE,
    TRUNCATED_BY_BUDGET,
    TRUNCATED_BY_DEPTH,
)

if TYPE_CHECKING:
    from lncontext.body.edge_store import EdgeStore
    from lncontext.body.item_store import ItemStore
    from lncontext.body.process_definition import ProcessDefinition
    from lncontext.body.projection import Projection
    from lncontext.body.tree_state_gate import TreeStateGate

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class HierarchyStep:
    """열거의 걸음 하나 — 위치 · (필터를 지났으면) 행 · 그 노드의 이상 표식."""

    position: int
    item_no: int
    row: Optional[HierarchyRow]
    anomalies: Tuple[str, ...] = ()


@dataclass(frozen=True)
class _Walked:
    """처리를 마친 노드 하나 — 행은 아직 조립하지 않은 트리 모양."""

    item_no: int
    depth: int
    row: TreeStateRow
    truncated_by: Optional[str]
    dropped: int
    anomalies: Tuple[str, ...]


class HierarchyTraversal:
    """한 질의(기점·필터·깊이·노드 상한)의 열거 — 위치에서 당겨 읽는다."""

    def __init__(
        self,
        *,
        surface: str,
        anchor: int,
        origin_given: bool,
        state_filter: Optional[Tuple[str, ...]],
        stage_filter: Optional[Tuple[str, ...]],
        row_depth: Optional[int],
        depth_limit: Optional[int],
        node_budget: Optional[int],
        gate: "TreeStateGate",
        items: "ItemStore",
        edges: "EdgeStore",
        projection: "Projection",
        process: "ProcessDefinition",
    ) -> None:
        self._surface = surface
        self._anchor = anchor
        self._origin_given = origin_given
        self._state_filter = state_filter
        self._stage_filter = stage_filter
        self._row_depth = row_depth
        self._depth_limit = depth_limit
        self._node_budget = node_budget
        self._gate = gate
        self._items = items
        self._edges = edges
        self._projection = projection
        self._process = process
        self._reading: TreeStateReading = gate.reading(surface)
        self._budget_cut = False
        self._exhausted = False

    # ------------------------------------------------------------------ 값

    def origin(self) -> int:
        """열거의 기점 — «전체»면 프로젝트 루트(행으로는 안 나온다)."""
        return self._anchor

    def is_fallback(self) -> bool:
        """표를 못 고쳐 트리 순회로 답하고 있는가."""
        return self._reading.is_fallback()

    def budget_cut(self) -> bool:
        """노드 상한이 열거를 잘랐는가 — **다 걸은 뒤에만** 온전한 답이다.

        상한은 열거 순서로 먹으므로 자름은 어느 위치에서든 날 수 있고, 다 걷기
        전에 물으면 «아직 못 본 자름»을 «없음»으로 말하게 된다 — 그래서 loud다.
        """
        if not self._exhausted:
            raise RuntimeError(
                "budget_cut() asked before the walk was exhausted — the "
                "answer would hide a cut that is still ahead"
            )
        return self._budget_cut

    def is_exhausted(self) -> bool:
        """열거를 끝까지 당겼는가."""
        return self._exhausted

    # ------------------------------------------------------------------ 열거

    def steps(self, start: int = 0) -> Iterator[HierarchyStep]:
        """*start* 위치부터의 걸음들 — 앞쪽은 걷되 행을 조립하지 않는다."""
        if start < 0:
            raise ValueError(f"traversal start cannot be negative: {start}")
        emitted = 0
        rebuilt = False
        while True:
            try:
                for position, walked in enumerate(self._walk(self._reading)):
                    if position < emitted:
                        continue
                    emitted = position + 1
                    if position < start:
                        continue
                    yield self._step(position, walked)
                self._exhausted = True
                logger.debug(
                    "subtree traversal — origin %d exhausted at %d positions, "
                    "node budget cut %s",
                    self._anchor,
                    emitted,
                    self._budget_cut,
                )
                return
            except TreeStateRowMissing:
                if rebuilt:
                    raise
                rebuilt = True
                self._reading = self._gate.rebuilt(self._surface)

    def report(self, steps: Sequence[HierarchyStep]) -> HierarchyReport:
        """걸음 묶음 하나(한 페이지) → 봉투. 차례는 이 묶음 안에서만 선다."""
        rows = [step.row for step in steps if step.row is not None]
        order = self._process.chain_order()
        rows.sort(
            key=lambda row: (
                order.index(row.stage_tag)
                if row.stage_tag in order
                else len(order),
                -row.item_no,
            )
        )
        return HierarchyReport(
            origin=self._anchor,
            rows=rows,
            origin_given=self._origin_given,
            state_filter=self._state_filter,
            stage_filter=self._stage_filter,
            derived_state_table_repaired=not self._reading.is_fallback(),
            surveyed=len(steps),
            anomalies=tuple(
                (step.item_no, mark)
                for step in steps
                for mark in step.anomalies
            ),
        )

    # ------------------------------------------------------------------ 내부

    def _walk(self, reading: TreeStateReading) -> Iterator[_Walked]:
        """너비 우선 — 노드를 **처리한 뒤** 그 노드를 낸다(잘림 표식이 선 뒤).

        깊이 상한과 노드 상한은 열거만 자른다. 표에 행이 없는
        현행 노드를 만나면 :class:`TreeStateRowMissing` 이 올라간다.
        """
        self._budget_cut = False
        depth_of: Dict[int, int] = {self._anchor: 0}
        rows: Dict[int, TreeStateRow] = {
            self._anchor: self._origin_row(reading)
        }
        queue: Deque[int] = deque([self._anchor])
        admitted = 1
        while queue:
            node = queue.popleft()
            depth = depth_of[node]
            live, found, cycles = self._children_of(node, depth_of, reading)
            truncated_by: Optional[str] = None
            dropped = 0
            if self._depth_limit is not None and depth >= self._depth_limit:
                if live:
                    truncated_by = TRUNCATED_BY_DEPTH
                    dropped = len(live)
            else:
                for child in live:
                    if (
                        self._node_budget is not None
                        and admitted >= self._node_budget
                    ):
                        dropped += 1
                        continue
                    admitted += 1
                    depth_of[child] = depth + 1
                    rows[child] = found[child]
                    queue.append(child)
                if dropped:
                    truncated_by = TRUNCATED_BY_BUDGET
                    self._budget_cut = True
            yield _Walked(
                item_no=node,
                depth=depth,
                row=rows[node],
                truncated_by=truncated_by,
                dropped=dropped,
                anomalies=cycles,
            )

    def _children_of(
        self,
        node: int,
        seen: Dict[int, int],
        reading: TreeStateReading,
    ) -> Tuple[Tuple[int, ...], Dict[int, TreeStateRow], Tuple[str, ...]]:
        """열거할 자식들과 그들의 행 — 판정 축은 **표에 행이 있는가**다.

        삭제된 항목은 행을 갖지 않으므로 행의 유무가 곧 «현행 자식»이다. 행이
        없는데 판 열에는 현행인 자식은 구조 위배라 loud로 말하고 재구축을
        부른다. 이미 열거한 노드가 다시 나오는 것은 현재-축 순환이다.
        """
        children = self._edges.children_current(node)
        found = reading.rows_of(children)
        live: List[int] = []
        anomalies: List[str] = []
        for child in children:
            if child in seen:
                logger.error(
                    "structural violation — node %d has a child %d that was "
                    "already walked (cycle)",
                    node,
                    child,
                )
                anomalies.append(ANOMALY_CYCLE)
                continue
            if child in found:
                live.append(child)
                continue
            if self._items.current(child) is not None:
                logger.error(
                    "structural violation — node %d has a current child %d "
                    "with no row in the derived state table",
                    node,
                    child,
                )
                raise TreeStateRowMissing(child)
            # 삭제됨 — 묘비 없음·유효가지는 «현행 자식».
        return tuple(live), found, tuple(anomalies)

    def _origin_row(self, reading: TreeStateReading) -> TreeStateRow:
        row = reading.row_of(self._anchor)
        if row is None:
            logger.error(
                "structural violation — walk origin %d has no row in the "
                "derived state table",
                self._anchor,
            )
            raise TreeStateRowMissing(self._anchor)
        return row

    def _step(self, position: int, walked: _Walked) -> HierarchyStep:
        """걸음 하나 — 필터를 지난 노드만 행을 조립한다."""
        return HierarchyStep(
            position=position,
            item_no=walked.item_no,
            row=self._row(walked) if self._wanted(walked) else None,
            anomalies=walked.anomalies,
        )

    def _wanted(self, walked: _Walked) -> bool:
        if walked.item_no == ROOT_ITEM_NO:
            return False
        if self._row_depth is not None and walked.depth > self._row_depth:
            return False
        if (
            self._state_filter is not None
            and walked.row.state not in self._state_filter
        ):
            return False
        return (
            self._stage_filter is None
            or self._projection.stage_tag_of(walked.item_no)
            in self._stage_filter
        )

    def _row(self, walked: _Walked) -> Optional[HierarchyRow]:
        state = walked.row.node_state(
            depth=walked.depth,
            pair=self._edges.derivation_of(walked.item_no),
            truncated_by=walked.truncated_by,
            dropped_children=walked.dropped,
            anomalies=walked.anomalies,
        )
        current = self._items.current(walked.item_no)
        tag = self._projection.stage_tag_of(walked.item_no)
        if current is None or tag is None:  # 열거가 이미 걸렀어야 한다.
            logger.error(
                "structural violation — walked node %d has no current "
                "revision (%r) or stage tag (%r)",
                walked.item_no,
                current,
                tag,
            )
            return None
        followups = (
            self._projection.followup_nos_of(walked.item_no)
            if state.close_basis == CLOSE_BASIS_FOLLOWUP
            else ()
        )
        return HierarchyRow.of(state, current.gist, tag, followups)

