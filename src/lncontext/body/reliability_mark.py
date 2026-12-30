"""ReliabilityMark — node 하나가 응답에 함께 싣는 신뢰 값.

값은 둘이다: stage에 선언된 수준(``unconfirmed`` · ``observed``)과, 수준이
``unconfirmed`` 일 때 그 node를 인용한 확정판(작업 축 첫 stage node)의 번호들.
계산은 :class:`~lncontext.body.reliability_levels.ReliabilityLevels` 가 하고, 이
값객체는 나르기만 한다 — 그래서 본문 조립의 값객체들이 무거운 읽기 모듈을 import
하지 않고 이것만 문다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Tuple

from lncontext.interface_text import RELIABILITY_UNCONFIRMED


@dataclass(frozen=True)
class ReliabilityMark:
    """수준과 (미확인이면) 확정판 번호들 — 번호는 오름차순, 비면 칸을 싣지 않는다."""

    level_tag: str
    adopted_by_nos: Tuple[int, ...] = field(default_factory=tuple)

    def is_unconfirmed(self) -> bool:
        return self.level_tag == RELIABILITY_UNCONFIRMED


__all__ = ["ReliabilityMark"]
