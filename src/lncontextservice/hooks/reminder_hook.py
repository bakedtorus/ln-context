"""명령 훅의 상기 봉투 어댑터 — 원문 없는 진단·exit 0.

호스트 사건을 정규화 사건으로 옮긴다: SessionStart → start, PreToolUse → pre,
PostToolUse·PostToolUseFailure → post, Stop → stop, Interrupt·StopFailure → 중단된
stop(칸을 건드리지 않는다), SubagentStart → launch, SubagentStop → end. 그다음 귀속
(:func:`~lncontextservice.hooks.reminder_attribution.route`)을 한 번 묻는다: 부모 칸·하위
에이전트 칸·건너뜀·시작·종료. 하위 에이전트(``agent_id`` 가 있는 사건)의 tool call·Stop 은
부모 칸에 손대지 않는다 — 맡긴 일의 기록 책임은 부모에게 남는다. 그 책임이
생기는 순간은 결과의 도착이다. 그런데 호스트는 시작 없이 내부 에이전트
(데스크톱 턴 끝·/compact)의 SubagentStop 도 보낸다 — 그래서 도착의 근거는 부모 세션에 온
SubagentStart 의 agent_id 다. Claude Code 와 Codex 는 둘 다 SubagentStart 에
그 하위 에이전트의 ``agent_id`` 와 부모의 ``session_id`` 를 싣는다. 시작은 그 id 를 부모 칸의
띄운 목록에 올리고, 그 id 의 SubagentStop 이 미기록 표식을 세운다. 시작이 오지 않은 id 의
SubagentStop 은 에이전트 칸만 지우고 일지에 그 ``agent_type`` 과 함께 남는다. 중첩 위임의
손자도 부모 ``session_id`` 로 시작·종료를 보내므로 부모 표식을 세운다 — 구별할 칸이 없는
알려진 한계다. 세션 키는 호스트 이름공간을 단 키다.

"""

from __future__ import annotations

import json
import logging
import sys

from lncontextservice.hooks.documentation_reminder import (
    DECISION_PREPARATION_UNAVAILABLE,
    DECISION_PREPARE_REQUIRED,
    DECISION_UNIDENTIFIED,
    EVENT_END,
    EVENT_LAUNCH,
    EVENT_POST,
    EVENT_PRE,
    EVENT_START,
    EVENT_STOP,
    NOTICE_KEYS,
    TOOL_LN_CONTEXT,
    TOOL_OTHER,
    TOOL_RECORD,
)
from lnportableio.file_lock import reconfigure_stdio_utf8
from lncontextservice.hooks import reminder_attribution
from lncontextservice.hooks.hook_journal import HookJournal
from lncontextservice.hooks.hook_payload import HookPayload
from lncontextservice.hooks.hook_site import HookSite, site_from_payload_cwd
from lncontextservice.hooks.reminder_attribution import (
    DECISION_SUBAGENT_UNATTRIBUTED,
    ROUTE_SKIP,
)
from lncontext.interface_text import text
from lncontextservice.hooks.reminder_tools import record_name, record_outcome, write_intent
from lncontextservice.surface.session_state import SessionKey

logger = logging.getLogger(__name__)

TOOL_EVENTS = {"PreToolUse": EVENT_PRE, "PostToolUse": EVENT_POST,
               "PostToolUseFailure": EVENT_POST}
INTERRUPTED_STOPS = frozenset({"Interrupt", "StopFailure"})
# 하위 에이전트의 생애 사건 — 부모 세션에 오는 시작과 종료.
SUBAGENT_EVENTS = {"SubagentStart": EVENT_LAUNCH, "SubagentStop": EVENT_END}


