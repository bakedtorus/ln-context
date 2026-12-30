"""writer_submission — op 하나를 큐에 넣는 **유일한 자리**.

★**비우기 전에 묻는다**(:meth:`WriterSubmission.accepts_writes`): 라이터가
durable 자원을 못 세운 상태(구 스키마·손상 DB·디스크풀)에서는 큐에 넣은 mutation이
배수에서 결과 ``None`` 으로 버려진다. 표면이 그것을 «성공»으로 읽으면 «받았다고
답했는데 아무것도 안 눕는» silent failure가 된다 — 넣기 전에 묻고, 넣은 뒤
``None`` 이면 다시 거절한다.

★**잠금 충돌은 그 물음이 아니다**: 저장소는 한 프로세스가 소유하므로 쓰기 잠금 충돌은 단일 소유가
깨진 사고다. 라이터가 되돌리고 크게 적은 뒤 ``OperationalError`` 를 그대로 넘기고, 이 층은 그것을 감싸지 않는다.

★**응대가 둘로 갈린다**: 드롭은 요청이 옳고 자원이 잠깐
못 받은 것이라 **같은 호출을 그대로 다시**(``RETRY_SAME``)이고, durable 자원이 못
선 자리는 이 세션의 어떤 재시도로도 안 되는 것이라 **못 고침**(``NOT_RECOVERABLE``
· ``store_not_writable``)이다. 앞 판은 셋을 한 코드로 답해 «기다렸다 다시»와
«사람이 고쳐야 한다»가 한 어휘에 뭉개져 있었다.
"""

from __future__ import annotations

import logging
from typing import TypeVar

from lncontext.body.refusal import Refusal
from lncontext.interface_text import (
    REASON_DEFINITION_CHANGED,
    REASON_STORE_NOT_WRITABLE,
)
from lncontext.store.durable_op import DurableOp
from lncontext.store.durable_writer import DurableWriter
from lncontextservice.surface.definition_bound_writer import DefinitionMoved
from lncontextservice.surface.surface_rejection import SurfaceRejection

logger = logging.getLogger(__name__)

_T = TypeVar("_T")


class WriterSubmission:
    """쓰기 큐로 가는 한 문 — 드롭을 거절 문면으로 갈아입힌다."""

    def __init__(self, writer: DurableWriter) -> None:
        self._writer = writer

    def accepts_writes(self) -> bool:
        """지금 쓰기를 받는가 — **비우기 전에 물어라**(store 이식 보고의 규율).

        여기가 거짓인 경우는 durable 자원 자체가 못 선 자리뿐이다(구 스키마·손상 DB·디스크풀). 그때 큐에 넣은
        mutation은 배수에서 결과 ``None`` 으로 버려지므로, 부르는 쪽이 이 물음
        없이 쓰면 «성공한 척하는 무저장»을 본다.
        """
        return not self._writer.is_out_of_service()

    def require_writable(self, surface: str) -> None:
        if self.accepts_writes():
            return
        raise SurfaceRejection(
            surface,
            Refusal(
                case="store_not_writable",
                values={"reason_tag": REASON_STORE_NOT_WRITABLE},
            ),
        )

    def run(self, surface: str, op: DurableOp[_T]) -> _T:
        """op 하나를 큐에 넣고 결과를 받는다 — ``None`` 은 **드롭의 신호**다."""
        try:
            outcome = self._writer.submit(op).result()
        except DefinitionMoved as moved:
            # 판정과 쓰기 사이에 정의의 판이 바뀌었다 — 쓴 것이 없고, 같은 호출이 새 판으로 판정된다.
            raise SurfaceRejection(
                surface,
                Refusal(case="definition_changed", values={"reason_tag": REASON_DEFINITION_CHANGED}),
            ) from moved
        if outcome is None:
            logger.error(
                "%s — the op was dropped from the queue (durable storage is "
                "out of service); nothing was written",
                surface,
            )
            self.require_writable(surface)
            raise SurfaceRejection(
                surface,
                Refusal(case="write_dropped", values={"attempts": 1}),
            )
        return outcome
