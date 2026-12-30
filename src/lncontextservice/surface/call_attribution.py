"""호출 귀속 — ln-context 호출 하나의 호출자를 연결이 아니라 호출마다 정한다.

Claude Code 의 서브에이전트는 부모와 같은 MCP 연결을 쓰므로 서버는 연결만으로 두
호출을 가를 수 없다. 가를 수 있는 자리는 PreToolUse 훅 하나다 — 훅은
``tool_use_id`` 와 함께 ``agent_id`` 를 받고, 그 ``tool_use_id`` 는 MCP 요청
``params._meta["claudecode/toolUseId"]`` 와 같다. 그래서 구성요소가 셋이다:

1. **귀속 기록** — 훅이 ``tool_use_id → 호출자 key`` 를 적는다(세션 운용
   파일의 상한·만료가 있는 구획). 도구 입력은 적지 않는다.
2. **귀속 조회** — 서버가 ``tools/call`` 마다 ``_meta`` 의 toolUseId 로 기록을 찾는다
   (:func:`resolve_caller`). 찾은 호출자 key 가 그 호출 동안 :func:`active_caller`
   로 읽힌다(:func:`attributed_as`).
3. **호출자 단위 상태** — 쓰기 집합·``written_nos``·열람 장부는 호출자 key 로 읽고
   쓴다. 그 자리들은 이 모듈의 :func:`active_caller` 하나만 본다(얇은 seam).

호출자 key 는 메인 에이전트가 ``claude:<session_id>``, 서브에이전트가
``claude:<session_id>/agent:<agent_id>`` 다(설계 칸 이름과 같은 철자).
Codex 는 같은 철자를 요청 ``_meta`` 의 sessionId·threadId 로 짓는다(:mod:`~lncontextservice.surface.codex_call_attribution` 이 이 모듈 위에 선다). Hermes 는 세션마다
선 문 자체가 호출자다(:mod:`~lncontextservice.surface.hermes_call_attribution`).

★**호출자 key 와 호출자 단위 칸은 두 물음이다.** :func:`attributed_caller_key` 는 «이
호출을 누가 했나»(판의 호출자 칸)에 답하고, :func:`active_caller` 는 «연결의
칸 대신 호출자 단위 칸을 쓰나»에 답한다. 둘은 보통 같은 key 지만, 호출자가 곧 연결 자신인
자리(:attr:`CallerResolution.door_is_caller` — Hermes 의 세션 문)에서는 연결의 칸이 이미 그
호출자의 칸이라 :func:`active_caller` 는 비어 있다 — 그 호출자 단위 상태는 지금처럼 연결의
자리가 진다.

이 모듈은 파일·서버·훅을 모른다. 기록의 상한·만료 규칙(:func:`bounded_records`)만
진다 — 파일 꼴은 세션 운용 파일이 이 규칙으로 진다.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any, Callable, Dict, Mapping, Optional, Protocol

from lncontextservice.caller_names import AGENT_KEY_INFIX

from lncontext.interface_text import (
    REASON_ATTRIBUTION_UNREADABLE,
    REASON_NO_ATTRIBUTION_RECORD,
    REASON_NO_TOOL_USE_ID,
)

logger = logging.getLogger(__name__)

# MCP 요청 ``_meta`` 에 Claude Code 가 싣는 호출 식별자 — PreToolUse 의 tool_use_id 와 같다.
TOOL_USE_META_KEY = "claudecode/toolUseId"
# 귀속 미확인을 고지로 싣는 호스트 이름공간은 CLAUDE_NAMESPACE 다 — Claude Code 만 훅으로 호출자를 적는다.
# Codex 는 훅 기록 없이 요청 ``_meta`` 로 정하고 그 미확인도 고지한다(:mod:`~lncontextservice.surface.codex_call_attribution`). 이름공간과 서브에이전트 접합부의 철자는
# :mod:`lncontextservice.caller_names` 한 자리에 있다.
# 귀속 기록의 상한과 만료 — 기록은 훅이 적은 직후의 호출 하나가 읽으므로 짧게 둔다.
MAX_ATTRIBUTIONS = 1024
ATTRIBUTION_TTL_SECONDS = 3600.0
# 기록 한 칸의 이름(파일 구획과 메모리가 같은 꼴).
RECORD_CALLER = "caller"
RECORD_AT = "recorded_at"


class AttributionUnreadable(RuntimeError):
    """귀속 기록이 있는 자리를 읽을 수 없다 — «기록 없음»과 갈라 드러낸다."""


def caller_key(session_text: str, agent: Optional[str] = None) -> str:
    """호출자 key — 세션 key 그대로이거나 그 아래 서브에이전트 칸."""
    if not session_text:
        raise ValueError("a caller key needs the host session key")
    if agent:
        return f"{session_text}{AGENT_KEY_INFIX}{agent}"
    return session_text


def main_session_of(key: str) -> str:
    """호출자 key 가 속한 메인 세션 key — 서브에이전트 칸이면 그 부모다."""
    return key.split(AGENT_KEY_INFIX, 1)[0]


def is_agent_key(key: str) -> bool:
    return AGENT_KEY_INFIX in key


def namespace_of(session_text: str) -> str:
    """세션 key 의 이름공간(``claude``·``codex``·``hermes``) — 없으면 빈 문자열."""
    namespace, separator, _ = session_text.partition(":")
    return namespace if separator else ""


class CallerAttribution(Protocol):
    """서버 쪽 seam — 기록 조회 하나와 연결이 결속한 세션 하나.

    제품에서는 세션 운용 파일(:class:`~lncontextservice.surface.direct_attribution.
    FileCallerAttribution`)이 답한다.
    """

    def lookup(self, tool_use_id: str) -> Optional[str]:
        """기록된 호출자 key — 없으면 ``None``, 못 읽으면 :class:`AttributionUnreadable`."""

    def bound_session(self) -> str:
        """연결이 결속한 세션 key(``claude:<id>`` 꼴) — 결속 전이면 빈 문자열."""


@dataclass(frozen=True)
class CallerResolution:
    """호출 하나의 귀속 결과 — 호출자 key 이거나, 못 정한 사유.

    *door_is_caller* 는 호출자가 곧 연결 자신이라는 표시다(Hermes 의 세션
    문). 그 호출의 호출자 단위 상태는 연결의 칸이 진다(:func:`active_caller` 가 비어 있다).
    """

    caller_key: str = ""
    reason_tag: str = ""
    door_is_caller: bool = False

    def attributed(self) -> bool:
        return bool(self.caller_key)


_active: ContextVar[Optional[CallerResolution]] = ContextVar(
    "lncontext_caller", default=None
)


@contextmanager
def attributed_as(resolution: Optional[CallerResolution]) -> Iterator[None]:
    """호출 하나 동안 그 귀속을 세운다 — 호출자 단위 상태의 자리들이 읽는다."""
    token = _active.set(resolution)
    try:
        yield
    finally:
        _active.reset(token)


def active_caller() -> str:
    """지금 호출이 쓸 호출자 단위 칸의 key — 비어 있으면 연결의 칸(결속한 세션)으로 간다.

    귀속이 없거나, 귀속된 호출자가 곧 연결 자신이면(:attr:`CallerResolution.door_is_caller`)
    빈 문자열이다. 쓰기 집합·``written_nos``·열람 장부가 이 함수 하나만 본다.
    """
    resolution = _active.get()
    if resolution is None or resolution.door_is_caller:
        return ""
    return resolution.caller_key


def attributed_caller_key() -> str:
    """지금 호출에 귀속된 호출자 key — 연결 자신이 호출자인 자리까지. 귀속이 없으면 빈 문자열.

    판의 호출자 칸(:mod:`~lncontextservice.surface.revision_caller`)이 읽는다.
    """
    resolution = _active.get()
    if resolution is None:
        return ""
    return resolution.caller_key


def tool_use_id_of(metadata: Any) -> str:
    """요청 ``_meta`` 의 toolUseId — 없거나 꼴이 틀리면 빈 문자열."""
    if not isinstance(metadata, Mapping):
        return ""
    value = metadata.get(TOOL_USE_META_KEY)
    return value.strip() if isinstance(value, str) else ""


def resolve_caller(
    metadata: Any, lookup: Callable[[str], Optional[str]]
) -> CallerResolution:
    """요청 ``_meta`` → 귀속. *lookup* 은 기록 자리의 조회다(못 읽으면 :class:`AttributionUnreadable`)."""
    tool_use_id = tool_use_id_of(metadata)
    if not tool_use_id:
        logger.debug("call attribution — the request carries no %s", TOOL_USE_META_KEY)
        return CallerResolution(reason_tag=REASON_NO_TOOL_USE_ID)
    try:
        found = lookup(tool_use_id)
    except AttributionUnreadable as unreadable:
        logger.warning(
            "call attribution — the record of tool use %s could not be read (%s)",
            tool_use_id, unreadable,
        )
        return CallerResolution(reason_tag=REASON_ATTRIBUTION_UNREADABLE)
    if not found:
        logger.debug("call attribution miss — no record for tool use %s", tool_use_id)
        return CallerResolution(reason_tag=REASON_NO_ATTRIBUTION_RECORD)
    logger.debug("call attribution hit — tool use %s is caller %s", tool_use_id, found)
    return CallerResolution(caller_key=found)


def bounded_records(records: Dict[str, Any], now: float) -> Dict[str, Any]:
    """기록 구획의 상한·만료 — 만료된 것을 빼고, 상한을 넘으면 오래된 것부터 뺀다.

    꼴이 틀린 칸(사람이 손댄 파일)은 조용히 살리지 않고 버리되 그 사실을 남긴다.
    """
    kept: Dict[str, Any] = {}
    for key, one in records.items():
        if not isinstance(one, Mapping) or not isinstance(one.get(RECORD_CALLER), str):
            logger.warning("call attribution record %r has an unknown shape — dropped", key)
            continue
        if now - float(one.get(RECORD_AT, 0.0)) > ATTRIBUTION_TTL_SECONDS:
            continue
        kept[key] = one
    if len(kept) > MAX_ATTRIBUTIONS:
        ordered = sorted(kept, key=lambda k: float(kept[k].get(RECORD_AT, 0.0)))
        for key in ordered[: len(kept) - MAX_ATTRIBUTIONS]:
            kept.pop(key, None)
    return kept


__all__ = [
    "ATTRIBUTION_TTL_SECONDS",
    "AttributionUnreadable",
    "CallerAttribution",
    "CallerResolution",
    "MAX_ATTRIBUTIONS",
    "TOOL_USE_META_KEY",
    "active_caller",
    "attributed_as",
    "attributed_caller_key",
    "bounded_records",
    "caller_key",
    "is_agent_key",
    "main_session_of",
    "namespace_of",
    "resolve_caller",
    "tool_use_id_of",
]
