"""PinpointEntry — 핀포인트 삼분 응답의 한 줄.

§8: 요청 번호마다 **명시적으로 하나씩**, 삼분한다 — **현행**(가벼운 꼴 + 상태
전부) ⊥ **삭제됨**(내용을 싣지 않는다·이력은 별도 호출) ⊥ **존재하지 않음**(취소·
만료는 번호 구멍의 사유로 노출하고 예약중은 접는다).

★**삭제됨에 내용을 얹지 않는 이유가 구조다**: 얹는 순간 현행 창구가 이력
창구를 겸해 «과녁은 현행 하나»가 무너진다. 그래서 이 줄이 나르는 것은 상태 값과
**다음 문**뿐이다.

★**사유는 문장이 아니라 값이다**: 옛 줄은 「이 번호는 예약된 적이
없다」 같은 산문을 실었는데, 그 산문은 부를 때마다 같은 말이라 도구 설명의
자리였다. 여기 남는 것은 그 번호가 실제로 놓인 상태 하나
(:data:`~lncontext.interface_text.ABSENCE_STATE_TOKENS`)다.

★**열린 초안은 «서 있다»까지만 말한다**(잠정): 취소·만료가 «번호에 구멍이
난 사유»로 노출되듯 열린 초안도 상태 하나(``drafted``)로 답하되, 그 내용은 어느
칸으로도 안 나간다(:attr:`companion` 이 비어 있다). 2스텝 계약이 예약의 외부
가시성을 정하지 않았으므로 여기서 새 가시성을 발명하지 않는다 — 상태 하나는
옛 문면(«이 번호는 아직 노드가 아니다·확정되지 않았다»)이 이미 말하던 사실의
값이고, 그보다 더 주지 않는다. 재론 조건: 계약이 예약의 외부 가시성을 정할 때.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Tuple

from lncontext.body.item_companion import ItemCompanion
from lncontext.interface_text import (
    LOOKUP_ABSENT,
    LOOKUP_CURRENT,
    LOOKUP_DELETED,
    LOOKUP_TOKENS,
)

# 삼분 — 이 셋 밖의 값을 만들지 않는다. 토큰의 정본은 카탈로그다.
PRESENT = LOOKUP_CURRENT
DELETED = LOOKUP_DELETED
ABSENT = LOOKUP_ABSENT
PINPOINT_KINDS = LOOKUP_TOKENS


@dataclass(frozen=True)
class PinpointEntry:
    """번호 하나의 답 — 셋 중 하나 + (현행이면) 상태 꼴 한 벌."""

    item_no: int
    kind: str
    companion: Optional[ItemCompanion] = None
    # 번호에 구멍이 난 자리가 실제로 놓인 상태(:data:`~lncontext.interface_text.
    # ABSENCE_STATE_TOKENS`) — 삭제된 노드는 ``kind`` 가 이미 답하므로 비어 있다.
    absence_state: str = ""
    next_tool: str = ""
    asked_times: int = 1
    # 현행 판의 구조화 명세 ``(kind_tag, spec_json)`` — 명세가 없는 판이면 비어 있다.
    structured_spec: Optional[Tuple[str, str]] = None

    def __post_init__(self) -> None:
        if self.kind not in PINPOINT_KINDS:
            raise ValueError(
                f"get_nodes answer kind outside the vocabulary: "
                f"{self.kind!r} — allowed kinds {PINPOINT_KINDS}"
            )
        if self.kind == PRESENT and self.companion is None:
            raise ValueError(
                f"a current answer carries no node companion: node "
                f"{self.item_no} — the current answer is the place that "
                "carries the whole state"
            )
        if self.kind != PRESENT and self.companion is not None:
            raise ValueError(
                f"a deleted or absent answer carries content: node "
                f"{self.item_no} — this tool answers about current nodes "
                "only; the changelog is a separate tool"
            )
        if self.kind == ABSENT and not self.absence_state:
            raise ValueError(
                f"node {self.item_no} answered {ABSENT!r} with no absence "
                "state — a silent empty answer is not allowed here"
            )
        if self.kind != ABSENT and self.absence_state:
            raise ValueError(
                f"node {self.item_no} answered {self.kind!r} carries an "
                f"absence state {self.absence_state!r} — that value only "
                "means anything where no node stands"
            )

    def was_folded(self) -> bool:
        """같은 번호를 여러 번 물었나(접은 사실을 줄이 나른다)."""
        return self.asked_times > 1
