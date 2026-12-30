"""The project layer's refusals are [failed] lines with cause and action, and the last line reads what was written
— throwaway directories only.

* the three refusals — a project site that is the profile home, a worktree without its argument, a discovery that does
  not pick the main checkout's store — each stand in the errors section as a ``[failed]`` line with a non-empty cause
  line and action line and their paragraph as detail lines, and the last line counts at least one error;
* a refusal before the first write ends with «refused before anything was written»;
* the last line's words come from the steps that wrote: none, or the list and «check them with git status».
"""

from __future__ import annotations

import io
import subprocess
from pathlib import Path
from typing import List

import pytest

from lnprofilehome.profile_place import ENV_PROFILE_HOME
from lninstaller import cli
from lncontextservice.installer import project_layer
from lninstallbase.installer_names import PROJECT_VERB
from lninstallbase.output_sections import (
    ERRORS_TITLE,
    REFUSED_BEFORE_WRITING,
    SUMMARY_HEAD,
    sections_of,
    summary_line,
)
from lninstallbase.problem_report import ACTION_LABEL, CAUSE_LABEL, Problem
from lninstallbase.installer_names import USE_MAIN_STORE
from lncontext.store.store_discovery import STORE_DIRECTORY_NAME


def _git(root: Path, *arguments: str) -> None:
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", *arguments], cwd=str(root), check=True,
                   capture_output=True, text=True, encoding="utf-8")


def _errors(text: str) -> List[str]:
    return sections_of(text).split(ERRORS_TITLE, 1)[1].splitlines()


def _assert_failed_with_cause_and_action(text: str, head: str, paragraph_word: str) -> None:
    errors = _errors(text)
    index = next((i for i, line in enumerate(errors) if line.startswith(f"[failed] {head}")), None)
    assert index is not None, text
    cause, action = errors[index + 1].strip(), errors[index + 2].strip()
    assert cause.startswith(CAUSE_LABEL) and cause[len(CAUSE_LABEL):].strip(), errors
    assert action.startswith(ACTION_LABEL) and action[len(ACTION_LABEL):].strip(), errors
    assert any(paragraph_word in line for line in errors[index:]), errors  # the paragraph stays as detail lines
    last = text.splitlines()[-1]
    assert last.startswith(SUMMARY_HEAD) and not last.startswith(f"{SUMMARY_HEAD} 0 "), last
    assert f"[failed] {head}" in last and REFUSED_BEFORE_WRITING in last, last


def _main_with_store(tmp_path: Path) -> Path:
    main = tmp_path / "main"
    main.mkdir()
    _git(main, "init", "-q", "-b", "main")
    _git(main, "commit", "-q", "--allow-empty", "-m", "init")
    assert cli.main([PROJECT_VERB], sink=io.StringIO(), cwd=main, run_log_directory=tmp_path / "logs") == 0
    return main


