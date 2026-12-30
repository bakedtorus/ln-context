"""취소의 문 — 열린 예약을 사유와 함께 접는 자리의 판정.

지키는 것 둘: 예약이 정말 열려 있는가(등록된 것의 취소는 뒷문이다) · «이미 다룸»
사유가 대상 번호를 동반하는가(그 열이 «중복의 자석» 집계의 유일한 재료다).

★**예약 상태의 응대는 등록과 한 자리에서 나온다**(:func:`~lncontext.body.
registration_validation.draft_not_open_refusal`): 술어도 상태 어휘도 같고, 갈리던
것은 문장뿐이었다 — 문장이 없어지자 두 표가 한 표가 됐다.
"""

from __future__ import annotations

import logging
from typing import List, Tuple

from lncontext.body.cancel_reason import CancelReason
from lncontext.body.refusal import Refusal
from lncontext.body.registration_validation import draft_not_open_refusal
from lncontext.body.reservation_ledger import ReservationLedger, STATE_OPEN
from lncontext.body.write_checks import WriteChecks, fix_argument
from lncontext.interface_text import EXPECTED_REQUIRED

logger = logging.getLogger(__name__)

# 인자 이름 — 거절이 가리키는 «고칠 자리».
DUPLICATE_ARGUMENT = "duplicate_of_no"


class CancellationValidation:
    """취소 검증 — 판정만 한다."""

    def __init__(
        self, checks: WriteChecks, reservation_ledger: ReservationLedger
    ) -> None:
        self._checks = checks
        self._ledger = reservation_ledger

    def validate_cancellation(
        self, reservation_no: int, reason: CancelReason
    ) -> Tuple[Refusal, ...]:
        """취소 검증 — **열린 예약에만** + 사유의 재료.

        «이미 다룸»이면 대상 번호가 **필수**다 — 이 사유 열이 «중복의 자석이
        되는 항목»의 유일한 집계 재료이므로 대상 없는 «이미 다룸»은 집계에
        아무것도 남기지 못한다.
        """
        refusals: List[Refusal] = []
        state = self._ledger.state(reservation_no)
        if state != STATE_OPEN:
            refusals.append(
                draft_not_open_refusal(reservation_no, state)
            )
        if reason.requires_target() and reason.target_no is None:
            refusals.append(
                fix_argument("duplicate_of_required", DUPLICATE_ARGUMENT, expected=EXPECTED_REQUIRED)
            )
        elif reason.target_no is not None:
            target = self._checks.absence_refusal(
                reason.target_no, DUPLICATE_ARGUMENT
            )
            if target is not None:
                refusals.append(target)
        logger.debug(
            "discard check — draft %d · state %s · violations %s",
            reservation_no,
            state,
            [one.code for one in refusals],
        )
        return tuple(refusals)
