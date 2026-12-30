"""ParallelEdge — 병립 간선 한 줄.

병립은 신 → 구의 방향을 갖고 속성이 둘이다: **대체**(supersede)는 근거 매듭을
반드시 달고(저장 형태의 CHECK가 이중으로 진다), **보완**(complement)은
달지 않는다. 두 속성은 **성립 조건도 다르다**: 보완은 «같은 층 태그
∧ 같은 현재 부모»의 형제 사이에만 서고, 대체는 그 조건을 지지 않는다 — 대체가
하는 일이 자리를 바꾸는 것이라 «후계가 지금 어디 서 있나»가 조건일 수 없다.
판정은 둘 다 WriteValidator의 몫이고, 이 값객체는 누운 사실만 나른다.

물러남(X) ≡ ∃Y. 현행(Y) ∧ 병립(Y −대체→ X) 이므로, 대체 간선의 ``from_no``
가 곧 **후계**다 — 검색에서 빠진 몸체의 도달 문이라 핀포인트·연결관계도가 이
번호를 반드시 싣는다.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from lncontext.interface_text import PARALLEL_SUPERSEDES


@dataclass(frozen=True)
class ParallelEdge:
    """신(``from_no``) → 구(``to_no``) · 속성 · 근거 매듭(대체만)."""

    from_no: int
    to_no: int
    attr: str
    ground_knot: Optional[int]
    at: float

    def is_supersession(self) -> bool:
        """대체인가 — 참이면 ``from_no`` 가 ``to_no`` 의 후계다(물러남)."""
        return self.attr == PARALLEL_SUPERSEDES
