"""Windows Codex 의 도구 별칭과 PowerShell 명령 — 관측과 쓰기 준비 게이트.

과녁: 1) ``functions.apply_patch`` 는 ``apply_patch`` 와 같은 성공 판독으로 «씀»이 된다
2) ``exec_command`` 의 ``cmd`` 칸도 명령이고 ``command`` 와 다르면 읽지 않는다
3) PowerShell ``Get-Content`` 는 읽기 후보로 남는다 4) PowerShell 쓰기는 성공 종료와
``-ErrorAction Stop`` 이 함께 있을 때만 «씀»이다 5) Codex 진입점의 ``--default-shell``
은 셸 칸이 빠진 ``Bash``/``exec_command`` 에만 채워진다 6) PreToolUse 준비 게이트는
``Set-Content`` 를 쓰기로 막고 ``Get-Content`` 는 통과시킨다 7) 셸 칸이 없는
POSIX·Hermes 꼴(``terminal``·``exec_command`` 의 ``touch``)은 그대로 쓰기다.
"""

from __future__ import annotations

import io
import json
from contextlib import redirect_stdout
from pathlib import Path
from typing import Any, Iterator, Optional

import pytest
from hook_stage import HookStage

from lncontextservice.hooks import post_tool_dispatch, reminder_hook
from lncontextservice.hooks.file_tool_table import observed_from_tool
from lncontextservice.hooks.hook_payload import HookPayload
from lncontextservice.hooks.observed_path import OP_READ_CANDIDATE, OP_WRITE
from lncontextservice.hooks.powershell_tools import parse_content_command
from lncontextservice.hooks.reminder_tools import write_intent
from lncontextservice.hooks.tool_compat import (
    canonical_tool_name,
    default_shell_argument,
    shell_command,
    shell_kind,
)
from lncontext.interface_text import text

SESSION = "session-1"
PATCH = "*** Begin Patch\n*** Update File: sample.txt\n@@\n-old\n+new\n*** End Patch"
PATCH_SUCCESS = "Success. Updated the following files:\nM sample.txt"


# ------------------------------------------------------------ 이름과 셸 선택


def test_only_the_exact_host_aliases_are_folded() -> None:
    assert canonical_tool_name("functions.apply_patch") == "apply_patch"
    assert canonical_tool_name("functions.exec_command") == "exec_command"
    # 임의의 이름공간(MCP 서버 이름)은 벗기지 않는다.
    assert canonical_tool_name("mcp__ln-context__get_nodes") == "mcp__ln-context__get_nodes"
    assert canonical_tool_name("other.apply_patch") == "other.apply_patch"


def test_cmd_and_command_must_agree() -> None:
    assert shell_command({"cmd": "Get-Content a.txt"}) == "Get-Content a.txt"
    assert shell_command({"cmd": "x", "command": "x"}) == "x"
    for inputs in ({}, {"cmd": "a", "command": "b"}, {"cmd": "  "}, {"command": ["a"]}):
        with pytest.raises(ValueError):
            shell_command(inputs)


def test_the_dialect_comes_from_the_shell_field_never_the_command() -> None:
    assert shell_kind("Bash", {}) == "posix"
    assert shell_kind("exec_command", {}) == "unknown"
    assert shell_kind("exec_command", {"shell": r"C:\Windows\powershell.exe"}) == "powershell"
    assert shell_kind("functions.exec_command", {"shell": "pwsh"}) == "powershell"
    assert shell_kind("Bash", {"shell": "/bin/zsh"}) == "posix"
    assert shell_kind("Bash", {"shell": "cmd.exe"}) == "unknown"


def test_the_codex_entry_reads_its_default_shell_argument() -> None:
    assert default_shell_argument([]) == ""
    assert default_shell_argument(["--default-shell", "powershell"]) == "powershell"
    with pytest.raises(SystemExit):
        default_shell_argument(["--default-shell", "cmd"])


# ------------------------------------------------------------ PowerShell 판독


