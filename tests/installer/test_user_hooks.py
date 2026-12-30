"""Claude Code's hooks stand in the user settings; the project layer writes none."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict

from lncontextservice.installer import claude_hook_wiring as cc
from lncontextservice.installer import codex_hook_wiring as cx
from lncontextservice.installer.wiring_intent import WiringIntent
from lninstallbase.config_verdict import STATE_DIFFERENT, STATE_SAME
from lninstallbase.install_outcome import STATE_SKIPPED, STATE_WROTE
from lninstallbase.locations import InstallerLocations

STAMP = "20261115T000000"
FOREIGN = {"matcher": "*", "hooks": [{"type": "command", "command": "/usr/local/bin/my-own-hook"}]}


def _intent() -> WiringIntent:
    return WiringIntent(InstallerLocations.from_runtime())


def _read(path: Path) -> Dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _write(path: Path, document: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document), encoding="utf-8")


def test_the_user_settings_get_the_global_groups_and_a_rerun_is_same(tmp_path: Path) -> None:
    home = tmp_path / "home"
    settings = home / ".claude" / "settings.json"
    _write(settings, {"env": {"KEEP": "1"}, "hooks": {"Stop": [FOREIGN]}})
    outcome = cc.install_claude_user_hooks(home, _intent(), STAMP)
    assert outcome.state == STATE_WROTE, outcome
    document = _read(settings)
    assert document["env"] == {"KEEP": "1"} and FOREIGN in document["hooks"]["Stop"]
    commands = [handler["command"] for groups in document["hooks"].values() for group in groups
                for handler in group["hooks"] if handler["command"].startswith("ln-context-hook")]
    assert commands and all(command.startswith("ln-context-hook --global lncontextservice.") for command in commands)
    assert {event for event in document["hooks"]} == {placement.event for placement in cc.PLACEMENTS}
    before = settings.read_bytes()
    assert cc.install_claude_user_hooks(home, _intent(), STAMP).state == STATE_SAME
    assert settings.read_bytes() == before


def test_groups_of_the_project_form_in_the_user_settings_are_upgraded_in_place(tmp_path: Path) -> None:
    home = tmp_path / "home"
    settings = home / ".claude" / "settings.json"
    _write(settings, {"hooks": cc.expected_groups(_intent())})  # ln-context-hook <module>, no --global
    outcome = cc.install_claude_user_hooks(home, _intent(), STAMP)
    assert outcome.state == STATE_WROTE, outcome
    assert _read(settings)["hooks"] == cc.expected_groups(cc.UserHookIntent.of(_intent()))


def test_a_person_s_change_to_our_group_is_reported_not_overwritten(tmp_path: Path) -> None:
    home = tmp_path / "home"
    settings = home / ".claude" / "settings.json"
    groups = cc.expected_groups(cc.UserHookIntent.of(_intent()))
    groups["SessionStart"][0]["matcher"] = "startup"
    _write(settings, {"hooks": groups})
    before = settings.read_bytes()
    assert cc.install_claude_user_hooks(home, _intent(), STAMP).state == STATE_DIFFERENT
    assert settings.read_bytes() == before


def test_a_machine_where_claude_code_never_ran_is_skipped(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    assert cc.install_claude_user_hooks(home, _intent(), STAMP).state == STATE_SKIPPED
    assert not (home / ".claude").exists()


def test_a_former_codex_group_is_rewritten_to_the_launcher_form(tmp_path: Path) -> None:
    intent = _intent()
    path = tmp_path / "hooks.json"
    former = cx.SESSION_START.group(intent)
    former["hooks"][0]["command"] = intent.hook_command(cx.SESSION_START.module)  # PYTHONPATH=… python -m …
    _write(path, {"hooks": {"SessionStart": [former]}})
    outcome = cx.install_codex_hooks(path, tmp_path / "config.toml", intent, STAMP, "codex")
    assert outcome.state == STATE_WROTE, outcome
    (group,) = _read(path)["hooks"]["SessionStart"]
    assert group["hooks"][0]["command"] == f"ln-context-hook --global {cx.SESSION_START.module}"


def test_the_project_layer_leaves_the_shared_settings_as_they_are(tmp_path: Path) -> None:
    project = tmp_path / "project"
    shared = cc.default_project_settings(project)
    _write(shared, {"hooks": cc.expected_groups(_intent())})
    before = shared.read_bytes()
    outcome = cc.report_project_hooks(project, _intent(), STAMP)
    assert outcome.state == STATE_SAME and "do nothing now" in outcome.why
    assert shared.read_bytes() == before

    local = cc.local_project_settings(project)
    _write(local, {"hooks": {"PostToolUse": [cc.LEGACY_POST_TOOL_REMINDER.group(_intent())]}, "permissions": {}})
    outcome = cc.report_project_hooks(project, _intent(), STAMP)
    assert outcome.state == STATE_WROTE and _read(local) == {"permissions": {}}
    assert shared.read_bytes() == before

    empty = tmp_path / "empty"
    outcome = cc.report_project_hooks(empty, _intent(), STAMP)
    assert outcome.state == STATE_SAME and "no hook of ours" in outcome.why
    assert not (empty / ".claude").exists()
