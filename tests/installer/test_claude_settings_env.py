"""전역 층 — CC 전역 설정(``~/.claude/settings.json``)의 ``env`` 한 칸.

과녁 넷: 1) 판정 여섯(디렉터리 부재 · 파일 부재 · 칸 부재 · 같거나 큼 · 작거나 정수
아님 · 깨진 파일)이 순수 함수에서 갈린다 2) 껍질은 쓰기 전에 백업을 뜨고 남의 칸과
끝 줄바꿈을 그대로 두며 두 번째 실행은 무동작이다 3) 사람의 값과 깨진 파일은
덮지 않는다 4) 전역 층의 보고가 이 결과를 싣고, 그 실패는 실행 전체를 실패로 만든다.
"""

from __future__ import annotations

import io
import json
from pathlib import Path
from typing import Any, Dict, Tuple

import pytest

from lninstaller import cli
from lncontextservice.installer import global_steps as service_steps
from lncontextservice.installer.claude_settings_env import (STATE_CLAUDE_CODE_NOT_YET_RUN, STATE_SETTINGS_FILE_ABSENT, STATE_SETTINGS_FILE_UNREADABLE, STATE_VARIABLE_ABSENT, STATE_VARIABLE_DIFFERS, STATE_VARIABLE_SUFFICIENT, WHERE, install_claude_settings_env, judge_claude_settings_env)
from lninstallbase.host_places import default_claude_settings
from lncontextservice.installer.claude_wiring import BACKUP_INFIX
from lninstallbase.config_verdict import STATE_DIFFERENT, STATE_SAME
from lninstallbase.install_outcome import (
    STATE_FAILED,
    STATE_SKIPPED,
    STATE_WROTE,
    InstallOutcome,
)
from lncontextservice.mcp_description_cap import CAP_REQUIRED, CAP_VARIABLE

STAMP = "20260828T120000"
REQUIRED_TEXT = str(CAP_REQUIRED)


def _settings(home: Path) -> Path:
    path = default_claude_settings(home)
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def _human_document() -> Dict[str, Any]:
    """사람이 손으로 연 설정 — 설치기가 모르는 칸이 대부분이다."""
    return {
        "permissions": {"allow": ["Bash(git status)"]},
        "env": {"DISABLE_TELEMETRY": "1"},
        "model": "opus",
        "statusLine": {"type": "command", "command": "상태줄"},
    }


def _dumped(document: Dict[str, Any], trailing_newline: bool = True) -> str:
    body = json.dumps(document, ensure_ascii=False, indent=2)
    return body + ("\n" if trailing_newline else "")


# ------------------------------------------------------------------ 판정


def test_judge_without_a_claude_directory_says_claude_code_has_not_run() -> None:
    verdict = judge_claude_settings_env(None, claude_directory_exists=False)

    assert verdict.state == STATE_CLAUDE_CODE_NOT_YET_RUN
    assert not verdict.writes_variable()


def test_judge_without_a_settings_file_writes_it() -> None:
    verdict = judge_claude_settings_env(None, claude_directory_exists=True)

    assert verdict.state == STATE_SETTINGS_FILE_ABSENT
    assert verdict.writes_variable()


@pytest.mark.parametrize(
    "document",
    [{}, {"model": "opus"}, {"env": {}}, {"env": {"OTHER": "1"}}],
)
def test_judge_without_the_variable_writes_it(document: Dict[str, Any]) -> None:
    verdict = judge_claude_settings_env(
        _dumped(document), claude_directory_exists=True
    )

    assert verdict.state == STATE_VARIABLE_ABSENT
    assert verdict.writes_variable()
    assert verdict.document == document


@pytest.mark.parametrize(
    "value", [REQUIRED_TEXT, str(CAP_REQUIRED + 1), " 64000 ", "100000"]
)
def test_judge_with_an_equal_or_larger_value_leaves_it(value: str) -> None:
    verdict = judge_claude_settings_env(
        _dumped({"env": {CAP_VARIABLE: value}}), claude_directory_exists=True
    )

    assert verdict.state == STATE_VARIABLE_SUFFICIENT
    assert not verdict.writes_variable()


