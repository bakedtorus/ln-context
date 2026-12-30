"""RelocateOutcome — 재배치 한 번의 결과.

구 부모를 함께 돌려주는 이유: 재배치는 **트리의 형태를 바꾸는** 행위라, 행위자가
«무엇이 어디서 어디로 갔는가»를 응답만 보고 확인할 수 있어야 한다. 옮겨 간 서브
트리의 크기(``moved_subtree``)도 같은 이유로 싣는다 — 잎 하나를 옮긴 것과 가지
전체를 옮긴 것은 다른 사건이고, 그 차이가 응답에 안 보이면 «시스템이 말없이
재배선했다»가 된다(의 이행 고지와 같은 결).

**태그 칸 셋은 태그를 함께 바꿨을 때만 찬다**(. 안 바꾼
재배치의 답에서 셋이 비어 있는 것이 곧 «판이 서지 않았다»는 사실이다 — 옛 태그를
«바뀌지 않았음»의 표시로 채워 넣으면 두 사건이 같은 꼴로 답해져, 재분류 판이 하나
누웠는지를 응답만 보고는 알 수 없게 된다.

★**두 플래그가 «무엇이 실제로 눕었나»를 말한다**. 부모도 태그도 그대로인
요청은 거절이 아니라 **아무것도 안 쓰고 성공**한다 — 빈 이행 사건을 «안 쓰는 것»이
답이기 때문이다. 그러면 성공한 응답만 보고는 사건이 눕었는지 알 수 없어지므로, 그
사실을 값으로 싣는다: ``moved_flag`` 는 이행 사건이 하나 눕었는가, ``stage_changed_flag``
는 재분류 판이 하나 섰는가.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class RelocateOutcome:
    """항목 하나가 옮겨 간 사실 — 두 끝점·서브트리 크기·(있었다면) 재분류."""

    item_no: int
    old_parent: int
    new_parent: int
    moved_subtree: int
    old_stage_tag: Optional[str] = None
    new_stage_tag: Optional[str] = None
    retag_ordinal: Optional[int] = None
    moved_flag: bool = True
    stage_changed_flag: bool = False

    def is_retagged(self) -> bool:
        """이 이사가 층 태그까지 바꿨는가 — 재분류 판이 하나 누웠는가."""
        return self.stage_changed_flag

    def wrote_nothing(self) -> bool:
        """아무것도 안 눕은 이사인가 — 부모도 태그도 그대로였다."""
        return not self.moved_flag and not self.stage_changed_flag
