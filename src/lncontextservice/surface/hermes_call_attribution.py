"""Hermes 호출 귀속 — 세션마다 선 문이 호출자다.

Hermes 는 호출 전에 session_id 를 주고, 문 한 벌을 세션마다 세운다 — 플러그인
프로세스의 세션 문(:mod:`~lnhermes.surface_registry`)이다. Hermes 의 자식 에이전트는 제 session_id 를 가지므로 제 문을 따로
연다. 그래서 Hermes 호출의 호출자는 요청이 아니라 **연결이 결속한 세션 key** 하나로 정해진다:

- 결속된 세션이 ``hermes:<session_id>`` 이면 그 key 가 호출자다.
- 다른 호스트에 결속됐거나 결속 전이면 여기서 귀속하지 않는다(``None`` — 다른 규칙이 답한다).

★**호출자 단위 상태는 지금 그대로 연결의 자리다**: 문 자체가 호출자이므로 결과는
:attr:`~lncontextservice.surface.call_attribution.CallerResolution.door_is_caller` 를 세운다. 그러면
쓰기 집합·``written_nos``·열람 장부·역할 판정은 귀속 전처럼 연결의 칸(결속한 세션)을 읽고,
판의 호출자 칸만 그 key 를 싣는다
(:func:`~lncontextservice.surface.call_attribution.attributed_caller_key`).

세션 문은 훅 기록이 없으므로 조회는 늘 비고 결속은 문의 세션 key 그대로인 seam
(:class:`HermesDoorAttribution`)을 받고,
:class:`~lncontextservice.surface.mcp_server.McpServer` 의 귀속 자리에서 이 모듈의
:func:`resolve_hermes_caller` 한 줄을 지난다.

의존 방향: 이 모듈 → :mod:`~lncontextservice.surface.call_attribution` 의 철자·결과 꼴. 역방향은
없다 — 이 모듈과 그 seam 줄을 빼면 Hermes 호출이 예전처럼 귀속 없이 연결의 세션으로 갈 뿐
(판의 호출자 칸이 빈다) 나머지는 그대로다.
"""

from __future__ import annotations

import logging
from typing import Callable, Optional

from lncontextservice.caller_names import HERMES_NAMESPACE

from lncontextservice.surface.call_attribution import (
    CallerResolution,
    is_agent_key,
    namespace_of,
)

logger = logging.getLogger(__name__)

# Hermes 세션 key 의 이름공간은 HERMES_NAMESPACE 다 — lnhermes 의 ``SessionKey(HERMES_NAMESPACE, session_id)`` 와 같은
# 철자를 둘 다 :mod:`lncontextservice.caller_names` 에서 읽는다.


def hermes_session_key(session_text: str) -> str:
    """세션 key 가 Hermes 세션 하나의 key 면 그대로, 아니면 빈 문자열.

    이름공간이 ``hermes`` 가 아니면 조용히 빈 문자열이다(다른 호스트의 연결). 이름공간은
    ``hermes`` 인데 세션 id 가 비었거나 에이전트 칸 접합부를 품으면 꼴이 깨진 결속이라
    크게 남기고 빈 문자열이다 — 깨진 key 를 판에 싣지 않는다.
    """
    if namespace_of(session_text) != HERMES_NAMESPACE:
        return ""
    session_id = session_text.partition(":")[2]
    if not session_id.strip() or is_agent_key(session_text):
        logger.warning(
            "hermes call attribution — the bound session %r is not one Hermes session key; "
            "the call is not attributed", session_text,
        )
        return ""
    return session_text


def resolve_hermes_caller(bound_session: Callable[[], str]) -> Optional[CallerResolution]:
    """Hermes 연결의 귀속 — Hermes 세션에 결속된 연결이 아니면 ``None``(다른 규칙이 답한다).

    *bound_session* 은 연결이 결속한 세션 key 를 읽는다(결속 전이면 빈 문자열).
    """
    bound = bound_session()
    caller = hermes_session_key(bound)
    if not caller:
        return None
    logger.debug("hermes call attribution — the session door %s is the caller", caller)
    return CallerResolution(caller_key=caller, door_is_caller=True)


class HermesDoorAttribution:
    """direct Hermes 의 세션 문 하나의 귀속 seam — 기록 조회는 없고, 결속은 문의 세션 key 다.

    :class:`~lncontextservice.surface.call_attribution.CallerAttribution` 의 꼴이다. 문은 세션마다
    서므로 그 문의 결속은 수명 내내 그 세션 하나다.
    """

    def __init__(self, session_key: str) -> None:
        if not hermes_session_key(session_key):
            raise ValueError(f"a Hermes door needs a Hermes session key, not {session_key!r}")
        self._session = session_key

    def lookup(self, tool_use_id: str) -> Optional[str]:
        """Hermes 에는 PreToolUse 귀속 기록이 없다 — 늘 ``None``."""
        del tool_use_id
        return None

    def bound_session(self) -> str:
        return self._session


__all__ = [
    "HermesDoorAttribution",
    "hermes_session_key",
    "resolve_hermes_caller",
]
