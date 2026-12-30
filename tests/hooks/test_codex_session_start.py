"""Codex SessionStart — shared 본문을 공식 JSON 봉투에 싣는다."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Iterator

import pytest
from hook_stage import HookStage
from write_stage import CONCEPT

from lncontextservice.hooks import codex_session_start
from lncontextservice.plugin_skill import warm_up_manual


@pytest.fixture()
def stage(tmp_path: Path) -> Iterator[HookStage]:
    built = HookStage(tmp_path / "project")
    try:
        yield built
    finally:
        built.close()


def _run(stage: HookStage, source: str) -> int:
    return codex_session_start.run_hook(
        codex_session_start.HOOK_NAME,
        codex_session_start.handle,
        stage.payload(hook_event_name="SessionStart", source=source, session_id="codex-1"),
        namespace="codex",
    )


@pytest.mark.parametrize("source", ["startup", "clear", "compact"])
def test_주입문을_session_start_공식_JSON_봉투에_싣는다(
    stage: HookStage,
    capsys: pytest.CaptureFixture[str],
    source: str,
) -> None:
    stage.plant("concept", CONCEPT)

    assert _run(stage, source) == 0

    output = json.loads(capsys.readouterr().out)
    assert set(output) == {"hookSpecificOutput"}
    specific = output["hookSpecificOutput"]
    assert specific["hookEventName"] == "SessionStart"
    assert specific["additionalContext"].startswith(warm_up_manual() + "\n\n[ln_context]")
    assert specific["additionalContext"].count(warm_up_manual()) == 1
    assert "concept" in specific["additionalContext"]


def test_좌표가_비어도_매뉴얼_전문은_공급한다(
    stage: HookStage, capsys: pytest.CaptureFixture[str]
) -> None:
    assert _run(stage, "startup") == 0

    assert json.loads(capsys.readouterr().out)["hookSpecificOutput"]["additionalContext"] == warm_up_manual()


def test_store_absent_still_supplies_manual(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    import io
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps({
        "cwd": str(tmp_path), "source": "startup", "hook_event_name": "SessionStart",
    })))
    assert codex_session_start.main() == 0
    assert json.loads(capsys.readouterr().out)["hookSpecificOutput"]["additionalContext"] == warm_up_manual()


def test_resume은_Codex에서도_주입하지_않는다(
    stage: HookStage, capsys: pytest.CaptureFixture[str]
) -> None:
    stage.plant("concept", CONCEPT)

    assert _run(stage, "resume") == 0

    assert capsys.readouterr().out == ""


def test_coordinate_failure_does_not_drop_manual(
    stage: HookStage, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    def broken(*args: object) -> str:
        raise RuntimeError("coordinate failure witness")
    monkeypatch.setattr(codex_session_start.session_start, "supply_text", broken)
    assert _run(stage, "compact") == 0
    assert json.loads(capsys.readouterr().out)["hookSpecificOutput"]["additionalContext"] == warm_up_manual()
    assert "coordinate failure witness" in stage.journal_text()
