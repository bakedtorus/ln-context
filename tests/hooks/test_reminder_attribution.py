"""상기 사건의 귀속과 맡긴 결과의 재촉 — 실 저장소 옆 파일과 실 훅 진입점으로.

맡긴 일의 기록 책임은 부모에게 남는다. 과녁: 1) 하위 에이전트의 tool call
은 부모 계수를 올리지도 되돌리지도 않는다 2) 하위 에이전트의 Stop 은 부모 칸에 손대지
않고, SubagentStop(``end``)은 그 에이전트 칸만 지운다 3) 준비 정책이 꺼져 있으면 하위
에이전트 칸이 생기지 않고, 켜져 있으면 쓰기를 그 에이전트 자신의 표식으로 판정한다
4) 부모가 일을 맡기면 기록 전까지 Stop 이 문턱과 무관하게 재촉하고, 계수 재촉과 겹치면
한 재촉이다 5) 식별 없는 SubagentStop 은 세션마다 한 번 error 로 남는다 6) ``--agent``
주 스레드는 주 스레드다 7) 칸 상한은 하위 에이전트 칸부터 버린다 8) 결과의 도착은 부모
세션에 온 SubagentStart(``launch``)에 근거한다 — 그 id 의 SubagentStop 만 표식을 세우고, 시작
없이 온 id 의 종료는 표식 없이 일지에만 남는다. 부모의 Agent·Task 응답은 근거가 아니다.
실 probe payload 의 재생은 :mod:`test_subagent_start_grounding` 이 맡는다.
"""

from __future__ import annotations

import io
import json
import logging
from contextlib import redirect_stdout
from pathlib import Path
from typing import Any, Iterator, Optional

import pytest
from hook_stage import HookStage

from lncontextservice.hooks import post_tool_dispatch, reminder_hook, reminder_state_file, session_start
from lncontextservice.hooks.documentation_reminder import (
    EVENT_END,
    EVENT_LAUNCH,
    EVENT_POST,
    EVENT_PRE,
    EVENT_START,
    EVENT_STOP,
    TOOL_LN_CONTEXT,
    TOOL_OTHER,
    TOOL_RECORD,
)
from lncontextservice.hooks.reminder_attribution import (
    DECISION_SUBAGENT,
    DECISION_SUBAGENT_UNATTRIBUTED,
    ROUTE_AGENT_ROW,
    ROUTE_END,
    ROUTE_LAUNCH,
    ROUTE_MAIN,
    ROUTE_SKIP,
    agent_row_key,
    route,
    skip_decision,
)
from lncontextservice.hooks.reminder_policy import ReminderPolicy
from lncontextservice.hooks.reminder_state_file import ReminderStateFile
from lncontext.interface_text import text

SESSION = "session-1"
PARENT = f"claude:{SESSION}"
DOCUMENTATION = text("hook.documentation_reminder")
DELEGATION = text("hook.delegation_reminder")
LOOKUP_TOOL = "mcp__ln-context__get_nodes"
COMMIT_TOOL = "mcp__ln_context__commit_draft"
COMMITTED = {"ok": True, "result": {"node_no": 12}}
LOOKED_UP = {"ok": True, "result": {}}

# 부모의 Agent 실행 뒤 응답 — 배경·전경 실행의 raw 꼴. 근거가 아니다.
BACKGROUND_RESPONSE = {
    "isAsync": True, "status": "async_launched", "agentId": "aaf46708621ceb3a0",
    "description": "Probe background delegation",
}
FOREGROUND_RESPONSE = {
    "status": "completed", "agentId": "aca8095e63bb16502", "agentType": "general-purpose",
    "content": [{"type": "text", "text": "ECHO stage_tag=sub parent_no=2"}],
}
# 데스크톱이 매 Stop 뒤에 보내는 내부 에이전트의 SubagentStop — 빈 agent_type.
INTERNAL_AGENT = "a7059153d512a67aa"


@pytest.fixture()
def stage(tmp_path: Path) -> Iterator[HookStage]:
    built = HookStage(tmp_path / "project")
    try:
        yield built
    finally:
        built.close()


def _policy(stage: HookStage, **values: Any) -> None:
    (stage.store_dir / "reminder_policy.json").write_text(json.dumps(values), encoding="utf-8")