def tool_kind(payload: HookPayload) -> str:
    """ln-context 기능 접근인가, 확정된 기록인가 — 기록은 실행 뒤의 응답만 입증한다."""
    tool = payload.tool_name()
    if not record_name(tool):
        return TOOL_OTHER
    # 응답 칸의 값을 그대로 넘긴다 — 판정이 문자열·봉투·내용 블록 열을 벗긴다.
    if payload.event() == "PostToolUse" and record_outcome(
        tool, payload.tool_response_value()
    ) == "record":
        return TOOL_RECORD
    return TOOL_LN_CONTEXT


def notice_of(decision: str) -> str | None:
    """재촉 판정의 문면 — 둘이 겹치면 한 재촉으로 잇는다."""
    keys = NOTICE_KEYS.get(decision)
    if keys is None:
        return None
    return "\n\n".join(text(key) for key in keys)


def _session_of(site: HookSite, host: str) -> str:
    """이름공간을 단 세션 키 — 자리가 이름공간을 모르면 이 엔트리의 호스트가 단다."""
    key = site.session()
    if key.session_id and not key.namespace:
        key = SessionKey(host, key.session_id)
    return key.text() if key.is_known() else ""


def _note(site: HookSite, host: str, session: str, event: str,
          decision: str, detail: str = "", agent: str | None = None,
          extra: dict[str, object] | None = None) -> None:
    note: dict[str, object] = {"host": host, "session": session, "event": event,
                               "decision": decision}
    if agent is not None:
        note["agent"] = agent
    if extra:
        note.update(extra)
    if detail:
        note["detail"] = detail
    site.journal("documentation_reminder").note(json.dumps(note))


def _note_unattributed(site: HookSite, host: str, session: str, event: str) -> None:
    """식별 없는 하위 에이전트 종료 — 세션마다 한 번 error 로 남긴다(원문 없음).

    «한 번»의 기억은 일지의 현재 블록이다: 같은 세션의 같은 판정이 이미 적혀 있으면
    다시 적지 않는다. 블록이 넘어가면 다시 한 번 적힌다.
    """
    journal = site.journal("documentation_reminder")
    log = journal.log()
    current = log.current_block() if log is not None else None
    if log is not None and current is not None:
        for line in log.block_lines(current):
            try:
                note = json.loads(json.loads(line).get("note", ""))
            except (ValueError, TypeError, AttributeError):
                continue
            if (isinstance(note, dict) and note.get("session") == session
                    and note.get("decision") == DECISION_SUBAGENT_UNATTRIBUTED):
                return
    logger.error(
        "a subagent %s arrived without agent_id (host %s) — it cannot be attributed "
        "to a subagent row; old hosts count subagent tool calls on the parent",
        "start" if event == "SubagentStart" else "stop", host,
    )
    journal.note(json.dumps({
        "host": host, "session": session, "event": event,
        "decision": DECISION_SUBAGENT_UNATTRIBUTED, "level": "error",
    }))


def start_session(host: str, site: HookSite, payload: HookPayload) -> str:
    """세션 시작 — 그 세션의 칸을 되돌린다. 실패는 일지에 남기고 시작을 막지 않는다.

    같은 일지 줄에 실효 정책과 각 값의 층을 싣는다. 정책 파일이 틀렸으면 그 사유를 error 로 띄우고 같은 줄에 싣는다
    (시작은 막지 않는다).
    """
    session = _session_of(site, host)
    try:
        answer = site.reminder_state().apply(session, EVENT_START)
        decision, detail = answer.decision, answer.note
    except Exception as error:  # noqa: BLE001 — 세션 시작의 공급이 이 실패에 걸리지 않는다.
        decision, detail = "state_unavailable", type(error).__name__
    extra: dict[str, object] = {}
    try:
        extra["policy"] = site.reminder_policy().effective()
    except ValueError as broken:
        logger.error("reminder policy unreadable at session start — %s", broken)
        extra["policy_error"] = str(broken)
    _note(site, host, session, payload.event() or "SessionStart", decision, detail,
          extra=extra)
    return decision


