"""SkeletonPruneFilter — 살아 있는 덩어리 안에서 **뼈대만 남긴다**. 밸브 둘째.

구간 접기가 먼 구간을 다 접고도 예산이 안 찼으면 남은 것은 **거리 0의 연속
덩어리**다. 거기서는 구간 접기가 아무것도 못 한다(모두가 살아 있는 가지 위에
있다). 이 밸브는 그 덩어리 안에서 접근점의 결과를 뼈대로 남기고 그 사이의 대화와
도구 결과를 오래된 것부터 지운다.

접근점의 결과가 살아남는 이유는 **번호를 나르기 때문**이다: 되읽을 수 있고, 그
자체가 그 작업의 결론이다. 사이의 대화는 그 결론에 이르는 과정이라 되읽을 자리가
없고, 그래서 **지운 자리에 마커를 세우지 않는다** — 남은 뼈대가 곧 그 구간의
문맥이다. 「구조가 대신 기억한다」는 원칙을 살아 있는 가지 **안에서도** 적용하는
것이다.

남기는 것 셋: **보호 메시지**·**접근점 그룹의 멤버**·**마커**. 그 밖이 후보다.

★**뼈대가 없는 창에서는 돌지 않는다.** 구간 표가 비었거나 포트가 불가면 남길
집합이 비어 있어 창을 통째로 비운다. 그럴 때는 무동작하고 그 사유를 적는다 —
이 밸브가 못 채운 예산은 최후 하드컷이 진다.

★**그룹은 원자다**: 일반·탐색 도구 그룹은 호출과 결과를 한 splice로 지우고,
멤버 하나가 보호되면 전부 남긴다. 산문과 주인 없는 tool 결과는 하나씩 지운다.

★**매 splice가 예산 문을 지난다.** 이 밸브의 발동 조건은 «예산이 아직 안 찼다»
이고, 문이 닫히는 순간 멈춘다 — 압박이 부른 밸브가 압박이 사라진 뒤에도 계속
깎으면 그것은 밸브가 아니라 정책이다.
"""

from __future__ import annotations

import logging
from typing import List, Set

from lncontext.window.access_segment_table import AccessSegmentTable
from lncontext.window.compression_context import CompressionContext
from lncontext.window.fold_marker import FoldMarker
from lncontext.window.matched_message import MatchedMessage
from lncontext.window.message_splicer import MessageSplicer
from lncontext.window.tool_group import ToolGroup
from lncontext.window.window_filter import WindowFilter

logger = logging.getLogger(__name__)


class SkeletonPruneFilter(WindowFilter):
    """접근점 결과와 보호 메시지와 마커만 남기고 사이를 오래된 것부터 지운다."""

    @property
    def name(self) -> str:
        return "skeleton_prune"

    @property
    def is_emergency(self) -> bool:
        return True

    def apply(self, ctx: CompressionContext) -> None:
        if not ctx.budget().needs_more():
            return
        table = ctx.segments()
        if not table.active():
            logger.info(
                "skeleton prune — idle (%s) · running on a window with no "
                "skeleton to keep would empty the window entirely",
                table.inactive_reason(),
            )
            return
        splicer = ctx.full_window_splicer()
        removed, closed = self._prune(splicer, table)
        logger.info(
            "skeleton prune — dropped %d atoms · %d skeleton messages left"
            " · %s",
            removed,
            self._skeleton_count(splicer, table),
            "budget closed" if closed else "candidates exhausted",
        )

    # ---------------------------------------------------------------- 편집

    def _prune(
        self, splicer: MessageSplicer, table: AccessSegmentTable
    ) -> tuple[int, bool]:
        """(지운 원자 수, 예산이 닫혀서 멈췄는가)."""
        window = splicer.view()
        groups = ToolGroup.collect_from(window)
        owned: Set[int] = {
            member.identity()
            for group in groups
            for member in group.members()
        }
        # 편집 전에 후보를 원자 단위로 확정한다(lazy view 규율).
        atoms: List[List[MatchedMessage]] = []
        for matched in window:
            group = _group_starting_at(groups, matched)
            if group is not None:
                atoms.append(group.members())
                continue
            if matched.identity() in owned:
                continue  # 앞선 그룹의 결과 — 그 원자에서 이미 다뤄졌다.
            atoms.append([matched])

        removed = 0
        for atom in atoms:
            if not splicer.budget_open():
                return removed, True
            if any(_is_skeleton(member, table) for member in atom):
                continue
            if splicer.splice(atom, by=self.name, reason="skeleton_prune"):
                removed += 1
        return removed, False

    # ---------------------------------------------------------------- 관측

    @staticmethod
    def _skeleton_count(
        splicer: MessageSplicer, table: AccessSegmentTable
    ) -> int:
        return sum(
            1
            for matched in splicer.view()
            if _is_skeleton(matched, table)
        )


def _group_starting_at(
    groups: List[ToolGroup], matched: MatchedMessage
) -> "ToolGroup | None":
    for group in groups:
        if group.assistant().identity() == matched.identity():
            return group
    return None


def _is_skeleton(
    matched: MatchedMessage, table: AccessSegmentTable
) -> bool:
    """남기는 셋 — 보호 메시지·접근점 그룹의 멤버·마커."""
    if matched.is_protected():
        return True
    if table.is_access_member(matched.ordinal()):
        return True
    return FoldMarker.is_marker(matched.snapshot())


__all__ = ["SkeletonPruneFilter"]