def _rows(stage: HookStage) -> dict[str, Any]:
    path = stage.store_dir / "reminder_state.json"
    return json.loads(path.read_text(encoding="utf-8"))["sessions"] if path.exists() else {}


def _notes(stage: HookStage) -> list[dict[str, Any]]:
    """상기 일지의 판정 note 들."""
    found = []
    for line in stage.journal_text().splitlines():
        try:
            note = json.loads(json.loads(line).get("note", ""))
        except ValueError:
            continue
        if isinstance(note, dict) and "decision" in note:
            found.append(note)
    return found


def _decisions(stage: HookStage) -> list[str]:
    """상기 일지의 판정들(원문 줄의 note 를 푼다)."""
    found = []
    for line in stage.journal_text().splitlines():
        try:
            note = json.loads(json.loads(line).get("note", ""))
        except ValueError:
            continue  # 판정 아닌 일지 줄(문장 note)
        if isinstance(note, dict) and "decision" in note:
            found.append(str(note["decision"]))
    return found


def _hook(stage: HookStage, event: str, **fields: Any) -> Optional[dict]:
    fields.setdefault("session_id", SESSION)
    out = io.StringIO()
    with redirect_stdout(out):
        assert reminder_hook.main("claude", stage.payload(hook_event_name=event, **fields)) == 0
    raw = out.getvalue().strip()
    return json.loads(raw) if raw else None


def _post(stage: HookStage, tool: str = "Grep", **fields: Any) -> None:
    fields.setdefault("session_id", SESSION)
    fields.setdefault("tool_input", {"pattern": "x"})
    fields.setdefault("tool_response", {"ok": True})
    out = io.StringIO()
    with redirect_stdout(out):
        post_tool_dispatch.dispatch(
            "claude",
            stage.payload(hook_event_name="PostToolUse", tool_name=tool,
                          tool_use_id="call", **fields),
        )
    assert out.getvalue() == ""


def _stop(stage: HookStage, **fields: Any) -> Optional[str]:
    fields.setdefault("stop_hook_active", False)
    output = _hook(stage, "Stop", **fields)
    if output is None:
        return None
    return str(output["hookSpecificOutput"]["additionalContext"])


def _write(stage: HookStage, **fields: Any) -> Optional[str]:
    """실행 전 쓰기 — 막혔으면 그 사유, 아니면 ``None``."""
    output = _hook(stage, "PreToolUse", tool_name="Write", tool_use_id="w",
                   tool_input={"file_path": "x.md"}, **fields)
    if output is None:
        return None
    decision = output["hookSpecificOutput"]
    assert decision["permissionDecision"] == "deny"
    return str(decision["permissionDecisionReason"])


# ------------------------------------------------------------------ 순수 귀속


ON = ReminderPolicy(preparation="lookup")
OFF = ReminderPolicy()


@pytest.mark.parametrize(
    ("event", "agent", "kind", "writing", "policy", "expected"),
    [
        (EVENT_POST, None, TOOL_OTHER, False, OFF, ROUTE_MAIN),
        (EVENT_STOP, None, TOOL_OTHER, False, OFF, ROUTE_MAIN),
        (EVENT_START, None, TOOL_OTHER, False, OFF, ROUTE_MAIN),
        (EVENT_END, None, TOOL_OTHER, False, ON, ROUTE_SKIP),
        (EVENT_POST, "a", TOOL_OTHER, False, ON, ROUTE_SKIP),
        (EVENT_PRE, "a", TOOL_OTHER, False, ON, ROUTE_SKIP),
        (EVENT_STOP, "a", TOOL_OTHER, False, ON, ROUTE_SKIP),
        (EVENT_START, "a", TOOL_OTHER, False, ON, ROUTE_SKIP),
        (EVENT_PRE, "a", TOOL_OTHER, True, ON, ROUTE_AGENT_ROW),
        (EVENT_POST, "a", TOOL_OTHER, True, ON, ROUTE_SKIP),
        (EVENT_POST, "a", TOOL_LN_CONTEXT, False, ON, ROUTE_AGENT_ROW),
        (EVENT_POST, "a", TOOL_RECORD, False, ON, ROUTE_AGENT_ROW),
        (EVENT_PRE, "a", TOOL_LN_CONTEXT, False, ON, ROUTE_AGENT_ROW),
        (EVENT_PRE, "a", TOOL_OTHER, True, OFF, ROUTE_SKIP),
        (EVENT_POST, "a", TOOL_RECORD, False, OFF, ROUTE_SKIP),
        (EVENT_END, "a", TOOL_OTHER, False, ON, ROUTE_END),
        (EVENT_END, "a", TOOL_OTHER, False, OFF, ROUTE_END),  # 표식은 정책과 무관
        # 정책을 모르는 자리 — 아는 자리가 같은 규칙으로 가린다.
        (EVENT_POST, "a", TOOL_RECORD, False, None, ROUTE_AGENT_ROW),
        (EVENT_END, "a", TOOL_OTHER, False, None, ROUTE_END),
        (EVENT_POST, "a", TOOL_OTHER, False, None, ROUTE_SKIP),
        # 시작도 정책과 무관하게 부모 칸의 띄운 목록으로 — 식별 없으면 건너뛴다.
        (EVENT_LAUNCH, "a", TOOL_OTHER, False, ON, ROUTE_LAUNCH),
        (EVENT_LAUNCH, "a", TOOL_OTHER, False, OFF, ROUTE_LAUNCH),
        (EVENT_LAUNCH, "a", TOOL_OTHER, False, None, ROUTE_LAUNCH),
        (EVENT_LAUNCH, None, TOOL_OTHER, False, OFF, ROUTE_SKIP),
    ],
)
def test_route_table(event, agent, kind, writing, policy, expected) -> None:
    assert route(event, agent, kind, writing, policy) == expected


