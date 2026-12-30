"""«그 번호를 못 쓴다»의 한 자리 — 부재 ⊥ 삭제.

쓰는 문과 읽는 문이 **같은 술어**를 본다: 판 열이 없거나(부재) 마지막 판이 삭제
이거나(삭제). 앞 세대에서는 그 한 술어가 자리마다 다른 코드로 답해 «그 번호가
없다»가 열세 코드로 흩어져 있었다 — 조건이 같으면 답도 하나여야 한다.

값 셋만 진다: 어느 인자를 고칠 것인가 · 어느 번호가 · 어떤 상태인가. 삭제에는 판
서수가 함께 실린다(이력에서 «언제 지워졌나»를 이어 묻는 좌표이고, 부재에는 그
좌표가 아예 없다).
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from lncontext.body.item_store import ItemStore
from lncontext.body.refusal import Refusal
from lncontext.interface_text import (
    NODE_STATE_ABSENT,
    NODE_STATE_DELETED,
)


def node_absence_refusal(
    items: ItemStore, node_no: int, argument_name: str
) -> Optional[Refusal]:
    """그 번호가 실재하고 현행이면 ``None``, 아니면 고칠 거리를 실은 거절."""
    head = items.head(node_no)
    if head is None:
        values: Dict[str, Any] = {
            "argument_name": argument_name,
            "node_no": node_no,
            "node_state": NODE_STATE_ABSENT,
        }
        return Refusal(case="node_absent", values=values)
    if head.is_deletion():
        return Refusal(
            case="node_deleted",
            values={
                "argument_name": argument_name,
                "node_no": node_no,
                "node_state": NODE_STATE_DELETED,
                "revision_ordinal": head.ordinal,
            },
        )
    return None