def test_the_literal_powershell_subset() -> None:
    read = parse_content_command("Get-Content -LiteralPath '한 글 O''Brien.txt' -Raw")
    assert (read.path, read.writing) == ("한 글 O'Brien.txt", False)
    write = parse_content_command(
        r"Microsoft.PowerShell.Management\Set-Content out.txt 'v' -ErrorAction Stop"
    )
    assert (write.path, write.writing, write.error_stop) == ("out.txt", True, True)
    assert parse_content_command("Add-Content log.txt v").error_stop is False
    for command in (
        "Get-Content a.txt | Select-String x",
        'Get-Content "$env:HOME\\a.txt"',
        "Set-Content a.txt v -WhatIf",
        "Get-Content *.txt",
        "git status",
        "Set-Content a.txt",
    ):
        with pytest.raises(ValueError):
            parse_content_command(command)


# ------------------------------------------------------------ 파일 관측


def test_the_patch_alias_is_observed_through_the_success_parser(tmp_path: Path) -> None:
    for name in ("apply_patch", "functions.apply_patch"):
        observed, unreadable = observed_from_tool(
            name, {"command": PATCH}, PATCH_SUCCESS, str(tmp_path), 1.0
        )
        assert unreadable is None
        assert [(one.op, one.path) for one in observed] == [
            (OP_WRITE, str(tmp_path / "sample.txt"))
        ]


def test_exec_command_reads_the_cmd_field_as_a_powershell_read_candidate(
    tmp_path: Path,
) -> None:
    observed, unreadable = observed_from_tool(
        "exec_command", {"cmd": "Get-Content '한 글.txt'", "shell": "powershell"},
        "", str(tmp_path), 1.0, shell_outcome="success",
    )
    assert unreadable is None
    assert [(one.op, one.path) for one in observed] == [
        (OP_READ_CANDIDATE, str(tmp_path / "한 글.txt"))
    ]


def test_a_read_stays_a_candidate_even_after_a_failed_exit(tmp_path: Path) -> None:
    observed, _ = observed_from_tool(
        "Bash", {"shell": "powershell", "command": "Get-Content a.txt"},
        "", str(tmp_path), 1.0, shell_outcome="failure",
    )
    assert [one.op for one in observed] == [OP_READ_CANDIDATE]


def test_a_powershell_write_needs_success_and_terminating_errors(tmp_path: Path) -> None:
    def observe(command: str, response: dict[str, Any]) -> tuple[Any, Optional[str]]:
        payload = HookPayload({
            "hook_event_name": "PostToolUse", "tool_name": "Bash",
            "cwd": str(tmp_path), "tool_input": {"command": command},
            "tool_response": response,
        }).with_default_shell("powershell")
        return observed_from_tool(
            payload.tool_name(), payload.tool_input(), payload.tool_response(),
            payload.execution_cwd(), 1.0, shell_outcome=payload.shell_outcome(),
        )

    stopping = "Set-Content sample.txt value -ErrorAction Stop"
    observed, _ = observe(stopping, {"exit_code": 0})
    assert [(one.op, one.path) for one in observed] == [
        (OP_WRITE, str(tmp_path / "sample.txt"))
    ]
    for command, response in (
        (stopping, {"exit_code": 1}),
        (stopping, {"session_id": 123}),  # 아직 도는 셸
        ("Set-Content sample.txt value", {"exit_code": 0}),  # 비종료 오류일 수 있다
    ):
        observed, unreadable = observe(command, response)
        assert observed == ()
        assert unreadable


def test_a_shell_without_a_dialect_is_not_observed_and_says_why(tmp_path: Path) -> None:
    observed, unreadable = observed_from_tool(
        "exec_command", {"cmd": "Get-Content a.txt"}, "", str(tmp_path), 1.0,
        shell_outcome="success",
    )
    assert observed == ()
    assert unreadable is not None and "--default-shell" in unreadable


# ------------------------------------------------------------ 기본 셸 보완


