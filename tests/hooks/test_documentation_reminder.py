"""세션별 계수 상기 — 실 저장소 옆 파일과 실 훅 진입점으로.

과녁: 1) ln-context 밖의 tool call 뒤 Stop 은 한 번 재촉하고 두 호스트 봉투로 낸다
2) ln-context 접근은 계수를 0으로 되돌린다 3) 조용한 Stop 이 설정에 닿으면 대화의
미기록 결정을 기록하도록 한 번 상기한다 4) SessionStart 는 칸 전체를 되돌린다 5) 세션 키가 칸을 가른다 6) 준비 정책은
세션 시작 이후의 조회·기록 표식으로 판정하고, 칸을 못 읽으면 막는다 7) 옛 형식·깨진
파일은 한 번 크게 말하고 빈 상태에서 다시 시작한다 8) 칸 수 상한은 가장 오래된 칸을
버린다 9) 동시 Stop 은 한 번만 재촉한다 10) 파일에는 원문이 없다.
"""

from __future__ import annotations

import io
import json
import multiprocessing
import logging
from concurrent.futures import ProcessPoolExecutor
from contextlib import redirect_stdout
from pathlib import Path
from typing import Any, Iterator, Optional

import pytest
from hook_stage import HookStage

from lnportableio.file_lock import exclusive_file_lock
from lncontextservice.hooks import (
    codex_session_start,
    post_tool_dispatch,
    reminder_hook,
    reminder_state_file,
    session_start,
)
from lncontextservice.hooks.reminder_state_file import ReminderStateFile
from lncontext.interface_text import text

SESSION = "session-1"
DOCUMENTATION = text("hook.documentation_reminder")
CONVERSATION = text("hook.conversation_reminder")


@pytest.fixture()
def stage(tmp_path: Path) -> Iterator[HookStage]:
    built = HookStage(tmp_path / "project")
    _policy(built, tool_calls_min=1)  # Existing lifecycle checks use the explicit old threshold.
    try:
        yield built
    finally:
        built.close()


def _state_path(stage: HookStage) -> Path:
    return stage.store_dir / "reminder_state.json"


def _policy(stage: HookStage, **values: Any) -> None:
    (stage.store_dir / "reminder_policy.json").write_text(json.dumps(values), encoding="utf-8")


def _hook(stage: HookStage, host: str, event: str, **fields: Any) -> Optional[dict]:
    """Pre·Stop 류 진입점 하나 — stdout 의 봉투를 돌려준다."""
    fields.setdefault("session_id", SESSION)
    out = io.StringIO()
    with redirect_stdout(out):
        assert reminder_hook.main(host, stage.payload(hook_event_name=event, **fields)) == 0
    raw = out.getvalue().strip()
    return json.loads(raw) if raw else None


def _post(stage: HookStage, host: str, tool: str = "Grep", **fields: Any) -> None:
    """통합 PostToolUse 진입점 — 실 배선과 같은 길로 tool call 하나를 끝낸다."""
    fields.setdefault("session_id", SESSION)
    fields.setdefault("tool_input", {"pattern": "x"})
    fields.setdefault("tool_response", {"ok": True})
    out = io.StringIO()
    with redirect_stdout(out):
        post_tool_dispatch.dispatch(
            host,
            stage.payload(hook_event_name="PostToolUse", tool_name=tool,
                          tool_use_id="call", **fields),
        )
    assert out.getvalue() == ""


def _stop(stage: HookStage, host: str = "claude", **fields: Any) -> Optional[dict]:
    fields.setdefault("stop_hook_active", False)
    return _hook(stage, host, "Stop", **fields)


def _notice(output: Optional[dict], host: str) -> Optional[str]:
    if output is None:
        return None
    if host == "codex":
        assert output["decision"] == "block"
        return output["reason"]
    assert output["hookSpecificOutput"]["hookEventName"] == "Stop"
    return output["hookSpecificOutput"]["additionalContext"]


