"""컨셉 이동의 문 — 컨셉을 뿌리로 하는 subtree의 자리 바꿈 판정 (설계와 그 보완).

컨셉의 부모는 «그 컨셉이 어느 상위 방향의 일부인가»라는 **배치**다.
그 아래 구조·동작·구현·통합·반성의 사슬이 무엇을 구체화했는가는 자리를 바꿔도
달라지지 않으므로, 안쪽의 매듭은 이 문의 거절 사유가 아니다 — 여기에는
:mod:`~lncontext.body.relocation_validation` 의 «서브트리 매듭 0» 검사가 **없다**.
컨셉 아래 층의 이동은 뜻이 달라 그 모듈의 규칙(매듭이 있으면 거절)이 그대로다.

지키는 것(설계의 보완):

- 대상은 실재하고 현행이며 물러나지 않은 **컨셉**이다.
- 읽고 왔는가 — 옮길 컨셉 하나의 현행 본문만 대조한다(CAS).
- 새 부모는 **컨셉이거나 세대**다. 세대를 넘는 이동도, 세대 자신 아래로 다시
  맨 위로 빼는 이동도 받는다 — 세대도 컨셉의 배치다.
- 새 부모가 대상 자신이나 그 후손이 아니다(순환).
- 이미 그 자리면 거절한다 — 컨셉 이동은 «자리 = (부모, 층)» 중 부모 하나만
  옮기므로, 부모가 같으면 이 요청이 할 일이 없다.

«컨셉»과 «세대»가 어느 태그인지는 이름이 아니라 전이 표의 계산이 답한다
(:meth:`~lncontext.body.process_definition.ProcessDefinition.concept_tags` ·
:meth:`~lncontext.body.process_definition.ProcessDefinition.generation_tags`).
새 부모 아래에 그 컨셉이 설 수 있는지는 전이 표 조회 하나가 다시 확인한다 —
컨셉 아래 컨셉을 허용하지 않는 주입 표에서는 그 조회가 거절한다.

거절은 전부 기존 코드와 값으로 선다(새 사유 태그 없음).
"""

from __future__ import annotations

import logging
from typing import List, Optional, Tuple

from lncontext.body.item_store import ItemStore
from lncontext.body.process_definition import ProcessDefinition
from lncontext.body.projection import Projection
from lncontext.body.refusal import Refusal
from lncontext.body.write_checks import WriteChecks, fix_argument
from lncontext.interface_text import (
    EXPECTED_OUTSIDE_SUBTREE,
    NODE_STATE_SUPERSEDED,
)

logger = logging.getLogger(__name__)

# 인자 이름 — 거절이 가리키는 «고칠 자리»(설계의 보완).
CONCEPT_ARGUMENT = "concept_no"
BODY_ARGUMENT = "expected_body_text"
NEW_PARENT_ARGUMENT = "new_parent_no"


