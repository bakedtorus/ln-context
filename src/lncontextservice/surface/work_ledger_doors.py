"""WorkLedgerDoors — 일의 판단 원장을 쓰는 문 넷.

``claim_parent_coverage`` · ``set_node_priority`` · ``defer_node_until`` ·
``cancel_node_deferral``. 넷 다 초안 없는 한 스텝이다 — 새 글이 아니라 이미 선 node에
판단 하나를 더할 뿐이라 «이미 있는 것과 겹치나»의 물음이 성립하지 않는다. 판정은 전부 큐
안의 op(:mod:`~lncontext.body.work_ledger_ops`)이 지고, 이 층은 형식층 검증·역할 경계·
응답 조립만 진다.

역할 경계: 덮임 신고는 그 node를 쓸 수 있는 호출자가 한다(쓰기
판정과 같은 꼴). 우선순위·먼저 할 것은 쓰기 집합에 설계 stage가 있는 호출자만 한다 —
구현자가 스스로 미루는 길이 되지 않게 하는 경계다. seam이 없으면 판정하지 않는다.

모듈 경계: 쓰기 표면이 이 객체를 세워 내주고, 카탈로그가 그 메서드를 문으로 단다. 이
모듈을 빼면 그 넷의 문만 함께 빠진다.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any, Callable, Dict, Mapping, Optional, Tuple

from lncontext.body.notice import Notice
from lncontext.body.work_ledger_ops import (
    ClaimCoverageOp,
    DeferralOp,
    LegacyCloseOp,
    SetPriorityOp,
    TakeoverMarkOp,
    WorkLedgerOutcome,
)
from lncontext.body.write_rejection import WriteRejection
from lncontext.interface_text import DEFERRAL_ADD, DEFERRAL_REMOVE, NOTICE_UNMET_DECISION_DEFERRED
from lncontextservice.surface.request_shape import RequestShape
from lncontextservice.surface.request_transport import current_request
from lncontextservice.surface.response_wire import surface_rejection_dict, write_rejection_dict
from lncontextservice.surface.session_writes import RoleSlot
from lncontextservice.surface.surface_rejection import SurfaceRejection
from lncontextservice.surface.surface_response import answered, refused
from lncontextservice.surface.write_shapes import (
    CANCEL_NODE_DEFERRAL,
    CANCEL_NODE_DEFERRAL_SHAPE,
    CLAIM_PARENT_COVERAGE,
    CLAIM_PARENT_COVERAGE_SHAPE,
    CLOSE_NODE_AS_LEGACY,
    CLOSE_NODE_AS_LEGACY_SHAPE,
    MARK_CITATION_AS_TAKEOVER,
    MARK_CITATION_AS_TAKEOVER_SHAPE,
    DEFER_NODE_UNTIL,
    DEFER_NODE_UNTIL_SHAPE,
    SET_NODE_PRIORITY,
    SET_NODE_PRIORITY_SHAPE,
)
from lncontextservice.surface.writer_submission import WriterSubmission

if TYPE_CHECKING:
    from lncontextservice.surface.write_surface import RoleSeam

logger = logging.getLogger(__name__)


class WorkLedgerDoors:
    """문 넷 — 각 문은 선언대로 받고 op으로만 눕힌다."""

    def __init__(
        self,
        submission: WriterSubmission,
        clock: Callable[[], float],
        notices: Callable[[], Tuple[Notice, ...]],
        role_seam: "Optional[RoleSeam]" = None,
        role_slot: Optional[RoleSlot] = None,
    ) -> None:
        self._submission = submission
        self._clock = clock
        self._notices = notices
        self._role_seam = role_seam
        self._role_slot = role_slot

    # ------------------------------------------------------------ 문

    def claim_parent_coverage(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        """이미 누운 node에 «제 부모를 덮었다» 신고를 단다 — 같은 신고가 마지막이면 무변경."""

        def run(request: Any, notices: Tuple[Notice, ...]) -> Dict[str, Any]:
            node_no = request.integer("node_no")
            notices = (*notices, *self._judge_node(CLAIM_PARENT_COVERAGE, node_no))
            outcome = self._run(
                CLAIM_PARENT_COVERAGE,
                ClaimCoverageOp(
                    CLAIM_PARENT_COVERAGE,
                    node_no,
                    request.text("covers_parent_tag"),
                    request.integers("remaining_sibling_nos"),
                    self._clock(),
                    receipt=current_request(),
                ),
            )
            return answered(
                CLAIM_PARENT_COVERAGE,
                {
                    "node_no": node_no,
                    "covered_no": outcome.covered_no,
                    "already_claimed_flag": not outcome.changed,
                },
                notices,
            )

        return self._door(CLAIM_PARENT_COVERAGE, CLAIM_PARENT_COVERAGE_SHAPE, payload, run)

    def set_node_priority(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        """우선순위 사건 하나 — node와 그 아래 값 없는 node가 이 값을 따른다."""

        def run(request: Any, notices: Tuple[Notice, ...]) -> Dict[str, Any]:
            node_no = request.integer("node_no")
            notices = (*notices, *self._judge_design(SET_NODE_PRIORITY, node_no))
            op = SetPriorityOp(
                SET_NODE_PRIORITY,
                node_no,
                request.text("priority_tag"),
                self._clock(),
                receipt=current_request(),
            )
            self._run(SET_NODE_PRIORITY, op)
            if op.deferred_unmet:
                # 결정이 빠지거나 어긋났다고 적힌 문제를 미뤘다 — 미루는 일은 사람이 정한다.
                notices = (*notices, Notice(
                    kind=NOTICE_UNMET_DECISION_DEFERRED,
                    values={"node_no": node_no, "decision_no": op.deferred_unmet_decision_no},
                ))
            return answered(
                SET_NODE_PRIORITY,
                {"node_no": node_no, "priority_tag": request.text("priority_tag")},
                notices,
            )

        return self._door(SET_NODE_PRIORITY, SET_NODE_PRIORITY_SHAPE, payload, run)

    def defer_node_until(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        """node를 first들이 끝난 뒤로 미룬다 — 순환이면 그 길을 실어 거절한다."""
        return self._deferral(DEFER_NODE_UNTIL, DEFER_NODE_UNTIL_SHAPE, DEFERRAL_ADD, payload)

    def cancel_node_deferral(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        """그 미룸을 푼다 — 걸려 있지 않으면 무변경 성공."""
        return self._deferral(
            CANCEL_NODE_DEFERRAL, CANCEL_NODE_DEFERRAL_SHAPE, DEFERRAL_REMOVE, payload
        )

    def close_node_as_legacy(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        """legacy 세대의 열린 작업 축 node 하나를 사유와 함께 닫는다."""

        def run(request: Any, notices: Tuple[Notice, ...]) -> Dict[str, Any]:
            node_no = request.integer("node_no")
            notices = (*notices, *self._judge_design(CLOSE_NODE_AS_LEGACY, node_no))
            outcome = self._run(
                CLOSE_NODE_AS_LEGACY,
                LegacyCloseOp(
                    CLOSE_NODE_AS_LEGACY, node_no, request.text("reason_text"),
                    self._clock(), receipt=current_request(),
                ),
            )
            return answered(
                CLOSE_NODE_AS_LEGACY,
                {
                    "node_no": node_no,
                    "close_basis": outcome.close_basis,
                    "already_disposed_flag": not outcome.changed,
                },
                notices,
            )

        return self._door(CLOSE_NODE_AS_LEGACY, CLOSE_NODE_AS_LEGACY_SHAPE, payload, run)

    def mark_citation_as_takeover(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        """이미 누운 인용에 이어받기를 단다 — node_no가 cited_no를 이어받는다."""

        def run(request: Any, notices: Tuple[Notice, ...]) -> Dict[str, Any]:
            node_no = request.integer("node_no")
            cited_no = request.integer("cited_no")
            notices = (*notices, *self._judge_design(MARK_CITATION_AS_TAKEOVER, node_no))
            outcome = self._run(
                MARK_CITATION_AS_TAKEOVER,
                TakeoverMarkOp(
                    MARK_CITATION_AS_TAKEOVER, node_no, cited_no, self._clock(),
                    receipt=current_request(),
                ),
            )
            return answered(
                MARK_CITATION_AS_TAKEOVER,
                _without_none({
                    "node_no": node_no,
                    "cited_no": cited_no,
                    # generation의 이어받기는 닫지 않으므로 근거가 없다 — 칸째 뺀다.
                    "close_basis": outcome.close_basis,
                    "already_disposed_flag": not outcome.changed,
                }),
                notices,
            )

        return self._door(
            MARK_CITATION_AS_TAKEOVER, MARK_CITATION_AS_TAKEOVER_SHAPE, payload, run
        )

    # ------------------------------------------------------------ 내부

    def _deferral(
        self, surface: str, shape: RequestShape, action: str, payload: Mapping[str, Any]
    ) -> Dict[str, Any]:
        def run(request: Any, notices: Tuple[Notice, ...]) -> Dict[str, Any]:
            node_no = request.integer("node_no")
            notices = (*notices, *self._judge_design(surface, node_no))
            outcome = self._run(
                surface,
                DeferralOp(
                    surface,
                    node_no,
                    request.integers("first_nos"),
                    action,
                    self._clock(),
                    receipt=current_request(),
                ),
            )
            return answered(
                surface,
                {
                    "node_no": node_no,
                    "changed_first_nos": list(outcome.first_nos),
                    "changed_flag": outcome.changed,
                },
                notices,
            )

        return self._door(surface, shape, payload, run)

    def _door(
        self,
        surface: str,
        shape: RequestShape,
        payload: Mapping[str, Any],
        run: Callable[[Any, Tuple[Notice, ...]], Dict[str, Any]],
    ) -> Dict[str, Any]:
        notices = self._notices()
        try:
            request = shape.accept(payload)
            return run(request, notices)
        except SurfaceRejection as rejection:
            return refused(surface, surface_rejection_dict(rejection), notices)
        except WriteRejection as rejection:
            return refused(surface, write_rejection_dict(rejection), notices)

    def _run(self, surface: str, op: Any) -> WorkLedgerOutcome:
        self._submission.require_writable(surface)
        outcome = self._submission.run(surface, op)
        assert isinstance(outcome, WorkLedgerOutcome)
        return outcome

    def _judge_node(self, surface: str, node_no: int) -> Tuple[Notice, ...]:
        if self._role_seam is None:
            return ()
        return self._role_seam.judge_node_write(self._role_slot, surface, node_no)

    def _judge_design(self, surface: str, node_no: int) -> Tuple[Notice, ...]:
        if self._role_seam is None:
            return ()
        return self._role_seam.judge_ordering_act(self._role_slot, surface, node_no)


def _without_none(answer: Dict[str, Any]) -> Dict[str, Any]:
    return {key: value for key, value in answer.items() if value is not None}
