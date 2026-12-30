"""종료 상기의 순수 전이 — 세션 칸 하나의 계수 둘과 표식 셋, 띄운 하위 에이전트 목록.

파일도 호스트도 모른다. 운용 파일(:mod:`~lncontextservice.hooks.reminder_state_file`)이 세션
키마다 이 칸 하나를 들고, 사건 하나마다 여기의 함수 하나로 다음 칸과 판정을 얻는다.
내용 충분성은 모델이 판단한다 — 이 칸은 «기록하지 않은 채 진행한 tool call 이 있나»만
센다. 칸을 잃으면 잃는 것은 재촉 한 번이다.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Tuple

from lncontextservice.hooks.reminder_policy import POLICY_COUNT_MAX, ReminderPolicy

# 정규화 사건 — 호스트 봉투의 이름은 어댑터가 여기로 옮긴다.
EVENT_START = "start"  # 세션 시작 — 칸 전체를 되돌린다
EVENT_PRE = "pre"  # 실행 전 — 준비 정책만 본다
EVENT_POST = "post"  # 실행 뒤 — 계수와 표식을 옮긴다
EVENT_STOP = "stop"  # 정상 종료 판단
# 하위 에이전트 한 명의 종료 — 맡긴 결과가 부모 세션에 도착했다.
# 부모 칸에 맡긴 결과의 미기록 표식을 세우고 그 에이전트의 칸을 지운다. 옛 판의 같은
# 이름(hermes 의 요청 종료)과 섞이지 않게, 에이전트 식별 없는 ``end`` 는 칸 파일과 서버가
# 거절한다.
EVENT_END = "end"
# 하위 에이전트 한 명의 시작 — 부모 세션에 온 SubagentStart 다. 부모 칸의 띄운
# 목록에 그 id 를 올릴 뿐 계수·표식은 건드리지 않는다. ``end`` 와 같이 에이전트 식별 없는
# ``launch`` 는 칸 파일과 서버가 거절한다.
EVENT_LAUNCH = "launch"
EVENTS = frozenset({
    EVENT_START, EVENT_PRE, EVENT_POST, EVENT_STOP, EVENT_END, EVENT_LAUNCH,
})

# 도구 호출의 갈래 — ln-context 기능 접근인가, 그 가운데 확정된 기록인가.
TOOL_OTHER = "other"
TOOL_LN_CONTEXT = "ln_context"
TOOL_RECORD = "record"
TOOL_KINDS = frozenset({TOOL_OTHER, TOOL_LN_CONTEXT, TOOL_RECORD})

# 판정 어휘.
DECISION_RESET = "reset"
DECISION_ALLOWED = "allowed"
DECISION_PREPARE_REQUIRED = "prepare_required"
DECISION_COUNTED = "counted"
DECISION_CONSULTED = "consulted"
DECISION_RECORDED = "recorded"
DECISION_REMIND = "remind"
# 맡긴 결과를 기록하지 않은 채 멈췄다 — 계수 재촉 없이 / 계수 재촉과 함께.
DECISION_REMIND_DELEGATION = "remind_delegation"
DECISION_REMIND_WITH_DELEGATION = "remind_with_delegation"
# 도구 없는 대화가 문턱에 닿았다 — 미기록 결정을 기록하도록 상기한다.
DECISION_REMIND_CONVERSATION = "remind_conversation"
DECISION_QUIET = "quiet"
DECISION_CONTINUATION = "continuation"
DECISION_INTERRUPTED = "interrupted"
DECISION_UNIDENTIFIED = "unidentified"
# 정책이 켜진 쓰기인데 세션 칸을 읽거나 적지 못했다.
DECISION_PREPARATION_UNAVAILABLE = "preparation_unavailable"
# 하위 에이전트 칸을 지웠다.
DECISION_ENDED = "ended"
# 부모 세션에 시작이 오지 않은 agent_id 의 종료 — 칸만 지우고 부모 표식은 세우지 않는다.
DECISION_ENDED_UNREGISTERED = "ended_unregistered"
# 하위 에이전트의 시작을 부모 칸의 띄운 목록에 올렸다(이미 있으면 무동작).
DECISION_LAUNCHED = "launched"

# 재촉 판정 → 호스트에 낼 문면의 카탈로그 키(둘이면 한 재촉으로 잇는다).
NOTICE_KEYS = {
    DECISION_REMIND: ("hook.documentation_reminder",),
    DECISION_REMIND_CONVERSATION: ("hook.conversation_reminder",),
    DECISION_REMIND_DELEGATION: ("hook.delegation_reminder",),
    DECISION_REMIND_WITH_DELEGATION: (
        "hook.documentation_reminder", "hook.delegation_reminder",
    ),
}

# 계수의 상한 — 칸이 끝없이 자라지 않게. 정책이 이름할 수 있는 가장 큰 수까지다.
MAX_COUNT = POLICY_COUNT_MAX
# 부모 칸 하나가 드는 띄운 하위 에이전트 수의 상한 — 넘치면 가장 오래된 것부터 버린다.
MAX_LAUNCHED_AGENTS = 64


@dataclass(frozen=True)
class SessionCounts:
    """세션 칸 하나 — 마지막 초기화 이후의 tool call 수와 조용한 Stop 수, 세션 시작
    이후의 조회·기록 표식."""

    tool_calls: int = 0
    quiet_stops: int = 0
    looked_up: bool = False
    recorded: bool = False
    # 직전 Stop 이후 tool call 이 있었나 — ln-context 도구도 센다. 조용한 턴은 tool
    # call 이 아예 없는 턴이다; ln-context 호출이 계수를 되돌린 턴을
    # 조용한 턴으로 세지 않게 한다.
    tooled_since_stop: bool = False
    # 부모가 맡긴 일의 결과를 아직 기록하지 않았나 — 부모
    # 자신의 기록만 내리고 조회는 내리지 않는다. 정상 Stop 의 재촉이 소비한다.
    delegated_unrecorded: bool = False
    # 부모 세션에 시작(SubagentStart)이 왔고 아직 종료가 오지 않은 하위 에이전트의
    # agent_id — 오래된 것이 앞이다. 시작이 유일한 근거다: 호스트는 시작 없이
    # 내부 에이전트(데스크톱 턴 끝·/compact)의 SubagentStop 도 보낸다.
    launched_agents: Tuple[str, ...] = ()


def after_tool(counts: SessionCounts, kind: str) -> tuple[str, SessionCounts]:
    """tool call 한 번 — ln-context 접근이면 계수를 0으로, 아니면 앞 계수를 올린다.

    맡긴 결과의 미기록 표식은 기록만 내린다 — 조회는 맡긴 결과를 기록한 것이 아니다.

    """
    if kind == TOOL_OTHER:
        return DECISION_COUNTED, replace(
            counts,
            tool_calls=min(counts.tool_calls + 1, MAX_COUNT),
            quiet_stops=0,
            tooled_since_stop=True,
        )
    recorded = kind == TOOL_RECORD
    # 기록 성공은 조회 표식도 세운다.
    return (DECISION_RECORDED if recorded else DECISION_CONSULTED), SessionCounts(
        looked_up=True, recorded=counts.recorded or recorded, tooled_since_stop=True,
        delegated_unrecorded=counts.delegated_unrecorded and not recorded,
        launched_agents=counts.launched_agents,
    )


def after_launch(
    counts: SessionCounts, agent: str
) -> tuple[SessionCounts, Tuple[str, ...]]:
    """하위 에이전트 *agent* 가 시작했다(``launch``) — 다음 칸과 버린 id.

    실제 위임이면 종류(전경·배경·내장 타입·병렬)와 무관하게 같은 agent_id 의 시작이 종료보다
    먼저 온다. 그래서 시작은 그 id 를 띄운 목록에 올리기만 하고, 결과의 도착은 그 id 의
    종료가 세운다. 계수·조회·기록·미기록 표식은 건드리지 않는다. 이미 목록에 있는 id 는
    무동작이다. 목록이 :data:`MAX_LAUNCHED_AGENTS` 를 넘으면 가장 오래된 id 부터 버리고 버린
    id 를 돌려준다(부르는 쪽이 error 로 남긴다).
    """
    if agent in counts.launched_agents:
        return counts, ()
    launched = counts.launched_agents + (agent,)
    dropped = launched[:-MAX_LAUNCHED_AGENTS] if len(launched) > MAX_LAUNCHED_AGENTS else ()
    return replace(counts, launched_agents=launched[-MAX_LAUNCHED_AGENTS:]), dropped


def after_child_end(
    counts: SessionCounts, agent: str, *, grounded: bool
) -> tuple[bool, SessionCounts]:
    """하위 에이전트 *agent* 가 끝났다 — 맡긴 결과가 도착했나와 부모의 다음 칸.

    맡기는 도구의 실행 뒤가 아니라 자식의 종료가 기준이다: 배경 위임에서 그 실행 뒤는
    출발 확인뿐이고, 결과는 자식이 끝날 때 도착한다. *grounded* 이면 시작(``launch``)으로
    목록에 오른 id 의 종료만 도착이다 — 그 id 를 목록에서 지우므로 같은 id 의 두 번째 종료는
    다시 세우지 않는다. 목록에 없는 id(시작 없이 오는 데스크톱 내부 에이전트·/compact 의
    종료)는 도착이 아니고 칸은 그대로다. *grounded* 가 아니면(호스트가 부모·자식 세션을
    직접 말하는 자리 — Hermes) 종료가 곧 도착이다.

    알려진 한계: 중첩 위임의 손자도 부모의 session_id 로 시작·종료를 보내고
    위임자를 가리키는 칸이 없다. 그래서 손자도 목록에 올라 그 종료가 부모 표식을 세운다.
    구별 근거가 관측되기 전까지 그대로 둔다.
    """
    if not grounded:
        return True, replace(counts, delegated_unrecorded=True)
    if agent not in counts.launched_agents:
        return False, counts
    return True, replace(
        counts, delegated_unrecorded=True,
        launched_agents=tuple(one for one in counts.launched_agents if one != agent),
    )


def preparation(counts: SessionCounts, policy: ReminderPolicy, writing: bool) -> str:
    """ln-context 밖의 쓰기를 지금 허용하나 — 정책이 꺼져 있으면 표식을 안 본다."""
    if not writing or policy.preparation == "off":
        return DECISION_ALLOWED
    prepared = counts.recorded or (
        policy.preparation == "lookup" and counts.looked_up
    )
    return DECISION_ALLOWED if prepared else DECISION_PREPARE_REQUIRED


def after_stop(
    counts: SessionCounts,
    policy: ReminderPolicy,
    *,
    active: bool | None,
    interrupted: bool = False,
) -> tuple[str, SessionCounts]:
    """Stop 한 번 — 재촉을 낼지와 다음 칸.

    오류·중단, ``stop_hook_active`` 를 모르는 Stop, 재촉 뒤의 연장 Stop 은 칸을
    건드리지 않는다. 맡긴 결과의 미기록 표식이 서 있으면 계수와 무관하게 재촉하고
    (계수 재촉도 서면 한 재촉으로 잇는다) 표식을 내린다. 맡긴 일의 재촉만
    낸 Stop 은 계수를 되돌리지 않는다 — 계수 재촉의 문턱은 그대로 따로 선다.
    """
    if interrupted:
        return DECISION_INTERRUPTED, counts
    if active is None:
        return DECISION_UNIDENTIFIED, counts
    if active:
        return DECISION_CONTINUATION, counts
    # below-threshold calls survive Stop until lookup or a reminder.
    delegated = counts.delegated_unrecorded
    if counts.tool_calls >= policy.tool_calls_min:
        return (
            DECISION_REMIND_WITH_DELEGATION if delegated else DECISION_REMIND
        ), replace(
            counts, tool_calls=0, quiet_stops=0, tooled_since_stop=False,
            delegated_unrecorded=False,
        )
    if delegated:
        return DECISION_REMIND_DELEGATION, replace(
            counts, quiet_stops=0, tooled_since_stop=False, delegated_unrecorded=False
        )
    if counts.tooled_since_stop:
        # 이 턴에 ln-context 도구만 썼다 — 재촉할 것도, 조용한 턴도 아니다.
        return DECISION_QUIET, replace(counts, quiet_stops=0, tooled_since_stop=False)
    quiet = min(counts.quiet_stops + 1, MAX_COUNT)
    if policy.conversation_turns and quiet >= policy.conversation_turns:
        return DECISION_REMIND_CONVERSATION, replace(counts, quiet_stops=0)
    return DECISION_QUIET, replace(counts, quiet_stops=quiet)
