"""TreeNodeState — 한 노드의 계산된 상태 한 줄.

§10.1의 응답 행이 요구하는 것 중 **계산으로만 나오는 것들**이 여기 산다(요지·층
태그는 칸을 읽으면 나오므로 조회 표면의 몫이다 — 계산이 저장 사실을 다시 나르면
같은 값이 두 자리에 살게 된다).

- ``state`` — 4값(:mod:`~lncontext.body.tree_status`).
- ``is_open_leaf`` — **재개 지점 ⊥ 그루핑 열림**을 가르는 불리언(잠정).
  «전선» 하나로는 사슬 하나가 층마다 한 줄씩 뜨는 것을 못 막는다.
- ``close_no`` — 닫힘의 증거 번호. 매듭 자신이면 자기 번호, 물려받았으면
  ``max{closeNo(자식)}``(잠정 — min은 물려받은 가지 하나가 이후 모든
  반성을 무효화해 배제 기울음).
- ``close_basis`` — 닫힘의 근거 종류(verdict ⊥ followup ⊥ children).
  닫혔을 때만 선다. 자기 verdict와 후속 인수는 둘 다 자기 번호를 증거로 갖지만
  뜻이 다르므로 증거 번호 하나로 접지 않는다.
- ``successor_no`` — 물러남일 때의 후계(«후계는 형제 줄»).
- ``has_migrated`` — (생성·현재) 부모 쌍의 불일치 그 자체가 표식이다.
- ``child_knot_count`` — «자식 매듭 2 이상인 부모»의 재검토 재료(등록
  거절도 저장 표식도 두지 않고 **계산의 부산물**로만 조회 가능하게 한다).
- ``truncated_by``·``dropped_children`` — 못 본 자리를 숨기지 않는다.
- ``anomalies`` — 읽기가 만난 구조 위배(마지막).

★불변(frozen)인 이유: 이 값들은 언제든 다시 계산되는 파생물이라 들고 다니다 고쳐
쓰면 «어느 시점의 계산인가»가 흐려진다. 저장된 행(:class:`~lncontext.body.
tree_state_row.TreeStateRow`)이 그 파생물의 일부를 나르지만, 그쪽도 사건에서 언제든
다시 서는 표의 한 줄이지 진실이 아니다 — 이 값객체는 그 행에 **열거가 안 구조**
(깊이·부모 쌍·잘림)를 얹은 한 판의 결과다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional, Tuple

from lncontext.body.tree_status import OPEN, RESOLVED, TREE_STATES, UNKNOWN
from lncontext.interface_text import CLOSE_BASIS_TOKENS


@dataclass(frozen=True)
class TreeNodeState:
    """한 노드의 계산 결과 — 저장 사실이 아니라 파생물."""

    item_no: int
    depth: int
    current_parent: Optional[int]
    born_parent: Optional[int]
    state: str
    is_open_leaf: bool
    close_no: Optional[int] = None
    close_basis: Optional[str] = None
    successor_no: Optional[int] = None
    has_migrated: bool = False
    child_knot_count: int = 0
    truncated_by: Optional[str] = None
    dropped_children: int = 0
    anomalies: Tuple[str, ...] = field(default_factory=tuple)

    def __post_init__(self) -> None:
        if self.state not in TREE_STATES:
            raise ValueError(
                f"tree state outside the vocabulary: {self.state!r} "
                f"— allowed: {TREE_STATES}"
            )
        if self.is_open_leaf and self.state != OPEN:
            raise ValueError(
                "is_open_leaf can only stand on an open node: node "
                f"{self.item_no} is {self.state!r}"
            )
        check_close_basis(self.item_no, self.state, self.close_basis)

    def is_open(self) -> bool:
        """열려 있는가 — 그루핑 열림과 재개 지점을 **둘 다** 담는 값."""
        return self.state == OPEN

    def is_unknown(self) -> bool:
        """못 본 가지 때문에 닫힘을 확정 못 했는가 — 접지 않는다."""
        return self.state == UNKNOWN

    def is_todo(self) -> bool:
        """TODO 지도의 행이 되는가 — **열린 잎 + 미상뿐**(첫 항)."""
        return self.is_open_leaf or self.is_unknown()

    def was_truncated(self) -> bool:
        """이 노드에서 가지를 못 봤는가(자식을 못 본 것 ≠ 없는 것)."""
        return self.truncated_by is not None


def check_close_basis(
    item_no: int, state: str, close_basis: Optional[str]
) -> None:
    """닫힘의 근거는 닫힌 노드에만, 어휘 안의 값으로 선다 — 아니면 loud raise.

    상태 한 줄과 표의 한 행이 같은 규칙을 진다. 닫혔는데 근거가 비면
    «무엇으로 닫혔나»를 못 말하고, 열렸는데 근거가 차면 근거가 상태를 거스른다.
    """
    if close_basis is not None and close_basis not in CLOSE_BASIS_TOKENS:
        raise ValueError(
            f"close basis outside the vocabulary on node {item_no}: "
            f"{close_basis!r} — allowed: {CLOSE_BASIS_TOKENS}"
        )
    if (state == RESOLVED) != (close_basis is not None):
        raise ValueError(
            f"node {item_no} is {state!r} with close basis "
            f"{close_basis!r}: a resolved node carries exactly one basis "
            "and any other state carries none"
        )
