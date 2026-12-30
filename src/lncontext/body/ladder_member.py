"""LadderMember — 요지 사다리의 **원자** 한 줄.

사다리의 첫 층은 «같은 부모의 형제 요지 묶음»이고, 그 묶음을 짓는 재료가 이 값
하나 — 검색 가능 현행의 {번호 · 요지 · 현재 부모 · 부모의 요지}다. **출생 순은 이
값에 없다**: 번호가 단조 발급이라 번호 오름차순이 곧 출생 순이고, 사본을
하나 더 들면 그 사본이 낡는다.

★**원자는 유계다**: 요지에는 길이 상한이 있어(``GIST_MAX_CHARS``) 한 줄의 크기가
위에서 막혀 있다. 사다리에 «가르기»가 없는 것이 이 사실 하나에 걸려 있다 —
탐욕이 묶음 자를 넘길 수 없으므로, 생성 산문을 괴롭힌 이분·깊이 상한이 성립할
자리가 없다.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class LadderMember:
    """사다리가 접는 항목 하나 — 번호·요지와 그 자리(부모)."""

    item_no: int
    gist: str
    parent_no: Optional[int]
    parent_gist: str

    def line(self) -> str:
        """묶음에 실리는 한 줄 = «[번호] 요지».

        번호를 문면에 함께 싣는 이유는 이 층의 계약 그대로다 — «실리는 것은 그
        노드의 요지 문면과 **덮인 원문 번호들**»이고, 내용의 과녁은 언제나
        원문 번호다. 번호가 문면 밖에만 있으면 어느 요지가 어느 번호인지를 받는
        쪽이 되짚을 수 없다.
        """
        return f"[{self.item_no}] {self.gist}" if self.gist else f"[{self.item_no}]"
