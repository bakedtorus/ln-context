"""SupersedeOutcome — 대체 한 번의 결과.

성공의 저장은 **병립 간선 하나 + 자식 이행 + 대상의 색인 철거**다. 판은 서지
않는다 — 어느 본문도 안 바뀌고, 바뀌는 것은 둘 사이의 관계다.

**이행된 자식 수를 0이어도 싣는다**: 이 문은 시스템이 **말없이** 트리를 재배선
하는 유일한 자리라, 그 수가 «무엇이 나 몰래 움직였나»를 보이는 유일한 표면이다
(마지막). 0은 «옮길 자식이 없었다»는 사실이지 빈칸이 아니다 — 대상이 잎이면
0이 정직한 답이고, 그 자리에 아무것도 안 실으면 부르는 쪽이 «이 대체가 가지를
데려갔는지»를 응답만 보고는 모른다.

★**계수 하나뿐이다**: 옛 꼴은 같은 사실을 문장으로 한 번 더 실었는데
(문턱을 넘는 재배선의 고지), 그 문장이 나르던 값이 이 칸 그대로였다. 문턱을 넘는
재배선은 여전히 loud 로그로 뜬다 — 우리가 읽을 자리는 로그이고, 부르는 쪽이 읽을
자리는 이 계수다.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class SupersedeOutcome:
    """물러난 번호·그 자리에 선 번호·근거 매듭·이행된 자식 수."""

    target_no: int
    successor_no: int
    ground_knot_no: int
    migrated_children: int = 0
    # 대상 아래 남긴 근거 가지의 뿌리 — 근거가 대상 아래에 없으면 None.
    kept_child_no: Optional[int] = None
