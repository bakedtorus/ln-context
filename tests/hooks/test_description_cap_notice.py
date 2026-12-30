"""SessionStart 의 MCP 문면 상한 경고 — 순수 함수와 Claude Code 엔트리.

과녁 둘: 1) 경고 함수가 상태 넷(부재 · 해석 불가 · 모자람 · 충분)을 갈라 앞의 셋에만
한 문단을 내고, 그 문단이 실효 상한·요구값·고치는 길을 말한다 2) Claude Code
SessionStart 엔트리가 그 문단을 공급 앞에 싣되(공급이 비어도) 충분하면 아무것도
더하지 않고 ``resume`` 에는 침묵하며, 같은 사실을 일지에 남긴다.
"""

from __future__ import annotations

from pathlib import Path
from typing import Iterator

import pytest
from hook_stage import HookStage
from write_stage import CONCEPT

from lncontextservice.hooks import session_start
from lncontextservice.hooks.description_cap_notice import description_cap_notice
from lncontextservice.hooks.session_supply_notice import OPEN_WORK_HEADER
from lninstallbase.locations import InstallerLocations
from lncontextservice.mcp_description_cap import (
    CAP_REQUIRED,
    CAP_VARIABLE,
    CLAUDE_CODE_DEFAULT_CAP,
)

COMMAND = "PYTHONPATH=/작업/src /기계/bin/python3 -m lninstaller"


# ------------------------------------------------------------------ 경고 함수


def _assert_common_paragraph(notice: str) -> None:
    assert notice.startswith("[ln_context] ")
    assert "\n" not in notice
    assert f"at least {CAP_REQUIRED} characters" in notice
    assert "manual and tool descriptions arrive cut in this session" in notice
    assert f"`{COMMAND}`" in notice
    assert "open a new Claude Code session" in notice


def test_an_unset_variable_names_the_claude_code_default() -> None:
    notice = description_cap_notice({}, COMMAND)

    _assert_common_paragraph(notice)
    assert f"{CAP_VARIABLE} is not set" in notice
    assert f"default of {CLAUDE_CODE_DEFAULT_CAP} characters" in notice


def test_an_unparsable_value_is_quoted_as_it_stands() -> None:
    notice = description_cap_notice({CAP_VARIABLE: "lots"}, COMMAND)

    _assert_common_paragraph(notice)
    assert f'{CAP_VARIABLE} is "lots"' in notice
    assert "not a decimal integer" in notice


def test_a_too_small_value_is_named() -> None:
    notice = description_cap_notice({CAP_VARIABLE: "4096"}, COMMAND)

    _assert_common_paragraph(notice)
    assert f"{CAP_VARIABLE} is 4096 in this session" in notice
    assert "at 4096 characters" in notice


@pytest.mark.parametrize("value", [str(CAP_REQUIRED), " 64000 "])
def test_a_sufficient_value_says_nothing(value: str) -> None:
    assert description_cap_notice({CAP_VARIABLE: value}, COMMAND) == ""


# ------------------------------------------------------------------ 훅 엔트리


@pytest.fixture()
def stage(tmp_path: Path) -> Iterator[HookStage]:
    built = HookStage(tmp_path / "project")
    try:
        yield built
    finally:
        built.close()


def _run(stage: HookStage, source: str) -> int:
    return session_start.run_hook(
        session_start.HOOK_NAME,
        session_start.handle,
        stage.payload(
            hook_event_name="SessionStart", source=source, session_id="cc-1"
        ),
        namespace="claude",
    )


def _expected_notice(environ: dict[str, str]) -> str:
    return description_cap_notice(
        environ, InstallerLocations.from_runtime().global_command()
    )


def test_startup_without_the_variable_puts_the_notice_before_the_supply(
    stage: HookStage,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv(CAP_VARIABLE, raising=False)
    stage.plant("concept", CONCEPT)

    assert _run(stage, "startup") == 0

    written = capsys.readouterr().out
    notice = _expected_notice({})
    assert written.startswith(notice + "\n\n")
    assert OPEN_WORK_HEADER in written
    assert f"{CAP_VARIABLE} is absent" in stage.journal_text()


def test_the_notice_stands_even_when_the_supply_is_empty(
    stage: HookStage,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(CAP_VARIABLE, "2048")

    assert _run(stage, "startup") == 0

    assert capsys.readouterr().out == _expected_notice({CAP_VARIABLE: "2048"}) + "\n"
    journal = stage.journal_text()
    assert f"{CAP_VARIABLE} is too_small" in journal
    assert "stayed silent" in journal


def test_a_sufficient_value_adds_nothing(
    stage: HookStage,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stage.plant("concept", CONCEPT)
    monkeypatch.setenv(CAP_VARIABLE, str(CAP_REQUIRED))

    _run(stage, "startup")

    written = capsys.readouterr().out
    assert written.startswith("[ln_context] Current coordinate data")
    assert CAP_VARIABLE not in written
    assert CAP_VARIABLE not in stage.journal_text()


def test_resume_stays_silent(
    stage: HookStage,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv(CAP_VARIABLE, raising=False)
    stage.plant("concept", CONCEPT)

    assert _run(stage, "resume") == 0

    assert capsys.readouterr().out == ""
    assert CAP_VARIABLE not in stage.journal_text()
