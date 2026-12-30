"""ReservedBodyProbe — 표류 계량의 재료를 **큐를 통해** 읽는 읽기 op.

등록 표류(R11)는 «예약 본문 대비 확정 본문»이고, 계량은 **표면의 몫**이다(§5
«표면 사전 계산» — 임베더 HTTP가 단일 라이터를 통째로 막지 않게). 그런데 계량의
한쪽 재료인 예약 본문은 **라이터 스레드가 소유한 초안 장부**(:class:`~lncontext.
body.reserved_drafts.ReservedDrafts`)에 있어서 어딘가에서 떠 와야 한다.

★**큐로 읽는 이유가 둘이 됐다**: 가) 그 장부는 라이터 스레드의 것이라 다른
스레드에서 만지면 소유가 깨진다 나) 등록이 보는 예약 상태는 **라이터가 보는 것과
같아야** 한다 — 다른 경로로 읽으면 읽은 시점과 등록 트랜잭션 사이에 취소·만료가
눕는 창이 열리고, 표면은 이미 죽은 예약의 본문으로 표류를 재게 된다(«경합·
만료 경계는 시각 비교가 아니라 큐 순서로 전순서가 선다»).

``is_mutation`` 이 거짓이라 **쓰기 잠금을 잡지 않는다** — 형제 프로세스가 쓰는
중이어도 그대로 돌고, 쓰기 의도 선언(``BEGIN IMMEDIATE``)도 폼 재시도도 이 op에는
걸리지 않는다(라이터가 mutation만 그 자리에 세운다). 이 op은 저장소를 아예 읽지
않으므로 그 성질이 더 강해졌다 — 보는 것은 프로세스 메모리 하나다.

초안이 없으면 ``None`` 이다 — 이 op은 «없다»를 판정하지 않는다. 그 사실의 판정은
등록 op 안의 검증 열이 한 벌로 소유한다(예약 상태 R4~R7 ∪ 초안 부재 R11·
``RESERVED_DRAFT_ABSENT``). 판정이 두 자리에 살면 갈린다.
"""

from __future__ import annotations

import logging
from typing import Optional

from lncontext.body.body_context import BodyContext
from lncontext.store.durable_context import DurableContext

logger = logging.getLogger(__name__)


class ReservedBodyProbe:
    """예약 하나의 초안에서 본문만 떠 오는 읽기 op."""

    def __init__(self, reservation_no: int) -> None:
        self._reservation_no = reservation_no

    def is_mutation(self) -> bool:
        return False

    def apply(self, ctx: DurableContext) -> Optional[str]:
        """예약 본문 — 이 서버 수명에 초안이 없으면 ``None``."""
        body_ctx = BodyContext.of(ctx)
        draft = body_ctx.drafts().of(self._reservation_no)
        if draft is None:
            logger.debug(
                "no drift material — draft %d does not exist in this server "
                "lifetime; the commit validation will say why",
                self._reservation_no,
            )
            return None
        return draft.body


class ReservedStageProbe:
    """예약 하나의 초안에서 stage 태그만 떠 오는 읽기 op — 역할 판정의 재료.

    초안을 그대로 확정하는 두 문은 stage 인자를 받지 않는다 — 쓰려는 stage 는 초안의
    것이고, 그 초안은 라이터 스레드가 쥔다. 그래서 표류 재료와 같은 길(큐)로 읽는다.
    초안이 없으면 ``None`` 이고, 그 사실의 판정은 등록 op 의 검증 열이 진다.
    """

    def __init__(self, reservation_no: int) -> None:
        self._reservation_no = reservation_no

    def is_mutation(self) -> bool:
        return False

    def apply(self, ctx: DurableContext) -> Optional[str]:
        draft = BodyContext.of(ctx).drafts().of(self._reservation_no)
        if draft is None:
            logger.debug(
                "no stage for the role check — draft %d does not exist in this server "
                "lifetime; the commit validation will say why", self._reservation_no,
            )
            return None
        return draft.stage_tag
