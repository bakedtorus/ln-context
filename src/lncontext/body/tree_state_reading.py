"""TreeStateReading — 조회 표면이 노드 상태를 묻는 **한 벌의 문**.

계층구조와 TODO 지도는 «어느 노드가 어떤 상태인가»를 두 곳에서 받을 수 있다:
평상시의 파생 상태 표(:class:`~lncontext.body.tree_state_table.TreeStateTable`)와,
표를 믿지 못하는데 고칠 수도 없는 자리의 대체 훑기(:class:`~lncontext.body.
survey_state_reading.SurveyStateReading`). 두 표면이 그 갈림을 각자 지면 «표가
있을 때»와 «없을 때»의 코드가 네 벌이 되고, 그중 하나가 반드시 낡는다.

그래서 갈림은 :class:`~lncontext.body.tree_state_gate.TreeStateGate` 한 자리에서
끝나고, 표면은 여기 적힌 두 물음만 안다. **표면은 자기가 어느 쪽을 받았는지
몰라도 된다** — 다만 :meth:`is_fallback` 이 참이면 경계의 진술이 그 사실을 실어야
한다(degrade는 조용할 수 없다).
"""

from __future__ import annotations

from typing import Dict, Optional, Protocol, Sequence, Tuple

from lncontext.body.tree_state_row import TreeStateRow


class TreeStateReading(Protocol):
    """한 판의 노드 상태 원장 — 표이거나 대체 훑기다."""

    def row_of(self, item_no: int) -> Optional[TreeStateRow]:
        """그 번호의 상태 행 — 없으면 ``None``.

        ``None`` 은 «삭제됐거나 이 저장소에 없다»이고, 현행 노드에서 나오면
        구조 위배다(부르는 쪽이 loud로 말하고 재구축을 돌린다).
        """

    def rows_of(self, numbers: Sequence[int]) -> Dict[int, TreeStateRow]:
        """여러 번호의 행을 **한 번에** — 없는 번호는 빠진 채로 온다.

        열거는 노드마다 자식 전량의 행을 함께 읽는다 — 한 번호씩
        묻는 문만 두면 폭이 넓은 노드에서 그 한 칸이 조회 수만큼 늘어나고,
        «전체» 조회가 저장소 크기를 다시 타게 된다.
        """

    def open_leaf_rows(self) -> Tuple[TreeStateRow, ...]:
        """열린 잎 전량 — TODO 지도가 기점·갈래로 좁히기 **전**의 모집단."""

    def each(self) -> Tuple[TreeStateRow, ...]:
        """행 전량(번호순) — 일의 계산이 트리 전체를 재료로 읽는다."""

    def is_fallback(self) -> bool:
        """표가 아니라 그 자리의 훑기로 답하고 있는가(경계의 진술이 싣는다)."""