def test_skip_decision_names_the_unattributed_end() -> None:
    assert skip_decision(EVENT_END, None) == DECISION_SUBAGENT_UNATTRIBUTED
    assert skip_decision(EVENT_LAUNCH, None) == DECISION_SUBAGENT_UNATTRIBUTED
    assert skip_decision(EVENT_END, "a") == DECISION_SUBAGENT
    assert skip_decision(EVENT_POST, "a") == DECISION_SUBAGENT


# ------------------------------------------------------------------ 부모 계수


def test_subagent_tool_calls_do_not_count_on_the_parent(stage: HookStage) -> None:
    _policy(stage)  # 기본 문턱 다섯
    for _ in range(2):
        _post(stage)
    for _ in range(10):
        _post(stage, agent_id="child", agent_type="Explore")
    assert _stop(stage) is None
    assert set(_rows(stage)) == {PARENT}
    assert _rows(stage)[PARENT]["tool_calls"] == 2
    for _ in range(3):
        _post(stage)
    assert _stop(stage) == DOCUMENTATION


def test_a_subagent_record_does_not_touch_the_parent_row(stage: HookStage) -> None:
    _policy(stage, preparation="lookup")
    for _ in range(5):
        _post(stage)
    before = _rows(stage)[PARENT]
    _post(stage, LOOKUP_TOOL, agent_id="child", tool_response=LOOKED_UP)
    _post(stage, COMMIT_TOOL, agent_id="child", tool_response=COMMITTED)
    parent = _rows(stage)[PARENT]
    assert parent == before
    assert parent["tool_calls"] == 5 and not parent["looked_up"] and not parent["recorded"]
    assert _write(stage) == text("hook.preparation.lookup")  # 부모 쓰기는 여전히 막힌다
    assert _stop(stage) == DOCUMENTATION


def test_a_subagent_stop_leaves_the_parent_row(stage: HookStage) -> None:
    _policy(stage)
    for _ in range(5):
        _post(stage)
    path = stage.store_dir / "reminder_state.json"
    before = path.read_bytes()
    assert _stop(stage, agent_id="child") is None
    assert _hook(stage, "StopFailure", agent_id="child") is None
    assert path.read_bytes() == before
    assert _stop(stage) == DOCUMENTATION


def test_a_main_thread_run_with_agent_counts_as_main(stage: HookStage) -> None:
    """``agent_type`` 만 있고 ``agent_id`` 가 없으면 ``--agent`` 로 띄운 주 스레드다."""
    _policy(stage)
    for _ in range(5):
        _post(stage, agent_type="security-reviewer")
    assert _stop(stage, agent_type="security-reviewer") == DOCUMENTATION


# ------------------------------------------------------------------ 하위 에이전트 칸