def apply_state(
    host: str, site: HookSite, payload: HookPayload,
    timeout_seconds: float | None = None,
) -> str | None:
    """상기 상태 갱신만 — 판정 문자열을 돌려주고 출력은 짓지 않는다.

    통합 PostToolUse 진입점이 이 함수만 부른다: 그 이벤트에서는 상기 JSON 을
    내지 않으므로 출력 조립이 필요 없다. ``timeout_seconds`` 는 상태
    파일 잠금의 시한이다. 귀속이 건너뜀이면 칸을 건드리지 않는다.
    """
    event = payload.event()
    if event in TOOL_EVENTS:
        normalized = TOOL_EVENTS[event]
    elif event == "Stop" or event in INTERRUPTED_STOPS:
        normalized = EVENT_STOP
    elif event in SUBAGENT_EVENTS:
        normalized = SUBAGENT_EVENTS[event]
    else:
        return None
    session = _session_of(site, host)
    agent = payload.agent()
    state = site.reminder_state()
    policy = site.reminder_policy()
    kind = tool_kind(payload)
    writing = write_intent(payload.tool_name(), payload.tool_input())
    route = reminder_attribution.route(
        normalized, agent, kind, writing, policy,
    )
    if route == ROUTE_SKIP:
        decision = reminder_attribution.skip_decision(normalized, agent)
        if decision == DECISION_SUBAGENT_UNATTRIBUTED:
            _note_unattributed(site, host, session, event)
        else:
            _note(site, host, session, event, decision, agent=agent)
        return decision
    row_agent = None if route == reminder_attribution.ROUTE_MAIN else agent
    write_pre = normalized == EVENT_PRE and writing and kind == TOOL_OTHER
    # 준비 정책이 켜진 쓰기는 세션 칸을 읽거나 적지 못하면 허용하지 않는다.
    gated = write_pre and policy.preparation != "off"
    detail = ""
    try:
        if normalized in {EVENT_PRE, EVENT_POST, EVENT_END, EVENT_LAUNCH}:
            answer = state.apply(
                session, normalized, tool=kind, writing=writing,
                policy=policy, timeout_seconds=timeout_seconds, agent=row_agent,
                # 이 진입점의 종료는 시작이 온 id 의 것일 때만 도착이다.
                launch_grounded=True,
            )
        else:
            answer = state.apply(
                session, EVENT_STOP,
                active=payload.boolean("stop_hook_active"),
                interrupted=event in INTERRUPTED_STOPS,
                policy=policy, timeout_seconds=timeout_seconds,
            )
        result, detail = answer.decision, answer.note
    except Exception as error:
        if not gated:
            raise
        result, detail = DECISION_PREPARATION_UNAVAILABLE, type(error).__name__
    if gated and result == DECISION_UNIDENTIFIED:
        # 세션 키가 없으면 칸을 읽을 수 없다 — 정책이 켜진 쓰기는 판정 불능이다.
        result = DECISION_PREPARATION_UNAVAILABLE
    extra: dict[str, object] = {}
    if normalized in {EVENT_END, EVENT_LAUNCH}:
        # 관측만 — 빈 agent_type 은 판정 근거가 아니다.
        extra["agent_type"] = payload.agent_type()
    _note(site, host, session, event, result, detail, agent=row_agent, extra=extra)
    return result


# 서버가 호출자 key 를 짓는 호스트 — SubagentStop 이 그 에이전트
# 칸을 지운다. 그중 PreToolUse 로 호출자를 적는 것은 Claude Code 뿐이다(Codex 는 서버가
# 요청 ``_meta`` 로 정한다).
_RECORDING_HOST = "claude"
_FORGETTING_HOSTS = frozenset({"claude", "codex"})