def _session_start(stage: HookStage, host: str, session_id: str = SESSION) -> None:
    module = codex_session_start if host == "codex" else session_start
    with redirect_stdout(io.StringIO()):
        module.run_hook(
            module.HOOK_NAME, module.handle,
            stage.payload(hook_event_name="SessionStart", source="startup",
                          session_id=session_id),
            namespace=host,
        )


LOOKUP_TOOL = "mcp__ln-context__get_nodes"
COMMIT_TOOL = "mcp__ln_context__commit_draft"
COMMITTED = {"ok": True, "result": {"node_no": 12}}


# ------------------------------------------------------------------ 재촉


@pytest.mark.parametrize("host", ["claude", "codex"])
def test_default_threshold_accumulates_across_stops_and_resets_on_lookup(stage, host):
    _policy(stage)  # Missing option uses five calls.
    for _ in range(4):
        _post(stage, host)
        assert _stop(stage, host) is None
    _post(stage, host, LOOKUP_TOOL)
    _post(stage, host, "exec_command", tool_input={"cmd": "git status --short"})
    assert _stop(stage, host) is None
    for _ in range(3):
        _post(stage, host)
    assert _stop(stage, host) is None
    _post(stage, host)
    assert _notice(_stop(stage, host), host) == DOCUMENTATION
    assert _stop(stage, host, stop_hook_active=True) is None
    rows = json.loads(_state_path(stage).read_text(encoding="utf-8"))["sessions"]
    assert rows[host + ":" + SESSION]["tool_calls"] == 0


@pytest.mark.parametrize("host", ["claude", "codex"])
def test_a_tool_call_makes_the_next_stop_remind_once_in_the_host_envelope(
    stage: HookStage, host: str
) -> None:
    _post(stage, host)
    assert _notice(_stop(stage, host), host) == DOCUMENTATION
    assert _stop(stage, host, stop_hook_active=True) is None
    assert _stop(stage, host) is None  # 계수가 0으로 돌아갔다


@pytest.mark.parametrize("host", ["claude", "codex"])
def test_an_ln_context_call_resets_the_count_and_a_later_call_counts_again(
    stage: HookStage, host: str
) -> None:
    _post(stage, host)
    _post(stage, host, LOOKUP_TOOL, tool_response={"ok": True, "result": {}})
    assert _stop(stage, host) is None
    _post(stage, host)
    assert _notice(_stop(stage, host), host) == DOCUMENTATION


def test_an_ln_context_call_before_execution_already_resets(stage: HookStage) -> None:
    _post(stage, "claude")
    _hook(stage, "claude", "PreToolUse", tool_name=LOOKUP_TOOL, tool_use_id="read")
    assert _stop(stage) is None


def test_a_missing_or_unknown_stop_flag_and_an_interrupt_leave_the_count(
    stage: HookStage,
) -> None:
    _post(stage, "codex")
    assert _hook(stage, "codex", "Stop") is None  # stop_hook_active 없음
    assert _hook(stage, "codex", "Interrupt", stop_hook_active=False) is None
    assert _notice(_stop(stage, "codex"), "codex") == DOCUMENTATION


def test_a_subagent_stop_does_not_consume_the_session_reminder(stage: HookStage) -> None:
    # 부모가 배경으로 띄운 자식 — 시작이 온 id 의 종료만 결과의 도착이다.
    _post(stage, "claude", "Agent", tool_input={"prompt": "x"},
          tool_response={"isAsync": True, "status": "async_launched", "agentId": "child"})
    assert _hook(stage, "claude", "SubagentStart", agent_id="child",
                 agent_type="general-purpose") is None
    assert _hook(stage, "claude", "SubagentStop", stop_hook_active=False,
                 agent_id="child") is None
    # 계수 재촉은 남아 있고, 자식의 결과 도착이 맡긴 결과의 재촉을 더한다.
    assert _notice(_stop(stage), "claude") == (
        DOCUMENTATION + "\n\n" + text("hook.delegation_reminder")
    )


