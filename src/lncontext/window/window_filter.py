"""WindowFilter — 체인의 한 칸이 되기 위한 계약. **슬롯은 성질로 판별된다.**

v0.2의 체인에는 위치 마법이 있었다 — 「목록의 마지막 원소는 주입 필터」.
그래서 체인 끝에 필터를 하나 덧붙이면 그 필터가 조용히 주입 슬롯이 되고, 원래
주입 필터는 블록 필터가 되어 엉뚱한 자리에서 돌았다. 목록의 순서를 바꾸는 것은
필터를 늘리는 것보다도 흔한 일이라, 이 마법은 언제든 다시 물게 돼 있었다.

0.3의 슬롯 판별은 **오직 성질**이다:

| 성질 | 자리 | 무엇을 받나 |
|---|---|---|
| ``is_splitter`` | 맨 앞(정확히 하나) | 전체 메시지 열 → 창과 창 유래 표 |
| (둘 다 아님) | 블록마다 순서대로 | :class:`~lncontext.window.block_axes.BlockAxes` |
| ``is_emergency`` | 블록 순회 뒤 순서대로 | 창 전체(보호구역 포함) |

목록 안의 **상대 순서**는 여전히 뜻이 있다(블록 필터끼리·밸브끼리). 없는 것은
「몇 번째 칸이면 무슨 역할」이라는 위치의 의미다.
"""

from __future__ import annotations

from abc import ABC, abstractmethod

from lncontext.window.compression_context import CompressionContext


class WindowFilter(ABC):
    """체인의 한 칸 — 이름 하나와 성질 둘, 그리고 :meth:`apply`."""

    @property
    @abstractmethod
    def name(self) -> str:
        """로그와 편집 대장에 적히는 이름 — 「누가 지웠나」의 그 이름이다."""

    @property
    def is_splitter(self) -> bool:
        """전체 열을 받아 창을 낳는 자리인가(체인에 정확히 하나)."""
        return False

    @property
    def is_emergency(self) -> bool:
        """블록 순회 뒤 창 전체를 받는 자리인가."""
        return False

    @abstractmethod
    def apply(self, ctx: CompressionContext) -> None:
        """제 자리의 일을 한다 — 컨텍스트를 제자리에서 고친다(반환 없음).

        v0.2는 컨텍스트를 받아 컨텍스트를 돌려줬는데, 실제로는 언제나 같은
        객체였다. 돌려주는 값이 있으면 「새 컨텍스트를 낼 수도 있다」로 읽혀
        부르는 쪽이 그 반환을 챙겨야 하고, 안 챙긴 자리가 조용한 결함이 된다.
        """
