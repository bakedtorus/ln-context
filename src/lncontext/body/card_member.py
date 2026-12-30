"""CardMember — 조망 카드에 실리는 구성원 한 줄.

칸은 둘뿐이다: **번호와 요지**. 본문·층 태그·부모·출처 표식은 이 층의 것이
아니다 — 카드는 전문 층에 못 든 자리를 «무엇인지»만큼만 채우는 해상도이고, 더
필요하면 번호로 핀포인트를 한 번 더 부르면 된다(검색 비용 0).

★**순위 숫자를 달지 않는다**: 응답 안의 번호 체계는 항목 번호 하나뿐이다. 두
번째 번호가 서면 그 자리에서만 뜻이 있는 이름이 생기고, 받는 쪽이 그것으로
무엇을 가리키면 다음 응답에서 어긋난다. 순위는 **줄의 차례**가 나른다.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class CardMember:
    """카드 한 장 안의 한 줄 — 번호 + 요지."""

    item_no: int
    gist: str
    # 닫혔으면 그 근거 — 히트의 값을 옮긴다.
    close_basis: Optional[str] = None

    def size(self) -> int:
        """이 줄이 카드 예산에서 먹는 글자 수 — 요지만 센다(번호는 수다)."""
        return len(self.gist)
