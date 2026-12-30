"""통합 PostToolUse 조립기 — 한 호출에 결속·관측·상기가 순서대로, 각자 경계 안에서.

과녁: 1) 실 저장소에서 한 명령이 파일 관측과 상기 상태를 함께 남기고 stdout 은 비어
있다 2) 잘못된 event·cwd 부재·깨진 JSON·저장소 부재는 무기입 3) 한 단계의 예외가
다음 단계를 막지 않고 이미 적은 것을 되돌리지 않는다 4) 단계 창은 전체 잔여와
제 상한 중 작은 쪽이고 요청마다 줄어든 시한이 넘어가며, 전체가 끝나면 남은
단계는 deadline 이다 5) 파일 여럿의 관측은 전체 상한 하나를 나눠 쓴다 6) 두
호스트 진입점이 실 프로세스로 돈다.
"""

from __future__ import annotations

import io
import json
import subprocess
import sys
from contextlib import redirect_stdout
from pathlib import Path
from typing import Any, List, Optional

import pytest
from hook_stage import HookStage

from lncontextservice.hooks import claude_post_tool_use, codex_post_tool_use, post_tool_dispatch
from lncontextservice.hooks.hook_site import HookSite
from lncontextservice.surface.session_state import SessionKey
from lncontextservice.hooks.post_tool_budget import (
    BIND_BUDGET_SECONDS,
    FILES_BUDGET_SECONDS,
    HOST_TIMEOUT_SECONDS,
    TOTAL_BUDGET_SECONDS,
    StageClock,
)

REPO_SRC = Path(__file__).resolve().parents[2] / "src"


@pytest.fixture()
def stage(tmp_path: Path) -> HookStage:
    built = HookStage(tmp_path / "project")
    try:
        yield built
    finally:
        built.close()


def _payload(stage: HookStage, **fields: Any) -> str:
    base = dict(
        hook_event_name="PostToolUse", session_id="s", prompt_id="r", turn_id="r",
        tool_use_id="call-1", tool_name="Write",
        tool_input={"file_path": "notes.md"}, tool_response={"ok": True},
    )
    base.update(fields)
    return stage.payload(**base)


def _stages(stage: HookStage) -> List[dict[str, Any]]:
    """일지의 마지막 통합 줄에서 단계 결과를 읽는다."""
    lines = [line for line in stage.journal_text().splitlines() if 'stages' in line]
    assert lines, stage.journal_text()
    return json.loads(json.loads(lines[-1])["note"])["stages"]


def _prepared(stage: HookStage, host: str = "claude") -> None:
    """상기 상태의 «요청 열림» — PreToolUse 는 통합 진입점 밖(옛 상기 명령)이다."""
    from lncontextservice.hooks import reminder_hook

    reminder_hook.main(host, _payload(stage, hook_event_name="PreToolUse"))


# ------------------------------------------------------------ 한 호출에 셋


def test_one_call_observes_the_file_and_advances_the_reminder_state_with_no_stdout(
    stage: HookStage,
) -> None:
    _prepared(stage)
    out = io.StringIO()
    with redirect_stdout(out):
        code = post_tool_dispatch.dispatch("claude", _payload(stage))
    assert code == 0 and out.getvalue() == ""
    assert len(stage.observed_lines()) == 1
    assert (stage.store_dir / "reminder_state.json").exists()
    outcomes = {row["stage"]: row["outcome"] for row in _stages(stage)}
    assert list(row["stage"] for row in _stages(stage)) == ["bind", "files", "reminder"]
    assert outcomes["bind"] == "ok" and outcomes["files"] == "wrote"
    assert outcomes["reminder"] not in {"none", "unidentified"}


def test_a_non_file_tool_still_reaches_the_reminder(stage: HookStage) -> None:
    _prepared(stage)
    post_tool_dispatch.dispatch(
        "claude", _payload(stage, tool_name="Grep", tool_input={"pattern": "x"}),
    )
    assert stage.observed_lines() == []
    outcomes = {row["stage"]: row["outcome"] for row in _stages(stage)}
    assert outcomes["files"] == "none"
    assert (stage.store_dir / "reminder_state.json").exists()


