"""ReasoningFilter — reasoning 칸을 걷어낸 사본으로 **바꿔 놓는다**.

메시지를 지우는 것이 아니라 칸 하나를 뺀 사본으로 대체한다: 사고 과정은 그
턴이 끝나면 다음 턴에 거의 안 쓰이지만, 그 턴의 **결론과 도구 호출**은 계속
필요하다.

★**제자리에서 dict를 고치지 않는다.** 원본을 직접 손대면 (가) 호스트가 같은
객체를 다른 데서 들고 있을 때 그쪽까지 바뀌고 (나) 편집이 splice를 우회해
예산과 대장에 안 남는다. 그래서 «걷어낸 사본으로의 1:1 교체»라는 splice 한 번
이다.

★**교체된 사본도 보호 표식을 물려받는다**(dict 복사) — 그래서 마스크가 사본을
계속 알아본다. 마스크를 객체 동일성으로 찍어 뒀다면 여기서부터 어긋난다.
"""

from __future__ import annotations

import logging

from lncontext.window.block_axes import BlockAxes
from lncontext.window.block_axis_filter import BlockAxisFilter

logger = logging.getLogger(__name__)


class ReasoningFilter(BlockAxisFilter):
    """예산 안에서 오래된 것부터 reasoning 칸을 뺀다."""

    @property
    def name(self) -> str:
        return "reasoning"

    def _run(self, axes: BlockAxes) -> None:
        splicer = axes.splicer()
        targets = [
            matched
            for matched in axes.view().each()
            if matched.has_reasoning() and not matched.is_protected()
        ]
        stripped = 0
        for matched in targets:
            if not splicer.budget_open():
                break
            if splicer.splice(
                [matched],
                [matched.without_reasoning()],
                by=self.name,
                reason="reasoning_field",
            ):
                stripped += 1
        if stripped:
            logger.info(
                "reasoning — stripped the reasoning field from %d messages",
                stripped,
            )
