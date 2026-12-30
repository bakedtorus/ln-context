"""위임 표식의 근거 = SubagentStart — 실 probe payload 의 재생으로.

probe 원자료의 훅 payload 를 기록된 순서 그대로 실 훅 진입점(:func:`~lncontextservice.hooks.
reminder_hook.main`)에 다시 넣는다. ``cwd`` 만 시험 무대로 바꾸고 나머지 칸은 원자료 그대로다.
재생하는 사건은 상기가 위임 표식을 판정하는 자리뿐이다 — SubagentStart·SubagentStop·Stop 과
부모의 위임 도구(Agent·Task) 실행 뒤. 세션 시작은 넣지 않는다(목록을 남기고 계수만 되돌리며,
그 동작은 :mod:`test_reminder_attribution` 이 따로 본다).

과녁: 1) Claude CLI 의 전경·배경·내장 타입·병렬 위임마다 시작 뒤 종료가 표식을 id 하나에 한
번 세우고, 위임 재촉은 한 번 나간다 2) /compact 와 데스크톱 턴 끝 내부 에이전트의 종료는 표식을
세우지 않고 ``ended_unregistered`` 로 ``agent_type`` 과 함께 일지에 남는다 3) Codex 의 시작·종료도
표식을 세운다 4) 같은 id 의 두 번째 종료는 무시한다 5) 중첩 위임의 손자도 부모 표식을 세운다 —
구별할 칸이 없는 알려진 한계를 그대로 고정한다.
"""

from __future__ import annotations

import io
import json
from contextlib import redirect_stdout
from pathlib import Path
from typing import Any, Dict, Iterator, List

import pytest
from hook_stage import HookStage

from lncontextservice.hooks import reminder_hook
from lncontext.interface_text import text

EVENTS = Path(__file__).resolve().parents[1] / "fixtures" / "host_events"
CLAUDE_CLI = EVENTS / "claude_cli"
CODEX = EVENTS / "codex"
DESKTOP = EVENTS / "claude_desktop" / "hooks.jsonl"
DELEGATION = text("hook.delegation_reminder")
REPLAYED = frozenset({"SubagentStart", "SubagentStop", "Stop"})
DELEGATING_TOOLS = frozenset({"Agent", "Task"})


@pytest.fixture()
def stage(tmp_path: Path) -> Iterator[HookStage]:
    built = HookStage(tmp_path / "project")
    (built.store_dir / "reminder_policy.json").write_text("{}", encoding="utf-8")
    try:
        yield built
    finally:
        built.close()


def _payloads(path: Path) -> List[Dict[str, Any]]:
    """원자료 한 파일의 훅 payload 들 — 없으면 시험이 크게 실패한다(건너뛰지 않는다)."""
    assert path.is_file(), f"the recorded events are missing: {path}"
    found = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            record = json.loads(line)
            found.append(record.get("payload", record))
    return found


def _replayed(payload: Dict[str, Any]) -> bool:
    event = payload.get("hook_event_name")
    return event in REPLAYED or (
        event == "PostToolUse" and payload.get("tool_name") in DELEGATING_TOOLS
    )