def test_preparation_off_creates_no_agent_row(stage: HookStage) -> None:
    _policy(stage)
    _post(stage, LOOKUP_TOOL, agent_id="child", tool_response=LOOKED_UP)
    assert _write(stage, agent_id="child") is None
    assert _rows(stage) == {}
    assert "subagent" in _decisions(stage)
    _launch(stage)
    # 종료는 칸이 없어도 부모 칸에 맡긴 결과를 세운다 — 에이전트 칸은 여전히 없다.
    assert _hook(stage, "SubagentStop", agent_id="child", stop_hook_active=False) is None
    assert set(_rows(stage)) == {PARENT}
    assert _rows(stage)[PARENT]["delegated_unrecorded"] is True


def test_preparation_judges_each_subagent_by_its_own_lookup(stage: HookStage) -> None:
    _policy(stage, preparation="lookup")
    lookup = text("hook.preparation.lookup")
    assert _write(stage, agent_id="a") == lookup
    _post(stage, LOOKUP_TOOL, tool_response=LOOKED_UP)  # 부모의 조회
    assert _write(stage) is None
    assert _write(stage, agent_id="a") == lookup  # 부모 표식과 무관하다
    _post(stage, LOOKUP_TOOL, agent_id="a", tool_response=LOOKED_UP)
    assert _write(stage, agent_id="a") is None
    assert _write(stage, agent_id="b") == lookup
    assert agent_row_key(PARENT, "a") in _rows(stage)


def test_subagent_stop_ends_only_that_agent_row(stage: HookStage) -> None:
    _policy(stage, preparation="lookup")
    _post(stage, LOOKUP_TOOL, agent_id="a", tool_response=LOOKED_UP)
    _post(stage, LOOKUP_TOOL, agent_id="b", tool_response=LOOKED_UP)
    _launch(stage, "a")
    assert set(_rows(stage)) == {
        PARENT, agent_row_key(PARENT, "a"), agent_row_key(PARENT, "b"),
    }
    assert _hook(stage, "SubagentStop", agent_id="a", stop_hook_active=False) is None
    assert set(_rows(stage)) == {PARENT, agent_row_key(PARENT, "b")}
    assert _rows(stage)[PARENT]["tool_calls"] == 0  # 시작·종료는 부모 계수를 올리지 않는다
    assert "ended" in _decisions(stage)
    # 띄운 적 없는 b 의 종료도 그 에이전트 칸은 지운다 — 표식은 없다.
    assert _hook(stage, "SubagentStop", agent_id="b", stop_hook_active=False) is None
    assert set(_rows(stage)) == {PARENT}
    assert "ended_unregistered" in _decisions(stage)


def test_end_without_agent_is_refused_by_the_state_file(tmp_path: Path) -> None:
    """옛 판의 ``end``(hermes 요청 종료)는 새 뜻(맡긴 결과 도착)으로 읽히지 않는다."""
    state = ReminderStateFile(tmp_path / "reminder_state.json")
    with pytest.raises(ValueError):
        state.apply(PARENT, EVENT_END)
    with pytest.raises(ValueError):
        state.apply(PARENT, EVENT_LAUNCH)
    with pytest.raises(ValueError):
        state.apply(PARENT, EVENT_STOP, agent="a", active=False, policy=ON)


def test_unattributed_subagent_stop_is_an_error_once_per_session(
    stage: HookStage, caplog: pytest.LogCaptureFixture
) -> None:
    _policy(stage)
    _post(stage)
    with caplog.at_level(logging.ERROR, logger=reminder_hook.__name__):
        for _ in range(3):
            assert _hook(stage, "SubagentStop", stop_hook_active=False,
                         last_assistant_message="private-text") is None
        assert _hook(stage, "SubagentStop", session_id="session-2",
                     stop_hook_active=False) is None
    said = [one for one in caplog.records if "without agent_id" in one.getMessage()]
    assert len(said) == 2 and all(one.levelno == logging.ERROR for one in said)
    journal = stage.journal_text()
    assert journal.count(DECISION_SUBAGENT_UNATTRIBUTED) == 2
    assert "private-text" not in journal and "private-text" not in caplog.text
    assert _rows(stage)[PARENT]["tool_calls"] == 1  # 부모 칸은 그대로


