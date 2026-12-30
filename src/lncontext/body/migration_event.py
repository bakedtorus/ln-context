"""MigrationEvent — 이행 사건 한 줄.

한 항목이 구 부모에서 새 부모로 옮겨 간 사실이다. 사유가 둘이라 ``cause`` 가
그것을 진다:

- **대체이행** — 시스템이 **말없이** 하는 재배선(대체 간선이 눕자 구 노드의
  자식들이 따라간다). 행위자의 동사가 아니므로 자식마다 사건이 남는다.
  ``ground_from``·``ground_to`` = 근거가 된 **대체 간선의 두 끝점**(신·구).
- **재배치** — 행위자가 명시로 옮긴 것. 근거 간선이 없으므로 두 칸이
  ``None`` 이다. 근거가 «없는» 것이 아니라 «간선이 아닌» 것이다 — 재배치는
  아직 아무 결론도 나지 않은 가지만 움직이므로 근거로 삼을 매듭 자체가 없다.
  그 대신 ``reason`` 이 **자유 산문의 사유**를 나른다(두 갈래 모두
  필수). 대체이행에는 그 칸이 비어 있다: 그건 행위자가 부른 이동이 아니고, 그
  «왜»는 대체 간선의 근거 매듭이 이미 답한다.

이력열람 1단계가 판 열에 이 사건을 시각 축으로 병합한다. 그 병합이 없으면
«어쩌다 여기 매달렸나»가 어느 창구로도 안 답해지고, ``cause`` 가 없으면
«남이 데려갔다»와 «내가 옮겼다»가 한 줄로 뭉개진다.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Optional, Tuple

from lncontext.interface_text import (
    MIGRATION_CAUSE_TOKENS,
    MIGRATION_RELOCATION,
    MIGRATION_SUPERSESSION,
)

logger = logging.getLogger(__name__)

# 이행 사유의 닫힌 어휘(어휘 확장은 이 자리의 개정으로 국소화).
# 토큰의 정본은 카탈로그다(:mod:`lncontext.interface_text`).
CAUSE_SUPERSESSION = MIGRATION_SUPERSESSION
CAUSE_RELOCATION = MIGRATION_RELOCATION
MIGRATION_CAUSES = MIGRATION_CAUSE_TOKENS


@dataclass(frozen=True)
class MigrationEvent:
    """한 항목이 구 부모에서 새 부모로 옮겨 간 사실."""

    seq: int
    child_no: int
    old_parent: int
    new_parent: int
    cause: str
    ground_from: Optional[int]
    ground_to: Optional[int]
    at: float
    reason: Optional[str] = None

    def __post_init__(self) -> None:
        """사유 칸은 **재배치의 것**이다 — 대체이행에 실리면 배선 사고다.

        저장 형태의 CHECK가 같은 규칙을 이미 지므로 여기 걸리는 것은 저장을
        지나지 않고 조립된 값뿐이다(사용자 입력의 병이 아니라 이 층의 버그라
        거절이 아니라 raise다). 반대 방향 — 재배치인데 사유가 없다 — 은 여기서
        터뜨리지 않는다: 읽기가 쓰기의 성공을 가정하지 않으므로 문면 짓는
        자리가 그 결손을 **표식으로** 드러낸다.
        """
        if self.cause != CAUSE_RELOCATION and self.reason is not None:
            raise ValueError(
                f"supersession migration event {self.seq} carries a "
                f"relocation reason: {self.reason!r}. The reason column "
                "belongs to a move an actor asked for; leave it None here."
            )

    def is_relocation(self) -> bool:
        return self.cause == CAUSE_RELOCATION

    def ground_pair(self) -> Optional[Tuple[int, int]]:
        """근거 간선의 두 끝점 — **없음과 반쪽을 가르는 한 자리**.

        소비자가 둘 있고(이력열람 1단계·핀포인트 상태) 둘 다 «쌍이거나 없거나»
        만 받으므로, 두 칸을 쌍으로 접는 규칙을 여기 한 벌만 둔다. 각자 접으면
        아래 셋째 갈래의 처리가 언젠가 갈린다.

        - 둘 다 ``None`` — **재배치**다. 근거가 «없는» 것이 아니라 «간선이
          아닌» 것이므로 쌍이 아니라 ``None`` 이 정직한 답이다.
        - 둘 다 있음 — 대체 간선의 (신, 구).
        - 한쪽만 — **구조 위배**다(저장이 이미 이상하다). 조용히 0으로 채우면
          없는 간선이 이력에 사실처럼 서므로 loud error를 남기고 ``None`` 으로
          답한다 — 절반의 진실을 쌍으로 위장하지 않는다.
        """
        if self.ground_from is None and self.ground_to is None:
            return None
        if self.ground_from is None or self.ground_to is None:
            logger.error(
                "structural violation — the ground edge of migration event "
                "%d (node %d · cause %s) has only one end: from=%r · to=%r "
                "(treated as having no ground)",
                self.seq,
                self.child_no,
                self.cause,
                self.ground_from,
                self.ground_to,
            )
            return None
        return (self.ground_from, self.ground_to)
