"""SessionEpochSource — 연결 문맥 하나가 **제 세션의 epoch** 를 읽는 원천.

:class:`~lncontextservice.surface.delivered_bodies.DeliveredBodies` 는 표면 진입마다 이
원천에 «미소비 epoch 가 있는가»를 묻는다. 답은 저장소 옆 세션 운용 파일
(:class:`~lncontextservice.surface.session_state.SessionStateFile`)에서 온다: 이 문맥이
결속된 세션의 번호가 이 문맥이 소비한 번호보다 크면 그 (세대, 번호)가 토큰이다.

★**결속 전은 보류다**: 아직 어느 세션의 것인지 모르는
문맥의 «이미 줬다»는 근거가 아니다 — 결속 전달이 실패한 연결이 컴팩션을 놓친 채
생략을 계속하면 안 된다. 결속 전에 온 알림은 세션에 남아 결속 순간 미소비가 된다.
결속이 있다가 사라졌으면(만료·축출) 그 뒤도 보류다.

★**옛 전역 표식이 이 프로세스 뒤에 찍히면 결속 여부와 무관하게 보류다**:
저장소 옆 ``compaction.mark`` 는 새 훅이 찍지 않으므로 그것이
갱신됐다는 것은 옛 판의 훅이 도는 혼합 배선이다 — PostToolUse 만 새 판이고
PreCompact 가 옛 판이면 결속은 서지만 실제 compact 는 전역 표식에만 남는다. 그
표식을 이 세션의 신호로 바꾸지 않고, 세션 추적 미지원으로 드러내며 생략을 보류한다.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Iterable
from typing import Hashable, Optional, Tuple

from lncontextservice.surface.compaction_mark import CompactionMark
from lncontextservice.surface.delivered_bodies import (
    SUSPENDED_BINDING_LOST,
    SUSPENDED_LEGACY_MARK_ONLY,
    SUSPENDED_NOT_BOUND,
    SUSPENDED_STATE_UNREADABLE,
    SourceReading,
)
from lncontextservice.surface.session_state import SessionStateFile, SessionStateUnreadable

logger = logging.getLogger(__name__)


class SessionEpochSource:
    """문맥 하나의 원천 — 운용 파일·문맥 ID·옛 표식(혼합 판 감지용)."""

    def __init__(
        self,
        state: Optional[SessionStateFile],
        context_id: str,
        legacy_mark: Optional[CompactionMark] = None,
        started_at: Optional[float] = None,
    ) -> None:
        self._state = state
        self._context = context_id
        self._legacy = legacy_mark
        self._started_at = time.time() if started_at is None else started_at
        self._was_bound = False

    def context_id(self) -> str:
        return self._context

    def current(self) -> SourceReading:
        if self._state is None:
            return SourceReading()
        try:
            reading = self._state.reading_for(self._context)
        except SessionStateUnreadable as broken:
            logger.error("%s — cross-session elision is suspended", broken)
            return SourceReading(suspended=SUSPENDED_STATE_UNREADABLE)
        if self._legacy is not None:
            stamped = self._legacy.stamped_at()
            if stamped is not None and stamped > self._started_at:
                return SourceReading(suspended=SUSPENDED_LEGACY_MARK_ONLY)
        if reading.bound:
            self._was_bound = True
            return SourceReading(token=reading.token)
        if self._was_bound:
            return SourceReading(suspended=SUSPENDED_BINDING_LOST)
        return SourceReading(suspended=SUSPENDED_NOT_BOUND)

    def consume(self, token: Hashable) -> None:
        if self._state is None:
            return
        triple = token_triple(token)
        try:
            if not self._state.consume(self._context, triple):
                logger.warning(
                    "context epoch %s could not be marked consumed for context %s — "
                    "the ledger was cleared; the next entry may clear it again",
                    token, self._context,
                )
        except (TimeoutError, OSError, SessionStateUnreadable) as failed:
            logger.warning(
                "context epoch %s consumption was not recorded for context %s — %s",
                token, self._context, failed,
            )


def token_triple(token: Hashable) -> Tuple[str, int, int]:
    """토큰을 읽는 한 꼴 — (파일 세대, 결속 세대, 세션별 번호).

    토큰은 :meth:`SessionEpochSource.current` 가 낸 셋짝이다. 풀 수 없는 값은
    풀기 자체의 TypeError·ValueError 로 크게 멈춘다 — 소비 기록에 닿기 전이다.
    """
    if not isinstance(token, Iterable):
        raise TypeError(
            f"context epoch token {token!r} is not a (generation, binding, seq) triple"
        )
    generation, binding, seq = token
    return str(generation), int(binding), int(seq)


__all__ = ["SessionEpochSource", "token_triple"]