def test_overflow_drops_agent_rows_before_main_rows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(reminder_state_file, "MAX_SESSIONS", 3)
    state = ReminderStateFile(tmp_path / "reminder_state.json")
    state.apply("claude:old", EVENT_POST, now=1.0)
    state.apply("claude:s", EVENT_POST, tool=TOOL_LN_CONTEXT, policy=ON, agent="a", now=5.0)
    state.apply("claude:s", EVENT_POST, tool=TOOL_LN_CONTEXT, policy=ON, agent="b", now=6.0)
    state.apply("claude:new", EVENT_POST, now=7.0)
    rows = json.loads(state.path.read_text(encoding="utf-8"))["sessions"]
    assert sorted(rows) == ["claude:new", "claude:old", "claude:s/agent:b"]
    state.apply("claude:newer", EVENT_POST, now=8.0)
    rows = json.loads(state.path.read_text(encoding="utf-8"))["sessions"]
    assert sorted(rows) == ["claude:new", "claude:newer", "claude:old"]


# ------------------------------------------------------------------ 맡긴 결과


def _launch(stage: HookStage, agent: str = "child", agent_type: str = "general-purpose") -> None:
    """하위 에이전트의 시작 — 부모 세션에 온 SubagentStart 가 그 id 를 띄운 목록에 올린다."""
    assert _hook(stage, "SubagentStart", agent_id=agent, agent_type=agent_type) is None


def _arrives(stage: HookStage, agent: str = "child", agent_type: str = "general-purpose") -> None:
    """하위 에이전트의 종료 — 시작이 온 id 이면 그 결과가 부모 세션에 도착한다."""
    assert _hook(stage, "SubagentStop", agent_id=agent, agent_type=agent_type,
                 stop_hook_active=False) is None


def _without_list(row: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in row.items()
            if key not in {"launched_agents", "updated_at"}}


def test_a_launch_registers_without_touching_counts_or_flags(stage: HookStage) -> None:
    """시작은 부모 칸의 띄운 목록에만 — 계수·조회·기록·미기록 표식은 그대로다."""
    _policy(stage)
    for _ in range(2):
        _post(stage)
    before = _rows(stage)[PARENT]
    _launch(stage)
    after = _rows(stage)[PARENT]
    assert after["launched_agents"] == ["child"]
    assert _without_list(after) == _without_list(before)
    (launched,) = [one for one in _notes(stage) if one["decision"] == "launched"]
    assert launched["agent"] == "child" and launched["agent_type"] == "general-purpose"
    # 같은 id 의 두 번째 시작은 무동작이다.
    path = stage.store_dir / "reminder_state.json"
    raw = path.read_bytes()
    _launch(stage)
    assert path.read_bytes() == raw


def test_a_launch_with_preparation_on_makes_no_agent_row(stage: HookStage) -> None:
    _policy(stage, preparation="lookup")
    _launch(stage)
    assert set(_rows(stage)) == {PARENT}


def test_the_parent_agent_response_no_longer_registers(stage: HookStage) -> None:
    """부모의 Agent·Task 응답의 agentId 는 근거가 아니다 — 시작 없는 종료는 표식이 없다."""
    _policy(stage)
    for response in (BACKGROUND_RESPONSE, FOREGROUND_RESPONSE):
        _post(stage, "Agent", tool_input={"prompt": "x"}, tool_response=response)
        assert _rows(stage)[PARENT]["launched_agents"] == []
        assert _rows(stage)[PARENT]["delegated_unrecorded"] is False
        _arrives(stage, str(response["agentId"]))
    assert _decisions(stage).count("ended_unregistered") == 2
    assert all("launched_agent" not in one for one in _notes(stage))


@pytest.mark.parametrize("order", ["start_stop_post", "start_post_stop", "post_start_stop"])
def test_a_delegation_reminds_once_whatever_the_response_order(
    stage: HookStage, order: str
) -> None:
    """전경은 종료가 부모 응답보다 먼저, 배경은 시작과 응답이 같은 밀리초에 온다."""
    _policy(stage)
    steps = {
        "start": lambda: _launch(stage, "a1"),
        "stop": lambda: _arrives(stage, "a1"),
        "post": lambda: _post(stage, "Agent", tool_input={"prompt": "x"},
                              tool_response={"status": "completed", "agentId": "a1"}),
    }
    for step in order.split("_"):
        steps[step]()
    assert _decisions(stage).count("ended") == 1
    assert _stop(stage) == DELEGATION
    assert _stop(stage) is None


