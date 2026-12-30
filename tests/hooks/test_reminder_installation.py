"""독립 상기 그룹의 소유권·중복 거절·원자적 설치 계획."""

import json

import pytest

from lncontextservice.installer.launcher_wiring import install_launcher
from lncontextservice.installer import claude_hook_wiring as cc, codex_hook_wiring as cx
from lncontextservice.installer.wiring_intent import WiringIntent
from lninstallbase.locations import InstallerLocations


@pytest.mark.parametrize("host", ["claude", "codex"])
def test_custom_reminder_blocks_partial_install(tmp_path, host):
    intent = WiringIntent(
        InstallerLocations(source_root="/source", interpreter="/python")
    )
    module = cc if host == "claude" else cx
    desired = module.expected_groups(intent)
    stop = desired["Stop"][0]
    stop["hooks"][0]["timeout"] = 123
    path = (
        cc.default_project_settings(tmp_path)
        if host == "claude"
        else tmp_path / "hooks.json"
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"hooks": {"Stop": [stop]}}), encoding="utf-8")
    before = path.read_bytes()
    result = (
        cc.install_claude_hooks(tmp_path, intent, "test")
        if host == "claude"
        else cx.install_codex_hooks(
            path, tmp_path / "config.toml", intent, "test", "codex"
        )
    )
    assert result.state == "different"
    assert path.read_bytes() == before


@pytest.mark.parametrize("host", ["claude", "codex"])
def test_duplicate_reminder_group_is_not_treated_as_absent(host):
    intent = WiringIntent(
        InstallerLocations(source_root="/source", interpreter="/python")
    )
    module = cc if host == "claude" else cx
    desired = module.expected_groups(intent)
    desired["PostToolUse"].append(desired["PostToolUse"][-1])
    verdict = (cc.judge_claude_hooks if host == "claude" else cx.judge_codex_hooks)(
        {"hooks": desired}, intent
    )
    assert verdict.state == "different"


@pytest.mark.parametrize("host", ["claude", "codex"])
def test_installer_command_runs_real_process_with_stdin(tmp_path, host):
    import os
    import subprocess
    import sys
    from pathlib import Path
    from lncontextservice.hooks import reminder_hook

    source = str(Path(reminder_hook.__file__).resolve().parents[2])
    intent = WiringIntent(
        InstallerLocations(source_root=source, interpreter=sys.executable)
    )
    module = cc if host == "claude" else cx
    # Claude Code's hooks stand in the user settings with --global; this test runs those commands
    # through a launcher it stands on PATH itself instead of the machine's.
    groups = module.expected_groups(cc.UserHookIntent.of(intent) if host == "claude" else intent)
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    install_launcher(scripts, intent, "test", path_registrar=lambda directory: None)
    environment = {**os.environ, "PATH": f"{scripts}{os.pathsep}{os.environ.get('PATH', '')}"}
    folder = tmp_path / ".ln_context"
    folder.mkdir()
    (folder / "store.sqlite3").touch()
    payload = dict(
        cwd=str(tmp_path),
        session_id="s",
        prompt_id="r",
        turn_id="r",
        tool_use_id="call",
        tool_name="Write" if host == "claude" else "apply_patch",
        tool_response="Success. Updated the following files:\nM f.py",
    )
    stopped = False
    for event in ["PreToolUse", *(["PostToolUse"] * 5), "Stop", "Stop"]:
        # PostToolUse 는 통합 진입점 하나가 받는다 — 상기 명령은 다른 이벤트에 선다.
        wanted = host + ("_post_tool_use" if event == "PostToolUse" else "_reminder")
        command = next(
            h.get("commandWindows", h["command"]) if os.name == "nt" else h["command"]
            for group in groups[event]
            for h in group["hooks"]
            if wanted in h["command"]
        )
        result = subprocess.run(
            command,
            shell=True,
            input=json.dumps(
                dict(payload, hook_event_name=event, stop_hook_active=False)
            ),
            text=True,
            capture_output=True,
            timeout=5,
            cwd=tmp_path,
            env=environment,
            encoding="utf-8",
        )
        assert result.returncode == 0, result.stderr
        if event == "Stop" and not stopped:
            response = json.loads(result.stdout)
            assert "reason" in response or "hookSpecificOutput" in response
            stopped = True
        else:
            assert not result.stdout