class ConceptMoveValidation:
    """컨셉 이동 검증 — 판정만 한다."""

    def __init__(
        self,
        checks: WriteChecks,
        process_definition: ProcessDefinition,
        projection: Projection,
        item_store: ItemStore,
    ) -> None:
        self._checks = checks
        self._process = process_definition
        self._projection = projection
        self._items = item_store

    def validate_concept_move(
        self, concept_no: int, current_body: str, new_parent_ref: int
    ) -> Tuple[Refusal, ...]:
        """대상 쪽과 새 부모 쪽을 함께 모아 한 번에 돌려준다(전수 수집)."""
        absence = self._checks.absence_refusal(concept_no, CONCEPT_ARGUMENT)
        if absence is not None:
            return (absence,)
        head = self._items.head(concept_no)
        assert head is not None  # 부재 검사가 이미 걸러 냈다.
        refusals: List[Refusal] = []
        refusals.extend(self._target_refusals(concept_no))
        cas = self._checks.cas_refusal(
            concept_no, current_body, head.ordinal, BODY_ARGUMENT
        )
        if cas is not None:
            refusals.append(cas)
        refusals.extend(self._parent_refusals(concept_no, new_parent_ref))
        if not refusals:
            # 자식 상한 — 옮기는 concept 자신은 셈에서 뺀다.
            concept_tag = self._projection.stage_tag_of(concept_no)
            if concept_tag is not None:
                cap = self._checks.child_cap_refusal(
                    new_parent_ref, concept_tag, NEW_PARENT_ARGUMENT, moving_no=concept_no
                )
                if cap is not None:
                    refusals.append(cap)
        logger.debug(
            "concept move check — node %d -> %d · violations %s",
            concept_no,
            new_parent_ref,
            [one.code for one in refusals],
        )
        return tuple(refusals)

    def _target_refusals(self, concept_no: int) -> Tuple[Refusal, ...]:
        """대상이 물러나지 않은 컨셉인가 — 물러남은 지금 그 자리에 선 번호를 싣는다."""
        refusals: List[Refusal] = []
        successor = self._projection.successor_of(concept_no)
        if successor is not None:
            refusals.append(
                fix_argument(
                    "node_superseded",
                    CONCEPT_ARGUMENT,
                    node_no=concept_no,
                    node_state=NODE_STATE_SUPERSEDED,
                    expected=successor,
                )
            )
        tag = self._projection.stage_tag_of(concept_no)
        concept_tags = self._process.concept_tags()
        if tag not in concept_tags:
            refusals.append(
                fix_argument(
                    "concept_not_a_concept",
                    CONCEPT_ARGUMENT,
                    node_no=concept_no,
                    expected=list(concept_tags),
                    actual=tag,
                )
            )
        return tuple(refusals)

    def _parent_refusals(
        self, concept_no: int, new_parent_ref: int
    ) -> Tuple[Refusal, ...]:
        """새 부모 쪽 — 순환 · 실재·현행 · 컨셉이거나 세대 · 전이 표 · 제자리."""
        if concept_no == new_parent_ref or new_parent_ref in (
            self._projection.descendants(concept_no)
        ):
            # 자기도 제 subtree 안이다 — 고치는 법이 «subtree 밖에서 고르라» 하나다.
            return (
                fix_argument(
                    "move_target_inside_subtree",
                    NEW_PARENT_ARGUMENT,
                    node_no=concept_no,
                    expected=EXPECTED_OUTSIDE_SUBTREE,
                    actual=new_parent_ref,
                ),
            )
        absence = self._checks.parent_absence_refusal(
            new_parent_ref, NEW_PARENT_ARGUMENT
        )
        if absence is not None:
            return (absence,)
        refusals: List[Refusal] = []
        parent_tag = self._projection.stage_tag_of(new_parent_ref)
        placements = self._placement_tags()
        if parent_tag not in placements:
            refusals.append(
                fix_argument(
                    "new_parent_not_concept_or_generation",
                    NEW_PARENT_ARGUMENT,
                    expected=list(placements),
                    actual=parent_tag,
                    parent_no=new_parent_ref,
                    parent_stage_tag=parent_tag,
                )
            )
        else:
            transition = self._transition_refusal(concept_no, new_parent_ref)
            if transition is not None:
                refusals.append(transition)
        current_parent = self._projection.current_parent_of(concept_no)
        if current_parent == new_parent_ref:
            # 이미 그 자리 — 값은 «지금 매달린 부모»를 싣는다.
            refusals.append(
                fix_argument(
                    "concept_already_under_parent",
                    NEW_PARENT_ARGUMENT,
                    node_no=concept_no,
                    expected=f"a concept or generation other than {current_parent}",
                    actual=new_parent_ref,
                    parent_no=current_parent,
                )
            )
        return tuple(refusals)

    def _transition_refusal(
        self, concept_no: int, new_parent_ref: int
    ) -> Optional[Refusal]:
        """그 부모 아래 이 컨셉의 층이 서는가 — 전이 표 조회 하나(주입 표 대비)."""
        tag = self._projection.stage_tag_of(concept_no)
        if tag is None or tag not in self._process.concept_tags():
            return None  # 대상 쪽 검사가 이미 말했다(중복 거절 금지).
        return self._checks.transition_refusal(
            new_parent_ref, tag, NEW_PARENT_ARGUMENT
        )

    def _placement_tags(self) -> Tuple[str, ...]:
        """컨셉이 매달릴 수 있는 층 — 세대와 컨셉(사슬 순서)."""
        allowed = set(self._process.generation_tags()) | set(
            self._process.concept_tags()
        )
        return tuple(
            tag for tag in self._process.chain_order() if tag in allowed
        )
