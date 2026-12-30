"""PinpointReport — 핀포인트 묶음 한 번의 응답.

번호 묶음에 **요청 순서대로** 답한다. 중복은 시스템이 접고(같은 번호를 두 번
읽지 않는다) **접은 수를 명시**한다 — 조용히 접으면 «내가 열을 물었는데 여덟이
왔다»가 설명되지 않는다.

★**강등이 없다**: 상태 여섯이 전부 키 조회 한 겹의 저장 사실이라 이 창구는
검색을 부르지 않는다 — 결정론적이고 색인 상태에 매이지 않는다. 그래서 이 응답에는
``unindexed``/``indexing`` 같은 라벨 자리가 아예 없다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Tuple

from lncontext.body.pinpoint_entry import PinpointEntry
from lncontext.body.reflection_axis import CarriedAxes


@dataclass(frozen=True)
class PinpointReport:
    """요청 순서대로의 줄들 + 접은 중복 수."""

    entries: Tuple[PinpointEntry, ...]
    asked: int
    folded: int
    # 본문을 낸 닫음 node 들의 축과 실은 축 본문.
    carried: CarriedAxes = field(default_factory=CarriedAxes)

    def numbers(self) -> Tuple[int, ...]:
        """답한 번호들 — 요청 순서 그대로(중복은 접혀 한 번씩)."""
        return tuple(entry.item_no for entry in self.entries)

    def count_of(self, kind: str) -> int:
        """삼분 중 한 종류의 건수 — 응답의 계수 칸이 읽는 자리.

        ★**집계 «문장»은 사라졌다**: 같은 사실을 산문으로 한 번 더 적으면 세는
        쪽이 그 문장을 파싱해야 한다. 남는 것은 계수뿐이고, 문면 짓기는 이
        객체의 일이 아니다.
        """
        return sum(1 for entry in self.entries if entry.kind == kind)

