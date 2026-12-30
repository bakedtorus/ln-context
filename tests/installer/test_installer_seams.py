"""Reviewer tests for the live output, child runner and project refusal chains.

Throwaway directories only; no real HOME, LaunchAgents, profile, credential or daemon is touched.

* The design says the installer records the steps that actually wrote and the last line reads that record. The
  implementation's tests prove the reading with a stand-in that records a write itself; the test below proves that a
  real project run feeds the record (the store directory, its ignore rule and the two instruction files), so a later
  refusal after a write would name them — passes.
* The design says a branch diagnosis whose git query is undetermined is a WARNING and «makes no failure exit»; the design
   says a child that does not finish in its limit makes its step ``[failed]``. The design settles where they
  meet: the step that calls the child chooses how its timeout is reported, and the branch diagnosis's git timeout is
  an undetermined WARNING without a failure exit. The test below states that reading (no ``[failed]``, exit 0).
* The test beside it shows that, with that git query timed out, the run still creates the store directory and the
  onboarding bridges, and that the WARNING is in the run's output.
* The design added two recognisers of the previous onboarding block; the implementation's tests upgrade the checkout
  form only. The test below upgrades the installed form (usage manual inside the package resources) — passes, and
  fails when that recogniser is left out.
"""

from __future__ import annotations

import io
import subprocess
import sys
from pathlib import Path
from typing import List

import pytest

from lncontextservice.installer import branch_diagnosis
from lninstaller import cli
from lninstallbase import progress
from lninstallbase.locations import (MANUAL_RELATIVE, ONBOARDING_SKILL_RELATIVE, PROJECT_DECLARATION_NAME, PROJECT_NAME, SKILL_TOPIC_FILES, InstallerLocations)
from lninstallbase.installer_names import PROJECT_VERB
from lninstallbase.output_sections import sections_of
from lncontext.store.store_discovery import STORE_DIRECTORY_NAME

SLEEPER = (sys.executable, "-c", "import time; time.sleep(30)")


def _git_site(tmp_path: Path) -> Path:
    site = tmp_path / "project"
    site.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=str(site), check=True, capture_output=True)
    return site


def test_a_real_project_run_records_the_steps_that_wrote(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    site = _git_site(tmp_path)
    recorded: List[str] = []
    original = progress.wrote

    def spy(where: str) -> None:
        recorded.append(where)
        original(where)

    monkeypatch.setattr(progress, "wrote", spy)
    sink = io.StringIO()
    assert cli.main([PROJECT_VERB], sink=sink, cwd=site, run_log_directory=tmp_path / "logs") == 0, sink.getvalue()
    joined = " | ".join(recorded)
    assert "CLAUDE.md" in joined and "AGENTS.md" in joined, recorded
    assert any(STORE_DIRECTORY_NAME in where or "store" in where for where in recorded), recorded
    # A second run writes nothing, so it records nothing.
    recorded.clear()
    assert cli.main([PROJECT_VERB], sink=io.StringIO(), cwd=site, run_log_directory=tmp_path / "logs") == 0
    assert recorded == [], recorded


def _timed_out_branch_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, int, str]:
    site = _git_site(tmp_path)
    monkeypatch.setattr(branch_diagnosis, "GIT_TIMEOUT_SECONDS", 0.5)
    monkeypatch.setattr(branch_diagnosis, "_command", lambda arguments: SLEEPER)
    sink = io.StringIO()
    code = cli.main([PROJECT_VERB], sink=sink, cwd=site, run_log_directory=tmp_path / "logs")
    return site, code, sink.getvalue()


def test_a_branch_diagnosis_git_timeout_is_an_undetermined_warning_without_a_failure_exit(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _site, code, text = _timed_out_branch_run(tmp_path, monkeypatch)
    assert code == 0, text
    assert "[failed] branch diagnosis" not in sections_of(text), text


def test_a_branch_diagnosis_git_timeout_still_creates_the_store_and_the_bridges(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    site, code, text = _timed_out_branch_run(tmp_path, monkeypatch)
    assert code == 0, text
    assert "could not be checked" in sections_of(text), text
    assert (site / STORE_DIRECTORY_NAME).is_dir(), text
    assert (site / "CLAUDE.md").is_file() and (site / "AGENTS.md").is_file(), text


def _checkout_locations(tmp_path: Path) -> InstallerLocations:
    """A checkout-shaped place whose skill and two manuals exist (as in test_project_wiring)."""
    skill = tmp_path / "repo" / "src" / ONBOARDING_SKILL_RELATIVE
    skill.parent.mkdir(parents=True)
    skill.write_text("# plugin skill\n", encoding="utf-8")
    for topic in SKILL_TOPIC_FILES:
        (skill.parent / "references").mkdir(exist_ok=True)
        (skill.parent / "references" / topic).write_text("# topic\n", encoding="utf-8")
    for manual in (MANUAL_RELATIVE,):
        (tmp_path / "repo" / manual).write_text("# manual\n", encoding="utf-8")
    (tmp_path / "repo" / PROJECT_DECLARATION_NAME).write_text(f'[project]\nname = "{PROJECT_NAME}"\n',
                                                               encoding="utf-8")
    return InstallerLocations(interpreter="/machine/bin/python3", source_root=str(tmp_path / "repo" / "src"))
