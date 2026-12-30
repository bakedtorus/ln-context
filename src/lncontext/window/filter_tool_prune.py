"""ToolPruneFilter — 툴콜 그룹을 **원자로** 접는다. 부류가 먼저, 순서가 정책이다.

부류 판정이 등급 판정 **앞**에 선다:

- **접근점 그룹**(pinpoint·쓰기 문) — 이 층이 손대지 않는다. 그 결과가 번호를
  나르므로 되읽을 수 있고, 그 자체가 그 작업의 결론이다. 접는 자리는 구간
  접기(:class:`~lncontext.window.filter_item_fold.ItemFoldFilter`)와 뼈대
  프룬이지 여기가 아니다.
- **탐색 그룹**(recall·hierarchy 류) — 일반 도구와 **같은 예산 문**에서 접되,
  사라지는 결과에 실렸던 번호를 마커 하나로 남긴다. 히트 하나가 수천 자인
  스냅샷이라 뼈대로 두면 살아 있는 덩어리 안에서 영영 안 접히고, 질의를 다시
  던지면 재현되므로 원문을 들고 있을 이유가 없다.
- **일반 그룹** — 종전 그대로.

접는 순서:

1. **T1**(일반 도구를 동반한 그룹) — 터미널·검색·브라우저 같은 도구의 결과는
   그 순간에만 쓸모가 있다. 가장 먼저.
2. **T2-stale**(파일 조작인데 그 경로를 나중에 또 만졌다) — 뒤에 더 새 판이
   있으므로 이 판은 현재를 안 말한다.
3. **T2-fresh** — 예산이 그때까지도 안 닫혔을 때만.

★**그룹은 한 번의 splice다**: assistant는 툴콜을 뺀 사본으로 바뀌고(산문은
남는다) 그 결과 메시지들은 같은 거래에서 사라진다. 나눠서 하면 예산이 중간에
닫힐 때 «결과 없는 호출»이나 «주인 없는 결과»가 남고, 그 반쪽 상태는 대개의
호스트에서 오류다.

★**멤버 하나라도 보호구역이면 그룹 전체를 남긴다** — 원자성이 보호보다 약하면
보호는 뜻이 없어진다(보호된 결과만 남고 호출이 사라지는 창).

★**주인 없는 도구 결과**(어느 그룹에도 안 속한 ``tool`` 메시지)는 하나씩 걷는다.
그것은 앞선 판이 호출만 지우고 남긴 잔해라, 남겨 봐야 문맥이 없다.

★**T1을 무한정 접지 않는다**: 예산 문을 지킨다. 예산을 넘겨서라도 비워야 하는
자리는 비상 밸브의 몫이고, 이 층이 그 일까지 하면 압박이 없을 때도 창이
과하게 얇아진다.

★**부류 판정은 저장소가 없어도 선다.** 포트의 부류 물음은 저장소 없이 답하는
쪽이라(:mod:`~lncontext.window.item_coordinate_port`), 구간 표가 불가로 서 있는
압축에서도 접근점 면제와 탐색 마커는 그대로 돈다.
"""

from __future__ import annotations

import logging
from typing import List, Set, Tuple

from lncontext.window.block_axes import BlockAxes
from lncontext.window.block_axis_filter import BlockAxisFilter
from lncontext.window.compression_tier import TIER_FILE, TIER_GENERAL
from lncontext.window.file_recency_table import FileRecencyTable
from lncontext.window.fold_marker import FoldMarker
from lncontext.window.item_coordinate_port import TOOL_ACCESS, TOOL_SEARCH
from lncontext.window.masked_splicer import MaskedSplicer
from lncontext.window.tool_group import ToolGroup

logger = logging.getLogger(__name__)

# 그룹 하나와 그 부류 — 부류를 그룹마다 한 번만 묻기 위한 짝이다(포트에 같은
# 물음을 층마다 되묻으면 자리마다 다른 답이 될 여지가 생긴다).
_Classed = Tuple[ToolGroup, str]


class ToolPruneFilter(BlockAxisFilter):
    """접근점은 비켜 가고, T1 → T2-stale → T2-fresh 순으로 그룹을 접는다."""

    @property
    def name(self) -> str:
        return "tool_prune"

    def _run(self, axes: BlockAxes) -> None:
        splicer = axes.splicer()
        if not splicer.budget_open():
            return
        port = axes.port()
        groups = axes.view().tool_groups()
        classed = [(group, group.tool_class(port)) for group in groups]
        preserved = sum(1 for _g, kind in classed if kind == TOOL_ACCESS)
        prunable = [
            (group, kind) for group, kind in classed if kind != TOOL_ACCESS
        ]
        pruned, marked = self._prune_groups(
            splicer, self._ordered(prunable, axes.recency())
        )
        orphans = self._prune_orphans(splicer, axes, groups)
        logger.info(
            "tool call — folded %d groups and %d orphan results · %d access "
            "points preserved · %d search markers",
            pruned, orphans, preserved, marked,
        )

    @staticmethod
    def _ordered(
        groups: List[_Classed], recency: FileRecencyTable
    ) -> List[_Classed]:
        """T1 → T2-stale → T2-fresh. 최신성은 **창 유래 표**가 답한다."""
        general = [row for row in groups if row[0].is_tier(TIER_GENERAL)]
        files = [row for row in groups if row[0].is_tier(TIER_FILE)]
        stale = [row for row in files if row[0].is_stale(recency)]
        fresh = [row for row in files if not row[0].is_stale(recency)]
        return [*general, *stale, *fresh]

    def _prune_groups(
        self,
        splicer: MaskedSplicer,
        groups: List[_Classed],
    ) -> Tuple[int, int]:
        """(접은 그룹 수, 세운 탐색 마커 수)."""
        pruned = 0
        marked = 0
        for group, kind in groups:
            if not splicer.budget_open():
                break
            if group.has_protected_member():
                continue  # 원자성: 하나라도 보호면 그룹 전체를 남긴다.
            replacement = [group.assistant().without_tool_calls()]
            numbers = group.result_numbers() if kind == TOOL_SEARCH else []
            if numbers:
                # 마커는 assistant 사본 **바로 뒤**에 선다 — 삽입은 첫 절단
                # 자리에 순서대로 들어가므로 이 목록의 순서가 곧 창의 순서다.
                replacement.append(FoldMarker.search(numbers))
            if splicer.splice(
                group.members(),
                replacement,
                by=self.name,
                reason="tool_group",
            ):
                pruned += 1
                marked += 1 if numbers else 0
        return pruned, marked

    def _prune_orphans(
        self,
        splicer: MaskedSplicer,
        axes: BlockAxes,
        groups: List[ToolGroup],
    ) -> int:
        """어느 그룹에도 안 속한 도구 결과 — 하나씩 걷는다."""
        owned: Set[int] = {
            result.identity()
            for group in groups
            for result in group.tool_results()
        }
        # 편집 전에 대상을 확정한다(뷰는 편집되는 리스트를 그대로 본다).
        orphans = [
            matched
            for matched in axes.view().each()
            if matched.role() == "tool"
            and matched.identity() not in owned
            and not matched.is_protected()
        ]
        pruned = 0
        for matched in orphans:
            if not splicer.budget_open():
                break
            if splicer.splice(
                [matched], by=self.name, reason="orphan_tool_result"
            ):
                pruned += 1
        return pruned