# ------------------------------------------------------------------ 조용한 Stop


def test_quiet_stops_remind_once_when_they_reach_the_setting(stage: HookStage) -> None:
    _policy(stage, conversation_turns=2, tool_calls_min=1)
    assert _stop(stage) is None
    assert _notice(_stop(stage), "claude") == CONVERSATION
    assert _stop(stage) is None
    _post(stage, "claude")  # tool call 은 조용한 Stop 계수를 0으로 둔다
    assert _notice(_stop(stage), "claude") == DOCUMENTATION
    assert _stop(stage) is None
    assert _notice(_stop(stage), "claude") == CONVERSATION


def test_a_zero_setting_never_reminds(stage: HookStage) -> None:
    _policy(stage, conversation_turns=0)
    for _ in range(7):
        assert _stop(stage) is None


def test_the_conversation_reminder_has_the_agent_record_without_asking() -> None:
    """도구 없는 대화의 상기는 묻게 하지 않고 기록하게 한다."""
    for absent in ("Ask the user", "until the user agrees", "wait for their answer"):
        assert absent not in CONVERSATION
    for present in ("not recorded in ln-context yet", "create_draft", "finish without duplicates",
                    "without asking the user", "Do not manufacture"):
        assert present in CONVERSATION


# ------------------------------------------------------------------ 세션


@pytest.mark.parametrize("host", ["claude", "codex"])
def test_session_start_resets_the_session_row(stage: HookStage, host: str) -> None:
    _post(stage, host)
    _session_start(stage, host)
    assert _stop(stage, host) is None


def test_the_session_key_separates_rows_and_hosts(stage: HookStage) -> None:
    _post(stage, "claude")
    assert _stop(stage, "claude", session_id="other") is None
    assert _stop(stage, "codex") is None  # 같은 ID 라도 다른 이름공간
    assert _notice(_stop(stage, "claude"), "claude") == DOCUMENTATION
    rows = json.loads(_state_path(stage).read_text(encoding="utf-8"))["sessions"]
    assert "claude:" + SESSION in rows


# ------------------------------------------------------------------ 준비 정책


def _write(stage: HookStage, host: str, **fields: Any) -> Optional[dict]:
    tool = "apply_patch" if host == "codex" else "Write"
    return _hook(stage, host, "PreToolUse", tool_name=tool, tool_use_id="write",
                 tool_input={"file_path": "x.md"}, **fields)


def _denied(output: Optional[dict]) -> str:
    assert output is not None
    decision = output["hookSpecificOutput"]
    assert decision["permissionDecision"] == "deny"
    return decision["permissionDecisionReason"]


@pytest.mark.parametrize("host", ["claude", "codex"])
def test_lookup_grade_opens_writing_after_any_ln_context_access(
    stage: HookStage, host: str
) -> None:
    _policy(stage, preparation="lookup")
    assert _denied(_write(stage, host)) == text("hook.preparation.lookup")
    assert _hook(stage, host, "PreToolUse", tool_name="Grep", tool_use_id="g") is None
    _post(stage, host, LOOKUP_TOOL, tool_response={"ok": True, "result": {}})
    assert _write(stage, host) is None
    _session_start(stage, host)
    assert _denied(_write(stage, host)) == text("hook.preparation.lookup")


