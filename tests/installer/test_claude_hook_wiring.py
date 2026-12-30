"""CC 세션 연속 공급 훅 넷의 프로젝트 배선 — 멱등·비파괴·남의 것 보존.

★**전부 ``tmp_path`` 안에서 돈다.** 이 저장소의 ``.claude/settings.json`` 은 실제로
도는 배선이고 사람이 주석까지 적어 둔 파일이라, 시험이 그 자리를 겨누는 일이 없어야
한다. 뒤쪽 문은 ``tests/conftest.py`` 의 autouse 가드가 닫는다 — 여기서 실수로 실
경로를 넘겨도 그 자리에서 죽는다.
"""

from __future__ import annotations

import io
import json
from pathlib import Path
from typing import Any, Dict, List

from lncontextservice.hooks import session_start
from lncontextservice.installer.claude_hook_wiring import (
    MATCHER,
    default_project_settings,
    expected_groups,
    PLACEMENTS,
    install_claude_hooks,
    judge_claude_hooks,
)
from lncontextservice.installer.claude_wiring import BACKUP_INFIX
from lninstaller.cli import main
from lninstallbase.config_verdict import (
    STATE_ABSENT,
    STATE_DIFFERENT,
    STATE_SAME,
)
from lninstallbase.install_outcome import STATE_WROTE
from lninstallbase.locations import InstallerLocations
from lninstallbase.installer_names import PROJECT_VERB
from lncontextservice.installer.wiring_intent import WiringIntent

STAMP = "20260908T120000"


def _intent() -> WiringIntent:
    return WiringIntent(
        InstallerLocations(
            interpreter="/기계 경로/bin/python3",
            source_root="/작업 저장소/src",
        )
    )


