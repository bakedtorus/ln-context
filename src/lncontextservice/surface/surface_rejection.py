"""SurfaceRejection — **형식층·wire 층**의 loud 거절.

정본이 표면에 배정한 책임이 이 예외를 낳는다: 표면별 입출력 계약과 형식층 검증
(선언 밖 키 loud 거절). 본체의 거절(:class:`~lncontext.body.write_rejection.
WriteRejection` · :class:`~lncontext.body.read_rejection.ReadRejection`)이 «저장된
사실에 비추어 안 된다»를 말한다면, 이쪽은 «요청이 계약의 꼴이 아니라 큐까지 갈 수
없다»를 말한다.

★**코드 공간은 이제 갈리지 않는다**: 층이 달라도 부르는 쪽의 응대는
같은 일곱으로 갈리므로(대개 ``FIX_ARGUMENT``), 층을 코드로 표시하는 대신 값이
어느 인자·어느 자원의 일인지를 말한다. 층은 우리 코드의 구조이지 부르는 쪽이
분기할 축이 아니다.

꼴은 세 벌이 같다 — 받는 쪽이 거절마다 다른 모양을 읽지 않아야 하기 때문이고,
loud 로그는 **생성자가 건축으로** 진다.
"""

from __future__ import annotations

import logging

from lncontext.body.refusal import Refusal

logger = logging.getLogger(__name__)


class SurfaceRejection(Exception):
    """형식층 거절 하나 — 응대 패턴 코드와 그 값들."""

    def __init__(self, surface: str, refusal: Refusal) -> None:
        self._surface = surface
        self._refusal = refusal
        super().__init__(f"{surface} refused — {refusal.as_dict()}")
        logger.error(
            "surface refused — tool %s, code %s, %s",
            surface,
            refusal.code,
            refusal.values,
        )

    def refusal(self) -> Refusal:
        """거절 하나 — wire가 응답을 조립하는 재료."""
        return self._refusal

    def code(self) -> str:
        """응대 패턴 코드."""
        return self._refusal.code

    def surface(self) -> str:
        """어느 표면에서 난 거절인가."""
        return self._surface
