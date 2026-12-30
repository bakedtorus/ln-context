"""HierarchyView — 계층구조 조회.

세 가지를 한다: **기점 정하기**(번호 또는 «전체») · **너비 우선 열거** · **필터와
차례 세우기**. 열거와 차례는 :class:`~lncontext.body.hierarchy_traversal.
HierarchyTraversal` 이 지고(위치에서 당겨 읽는 지연 열거), 이 뷰는
기점·상한의 판정과 트리 세대를 진다. 상태 계산은 하나도 하지 않는다 — 노드별 상태는 파생 상태 표가
답하고, 그 표는 후위 접기와 **같은 술어**로 서 있다(«같은
술어·같은 집합»). 이 표면이 자기 셈을 가지면 지도의 닫힘과 쓰기의 수정 허용이
갈린다.

★**전수 걷기가 없다**: 열거는 기점 아래로 깊이·노드 상한 안에서만
돌고, 노드마다 표의 행을 붙인다. 그래서 **기점 «전체»는 루트에서 한 칸만 열거**
하고(뿌리 목록) 저장소 크기와 무관해진다 — 옛 경로처럼 «행은 한 칸, 계산은 전수»가
아니다. 상태는 언제나 정확하므로 잘림이 «미상»을 만들지 않는다: 잘림은 **못 본
가지가 있다**는 사실만 행의 표식과 경계의 진술에 싣는다.

★**표에 행이 없는 현행 노드는 구조 위배다** — 조용히 건너뛰지
않고 loud error + 그 자리 재구축으로 답한다(:class:`~lncontext.body.
tree_state_gate.TreeStateGate`).

프로젝트 루트 행은 내지 않는다 — 표면에서 루트는 숨긴다.

**거절은 사유를 뭉치지 않는다**: 기점 부재와 기점 삭제는 다른 병이라 값
(``node_state``)이 그 둘을 가르고, 삭제에는 판 서수가 함께 실려 이력열람으로
이어진다. 조용한 빈 트리는 이 표면의 금지 사항이다 — 0건은 경계의 진술로만 난다.

차례는 **층 절 순서 + 절 안 최근순**(잠정)이다. 층 절 순서는
:class:`~lncontext.body.process_definition.ProcessDefinition` 에서 읽는다(지도가
어휘를 복제하면 SSOT가 둘이 된다). «최근순»의 계량은 **번호 내림차순**을
쓴다 — 번호는 재사용 없는 단조 발급이라 최근순의 정확한 대리이고, 이건 구조
추론이 아니라 정체성의 차례다(«번호로 구조를 추론하지 않는다»는 조상·후손
판정을 두고 한 말이고, 여기서 구조는 ``depth``·``current_parent`` 열이 나른다).
"""

from __future__ import annotations

import logging
from typing import Optional, Sequence, Tuple

from lncontext.body.body_context import BodyContext
from lncontext.body.hierarchy_report import HierarchyReport
from lncontext.body.hierarchy_traversal import HierarchyTraversal
from lncontext.body.node_absence import node_absence_refusal
from lncontext.body.read_rejection import ReadRejection
from lncontext.body.schema import ROOT_ITEM_NO
from lncontext.body.tree_state_gate import TreeStateGate
from lncontext.body.tree_state_watermark import TreeStateWatermark
from lncontext.interface_text import TOOL_GET_SUBTREE

logger = logging.getLogger(__name__)

SURFACE = TOOL_GET_SUBTREE

# 거절이 가리키는 «고칠 자리» — 기점을 나르는 인자의 이름.
ORIGIN_ARGUMENT = "subtree_root_no"
# 기점 «전체»가 내는 행의 깊이(«뿌리 목록만») — 루트는 깊이 0이라 숨고,
# 그 자식(세대들)이 깊이 1로 실린다. 열거도 이 깊이에서 멎는다.
WHOLE_TREE_ROW_DEPTH = 1