class Replay:
    """한 실행의 재생 결과 — 판정 일지 줄과 호스트에 낸 재촉."""

    def __init__(self, stage: HookStage, host: str, payloads: List[Dict[str, Any]]) -> None:
        self.stage = stage
        self.host = host
        self.payloads = [one for one in payloads if _replayed(one)]
        self.notices: List[str] = []
        for payload in self.payloads:
            out = io.StringIO()
            raw = json.dumps({**payload, "cwd": str(stage.root)}, ensure_ascii=False)
            with redirect_stdout(out):
                assert reminder_hook.main(host, raw) == 0
            written = out.getvalue().strip()
            if written:
                self.notices.append(self._notice(json.loads(written)))

    def _notice(self, output: Dict[str, Any]) -> str:
        if self.host == "codex":
            assert output["decision"] == "block"
            return str(output["reason"])
        return str(output["hookSpecificOutput"]["additionalContext"])

    def notes(self) -> List[Dict[str, Any]]:
        found = []
        for line in self.stage.journal_text().splitlines():
            try:
                note = json.loads(json.loads(line).get("note", ""))
            except ValueError:
                continue
            if isinstance(note, dict) and "decision" in note:
                found.append(note)
        return found

    def decided(self, decision: str) -> List[Dict[str, Any]]:
        return [one for one in self.notes() if one["decision"] == decision]

    def started(self) -> List[str]:
        return [str(one["agent_id"]) for one in self.payloads
                if one["hook_event_name"] == "SubagentStart"]

    def stopped_without_start(self) -> List[Dict[str, Any]]:
        started = set(self.started())
        return [one for one in self.payloads
                if one["hook_event_name"] == "SubagentStop" and one["agent_id"] not in started]

    def delegation_notices(self) -> int:
        return sum(DELEGATION in one for one in self.notices)

    def row(self) -> Dict[str, Any]:
        (session,) = {one["session_id"] for one in self.payloads}
        path = self.stage.store_dir / "reminder_state.json"
        rows = json.loads(path.read_text(encoding="utf-8"))["sessions"]
        return dict(rows[f"{self.host}:{session}"])


def _assert_grounded(replay: Replay) -> None:
    """시작한 id 마다 표식 한 번, 시작 없는 종료는 표식 없이 일지에 — 목록은 다 소비된다."""
    started = replay.started()
    assert len(started) == len(set(started))
    ended = replay.decided("ended")
    assert sorted(one["agent"] for one in ended) == sorted(started)
    assert sorted(one["agent"] for one in replay.decided("launched")) == sorted(started)
    unregistered = replay.decided("ended_unregistered")
    assert [(one["agent"], one["agent_type"]) for one in unregistered] == [
        (one["agent_id"], one["agent_type"]) for one in replay.stopped_without_start()
    ]
    row = replay.row()
    assert row["launched_agents"] == []
    assert row["delegated_unrecorded"] is False  # 재촉이 소비했다
    assert replay.delegation_notices() == (1 if started else 0)


# ------------------------------------------------------------------ Claude CLI


@pytest.mark.parametrize(
    ("run", "kind"),
    [
        ("fg-20261008T001121", "foreground (with /compact)"),
        ("fg-20261008T001134", "foreground"),
        ("fg-20261008T001142", "flag omitted — the host ran it in the background"),
        ("fg_explicit-20261008T001451", "explicit foreground"),
        ("fg_explicit-20261008T001500", "explicit foreground"),
        ("fg_explicit-20261008T001508", "explicit foreground"),
        ("bg-20261008T001153", "background"),
        ("bg-20261008T001201", "background"),
        ("bg-20261008T001211", "background, result after the parent Stop"),
        ("type_claude-20261008T001234", "built-in type claude"),
        ("type_Explore-20261008T001243", "built-in type Explore"),
        ("type_Plan-20261008T001252", "built-in type Plan"),
        ("type_statusline-setup-20261008T001301", "built-in type statusline-setup"),
        ("parallel-20261008T001319", "two in one message"),
        ("parallel-20261008T001329", "two in one message"),
    ],
)
def test_each_claude_delegation_sets_the_flag_once(
    stage: HookStage, run: str, kind: str
) -> None:
    replay = Replay(stage, "claude", _payloads(CLAUDE_CLI / run / "hooks.jsonl"))
    assert replay.started(), kind
    _assert_grounded(replay)


@pytest.mark.parametrize(
    "run",
    ["nodeleg-20261008T001105", "nodeleg-20261008T001224", "nodeleg-20261008T001229",
     "fg-20261008T001121"],
)
def test_a_compact_subagent_stop_sets_no_flag(stage: HookStage, run: str) -> None:
    """/compact 의 SubagentStop 은 시작 없이 빈 agent_type 으로 온다(4/4)."""
    replay = Replay(stage, "claude", _payloads(CLAUDE_CLI / run / "hooks.jsonl"))
    compact = replay.stopped_without_start()
    assert len(compact) == 1 and compact[0]["agent_type"] == ""
    _assert_grounded(replay)
    (unregistered,) = replay.decided("ended_unregistered")
    assert unregistered["agent_type"] == ""