# ------------------------------------------------------------ 입력과 귀속


def test_wrong_event_missing_cwd_and_broken_json_write_nothing(stage: HookStage) -> None:
    for raw in (
        _payload(stage, hook_event_name="PreToolUse"),
        json.dumps({"hook_event_name": "PostToolUse", "tool_name": "Write",
                    "tool_input": {"file_path": "x"}}),
        "{not json",
    ):
        assert post_tool_dispatch.dispatch("claude", raw) == 0
    assert stage.observed_lines() == []
    assert not (stage.store_dir / "reminder_state.json").exists()


def test_a_project_without_a_store_creates_nothing(tmp_path: Path) -> None:
    bare = tmp_path / "bare"
    bare.mkdir()
    raw = json.dumps({"cwd": str(bare), "hook_event_name": "PostToolUse", "session_id": "s",
                      "tool_use_id": "c", "tool_name": "Write", "tool_input": {"file_path": "f"}})
    assert post_tool_dispatch.dispatch("claude", raw) == 0
    assert list(bare.iterdir()) == []


# ------------------------------------------------------------ 부분 장애


class _FailingSite(HookSite):
    """단계 하나를 골라 터뜨리는 자리 — 나머지는 실 자리 그대로."""

    def __init__(self, database_path: str, fail: str) -> None:
        super().__init__(database_path, SessionKey("claude", "s"))
        self._fail = fail

    def note_tool_response(self, tool_name: str, tool_response: object,
                           timeout_seconds: Optional[float] = None) -> None:
        if self._fail == "bind":
            raise RuntimeError("bind exploded")

    def observed_paths(self):  # type: ignore[override]
        if self._fail == "files":
            raise RuntimeError("files exploded")
        return super().observed_paths()

    def reminder_state(self):  # type: ignore[override]
        if self._fail == "reminder":
            raise RuntimeError("reminder exploded")
        return super().reminder_state()


@pytest.mark.parametrize("failing", ["bind", "files", "reminder"])
def test_one_failing_stage_does_not_stop_the_others(stage: HookStage, failing: str) -> None:
    _prepared(stage)
    site = _FailingSite(stage.database_path, failing)
    code = post_tool_dispatch.dispatch(
        "claude", _payload(stage), resolve_site=lambda cwd, session: site,
    )
    assert code == 0
    outcomes = {row["stage"]: row["outcome"] for row in _stages(stage)}
    assert outcomes[failing] == "error:RuntimeError"
    if failing != "files":
        assert len(stage.observed_lines()) == 1
    if failing != "reminder":
        assert (stage.store_dir / "reminder_state.json").exists()


# ------------------------------------------------------------ 시간 예산


def test_stage_windows_shrink_with_the_total_and_expired_stages_are_deadline(
    stage: HookStage,
) -> None:
    now = [100.0]
    clock = StageClock(total_seconds=TOTAL_BUDGET_SECONDS, clock=lambda: now[0])
    seen: List[float] = []

    class _Slow(HookSite):
        def note_tool_response(self, tool_name, tool_response, timeout_seconds=None):  # type: ignore[override]
            seen.append(timeout_seconds)
            now[0] += TOTAL_BUDGET_SECONDS  # 결속이 전체 예산을 다 먹는다

    site = _Slow(stage.database_path, None)
    post_tool_dispatch.dispatch(
        "claude", _payload(stage), clock=clock, resolve_site=lambda cwd, session: site,
    )
    assert seen == [BIND_BUDGET_SECONDS]  # 결속 창 = min(2초, 전체 잔여 12초)
    outcomes = {row["stage"]: row["outcome"] for row in _stages(stage)}
    assert outcomes["files"] == "deadline" and outcomes["reminder"] == "deadline"
    assert stage.observed_lines() == []


