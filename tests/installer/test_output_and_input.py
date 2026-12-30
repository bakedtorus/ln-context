"""Reviewer tests for the installer output and input chains.

Throwaway directories only; no real HOME, LaunchAgents, profile, credential or daemon is touched.

* The design «never reads the standard input», beyond the existing AST check of ``input`` / ``.stdin`` /
  ``.isatty``: no module of the installer package imports a terminal reader (``getpass``, ``fileinput``, ``termios``,
  ``tty``, ``msvcrt``), names ``__stdin__``, opens ``/dev/tty`` or ``CON``, or reads file descriptor 0 — passes.
* Children the installer starts inherit its standard input unless the call says otherwise. The test below asks that
  every ``subprocess.run`` / ``Popen`` of the package passes ``stdin=`` or ``input=``; it was the reviewer's strict
  xfail (git and ``codex mcp add`` inherited the terminal) and passes since the design runs
  every child through one runner.
* The design says the branch diagnosis «also flushes the output buffer» before the first write. With the sections
  of the design the whole text was written at the end, after the store directory existed (the reviewer's strict
  xfail reproduced that); the design writes the WARNING as a progress line before the first write, and the test now
  passes.
* The summary line said «refused before anything was written» for every refusal paragraph, also for the
  ``--use-main-store`` discovery mismatch, which was raised after the project steps wrote the onboarding blocks (the
  reviewer's strict xfail). The design judges the mismatch before the first write and reads the last line's words
  from the steps that wrote.
"""

from __future__ import annotations

from installer_tree import installer_modules
import ast
import io
import subprocess
from pathlib import Path
from typing import List

import pytest

from lninstaller import cli
from lncontextservice.installer import project_layer
from lninstallbase.installer_names import PROJECT_VERB
from lninstallbase.output_sections import SUMMARY_HEAD
from lninstallbase.installer_names import USE_MAIN_STORE
from lncontext.store.store_discovery import STORE_DIRECTORY_NAME

TERMINAL_READER_MODULES = {"getpass", "fileinput", "termios", "tty", "msvcrt", "curses", "readline"}
TERMINAL_PATHS = {"/dev/tty", "CON", "CONIN$", "/dev/stdin"}


def _modules() -> List[Path]:
    return installer_modules()


def _git(root: Path, *arguments: str) -> None:
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", *arguments], cwd=str(root), check=True,
                   capture_output=True, text=True, encoding="utf-8")


def test_no_installer_module_imports_a_terminal_reader_or_opens_the_terminal() -> None:
    offenders: List[str] = []
    for path in _modules():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                offenders.extend(f"{path.name}:{node.lineno}: import {alias.name}" for alias in node.names
                                 if alias.name.split(".")[0] in TERMINAL_READER_MODULES)
            if isinstance(node, ast.ImportFrom) and (node.module or "").split(".")[0] in TERMINAL_READER_MODULES:
                offenders.append(f"{path.name}:{node.lineno}: from {node.module}")
            if isinstance(node, ast.Attribute) and node.attr == "__stdin__":
                offenders.append(f"{path.name}:{node.lineno}: .__stdin__")
            if isinstance(node, ast.Constant) and node.value in TERMINAL_PATHS:
                offenders.append(f"{path.name}:{node.lineno}: {node.value!r}")
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "read"
                    and node.args and isinstance(node.args[0], ast.Constant) and node.args[0].value == 0):
                offenders.append(f"{path.name}:{node.lineno}: read(0, ...)")
    assert offenders == []
    assert len(_modules()) > 20


def _child_calls_without_their_own_stdin() -> List[str]:
    found: List[str] = []
    for path in _modules():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and isinstance(node.func.value, ast.Name) and node.func.value.id == "subprocess"
                    and node.func.attr in ("run", "Popen", "call", "check_call", "check_output")):
                continue
            keywords = {keyword.arg for keyword in node.keywords}
            if not keywords & {"stdin", "input"}:
                found.append(f"{path.name}:{node.lineno}: subprocess.{node.func.attr}")
    return found


def test_every_child_process_of_the_installer_gets_its_own_standard_input() -> None:
    assert _child_calls_without_their_own_stdin() == []


