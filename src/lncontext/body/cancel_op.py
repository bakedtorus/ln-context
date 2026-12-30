"""CancelOp — 예약 취소.

**열린 예약에만** 선다(R16~R19). 등록된 번호의 취소는 **삭제의 문**이고,
그 우회를 열면 매듭 강제를 지나지 않고 항목을 없애는 뒷문이 된다.

``reservation.cancelled`` **append뿐 — 보상 트랜잭션이 없다**. 예약 내용은
코퍼스에 편입되지 않았으므로(마지막) 되돌릴 색인이 없고, 번호는 회수되지
않는다(«재사용 없음» — 취소·만료도 예약 열에 남아 발급 바닥을 민다).

되돌릴 것이 없는 대신 **놓을 것이 하나 있다**: 예약 초안(:class:`~lncontext.body.
reserved_drafts.ReservedDrafts`)은 저장소가 아니라 이 프로세스의 메모리라
트랜잭션이 정리해 주지 않는다. 취소가 성공하면 지우고, 형제 프로세스가 이미 닫아
둔 예약을 만난 거절에서도 지운다(누수 방지 — 장부는 열린 예약에 유계여야 한다).

사유는 구조화다(잠정) — **이 사유 열이 «중복의 자석이 되는 항목»의 유일한
집계 재료**이기 때문이다. «이미 다룸»이면 대상 번호가 필수인데, 그 판단이 히트
응답 어휘에 없어서(등록을 진행하며 «이미 다뤄졌다»는 자기모순) 이 문이 그
표현의 유일한 자리다.
"""

from __future__ import annotations

import logging

from lncontext.body.body_context import BodyContext
from lncontext.body.cancel_reason import CancelReason
from lncontext.body.request_form import FormRequest
from lncontext.body.reservation_ledger import STATE_OPEN
from lncontext.body.write_rejection import WriteRejection
from lncontext.interface_text import TOOL_DISCARD_DRAFT
from lncontext.store.durable_context import DurableContext

logger = logging.getLogger(__name__)

SURFACE = TOOL_DISCARD_DRAFT


class CancelOp:
    """열린 예약 하나를 사유와 함께 닫는다 — 사건 하나."""

    def __init__(
        self, reservation_no: int, reason: CancelReason, now: float,
        *, receipt: FormRequest | None = None,
    ) -> None:
        self._reservation_no = reservation_no
        self._reason = reason
        self._now = now
        self._receipt = receipt

    def is_mutation(self) -> bool:
        return True

    def apply(self, ctx: DurableContext) -> int:
        """취소된 예약 번호를 ack로 돌려준다(계약 «ack»)."""
        body_ctx = BodyContext.of(ctx)
        form = body_ctx.request_form(self._receipt, SURFACE)
        try:
            faults = body_ctx.validator().validate_cancellation(
                self._reservation_no, self._reason
            )
            if faults:
                if (
                    body_ctx.reservations().state(self._reservation_no)
                    != STATE_OPEN
                ):
                    # 이미 닫힌 예약 — 닫은 것이 형제 프로세스일 수 있고 그
                    # 사건은 내 메모리에 안 온다. 이 자리가 그 사실을 보는
                    # 곳이라 여기서 정리하지 않으면 초안이 영영 남는다.
                    body_ctx.drafts().release(self._reservation_no)
                raise WriteRejection(SURFACE, faults)
            body_ctx.reservations().append(
                self._reservation_no,
                "cancelled",
                self._now,
                {
                    "reason": self._reason.code,
                    "target_no": self._reason.target_no,
                },
            )
            form.commit()
            body_ctx.drafts().release(self._reservation_no)
            logger.debug(
                "draft discarded — number %d · reason %r · target %r",
                self._reservation_no,
                self._reason.code,
                self._reason.target_no,
            )
            return self._reservation_no
        except WriteRejection as error:
            form.refuse(error)
            raise
        except BaseException:
            body_ctx.rollback()
            raise
