"""ExpireSweepOp — 만료 창을 넘긴 예약을 눕히는 스윕.

**만료 순간 행위자는 그 자리에 없다** — 그래서 loud가 세 표면이다: ①error 로그
②``reservation.expired`` 사건 ③**다음 표면 호출 응답의 고지**. 여기 사는 것은
①②뿐이고, ③은 표면의 몫이다(이 op은 응답을 조립하지 않는다).

판정자는 **표면 진입 확인 단독**이다 — §13.2가 잠정으로 두었던 «데몬 주 + 진입
겸용»은 진입 단독으로 확정됐고 데몬은 없다(만료 시각을 예약 자신이 들고 있어,
아무도 보고 있지 않은 동안 찍히는 도장의 값이 0에 가깝다). 그래도 이 op은 부르는
쪽을 가리지 않고, 만료 창 경계의 경합은
**큐 순서**로 갈린다 — 등록 op은 자기 시계로 다시 계산하지 않고
``expired`` 사건의 유무만 본다.

만료는 예약의 종결이므로 **예약 초안도 여기서 놓는다**(:class:`~lncontext.body.
reserved_drafts.ReservedDrafts` — 프로세스 메모리라 트랜잭션이 정리해 주지
않는다). 그 초안은 로그에도 한 번 쓰인다: 만료된 예약이 무엇이었는지를 요지로
적어 «번호만 남은 만료»가 되지 않게 한다. 이 프로세스가 열지 않은 예약을
만료시킬 때는 초안이 없고, 그때 요지 자리는 비어 있는 것이 정확한 사실이다.
"""

from __future__ import annotations

import logging
from typing import Tuple

from lncontext.body.body_context import BodyContext
from lncontext.body.reservation_ledger import EXPIRES_AT_KEY
from lncontext.store.durable_context import DurableContext

logger = logging.getLogger(__name__)

# 사건에 남는 판정자 이름 — «누가 이 만료를 선언했나».
JUDGE = "expire_sweep"


class ExpireSweepOp:
    """만료 창을 넘긴 열린 예약 전부에 ``expired`` 를 눕힌다."""

    def __init__(self, now: float) -> None:
        self._now = now

    def is_mutation(self) -> bool:
        return True

    def apply(self, ctx: DurableContext) -> Tuple[int, ...]:
        """만료시킨 예약 번호들 — 표면이 그대로 고지 재료로 쓴다."""
        body_ctx = BodyContext.of(ctx)
        try:
            ledger = body_ctx.reservations()
            drafts = body_ctx.drafts()
            expired = []
            for reservation_no in ledger.due_for_expiry(self._now):
                opened = ledger.opened_payload(reservation_no)
                expires_at = (
                    0.0
                    if opened is None
                    else float(opened[EXPIRES_AT_KEY])
                )
                overdue = self._now - expires_at
                draft = drafts.of(reservation_no)
                ledger.append(
                    reservation_no,
                    "expired",
                    self._now,
                    {
                        "judge": JUDGE,
                        "expires_at": expires_at,
                        "overdue_seconds": overdue,
                    },
                )
                logger.error(
                    "draft expired — number %d · expires at %s · overdue "
                    "%.3fs · judge %s (summary %r) · the next tool response "
                    "has to carry the notice",
                    reservation_no,
                    expires_at,
                    overdue,
                    JUDGE,
                    "" if draft is None else draft.gist,
                )
                expired.append(reservation_no)
            body_ctx.commit()
            for reservation_no in expired:
                # 종결 뒤에 놓는다 — 커밋 앞에서 지우면 롤백된 스윕이 초안만
                # 앗아가 살아 있는 예약의 확정 재료가 사라진다.
                drafts.release(reservation_no)
            return tuple(expired)
        except BaseException:
            body_ctx.rollback()
            raise
