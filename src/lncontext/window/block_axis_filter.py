"""BlockAxisFilter — 블록 필터의 공통 문지기.

:meth:`apply` 는 고정된 두 층이다:

1. **문지기** — 지금 블록 축이 앉아 있는가. 없으면(블록 순회 밖) 아무 일도
   안 한다.
2. **순수 구현** — :meth:`_run` 은 받은 축만 가지고 일한다. 컨텍스트로 되짚어
   가지 않는다.

이 분리가 하는 일: 필터가 「내 데이터가 있나」를 각자 묻지 않게 만든다. 각자
물으면 없을 때의 처신이 필터마다 갈리고(어떤 것은 예외, 어떤 것은 무동작, 어떤
것은 절반만 수행) 그 갈림은 아무 데도 안 적힌다.
"""

from __future__ import annotations

from abc import abstractmethod

from lncontext.window.block_axes import BlockAxes
from lncontext.window.compression_context import CompressionContext
from lncontext.window.window_filter import WindowFilter


class BlockAxisFilter(WindowFilter):
    """블록 축을 요구하는 필터 — 없으면 무동작."""

    def apply(self, ctx: CompressionContext) -> None:
        axes = ctx.block_axes()
        if axes is None:
            return
        self._run(axes)

    @abstractmethod
    def _run(self, axes: BlockAxes) -> None:
        """받은 축만 가지고 일한다 — 컨텍스트 접근 없음."""
