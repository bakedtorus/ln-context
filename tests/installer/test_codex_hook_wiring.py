"""Codex 훅 배선 — 재공급 하나 · 관측 하나 · 멱등 · 비파괴 · inline 충돌 회피."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict

import pytest

from lncontextservice.hooks import codex_session_start, post_tool_use, session_start
from lncontextservice.installer.claude_wiring import BACKUP_INFIX
from lncontextservice.installer.codex_hook_wiring import (
    LEGACY_FILE_OBSERVATION,
    EVENT_POST_TOOL_USE,
    EVENT_SESSION_START,
    MATCHER_FILE_TOOLS,
    MATCHER_SESSION_SUPPLY,
    expected_groups,
    install_codex_hooks,
    judge_codex_hooks,
)
from lninstallbase.config_verdict import (
    STATE_ABSENT,
    STATE_DIFFERENT,
    STATE_SAME,
)
from lninstallbase.install_outcome import (
    STATE_SKIPPED,
    STATE_WROTE,
)
from lninstallbase.locations import InstallerLocations
from lncontextservice.installer.wiring_intent import WiringIntent

STAMP = "20260831T120000"


def _intent() -> WiringIntent:
    return WiringIntent(
        InstallerLocations(
            interpreter="/기계 경로/bin/python3",
            source_root="/작업 저장소/src",
        )
    )


def _group(event: str) -> Dict[str, Any]:
    return expected_groups(_intent())[event][0]


def _both() -> Dict[str, Any]:
    """훅 둘이 다 선 hooks.json 내용 하나."""
    return {
        "hooks": {event: group for event, group in expected_groups(_intent()).items()}
    }


def _write(path: Path, document: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(document, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def test_기대값은_새_문맥_세_경계를_받는다() -> None:
    group = _group(EVENT_SESSION_START)

    assert group["matcher"] == MATCHER_SESSION_SUPPLY
    for source in ("startup", "clear", "compact"):
        assert re.search(group["matcher"], source)
    for source in ("resume", "notcompact", "startup-extra"):
        assert not re.search(group["matcher"], source)
    handler = group["hooks"][0]
    assert handler["type"] == "command"
    # 같은 launcher 를 지난다 — 기계 값은 launcher 가 진다.
    assert handler["command"] == f"ln-context-hook --global {codex_session_start.__name__}"
    assert handler["additionalContextLimit"] == 32000


def test_PostToolUse_는_통합_진입점_하나가_모든_도구_완료를_받는다() -> None:
    """파일 관측·결속·상기가 한 프로세스라 matcher 는 전부다."""
    from lncontextservice.hooks import codex_post_tool_use
    from lncontextservice.hooks.post_tool_budget import HOST_TIMEOUT_SECONDS

    groups = expected_groups(_intent())[EVENT_POST_TOOL_USE]
    assert len(groups) == 1
    group = groups[0]
    assert group["matcher"] == ".*"
    for name in ("Bash", "apply_patch", "shell", "mcp__ln-context__commit_draft"):
        assert re.search(group["matcher"], name)
    handler = group["hooks"][0]
    assert handler["command"] == f"ln-context-hook --global {codex_post_tool_use.__name__}"
    assert handler["timeout"] == HOST_TIMEOUT_SECONDS
    # 이 훅은 아무것도 안 내므로 문맥 상한을 지지 않는다.
    assert "additionalContextLimit" not in handler
    assert handler["statusMessage"].isascii()
    # 옛 파일 관측 matcher 는 발행 꼴로 남아 이행 판정의 기준이 된다.
    assert LEGACY_FILE_OBSERVATION.matcher == MATCHER_FILE_TOOLS


def test_부재면_남의_훅을_보존하고_우리_그룹들만_붙인다(tmp_path: Path) -> None:
    path = tmp_path / ".codex" / "hooks.json"
    config = tmp_path / ".codex" / "config.toml"
    original = {
        "description": "남의 설정",
        "hooks": {
            "PostToolUse": [
                {
                    "matcher": "Bash",
                    "hooks": [{"type": "command", "command": "other"}],
                }
            ]
        },
    }
    _write(path, original)
    before = path.read_bytes()

    outcome = install_codex_hooks(path, config, _intent(), STAMP, "/어딘가/codex")

    assert outcome.state == STATE_WROTE
    document = json.loads(path.read_text(encoding="utf-8"))
    assert document["description"] == "남의 설정"
    assert document["hooks"][EVENT_SESSION_START] == [_group(EVENT_SESSION_START)]
    # 남의 PostToolUse 그룹은 그대로 남고 우리 것이 옆에 선다.
    assert document["hooks"][EVENT_POST_TOOL_USE] == [
        original["hooks"]["PostToolUse"][0],
        *expected_groups(_intent())[EVENT_POST_TOOL_USE],
    ]
    backup = path.with_name(f"{path.name}{BACKUP_INFIX}{STAMP}")
    assert backup.read_bytes() == before


def test_파일도_부재면_공식_hooks_json을_새로_세운다(tmp_path: Path) -> None:
    path = tmp_path / ".codex" / "hooks.json"

    outcome = install_codex_hooks(
        path,
        tmp_path / ".codex" / "config.toml",
        _intent(),
        STAMP,
        "/어딘가/codex",
    )

    assert outcome.state == STATE_WROTE
    assert json.loads(path.read_text(encoding="utf-8")) == _both()
    assert list(path.parent.glob(f"*{BACKUP_INFIX}*")) == []


def test_한쪽만_서_있으면_나머지_하나만_채운다(tmp_path: Path) -> None:
    """채우기는 덮어쓰기가 아니다 — 이미 선 자리는 한 글자도 안 건드린다."""
    path = tmp_path / "hooks.json"
    _write(path, {"hooks": {EVENT_SESSION_START: [_group(EVENT_SESSION_START)]}})

    outcome = install_codex_hooks(
        path, tmp_path / "config.toml", _intent(), STAMP, "/어딘가/codex"
    )

    assert outcome.state == STATE_WROTE
    assert json.loads(path.read_text(encoding="utf-8")) == _both()
    assert EVENT_POST_TOOL_USE in "\n".join(outcome.detail)


def test_동일하면_파일을_한_바이트도_안_건드린다(tmp_path: Path) -> None:
    path = tmp_path / "hooks.json"
    _write(path, _both())
    before = path.read_bytes()

    outcome = install_codex_hooks(
        path, tmp_path / "config.toml", _intent(), STAMP, "/어딘가/codex"
    )

    assert outcome.state == STATE_SAME
    assert path.read_bytes() == before
    assert list(tmp_path.iterdir()) == [path]


def test_우리_명령이_있는데_다르면_덮지_않고_차이를_말한다(
    tmp_path: Path,
) -> None:
    path = tmp_path / "hooks.json"
    altered = _group(EVENT_SESSION_START)
    altered["matcher"] = "startup|compact"
    _write(path, {"hooks": {EVENT_SESSION_START: [altered]}})
    before = path.read_bytes()

    outcome = install_codex_hooks(
        path, tmp_path / "config.toml", _intent(), STAMP, "/어딘가/codex"
    )

    assert outcome.state == STATE_DIFFERENT
    assert "matcher" in "\n".join(outcome.detail)
    assert path.read_bytes() == before
    # ★차이 다음에 **다음 걸음**이 온다 — 그대로 둘 것인가, 지우고 다시 세울
    # 것인가. 자리는 이 배선의 파일(사용자 홈의 hooks.json)로 불린다.
    # 그 다음 걸음은 «상이»의 조치 줄이다 — 지우지 말라는 것이 먼저이고, 설치기의 값을 원할 때 지울 자리가
    # 뒤에 선다.
    guidance = outcome.action
    assert guidance.startswith("do not delete it") and "leaving it as it stands" in guidance
    assert (
        f'delete the hook group(s) under "hooks" in {path} whose handler '
        'command contains "ln-context-hook --global lncontextservice."' in guidance
    )
    assert "run the same command again" in guidance


def test_한쪽이_상이하면_다른_쪽도_안_쓴다(tmp_path: Path) -> None:
    """반쯤 얹은 배선은 사람의 손과 우리 자리가 섞인 파일을 남긴다."""
    path = tmp_path / "hooks.json"
    altered = _group(EVENT_POST_TOOL_USE)
    altered["hooks"][0]["timeout"] = 99
    _write(path, {"hooks": {EVENT_POST_TOOL_USE: [altered]}})
    before = path.read_bytes()

    outcome = install_codex_hooks(
        path, tmp_path / "config.toml", _intent(), STAMP, "/어딘가/codex"
    )

    assert outcome.state == STATE_DIFFERENT
    assert f"{EVENT_POST_TOOL_USE}.hooks[0].timeout" in "\n".join(outcome.detail)
    assert path.read_bytes() == before


def test_설치기가_쓴_구형_평문_엔트리는_JSON_엔트리로_이행한다(
    tmp_path: Path,
) -> None:
    path = tmp_path / "hooks.json"
    legacy = _group(EVENT_SESSION_START)
    legacy["matcher"] = "^compact$"
    legacy["hooks"][0]["additionalContextLimit"] = 5000
    legacy["hooks"][0]["command"] = _intent().hook_command(session_start.__name__)
    legacy["hooks"][0].pop("commandWindows", None)
    other = {"matcher": "other", "hooks": [{"command": "other"}]}
    _write(path, {"hooks": {EVENT_SESSION_START: [other, legacy]}})
    before = path.read_bytes()

    outcome = install_codex_hooks(
        path, tmp_path / "config.toml", _intent(), STAMP, "/어딘가/codex"
    )

    assert outcome.state == STATE_WROTE
    hooks = json.loads(path.read_text(encoding="utf-8"))["hooks"]
    assert hooks[EVENT_SESSION_START] == [
        other,
        _group(EVENT_SESSION_START),
    ]
    # 같은 걸음에 관측 훅도 함께 선다.
    assert hooks[EVENT_POST_TOOL_USE] == expected_groups(_intent())[EVENT_POST_TOOL_USE]
    backup = path.with_name(f"{path.name}{BACKUP_INFIX}{STAMP}")
    assert backup.read_bytes() == before


def test_사람이_고친_구형_엔트리는_자동_이행하지_않는다(
    tmp_path: Path,
) -> None:
    path = tmp_path / "hooks.json"
    legacy = _group(EVENT_SESSION_START)
    legacy["matcher"] = "^compact$"
    legacy["hooks"][0]["additionalContextLimit"] = 5000
    legacy["hooks"][0]["command"] = _intent().hook_command(session_start.__name__)
    legacy["hooks"][0].pop("commandWindows", None)
    legacy["hooks"][0]["timeout"] = 99
    _write(path, {"hooks": {EVENT_SESSION_START: [legacy]}})
    before = path.read_bytes()

    outcome = install_codex_hooks(
        path, tmp_path / "config.toml", _intent(), STAMP, "/어딘가/codex"
    )

    assert outcome.state == STATE_DIFFERENT
    assert path.read_bytes() == before


def test_inline_hooks가_있으면_둘째_소스를_짓지_않는다(tmp_path: Path) -> None:
    config = tmp_path / ".codex" / "config.toml"
    config.parent.mkdir()
    config.write_text("[[hooks.PostToolUse]]\nmatcher = 'Bash'\n", encoding="utf-8")
    path = config.with_name("hooks.json")

    outcome = install_codex_hooks(path, config, _intent(), STAMP, "/어딘가/codex")

    assert outcome.failed
    assert "inline hooks" in outcome.why
    assert not path.exists()


@pytest.mark.parametrize("inline", [False, True])
def test_trust_state_is_not_inline_wiring(tmp_path: Path, inline: bool) -> None:
    config = tmp_path / "config.toml"
    original = '[hooks.state."hook-key"]\ntrusted_hash = "sha256:sample"\nenabled = true\n'
    if inline:
        original += "[[hooks.PostToolUse]]\nmatcher = 'Bash'\n"
    config.write_text(original, encoding="utf-8")
    path = tmp_path / "hooks.json"

    outcome = install_codex_hooks(path, config, _intent(), STAMP, "/some/codex")

    assert outcome.failed == inline
    assert path.exists() != inline
    assert config.read_text(encoding="utf-8") == original
    if not inline:
        assert judge_codex_hooks(json.loads(path.read_text(encoding="utf-8")), _intent()).state == STATE_SAME


def test_codex가_없으면_파일을_안_짓고_건너뜀을_말한다(
    tmp_path: Path,
) -> None:
    path = tmp_path / "hooks.json"

    outcome = install_codex_hooks(
        path, tmp_path / "config.toml", _intent(), STAMP, None
    )

    assert outcome.state == STATE_SKIPPED
    assert not path.exists()


def test_판정은_우리_그룹만_보고_남의_그룹은_부재로_친다() -> None:
    assert judge_codex_hooks({}, _intent()).state == STATE_ABSENT
    assert (
        judge_codex_hooks(
            {"hooks": {EVENT_SESSION_START: [{"hooks": [{"command": "x"}]}]}},
            _intent(),
        ).state
        == STATE_ABSENT
    )
    assert judge_codex_hooks(_both(), _intent()).state == STATE_SAME
    assert (
        judge_codex_hooks({"hooks": "표가 아니다"}, _intent()).state == STATE_DIFFERENT
    )


def _published_group(event: str, plain: bool = False) -> Dict[str, Any]:
    """실제로 발행한 형태 — 새 기대값으로 과거 fixture를 만들지 않는다."""
    if event == EVENT_SESSION_START:
        module = session_start.__name__ if plain else codex_session_start.__name__
        return {
            "matcher": "^compact$",
            "hooks": [
                {
                    "type": "command",
                    "command": _intent().hook_command(module),
                    "timeout": 15,
                    "statusMessage": "restoring work context from ln-context",
                    "additionalContextLimit": 5000,
                }
            ],
        }
    return {
        "matcher": "^apply_patch$",
        "hooks": [
            {
                "type": "command",
                "command": _intent().hook_command(post_tool_use.__name__),
                "timeout": 10,
                "statusMessage": "noting which files ln-context saw",
            }
        ],
    }


@pytest.mark.parametrize("plain", [False, True])
def test_both_published_groups_migrate_once(tmp_path: Path, plain: bool) -> None:
    path = tmp_path / "hooks.json"
    other = {"matcher": "Bash", "hooks": [{"command": "other"}]}
    original = {
        "hooks": {
            EVENT_SESSION_START: [_published_group(EVENT_SESSION_START, plain)],
            EVENT_POST_TOOL_USE: [other, _published_group(EVENT_POST_TOOL_USE)],
        }
    }
    _write(path, original)
    before = path.read_bytes()
    result = install_codex_hooks(
        path, tmp_path / "config.toml", _intent(), STAMP, "codex"
    )
    assert result.state == STATE_WROTE
    installed = json.loads(path.read_text(encoding="utf-8"))["hooks"]
    assert installed[EVENT_SESSION_START] == [_group(EVENT_SESSION_START)]
    assert installed[EVENT_POST_TOOL_USE] == [other, *expected_groups(_intent())[EVENT_POST_TOOL_USE]]
    assert path.with_name(f"hooks.json{BACKUP_INFIX}{STAMP}").read_bytes() == before
    after = path.read_bytes()
    result = install_codex_hooks(
        path, tmp_path / "config.toml", _intent(), STAMP, "codex"
    )
    assert result.state == STATE_SAME
    assert path.read_bytes() == after


def test_previous_all_boundaries_hook_gets_manual_output_budget(tmp_path: Path) -> None:
    path = tmp_path / "hooks.json"
    old = _published_group(EVENT_SESSION_START)
    old["matcher"] = "^(startup|clear|compact)$"
    _write(path, {"hooks": {EVENT_SESSION_START: [old]}})
    before = path.read_bytes()
    assert install_codex_hooks(path, tmp_path / "config.toml", _intent(), STAMP, "codex").state == STATE_WROTE
    current = json.loads(path.read_text(encoding="utf-8"))["hooks"][EVENT_SESSION_START][0]
    assert current == _group(EVENT_SESSION_START)
    assert path.with_name(f"hooks.json{BACKUP_INFIX}{STAMP}").read_bytes() == before


@pytest.mark.parametrize("event", [EVENT_SESSION_START, EVENT_POST_TOOL_USE])
@pytest.mark.parametrize("change", ["duplicate", "timeout", "command"])
def test_one_conflict_prevents_all_migrations(
    tmp_path: Path, event: str, change: str
) -> None:
    path = tmp_path / "hooks.json"
    document = {
        "hooks": {
            name: [_published_group(name)]
            for name in (
                EVENT_SESSION_START,
                EVENT_POST_TOOL_USE,
            )
        }
    }
    group = document["hooks"][event][0]
    if change == "duplicate":
        document["hooks"][event].append(group)
    elif change == "timeout":
        group["hooks"][0]["timeout"] = 99
    else:
        group["hooks"][0]["command"] += " --custom"
    _write(path, document)
    before = path.read_bytes()
    result = install_codex_hooks(
        path, tmp_path / "config.toml", _intent(), STAMP, "codex"
    )
    assert result.state == STATE_DIFFERENT
    assert path.read_bytes() == before
    assert len(list(tmp_path.iterdir())) == 1


def test_existing_json_with_inline_hooks_is_also_preserved(tmp_path: Path) -> None:
    path = tmp_path / "hooks.json"
    _write(
        path, {"hooks": {EVENT_SESSION_START: [_published_group(EVENT_SESSION_START)]}}
    )
    before = path.read_bytes()
    config = tmp_path / "config.toml"
    config.write_text("[[hooks.SessionStart]]\nmatcher = 'startup'\n", encoding="utf-8")
    assert install_codex_hooks(path, config, _intent(), STAMP, "codex").failed
    assert path.read_bytes() == before


# ---------------------------------------------- 위임 표식의 근거


def test_the_reminder_group_takes_the_subagent_start_and_stop() -> None:
    from lncontextservice.hooks import codex_reminder

    groups = expected_groups(_intent())
    for event in ("SubagentStart", "SubagentStop"):
        (group,) = groups[event]
        assert group["matcher"] == ".*"
        (handler,) = group["hooks"]
        assert handler["command"] == f"ln-context-hook --global {codex_reminder.__name__}"
        assert handler["statusMessage"] == "checking for missing ln-context documentation"


def test_wiring_without_the_subagent_events_is_filled_in_place_after_a_backup(
    tmp_path: Path,
) -> None:
    """앞 판이 세운 hooks.json(Subagent 사건 없음) — 백업 뒤 두 그룹만 채우고, 다시 돌리면 동일."""
    path = tmp_path / ".codex" / "hooks.json"
    config = tmp_path / ".codex" / "config.toml"
    theirs = {"matcher": ".*", "hooks": [{"type": "command", "command": "other"}]}
    previous = {
        event: list(groups) for event, groups in expected_groups(_intent()).items()
        if event not in {"SubagentStart", "SubagentStop"}
    }
    previous["Stop"] = [theirs, *previous["Stop"]]
    _write(path, {"description": "남의 설정", "hooks": previous})
    before = path.read_bytes()

    outcome = install_codex_hooks(path, config, _intent(), STAMP, "/어딘가/codex")

    assert outcome.state == STATE_WROTE, outcome
    assert outcome.why.startswith("wrote 2 hook group(s)")
    assert {line.split(" — ")[0] for line in outcome.detail if " — " in line} == {
        "SubagentStart", "SubagentStop",
    }
    backup = path.with_name(f"{path.name}{BACKUP_INFIX}{STAMP}")
    assert backup.read_bytes() == before
    document = json.loads(path.read_text(encoding="utf-8"))
    assert document["description"] == "남의 설정"
    for event in ("SubagentStart", "SubagentStop"):
        assert document["hooks"][event] == expected_groups(_intent())[event]
    for event, groups in previous.items():
        assert document["hooks"][event] == groups

    written = path.read_bytes()
    again = install_codex_hooks(path, config, _intent(), "20260901T000000", "/어딘가/codex")
    assert again.state == STATE_SAME
    assert path.read_bytes() == written


def test_the_published_codex_reminder_argv_grounds_a_delegation(tmp_path: Path) -> None:
    """설치기가 적는 argv 그대로 codex_reminder 를 띄운다 — 시작·종료·Stop 이 같은 상기 경로다.

    payload 는 설계(exec-wait)의 칸 꼴이다. HOME 은 시험 홈이다.
    """
    import os
    import sqlite3
    import subprocess
    import sys

    from lncontextservice.hooks import codex_reminder
    from lncontext.interface_text import text

    project = tmp_path / "project"
    (project / ".ln_context").mkdir(parents=True)
    sqlite3.connect(project / ".ln_context" / "store.sqlite3").close()
    repo_src = Path(__file__).resolve().parents[2] / "src"
    intent = WiringIntent(
        InstallerLocations(interpreter=sys.executable, source_root=str(repo_src))
    )
    argv = intent.hook_argv(codex_reminder.__name__)
    session = "01a116c2-c605-76a0-a61a-cd8d91668261"
    child = "01a116c2-f623-7293-9663-ab4b7b261c12"
    home = tmp_path / "home"
    home.mkdir()
    outputs = []
    for payload in (
        {"hook_event_name": "SubagentStart", "agent_id": child, "agent_type": "default",
         "turn_id": "01a116c2-f664-7a23-8c8d-5235a7e825bc"},
        {"hook_event_name": "SubagentStop", "agent_id": child, "agent_type": "default",
         "stop_hook_active": False, "turn_id": "01a116c2-f664-7a23-8c8d-5235a7e825bc"},
        {"hook_event_name": "Stop", "stop_hook_active": False,
         "turn_id": "01a116c2-c664-7673-8bb2-047fd2c36290"},
    ):
        done = subprocess.run(
            argv,
            input=json.dumps({"session_id": session, "cwd": str(project), **payload}),
            text=True, capture_output=True, timeout=60,
            env={**os.environ, "HOME": str(home), "USERPROFILE": str(home)},
            encoding="utf-8",
        )
        assert done.returncode == 0, done.stderr
        outputs.append(done.stdout.strip())
    assert outputs[:2] == ["", ""]
    stop = json.loads(outputs[2])
    assert stop["decision"] == "block" and text("hook.delegation_reminder") in stop["reason"]
    rows = json.loads((project / ".ln_context" / "reminder_state.json").read_text(encoding="utf-8"))["sessions"]
    assert rows[f"codex:{session}"]["launched_agents"] == []


def test_the_prompt_recall_group_states_its_context_limit() -> None:
    """Codex cuts the text of a hook that states no limit at 2,500 tokens."""
    (group,) = expected_groups(_intent())["UserPromptSubmit"]
    (handler,) = group["hooks"]
    assert group["matcher"] == ".*"
    assert handler["command"].endswith("lncontextservice.hooks.codex_prompt_recall")
    assert (handler["timeout"], handler["additionalContextLimit"]) == (5, 8000)