def attribute_call(host: str, site: HookSite, payload: HookPayload) -> str | None:
    """호출 귀속 seam — Claude Code 의 ln-context 호출 전마다 호출자를 적는다.

    PreToolUse 는 tool_use_id 와 (서브에이전트면) agent_id 를 싣는다. 서버는 MCP 요청
    ``_meta`` 의 toolUseId 로 이 기록을 찾는다. Codex 는 적지 않는다 — 서버가 요청
    ``_meta`` 의 sessionId·threadId 로 정하고, tool_use_id(= 요청의 callId)는 진단 로그에만
    남긴다. SubagentStop 은 Claude·Codex 둘 다 그 에이전트 칸을 지운다. 실패는 호출을 막지 않고 error 로
    남는다 — 그 호출은 서버에서 귀속 미확인 고지로 드러난다. 적은 호출자 key 를 답한다.
    """
    if host not in _FORGETTING_HOSTS:
        return None
    event = payload.event()
    try:
        if event == "PreToolUse" and record_name(payload.tool_name()):
            if host == _RECORDING_HOST:
                return site.record_call_attribution(payload.tool_use(), payload.agent())
            logger.debug(
                "%s tool use %r (agent %r) — not recorded; the server attributes it from "
                "the request _meta (callId is this tool_use_id)",
                host, payload.tool_use(), payload.agent(),
            )
            return None
        if event == "SubagentStop":
            agent = payload.agent()
            if agent:
                site.forget_caller(agent)
    except Exception as failed:  # noqa: BLE001 — 훅 경계: 호출을 막지 않고 드러낸다.
        logger.error(
            "call attribution failed at %s (tool use %r) — %s", event, payload.tool_use(), failed,
        )
        site.journal("documentation_reminder").note(json.dumps({
            "host": host, "event": event, "decision": "attribution_failed",
            "detail": type(failed).__name__, "level": "error",
        }))
    return None


def handle(host: str, site: HookSite, payload: HookPayload) -> dict[str, object] | None:
    """상태 갱신 뒤 호스트 봉투 — 옛 단독 진입점과 Pre/Stop 이벤트가 쓴다."""
    attribute_call(host, site, payload)
    result = apply_state(host, site, payload)
    if result is None:
        return None
    event = payload.event()
    policy = site.reminder_policy()
    if result in {DECISION_PREPARE_REQUIRED, DECISION_PREPARATION_UNAVAILABLE}:
        return {
            "hookSpecificOutput": {
                "hookEventName": event,
                "permissionDecision": "deny",
                "permissionDecisionReason": text(
                    "hook.preparation.unavailable"
                    if result == DECISION_PREPARATION_UNAVAILABLE
                    else "hook.preparation." + policy.preparation
                ),
            }
        }
    notice = notice_of(result)
    if notice is None:
        return None
    if host == "codex":
        return {"decision": "block", "reason": notice}
    return {"hookSpecificOutput": {"hookEventName": event, "additionalContext": notice}}


def main(host: str, raw: str | None = None, *, default_shell: str = "") -> int:
    journal = HookJournal.beside(None, "documentation_reminder")
    if raw is None:
        reconfigure_stdio_utf8()  # 실 stdin/stdout 만 — 시험 주입은 건드리지 않는다.
    try:
        payload = HookPayload.parse(sys.stdin.read() if raw is None else raw)
        if host == "codex":
            # 셸이 빠진 Codex Bash/exec_command 에 배포의 방언을 채운다.
            payload = payload.with_default_shell(default_shell)
        # Missing cwd must not accidentally attach the process's project.
        if not payload.cwd():
            journal.note("unidentified: missing cwd")
            return 0
        site = site_from_payload_cwd(payload.cwd(), payload.session(), namespace=host)
        if site is None:
            return 0
        journal = site.journal("documentation_reminder")
        output = handle(host, site, payload)
        if output is not None:
            print(json.dumps(output, ensure_ascii=False))
            journal.note("notice_output_attempted")
    except Exception as error:
        journal.note(f"state_unavailable: {type(error).__name__}")
    return 0