@pytest.mark.parametrize("run", ["deny_hook-20261008T001342", "fail_type-20261008T001349"])
def test_a_delegation_that_never_started_sets_no_flag(stage: HookStage, run: str) -> None:
    replay = Replay(stage, "claude", _payloads(CLAUDE_CLI / run / "hooks.jsonl"))
    assert replay.started() == [] and replay.delegation_notices() == 0
    assert replay.decided("ended") == [] and replay.decided("launched") == []


@pytest.mark.parametrize("run", ["nested-20261008T001356", "nested-20261008T001410"])
def test_a_grandchild_also_sets_the_parent_flag(stage: HookStage, run: str) -> None:
    """알려진 한계: 손자도 부모 session_id 로 시작·종료를 보내고 위임자를 가리키는
    칸이 없다 — 손자의 종료도 부모 표식을 세운다. 구별 근거가 관측되면 이 시험이 바뀐다."""
    replay = Replay(stage, "claude", _payloads(CLAUDE_CLI / run / "hooks.jsonl"))
    assert len(replay.started()) == 2  # 자식 하나와 손자 하나
    _assert_grounded(replay)


# ------------------------------------------------------------------ 데스크톱


def test_the_desktop_internal_agent_sets_no_flag(stage: HookStage) -> None:
    """데스크톱 턴 끝 내부 에이전트는 시작 없이 끝난다 — 실제 배경 위임만 표식을 세운다."""
    payloads = _payloads(DESKTOP)
    replay = Replay(stage, "claude", payloads)
    assert replay.started() == ["aaf46708621ceb3a0"]
    ended = replay.decided("ended")
    assert [one["agent"] for one in ended] == ["aaf46708621ceb3a0"]
    unregistered = replay.decided("ended_unregistered")
    internal = [one for one in unregistered if one["agent"] == "a7059153d512a67aa"]
    assert internal and all(one["agent_type"] == "" for one in internal)
    # 같은 배경 위임의 두 번째 종료(약 3초 뒤)는 무시된다.
    again = [one for one in unregistered if one["agent"] == "aaf46708621ceb3a0"]
    assert len(again) == 1 and again[0]["agent_type"] == "general-purpose"
    # 원자료는 위임 뒤의 부모 Stop 전에 끝난다 — 표식이 서 있고 재촉은 다음 Stop 의 몫이다.
    assert replay.delegation_notices() == 0
    row = replay.row()
    assert row["launched_agents"] == [] and row["delegated_unrecorded"] is True


# ------------------------------------------------------------------ Codex


@pytest.mark.parametrize(
    "run",
    ["exec-wait-20261007T232705", "exec-wait-persist-20261007T232818", "tui-wait-20261007T235810"],
)
def test_a_codex_delegation_sets_the_flag(stage: HookStage, run: str) -> None:
    replay = Replay(stage, "codex", _payloads(CODEX / run / "hooks.jsonl"))
    assert len(replay.started()) == 1
    _assert_grounded(replay)


def test_a_codex_child_outliving_the_parent_turn_flags_for_the_next_stop(
    stage: HookStage,
) -> None:
    """TUI 에서 부모 Stop 뒤에 자식이 끝났다 — 표식은 서고 재촉은 다음 Stop 의 몫이다."""
    replay = Replay(stage, "codex", _payloads(CODEX / "tui-nowait-20261007T235558" / "hooks.jsonl"))
    assert len(replay.decided("ended")) == 1 and replay.delegation_notices() == 0
    row = replay.row()
    assert row["delegated_unrecorded"] is True and row["launched_agents"] == []


def test_a_codex_child_that_never_ended_stays_launched(stage: HookStage) -> None:
    """exec 는 부모 Stop 에서 끝나 자식의 종료가 오지 않았다 — 목록에 남고 표식은 없다."""
    replay = Replay(
        stage, "codex", _payloads(CODEX / "exec-nowait-persist-20261007T234002" / "hooks.jsonl"),
    )
    row = replay.row()
    assert row["launched_agents"] == replay.started() and len(replay.started()) == 1
    assert row["delegated_unrecorded"] is False and replay.delegation_notices() == 0
