"""Reviewer edges —.

The implementer's tests (test_project_layer_step_containment.py) leave the branch diagnosis, the store discovery check
and the profile home check without an exception test; these three show them. The last test drives the project layer
over a real read-only project directory (no stand-in), where the other tests raise step failures with stand-ins only.

Stand-ins only for the three step tests: throwaway project and home directories; a step is made to raise by replacing
it in its module.
"""

from __future__ import annotations

import io
from pathlib import Path
from typing import Callable, List, Tuple, Type

import pytest

from lninstaller import cli
from lncontextservice.installer import project_layer
from lninstallbase.output_sections import sections_of
from lncontextservice.installer.claude_hook_wiring import WHERE as CLAUDE_HOOKS_WHERE
from lninstallbase.config_reading import CONFIG_UNREADABLE_WORDS
from lninstallbase.installer_names import PROJECT_VERB
from lncontextservice.installer.project_wiring import (
    GITIGNORE_STEP,
    LEGACY_BACKUP_STEP,
    LOCAL_STORE_MARKER_STEP,
    MARKER_UNTRACKED_STEP,
    ONBOARDING_TARGETS,
    STORE_DIRECTORY_STEP,
)
from lncontextservice.installer.worktree_choice import ChoiceVerdict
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


def test_a_branch_diagnosis_that_raises_fails_only_that_step_and_the_site_and_hooks_still_run(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(project_layer, "diagnose_branch", _raising(RuntimeError, "git branch could not be asked"))
    code, text, project = _run(tmp_path)
    lines = _result_lines(text)
    assert [line for line in lines if line.startswith("[failed]")] == [
        f"[failed] {project_layer.BRANCH_DIAGNOSIS_WHERE} failed — RuntimeError: git branch could not be asked"], lines
    assert any(line.startswith(f"[created] {STORE_DIRECTORY_STEP}") for line in lines), lines
    assert any(CLAUDE_HOOKS_WHERE in line and not line.startswith("[skipped]") for line in lines), lines
    assert (project / STORE_DIRECTORY_NAME).is_dir()
    assert CONFIG_UNREADABLE_WORDS not in text, text
    assert "The project install is not complete" in text
    assert code == 1


def test_a_store_discovery_check_that_raises_fails_that_step_and_skips_the_hooks(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # A worktree that chose the main checkout's store (--use-main-store), stood in by the verdict itself.
    monkeypatch.setattr(project_layer, "judge", lambda *_a, **_k: ChoiceVerdict(make_store=False, uses_main_store=True))
    monkeypatch.setattr(project_layer, "discover_store", _raising(OSError, "the store could not be discovered"))
    code, text, project = _run(tmp_path)
    lines = _result_lines(text)
    assert [line for line in lines if line.startswith("[failed]")] == [
        f"[failed] {project_layer.STORE_DISCOVERY_CHECK_WHERE} failed — OSError: the store could not be discovered"], lines
    assert f"[skipped] {CLAUDE_HOOKS_WHERE} — {project_layer.STORE_DISCOVERY_CHECK_WHERE} failed" in lines, lines
    assert not (project / ".claude").exists()
    assert "The project install stopped" not in text
    assert code == 1


def test_a_profile_home_check_that_raises_skips_the_site_and_the_hooks_and_writes_nothing(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(project_layer, "role_conflict", _raising(ValueError, "the profile home could not be compared"))
    code, text, project = _run(tmp_path)
    lines = _result_lines(text)
    assert lines == [
        f"[skipped] {project_layer.PROJECT_SITE_WHERE} — {project_layer.PROFILE_CHECK_WHERE} failed",
        f"[skipped] {CLAUDE_HOOKS_WHERE} — {project_layer.PROFILE_CHECK_WHERE} failed",
        f"[failed] {project_layer.PROFILE_CHECK_WHERE} failed — ValueError: the profile home could not be compared",
    ], lines
    assert CONFIG_UNREADABLE_WORDS not in text, text
    assert code == 1
    assert not (project / STORE_DIRECTORY_NAME).exists()
    assert not any((project / name).exists() for name in ONBOARDING_TARGETS)


@pytest.mark.environment("not_root", reason="POSIX permission bits, not root")
def test_a_real_read_only_project_directory_fails_each_writing_step_in_its_own_line(tmp_path: Path) -> None:
    """No stand-in: a project directory the installer may not write into (mode 0o555).

    The store step fails with the real PermissionError, the three steps inside the store are skipped, the legacy
    backup step still runs, each bridge fails in its own line, the hooks step writes nothing and says so (the hooks
    stand in the user settings), nothing is written, exit 1.
    """
    project = tmp_path / "project"
    project.mkdir()
    project.chmod(0o555)
    try:
        sink = io.StringIO()
        code = cli.main([PROJECT_VERB], sink, home=tmp_path / "home", cwd=project)
    finally:
        project.chmod(0o755)
    text = sink.getvalue()
    lines = _result_lines(text)
    assert any(line.startswith(f"[failed] {STORE_DIRECTORY_STEP} failed — PermissionError:") for line in lines), lines
    for step in (GITIGNORE_STEP, LOCAL_STORE_MARKER_STEP, MARKER_UNTRACKED_STEP):
        assert f"[skipped] {step} — {STORE_DIRECTORY_STEP} failed" in lines, (step, lines)
    assert any(line.startswith(f"[no change] {LEGACY_BACKUP_STEP}") for line in lines), lines
    for name in ONBOARDING_TARGETS:
        assert any(line.startswith(f"[failed] {name} failed — PermissionError:") for line in lines), (name, lines)
    assert any(line.startswith(f"[same] {CLAUDE_HOOKS_WHERE}") and "no hook of ours" in line for line in lines), lines
    assert CONFIG_UNREADABLE_WORDS not in text, text
    assert "The project install is not complete" in text
    assert code == 1
    assert list(project.iterdir()) == []