def test_many_files_share_one_observation_window(stage: HookStage) -> None:
    """패치 하나가 파일 셋을 고쳐도 관측 전체가 5초다 — 넘치면 미시도 개수가 남는다."""
    now = [0.0]
    clock = StageClock(clock=lambda: now[0])
    appended: List[float] = []

    class _SlowLedger:
        def append(self, observed, timeout_seconds=None):
            appended.append(timeout_seconds)
            now[0] += FILES_BUDGET_SECONDS / 2 + 0.1  # 한 파일이 창의 절반 남짓
            return None

    class _Site(HookSite):
        def observed_paths(self):  # type: ignore[override]
            return _SlowLedger()

    site = _Site(stage.database_path, None)
    patch = "*** Begin Patch\n*** Update File: a.py\n*** Update File: b.py\n*** Update File: c.py\n*** End Patch"
    post_tool_dispatch.dispatch(
        "codex",
        stage.payload(hook_event_name="PostToolUse", session_id="s", turn_id="r",
                      tool_use_id="c", tool_name="apply_patch",
                      tool_input={"command": patch},
                      tool_response="Success. Updated the following files:\nM a.py\nM b.py\nM c.py"),
        clock=clock, resolve_site=lambda cwd, session: site,
    )
    assert len(appended) == 2 and appended[0] == pytest.approx(FILES_BUDGET_SECONDS)
    assert appended[1] < appended[0]  # 요청마다 줄어든 시한
    outcomes = {row["stage"]: row["outcome"] for row in _stages(stage)}
    assert outcomes["files"] == "partial:skipped=1"
    assert outcomes["reminder"] not in {"deadline"}  # 남은 전체 예산 안에서 시도됐다


def test_the_host_timeout_exceeds_the_internal_budget() -> None:
    assert HOST_TIMEOUT_SECONDS > TOTAL_BUDGET_SECONDS


# ------------------------------------------------------------ 실 프로세스


@pytest.mark.parametrize("entry", [claude_post_tool_use, codex_post_tool_use])
def test_both_host_entries_run_as_real_processes(stage: HookStage, entry) -> None:
    done = subprocess.run(
        [sys.executable, "-m", entry.__name__], input=_payload(stage), text=True,
        capture_output=True, timeout=60,
        env={"PATH": "/usr/bin:/bin", "PYTHONPATH": str(REPO_SRC)}, encoding="utf-8")
    assert done.returncode == 0, done.stderr
    assert done.stdout == ""
    assert len(stage.observed_lines()) == 1


# ------------------------------------------------------ 설계


def test_a_broken_payload_never_puts_its_text_into_the_diagnostic(tmp_path: Path, capsys) -> None:
    """깨진 JSON 의 원문은 진단에 실리지 않는다 — 길이와 예외 종류만."""
    marker = "SYNTHETIC_PRIVATE_MARKER_9f3e"
    assert post_tool_dispatch.dispatch("claude", '{"tool_response": "' + marker + '", not json') == 0
    captured = capsys.readouterr()
    assert marker not in captured.err and marker not in captured.out
    assert "could not be parsed" in captured.err


def test_the_local_reminder_lock_waits_no_longer_than_the_remaining_time(stage: HookStage, monkeypatch) -> None:
    """남은 시간이 잠금 상한보다 짧으면 잠금도 그만큼만 기다린다."""
    from lncontextservice.hooks import reminder_state_file

    seen: List[float] = []
    real = reminder_state_file.exclusive_file_lock

    def spy(path, timeout, **kwargs):
        seen.append(timeout)
        return real(path, timeout, **kwargs)

    monkeypatch.setattr(reminder_state_file, "exclusive_file_lock", spy)
    _prepared(stage)
    now = [0.0]
    clock = StageClock(clock=lambda: now[0])
    now[0] += TOTAL_BUDGET_SECONDS - 0.001  # 상기 단계에 0.001초만 남는다
    post_tool_dispatch.dispatch("claude", _payload(stage), clock=clock)
    assert seen and seen[-1] <= 0.001
