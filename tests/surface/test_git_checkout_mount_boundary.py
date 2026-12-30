"""Git that stops at a filesystem boundary says «not a git repository» — that is outside git.

Under a container's bind mount, git without GIT_DISCOVERY_ACROSS_FILESYSTEM ends with 128 and
«fatal: not a git repository (or any parent up to mount point …)» plus «Stopping at filesystem
boundary». A fake git (a real child process run through this interpreter) writes that answer; the
checkout lookup must read it as outside git, so discovery offers the founding command. Another 128
answer is still «could not ask».
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from lnportableio import git_checkout
from lnportableio.git_checkout import main_checkout_of
from lncontext.store.store_discovery import ABSENT_GIT_UNASKED, ABSENT_OUTSIDE_GIT, discover_store

_FAKE_GIT = """\
import sys
sys.stderr.write(sys.argv[1])
sys.exit(128)
"""

_MOUNT_BOUNDARY = (
    "fatal: not a git repository (or any parent up to mount point /Users/someone)\n"
    "Stopping at filesystem boundary (GIT_DISCOVERY_ACROSS_FILESYSTEM not set).\n"
)


def _route_git_to_fake(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, stderr: str) -> None:
    script = tmp_path / "fake_git.py"
    script.write_text(_FAKE_GIT, encoding="utf-8")
    real_run = subprocess.run

    def run(command: Any, *args: Any, **kwargs: Any) -> Any:
        if list(command)[:1] == ["git"]:
            command = [sys.executable, "-I", str(script), stderr]
        return real_run(command, *args, **kwargs)

    monkeypatch.setattr(git_checkout.subprocess, "run", run)


def test_the_mount_boundary_answer_is_outside_git(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = tmp_path / "project"
    project.mkdir()
    _route_git_to_fake(monkeypatch, tmp_path, _MOUNT_BOUNDARY)
    assert main_checkout_of(project).outside_git()
    resolution = discover_store(project)
    assert not resolution.found()
    assert resolution.absence_reason == ABSENT_OUTSIDE_GIT
    assert not resolution.repair_first(), "the founding command is offered"


def test_another_128_answer_is_still_unasked(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = tmp_path / "project"
    project.mkdir()
    _route_git_to_fake(monkeypatch, tmp_path, "fatal: detected dubious ownership in repository\n")
    assert main_checkout_of(project).unasked()
    assert discover_store(project).absence_reason == ABSENT_GIT_UNASKED
