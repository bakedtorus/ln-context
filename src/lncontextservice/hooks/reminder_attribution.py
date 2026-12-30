"""상기 사건의 귀속 — 부모의 칸인가, 하위 에이전트의 칸인가, 건너뛰나.

부모가 맡긴 일의 기록 책임은 부모에게 남는다. 그래서 하위 에이전트의
tool call 은 부모의 계수를 올리지도 되돌리지도 않고, 부모의 조회·기록 표식도 세우지
않는다. 하위 에이전트가 따로 칸을 갖는 것은 준비 정책(preparation)이 켜져 있을 때뿐
이다 — 그 에이전트의 쓰기를 그 에이전트 자신의 조회·기록으로 판정하려고. 하위
에이전트의 종료(``end``)는 정책과 무관하게 부모 칸에 «맡긴 결과 도착»을 세운다 — 단
Claude Code·Codex 의 종료는 부모 세션에 시작(``launch`` — SubagentStart)이 온 agent_id 의
것일 때만이다. 시작도 정책과 무관하게 부모 칸으로 간다.

순수 모듈이다: 파일도 호스트도 서버도 모른다. 훅 어댑터는 사건마다 :func:`route` 를
한 번 부르고(seam 하나), 칸 파일과 서버는 :func:`agent_row_key` 와 :func:`agent_rows_kept`
로 같은 키·같은 규칙을 세운다. 이 모듈을 부르는 쪽이 의존하고 이 모듈은 상기 어휘
(:mod:`~lncontextservice.hooks.documentation_reminder`)와 정책만 안다.
"""

from __future__ import annotations

from typing import Optional

from lncontextservice.hooks.documentation_reminder import (
    EVENT_END,
    EVENT_LAUNCH,
    EVENT_POST,
    EVENT_PRE,
    TOOL_LN_CONTEXT,
    TOOL_RECORD,
)
from lncontextservice.hooks.reminder_policy import ReminderPolicy
from lncontextservice.caller_names import AGENT_KEY_INFIX

# 귀속의 갈래.
ROUTE_MAIN = "main"  # 부모(주 스레드)의 칸 — 지금까지의 계수 그대로
ROUTE_AGENT_ROW = "agent_row"  # 하위 에이전트 자신의 칸 — 준비 정책 판정용
ROUTE_SKIP = "skip"  # 칸도 서버도 건드리지 않는다
ROUTE_END = "end"  # 하위 에이전트 종료 — 부모 칸에 맡긴 결과 표식, 그 에이전트 칸 지움
ROUTE_LAUNCH = "launch"  # 하위 에이전트 시작 — 부모 칸의 띄운 목록에 그 id

# 건너뛴 사건의 판정.
DECISION_SUBAGENT = "subagent"
# 에이전트 식별 없이 온 하위 에이전트 시작·종료(옛 호스트) — 어느 칸인지 모른다.
DECISION_SUBAGENT_UNATTRIBUTED = "subagent_unattributed"

# 하위 에이전트 칸 키의 접합부 ``claude:<session>/agent:<agent_id>`` 는 AGENT_KEY_INFIX 다(lncontextservice.caller_names).

# 띄운 목록에 오르는 agent_id 한 줄의 길이 상한 — 칸 파일과 서버가 같은 상한으로 받는다.
MAX_AGENT_ID_CHARS = 256
# 부모 칸의 하위 에이전트 생애 사건 — 식별 없이는 어느 에이전트인지 모른다.
_LIFECYCLE_EVENTS = frozenset({EVENT_END, EVENT_LAUNCH})


def agent_rows_kept(policy: ReminderPolicy) -> bool:
    """하위 에이전트 칸을 두나 — 준비 정책이 켜져 있을 때만."""
    return policy.preparation != "off"


def agent_row_key(session: str, agent: str) -> str:
    """부모 세션 키 *session* 아래 하위 에이전트 *agent* 의 칸 키."""
    return f"{session}{AGENT_KEY_INFIX}{agent}"


def is_agent_row_key(key: str) -> bool:
    return AGENT_KEY_INFIX in key


def route(
    event: str,
    agent: Optional[str],
    kind: str,
    writing: bool,
    policy: Optional[ReminderPolicy],
) -> str:
    """정규화 사건 하나의 귀속.

    *agent* 는 호스트가 준 하위 에이전트 식별(없으면 ``None`` — 주 스레드, ``--agent``
    로 띄운 주 스레드 포함). *policy* 가 ``None`` 이면 이 자리는 정책을 모른다
    (:func:`agent_rows_kept` 가 정책을 아는 자리에서 같은 판정을 한다).

    - 주 스레드: 식별 없는 하위 에이전트 시작·종료(``launch``·``end``)는 건너뛰고,
      나머지는 부모 칸.
    - 하위 에이전트: 시작·종료는 정책과 무관하게 ``launch``(부모 칸의 띄운 목록)·
      ``end``(부모 칸의 맡긴 결과 표식)다. Stop·세션 시작은 건너뛴다(부모 칸에 손대지
      않는다). ln-context 도구와 실행 전 쓰기만 정책이 켜져 있을 때 제 칸으로 간다. 그 밖의
      tool call 은 건너뛴다.
    """
    if agent is None:
        return ROUTE_SKIP if event in _LIFECYCLE_EVENTS else ROUTE_MAIN
    if event == EVENT_END:
        return ROUTE_END
    if event == EVENT_LAUNCH:
        return ROUTE_LAUNCH
    kept = policy is None or agent_rows_kept(policy)
    if event not in {EVENT_PRE, EVENT_POST}:
        return ROUTE_SKIP
    preparing = kind in {TOOL_LN_CONTEXT, TOOL_RECORD} or (
        event == EVENT_PRE and writing
    )
    return ROUTE_AGENT_ROW if preparing and kept else ROUTE_SKIP


def skip_decision(event: str, agent: Optional[str]) -> str:
    """건너뛴 사건의 판정 — 식별 없는 하위 에이전트 시작·종료만 따로 부른다."""
    if agent is None and event in _LIFECYCLE_EVENTS:
        return DECISION_SUBAGENT_UNATTRIBUTED
    return DECISION_SUBAGENT


__all__ = [
    "MAX_AGENT_ID_CHARS",
    "DECISION_SUBAGENT",
    "DECISION_SUBAGENT_UNATTRIBUTED",
    "ROUTE_AGENT_ROW",
    "ROUTE_END",
    "ROUTE_LAUNCH",
    "ROUTE_MAIN",
    "ROUTE_SKIP",
    "agent_row_key",
    "agent_rows_kept",
    "is_agent_row_key",
    "route",
    "skip_decision",
]
