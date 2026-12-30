"""재배치의 문 — «자리 = (부모, 층 태그)»를 옮기는 자리의 판정.

지키는 것 넷: 읽고 왔는가(CAS) · 서브트리에 매듭이 하나도 없는가(닫힌 것은 그
자리에 둔다) · 새 자리가 전이 표에 서는가 · 순환이 아닌가. 태그를 함께 바꾸는
요청에는 둘이 더 붙는다(층 어휘 · 지금 자식 0).

★**«아무것도 안 바뀐다»는 거절이 아니다**: 부모도 태그도 그대로인
요청은 아무것도 안 쓰고 성공한다 — 빈 이행 사건을 «안 쓰는 것»이 답이고, 그
사실은 응답의 두 플래그가 말한다. 그래서 이 모듈에 제자리 검사가 없다.
"""

from __future__ import annotations

import logging
from typing import List, Optional, Tuple

from lncontext.body.edge_store import EdgeStore
from lncontext.body.item_store import ItemStore
from lncontext.body.process_definition import ProcessDefinition
from lncontext.body.projection import Projection
from lncontext.body.refusal import Refusal
from lncontext.body.stage_id import StageId
from lncontext.body.write_checks import WriteChecks, fix_argument
from lncontext.interface_text import (
    ACTION_MOVE,
    CLOSE_BASIS_FOLLOWUP,
    CLOSE_BASIS_VERDICT,
    EXPECTED_OUTSIDE_SUBTREE,
    REASON_SUBTREE_HAS_VERDICT,
    TOOL_CREATE_DRAFT,
)

logger = logging.getLogger(__name__)

# 인자 이름 — 거절이 가리키는 «고칠 자리».
NODE_ARGUMENT = "node_no"
BODY_ARGUMENT = "expected_body_text"
NEW_PARENT_ARGUMENT = "new_parent_no"
NEW_STAGE_TAG_ARGUMENT = "new_stage_name"


