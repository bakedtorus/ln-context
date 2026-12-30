"""SplitOutcome — split 한 번의 결과.

성공의 저장은 **node 둘 + 간선 셋 + 자식 배치 + 대상의 색인 철거**다. 응답은 두 새
번호와 part별 옮긴 자식 수다. 옮긴 수는 0이어도 싣는다 — 대체와 같은 이유다:
시스템이 트리를 재배선하는 자리라 그 수가 «무엇이 움직였나»를 보이는 유일한
표면이다.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class SplitOutcome:
    """물러난 번호·후계 번호·형제 번호·두 part가 받은 자식 수."""

    target_no: int
    successor_no: int
    sibling_no: int
    stage_tag: str
    # 두 새 node 판의 서수 — 쓰기 표면이 호출자의 수명 장부에 적는다.
    successor_ordinal: int
    sibling_ordinal: int
    migrated_children: int = 0
    relocated_children: int = 0
