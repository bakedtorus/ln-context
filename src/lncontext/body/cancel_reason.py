"""CancelReason — 취소 사유 («취소 사유 = 구조화[잠정]»).

취소는 예약의 1급 종결이고, 그 **사유 열이 «중복의 자석이 되는 항목»의 유일한
집계 재료**다. 자유 텍스트로 두면 그 집계를 포기하는 것이라 §13.2는
구조화를 잠정 채택했다.

★**어휘의 나머지 항목은 정본이 아직 정하지 않았다**(«남은 것은 어휘의
나머지 항목» — 보고 대상). 그래서 여기서 닫힌 어휘를 **지어내지 않는다**:
정본이 실제로 못박은 한 항목(«이미 다룸» — 이때 대상 번호 필수 동반)만 상수로
서고, 나머지 사유는 문자열로 받되 비어 있는 것만 막는다. 어휘가 정해지면 이
한 자리에서 닫는다.

«이미 다룸»이 여기 사는 이유는 마지막이다 — 히트 응답 어휘에서 그 말이
빠졌으므로(등록을 진행하며 «이미 다뤄졌다»는 자기모순) 그 판단의 표현 자리가
취소 하나로 남았다.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from lncontext.interface_text import CANCEL_ALREADY_COVERED

# 정본이 못박은 유일한 사유 코드 — 대상 번호를 반드시 동반한다.
# 토큰의 정본은 카탈로그다(:mod:`lncontext.interface_text`).
ALREADY_HANDLED = CANCEL_ALREADY_COVERED


@dataclass(frozen=True)
class CancelReason:
    """사유 코드 + (이미 다룸이면) 그 대상 번호."""

    code: str
    target_no: Optional[int] = None

    def __post_init__(self) -> None:
        if not self.code.strip():
            raise ValueError(
                "the discard reason is empty - the reason column is the "
                "only material for counting which nodes attract duplicate "
                "drafts, so it cannot be blank"
            )

    def requires_target(self) -> bool:
        """대상 번호를 반드시 동반해야 하는 사유인가."""
        return self.code == ALREADY_HANDLED
