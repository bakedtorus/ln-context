"""ConceptMoveOp — 컨셉을 뿌리로 하는 subtree를 다른 컨셉이나 세대 아래로 옮긴다 (설계와 그 보완).

컨셉의 자리 바꿈은 배치의 변경이다 — 안쪽 매듭이 이동을 막지 않고,
subtree 전체가 함께 간다. 판정은 :mod:`~lncontext.body.concept_move_validation`
이 진다.

성공의 저장은 subtree 이동 문과 같은 꼴이다:

- 현재 부모 갱신 + 사유를 실은 이행 사건 하나(``cause=재배치``). 간선을 새로
  눕히지 않는다 — 간선은 등록 순간에만 눕고 자리 바꿈은 이행 사건이다.
- 판을 만들지 않고 색인도 건드리지 않는다 — 내용이 그대로다.
- **파생 상태 표는 옛 부모와 새 부모의 조상 사슬을 같은 트랜잭션에서 되세운다**
  (설계의 접기 규칙 그대로). 옮겨 온 닫힌 가지의 증거 번호가 새 부모의
  번호보다 작으면 접기의 «증거 최댓값 > 제 번호» 조건이 서지 않아, 오래된 닫힘이
  새 상위 컨셉을 거짓으로 닫지 않는다. 세대를 넘는 이동이면 두
  사슬이 각자의 세대까지 올라가 두 세대의 행이 함께 다시 선다(설계의 보완).
"""

from __future__ import annotations

import logging
from typing import Optional

from lncontext.body.body_context import BodyContext
from lncontext.body.relocate_outcome import RelocateOutcome
from lncontext.body.request_form import FormRequest
from lncontext.body.write_rejection import WriteRejection
from lncontext.interface_text import TOOL_MOVE_CONCEPT_SUBTREE
from lncontext.store.durable_context import DurableContext

logger = logging.getLogger(__name__)

SURFACE = TOOL_MOVE_CONCEPT_SUBTREE


class ConceptMoveOp:
    """검증 → 현재 부모 갱신 + 이행 사건 하나 + 두 조상 사슬, 한 트랜잭션."""

    def __init__(
        self,
        concept_no: int,
        current_body: str,
        new_parent_ref: int,
        reason: str,
        now: float,
        actor: Optional[str] = None,
        *, receipt: FormRequest | None = None,
    ) -> None:
        """*current_body* = 옮길 컨셉의 **읽은 그대로의 현행 본문**(설계의 보완).

        빈 사유는 표면이 먼저 거절한다. 여기 닿은 빈 값은 사용자 입력이 아니라
        배선 사고라 거절이 아니라 raise다(:class:`~lncontext.body.relocate_op.
        RelocateOp` 와 같은 결).
        """
        if not reason.strip():
            raise ValueError(
                f"the concept move of node {concept_no} carries no reason: "
                "a reason is required. Pass a non-empty reason at the call "
                "site."
            )
        self._concept_no = concept_no
        self._current_body = current_body
        self._new_parent_ref = new_parent_ref
        self._reason = reason
        self._now = now
        self._receipt = receipt
        self._actor = actor

    def is_mutation(self) -> bool:
        return True

    def apply(self, ctx: DurableContext) -> RelocateOutcome:
        body_ctx = BodyContext.of(ctx)
        form = body_ctx.request_form(self._receipt, SURFACE)
        try:
            faults = body_ctx.validator().validate_concept_move(
                self._concept_no, self._current_body, self._new_parent_ref
            )
            if faults:
                raise WriteRejection(SURFACE, faults)
            moved = len(body_ctx.projection().descendants(self._concept_no))
            old_parent = body_ctx.edges().relocate(
                self._concept_no,
                self._new_parent_ref,
                self._reason,
                self._now,
            )
            # 영향 노드는 옛 부모와 새 부모다 — 옮긴 컨셉 자신의
            # subtree는 안 바뀌어 그 행이 그대로다.
            body_ctx.tree_state().refresh_chains(
                [old_parent, self._new_parent_ref]
            )
            form.commit(node_nos=(self._concept_no,))
            logger.debug(
                "concept move — node %d: %d -> %d (descendants moved along "
                "%d · reason %r · revision 0 · index unchanged)",
                self._concept_no,
                old_parent,
                self._new_parent_ref,
                moved,
                self._reason,
                extra={"actor": self._actor},
            )
            return RelocateOutcome(
                item_no=self._concept_no,
                old_parent=old_parent,
                new_parent=self._new_parent_ref,
                moved_subtree=moved,
            )
        except WriteRejection as error:
            form.refuse(error)
            raise
        except BaseException:
            body_ctx.rollback()
            raise