@pytest.mark.parametrize(
    "value",
    [str(CAP_REQUIRED - 1), "2048", "0", "-5", "lots", "", "32_000", 32000, None],
)
def test_judge_with_a_smaller_or_non_integer_value_reports_a_difference(
    value: Any,
) -> None:
    verdict = judge_claude_settings_env(
        _dumped({"env": {CAP_VARIABLE: value}}), claude_directory_exists=True
    )

    assert verdict.state == STATE_VARIABLE_DIFFERS
    assert not verdict.writes_variable()
    assert f"env.{CAP_VARIABLE}" in verdict.reasons[0]
    assert json.dumps(value) in verdict.reasons[0]


@pytest.mark.parametrize(
    "raw, fragment",
    [
        ("{ not json", "not valid JSON"),
        ("[1, 2]", "top level is not an object"),
        ('{"env": "CLAUDE=1"}', '"env" is not an object'),
    ],
)
def test_judge_with_a_broken_file_cannot_read_it(raw: str, fragment: str) -> None:
    verdict = judge_claude_settings_env(raw, claude_directory_exists=True)

    assert verdict.state == STATE_SETTINGS_FILE_UNREADABLE
    assert not verdict.writes_variable()
    assert fragment in verdict.reasons[0]


# ------------------------------------------------------------------ 껍질


def test_a_missing_claude_directory_is_skipped_but_spoken(tmp_path: Path) -> None:
    path = default_claude_settings(tmp_path)

    outcome = install_claude_settings_env(path, STAMP)

    assert outcome.state == STATE_SKIPPED
    assert "Claude Code has not run on this machine yet" in outcome.why
    assert not path.parent.exists()


def test_a_missing_settings_file_is_created_with_the_variable_alone(
    tmp_path: Path,
) -> None:
    path = _settings(tmp_path)

    outcome = install_claude_settings_env(path, STAMP)

    assert outcome.state == STATE_WROTE
    assert path.read_text(encoding="utf-8") == (
        '{\n  "env": {\n    "' + CAP_VARIABLE + '": "' + REQUIRED_TEXT
        + '"\n  }\n}\n'
    )
    assert sorted(p.name for p in path.parent.iterdir()) == ["settings.json"]


@pytest.mark.parametrize("trailing_newline", [True, False])
def test_the_variable_is_added_after_a_backup_keeping_every_other_key(
    tmp_path: Path, trailing_newline: bool
) -> None:
    path = _settings(tmp_path)
    original = _dumped(_human_document(), trailing_newline)
    path.write_text(original, encoding="utf-8")

    outcome = install_claude_settings_env(path, STAMP)

    assert outcome.state == STATE_WROTE
    backup = path.with_name(f"{path.name}{BACKUP_INFIX}{STAMP}")
    assert backup.read_text(encoding="utf-8") == original
    assert f"backup {backup}" in outcome.detail
    written = path.read_text(encoding="utf-8")
    assert written.endswith("}\n") is trailing_newline
    expected = _human_document()
    expected["env"][CAP_VARIABLE] = REQUIRED_TEXT
    assert written == _dumped(expected, trailing_newline)
    # 칸의 차례도 그대로다 — diff 가 바뀐 한 줄만 말한다.
    assert list(json.loads(written)) == list(_human_document())
    assert "상태줄" in written


def test_a_document_without_env_gains_one(tmp_path: Path) -> None:
    path = _settings(tmp_path)
    path.write_text(_dumped({"model": "opus"}), encoding="utf-8")

    install_claude_settings_env(path, STAMP)

    assert json.loads(path.read_text(encoding="utf-8")) == {
        "model": "opus",
        "env": {CAP_VARIABLE: REQUIRED_TEXT},
    }


def test_a_second_run_is_unchanged(tmp_path: Path) -> None:
    path = _settings(tmp_path)
    path.write_text(_dumped(_human_document()), encoding="utf-8")
    assert install_claude_settings_env(path, STAMP).state == STATE_WROTE
    after_first = path.read_bytes()
    listing = sorted(p.name for p in path.parent.iterdir())

    second = install_claude_settings_env(path, "20260828T120001")

    assert second.state == STATE_SAME
    assert path.read_bytes() == after_first
    assert sorted(p.name for p in path.parent.iterdir()) == listing


def test_a_smaller_human_value_is_reported_never_overwritten(
    tmp_path: Path,
) -> None:
    path = _settings(tmp_path)
    original = _dumped({"env": {CAP_VARIABLE: "4096"}})
    path.write_text(original, encoding="utf-8")

    outcome = install_claude_settings_env(path, STAMP)

    assert outcome.state == STATE_DIFFERENT
    assert outcome.loud()
    assert path.read_text(encoding="utf-8") == original
    assert any('found "4096"' in line for line in outcome.detail)
    assert f'"{CAP_VARIABLE}" entry' in outcome.action
    assert sorted(p.name for p in path.parent.iterdir()) == ["settings.json"]