@pytest.mark.parametrize("host", ["claude", "codex"])
def test_record_grade_opens_writing_only_after_a_confirmed_record(
    stage: HookStage, host: str
) -> None:
    _policy(stage, preparation="record")
    _post(stage, host, LOOKUP_TOOL, tool_response={"ok": True, "result": {}})
    assert _denied(_write(stage, host)) == text("hook.preparation.record")
    _post(stage, host, COMMIT_TOOL, tool_response={"ok": False})
    assert _denied(_write(stage, host)) == text("hook.preparation.record")
    _post(stage, host, COMMIT_TOOL, tool_response=COMMITTED)
    assert _write(stage, host) is None
    # 기록은 세션 동안 선다 — 뒤의 tool call 과 재촉이 표식을 지우지 않는다.
    for _ in range(5):
        _post(stage, host)
    assert _stop(stage, host) is not None
    assert _write(stage, host) is None


def test_a_claude_block_list_commit_response_sets_recorded(stage: HookStage) -> None:
    """Claude Code 는 MCP 응답을 내용 블록 열로 싣는다 — 그 꼴도 기록이다."""
    blocks = [{"type": "text", "text": json.dumps(COMMITTED)}]
    _post(stage, "claude", COMMIT_TOOL, tool_response=blocks)
    (row,) = json.loads(_state_path(stage).read_text(encoding="utf-8"))["sessions"].values()
    assert row["recorded"] is True and row["looked_up"] is True
    assert "recorded" in stage.journal_text()


def test_the_policy_off_ignores_the_flags(stage: HookStage) -> None:
    assert _write(stage, "claude") is None
    assert not _state_path(stage).exists()  # 준비 정책이 꺼진 실행 전은 파일을 안 연다


def test_an_unreadable_row_blocks_writing_only_when_the_policy_is_on(
    stage: HookStage,
) -> None:
    _post(stage, "claude")
    with exclusive_file_lock(_state_path(stage).with_suffix(".lock"), timeout=None):
        assert _write(stage, "claude") is None  # 정책이 꺼져 있다
        assert _stop(stage) is None  # 상태를 못 적어도 Stop 은 허용된다
        _policy(stage, preparation="lookup")
        assert _denied(_write(stage, "claude")) == text("hook.preparation.unavailable")
    assert "preparation_unavailable" in stage.journal_text()


def test_a_write_without_a_session_key_is_unavailable_under_the_policy(
    stage: HookStage,
) -> None:
    _policy(stage, preparation="record")
    assert _denied(_write(stage, "claude", session_id="")) == text(
        "hook.preparation.unavailable"
    )


# ------------------------------------------------------------------ 휘발성 파일


@pytest.mark.parametrize(
    "raw",
    [
        '{"version": 3, "active": {}, "ended": {}}',
        '{"version": 1, "requests": {"k": {"work_seen": true}}}',
        '{"version": 6, "sessions": {"claude:x": {"tool_calls": -1}}}',
        # 판 5 의 온전한 칸 — 띄운 하위 에이전트 목록이 없는 옛 판이다.
        '{"version": 5, "sessions": {"claude:x": {"tool_calls": 0, "quiet_stops": 0, '
        '"looked_up": false, "recorded": false, "tooled_since_stop": false, '
        '"delegated_unrecorded": false, "updated_at": 1.0}}}',
        # 판 4 의 온전한 칸 — 맡긴 결과 표식이 없는 옛 판이다.
        '{"version": 4, "sessions": {"claude:x": {"tool_calls": 0, "quiet_stops": 0, '
        '"looked_up": false, "recorded": false, "tooled_since_stop": false, '
        '"updated_at": 1.0}}}',
        '{"secret-body": private-text',
    ],
)
def test_an_old_or_broken_file_is_discarded_loudly_once(
    stage: HookStage, raw: str, caplog: pytest.LogCaptureFixture
) -> None:
    _state_path(stage).write_text(raw, encoding="utf-8")
    with caplog.at_level(logging.ERROR, logger=reminder_state_file.__name__):
        assert _stop(stage) is None
        assert _stop(stage) is None
    said = [one for one in caplog.records if "reminder state discarded" in one.getMessage()]
    assert len(said) == 1 and said[0].levelno == logging.ERROR
    assert "private-text" not in caplog.text and "secret-body" not in stage.journal_text()
    assert "reminder state discarded" in stage.journal_text()
    assert json.loads(_state_path(stage).read_text(encoding="utf-8"))["version"] == (
        reminder_state_file.FORMAT_VERSION
    ) == 6
    _post(stage, "claude")
    assert _notice(_stop(stage), "claude") == DOCUMENTATION


