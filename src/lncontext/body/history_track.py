"""HistoryTrack — 이력열람 **1단계**의 응답.

구조 전수다: 판 열 전량 + 대체 이행 사건을 시각 축으로 병합한 열, 그리고 **다음
문**(판 좌표로 2단계를 부르라). 본문이 없고 예산 축이 없다.

★**두 단계의 순서가 구조로 강제된다**(마지막): 판 좌표는 1단계에서만 나오고
과거 판은 색인에 없으므로 검색으로 우회되지 않는다. 그래서 이 응답이 나르는
:meth:`ordinals` 가 2단계의 유일한 입구다.

★**무근거 개정 판은 결함이지 거절이 아니다**: 수정·삭제 판에 근거 매듭이 없는
것은 쓰기 검증이 뚫린 흔적이라 loud 로그 + 표식으로 남기고, 이력 자체는 그대로
답한다 — 답을 막으면 그 흔적을 볼 수단까지 막힌다.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Tuple

from lncontext.body.history_event import REVISION, HistoryEvent
from lncontext.interface_text import (
    LOOKUP_CURRENT,
    LOOKUP_DELETED,
    TOOL_GET_NODE_REVISION,
)

# 다음 문 — 판 좌표로만 열리는 2단계의 이름이다.
NEXT_DOOR = TOOL_GET_NODE_REVISION


@dataclass(frozen=True)
class HistoryTrack:
    """번호 하나의 구조 전수 — 시각 순 사건 열 + 총 판 수 + 현행 여부."""

    item_no: int
    events: Tuple[HistoryEvent, ...]
    total_versions: int
    is_current: bool

    def ordinals(self) -> Tuple[int, ...]:
        """2단계에 넣을 수 있는 판 서수 전량(시각 순)."""
        return tuple(
            event.ordinal
            for event in self.events
            if event.kind == REVISION and event.ordinal is not None
        )

    def flaws(self) -> Tuple[HistoryEvent, ...]:
        """검증을 우회한 흔적이 남은 사건들 — 표면이 그 수를 함께 싣는다."""
        return tuple(
            event for event in self.events if event.validation_bypassed()
        )

    def lookup_tag(self) -> str:
        """이 번호가 지금 현행인가 삭제됐나 — 삼분 어휘의 둘 중 하나."""
        return LOOKUP_CURRENT if self.is_current else LOOKUP_DELETED

    def next_tool(self) -> str:
        """다음 문 — 내용은 판 좌표로만 열린다(두 단계의 순서)."""
        return NEXT_DOOR
