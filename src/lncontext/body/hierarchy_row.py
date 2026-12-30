"""HierarchyRow — 계층구조 조회의 응답 행 하나 (항).

정본이 든 행의 칸 그대로다: {번호·요지·층 태그·상태·**열린잎**·현재 부모·깊이·
이행 표식·후계 번호(물러남 시)·자식 매듭 수}. 둘로 나뉘어 오던 것이 여기서
합쳐진다 — 계산(:class:`~lncontext.body.tree_node_state.TreeNodeState`) ⊥ 칸을
읽어 나오는 저장 사실(요지·층 태그). 층 태그가 «계산»이 아니라 «칸을 읽는다»는
것이 5항의 규율이고, 여기서도 같다.

★**«전선» 한 값이 두 가지를 담는다**(잠정): 자기 열림과 그루핑 열림이 같은
``열림``이고, **열린잎**이 재개 지점을 가른다. 지도를 그리는 쪽이 이 둘을 섞으면
사슬 하나가 층마다 한 줄씩 뜬다.

★**닫힘의 근거와 후속 번호도 행이 나른다**: verdict로 닫힌
것과 결론이 후속으로 이어져 닫힌 것은 같은 «닫힘»이 아니다. 후자의 행은 이어받은
후속의 번호를 함께 실어 «열린 일이 지금 어디 있나»로 곧장 가게 한다.

★**잘림·이상은 행이 나른다**: 행만 보고 그리는 표면이 «여기서 못 봤다»를 못 보면
그 지도는 조용히 거짓말을 한다.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Tuple

from lncontext.body.tree_node_state import TreeNodeState


@dataclass(frozen=True)
class HierarchyRow:
    """계산 + 칸 = 한 줄. 구조는 ``depth``·``current_parent`` 가 나른다."""

    item_no: int
    gist: str
    stage_tag: str
    state: str
    is_open_leaf: bool
    current_parent: Optional[int]
    depth: int
    has_migrated: bool
    successor_no: Optional[int]
    child_knot_count: int
    truncated_by: Optional[str] = None
    anomalies: Tuple[str, ...] = ()
    close_basis: Optional[str] = None
    followup_nos: Tuple[int, ...] = ()

    @classmethod
    def of(
        cls,
        state: TreeNodeState,
        gist: str,
        stage_tag: str,
        followup_nos: Tuple[int, ...] = (),
    ) -> "HierarchyRow":
        """계산 결과에 저장 사실 둘(요지·태그)을 얹는다 — 조립은 이 한 자리.

        *followup_nos* 는 결론 인수로 닫힌 행에서만 차는 후속 번호들이다.
        """
        return cls(
            item_no=state.item_no,
            gist=gist,
            stage_tag=stage_tag,
            state=state.state,
            is_open_leaf=state.is_open_leaf,
            current_parent=state.current_parent,
            depth=state.depth,
            has_migrated=state.has_migrated,
            successor_no=state.successor_no,
            child_knot_count=state.child_knot_count,
            truncated_by=state.truncated_by,
            anomalies=state.anomalies,
            close_basis=state.close_basis,
            followup_nos=followup_nos,
        )

    def needs_review(self) -> bool:
        """자식 매듭이 둘 이상인가 — 매듭 해석이 갈린 자리(재검토 재료)."""
        return self.child_knot_count >= 2