def test_the_default_shell_fills_only_a_missing_codex_shell() -> None:
    def filled(tool: str, inputs: dict[str, Any]) -> HookPayload:
        return HookPayload({"tool_name": tool, "tool_input": inputs}).with_default_shell(
            "powershell"
        )

    for tool in ("Bash", "exec_command", "functions.exec_command"):
        payload = filled(tool, {"cmd": "x"})
        assert payload.tool_input()["shell"] == "powershell"
        assert payload.tool_name() == tool  # 원래 이름은 그대로
    assert filled("Bash", {"command": "x", "shell": "bash"}).tool_input()["shell"] == "bash"
    assert "shell" not in filled("Read", {"file_path": "x"}).tool_input()
    bare = HookPayload({"tool_name": "Bash", "tool_input": {"command": "x"}})
    assert bare.with_default_shell("") is bare


# ------------------------------------------------------------ 쓰기 의도


def test_write_intent_folds_aliases_and_reads_powershell_writes() -> None:
    assert write_intent("functions.apply_patch", {"command": PATCH})
    assert write_intent("Bash", {"shell": "powershell", "command": "Set-Content a.txt v"})
    assert write_intent(
        "functions.exec_command", {"shell": "pwsh", "cmd": "Add-Content a.txt v"}
    )
    assert not write_intent("Bash", {"shell": "powershell", "command": "Get-Content a.txt"})
    assert not write_intent("Bash", {"shell": "powershell", "command": "touch a.txt"})
    assert not write_intent("Bash", {"shell": "cmd.exe", "command": "touch a.txt"})


@pytest.mark.parametrize("tool", ["Bash", "terminal", "exec_command", "functions.exec_command"])
@pytest.mark.parametrize("field", ["command", "cmd"])
def test_posix_and_hermes_writes_without_a_shell_field_stay_writes(
    tool: str, field: str
) -> None:
    """회귀 — 셸 칸 없는 POSIX·Hermes 꼴은 지금까지처럼 POSIX 로 읽는다."""
    assert write_intent(tool, {field: "touch x"}) is True
    assert write_intent(tool, {field: "cat x"}) is False


# ------------------------------------------------------------ 실 훅 진입점


@pytest.fixture()
def stage(tmp_path: Path) -> Iterator[HookStage]:
    built = HookStage(tmp_path / "project")
    try:
        yield built
    finally:
        built.close()


def _pre(stage: HookStage, command: str) -> Optional[dict]:
    out = io.StringIO()
    with redirect_stdout(out):
        assert reminder_hook.main(
            "codex",
            stage.payload(hook_event_name="PreToolUse", session_id=SESSION,
                          tool_name="exec_command", tool_use_id="w",
                          tool_input={"cmd": command}),
            default_shell="powershell",
        ) == 0
    raw = out.getvalue().strip()
    return json.loads(raw) if raw else None


def test_the_preparation_gate_blocks_a_powershell_write_only(stage: HookStage) -> None:
    (stage.store_dir / "reminder_policy.json").write_text(json.dumps({"preparation": "record"}), encoding="utf-8")
    denied = _pre(stage, "Set-Content notes.md v -ErrorAction Stop")
    assert denied is not None
    decision = denied["hookSpecificOutput"]
    assert decision["permissionDecision"] == "deny"
    assert decision["permissionDecisionReason"] == text("hook.preparation.record")
    assert _pre(stage, "Get-Content notes.md") is None


def test_the_codex_post_tool_entry_observes_a_powershell_write(stage: HookStage) -> None:
    out = io.StringIO()
    with redirect_stdout(out):
        post_tool_dispatch.dispatch(
            "codex",
            stage.payload(hook_event_name="PostToolUse", session_id=SESSION,
                          tool_name="Bash", tool_use_id="c",
                          tool_input={"command": "Set-Content out.txt v -ErrorAction Stop"},
                          tool_response={"exit_code": 0}),
            default_shell="powershell",
        )
    assert out.getvalue() == ""
    lines = [json.loads(line) for line in stage.observed_lines()]
    assert [(line["op"], line["path"]) for line in lines] == [
        (OP_WRITE, str(stage.root / "out.txt"))
    ]