@pytest.mark.parametrize("tool", ["Agent", "Task"])
def test_background_shape_reminds_after_the_result_arrives(stage: HookStage, tool: str) -> None:
    """배경 위임: 맡기는 도구의 실행 뒤는 출발 확인뿐 — 재촉은 결과 도착 뒤의 Stop 에."""
    _policy(stage)
    _launch(stage)
    _post(stage, tool, tool_input={"prompt": "x"}, tool_response=BACKGROUND_RESPONSE)
    assert _rows(stage)[PARENT]["delegated_unrecorded"] is False
    assert _rows(stage)[PARENT]["launched_agents"] == ["child"]
    assert _stop(stage) is None
    _post(stage, "Grep", agent_id="child")  # 자식의 일 — 부모 칸에 안 닿는다
    _arrives(stage)
    assert _rows(stage)[PARENT]["launched_agents"] == []
    assert _stop(stage) == DELEGATION
    assert _stop(stage) is None  # 표식은 재촉 한 번에 소비된다
    assert _rows(stage)[PARENT]["tool_calls"] == 1  # 계수 재촉의 문턱은 따로 선다


def test_a_second_end_for_the_same_id_is_ignored(stage: HookStage) -> None:
    """같은 배경 위임의 종료가 몇 초 뒤 한 번 더 온다 — 다시 세우지 않는다."""
    _policy(stage)
    _launch(stage, "aaf46708621ceb3a0")
    _arrives(stage, "aaf46708621ceb3a0")
    _arrives(stage, "aaf46708621ceb3a0")
    assert _decisions(stage)[-2:] == ["ended", "ended_unregistered"]
    assert _stop(stage) == DELEGATION
    _arrives(stage, "aaf46708621ceb3a0")  # 재촉이 표식을 소비한 뒤의 같은 id
    assert _stop(stage) is None


def test_an_internal_agent_stop_sets_no_flag_and_is_journaled(stage: HookStage) -> None:
    """시작 없이 온 내부 에이전트의 종료(빈 agent_type) — 표식 없이 일지에만."""
    _policy(stage)
    _post(stage)
    _arrives(stage, INTERNAL_AGENT, agent_type="")
    assert _rows(stage)[PARENT]["delegated_unrecorded"] is False
    assert _stop(stage) is None
    (ended,) = [one for one in _notes(stage) if one["decision"] == "ended_unregistered"]
    assert ended["agent"] == INTERNAL_AGENT and ended["agent_type"] == ""


def test_an_unattributed_subagent_start_is_skipped(stage: HookStage) -> None:
    _policy(stage)
    assert _hook(stage, "SubagentStart", agent_type="general-purpose") is None
    assert _rows(stage) == {}
    assert _decisions(stage) == [DECISION_SUBAGENT_UNATTRIBUTED]


def test_the_launched_list_survives_a_session_start(stage: HookStage) -> None:
    """압축·재개로 문맥이 다시 열려도 배경 자식은 돈다 — 목록은 세션 시작이 지우지 않는다."""
    _policy(stage)
    _launch(stage)
    _post(stage)
    with redirect_stdout(io.StringIO()):
        session_start.run_hook(
            session_start.HOOK_NAME, session_start.handle,
            stage.payload(hook_event_name="SessionStart", source="compact", session_id=SESSION),
            namespace="claude",
        )
    assert "reset" in _decisions(stage)
    assert _rows(stage)[PARENT]["launched_agents"] == ["child"]
    assert _rows(stage)[PARENT]["tool_calls"] == 0
    _arrives(stage)
    assert _stop(stage) == DELEGATION


