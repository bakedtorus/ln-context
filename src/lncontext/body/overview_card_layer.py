"""OverviewCardLayer — 꼬리가 있으면 카드를 시도한다.

**대상은 뜻으로 찾는 검색 둘**이다: recall과 예약 대면. 둘 다 «검색 한 벌이 고른
것을 예산 안에서 입히는» 같은 모양이라, 조립 자리가 이 한 벌을 함께 쓴다 — 각자
묶으면 같은 꼬리가 창구에 따라 달리 보이기 시작한다.

차례가 규율이다:

1. **전문 층이 먼저 선다.** 여기 오는 것은 그 층이 다 쓰고 **남은 히트**뿐이고,
   비면 카드 층은 아예 없다(0장 = 칸 자체가 없다).
2. **수명 장부 판정이 카드 조립보다 먼저다.** 이번 수명에 이미 준 항목은 꼬리에
   들어오지 않는다 — 접어서 아낀 자리를 카드가 도로 채우면 접은 뜻이 없다.
3. **현재 부모별로 묶는다.** 카드의 차례는 각 묶음 **최고 구성원의 순위순**이고
   (묶음이 처음 열린 자리가 곧 그 순위다), 카드 안 구성원도 순위순이다.
4. **담기는 카드 단위 탐욕.** 통째로 들어가면 싣고, 안 들어가면 그 카드를
   **건너뛰어** 구성원을 번호로 돌려보내고 다음 카드로 간다. 뒤 카드가 작으면
   실린다 — 여기서 멈추면 «앞이 컸다»는 이유로 뒤가 전부 사라진다.

★**이 층은 거절을 낳지 않는다**: 예산이 모자란 것은 병이 아니라 해상도의 선택이고,
못 실은 자리는 번호 행이 그대로 받는다.
"""

from __future__ import annotations

import logging
from typing import Dict, List, Optional, Sequence, Tuple

from lncontext.body.card_member import CardMember
from lncontext.body.companion import Companion
from lncontext.body.confrontation_hit import ConfrontationHit
from lncontext.body.overview_card import OverviewCard

logger = logging.getLogger(__name__)


class OverviewCardLayer:
    """꼬리 히트들 → 부모별 카드 몇 장(예산 안에서)."""

    def __init__(self, companion: Companion) -> None:
        """부모 요지의 문면은 :class:`Companion` 것을 그대로 쓴다.

        루트·삭제된 부모의 문면이 두 자리에서 지어지면 같은 사실이 두 얼굴을
        갖는다 — 이 층은 묶기와 예산만 진다.
        """
        self._companion = companion

    def build(
        self, tail: Sequence[ConfrontationHit], total: int
    ) -> Tuple[OverviewCard, ...]:
        """*tail* (순위순) → 카드들. *total* 은 이 응답의 카드 글자 총량이다.

        *total* 이 0이면 카드 층이 **없다** — 자리표가 그렇게 말한 것이지 무언가
        실패한 것이 아니다(응답의 꼴은 카드 이전과 정확히 같아진다).
        """
        if total <= 0 or not tail:
            return ()
        cards: List[OverviewCard] = []
        spent = 0
        skipped = 0
        for card in self._grouped(tail):
            size = card.size()
            if spent + size > total:
                # 자르지 않고 통째로 건너뛴다 — 반쪽 카드는 «이 부모 아래 이게
                # 전부»라는 거짓이다. 구성원은 번호 행으로 돌아간다.
                skipped += 1
                continue
            cards.append(card)
            spent += size
        logger.debug(
            "overview cards — %d tail hits -> %d cards "
            "(%d/%d characters) · %d skipped",
            len(tail),
            len(cards),
            spent,
            total,
            skipped,
        )
        return tuple(cards)

    # ------------------------------------------------------------------ 내부

    def _grouped(
        self, tail: Sequence[ConfrontationHit]
    ) -> Tuple[OverviewCard, ...]:
        """현재 부모별 묶음 — **처음 열린 차례**가 곧 최고 구성원의 순위다."""
        buckets: Dict[Optional[int], List[CardMember]] = {}
        for hit in tail:
            buckets.setdefault(hit.current_parent, []).append(
                CardMember(
                    item_no=hit.item_no, gist=hit.gist, close_basis=hit.close_basis
                )
            )
        return tuple(
            OverviewCard(
                parent_no=parent,
                parent_gist=self._companion.parent_gist(parent),
                members=tuple(members),
            )
            for parent, members in buckets.items()
        )