def test_a_broken_file_fails_and_nothing_is_written(tmp_path: Path) -> None:
    path = _settings(tmp_path)
    path.write_text("{ broken", encoding="utf-8")

    outcome = install_claude_settings_env(path, STAMP)

    assert outcome.state == STATE_FAILED
    assert outcome.failed
    assert path.read_text(encoding="utf-8") == "{ broken"
    assert sorted(p.name for p in path.parent.iterdir()) == ["settings.json"]


# ------------------------------------------------------------------ 전역 층


def _quiet_codex(*_args: Any, **_kwargs: Any) -> Tuple[InstallOutcome, InstallOutcome]:
    return (
        InstallOutcome.unchanged("Codex global config", "stub"),
        InstallOutcome.unchanged("Codex hooks", "stub"),
    )


def _global(home: Path, monkeypatch: pytest.MonkeyPatch) -> Tuple[int, str]:
    monkeypatch.setattr(service_steps, "_codex_outcomes", _quiet_codex)
    monkeypatch.setattr(service_steps, "_profile_layer", lambda home: ((), ()))
    sink = io.StringIO()
    code = cli.main(
        [], sink=sink, home=home, scripts=home / "scripts", environ={}
    )
    return code, sink.getvalue()


def test_the_first_global_run_over_a_person_s_settings_writes_the_hooks_too(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The settings step and the hook step change one file in one run; each keeps a backup under its own name."""
    home = tmp_path / "home"
    path = _settings(home)
    original = _dumped({"model": "opus"})
    path.write_text(original, encoding="utf-8")

    code, report = _global(home, monkeypatch)

    assert code == 0, report
    written = json.loads(path.read_text(encoding="utf-8"))
    assert written["model"] == "opus" and written["env"] == {CAP_VARIABLE: REQUIRED_TEXT}
    commands = [handler["command"] for groups in written["hooks"].values() for group in groups
                for handler in group["hooks"]]
    assert "SessionStart" in written["hooks"]
    assert commands and all(command.startswith("ln-context-hook --global ") for command in commands)
    backups = sorted(path.parent.glob(f"{path.name}{BACKUP_INFIX}*"))
    assert [one.name.rsplit("-", 1)[1] for one in backups] == ["env", "hooks"], backups
    assert backups[0].read_text(encoding="utf-8") == original
    before_hooks = json.loads(backups[1].read_text(encoding="utf-8"))
    assert "hooks" not in before_hooks and before_hooks["env"] == {CAP_VARIABLE: REQUIRED_TEXT}

    # 두 번째 실행은 무동작이다 — 파일도 백업도 늘지 않는다.
    settled = path.read_bytes()
    assert _global(home, monkeypatch)[0] == 0
    assert path.read_bytes() == settled
    assert sorted(path.parent.glob(f"{path.name}{BACKUP_INFIX}*")) == backups


def test_the_global_layer_reports_the_settings_outcome(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "home"
    path = _settings(home)

    code, report = _global(home, monkeypatch)

    assert code == 0, report
    assert f"[{STATE_WROTE}] {WHERE}" in report
    written = json.loads(path.read_text(encoding="utf-8"))
    # 같은 파일에 사용자 훅도 선다 — 이 시험이 재는 것은 env 칸이다.
    assert written["env"] == {CAP_VARIABLE: REQUIRED_TEXT}
    assert set(written) == {"env", "hooks"}

    code, report = _global(home, monkeypatch)

    assert code == 0, report
    assert f"[{STATE_SAME}] {WHERE}" in report


def test_the_global_layer_skips_when_claude_code_never_ran(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "home"
    home.mkdir()

    code, report = _global(home, monkeypatch)

    assert code == 0, report
    assert f"[{STATE_SKIPPED}] {WHERE}" in report
    assert not (home / ".claude").exists()


def test_a_broken_settings_file_fails_the_global_layer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "home"
    _settings(home).write_text("{ broken", encoding="utf-8")

    code, report = _global(home, monkeypatch)

    assert code == 1
    assert f"[{STATE_FAILED}] {WHERE}" in report
    # 다른 자리는 그대로 선다 — 이 실패는 그 결과 하나다.
    assert "[wrote] Claude Code hook launcher" in report