def test_the_file_holds_counts_only(stage: HookStage) -> None:
    _post(stage, "claude", "Write", tool_input={"file_path": "secret.py"},
          tool_response={"content": "private-body"})
    document = json.loads(_state_path(stage).read_text(encoding="utf-8"))
    assert set(document) == {"version", "sessions"}
    (row,) = document["sessions"].values()
    assert set(row) == {
        "tool_calls", "quiet_stops", "looked_up", "recorded",
        "tooled_since_stop", "delegated_unrecorded", "launched_agents", "updated_at",
    }
    assert row["tool_calls"] == 1 and row["launched_agents"] == []
    raw = _state_path(stage).read_text(encoding="utf-8")
    assert "secret.py" not in raw and "private-body" not in raw


# ------------------------------------------------------------------ 상한·동시성


def test_overflow_drops_the_least_recently_updated_row(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(reminder_state_file, "MAX_SESSIONS", 3)
    state = ReminderStateFile(tmp_path / "reminder_state.json")
    for number in range(4):
        state.apply(f"claude:s{number}", "post", now=float(number))
    rows = json.loads(state.path.read_text(encoding="utf-8"))["sessions"]
    assert sorted(rows) == ["claude:s1", "claude:s2", "claude:s3"]
    assert state.apply("claude:s0", "stop", active=False).decision == "quiet"
    assert state.apply("claude:s3", "stop", active=False).decision == "quiet"
    for _ in range(4):
        state.apply("claude:s3", "post")
    assert state.apply("claude:s3", "stop", active=False).decision == "remind"


def _stop_in_a_process(path: Path) -> str:
    return ReminderStateFile(path).apply("claude:s", "stop", active=False, timeout_seconds=5.0).decision


def test_concurrent_stops_remind_once(tmp_path: Path) -> None:
    path = tmp_path / "reminder_state.json"
    for _ in range(5):
        ReminderStateFile(path).apply("claude:s", "post")
    with ProcessPoolExecutor(4, mp_context=multiprocessing.get_context("spawn")) as pool:
        results = list(pool.map(_stop_in_a_process, [path] * 12))
    assert results.count("remind") == 1


def test_parse_failure_never_logs_raw_body(capsys: pytest.CaptureFixture[str]) -> None:
    assert reminder_hook.main("claude", '{"secret": private-text') == 0
    captured = capsys.readouterr()
    assert not captured.out
    assert "private-text" not in captured.err


def test_ln_context_only_turns_are_not_quiet_turns() -> None:
    """ln-context 도구만 쓴 턴은 조용한 턴으로 세지 않는다 — 도구를 쓴
    턴이 연달아도 대화 상기가 뜨면 안 된다."""
    from lncontextservice.hooks.documentation_reminder import (
        DECISION_REMIND_CONVERSATION,
        DECISION_QUIET,
        TOOL_LN_CONTEXT,
        SessionCounts,
        after_stop,
        after_tool,
    )
    from lncontextservice.hooks.reminder_policy import ReminderPolicy

    policy = ReminderPolicy(conversation_turns=2)
    counts = SessionCounts()
    for _ in range(5):
        _, counts = after_tool(counts, TOOL_LN_CONTEXT)
        decision, counts = after_stop(counts, policy, active=False)
        assert decision == DECISION_QUIET
        assert counts.quiet_stops == 0
    decision, counts = after_stop(counts, policy, active=False)
    assert counts.quiet_stops == 1
    decision, counts = after_stop(counts, policy, active=False)
    assert decision == DECISION_REMIND_CONVERSATION
