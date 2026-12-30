"""OverviewCard — 예산 밖 꼬리의 **부모별 조망 카드**.

응답의 해상도는 세 층이다: 상위는 **전문**, 예산 밖 꼬리는 이 **카드**(부모 요지
+ 구성원들의 요지·번호), 카드 예산마저 밖은 **번호**. 전문과 번호 사이의 절벽을
이 층이 메운다 — 번호만 남은 자리는 «무엇인지»를 한 글자도 안 말한다.

★**조립 층의 산물이다**: 저장소·색인·캐시 어디에도 눕지 않는다. 이 응답에 실릴
것을 이 응답에서 묶은 것이라 다음 응답의 카드는 다시 계산되고, 그래서 카드가
낡는 자리가 아예 없다.

★**성질 고지는 여기 없다**: «이번 검색에 걸린 것의 묶음이지 그 부모의 전량도
소속 단정도 아니다»는 매 응답 글자 하나까지 같아 **도구 설명이 한 번 나른다**
(응답 안의 방어 고정 문구는 히트 수만큼 곱해진다).

★**반쪽 카드는 없다**: 한 카드는 통째로 들어가거나 통째로
빠진다. 잘린 카드는 «이 부모 아래 이게 전부»라는 거짓을 말하기 때문이다.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Tuple

from lncontext.body.card_member import CardMember


@dataclass(frozen=True)
class OverviewCard:
    """부모 하나 + 이번 검색이 그 아래에서 데려온 꼬리 구성원들."""

    parent_no: Optional[int]
    parent_gist: str
    members: Tuple[CardMember, ...]

    def numbers(self) -> Tuple[int, ...]:
        """이 카드가 실은 항목 번호들 — 순위순 그대로."""
        return tuple(member.item_no for member in self.members)

    def size(self) -> int:
        """카드 예산에서 먹는 글자 수 = 부모 요지 + 구성원 요지들.

        번호는 세지 않는다 — 계량의 과녁은 **실리는 텍스트**이고, 번호는 어느
        해상도에서든 나가는 뼈대다(카드가 없어도 그 자리는 번호 행이 된다).
        """
        return len(self.parent_gist) + sum(
            member.size() for member in self.members
        )