def _settings(project: Path, document: object) -> Path:
    """그 프로젝트에 설정 파일 하나를 미리 놓는다."""
    path = default_project_settings(project)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(document, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return path


def _standing(document: Dict[str, Any]) -> Dict[str, List[Any]]:
    hooks = document["hooks"]
    assert isinstance(hooks, dict)
    return hooks


def _commands(document: Dict[str, Any]) -> List[str]:
    """그 설정이 실제로 세우는 훅 명령 전부 — 순서 그대로."""
    return [
        handler["command"]
        for groups in _standing(document).values()
        for group in groups
        for handler in group["hooks"]
    ]


# ------------------------------------------------------------------ 기대값


def test_hook_commands_are_derived_from_the_wiring_intent() -> None:
    intent = _intent()
    groups = expected_groups(intent)
    commands = [h["command"] for event_groups in groups.values()
                for group in event_groups for h in group["hooks"]]
    assert sorted(commands) == sorted(intent.hook_command_neutral(h.module)
                                     for p in PLACEMENTS for h in p.handlers)
    # 기계 값(인터프리터·소스 뿌리)은 항목에 없다 — launcher 가 기계마다 진다.
    assert not any("작업 저장소" in command or "기계 경로" in command for command in commands)


def test_reminder_is_independent_of_file_observation() -> None:
    groups = expected_groups(_intent())
    assert len(groups["PostToolUse"]) == 1  # 통합 진입점 하나 — 관측·상기가 한 프로세스
    assert len(groups["PreCompact"][0]["hooks"]) == 2
    assert groups["PostToolUse"][0]["matcher"] == MATCHER
    assert len(groups["Stop"]) == 1
    assert all(h["type"] == "command" and h["timeout"] > 0
               for gs in groups.values() for g in gs for h in g["hooks"])


# -------------------------------------------------------------- 부재 → 기입


def test_파일이_없는_프로젝트에_기입되고_훅_넷이_선다(tmp_path: Path) -> None:
    outcome = install_claude_hooks(tmp_path, _intent(), STAMP)

    assert outcome.state == STATE_WROTE
    path = default_project_settings(tmp_path)
    document = json.loads(path.read_text(encoding="utf-8"))
    assert _standing(document) == {
        event: group for event, group in expected_groups(_intent()).items()
    }
    assert len(_commands(document)) == sum(len(p.handlers) for p in PLACEMENTS)
    # 없던 파일을 지은 자리에는 백업을 뜰 원본이 없다.
    assert list(path.parent.glob(f"*{BACKUP_INFIX}*")) == []


def test_기입_전에_백업이_뜬다(tmp_path: Path) -> None:
    path = _settings(tmp_path, {"_설명": "사람이 쓴 것"})
    before = path.read_bytes()

    outcome = install_claude_hooks(tmp_path, _intent(), STAMP)

    backup = path.with_name(f"{path.name}{BACKUP_INFIX}{STAMP}")
    assert backup.read_bytes() == before
    assert f"backup {backup}" in outcome.detail


# ------------------------------------------------------------------ 동일


def test_이미_정확히_같으면_한_바이트도_안_건드린다(tmp_path: Path) -> None:
    install_claude_hooks(tmp_path, _intent(), STAMP)
    path = default_project_settings(tmp_path)
    before, stamped = path.read_bytes(), path.stat().st_mtime_ns

    outcome = install_claude_hooks(tmp_path, _intent(), "20260909T000000")

    assert outcome.state == STATE_SAME
    assert path.read_bytes() == before
    assert path.stat().st_mtime_ns == stamped
    assert list(path.parent.iterdir()) == [path]


# ------------------------------------------------------------------ 상이


def test_우리_모듈이_있는데_다르면_덮지_않고_차이를_말한다(
    tmp_path: Path,
) -> None:
    altered = expected_groups(_intent())
    altered["SessionStart"][0]["hooks"][0]["timeout"] = 99
    path = _settings(
        tmp_path,
        {"hooks": {event: group for event, group in altered.items()}},
    )
    before = path.read_bytes()

    outcome = install_claude_hooks(tmp_path, _intent(), STAMP)

    assert outcome.state == STATE_DIFFERENT
    assert outcome.loud()
    spoken = "\n".join(outcome.detail)
    assert "SessionStart" in spoken and "timeout" in spoken
    assert path.read_bytes() == before
    assert list(path.parent.glob(f"*{BACKUP_INFIX}*")) == []
    # ★차이 다음에 **다음 걸음**이 온다 — 그대로 둘 것인가, 지우고 다시 세울
    # 것인가. 이름으로 부를 칸이 없는 자리라 핸들러 명령의 표식으로 부른다.
    # 그 다음 걸음은 «상이»의 조치 줄이다 — 지우지 말라는 것이 먼저이고, 설치기의 값을 원할 때 지울 자리가
    # 뒤에 선다.
    guidance = outcome.action
    assert guidance.startswith("do not delete it") and "leaving it as it stands" in guidance
    assert (
        f'delete the hook group(s) under "hooks" in {path} whose handler '
        'command contains "ln-context-hook lncontextservice."' in guidance
    )
    assert "run the same command again" in guidance


def test_같은_모듈을_다른_경로로_부르면_부재로_치지_않는다(
    tmp_path: Path,
) -> None:
    """«비슷한 것»을 부재로 치면 같은 훅이 세션마다 두 번 돈다.

    우리 모듈을 다른 경로로 부르는 그룹은 우리 것이다 — 덧붙이지 않고, 명령 줄은
    설치기 소유 칸이라 제자리에서 launcher 한 줄로 올린다.
    """
    theirs = {
        "matcher": "*",
        "hooks": [
            {
                "type": "command",
                "command": f"/다른/python3 -m {session_start.__name__}",
            }
        ],
    }
    path = _settings(tmp_path, {"hooks": {"SessionStart": [theirs]}})

    outcome = install_claude_hooks(tmp_path, _intent(), STAMP)

    assert outcome.state == STATE_WROTE
    document = json.loads(path.read_text(encoding="utf-8"))
    assert len(document["hooks"]["SessionStart"]) == 1
    assert document["hooks"]["SessionStart"][0] == expected_groups(_intent())["SessionStart"][0]


def test_우리_그룹이_둘이면_중복으로_돌_위험을_말한다(tmp_path: Path) -> None:
    ours = expected_groups(_intent())["PreCompact"][0]
    path = _settings(tmp_path, {"hooks": {"PreCompact": [ours, ours]}})
    before = path.read_bytes()

    outcome = install_claude_hooks(tmp_path, _intent(), STAMP)

    assert outcome.state == STATE_DIFFERENT
    assert "twice" in "\n".join(outcome.detail)
    assert path.read_bytes() == before


# ------------------------------------------------------------- 남의 것 보존


def test_남의_훅은_다른_이벤트도_같은_이벤트도_보존된다(
    tmp_path: Path,
) -> None:
    elsewhere = {
        "matcher": "*",
        "hooks": [{"type": "command", "command": "echo 남의 Stop 훅"}],
    }
    alongside = {
        "matcher": "Edit",
        "hooks": [{"type": "command", "command": "echo 남의 PostToolUse 훅"}],
    }
    _settings(
        tmp_path,
        {"hooks": {"Stop": [elsewhere], "PostToolUse": [alongside]}},
    )

    outcome = install_claude_hooks(tmp_path, _intent(), STAMP)

    assert outcome.state == STATE_WROTE
    document = json.loads(
        default_project_settings(tmp_path).read_text(encoding="utf-8")
    )
    standing = _standing(document)
    assert standing["Stop"] == [elsewhere] + expected_groups(_intent())["Stop"]
    assert standing["PostToolUse"] == [
        alongside,
        *expected_groups(_intent())["PostToolUse"],
    ]
    assert len(_commands(document)) == 2 + sum(len(p.handlers) for p in PLACEMENTS)


def test_사람이_쓴_최상위_키가_보존된다(tmp_path: Path) -> None:
    """실물의 ``_설명`` 류 주석 키는 사람의 글이라 우리가 짓지도 지우지도 않는다."""
    _settings(
        tmp_path,
        {
            "_설명": "이 워크트리 전용 훅.",
            "permissions": {"allow": ["Bash(git status)"]},
        },
    )

    install_claude_hooks(tmp_path, _intent(), STAMP)

    document = json.loads(
        default_project_settings(tmp_path).read_text(encoding="utf-8")
    )
    assert document["_설명"] == "이 워크트리 전용 훅."
    assert document["permissions"] == {"allow": ["Bash(git status)"]}


def test_이벤트_하나만_서_있으면_나머지만_채운다(tmp_path: Path) -> None:
    standing = expected_groups(_intent())["SessionStart"][0]
    _settings(tmp_path, {"hooks": {"SessionStart": [standing]}})

    outcome = install_claude_hooks(tmp_path, _intent(), STAMP)

    assert outcome.state == STATE_WROTE
    document = json.loads(
        default_project_settings(tmp_path).read_text(encoding="utf-8")
    )
    assert _standing(document)["SessionStart"] == [standing]
    assert len(_commands(document)) == sum(len(p.handlers) for p in PLACEMENTS)
    spoken = "\n".join(outcome.detail)
    assert "PostToolUse" in spoken and "PreCompact" in spoken


# ------------------------------------------------------------------ 못 읽음


def test_깨진_JSON은_조용히_덮지_않고_크게_멈춘다(tmp_path: Path) -> None:
    path = default_project_settings(tmp_path)
    path.parent.mkdir(parents=True)
    path.write_text('{"hooks": {"PreCompact": [', encoding="utf-8")
    before = path.read_bytes()

    outcome = install_claude_hooks(tmp_path, _intent(), STAMP)

    assert outcome.failed and outcome.loud()
    assert "not valid JSON" in outcome.why
    assert path.read_bytes() == before
    assert list(path.parent.glob(f"*{BACKUP_INFIX}*")) == []


def test_최상위가_객체가_아니면_그_사실을_말하고_멈춘다(
    tmp_path: Path,
) -> None:
    path = _settings(tmp_path, ["훅은 목록이 아니다"])
    before = path.read_bytes()

    outcome = install_claude_hooks(tmp_path, _intent(), STAMP)

    assert outcome.failed
    assert path.read_bytes() == before


# ------------------------------------------------------------------ 판정


def test_판정은_우리_그룹만_보고_남의_그룹은_부재로_친다() -> None:
    intent = _intent()
    theirs = {
        "hooks": {
            "PostToolUse": [
                {"matcher": "*", "hooks": [{"command": "echo 남의 것"}]}
            ]
        }
    }
    standing = {
        "hooks": {
            event: group for event, group in expected_groups(intent).items()
        }
    }

    assert judge_claude_hooks({}, intent).state == STATE_ABSENT
    assert judge_claude_hooks(theirs, intent).state == STATE_ABSENT
    assert judge_claude_hooks(standing, intent).state == STATE_SAME
    assert judge_claude_hooks({"hooks": []}, intent).state == STATE_DIFFERENT


# ------------------------------------------------------------------ 엔트리


def test_프로젝트_명령은_훅을_쓰지_않고_사용자_설정을_가리킨다(
    tmp_path: Path,
) -> None:
    """훅은 the user settings 에 선다 — 프로젝트 명령은 프로젝트의 settings.json 을 만들지 않는다."""
    root = tmp_path / "project"
    root.mkdir()
    first, second = io.StringIO(), io.StringIO()

    assert main([PROJECT_VERB], first, cwd=root) == 0
    assert main([PROJECT_VERB], second, cwd=root) == 0

    assert not default_project_settings(root).exists()
    for sink in (first, second):
        assert "[same] Claude Code project hooks" in sink.getvalue()
        assert "no hook of ours" in sink.getvalue()


def test_깨진_설정은_프로젝트_명령을_실패로_끝낸다(tmp_path: Path) -> None:
    root = tmp_path / "project"
    settings = default_project_settings(root)
    settings.parent.mkdir(parents=True)
    settings.write_text("{", encoding="utf-8")
    sink = io.StringIO()

    assert main([PROJECT_VERB], sink, cwd=root) == 1
    assert "not valid JSON" in sink.getvalue()


def test_훅은_공유_파일에_중립_한_줄로_서고_기계별_파일의_우리_그룹은_걷어_낸다(tmp_path: Path) -> None:
    """공유 폴더에서는 settings.local.json 도 같은 파일이다 — 기계 값이 든 항목은 어디에도 못 산다."""
    from lncontextservice.installer.claude_hook_wiring import (CLAUDE_LOCAL_SETTINGS_NAME, expected_groups, local_project_settings)
    from lninstallbase.host_places import CLAUDE_SETTINGS_NAME

    assert CLAUDE_SETTINGS_NAME == "settings.json"
    assert CLAUDE_LOCAL_SETTINGS_NAME == "settings.local.json"
    # 옛 판이 기계별 파일에 세워 둔 우리 그룹(다른 기계의 경로) + 남의 그룹 + 남의 키.
    theirs = {"matcher": "*", "hooks": [{"type": "command", "command": "echo 남의 것"}]}
    local = local_project_settings(tmp_path)
    local.parent.mkdir(parents=True)
    old_groups = {
        event: [
            {**group, "hooks": [
                {**handler, "command": "PYTHONPATH=/old/src /old/bin/python3 -m " + handler["command"].split()[-1]}
                for handler in group["hooks"]
            ]}
            for group in groups
        ]
        for event, groups in expected_groups(_intent()).items()
    }
    old_groups["SessionStart"] = [theirs, *old_groups["SessionStart"]]
    old_groups["Stop"] = [theirs, *old_groups["Stop"]]
    local.write_text(json.dumps({
        "permissions": {"allow": ["Bash(ls:*)"]}, "hooks": old_groups,
    }, ensure_ascii=False), encoding="utf-8")

    outcome = install_claude_hooks(tmp_path, _intent(), STAMP)

    assert outcome.state == STATE_WROTE, outcome
    shared = json.loads(default_project_settings(tmp_path).read_text(encoding="utf-8"))
    assert set(shared["hooks"]) == set(expected_groups(_intent()))
    commands = _commands(shared)
    assert all(command.startswith("ln-context-hook lncontextservice.") for command in commands)
    assert not any("/기계 경로" in command or "PYTHONPATH" in command for command in commands)
    after = json.loads(local.read_text(encoding="utf-8"))
    assert after["permissions"] == {"allow": ["Bash(ls:*)"]}
    assert after["hooks"] == {"SessionStart": [theirs], "Stop": [theirs]}
    assert any("moved out of" in line for line in outcome.detail)
    assert list(local.parent.glob(f"settings.local.json{BACKUP_INFIX}*"))

    # 다시 돌리면 무동작이고 기계별 파일도 그대로다.
    again = install_claude_hooks(tmp_path, _intent(), "20260909T000000")
    assert again.state != STATE_WROTE
    assert json.loads(local.read_text(encoding="utf-8")) == after


def test_옛_절대경로_명령의_우리_그룹은_제자리에서_launcher_한_줄로_올라간다(tmp_path: Path) -> None:
    """옛 판이 공유 settings.json 에 두었던 절대경로 그룹 — 사람에게 지우라 하지 않는다."""
    from lncontextservice.installer.claude_hook_wiring import expected_groups

    theirs = {"matcher": "*", "hooks": [{"type": "command", "command": "echo 남의 것"}]}
    old_groups = {
        event: [
            {**group, "hooks": [
                {**handler, "command": "PYTHONPATH=/old/src /old/bin/python3 -m " + handler["command"].split()[-1]}
                for handler in group["hooks"]
            ]}
            for group in groups
        ]
        for event, groups in expected_groups(_intent()).items()
    }
    old_groups["SessionStart"] = [theirs, *old_groups["SessionStart"]]
    path = _settings(tmp_path, {"_설명": "사람이 쓴 것", "hooks": old_groups})

    outcome = install_claude_hooks(tmp_path, _intent(), STAMP)

    assert outcome.state == STATE_WROTE, outcome
    assert any("upgraded in place" in line for line in outcome.detail)
    document = json.loads(path.read_text(encoding="utf-8"))
    assert document["_설명"] == "사람이 쓴 것"
    assert document["hooks"]["SessionStart"][0] == theirs  # 남의 그룹과 순서 보존
    ours = [command for command in _commands(document) if "lncontextservice." in command]
    assert ours and all(command.startswith("ln-context-hook lncontextservice.") for command in ours)
    assert not any("/old/" in command for command in _commands(document))
    assert len(document["hooks"]["SessionStart"]) == 2
    again = install_claude_hooks(tmp_path, _intent(), "20260909T000000")
    assert again.state != STATE_WROTE


# ---------------------------------------------- 위임 표식의 근거


def test_subagent_start_is_wired_to_the_reminder_next_to_subagent_stop() -> None:
    from lncontextservice.hooks import claude_reminder

    groups = expected_groups(_intent())
    for event in ("SubagentStart", "SubagentStop"):
        (group,) = groups[event]
        assert group["matcher"] == MATCHER
        (handler,) = group["hooks"]
        assert handler["command"] == _intent().hook_command_neutral(claude_reminder.__name__)


def test_wiring_without_subagent_start_is_filled_in_place_after_a_backup(tmp_path: Path) -> None:
    """앞 판이 세운 배선(SubagentStart 없음) — 백업 뒤 그 하나만 채우고, 다시 돌리면 동일이다."""
    theirs = {"matcher": "*", "hooks": [{"type": "command", "command": "echo 남의 것"}]}
    previous = {
        event: list(groups) for event, groups in expected_groups(_intent()).items()
        if event != "SubagentStart"
    }
    previous["SubagentStop"] = [theirs, *previous["SubagentStop"]]
    path = _settings(tmp_path, {"_설명": "사람이 쓴 것", "hooks": previous})
    before = path.read_bytes()

    outcome = install_claude_hooks(tmp_path, _intent(), STAMP)

    assert outcome.state == STATE_WROTE, outcome
    assert outcome.why.startswith("wrote 1 hook group(s)")
    assert any(line.startswith("SubagentStart — ") for line in outcome.detail)
    backup = path.with_name(f"{path.name}{BACKUP_INFIX}{STAMP}")
    assert backup.read_bytes() == before
    document = json.loads(path.read_text(encoding="utf-8"))
    assert document["_설명"] == "사람이 쓴 것"
    assert document["hooks"]["SubagentStart"] == expected_groups(_intent())["SubagentStart"]
    assert document["hooks"]["SubagentStop"][0] == theirs
    for event, groups in previous.items():
        assert document["hooks"][event] == groups  # 서 있던 자리는 한 글자도 안 바뀐다

    written = path.read_bytes()
    again = install_claude_hooks(tmp_path, _intent(), "20260909T000000")
    assert again.state == STATE_SAME
    assert path.read_bytes() == written
