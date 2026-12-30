"""drift_measurement — 확정의 **표류 계량 한 벌**.

★**표류만은 표면에서 잰다**: 계량은 순수 함수이고 임베더 HTTP를
타므로 라이터 스레드를 막으면 안 된다. 재료(예약 본문)는 :class:`~lncontext.
surface.reserved_body_probe.ReservedBodyProbe` 가 **큐를 통해** 떠 온다 — 표면은
저장소도 초안 장부도 직접 만지지 않는다(A11 창구 규율).
"""

from __future__ import annotations

from typing import Optional

from lncontext.body.confrontation import CorpusConfrontation
from lncontext.body.refusal import Refusal
from lncontext.interface_text import (
    REASON_EMBEDDER_UNAVAILABLE,
)
from lncontext.search.region_embedder import EmbeddingError
from lncontext.store.durable_writer import DurableWriter
from lncontextservice.surface.reserved_body_probe import ReservedBodyProbe
from lncontextservice.surface.surface_rejection import SurfaceRejection
from lncontextservice.surface.write_shapes import MODIFY_AND_COMMIT_DRAFT


class DriftMeasurement:
    """표류 계량 — 재료를 큐로 떠 오고, 못 쟀으면 **조용히 접지 않는다**."""

    def __init__(
        self, drift_meter: CorpusConfrontation, writer: DurableWriter
    ) -> None:
        self._drift_meter = drift_meter
        self._writer = writer

    def registration_drift(
        self, reservation_no: int, body: str
    ) -> Optional[float]:
        """예약 본문 대비 확정 본문의 표류 — 바이트 동일이면 재지 않는다.

        재료가 없으면 ``None`` 이다 — 그 사실의 판정(예약 상태 R4~R7 ∪ 초안 부재)은
        등록 op의 몫이고, 여기서 «재료가 없다»를 표류 값으로 바꿔 말하면 진짜 병이
        가려진다. 0으로 채우지 않는 것도 같은 이유다.
        """
        reserved = self._writer.submit(
            ReservedBodyProbe(reservation_no)
        ).result()
        if reserved is None or reserved == body:
            return None
        return self._measured_drift(MODIFY_AND_COMMIT_DRAFT, reserved, body)

    def _measured_drift(
        self, surface: str, old_body: str, new_body: str
    ) -> float:
        """표류 계량 한 번 — **실패를 조용히 접지 않는 정책이 여기 한 자리**다.

        못 쟀는데 통과시키면 그 문에서만 «대면한 적 없는 내용»이 정본으로 눕는다.
        임베더는 외부 자원이라 부르는 쪽이 요청으로 고칠 수 없고, 그래서 응대가
        «이 요청으로는 못 고친다»다 — 무엇이 죽었는지는 ``detail`` 이 나른다.
        """
        try:
            return self._drift_meter.drift(old_body, new_body)
        except (EmbeddingError, OSError) as failure:
            raise SurfaceRejection(
                surface,
                Refusal(
                    case="embedder_unavailable",
                    values={
                        "reason_tag": REASON_EMBEDDER_UNAVAILABLE,
                        "detail": (
                            f"{type(failure).__name__}: {failure}"
                        ),
                    },
                ),
            ) from failure
