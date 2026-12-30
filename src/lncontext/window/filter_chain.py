"""FilterChain — 필터 목록 하나를 세 자리로 갈라 순서대로 돌린다.

제어 흐름은 이 한 곳뿐이다::

    분할기(정확히 하나)
    for 블록 in 창.압축가능블록:
        블록에 축을 앉힌다
        for 필터 in 블록 필터:  필터(ctx)
        편집된 블록을 창에 되쓴다
    블록 순회를 닫는다
    for 밸브 in 비상 밸브:  밸브(ctx)

★**슬롯은 성질로 갈린다**(:class:`~lncontext.window.window_filter.WindowFilter`)
— 위치 마법 0. 목록 안의 **상대 순서**는 여전히 뜻이 있다(블록 필터끼리·
밸브끼리 순서대로 돈다).

★**조립 시점에 거절한다**: 분할기가 없거나 둘 이상이면, 혹은 한 필터가 분할기
이면서 밸브이면 **세울 때** 실패한다. 그런 체인은 돌려 봐야 어딘가에서 조용히
이상해질 뿐이라, 첫 압축을 기다려 알아낼 이유가 없다.
"""

from __future__ import annotations

import logging
from typing import List, Sequence

from lncontext.window.compression_context import CompressionContext
from lncontext.window.window_filter import WindowFilter

logger = logging.getLogger(__name__)


class FilterChain:
    """분할기 하나 + 블록 필터들 + 비상 밸브들."""

    def __init__(self, filters: Sequence[WindowFilter]) -> None:
        splitters = [f for f in filters if f.is_splitter]
        both = [f for f in filters if f.is_splitter and f.is_emergency]
        if both:
            raise ValueError(
                f"filters marked both splitter and emergency valve: "
                f"{[f.name for f in both]} — a filter holds one seat only"
            )
        if len(splitters) != 1:
            raise ValueError(
                f"the chain needs exactly one splitter, found "
                f"{[f.name for f in splitters]} — the splitter produces the "
                "window, so with none no filter has anything to look at, "
                "and with two the later one overwrites the earlier window"
            )
        self._splitter = splitters[0]
        self._emergency: List[WindowFilter] = [
            f for f in filters if f.is_emergency
        ]
        self._block: List[WindowFilter] = [
            f for f in filters if not f.is_splitter and not f.is_emergency
        ]

    # ---------------------------------------------------------------- 관측

    def splitter_name(self) -> str:
        return self._splitter.name

    def block_filter_names(self) -> List[str]:
        return [f.name for f in self._block]

    def emergency_names(self) -> List[str]:
        return [f.name for f in self._emergency]

    # ---------------------------------------------------------------- 실행

    def run(self, ctx: CompressionContext) -> None:
        """분할 → 블록마다 필터 순회 → 비상 밸브."""
        self._splitter.apply(ctx)
        window = ctx.window()
        for index, block in window.compressible_blocks():
            if not block:
                continue
            ctx.seat_block(block)
            for window_filter in self._block:
                window_filter.apply(ctx)
            # 편집은 제자리에서 일어나므로 대개 같은 객체지만, 되쓰는 문을
            # 명시로 남긴다 — 「누가 블록을 창에 돌려놨나」가 코드에 보여야 한다.
            window.replace_block(index, block)
        ctx.clear_block()
        for valve in self._emergency:
            valve.apply(ctx)
        logger.debug("chain — %s", ctx.manifest().summary())