class HierarchyView:
    """기점 → 열거 → 필터 → 차례. 상태는 파생 상태 표 한 벌에서 온다."""

    def __init__(self, ctx: BodyContext) -> None:
        self._items = ctx.items()
        self._edges = ctx.edges()
        self._projection = ctx.projection()
        self._process = ctx.process_definition()
        self._tree_state = ctx.tree_state()
        self._gate = TreeStateGate(ctx)

    def generation(self) -> TreeStateWatermark:
        """트리 변경 세대 — 사건 열 넷의 현재 끝과 접기 규칙의 판.

        이동·삭제·대체·등록·수정·결론 인수 표시가 전부 이 넷 중 하나를 올리므로, 재개 좌표가
        이 값에 결속하면 «트리가 바뀌었다»가 비교 하나로 드러난다. 트리 모양을
        안 바꾸는 쓰기도 세대를 올린다 — 좌표가 보수적으로 낡는 쪽이다(거짓
        재개보다 불필요한 재시작이 낫다).
        """
        return self._tree_state.event_end()

    def traversal(
        self,
        origin: Optional[int] = None,
        states: Optional[Sequence[str]] = None,
        max_depth: Optional[int] = None,
        node_budget: Optional[int] = None,
        stages: Optional[Sequence[str]] = None,
    ) -> HierarchyTraversal:
        """한 질의의 지연 열거. *origin* 이 ``None`` 이면 «전체»(뿌리 목록).

        *states* 는 상태 4값의 부분집합이다(«열린 것만» 등) — 어휘는 선언이
        지키고 광고한다. *stages* 는 실을 행의 stage 목록이고 걷기는 그
        밖의 node도 지난다. *max_depth*·*node_budget* 은 **열거**의
        상한이다 — 상태를 흐리지 않고 낸 행의 수만 자른다.
        노드 상한은 **열거 전체**의 상한이라 페이지마다 새로 차지 않는다.

        """
        wanted = None if states is None else tuple(states)
        if max_depth is not None and max_depth < 0:
            raise ValueError(
                f"max_depth cannot be negative: {max_depth} — pass None for "
                "no depth limit"
            )
        if node_budget is not None and node_budget < 1:
            raise ValueError(
                f"node_budget has to be 1 or more: {node_budget} — pass None "
                "for no node limit"
            )
        anchor, row_depth = self._anchor(origin)
        return HierarchyTraversal(
            surface=SURFACE,
            anchor=anchor,
            origin_given=origin is not None,
            state_filter=wanted,
            stage_filter=None if stages is None else tuple(stages),
            row_depth=row_depth,
            depth_limit=self._depth_limit(max_depth, row_depth),
            node_budget=node_budget,
            gate=self._gate,
            items=self._items,
            edges=self._edges,
            projection=self._projection,
            process=self._process,
        )

    def build(
        self,
        origin: Optional[int] = None,
        states: Optional[Sequence[str]] = None,
        max_depth: Optional[int] = None,
        node_budget: Optional[int] = None,
        stages: Optional[Sequence[str]] = None,
    ) -> HierarchyReport:
        """계층구조 한 판 **전량** — 열거 전체를 한 페이지로 받는 꼴.

        잘린 자리는 행의 ``truncated_by`` 와 경계의 진술이 함께 말한다.
        """
        traversal = self.traversal(origin, states, max_depth, node_budget, stages)
        steps = tuple(traversal.steps())
        report = traversal.report(steps)
        logger.debug(
            "subtree — origin %d, walked %d, rows %d, filter %r, "
            "fallback ledger %s",
            traversal.origin(),
            len(steps),
            len(report.rows()),
            states,
            traversal.is_fallback(),
        )
        return report

    # ------------------------------------------------------------------ 내부

    @staticmethod
    def _depth_limit(
        max_depth: Optional[int], row_depth: Optional[int]
    ) -> Optional[int]:
        """열거를 멎게 할 깊이 — 부르는 쪽의 상한과 «전체»의 한 칸 중 좁은 쪽.

        «전체»가 행을 한 칸만 내면서 계산은 전수로 돌던 자리가 여기서 닫힌다
        — 안 볼 행을 위해 트리를 걷는 일이 없어진다.
        """
        limits = [value for value in (max_depth, row_depth) if value is not None]
        return min(limits) if limits else None

    def _anchor(self, origin: Optional[int]) -> Tuple[int, Optional[int]]:
        """(열거의 기점, 행으로 낼 최대 깊이) — «전체»면 루트 + 한 칸."""
        if origin is None:
            return ROOT_ITEM_NO, WHOLE_TREE_ROW_DEPTH
        origin_refusal = node_absence_refusal(
            self._items, origin, ORIGIN_ARGUMENT
        )
        if origin_refusal is not None:
            raise ReadRejection(SURFACE, origin_refusal)
        return origin, None
