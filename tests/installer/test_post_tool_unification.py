"""PostToolUse 통합 이행 — 옛 두 그룹이 한 단위로 통합 그룹 하나가 된다.

과녁: 이행 표의 여섯 경우가 두 호스트에서 각각 서고, 남의 그룹·다른 이벤트·사람의
값은 보존되며, 두 번째 실행은 무동작이고, Claude 의 기계별 파일에 남은 옛 그룹은
공유 파일 기입보다 먼저 걷힌다.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List

import pytest

from lncontextservice.hooks import (
    claude_post_tool_use,
    claude_reminder,
    codex_post_tool_use,
    codex_reminder,
    post_tool_use,
)
from lncontextservice.installer import claude_hook_wiring as cc
from lncontextservice.installer import codex_hook_wiring as cx
from lninstallbase.config_verdict import STATE_DIFFERENT, STATE_SAME, STATE_STALE
from lninstallbase.install_outcome import STATE_WROTE
from lninstallbase.locations import InstallerLocations
from lncontextservice.installer.post_tool_merge import command_is_issued
from lncontextservice.installer.wiring_intent import WiringIntent

STAMP = "20260915T120000"
OTHER = {"matcher": "*", "hooks": [{"type": "command", "command": "echo theirs"}]}


def _intent() -> WiringIntent:
    return WiringIntent(InstallerLocations(interpreter="/기계/bin/python3", source_root="/작업/src"))


def _elsewhere() -> WiringIntent:
    return WiringIntent(InstallerLocations(interpreter="/old/bin/python3", source_root="/old/src"))


def _modules(groups: List[Dict[str, Any]]) -> List[str]:
    out: List[str] = []
    for group in groups:
        for handler in group["hooks"]:
            command = handler.get("command", "")
            out.append(command.split()[-1] if "lncontextservice." in command else command)
    return out


# ------------------------------------------------------------ Claude Code


def _claude_case(tmp_path: Path, groups: List[Dict[str, Any]], **top: Any) -> Path:
    path = cc.default_project_settings(tmp_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    document = {"hooks": {"PostToolUse": groups}, **top}
    path.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")
    return path


def _claude_after(path: Path) -> Dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


@pytest.mark.parametrize("old", [
    "file_only", "reminder_only", "both", "both_from_another_machine", "unified_plus_old",
])
def test_claude_legacy_post_tool_groups_become_one_unified_group(tmp_path: Path, old: str) -> None:
    mine, theirs = _intent(), _elsewhere()
    file_group = cc.LEGACY_FILE_OBSERVATION.group(theirs if "another" in old else mine)
    reminder_group = cc.LEGACY_POST_TOOL_REMINDER.group(theirs if "another" in old else mine)
    unified = cc.PLACEMENTS[0].group(mine)
    groups = {
        "file_only": [OTHER, file_group],
        "reminder_only": [reminder_group, OTHER],
        "both": [file_group, OTHER, reminder_group],
        "both_from_another_machine": [file_group, OTHER, reminder_group],
        "unified_plus_old": [unified, file_group, reminder_group, OTHER],
    }[old]
    path = _claude_case(tmp_path, groups, _설명="사람의 것")

    assert cc.judge_claude_hooks(_claude_after(path), mine).state == STATE_STALE
    outcome = cc.install_claude_hooks(tmp_path, mine, STAMP)
    assert outcome.state == STATE_WROTE, outcome
    after = _claude_after(path)
    assert after["_설명"] == "사람의 것"
    post = after["hooks"]["PostToolUse"]
    assert OTHER in post and post.count(OTHER) == 1
    ours = [group for group in post if group is not OTHER and group != OTHER]
    assert ours == [unified]  # 통합 하나 — 옛 것은 사라졌다
    # 통합은 첫 우리 자리에 선다(남의 그룹과의 순서 보존).
    first_ours = next(index for index, group in enumerate(groups) if group != OTHER)
    assert post.index(unified) == first_ours
    # 다른 이벤트는 «부재 → 기입»으로 함께 섰다.
    assert "SessionStart" in after["hooks"]
    again = cc.install_claude_hooks(tmp_path, mine, "20260916T000000")
    assert again.state != STATE_WROTE
    assert _claude_after(path) == after


def test_claude_user_modified_legacy_group_is_reported_not_migrated(tmp_path: Path) -> None:
    mine = _intent()
    tuned = cc.LEGACY_FILE_OBSERVATION.group(mine)
    tuned["hooks"][0]["timeout"] = 99
    path = _claude_case(tmp_path, [tuned, cc.LEGACY_POST_TOOL_REMINDER.group(mine)])
    before = path.read_bytes()
    outcome = cc.install_claude_hooks(tmp_path, mine, STAMP)
    assert outcome.state == STATE_DIFFERENT
    assert any("differs from what the installer issued" in line for line in outcome.detail)
    assert path.read_bytes() == before


def test_claude_a_command_with_extra_arguments_is_a_change_not_a_machine_value(tmp_path: Path) -> None:
    mine = _intent()
    edited = cc.LEGACY_FILE_OBSERVATION.group(mine)
    edited["hooks"][0]["command"] += " --custom"
    path = _claude_case(tmp_path, [edited])
    before = path.read_bytes()
    assert cc.install_claude_hooks(tmp_path, mine, STAMP).state == STATE_DIFFERENT
    assert path.read_bytes() == before


def test_claude_two_unified_groups_are_a_running_twice_risk(tmp_path: Path) -> None:
    unified = cc.PLACEMENTS[0].group(_intent())
    path = _claude_case(tmp_path, [unified, unified])
    outcome = cc.install_claude_hooks(tmp_path, _intent(), STAMP)
    assert outcome.state == STATE_DIFFERENT
    assert any("running twice" in line for line in outcome.detail)
    assert len(_claude_after(path)["hooks"]["PostToolUse"]) == 2


def test_claude_old_groups_in_the_local_file_are_evicted_before_the_shared_write(tmp_path: Path) -> None:
    mine = _intent()
    local = cc.local_project_settings(tmp_path)
    local.parent.mkdir(parents=True)
    local.write_text(json.dumps({"permissions": {"allow": ["Bash(ls:*)"]}, "hooks": {
        "PostToolUse": [cc.LEGACY_FILE_OBSERVATION.group(_elsewhere()),
                        cc.LEGACY_POST_TOOL_REMINDER.group(_elsewhere())],
    }}), encoding="utf-8")
    outcome = cc.install_claude_hooks(tmp_path, mine, STAMP)
    assert outcome.state == STATE_WROTE
    evicted = json.loads(local.read_text(encoding="utf-8"))
    assert evicted["permissions"] == {"allow": ["Bash(ls:*)"]}
    assert not evicted.get("hooks", {}).get("PostToolUse")
    shared = _claude_after(cc.default_project_settings(tmp_path))
    assert _modules(shared["hooks"]["PostToolUse"]) == [claude_post_tool_use.__name__]
    assert claude_reminder.__name__ not in _modules(shared["hooks"]["PostToolUse"])
    assert post_tool_use.__name__ not in _modules(shared["hooks"]["PostToolUse"])


# ------------------------------------------------------------ Codex


def _former_form(group: Dict[str, Any], intent: WiringIntent, module: str) -> Dict[str, Any]:
    """설치기가 launcher 꼴 이전에 Codex 에 쓰던 ``PYTHONPATH=… <인터프리터> -m <모듈>`` 그룹(설계 이전)."""
    handler = dict(group["hooks"][0], command=intent.hook_command(module))
    return dict(group, hooks=[handler])


def _codex_case(tmp_path: Path, groups: List[Dict[str, Any]]) -> Path:
    path = tmp_path / "hooks.json"
    path.write_text(json.dumps({"hooks": {"PostToolUse": groups}}), encoding="utf-8")
    return path


@pytest.mark.parametrize("old", ["file_only", "reminder_only", "both", "older_apply_patch_form"])
def test_codex_legacy_post_tool_groups_become_one_unified_group(tmp_path: Path, old: str) -> None:
    mine = _intent()
    file_group = cx.LEGACY_FILE_OBSERVATION.group(mine)
    if old == "older_apply_patch_form":
        file_group = dict(file_group, matcher="^apply_patch$")
    reminder_group = cx.LEGACY_POST_TOOL_REMINDER.group(mine)
    groups = {
        "file_only": [OTHER, file_group],
        "reminder_only": [reminder_group],
        "both": [file_group, OTHER, reminder_group],
        "older_apply_patch_form": [file_group],
    }[old]
    path = _codex_case(tmp_path, groups)
    outcome = cx.install_codex_hooks(path, tmp_path / "config.toml", mine, STAMP, "codex")
    assert outcome.state == STATE_WROTE, outcome
    post = json.loads(path.read_text(encoding="utf-8"))["hooks"]["PostToolUse"]
    ours = [group for group in post if group != OTHER]
    assert ours == [cx.POST_TOOL_USE.group(mine)]
    assert post.count(OTHER) == (1 if OTHER in groups else 0)
    assert codex_reminder.__name__ not in _modules(ours) and post_tool_use.__name__ not in _modules(ours)
    assert cx.judge_codex_hooks(json.loads(path.read_text(encoding="utf-8")), mine).state == STATE_SAME
    again = cx.install_codex_hooks(path, tmp_path / "config.toml", mine, "20260916T000000", "codex")
    assert again.state == STATE_SAME


def test_codex_file_group_from_another_interpreter_still_counts_as_issued(tmp_path: Path) -> None:
    """기계 유래 칸(명령의 인터프리터·소스 뿌리)만 다른 옛 그룹은 발행 꼴이다."""
    path = _codex_case(tmp_path, [cx.LEGACY_FILE_OBSERVATION.group(_elsewhere())])
    outcome = cx.install_codex_hooks(path, tmp_path / "config.toml", _intent(), STAMP, "codex")
    assert outcome.state == STATE_WROTE
    post = json.loads(path.read_text(encoding="utf-8"))["hooks"]["PostToolUse"]
    assert _modules(post) == [codex_post_tool_use.__name__]


def test_command_shapes_the_installer_issues() -> None:
    assert command_is_issued("ln-context-hook lncontextservice.hooks.post_tool_use", "lncontextservice.hooks.post_tool_use", {})
    assert command_is_issued("PYTHONPATH='/a b/src' '/x/python3' -m lncontextservice.hooks.post_tool_use",
                             "lncontextservice.hooks.post_tool_use", {})
    assert not command_is_issued("PYTHONPATH=/a/src /x/python3 -m lncontextservice.hooks.post_tool_use --custom",
                                 "lncontextservice.hooks.post_tool_use", {})
    assert command_is_issued("C:\\py\\python.exe", "lncontextservice.hooks.post_tool_use",
                             {"args": ["-X", "utf8", "-m", "lncontextservice.hooks.post_tool_use"]})


# ------------------------------------------------------ 설계·915


def test_claude_a_different_shared_file_leaves_the_local_file_untouched(tmp_path: Path) -> None:
    """공유 파일이 «상이»면 기계별 파일의 옛 그룹도 걷지 않는다 — 어느 파일도 안 쓴다."""
    mine = _intent()
    tuned = cc.LEGACY_FILE_OBSERVATION.group(mine)
    tuned["hooks"][0]["timeout"] = 99
    shared = _claude_case(tmp_path, [tuned])
    local = cc.local_project_settings(tmp_path)
    local.write_text(json.dumps({"hooks": {"PostToolUse": [cc.LEGACY_POST_TOOL_REMINDER.group(mine)]}}),
    encoding="utf-8",
)
    before = (shared.read_bytes(), local.read_bytes())
    outcome = cc.install_claude_hooks(tmp_path, mine, STAMP)
    assert outcome.state == STATE_DIFFERENT
    assert (shared.read_bytes(), local.read_bytes()) == before
    assert not list(local.parent.glob("*ln-context-backup*"))


def test_claude_a_local_group_with_a_user_handler_is_reported_and_kept(tmp_path: Path) -> None:
    """우리 그룹에 사람이 핸들러를 더했으면 걷지 않고 두 파일 다 무변경으로 보고한다."""
    mine = _intent()
    local = cc.local_project_settings(tmp_path)
    local.parent.mkdir(parents=True)
    mixed = cc.LEGACY_POST_TOOL_REMINDER.group(mine)
    mixed["hooks"].append({"type": "command", "command": "echo mine"})
    local.write_text(json.dumps({"hooks": {"PostToolUse": [mixed]}}), encoding="utf-8")
    before = local.read_bytes()
    outcome = cc.install_claude_hooks(tmp_path, mine, STAMP)
    assert outcome.state == STATE_DIFFERENT
    assert any("differs from what the installer issued" in line for line in outcome.detail)
    assert local.read_bytes() == before
    assert not cc.default_project_settings(tmp_path).exists()


def test_legacy_roles_from_different_sources_are_not_merged(tmp_path: Path) -> None:
    """파일 관측은 /one, 상기는 /two 를 부르면 설치기가 한쪽을 고르지 않는다."""
    one = WiringIntent(InstallerLocations(interpreter="/one/python", source_root="/one/src"))
    two = WiringIntent(InstallerLocations(interpreter="/two/python", source_root="/two/src"))
    path = _codex_case(tmp_path, [
        _former_form(cx.LEGACY_FILE_OBSERVATION.group(one), one, cx.LEGACY_FILE_OBSERVATION.module),
        _former_form(cx.LEGACY_POST_TOOL_REMINDER.group(two), two, cx.LEGACY_POST_TOOL_REMINDER.module),
    ])
    before = path.read_bytes()
    outcome = cx.install_codex_hooks(path, tmp_path / "config.toml", _intent(), STAMP, "codex")
    assert outcome.state == STATE_DIFFERENT
    assert any("different sources or interpreters" in line for line in outcome.detail)
    assert path.read_bytes() == before


def test_windows_command_with_an_extra_interpreter_option_is_a_change(tmp_path: Path) -> None:
    """The design commandWindows 의 -S 같은 옵션은 기계 값이 아니라 변경값 — 이행하지 않는다."""
    from lncontextservice.installer.post_tool_merge import ms_crt_argv

    windows = WiringIntent(
        InstallerLocations(interpreter=r"C:\py\python.exe", source_root=r"C:\src"), windows_flag=True,
    )
    group = cx.LEGACY_FILE_OBSERVATION.group(windows)
    issued = group["hooks"][0]["commandWindows"]
    assert ms_crt_argv(issued)[0] == r"C:\py\python.exe"
    group["hooks"][0]["commandWindows"] = issued.replace("-X utf8", "-X utf8 -S")
    path = _codex_case(tmp_path, [group])
    before = path.read_bytes()
    outcome = cx.install_codex_hooks(path, tmp_path / "config.toml", windows, STAMP, "codex")
    assert outcome.state == STATE_DIFFERENT
    assert path.read_bytes() == before
    # 접미부만 같은 줄도 발행 꼴이 아니다.
    group["hooks"][0]["commandWindows"] = r"C:\py\python.exe -S -m " + post_tool_use.__name__
    path.write_text(json.dumps({"hooks": {"PostToolUse": [group]}}), encoding="utf-8")
    assert cx.install_codex_hooks(path, tmp_path / "config.toml", windows, STAMP, "codex").state == STATE_DIFFERENT


# ------------------------------------------------------ 설계


@pytest.mark.parametrize("tuned", ["timeout", "matcher"])
def test_claude_a_local_group_with_a_tuned_value_is_kept_and_reported(tmp_path: Path, tuned: str) -> None:
    """기계별 파일의 우리 그룹이라도 timeout·matcher 를 사람이 고쳤으면 걷지 않는다."""
    mine = _intent()
    local = cc.local_project_settings(tmp_path)
    local.parent.mkdir(parents=True)
    group = cc.LEGACY_POST_TOOL_REMINDER.group(mine)
    if tuned == "timeout":
        group["hooks"][0]["timeout"] = 99
    else:
        group["matcher"] = "^Write$"
    local.write_text(json.dumps({"hooks": {"PostToolUse": [group]}}), encoding="utf-8")
    before = local.read_bytes()
    outcome = cc.install_claude_hooks(tmp_path, mine, STAMP)
    assert outcome.state == STATE_DIFFERENT
    assert local.read_bytes() == before
    assert not cc.default_project_settings(tmp_path).exists()


def test_claude_a_local_group_from_another_machine_is_still_evicted(tmp_path: Path) -> None:
    """명령 줄의 기계 값만 다른 옛 그룹은 발행 꼴이라 걷힌다(922 의 반대편)."""
    local = cc.local_project_settings(tmp_path)
    local.parent.mkdir(parents=True)
    local.write_text(json.dumps({"hooks": {"PostToolUse": [cc.LEGACY_FILE_OBSERVATION.group(_elsewhere())]}}),
    encoding="utf-8",
)
    outcome = cc.install_claude_hooks(tmp_path, _intent(), STAMP)
    assert outcome.state == STATE_WROTE
    assert not json.loads(local.read_text(encoding="utf-8")).get("hooks", {}).get("PostToolUse")


def test_a_unified_group_and_a_legacy_group_from_different_sources_are_not_merged(tmp_path: Path) -> None:
    """통합 /one + 옛 상기 /two 도 실행 정체성 불일치라 무변경이다."""
    one = WiringIntent(InstallerLocations(interpreter="/one/python", source_root="/one/src"))
    two = WiringIntent(InstallerLocations(interpreter="/two/python", source_root="/two/src"))
    path = _codex_case(tmp_path, [
        _former_form(cx.POST_TOOL_USE.group(one), one, cx.POST_TOOL_USE.module),
        _former_form(cx.LEGACY_POST_TOOL_REMINDER.group(two), two, cx.LEGACY_POST_TOOL_REMINDER.module),
    ])
    before = path.read_bytes()
    outcome = cx.install_codex_hooks(path, tmp_path / "config.toml", _intent(), STAMP, "codex")
    assert outcome.state == STATE_DIFFERENT
    assert any("different sources or interpreters" in line for line in outcome.detail)
    assert path.read_bytes() == before
    # 같은 소스면 옛 것만 걷히고 통합은 이 기계 값으로 오른다.
    path.write_text(json.dumps({"hooks": {"PostToolUse": [
        cx.POST_TOOL_USE.group(one), cx.LEGACY_POST_TOOL_REMINDER.group(one)]}}), encoding="utf-8")
    assert cx.install_codex_hooks(path, tmp_path / "config.toml", _intent(), STAMP, "codex").state == STATE_WROTE
    post = json.loads(path.read_text(encoding="utf-8"))["hooks"]["PostToolUse"]
    assert post == [cx.POST_TOOL_USE.group(_intent())]


# ------------------------------------------------------ 세 번째 설계


def test_claude_both_backups_are_taken_before_any_write(tmp_path: Path) -> None:
    """공유 백업 자리가 막혀 있으면 기계별 파일도 그대로다 — 첫 쓰기 전에 둘 다 백업."""
    mine = _intent()
    shared = _claude_case(tmp_path, [])
    local = cc.local_project_settings(tmp_path)
    local.write_text(json.dumps({"hooks": {"PostToolUse": [cc.LEGACY_POST_TOOL_REMINDER.group(mine)]}}),
    encoding="utf-8",
)
    shared.with_name(f"{shared.name}.ln-context-backup-{STAMP}").write_text("taken", encoding="utf-8")
    before = (shared.read_bytes(), local.read_bytes())
    with pytest.raises(FileExistsError):
        cc.install_claude_hooks(tmp_path, mine, STAMP)
    assert (shared.read_bytes(), local.read_bytes()) == before


def test_claude_a_failed_shared_write_after_the_local_eviction_names_the_missing_hooks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """기계별 파일을 비운 뒤 공유 쓰기가 실패하면 무엇이 비었는지 크게 말하고 재실행이 수렴한다."""
    mine = _intent()
    shared = _claude_case(tmp_path, [])
    local = cc.local_project_settings(tmp_path)
    local.write_text(json.dumps({"hooks": {"PostToolUse": [cc.LEGACY_POST_TOOL_REMINDER.group(mine)]}}),
    encoding="utf-8",
)
    real_write = cc._write
    calls: List[Path] = []

    def failing(path: Path, document) -> None:
        calls.append(path)
        if path == shared:
            raise OSError("disk says no")
        real_write(path, document)

    monkeypatch.setattr(cc, "_write", failing)
    outcome = cc.install_claude_hooks(tmp_path, mine, STAMP)
    assert outcome.failed
    assert any("missing until the same command runs again" in line and "PostToolUse" in line
               for line in outcome.detail)
    assert not json.loads(local.read_text(encoding="utf-8")).get("hooks", {}).get("PostToolUse")
    monkeypatch.setattr(cc, "_write", real_write)
    again = cc.install_claude_hooks(tmp_path, mine, "20260916T000000")
    assert again.state == STATE_WROTE
    assert _modules(_claude_after(shared)["hooks"]["PostToolUse"]) == [claude_post_tool_use.__name__]


def test_claude_shared_and_local_groups_from_different_sources_are_not_merged(tmp_path: Path) -> None:
    """공유의 옛 파일 관측 /one 과 기계별의 옛 상기 /two 는 합치지 않는다.

    launcher 이전의 절대경로 문면(``PYTHONPATH=… python -m …``)이 그 자리다 — 지금
    항목은 기계 값이 없어 정체성이 갈릴 수 없다.
    """
    one = WiringIntent(InstallerLocations(interpreter="/one/python", source_root="/one/src"))
    two = WiringIntent(InstallerLocations(interpreter="/two/python", source_root="/two/src"))

    def absolute(placement, intent):
        group = placement.group(intent)
        group["hooks"][0]["command"] = intent.hook_command(placement.handlers[0].module)
        return group

    shared = _claude_case(tmp_path, [absolute(cc.LEGACY_FILE_OBSERVATION, one)])
    local = cc.local_project_settings(tmp_path)
    local.write_text(json.dumps({"hooks": {"PostToolUse": [absolute(cc.LEGACY_POST_TOOL_REMINDER, two)]}}),
    encoding="utf-8",
)
    before = (shared.read_bytes(), local.read_bytes())
    outcome = cc.install_claude_hooks(tmp_path, _intent(), STAMP)
    assert outcome.state == STATE_DIFFERENT
    assert any("shared and the machine-local" in line for line in outcome.detail)
    assert (shared.read_bytes(), local.read_bytes()) == before
    assert not list(local.parent.glob("*ln-context-backup*"))
    # 같은 소스면 이행한다 — 기계별은 비고 공유는 통합 하나.
    local.write_text(json.dumps({"hooks": {"PostToolUse": [absolute(cc.LEGACY_POST_TOOL_REMINDER, one)]}}),
    encoding="utf-8",
)
    assert cc.install_claude_hooks(tmp_path, _intent(), STAMP).state == STATE_WROTE
    assert _modules(_claude_after(shared)["hooks"]["PostToolUse"]) == [claude_post_tool_use.__name__]


# ------------------------------------------------------ 네 번째 설계


@pytest.mark.parametrize("order", ["two_then_one", "one_then_two"])
def test_claude_duplicate_local_roles_are_refused_regardless_of_order(tmp_path: Path, order: str) -> None:
    """기계별 파일에 같은 역할이 둘이면 순서와 무관하게 두 파일 다 무변경이다."""
    one = WiringIntent(InstallerLocations(interpreter="/one/python", source_root="/one/src"))
    two = WiringIntent(InstallerLocations(interpreter="/two/python", source_root="/two/src"))

    def absolute(placement, intent):
        group = placement.group(intent)
        group["hooks"][0]["command"] = intent.hook_command(placement.handlers[0].module)
        return group

    shared = _claude_case(tmp_path, [absolute(cc.LEGACY_FILE_OBSERVATION, one)])
    local = cc.local_project_settings(tmp_path)
    pair = [absolute(cc.LEGACY_POST_TOOL_REMINDER, two), absolute(cc.LEGACY_POST_TOOL_REMINDER, one)]
    if order == "one_then_two":
        pair.reverse()
    local.write_text(json.dumps({"hooks": {"PostToolUse": pair}}), encoding="utf-8")
    before = (shared.read_bytes(), local.read_bytes())
    outcome = cc.install_claude_hooks(tmp_path, _intent(), STAMP)
    assert outcome.state == STATE_DIFFERENT
    assert any("running twice" in line for line in outcome.detail)
    assert (shared.read_bytes(), local.read_bytes()) == before
    assert not list(local.parent.glob("*ln-context-backup*"))
