"""ReserveOutcome — 예약이 돌려주는 것 (계약).

«번호를 받는 행위와 정본 대면이 **한 응답에 융합된다**» — 그래서 이
값객체는 예약 번호·만료 창과 대면 결과를 함께 나른다. 둘을 두 호출로 가르면
«번호만 받고 대면은 안 보는» 경로가 생기고, 그게 열리는 순간 2스텝의 요점(정본과
마주치지 않고는 항목을 못 세운다)이 사라진다.

고지(``notices``)는 자르지 않은 흔적이다 — 질의 상한 초과 같은 일은 **절단이
아니라 loud 고지**로 나간다. 못 실은 몫의 크기는 고지가 아니라 **경계의
진술의 계수**가 말한다(«형제 N») — 매 응답 서는 사실이라 고지의 자리가
아니다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Tuple

from lncontext.body.confrontation_result import ConfrontationResult
from lncontext.body.notice import Notice


@dataclass(frozen=True)
class AdoptedNode:
    """초안이 데려갈 자식 하나의 지금 판 — 쓰는 이가 읽고 확정하도록 응답이 싣는다."""

    node_no: int
    summary_text: str
    body_text: str
    body_state: str
    revision_ordinal: int


@dataclass(frozen=True)
class ReserveOutcome:
    """예약 번호 · 만료 창 · 대면 결과 — 한 응답."""

    reservation_no: int
    expires_at: float
    confrontation: ConfrontationResult
    notices: Tuple[Notice, ...] = field(default_factory=tuple)
    # 초안이 데려갈 자식들 — 번호 차례, 밝히지 않았으면 비었다.
    adopted: Tuple[AdoptedNode, ...] = field(default_factory=tuple)

    def presented_numbers(self) -> Tuple[int, ...]:
        """이 대면이 실제로 보인 번호들 — 등록의 R10이 대조할 집합."""
        return self.confrontation.numbers()
