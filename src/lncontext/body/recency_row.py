"""RecencyRow — 최근활동의 한 행 (의 시각 축 창구).

행이 되는 것은 **사건 하나**다 — 판 하나 또는 이행 하나. 그 사건의 문면은
:class:`~lncontext.body.history_event.HistoryEvent` 가 이미 지은 것을 그대로 쓰고,
이 행이 얹는 것은 **누구의 사건인가**(번호·요지)뿐이다.

★**문면을 다시 짓지 않는다**: 같은 사건을 이력열람 1단계와 이 창구가 나란히 답하는데
문장을 각자 지으면 «같은 사건이 문에 따라 달리 읽히는» 자리가 생긴다. 결함 관측
(무근거 개정·사유 없는 재분류)도 그 한 벌에 있어서, 이 창구는 판정을 따로 하지
않는다 — 같은 판정을 두 자리에 두지 않는 것이 규율이다.

★**구조 칸은 이력의 몫이다**: 여기 서는 것은 시각·번호·요지·문면 넷뿐이고, 이행의
근거 간선이나 재분류의 옛→새 태그 쌍 같은 구조 칸은 싣지 않는다. 이 문의 축은
저장소 전체의 **시각**이라 한 항목의 구조를 답할 자리가 아니다 — 번호를 얻었으면
이력열람으로 간다(두 단계).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Tuple

from lncontext.body.history_event import REVISION, HistoryEvent


@dataclass(frozen=True)
class RecencyRow:
    """사건 하나 + 그 사건이 누구의 것인가(번호·요지)."""

    item_no: int
    gist: str
    event: HistoryEvent
    # 요지를 못 읽은 자리의 관측(:data:`~lncontext.interface_text.
    # FLAW_NO_REVISION_COLUMN`) — 빈 요지를 조용히 두지 않는다.
    structural_flaw: Optional[str] = None

    def at(self) -> float:
        """사건의 시각 — 이 문의 유일한 축."""
        return self.event.at

    def kind(self) -> str:
        """판인가 이행인가 — 두 출처가 한 열에 서므로 종류가 그것을 가른다."""
        return self.event.kind

    def order_key(self) -> Tuple[float, int, int, int]:
        """차례의 키 — **이력 1단계와 같은 규칙**에 전역용 tie 하나를 더한다.

        1단계의 키는 (시각, 판 먼저, 그 열의 순서)다: 같은 op 안에서 눕는 판과
        이행은 시각이 같을 수 있어 종류가 다음 눈금이 되고, 그 다음이 판 서수다.
        여기서 다른 것은 **모집단이 저장소 전체**라는 점 하나뿐이라, 서로 다른
        항목의 사건이 같은 시각에 설 수 있다 — 그래서 항목 번호를 마지막 tie로
        더한다. 결정론이 없으면 같은 저장소가 부를 때마다 다른 차례를 답한다.

        이 키는 **오름차순**이다(1단계와 같은 방향) — 최근순은 이 열을 뒤집어서
        얻는다. 키를 뒤집어 새로 짓지 않는 이유는 같은 것이다: 규칙이 둘이 되면
        언젠가 갈린다.
        """
        return (
            self.at(),
            0 if self.kind() == REVISION else 1,
            self.event.ordinal if self.event.ordinal is not None else 0,
            self.item_no,
        )
