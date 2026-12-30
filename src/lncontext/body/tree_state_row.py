"""TreeStateRow — 파생 상태 표의 **한 행**.

항목마다 한 행이고 칸은 상태 낱말·닫힘의 증거 매듭 번호·열린 잎 여부·자식 매듭
수·살아 있는 후계 번호·**닫힘의 근거**(verdict ⊥ followup ⊥ children
)다. 삭제된 항목은 행을 갖지 않는다.

★**이 행은 저장 형태의 일부이지만 진실이 아니다**: 진실은 판
열·파생 간선·병립 간선·이행 사건 넷이고, 이 행은 그 넷에서 언제든 전량 재계산
되는 파생물이다. 그래서 이 값객체는 «무엇이 일어났나»를 하나도 안 싣는다 — 사건을
여기 적으면 표가 원장 행세를 하게 되고, 그 순간 재계산이 파괴적 연산이 된다.

★**미상이 앉지 않는다**: 표를 세우는 계산은 언제나 전량을 보고 돌아 «못 본 가지»가
없다(설계 «잘림 술어는 이 계산에 없다»). 그래서 어휘를 셋으로 좁히고,
넷째 값이 오면 loud raise 한다 — 조용히 받으면 예산·깊이가 상태를 오염시키던 옛
경로가 표 안에서 되살아난다.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Tuple

from lncontext.body.derivation_pair import DerivationPair
from lncontext.body.tree_node_state import TreeNodeState, check_close_basis
from lncontext.body.tree_status import OPEN, STORED_TREE_STATES
from lncontext.interface_text import CLOSE_BASIS_VERDICT


@dataclass(frozen=True)
class TreeStateRow:
    """한 항목의 계산된 상태 한 줄 — 저장돼 있으나 언제든 다시 세워진다."""

    item_no: int
    state: str
    close_no: Optional[int] = None
    is_open_leaf: bool = False
    child_knot_count: int = 0
    successor_no: Optional[int] = None
    close_basis: Optional[str] = None

    def __post_init__(self) -> None:
        if self.state not in STORED_TREE_STATES:
            raise ValueError(
                "this state cannot sit in the derived state table: "
                f"{self.state!r} — allowed: {STORED_TREE_STATES} "
                "(the table computation has no truncation)"
            )
        if self.is_open_leaf and self.state != OPEN:
            raise ValueError(
                "is_open_leaf can only stand on an open node: node "
                f"{self.item_no} is {self.state!r}"
            )
        check_close_basis(self.item_no, self.state, self.close_basis)

    def is_knot(self) -> bool:
        """자기 번호가 곧 닫힘 증거인가 — **매듭의 표 위 얼굴**.

        닫힘의 근거가 verdict인 행이 매듭이다. 결론이 이어받힌 reflection도 자기
        번호를 증거로 갖지만 매듭이 아니므로 증거 번호의 비교로는
        못 가른다 — 근거 칸이 그 자리를 진다. 자식 매듭 수를 세는 자리가 이 값을
        쓴다.
        """
        return self.close_basis == CLOSE_BASIS_VERDICT

    def node_state(
        self,
        depth: int,
        pair: Optional[DerivationPair],
        truncated_by: Optional[str] = None,
        dropped_children: int = 0,
        anomalies: Tuple[str, ...] = (),
    ) -> TreeNodeState:
        """표의 행 + 열거가 안 구조 = 조회 표면이 받는 한 줄.

        깊이와 (생성·현재) 부모 쌍은 표에 없다 — 깊이는 **기점의 함수**라 저장
        하면 기점마다 다른 값이 한 칸을 다투고, 부모 쌍은 파생 간선이 이미 든
        사실이라 옮겨 적으면 같은 값이 두 자리에 살게 된다. 그래서 열거하는
        쪽이 그 둘을 들고 와 여기서 한 줄로 합친다.
        """
        return TreeNodeState(
            item_no=self.item_no,
            depth=depth,
            current_parent=None if pair is None else pair.current_parent,
            born_parent=None if pair is None else pair.born_parent,
            state=self.state,
            is_open_leaf=self.is_open_leaf,
            close_no=self.close_no,
            close_basis=self.close_basis,
            successor_no=self.successor_no,
            has_migrated=pair is not None and pair.has_migrated(),
            child_knot_count=self.child_knot_count,
            truncated_by=truncated_by,
            dropped_children=dropped_children,
            anomalies=anomalies,
        )
