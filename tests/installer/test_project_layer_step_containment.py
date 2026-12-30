"""The project layer contains each step's failure in that step.

A step that raises is that step's «[failed] <step> failed — <kind>: <text>» line, with a traceback in the error log;
the steps already done and the steps after it still print their lines; a step that rests on a failed earlier step does
not run and prints «[skipped] <step> — <earlier step> failed»; only a configuration file that could not be parsed
(``ConfigUnreadable``) gets «the config could not be read»; any [failed] makes the exit code 1.

Stand-ins only: throwaway project and home directories; a step is made to raise by replacing it in its module.
"""

from __future__ import annotations

import io
import logging
from pathlib import Path
from typing import Callable, List, Tuple, Type

import pytest

from lncontextservice.installer import project_wiring
from lninstaller import cli
from lncontextservice.installer import project_layer
from lninstallbase.output_sections import sections_of
from lncontextservice.installer.claude_hook_wiring import WHERE as CLAUDE_HOOKS_WHERE
from lninstallbase.config_reading import CONFIG_UNREADABLE_WORDS, ConfigUnreadable
from lninstallbase.installer_names import PROJECT_VERB
from lncontextservice.installer.project_wiring import (
    CHECKOUT_JUDGEMENT_STEP,
    GITIGNORE_STEP,
    LEGACY_BACKUP_STEP,
    LOCAL_STORE_MARKER_STEP,
    MARKER_UNTRACKED_STEP,
    ONBOARDING_TARGETS,
    STORE_DIRECTORY_STEP,
)
from lncontext.store.store_discovery import STORE_DIRECTORY_NAME


def _run(tmp_path: Path) -> Tuple[int, str, Path]:
    project = tmp_path / "project"
    project.mkdir(exist_ok=True)
    sink = io.StringIO()
    code = cli.main([PROJECT_VERB], sink, home=tmp_path / "home", cwd=project)
    return code, sink.getvalue(), project


def _result_lines(text: str) -> List[str]:
    # The progress lines repeat each step's line; the sections are read here.
    return [line.strip() for line in sections_of(text).splitlines() if line.strip().startswith("[")]


def _raising(kind: Type[Exception], words: str) -> Callable[..., object]:
    def raise_it(*_arguments: object, **_keywords: object) -> object:
        raise kind(words)
    return raise_it


@pytest.mark.parametrize("kind", [ValueError, OSError, RuntimeError])
def test_an_exception_of_one_project_step_fails_only_that_step_and_every_other_line_prints(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
        kind: Type[Exception]) -> None:
    monkeypatch.setattr(project_wiring, "_legacy_backup_directory",
                        _raising(kind, "a value the backup step refused"))
    with caplog.at_level(logging.ERROR):
        code, text, project = _run(tmp_path)
    lines = _result_lines(text)
    failed = [line for line in lines if line.startswith("[failed]")]
    assert failed == [f"[failed] {LEGACY_BACKUP_STEP} failed — {kind.__name__}: a value the backup step refused"], lines
    assert code == 1
    assert CONFIG_UNREADABLE_WORDS not in text, text
    # The steps before and after the failed one still ran and printed their lines.
    for step in (STORE_DIRECTORY_STEP, GITIGNORE_STEP, LOCAL_STORE_MARKER_STEP, *ONBOARDING_TARGETS):
        assert any(line.startswith("[created]") and f"] {step} " in line + " " for line in lines), (step, lines)
    assert any(CLAUDE_HOOKS_WHERE in line for line in lines), lines
    assert (project / STORE_DIRECTORY_NAME).is_dir()
    assert "The project install is not complete" in text
    records = [record for record in caplog.records if "why=layer_raised" in record.getMessage()]
    assert records and records[0].exc_info is not None, caplog.records


