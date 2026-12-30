"""Codex 호출 귀속 — 요청 ``_meta`` 의 sessionId·threadId 로 호출자 key 를 세운다.

Codex 의 모든 MCP ``tools/call`` 요청은 ``params._meta`` 에 ``sessionId`` 와 ``threadId``
를 싣는다. 부모 호출은 ``threadId == sessionId`` 이고, spawn 된 자식 호출은 ``threadId``
가 자식의 agent_id, ``sessionId`` 가 부모 thread 다. 그래서
Codex 호출자는 훅 기록 없이 요청 하나로 정한다:

- ``threadId == sessionId`` → ``codex:<sessionId>``
- 다르면 → ``codex:<sessionId>/agent:<threadId>``

이 key 는 Claude 의 호출자 key(:func:`~lncontextservice.surface.call_attribution.caller_key`)
와 같은 철자이고, 훅이 SubagentStop 에서 지우는 에이전트 칸 key 와 같다. 그 key 가
선 뒤의 쓰기 집합·``written_nos``·열람 장부·역할은 Claude 와 같은 자리가 읽는다
(:func:`~lncontextservice.surface.call_attribution.active_caller` 하나 — 이 모듈은 그 자리들을
모른다).

«Codex 연결»의 판정은 이 모듈이 진다. 연결이 결속한 세션이 ``codex`` 이름공간이거나,
아직 결속 전인데 요청 ``_meta`` 가 Codex 의 칸(``callId``·``sessionId``·``threadId``·
``x-codex-turn-metadata``) 중 하나라도 실었으면 Codex 호출이다. 다른 호스트에 결속된
연결(Claude·Hermes)의 요청은 그 칸이 있어도 여기서 귀속하지 않는다 — 그 호스트의
규칙이 그대로 답한다.

두 칸이 다 서지 않은 Codex 호출은 연결의 세션이 답하되, 사유 ``no_codex_thread_meta``
로 드러난다(:data:`~lncontext.interface_text.REASON_NO_CODEX_THREAD_META`). ``callId``
(= 훅의 ``tool_use_id``)는 진단 로그에만 싣는다 — Codex 에는 PreToolUse 기록이 없다.

의존 방향: 이 모듈 → :mod:`~lncontextservice.surface.call_attribution` 의 철자·결과 꼴. 역방향은
없다 — 이 모듈을 빼면 Codex 호출이 예전처럼 연결의 세션으로 갈 뿐 나머지는 그대로다.
"""

from __future__ import annotations

import logging
from typing import Any, Callable, Mapping, Optional

from lncontext.interface_text import REASON_NO_CODEX_THREAD_META
from lncontextservice.caller_names import AGENT_KEY_INFIX, CODEX_NAMESPACE
from lncontextservice.surface.call_attribution import (
    CallerResolution,
    caller_key,
    namespace_of,
)

logger = logging.getLogger(__name__)

# Codex 세션 key 의 이름공간은 CODEX_NAMESPACE 다 — 훅의 ``SessionKey("codex", session_id)`` 와 같다.
# Codex 가 ``tools/call`` 요청 ``_meta`` 에 싣는 칸.
SESSION_META_KEY = "sessionId"
THREAD_META_KEY = "threadId"
CALL_META_KEY = "callId"
TURN_META_KEY = "x-codex-turn-metadata"
# 결속 전 연결에서 «Codex 의 요청»임을 알리는 칸 — 하나라도 있으면 Codex 호출이다.
CODEX_META_MARKS = (SESSION_META_KEY, THREAD_META_KEY, CALL_META_KEY, TURN_META_KEY)


def _identifier(metadata: Mapping[str, Any], name: str) -> str:
    """``_meta`` 의 식별 칸 하나 — 비지 않은 문자열이 아니거나 key 접합부를 품으면 빈 문자열."""
    value = metadata.get(name)
    if not isinstance(value, str):
        return ""
    text = value.strip()
    if AGENT_KEY_INFIX in text:
        logger.warning(
            "codex call attribution — _meta.%s %r carries the agent key infix %r; "
            "treated as malformed", name, text, AGENT_KEY_INFIX,
        )
        return ""
    return text


def codex_caller_key(metadata: Any) -> str:
    """요청 ``_meta`` → Codex 호출자 key. 두 칸이 다 서지 않으면 빈 문자열."""
    if not isinstance(metadata, Mapping):
        return ""
    session = _identifier(metadata, SESSION_META_KEY)
    thread = _identifier(metadata, THREAD_META_KEY)
    if not session or not thread:
        return ""
    session_text = f"{CODEX_NAMESPACE}:{session}"
    return caller_key(session_text, None if thread == session else thread)


def carries_codex_marks(metadata: Any) -> bool:
    """요청 ``_meta`` 가 Codex 의 칸 중 하나라도 실었나."""
    if not isinstance(metadata, Mapping):
        return False
    return any(name in metadata for name in CODEX_META_MARKS)


def resolve_codex_caller(
    metadata: Any, bound_session: Callable[[], str],
) -> Optional[CallerResolution]:
    """Codex 호출의 귀속 — Codex 호출이 아니면 ``None``(다른 규칙이 답한다).

    *bound_session* 은 연결이 결속한 세션 key 를 읽는다(결속 전이면 빈 문자열). 결속은
    연결의 기본 호출자일 뿐이라, 자식 연결이 부모 세션에 결속돼 있어도 요청의
    ``_meta`` 가 이긴다.
    """
    bound = bound_session()
    namespace = namespace_of(bound)
    if namespace not in ("", CODEX_NAMESPACE):
        if carries_codex_marks(metadata):
            logger.debug(
                "codex-shaped _meta on a connection bound to %s — that host's rule answers",
                bound,
            )
        return None
    if namespace == "" and not carries_codex_marks(metadata):
        return None
    call_id = metadata.get(CALL_META_KEY) if isinstance(metadata, Mapping) else None
    found = codex_caller_key(metadata)
    if found:
        logger.debug(
            "codex call attribution — callId %r (the hook's tool_use_id) is caller %s "
            "(connection bound to %r)", call_id, found, bound,
        )
        return CallerResolution(caller_key=found)
    logger.debug(
        "codex call attribution miss — callId %r carries no usable %s/%s "
        "(connection bound to %r)", call_id, SESSION_META_KEY, THREAD_META_KEY, bound,
    )
    return CallerResolution(reason_tag=REASON_NO_CODEX_THREAD_META)


__all__ = [
    "CALL_META_KEY",
    "CODEX_META_MARKS",
    "SESSION_META_KEY",
    "THREAD_META_KEY",
    "TURN_META_KEY",
    "carries_codex_marks",
    "codex_caller_key",
    "resolve_codex_caller",
]
