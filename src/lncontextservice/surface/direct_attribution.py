"""FileCallerAttribution — direct 연결의 호출 귀속 조회.

훅이 저장소 옆 세션 운용 파일(:class:`~lncontextservice.surface.session_state.SessionStateFile`)
의 귀속 구획에 적은 기록을 서버가 읽는 자리다. 서버 쪽 seam
(:class:`~lncontextservice.surface.call_attribution.CallerAttribution`)의 direct 꼴이고, 연결이
결속한 세션도 같은 파일에서 읽는다.
"""

from __future__ import annotations

import logging
from typing import Optional

from lncontextservice.surface.call_attribution import AttributionUnreadable
from lncontextservice.surface.session_state import SessionStateFile, SessionStateUnreadable

logger = logging.getLogger(__name__)


class FileCallerAttribution:
    """세션 운용 파일 하나와 연결 문맥 하나."""

    def __init__(self, state: Optional[SessionStateFile], context_id: str) -> None:
        self._state = state
        self._context = context_id

    def lookup(self, tool_use_id: str) -> Optional[str]:
        if self._state is None:
            return None
        try:
            return self._state.attributed_caller(tool_use_id)
        except SessionStateUnreadable as broken:
            raise AttributionUnreadable(str(broken)) from broken

    def bound_session(self) -> str:
        if self._state is None:
            return ""
        try:
            return self._state.bound_session_of(self._context)
        except SessionStateUnreadable as broken:
            logger.error(
                "the session bound to context %s could not be read — %s", self._context, broken,
            )
            return ""


__all__ = ["FileCallerAttribution"]
