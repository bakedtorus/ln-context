"""NodeMark — 연결관계도의 끝점 표식.

**요지·본문을 싣지 않는다** — 이 표면은 위상만 답한다. 그래서 여기 있는 것은
«그 끝이 어떤 상태인가»뿐이고, 내용이 필요하면 번호로 핀포인트·recall에 간다.

두 표식이 서로 다른 규율을 진다:

- **삭제됨** — 표식만·요지 없음·**확장 기점 아님**. 삭제된 잎을 가리키던 인용·
  병립 간선은 지우지 않고 여기서 끝점 표식으로 남되, 거기서 더 뻗지 않는다.
- **물러남** — **정상 노드다**. 확장 기점이 되고 대체 간선으로 후계에 잇는다.
  이 표면이 물러난 몸체의 **주 도달로**라, 여기서마저 숨기면 «현행에 공존»이
  표면에서 거짓이 된다.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from lncontext.interface_text import (
    NODE_STATE_DELETED,
    NODE_STATE_SUPERSEDED,
)


@dataclass(frozen=True)
class NodeMark:
    """한 끝점의 상태 표식 — 내용은 없다(위상만 답한다)."""

    item_no: int
    is_deleted: bool = False
    is_withdrawn: bool = False
    successor_no: Optional[int] = None

    def is_expandable(self) -> bool:
        """이 끝에서 그래프를 더 뻗는가 — 삭제된 끝에서만 멈춘다."""
        return not self.is_deleted

    def mark_tag(self) -> Optional[str]:
        """표식 한 낱말 — 없으면 ``None``(지어낸 표식을 붙이지 않는다).

        ★**두 표식이 한 칸에 선다**: 삭제됨과 물러남은 배타적이라
        불리언 둘로 답하면 «둘 다 참»이라는 있을 수 없는 꼴이 표현 가능해진다.
        후계 번호는 물러남에만 딸리므로 제 칸으로 따로 간다.
        """
        if self.is_deleted:
            return NODE_STATE_DELETED
        if self.is_withdrawn:
            return NODE_STATE_SUPERSEDED
        return None
