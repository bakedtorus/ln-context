"""hook_presence — which of our hook events are missing, read from the wiring tables.

The judgement reads «ours» from claude_hook_wiring / codex_hook_wiring, so the documents these tests build come from
the same tables (``expected_groups``) instead of hand-written hook lines.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict

from lncontextservice.installer import claude_hook_wiring, codex_hook_wiring
from lncontextservice.installer.hook_presence import (
    HOST_CLAUDE,
    HOST_CODEX,
    claude_presence,
    claude_user_presence,
    codex_presence,
    missing_events,
)
from lncontextservice.installer.wiring_intent import WiringIntent
from lninstallbase.locations import InstallerLocations


def _intent() -> WiringIntent:
    return WiringIntent(InstallerLocations.from_runtime())


def _claude_document() -> Dict[str, Any]:
    return {"hooks": claude_hook_wiring.expected_groups(_intent())}


def _write(path: Path, document: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document), encoding="utf-8")


def test_every_event_of_the_table_is_missing_from_empty_settings() -> None:
    events = tuple(dict.fromkeys(placement.event for placement in claude_hook_wiring.PLACEMENTS))
    assert missing_events(HOST_CLAUDE, [{}]) == events
    assert missing_events(HOST_CLAUDE, [_claude_document()]) == ()


def test_one_event_missing_is_named_alone() -> None:
    document = _claude_document()
    del document["hooks"]["SessionStart"]
    assert missing_events(HOST_CLAUDE, [document]) == ("SessionStart",)


def test_a_group_of_someone_else_does_not_count_as_ours() -> None:
    foreign = {"hooks": {"SessionStart": [{"matcher": "*", "hooks": [{"type": "command", "command": "echo hi"}]}]}}
    assert "SessionStart" in missing_events(HOST_CLAUDE, [foreign])


def test_the_absorbed_legacy_form_still_counts_as_wired() -> None:
    document = _claude_document()
    legacy = claude_hook_wiring.LEGACY_FILE_OBSERVATION.group(_intent())
    document["hooks"]["PostToolUse"] = [legacy]
    assert missing_events(HOST_CLAUDE, [document]) == ()


def test_the_project_and_user_files_are_read_together(tmp_path: Path) -> None:
    project, home = tmp_path / "project", tmp_path / "home"
    project.mkdir()
    absent = claude_presence(project, home)
    assert absent.missing_events and not absent.unread and not absent.complete()

    _write(home / ".claude" / "settings.json", _claude_document())
    assert claude_presence(project, home).complete()


def test_a_file_that_cannot_be_read_is_unread_not_missing(tmp_path: Path) -> None:
    project, home = tmp_path / "project", tmp_path / "home"
    broken = project / ".claude" / "settings.json"
    broken.parent.mkdir(parents=True)
    broken.write_text("{ not json", encoding="utf-8")
    presence = claude_presence(project, home)
    assert [one.path for one in presence.unread] == [broken]
    assert "JSONDecodeError" in presence.unread[0].reason

    _write(broken, ["a list, not an object"])
    assert "not an object" in claude_presence(project, home).unread[0].reason


def test_codex_reads_the_user_hooks_file(tmp_path: Path) -> None:
    codex_home = tmp_path / "codex"
    assert codex_presence(codex_home).missing_events
    _write(codex_home / "hooks.json", {"hooks": codex_hook_wiring.expected_groups(_intent())})
    presence = codex_presence(codex_home)
    assert presence.host == HOST_CODEX and presence.complete()


def test_the_user_presence_counts_only_the_global_form(tmp_path: Path) -> None:
    """사용자 훅은 ``ln-context-hook --global …`` 꼴만 센다 — launcher 가 다른 명령을 끝내므로."""
    home = tmp_path / "home"
    intent = _intent()
    _write(home / ".claude" / "settings.json", {"hooks": claude_hook_wiring.expected_groups(intent)})
    assert claude_user_presence(home).missing_events  # 옛 프로젝트 꼴
    _write(home / ".claude" / "settings.json",
           {"hooks": claude_hook_wiring.expected_groups(claude_hook_wiring.UserHookIntent.of(intent))})
    assert claude_user_presence(home).complete()