def test_a_project_site_that_is_the_profile_home_is_a_failed_line_before_any_write(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    site = tmp_path / "project"
    site.mkdir()
    monkeypatch.setenv(ENV_PROFILE_HOME, str(site / STORE_DIRECTORY_NAME))
    sink = io.StringIO()
    code = cli.main([PROJECT_VERB], sink=sink, cwd=site, run_log_directory=tmp_path / "logs")
    text = sink.getvalue()
    assert code == 1, text
    _assert_failed_with_cause_and_action(text, project_layer.PROFILE_CHECK_WHERE, "Nothing was created")
    assert not (site / "CLAUDE.md").exists()


def test_a_worktree_without_its_argument_is_a_failed_line_with_exit_2(tmp_path: Path) -> None:
    main = _main_with_store(tmp_path)
    side = tmp_path / "side"
    _git(main, "worktree", "add", "-q", str(side), "-b", "side")
    sink = io.StringIO()
    code = cli.main([PROJECT_VERB], sink=sink, cwd=side, run_log_directory=tmp_path / "logs")
    text = sink.getvalue()
    assert code == 2, text
    _assert_failed_with_cause_and_action(text, project_layer.WORKTREE_CHOICE_WHERE, "Say which one you mean")
    action = next(line for line in _errors(text) if line.strip().startswith(ACTION_LABEL))
    assert USE_MAIN_STORE in action
    assert not (side / "CLAUDE.md").exists()


class _Elsewhere:
    directory = "/somewhere/else/.ln_context"
    absence_reason = None  # a store was found, only not the main one

    def statement(self) -> str:
        return "a stub resolution elsewhere"


def test_a_discovery_that_does_not_pick_the_main_store_is_a_failed_line_before_any_write(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    main = _main_with_store(tmp_path)
    side = tmp_path / "side"
    _git(main, "worktree", "add", "-q", str(side), "-b", "side")
    monkeypatch.setattr(project_layer, "discover_store", lambda _root: _Elsewhere())
    sink = io.StringIO()
    code = cli.main([PROJECT_VERB, USE_MAIN_STORE], sink=sink, cwd=side, run_log_directory=tmp_path / "logs")
    text = sink.getvalue()
    assert code == 1, text
    _assert_failed_with_cause_and_action(text, project_layer.STORE_DISCOVERY_CHECK_WHERE, "Nothing here claims to share")
    assert "/somewhere/else/.ln_context" in _errors(text)[_errors(text).index(next(
        line for line in _errors(text) if line.startswith("[failed]"))) + 1]
    assert not (side / "CLAUDE.md").exists() and not (side / "AGENTS.md").exists()


def test_the_last_line_reads_the_steps_that_wrote() -> None:
    problem = Problem.failed("store discovery check — refused", cause="a cause", action="an action")
    before = summary_line([problem], exit_code=1, log_place="L", refused=True)
    assert f"· {REFUSED_BEFORE_WRITING} ·" in before
    after = summary_line([problem], exit_code=1, log_place="L", refused=True, written=("CLAUDE.md", "AGENTS.md"))
    assert REFUSED_BEFORE_WRITING not in after
    assert "· refused after writing: CLAUDE.md, AGENTS.md — check them with git status ·" in after
    assert "refused" not in summary_line([problem], exit_code=1, log_place="L", written=("CLAUDE.md",))


def test_a_refused_run_names_the_steps_its_record_says_wrote(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The last line reads the run's record of written steps (:func:`lninstallbase.progress.wrote`): a stand-in
    check that records a write before it refuses makes the line say «refused after writing»."""
    from lninstallbase import progress
    from lncontextservice.installer.worktree_choice import Refusal

    def conflict_after_a_write(_root: Path, _profile: Path) -> Refusal:
        progress.wrote("CLAUDE.md")
        return Refusal("refused — a stand-in refusal.\n\nIts paragraph.", cause="a stand-in cause",
                       action="a stand-in action")

    site = tmp_path / "project"
    site.mkdir()
    monkeypatch.setattr(project_layer, "role_conflict", conflict_after_a_write)
    sink = io.StringIO()
    assert cli.main([PROJECT_VERB], sink=sink, cwd=site, run_log_directory=tmp_path / "logs") == 1
    last = sink.getvalue().splitlines()[-1]
    assert "refused after writing: CLAUDE.md — check them with git status" in last, sink.getvalue()


def test_a_new_store_on_wsl_file_system_is_a_failed_line_before_any_write(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # Windows does not open a store on WSL's file system, so the project command does not found one there.
    site = tmp_path / "project"
    site.mkdir()
    on_share = str(project_layer.canonical_path(site))
    monkeypatch.setattr(project_layer, "wsl_share_of", lambda path: ("Ubuntu", "/root/project") if path == on_share else None)
    sink = io.StringIO()
    code = cli.main([PROJECT_VERB], sink=sink, cwd=site, run_log_directory=tmp_path / "logs")
    text = sink.getvalue()
    assert code == 1, text
    _assert_failed_with_cause_and_action(text, project_layer.STORE_PLACE_CHECK_WHERE, "none is created here")
    assert not (site / STORE_DIRECTORY_NAME).exists() and not (site / "CLAUDE.md").exists()