def test_the_only_subprocess_calls_of_the_installer_are_in_the_child_runner() -> None:
    """the calls of git and ``codex mcp add`` go through ``child_process.run_child``; no other module of the package calls ``subprocess`` or ``os.system``."""
    found: List[str] = []
    for path in _modules():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module == "subprocess":
                found.append(f"{path.name}:{node.lineno}: from subprocess import ...")
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and isinstance(node.func.value, ast.Name)
                    and ((node.func.value.id == "subprocess"
                          and node.func.attr in ("run", "Popen", "call", "check_call", "check_output", "getoutput",
                                                 "getstatusoutput"))
                         or (node.func.value.id == "os" and (node.func.attr in ("system", "popen")
                                                             or node.func.attr.startswith(("spawn", "exec")))))):
                found.append(f"{path.name}:{node.lineno}: {node.func.value.id}.{node.func.attr}")
    assert sorted({entry.split(":", 1)[0] for entry in found}) == ["child_process.py"], found


class _WriteWitness(io.StringIO):
    """A sink that remembers whether the store directory stood when a WARNING line reached it."""

    def __init__(self, store: Path) -> None:
        super().__init__()
        self.store = store
        self.warning_seen_before_store: List[bool] = []

    def write(self, text: str) -> int:
        if "WARNING" in text:
            self.warning_seen_before_store.append(not self.store.exists())
        return super().write(text)


def test_the_branch_warning_reaches_the_output_before_the_store_directory_is_written(tmp_path: Path) -> None:
    """the WARNING is a progress line before the first write. The design also has it stand again
    in the errors section at the end, after the store exists — so the first write that carries it is the one that
    must come before the store, and the later ones are the errors section and the summary."""
    site = tmp_path / "plain-git"
    site.mkdir()
    _git(site, "init", "-q", "-b", "side")
    _git(site, "commit", "-q", "--allow-empty", "-m", "init")
    sink = _WriteWitness(site / STORE_DIRECTORY_NAME)
    code = cli.main([PROJECT_VERB], sink=sink, cwd=site, run_log_directory=tmp_path / "logs")
    assert code == 0, sink.getvalue()
    assert sink.warning_seen_before_store, sink.getvalue()  # the diagnosis did warn
    assert sink.warning_seen_before_store[0], sink.getvalue()
    assert sink.warning_seen_before_store[1:] == [False], sink.getvalue()  # the sections, written at the end


def test_the_branch_warning_of_an_undetermined_default_is_raised_and_the_run_still_succeeds(tmp_path: Path) -> None:
    """The half of the design the sections keep: the WARNING is raised, informational, and the exit code is 0."""
    site = tmp_path / "plain-git"
    site.mkdir()
    _git(site, "init", "-q", "-b", "side")
    _git(site, "commit", "-q", "--allow-empty", "-m", "init")
    sink = _WriteWitness(site / STORE_DIRECTORY_NAME)
    code = cli.main([PROJECT_VERB], sink=sink, cwd=site, run_log_directory=tmp_path / "logs")
    text = sink.getvalue()
    assert code == 0, text
    assert "WARNING" in text and (site / STORE_DIRECTORY_NAME).is_dir()
    assert text.splitlines()[-1].startswith(SUMMARY_HEAD) and "· exit 0 ·" in text.splitlines()[-1]


class _Elsewhere:
    directory = "/somewhere/else/.ln_context"
    absence_reason = None  # a store was found, only not the main one

    def statement(self) -> str:
        return "a stub resolution elsewhere"


def _worktree_sharing_the_main_store(tmp_path: Path) -> Path:
    main = tmp_path / "main"
    main.mkdir()
    _git(main, "init", "-q", "-b", "main")
    _git(main, "commit", "-q", "--allow-empty", "-m", "init")
    first = cli.main([PROJECT_VERB], sink=io.StringIO(), cwd=main, run_log_directory=tmp_path / "logs")
    assert first == 0
    side = tmp_path / "side"
    _git(main, "worktree", "add", "-q", str(side), "-b", "side")
    return side


def test_a_refusal_after_the_project_steps_wrote_does_not_say_nothing_was_written(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Was the reviewer's strict xfail: the discovery mismatch was judged after the onboarding blocks were written and
    the last line said nothing was. The design clause moves the judgement before the first write, since its
    values (discovery's answer, the main store) all stand before it — so this refusal now comes before any write, and
    its last line says so truthfully; the after-writing words of the same line are in ``test_project_refusals.py``."""
    side = _worktree_sharing_the_main_store(tmp_path)
    monkeypatch.setattr(project_layer, "discover_store", lambda _root: _Elsewhere())
    sink = io.StringIO()
    code = cli.main([PROJECT_VERB, USE_MAIN_STORE], sink=sink, cwd=side, run_log_directory=tmp_path / "logs")
    text = sink.getvalue()
    assert code == 1, text
    assert not (side / "CLAUDE.md").exists() and not (side / "AGENTS.md").exists(), text
    assert "does not pick the main checkout's store" in text
    last = text.splitlines()[-1]
    assert "refused before anything was written" in last and "[failed] store discovery check" in last, text