def test_a_step_that_rests_on_a_failed_store_directory_is_skipped(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(project_wiring, "_store_directory", _raising(PermissionError, "no room for the store"))
    code, text, project = _run(tmp_path)
    lines = _result_lines(text)
    assert f"[failed] {STORE_DIRECTORY_STEP} failed — PermissionError: no room for the store" in lines, lines
    for step in (GITIGNORE_STEP, LOCAL_STORE_MARKER_STEP, MARKER_UNTRACKED_STEP):
        assert f"[skipped] {step} — {STORE_DIRECTORY_STEP} failed" in lines, (step, lines)
    # Steps that do not rest on the store still run.
    assert any(line.startswith(f"[no change] {LEGACY_BACKUP_STEP}") for line in lines), lines
    for name in ONBOARDING_TARGETS:
        assert any(line.startswith(f"[created] {name}") for line in lines), (name, lines)
    assert code == 1
    assert not (project / STORE_DIRECTORY_NAME).exists()


def test_a_marker_step_that_raises_skips_the_untracked_check(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(project_wiring, "_local_store_marker", _raising(OSError, "the marker could not be placed"))
    code, text, _project = _run(tmp_path)
    lines = _result_lines(text)
    assert f"[failed] {LOCAL_STORE_MARKER_STEP} failed — OSError: the marker could not be placed" in lines, lines
    assert f"[skipped] {MARKER_UNTRACKED_STEP} — {LOCAL_STORE_MARKER_STEP} failed" in lines, lines
    assert code == 1


def test_a_checkout_judgement_that_raises_fails_that_step_and_skips_the_bridges_without_config_words(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # An undecodable answer from a child process, made to raise here in the project layer.
    undecodable = UnicodeDecodeError("utf-8", b"\xff", 0, 1, "invalid start byte")

    def judgement(*_arguments: object) -> bool:
        raise undecodable
    monkeypatch.setattr(project_wiring, "_is_the_lncontext_checkout", judgement)
    code, text, project = _run(tmp_path)
    lines = _result_lines(text)
    assert f"[failed] {CHECKOUT_JUDGEMENT_STEP} failed — UnicodeDecodeError: {undecodable}" in lines, lines
    for name in ONBOARDING_TARGETS:
        assert f"[skipped] {name} — {CHECKOUT_JUDGEMENT_STEP} failed" in lines, (name, lines)
        assert not (project / name).exists()
    assert any(line.startswith(f"[created] {STORE_DIRECTORY_STEP}") for line in lines), lines
    assert CONFIG_UNREADABLE_WORDS not in text, text
    assert code == 1


def test_only_an_unreadable_config_of_a_project_step_is_reported_as_an_unreadable_config(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(project_layer, "report_project_hooks",
                        _raising(ConfigUnreadable, "/project/.claude/settings.json — Expecting value"))
    code, text, _project = _run(tmp_path)
    lines = _result_lines(text)
    assert (f"[failed] {CLAUDE_HOOKS_WHERE} failed — {CONFIG_UNREADABLE_WORDS}: "
            "/project/.claude/settings.json — Expecting value") in lines, lines
    assert [line for line in lines if line.startswith("[failed]")] == [
        f"[failed] {CLAUDE_HOOKS_WHERE} failed — {CONFIG_UNREADABLE_WORDS}: "
        "/project/.claude/settings.json — Expecting value"], lines
    assert any(line.startswith(f"[created] {STORE_DIRECTORY_STEP}") for line in lines), lines
    assert code == 1


def test_a_judgement_before_the_first_write_that_raises_skips_the_site_and_the_hooks_and_writes_nothing(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(project_layer, "examine", _raising(RuntimeError, "git could not be asked"))
    code, text, project = _run(tmp_path)
    lines = _result_lines(text)
    assert lines == [
        f"[skipped] {project_layer.PROJECT_SITE_WHERE} — {project_layer.WORKTREE_CHOICE_WHERE} failed",
        f"[skipped] {CLAUDE_HOOKS_WHERE} — {project_layer.WORKTREE_CHOICE_WHERE} failed",
        f"[failed] {project_layer.WORKTREE_CHOICE_WHERE} failed — RuntimeError: git could not be asked",
    ], lines
    assert code == 1
    assert not (project / STORE_DIRECTORY_NAME).exists()
    assert not any((project / name).exists() for name in ONBOARDING_TARGETS)


def test_a_keyboard_interrupt_of_a_project_step_is_not_contained(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def interrupted(*_arguments: object) -> object:
        raise KeyboardInterrupt
    monkeypatch.setattr(project_wiring, "_legacy_backup_directory", interrupted)
    with pytest.raises(KeyboardInterrupt):
        _run(tmp_path)
