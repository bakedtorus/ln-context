"""EmergencyTruncateFilter — 보호구역의 **큰 도구 결과**를 앞머리만 남긴다.

블록 순회가 다 끝났는데도 예산이 안 찼다면, 남은 토큰은 손 안 댄 곳 —
**보호구역**(head·tail·보호 짝) — 에 잠겨 있다는 뜻이다. 그래서 이 밸브는 창을
통째로 빌려 본다.

★**과녁은 도구 결과뿐이다.** 유저의 말과 assistant의 사고는 지혜라 자동으로
잘리지 않는다. 잘려도 되면서 지금 자리를 차지한 것은 도구 결과뿐이고, 보호된
도구 결과가 정확히 그 상태다.

★**큰 것부터** 자른다 — 한 번 자를 때마다 가장 많이 벌면 보호구역을 가장 적게
건드리고 예산을 채운다.

★**지우는 게 아니라 자른다**: 앞머리 ``keep_chars`` 는 남으므로 그 호출이 무엇을
냈는지는 여전히 보이고, 잘린 글자 수가 문면에 적혀 «원래 이만큼이었다»가
사라지지 않는다.

★**설정값은 흘러온 그 객체에서 읽는다** — 압축마다 설정을 재조립하던 v0.2에서
바로 이 값이 재조립에 빠져 조용히 기본값으로 떨어졌다.
"""

from __future__ import annotations

import logging
from typing import List

from lncontext.window.compression_context import CompressionContext
from lncontext.window.matched_message import MatchedMessage
from lncontext.window.window_filter import WindowFilter

logger = logging.getLogger(__name__)

TRUNCATE_MARKER = "\n...[{n} chars truncated]"


class EmergencyTruncateFilter(WindowFilter):
    """예산이 여전히 미달이면 보호된 큰 도구 결과를 앞머리만 남긴다."""

    @property
    def name(self) -> str:
        return "emergency_truncate"

    @property
    def is_emergency(self) -> bool:
        return True

    def apply(self, ctx: CompressionContext) -> None:
        budget = ctx.budget()
        if not budget.needs_more():
            return
        keep = ctx.config().emergency_tool_result_keep_chars
        splicer = ctx.full_window_splicer()
        targets = self._oversized(splicer.view(), keep)
        truncated = 0
        for matched in targets:
            if not splicer.budget_open():
                break
            if splicer.splice(
                [matched],
                [matched.truncated_to(keep, TRUNCATE_MARKER)],
                by=self.name,
                reason="oversized_tool_result",
            ):
                truncated += 1
        if truncated:
            logger.info(
                "emergency truncate — cut %d tool results down to the"
                " leading %d chars",
                truncated, keep,
            )

    @staticmethod
    def _oversized(
        window: List[MatchedMessage], keep: int
    ) -> List[MatchedMessage]:
        """``keep`` 보다 긴 도구 결과들 — 긴 것부터."""
        found = [
            matched
            for matched in window
            if matched.is_tool_result()
            and len(matched.content_text()) > keep
        ]
        found.sort(key=lambda matched: len(matched.content_text()), reverse=True)
        return found
