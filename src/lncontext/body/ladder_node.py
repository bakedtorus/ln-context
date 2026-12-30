"""LadderNode — 요지 사다리의 노드 하나.

★**노드는 항목이 아니다**: 번호가 없고 어떤 내구 기록에도 등장하지 않는다.
색인·축어·수명 장부·제시 집합 어디에도 서지 않으며, 사다리를 부른 그 계산
안에서만 산다. 그래서 이 값객체에는 판도 좌표도 없고, 있는 것은 «무엇이
실리나»(:attr:`text`)와 «무엇을 덮나»(:attr:`covered`)뿐이다.

:attr:`key` 는 **노드 자신의 결정론 식별자**다 — 층 번호와 그 노드가 덮는 **첫
번호**에서 유도한다. 한 층의 덮음 집합은 서로소라(층 1은 부모별 묶음이 항목을
나눠 갖고, 그 위는 아래 층 노드를 나눠 갖는다) 첫 번호 하나가 그 층 안에서 노드를
유일하게 가른다. 자리 서수를 쓰지 않는 이유는 안정성이다 — 앞에 하나가 끼면 뒤
전량의 식별자가 밀려, 문면이 그대로인 노드까지 «다른 것»으로 보인다. 소비처가
두 조립 결과를 견주려면 이 안정성이 필요하다(저장소 키가 아니다 — 사다리는
아무 데도 안 앉는다).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Tuple


@dataclass(frozen=True)
class LadderNode:
    """한 층의 묶음 하나 — 식별자 · 층 번호 · 실리는 문면 · 덮은 원문 번호 전량."""

    key: str
    level: int
    text: str
    covered: Tuple[int, ...]

    @classmethod
    def of(
        cls, level: int, text: str, covered: Tuple[int, ...]
    ) -> "LadderNode":
        """덮음에서 식별자를 유도한 노드 — 빈 덮음은 노드가 될 수 없다."""
        if not covered:
            raise ValueError(
                "a ladder node covers no number. The cover is the "
                "identity of the node, so an empty cover cannot "
                "make a key."
            )
        return cls(
            key=f"{level}/{covered[0]}",
            level=level,
            text=text,
            covered=covered,
        )

    def size(self) -> int:
        """문면의 글자 수 — 탐욕이 창과 견주는 눈금."""
        return len(self.text)
