"""LowValueFilter — 호스트가 끼워 넣은 **비계**와 빈 assistant를 걷어낸다.

세 층으로 나뉜다:

- **형식** — 이 메시지에 합성 표식이 있는가, 내용 없는 assistant인가(포맷터의
  일 · 호스트 스키마 지식).
- **의미** — 그런 메시지는 대화의 내용이 아니라 진행을 위한 발판이다.
- **정책** — 어느 순서로 얼마나 걷어낼지(이 필터).

★**먼저 걷는 것이 합성 비계다**: 비계는 애초에 대화의 일부가 아니었으므로 지워도
잃는 것이 0이고, 빈 assistant는 자리는 차지하되 내용이 없다. 예산이 이 층에서
닫히면 그 아래의 실제 내용은 아예 안 건드려진다 — 그것이 이 순서의 뜻이다.
"""

from __future__ import annotations

import logging

from lncontext.window.block_axes import BlockAxes
from lncontext.window.block_axis_filter import BlockAxisFilter
from lncontext.window.matched_message import MatchedMessage

logger = logging.getLogger(__name__)

PRIORITY_SYNTHETIC = 0
PRIORITY_EMPTY_ASSISTANT = 1


class LowValueFilter(BlockAxisFilter):
    """합성 비계·빈 assistant를 예산 안에서 오래된 것부터 걷는다."""

    @property
    def name(self) -> str:
        return "low_value"

    def _run(self, axes: BlockAxes) -> None:
        splicer = axes.splicer()
        # splice 전에 대상을 확정한다 — 편집은 뷰가 보는 리스트를 바꾼다.
        removable = [
            (self._priority(matched), index, matched)
            for index, matched in enumerate(axes.view().each())
            if self._is_removable(matched) and not matched.is_protected()
        ]
        if not removable:
            return
        removable.sort(key=lambda entry: (entry[0], entry[1]))
        removed = 0
        for _priority, _index, matched in removable:
            if splicer.splice(
                [matched], by=self.name, reason="low_value"
            ):
                removed += 1
        logger.info(
            "low value — dropped %d messages (%d candidates)",
            removed, len(removable),
        )

    @staticmethod
    def _is_removable(matched: MatchedMessage) -> bool:
        """의미: 비계이거나 빈 assistant면 걷어도 잃는 것이 없다."""
        return matched.is_synthetic() or matched.is_empty_assistant()

    @staticmethod
    def _priority(matched: MatchedMessage) -> int:
        """정책 순서 — 낮은 것부터 걷는다."""
        if matched.is_synthetic():
            return PRIORITY_SYNTHETIC
        return PRIORITY_EMPTY_ASSISTANT
