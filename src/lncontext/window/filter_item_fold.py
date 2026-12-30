"""ItemFoldFilter — **항목 좌표로 접는다**. 옛 판을 걷고, 먼 구간을 마커로 접는다.

이 층이 0.3 창 압축의 다른 문법이다. 다른 층들은 「덜 쓸모 있는 것부터 깎는다」로
접는데, 이 층만은 **구조가 대신 기억하기 때문에** 접는다. 무엇이 접근점이고 어떤
구간이 살아 있는 가지에서 얼마나 먼지는 창 유래 표가 이미 안다
(:class:`~lncontext.window.access_segment_table.AccessSegmentTable`); 이 층이 하는
일은 그 판단을 편집으로 옮기는 것뿐이다.

두 걸음이다:

1. **옛 판 제거** — 뼈대 중 같은 번호를 나르는 그룹이 둘 이상이면 가장 나중
   것만 남기고 앞의 것을 거리와 무관하게 지운다(마커 없음). 포트의 판 수가
   결과의 판 수보다 크면 그 결과도 옛 판이라 같은 규칙으로 지우되, 창에 그
   번호의 더 새 결과가 없으면 «판이 바뀌었다» 마커 하나로 바꾼다. 파일 최신성
   표와 **같은 문법**이고 키가 경로에서 번호로 바뀐 것뿐이다.
2. **구간 접기** — 살아 있는 가지에서 거리가 0보다 큰 구간을 **거리 내림차순,
   같은 거리면 시작 순서 오름차순**으로 하나씩 접는다. 한 구간의 접기는 splice
   한 번이고, 구간의 비보호 메시지 전부와 귀속된 접근점 그룹이 사라지며 절단
   자리 맨 앞에 마커 하나가 선다.

★**판 수를 모르는 결과는 안 지운다.** 판정 불가는 판정이 아니다 — 여기서 «낡음»
쪽으로 접으면 모르는 것이 먼저 지워진다.

★**요약을 생성하지 않는다.** v0.2의 마지막 밸브에는 「오래된 것을 요약문으로
바꿔 놓는」 통로가 있었다(``ReconstructFilter`` Pass 1). 그 자리에 앉는 것은
**항목**이지 요약문이 아니다 — 요약문은 누가 썼는지도 무엇을 버렸는지도 안 남지만,
항목은 번호로 되짚을 수 있다.

★**예산 문 밖이다.** 접히는 구간은 항목이 대신 기억하므로 압박이 있든 없든 접어도
안전하다. 다만 splice는 여전히 단일 권한을 지나므로, 접어서 번 토큰은 예산에
그대로 들어간다(다음 층이 그만큼 덜 일한다).

★**마커는 한 자리에만.** 흩어진 대상을 지우고 대체물 하나를 끼우는 splice라,
보호 메시지가 구간을 갈라 놓아도 마커는 **맨 앞 절단 자리** 하나에만 선다.
블록이 갈린 창에서는 블록마다 그 안의 구간 조각만 접히므로 같은 구간의 마커가
둘 설 수 있고, 다음 판에서 하나로 합쳐진다.

★**옛 마커의 번호는 기계 칸에서 흡수한다.** 문면을 정규식으로 되읽지 않는다 —
칸이 벗겨진 마커는 크게 적히되(구간 표의 관측) 문면 파싱으로 대체하지 않는다.

★**구간 표가 비었거나 포트가 불가면 무동작이다.** 아직 접근점이 하나도 없는
세션과 저장소를 못 연 압축이 그 상태다 — 실패가 아니라 기본 동작으로 물러나는
것이고, 사유는 구간 표가 이미 크게 적었다.
"""

from __future__ import annotations

import logging
from typing import List, Sequence, Set, Tuple

from lncontext.window.access_segment_table import (
    AccessGroup,
    AccessSegment,
    AccessSegmentTable,
)
from lncontext.window.block_axes import BlockAxes
from lncontext.window.block_axis_filter import BlockAxisFilter
from lncontext.window.fold_marker import FoldMarker
from lncontext.window.matched_message import MatchedMessage
from lncontext.window.message_view import MessageView

logger = logging.getLogger(__name__)