def test_the_launched_list_drops_the_oldest_over_the_cap(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    from lncontextservice.hooks.documentation_reminder import MAX_LAUNCHED_AGENTS

    state = ReminderStateFile(tmp_path / "reminder_state.json")
    for number in range(MAX_LAUNCHED_AGENTS):
        state.apply(PARENT, EVENT_LAUNCH, agent=f"agent-{number}")
    with caplog.at_level(logging.ERROR, logger=reminder_state_file.__name__):
        answer = state.apply(PARENT, EVENT_LAUNCH, agent="agent-new")
    launched = json.loads(state.path.read_text(encoding="utf-8"))["sessions"][PARENT]["launched_agents"]
    assert len(launched) == MAX_LAUNCHED_AGENTS == 64
    assert launched[0] == "agent-1" and launched[-1] == "agent-new"
    said = [one for one in caplog.records if "launched subagent list over" in one.getMessage()]
    assert len(said) == 1 and said[0].levelno == logging.ERROR and "agent-0" in answer.note
    assert answer.decision == "launched"
    # 버린 id 의 종료는 도착이 아니다.
    assert state.apply(PARENT, EVENT_END, agent="agent-0", launch_grounded=True).decision == (
        "ended_unregistered"
    )
    assert state.apply(PARENT, EVENT_END, agent="agent-1", launch_grounded=True).decision == (
        "ended"
    )


def test_an_ungrounded_end_still_marks_the_parent(tmp_path: Path) -> None:
    """부모·자식 세션을 직접 말하는 자리(Hermes)는 시작 근거 없이 종료가 곧 도착이다."""
    state = ReminderStateFile(tmp_path / "reminder_state.json")
    assert state.apply(PARENT, EVENT_END, agent="child").decision == "ended"
    row = json.loads(state.path.read_text(encoding="utf-8"))["sessions"][PARENT]
    assert row["delegated_unrecorded"] is True


@pytest.mark.parametrize(
    ("extra", "event"),
    [
        ({}, EVENT_LAUNCH),
        ({"agent": "x" * 257}, EVENT_LAUNCH),
        # 걷힌 응답 근거의 칸은 이제 없는 인자다.
        ({"launched_agent": "a"}, EVENT_POST),
        ({"launch_completed": True}, EVENT_POST),
    ],
)
def test_a_misplaced_launch_is_refused(tmp_path: Path, extra, event) -> None:
    state = ReminderStateFile(tmp_path / "reminder_state.json")
    with pytest.raises((ValueError, TypeError)):
        state.apply(PARENT, event, policy=ON, **extra)
    assert not state.path.exists()


def test_a_parent_record_after_the_result_clears_it(stage: HookStage) -> None:
    _policy(stage)
    _launch(stage)
    _arrives(stage)
    _post(stage, COMMIT_TOOL, tool_response=COMMITTED)
    assert _stop(stage) is None


def test_a_record_before_the_result_does_not_cover_it(stage: HookStage) -> None:
    _policy(stage)
    _launch(stage)
    _post(stage, COMMIT_TOOL, tool_response=COMMITTED)
    _arrives(stage)
    assert _stop(stage) == DELEGATION


def test_a_parent_lookup_does_not_clear_the_delegation(stage: HookStage) -> None:
    _policy(stage)
    _launch(stage)
    _arrives(stage)
    _post(stage, LOOKUP_TOOL, tool_response=LOOKED_UP)
    assert _stop(stage) == DELEGATION


def test_a_subagent_record_does_not_clear_the_parent_delegation(stage: HookStage) -> None:
    _policy(stage, preparation="lookup")
    _post(stage, COMMIT_TOOL, agent_id="child", tool_response=COMMITTED)
    _launch(stage)
    _arrives(stage)
    assert _rows(stage)[PARENT]["delegated_unrecorded"] is True
    assert agent_row_key(PARENT, "child") not in _rows(stage)
    assert _stop(stage) == DELEGATION


def test_an_unattributed_subagent_stop_sets_no_flag(stage: HookStage) -> None:
    """식별 없는 종료는 옛 ``end`` 와 섞이지 않게 표식을 세우지 않는다(보고의 이견)."""
    _policy(stage)
    assert _hook(stage, "SubagentStop", stop_hook_active=False) is None
    assert _rows(stage) == {}
    assert _stop(stage) is None


def test_count_and_delegation_together_are_one_reminder(stage: HookStage) -> None:
    _policy(stage)
    for _ in range(5):
        _post(stage)
    _launch(stage)
    _arrives(stage)
    assert _stop(stage) == DOCUMENTATION + "\n\n" + DELEGATION
    assert _stop(stage) is None


def test_a_continuation_stop_keeps_the_delegation(stage: HookStage) -> None:
    _policy(stage)
    _launch(stage)
    _arrives(stage)
    assert _stop(stage, stop_hook_active=True) is None
    assert _stop(stage) == DELEGATION
