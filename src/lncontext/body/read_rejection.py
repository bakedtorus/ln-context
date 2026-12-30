"""ReadRejection — **읽는 문 전부**의 loud 거절.

**0건은 거절이 아니다** — 무엇이 0인가·어디까지 봤나·전부가 아니다를 실은 정상
응답(경계의 진술)이다. 이 예외가 도는 자리는 «물어본 좌표·어휘가 성립하지 않는»
자리뿐이고, 조용한 빈 목록·빈 트리·빈 그래프로 접히는 길을 막는 것이 존재
이유다(오타를 «0건»으로 위장하지 않는다).

**거절 하나짜리**다 — 쓰기의 전수 수집은 «한 요청에 검증 열이 여럿»이라 생긴
규약이고, 읽기의 거절은 기점·seed·어휘·좌표처럼 서로 배타적인 자리 하나에서 난다.

loud는 **생성자가 건축으로** 진다(표면마다 «로그도 남겨야지»를 기억하게 하면
언젠가 한 문이 조용히 거절한다).
"""

from __future__ import annotations

import logging

from lncontext.body.refusal import Refusal

logger = logging.getLogger(__name__)


class ReadRejection(Exception):
    """읽기 표면 하나의 거절 — 응대 패턴 코드와 그 값들."""

    def __init__(self, surface: str, refusal: Refusal) -> None:
        self._surface = surface
        self._refusal = refusal
        super().__init__(f"{surface} refused — {refusal.as_dict()}")
        logger.error(
            "read refused — tool %s, code %s", surface, refusal.code
        )

    def refusal(self) -> Refusal:
        """거절 하나 — 표면이 응답을 조립하는 재료."""
        return self._refusal

    def code(self) -> str:
        """응대 패턴 코드."""
        return self._refusal.code

    def surface(self) -> str:
        """어느 창구에서 난 거절인가."""
        return self._surface
