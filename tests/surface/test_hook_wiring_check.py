"""initialize tells the agent first when this directory's ln-context hooks are missing.

Each case drives the real handshake (``McpServer.handle`` of an ``initialize`` request) with the check built on throwaway
directories, and asserts what the instructions carry and that an error was logged — the failure is made in the test,
not by editing the source.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Dict, Optional

import pytest

from lncontextservice.installer import claude_hook_wiring, codex_hook_wiring
from lncontextservice.installer.wiring_intent import WiringIntent
from lncontextservice.plugin_skill import mcp_instructions
from lncontextservice.caller_names import AGY_NAMESPACE
from lncontextservice.surface.hook_wiring_check import HookWiringCheck, host_of
from lncontextservice.surface.mcp_server import McpServer
from lninstallbase.locations import InstallerLocations

GLOBAL_COMMAND = "python -m lninstaller"


def _check(tmp_path: Path, codex_home: Optional[Path] = None) -> HookWiringCheck:
    project = tmp_path / "project"
    project.mkdir(exist_ok=True)
    return HookWiringCheck(project, tmp_path / "home", codex_home if codex_home is not None else tmp_path / "codex",
                           GLOBAL_COMMAND)


def _initialize(check: Optional[HookWiringCheck], client: Optional[str]) -> str:
    params: Dict[str, Any] = {"protocolVersion": "2025-06-18"}
    if client is not None:
        params["clientInfo"] = {"name": client, "version": "1"}
    answer = McpServer((), hook_check=check).handle({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                                                     "params": params})
    assert answer is not None
    return str(answer["result"]["instructions"])


def _write(path: Path, document: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document), encoding="utf-8")


def _claude_hooks(user: bool = True) -> Dict[str, Any]:
    intent = WiringIntent(InstallerLocations.from_runtime())
    return {"hooks": claude_hook_wiring.expected_groups(claude_hook_wiring.UserHookIntent.of(intent) if user else intent)}


def test_a_claude_handshake_without_hooks_starts_with_the_warning(tmp_path: Path,
                                                                  caplog: pytest.LogCaptureFixture) -> None:
    check = _check(tmp_path)
    with caplog.at_level(logging.ERROR):
        instructions = _initialize(check, "claude-code")
    assert instructions.startswith("[ln_context] The ln-context Claude Code hooks are not wired for ")
    first = instructions.split("\n\n", 1)[0]
    assert "SessionStart" in first and "PostToolUse" in first
    assert "tell the user exactly this" in first
    assert f"`{GLOBAL_COMMAND}` in any directory" in first
    assert instructions.endswith(mcp_instructions())  # 매뉴얼은 그 뒤에 그대로다
    assert any("not wired" in record.getMessage() for record in caplog.records if record.levelname == "ERROR")


def test_user_hooks_leave_the_instructions_byte_for_byte(tmp_path: Path) -> None:
    check = _check(tmp_path)
    _write(check.home / ".claude" / "settings.json", _claude_hooks())
    assert _initialize(check, "claude-code") == mcp_instructions()


def test_project_hooks_alone_do_not_count(tmp_path: Path) -> None:
    """프로젝트 settings 의 옛 그룹은 launcher 가 무동작으로 끝낸다 — 사용자 훅이 없으면 경고다."""
    check = _check(tmp_path)
    _write(check.place / ".claude" / "settings.json", _claude_hooks(user=False))
    assert _initialize(check, "claude-code").startswith("[ln_context] The ln-context Claude Code hooks are not wired")
    _write(check.home / ".claude" / "settings.json", _claude_hooks(user=False))  # 옛 꼴이 사용자 자리에 있어도 같다
    assert _initialize(check, "claude-code").startswith("[ln_context] The ln-context Claude Code hooks are not wired")


@pytest.mark.parametrize("name", ["antigravity-client", "Antigravity", "antigravity-ide", "google-antigravity/2.0"])
def test_every_antigravity_client_is_checked_as_antigravity(tmp_path: Path, name: str) -> None:
    assert host_of(name) == AGY_NAMESPACE
    assert _initialize(_check(tmp_path), name).startswith("[ln_context] The ln-context Antigravity hooks are not wired")


def test_an_unknown_client_and_no_check_are_not_checked(tmp_path: Path) -> None:
    assert host_of("chatgpt-connector") is None
    assert _initialize(_check(tmp_path), "chatgpt-connector") == mcp_instructions()
    assert _initialize(_check(tmp_path), None) == mcp_instructions()
    assert _initialize(None, "claude-code") == mcp_instructions()


def test_a_broken_settings_file_is_said_as_not_checked(tmp_path: Path,
                                                       caplog: pytest.LogCaptureFixture) -> None:
    check = _check(tmp_path)
    broken = check.home / ".claude" / "settings.json"
    broken.parent.mkdir(parents=True)
    broken.write_text("{ not json", encoding="utf-8")
    with caplog.at_level(logging.ERROR):
        instructions = _initialize(check, "claude-code")
    first = instructions.split("\n\n", 1)[0]
    assert "could not be checked" in first and str(broken) in first
    assert "are not wired" not in first  # 못 읽은 것을 빠졌다고 단정하지 않는다
    assert any(record.levelname == "ERROR" for record in caplog.records)


def test_codex_without_our_hooks_is_told_the_global_command(tmp_path: Path) -> None:
    check = _check(tmp_path)
    first = _initialize(check, "codex-mcp-client").split("\n\n", 1)[0]
    assert first.startswith("[ln_context] The ln-context Codex hooks are not wired")
    assert f"`{GLOBAL_COMMAND}` in any directory" in first

    _write(tmp_path / "codex" / "hooks.json",
           {"hooks": codex_hook_wiring.expected_groups(WiringIntent(InstallerLocations.from_runtime()))})
    assert _initialize(check, "codex-mcp-client") == mcp_instructions()


def test_a_check_that_cannot_run_does_not_break_the_handshake(tmp_path: Path,
                                                              caplog: pytest.LogCaptureFixture) -> None:
    """Codex 설정 자리를 못 정한 연결(CODEX_HOME 오기) — 악수는 서고 «검사하지 못했다»가 맨 앞이다."""
    project = tmp_path / "project"
    project.mkdir()
    check = HookWiringCheck(project, tmp_path / "home", None, GLOBAL_COMMAND)
    with caplog.at_level(logging.ERROR):
        instructions = _initialize(check, "codex-mcp-client")
    assert instructions.startswith("[ln_context] The ln-context Codex hook wiring for ")
    assert "could not be checked: ValueError" in instructions
    assert instructions.endswith(mcp_instructions())
    assert any(record.levelname == "ERROR" for record in caplog.records)
