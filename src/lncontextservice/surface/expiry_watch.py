"""ExpiryWatch — 만료의 **셋째 loud 표면**.

§4.4가 못 박은 것: «만료 순간 행위자는 그 자리에 없으므로 loud는 세 표면이 다
필요하다 — error 로그 · 사건 · **다음 표면 호출 응답에 고지 동반**». 앞의 둘은
:class:`~lncontext.body.expire_sweep_op.ExpireSweepOp` 이 이미 진다. 셋째가
여기다.

두 몫이 한 객체에 있는 이유는 그 둘이 **같은 순간**이기 때문이다:

1. **판정** — 표면 진입 확인 **단독**. §13.2가 잠정으로 두었던 «데몬 주 + 진입
   겸용»은 진입 단독으로 확정됐다 — 데몬은 없고, 판정자는 이 진입 확인 하나뿐이다.
2. **고지** — 마지막 고지 **이후분**만 싣는다. 사건은 원장에 영원히 남지만 고지는
   한 번이면 되고, 매번 전량을 실으면 응답이 옛 만료로 채워져 새 만료가 묻힌다.

★**스윕이 못 돌면 그 사실을 말한다**: 라이터가 durable 자원을 못 세웠거나 쓰기 잠금
경합이 폼 재실행 한도를 넘기면 이번 진입의 판정이 안 돈다 — 그 창에서 만료가 안
눕는 것을 침묵으로 두면 «만료가 없다»가 거짓이 된다.

★**겹쳐 돌아도 안전하다**: 판정과 쓰기가 한 op이라 형제 프로세스의
스윕과 겹쳐도 뒤엣것이 **이미 누운 사건을 보고** 다시 눕히지 않는다. 그래서 이
표면에는 조정이 없고, 있는 것은 잠금 대기뿐이다.
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Callable, List, Tuple

from lncontext.body.expire_sweep_op import ExpireSweepOp
from lncontext.body.notice import Notice
from lncontext.interface_text import (
    EXPIRY_SWEEP_DROPPED,
    EXPIRY_SWEEP_OUT_OF_SERVICE,
    NOTICE_DRAFTS_EXPIRED,
    NOTICE_EXPIRY_SWEEP_SKIPPED,
)
from lncontext.store.durable_writer import DurableWriter

logger = logging.getLogger(__name__)


class ExpiryWatch:
    """표면 진입마다 만료를 판정하고, 아직 안 알린 만료를 문장으로 낸다."""

    def __init__(
        self,
        writer: DurableWriter,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._writer = writer
        self._clock = clock
        self._lock = threading.Lock()
        self._pending: List[int] = []

    def notices(self) -> Tuple[Notice, ...]:
        """이번 진입의 고지 전량 — 스윕 결과 + 아직 안 알린 만료.

        표면이 성공하든 거절하든 **똑같이** 실린다: 거절 응답에서 만료 고지를
        빼면 «거절만 반복하는 동안 예약이 조용히 죽는» 창이 열린다.

        ★**만료 번호는 한 고지에 모인다**: 옛 꼴은 번호마다 문장 한
        줄이었는데, 세 개가 만료되면 같은 문장이 셋 실리고 그 셋이 나르는 차이는
        번호뿐이었다.
        """
        degradation = self._sweep()
        with self._lock:
            expired = tuple(self._pending)
            self._pending.clear()
        if not expired:
            return degradation
        return (
            *degradation,
            Notice(
                kind=NOTICE_DRAFTS_EXPIRED,
                values={"expired_draft_nos": list(expired)},
            ),
        )

    # ------------------------------------------------------------------ 내부

    def _sweep(self) -> Tuple[Notice, ...]:
        """판정 한 번 — 라이터가 안 받으면 그 사실을 값으로 돌려준다."""
        if self._writer.is_out_of_service():
            logger.error(
                "expiry sweep skipped — the durable writer is out of service"
            )
            return (self._skipped(EXPIRY_SWEEP_OUT_OF_SERVICE),)
        expired = self._writer.submit(ExpireSweepOp(self._clock())).result()
        if expired is None:
            # 라이터 계약: durable 서비스 불가 상태의 mutation은 배수에서 결과
            # ``None`` 으로 드롭된다. 그 창을 «만료 0건»으로 읽으면 침묵이
            # 정상으로 위장된다.
            logger.error(
                "expiry sweep skipped — the mutation was dropped at the "
                "drain, so nothing was judged this time"
            )
            return (self._skipped(EXPIRY_SWEEP_DROPPED),)
        if expired:
            with self._lock:
                self._pending.extend(expired)
        return ()

    @staticmethod
    def _skipped(tag: str, **values: object) -> Notice:
        """«이번엔 못 돌았다» 하나 — 사유 토큰과 그 사유가 쥔 값들."""
        return Notice(
            kind=NOTICE_EXPIRY_SWEEP_SKIPPED,
            values={"expiry_sweep_tag": tag, **values},
        )
