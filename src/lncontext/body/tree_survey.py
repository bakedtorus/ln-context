"""TreeSurvey — 후위 1패스 계산 **한 번의 결과**.

수정의 역행 재료와 파생 상태 표의 전량 재구축이 **같은 계산**을
쓴다 — 결과를 값객체로 접어 두면 «지도의 닫힘»과 «쓰기의 수정 허용»이 같은 한
벌에서 나온다는 §0의 요구가 배선이 아니라 구조로 참이 된다.

담는 것: 순회 순서의 노드 상태들 + 기점 + 부모 색인. 순서는 **BFS**라 부모가
언제나 자식보다 앞이고, 그래서 뒤에서부터 훑으면 후위가 된다(계산은
:class:`~lncontext.body.projection.Projection` 안에서 그렇게 돈다).

★**캐시가 아니다.** 이 객체는 한 번의 계산을 나르는 봉투일 뿐이라 두 번 쓰면
그만큼 낡는다. 낡지 않는 자리는 따로 있다 — 파생 상태 표(:class:`~lncontext.body.
tree_state_table.TreeStateTable`)가 사건과 같은 트랜잭션에서
갱신되고, 이 봉투는 그 표를 **세우는** 계산과 표를 못 고치는 자리의 **대체**
계산에서만 선다.
"""

from __future__ import annotations

from typing import Dict, List, Optional, Sequence, Tuple

from lncontext.body.tree_node_state import TreeNodeState


class TreeSurvey:
    """한 기점 아래 서브트리의 상태 전량 — 조회는 이 봉투에 묻는다."""

    def __init__(self, origin: int, states: Sequence[TreeNodeState]) -> None:
        self._origin = origin
        self._states: Tuple[TreeNodeState, ...] = tuple(states)
        self._by_number: Dict[int, TreeNodeState] = {
            state.item_no: state for state in self._states
        }
        if len(self._by_number) != len(self._states):
            raise ValueError(
                "the same number appears twice in the walk "
                f"(root {origin}): the visited set is leaking"
            )

    # ------------------------------------------------------------------ 조회

    def origin(self) -> int:
        """계산의 기점 — 서브트리의 꼭대기(루트일 수도, 중간 노드일 수도)."""
        return self._origin

    def each(self) -> Tuple[TreeNodeState, ...]:
        """훑은 노드 전량 — **BFS 순서**(부모가 자식보다 앞)."""
        return self._states

    def of(self, item_no: int) -> Optional[TreeNodeState]:
        """그 번호의 상태 — 훑은 범위 밖이면 ``None``(잘렸을 수도 있다)."""
        return self._by_number.get(item_no)

    def count(self) -> int:
        """훑은 노드 수 — 경계의 진술이 «어디까지 봤나»로 싣는 계수."""
        return len(self._states)

    def todo_rows(self) -> Tuple[TreeNodeState, ...]:
        """TODO 지도의 행 — 열린 잎 + 미상뿐(첫 항).

        그루핑으로 열린 조상은 행이 아니다 — 조상을 행으로 세면 사슬 하나가
        층마다 한 줄씩 뜬다(압박의 단위는 열린 사슬이지 열린 노드가 아니다).
        """
        return tuple(state for state in self._states if state.is_todo())

    def truncated(self) -> Tuple[TreeNodeState, ...]:
        """가지를 못 본 노드들 — 잘림은 숨기지 않는다."""
        return tuple(state for state in self._states if state.was_truncated())

    def was_truncated(self) -> bool:
        """어디서든 잘렸는가."""
        return any(state.was_truncated() for state in self._states)

    def anomalies(self) -> Tuple[Tuple[int, str], ...]:
        """관측된 구조 위배 전량 (번호·표식) — 읽기의 이상 표식(마지막)."""
        found: List[Tuple[int, str]] = []
        for state in self._states:
            for anomaly in state.anomalies:
                found.append((state.item_no, anomaly))
        return tuple(found)

    def ancestor_path(self, item_no: int) -> Tuple[int, ...]:
        """기점 쪽에서 내려오는 조상 번호들(자기 제외) — TODO 문맥의 재료.

        순회 안의 현재-부모 링크만 따라간다(간선 조회를 다시 하지 않는다 —
        같은 계산에서 이미 본 것이다). 기점 위로는 올라가지 않으므로 «조상
        경로»는 언제나 이 계산의 범위 안이다.
        """
        chain: List[int] = []
        seen = {item_no}
        cursor = self._by_number.get(item_no)
        while cursor is not None and cursor.current_parent is not None:
            parent = cursor.current_parent
            if parent in seen:  # 순환 — 표식은 계산이 이미 남겼다.
                break
            seen.add(parent)
            upper = self._by_number.get(parent)
            if upper is None:
                break
            chain.append(parent)
            cursor = upper
        chain.reverse()
        return tuple(chain)
