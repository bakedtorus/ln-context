"""WriteRejection — 한 요청의 거절 **전량**을 한 번에 나르는 예외.

검증 실패 보고는 전수 수집이다(왕복 1회) — 첫 실패에서 끊으면 행위자가 한 번에
하나씩 고치며 왕복을 돌게 되고, 그 왕복마다 대면이 낡는다. 그래서 검증자는
:class:`~lncontext.body.refusal.Refusal` 목록을 모으고, op이 그 목록이 비지
않았을 때 이것을 던진다.

**loud는 이 자리가 건축으로 진다** — 생성자에서 error 로그를 남긴다. op마다
«로그도 남겨야지»를 기억하게 하면 언젠가 한 문이 조용히 거절한다(은
기억이 아니라 절차로 지켜야 한다).

예외로 나르는 이유: 라이터가 op의 예외를 rollback + Future 전파로 다루므로
(``DurableWriter._execute``) 거절이 **부분 성공을 남기지 않는다**는 요구가
반환값 규약이 아니라 흐름으로 보장된다.
"""

from __future__ import annotations

import logging
from typing import Sequence, Tuple

from lncontext.body.refusal import Refusal

logger = logging.getLogger(__name__)


class WriteRejection(Exception):
    """쓰기 문 하나의 거절 — 거절 전량(값만·문장 없음)."""

    def __init__(self, surface: str, refusals: Sequence[Refusal]) -> None:
        if not refusals:
            raise ValueError(
                f"a refusal was raised with no violation ({surface}) — a "
                "pass is never dressed up as a refusal"
            )
        self._surface = surface
        self._refusals: Tuple[Refusal, ...] = tuple(refusals)
        super().__init__(
            f"{surface} refused — {[one.as_dict() for one in self._refusals]}"
        )
        logger.error(
            "write refused — tool %s, violations %d %s",
            surface,
            len(self._refusals),
            self.codes(),
        )

    def refusals(self) -> Tuple[Refusal, ...]:
        """거절 전량 — 표면이 응답을 조립하는 재료."""
        return self._refusals

    def codes(self) -> Tuple[str, ...]:
        """실린 응대 패턴 코드들(중복 포함·순서 보존)."""
        return tuple(one.code for one in self._refusals)

    def has(self, code: str) -> bool:
        """그 코드의 거절이 실렸는가."""
        return code in self.codes()

    def surface(self) -> str:
        """어느 문에서 난 거절인가."""
        return self._surface