class ItemFoldFilter(BlockAxisFilter):
    """옛 판을 걷고 살아 있는 가지에서 먼 구간을 마커 하나로 접는다."""

    @property
    def name(self) -> str:
        return "item_fold"

    def _run(self, axes: BlockAxes) -> None:
        table = axes.segments()
        if not table.active():
            return  # 사유는 구간 표가 이미 적었다. 실패가 아니다.
        self._drop_stale_versions(axes, table)
        self._fold_segments(axes, table)

    # ------------------------------------------------------------ 옛 판 제거

    def _drop_stale_versions(
        self, axes: BlockAxes, table: AccessSegmentTable
    ) -> None:
        for group in table.groups():
            if not group.numbers():
                continue  # 번호를 안 나르는 그룹은 옛 판을 따질 축이 없다.
            outdated, changed = _outdated_numbers(group, table)
            if len(outdated) != len(group.numbers()):
                continue  # 하나라도 현재를 말하면 그룹은 남는다.
            self._drop_group(axes, group, changed)

    def _drop_group(
        self,
        axes: BlockAxes,
        group: AccessGroup,
        changed: Sequence[int],
    ) -> None:
        """옛 판 그룹 하나를 예산 밖으로 지운다 — 필요하면 마커로 바꾼다."""
        targets = _members_in(axes.view(), set(group.ordinals()))
        if not targets or len(targets) != len(group.ordinals()):
            return  # 이 블록에 통째로 있지 않으면 손대지 않는다(원자성).
        if any(target.is_protected() for target in targets):
            return
        insert = [FoldMarker.revision(changed)] if changed else []
        if not axes.splicer().splice(
            targets,
            insert,
            by=self.name,
            reason="stale_item_version",
            budget_gated=False,
        ):
            return
        logger.info(
            "old revision removal — items %s, group (ordinals %d–%d):"
            " dropped %d messages · marker %s",
            list(group.numbers()),
            group.start(),
            group.end(),
            len(targets),
            list(changed) or "none",
        )

    # ------------------------------------------------------------ 구간 접기

    def _fold_segments(
        self, axes: BlockAxes, table: AccessSegmentTable
    ) -> None:
        for segment in _fold_order(table.segments()):
            self._fold_one(axes, segment)

    def _fold_one(self, axes: BlockAxes, segment: AccessSegment) -> None:
        # 편집 전에 구간을 확정한다(lazy view 규율) — 접기는 여러 메시지를 한
        # 거래로 지우므로, 순회 중에 지우면 나머지 대상의 자리가 어긋난다.
        attributed = set(segment.attributed_ordinals())
        foldable = [
            matched
            for matched in axes.view().each()
            if not matched.is_protected()
            and (
                segment.contains(matched.ordinal())
                or matched.ordinal() in attributed
            )
        ]
        if not foldable:
            return
        numbers = FoldMarker.absorbed(
            segment.numbers(), _marker_numbers(foldable)
        )
        if not axes.splicer().splice(
            foldable,
            [FoldMarker.segment(numbers)],
            by=self.name,
            reason="item_segment",
            budget_gated=False,
        ):
            return
        logger.info(
            "segment fold — distance %s · ordinals %d–%d · folded %d "
            "messages into one marker · items %s",
            segment.distance(),
            segment.start(),
            segment.end(),
            len(foldable),
            list(numbers) or "no numbers",
        )


# ---------------------------------------------------------------- 계산 세부


def _fold_order(
    segments: Sequence[AccessSegment],
) -> List[AccessSegment]:
    """거리가 0보다 큰 구간을 거리 내림차순·시작 순서 오름차순으로.

    거리가 **없는**(좌표가 전부 미해석인) 구간은 여기 안 든다 — 모르는 것을
    지우지 않는다는 규율이고, 그 메시지는 뼈대 프룬의 후보로 넘어간다.
    """
    placed = [
        (distance, segment)
        for distance, segment in (
            (segment.distance(), segment) for segment in segments
        )
        if distance is not None and distance > 0
    ]
    placed.sort(key=lambda row: (-row[0], row[1].start()))
    return [segment for _distance, segment in placed]


def _outdated_numbers(
    group: AccessGroup, table: AccessSegmentTable
) -> Tuple[List[int], List[int]]:
    """(이 그룹에서 옛 판인 번호들, 그중 **마커가 필요한** 번호들).

    번호 하나가 이 그룹에서 옛 판인 길은 둘이다: 창 안에 그 번호를 나르는 더
    나중 그룹이 있거나(가), 결과에 실린 판 수가 저장소의 현행 판 수보다 작거나
    (나). 마커가 필요한 것은 (나)뿐이다 — (가)는 더 새 결과가 창에 이미 있으므로
    되읽으라고 말할 이유가 없다.
    """
    outdated: List[int] = []
    changed: List[int] = []
    for number in group.numbers():
        latest = table.latest_group_of(number)
        superseded_here = latest is not None and latest.start() > group.start()
        if superseded_here:
            outdated.append(number)
            continue
        seen = group.revision_of(number)
        current = table.current_revision(number)
        if seen is not None and current is not None and current > seen:
            outdated.append(number)
            changed.append(number)
    return outdated, changed


def _members_in(
    view: MessageView, ordinals: Set[int]
) -> List[MatchedMessage]:
    """지금 이 블록에 있는 그 순서들의 메시지 — 순서를 모르는 것은 빼고."""
    return [
        matched
        for matched in view.each()
        if matched.ordinal() in ordinals
    ]


def _marker_numbers(targets: Sequence[MatchedMessage]) -> List[int]:
    """접히는 대상 중 마커가 나르던 번호들 — **기계 칸에서만** 읽는다."""
    found: List[int] = []
    for target in targets:
        found.extend(FoldMarker.numbers_in(target.snapshot()))
    return found


__all__ = ["ItemFoldFilter"]