class RelocationValidation:
    """재배치 검증 — 판정만 한다."""

    def __init__(
        self,
        checks: WriteChecks,
        process_definition: ProcessDefinition,
        projection: Projection,
        item_store: ItemStore,
        edge_store: EdgeStore,
    ) -> None:
        self._checks = checks
        self._process = process_definition
        self._projection = projection
        self._items = item_store
        self._edges = edge_store

    def validate_relocation(
        self,
        item_no: int,
        current_body: str,
        new_parent_ref: int,
        new_stage_tag: Optional[str] = None,
    ) -> Tuple[Refusal, ...]:
        """재배치 검증 — CAS · 서브트리 매듭 0 · 전이 표 · 비순환.

        *new_stage_tag* 가 오면 재배치가 바꾸는 것이 «부모»가 아니라 **«자리 =
        (부모, 층 태그)»**다. 그때만 도는 검사 둘이 아래 :meth:`_retag_refusals`
        에 서고, **전이 표가 새 태그로 판정된다** — 그러지 않으면 제자리를 찾아
        주려는 이사가 *옛 태그*로 막혀 영원히 제자리를 못 찾는다.

        **서브트리까지 보는 이유**: 재배치가 성립하는 근거는 «열린 것에는 아직
        흔들릴 역사가 없다»인데, 자기만 열려 있고 아래에 닫힌 가지가 있으면 그
        손자의 조상 사슬이 따라 바뀌어 근거가 자기 조건을 못 지킨다. 자기 자신도
        서브트리에 포함되므로 **매듭 자체는 이 문을 통과할 수 없다**.
        """
        refusals: List[Refusal] = []
        absence = self._checks.absence_refusal(item_no, NODE_ARGUMENT)
        if absence is not None:
            return (absence,)
        head = self._items.head(item_no)
        assert head is not None  # 부재 검사가 이미 걸러 냈다.
        cas = self._checks.cas_refusal(
            item_no, current_body, head.ordinal, BODY_ARGUMENT
        )
        if cas is not None:
            refusals.append(cas)
        refusals.extend(self._subtree_knot_refusals(item_no))
        if new_stage_tag is not None:
            refusals.extend(self._retag_refusals(item_no, new_stage_tag, new_parent_ref))
        refusals.extend(
            self._relocation_target_refusals(
                item_no, new_parent_ref, new_stage_tag
            )
        )
        if not refusals:
            # 자식 상한 — 옮긴 뒤의 stage로 새 부모를 센다.
            moved_tag = new_stage_tag or self._projection.stage_tag_of(item_no)
            if moved_tag is not None:
                cap = self._checks.child_cap_refusal(
                    new_parent_ref, moved_tag, NEW_PARENT_ARGUMENT, moving_no=item_no
                )
                if cap is not None:
                    refusals.append(cap)
        logger.debug(
            "relocation check — node %d -> %d · new stage tag %r · "
            "violations %s",
            item_no,
            new_parent_ref,
            new_stage_tag,
            [one.code for one in refusals],
        )
        return tuple(refusals)

    def _retag_refusals(
        self, item_no: int, new_stage_tag: str, new_parent_ref: int
    ) -> Tuple[Refusal, ...]:
        """태그 변경이 요청됐을 때만 도는 둘 — 층 어휘 · **자식 0**.

        ★**자식 0의 근거**: 태그가 바뀌면 자식들과의 전이 정합이 깨진다. 자식이
        없으면 그 문제가 **아예 생기지 않으므로**, 규칙은 자식들을 하나씩 다시
        검사하는 것이 아니라 «잎일 때만»이면 족하다. 그래서 응대도 «먼저 그
        자식들을 옮기고 오라»다.
        """
        refusals: List[Refusal] = []
        vocabulary = self._checks.stage_tag_refusal(
            NEW_STAGE_TAG_ARGUMENT, new_stage_tag
        )
        if vocabulary is not None:
            refusals.append(vocabulary)
        elif self._process.closes_decisions(new_stage_tag) and self._projection.stage_tag_of(item_no) != new_stage_tag:
            refusals.append(Refusal(case="closing_is_written", values={
                "tool": TOOL_CREATE_DRAFT,
                "arguments": {"stage_name": StageId(new_stage_tag), "parent_no": new_parent_ref},
                "detail": f"node {item_no}",
            }))
        children = tuple(
            child
            for child in self._edges.children_current(item_no)
            if self._items.current(child) is not None
        )
        if children:
            refusals.append(
                Refusal(
                    case="node_has_children",
                    values={
                        "node_no": item_no,
                        "node_nos": list(children),
                        "action_tag": ACTION_MOVE,
                    },
                )
            )
        return tuple(refusals)

    def _subtree_knot_refusals(self, item_no: int) -> Tuple[Refusal, ...]:
        """서브트리(자기 포함)에 **자기 자신으로 닫힌** 노드가 하나라도 있으면 거절.

        닫힌 가지는 그 자리에 둔다 — 부르는 쪽이 이 요청을 고쳐서 될 일이
        아니라(구조의 조건이다) 응대가 «이 요청으로는 못 한다»다.

        ★**결론이 이어받힌 reflection도 닫힌 것이다**(지도의 닫힘과
        쓰기의 닫힘은 한 술어다). 다만 verdict 노드가 아니므로 값의 칸이 갈린다
        (``verdict_node_nos`` ⊥ ``followup_closed_nos``) — 한 칸에 섞으면 그 칸이
        «verdict가 있다»를 거짓으로 말한다.
        """
        subtree = (item_no,) + self._projection.descendants(item_no)
        bases = {no: self._projection.close_basis_of(no) for no in subtree}
        knots = tuple(
            no for no in subtree if bases[no] == CLOSE_BASIS_VERDICT
        )
        taken_over = tuple(
            no for no in subtree if bases[no] == CLOSE_BASIS_FOLLOWUP
        )
        if not knots and not taken_over:
            return ()
        values = {
            "reason_tag": REASON_SUBTREE_HAS_VERDICT,
            "node_no": item_no,
        }
        if knots:
            values["verdict_node_nos"] = list(knots)
        if taken_over:
            values["followup_closed_nos"] = list(taken_over)
        return (Refusal(case="subtree_has_verdict", values=values),)

    def _relocation_target_refusals(
        self,
        item_no: int,
        new_parent_ref: int,
        new_stage_tag: Optional[str] = None,
    ) -> Tuple[Refusal, ...]:
        """새 부모 쪽 셋 — 자기 아님·후손 아님 · 실재·현행 · 전이 표.

        전이 표는 **«새 부모 태그 → 이 항목이 갖게 될 태그»**로 판정한다 — 태그를
        함께 바꾸는 요청에서 옛 태그로 물으면, 제자리를 찾아 주려는 이사가 바로 그
        «제자리가 아니었다»는 사실 때문에 막힌다.
        """
        refusals: List[Refusal] = []
        if item_no == new_parent_ref or new_parent_ref in (
            self._projection.descendants(item_no)
        ):
            # 두 조건이 한 답이다 — 자기도 제 서브트리 안이고, 고치는 법도
            # «서브트리 밖에서 고르라» 하나다.
            return (
                fix_argument(
                    "move_target_inside_subtree",
                    NEW_PARENT_ARGUMENT,
                    node_no=item_no,
                    expected=EXPECTED_OUTSIDE_SUBTREE,
                    actual=new_parent_ref,
                ),
            )
        absence = self._checks.parent_absence_refusal(
            new_parent_ref, NEW_PARENT_ARGUMENT
        )
        if absence is not None:
            refusals.append(absence)
            return tuple(refusals)
        stage_tag = (
            new_stage_tag
            if new_stage_tag is not None
            else self._projection.stage_tag_of(item_no)
        )
        if stage_tag is not None:
            transition = self._checks.transition_refusal(
                new_parent_ref,
                stage_tag,
                (
                    NEW_STAGE_TAG_ARGUMENT
                    if new_stage_tag is not None
                    else NEW_PARENT_ARGUMENT
                ),
            )
            if transition is not None:
                refusals.append(transition)
        return tuple(refusals)
