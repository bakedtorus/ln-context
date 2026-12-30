"""설계, now the design, at the branch diagnosis: a successful git exit's undecodable stderr changes no part of its answer.

The stderr of a successful child is read as empty with one hex warning, and the branch diagnosis also takes an
UnicodeDecodeError as «undetermined». The second makes the test which compares only ``inside_git``, blind
to a return of the strict success-stderr decode. This pin compares the whole diagnosis — the branch, HEAD state,
default branch and ``unavailable`` — on a real repository and a real linked worktree, with each successful byte-mode
git exit given a stderr that is not UTF-8, so the same return turns the answer into «undetermined» here and fails.
"""
from __future__ import annotations

import logging
import subprocess
from pathlib import Path
from typing import Any, List

import pytest
from git_layouts import repository, stand_store, worktree_of

from lncontextservice.installer import branch_diagnosis
from lncontextservice.installer.branch_diagnosis import diagnose_branch

# «warning: café» with é in cp1252 -- not UTF-8.
_LOCALIZED_WARNING = b"warning: caf\xe9\n"


def _append_undecodable_stderr_to_successes(monkeypatch: pytest.MonkeyPatch) -> List[Any]:
    real_run = subprocess.run
    touched: List[Any] = []

    def run(command: Any, *args: Any, **kwargs: Any) -> Any:
        done = real_run(command, *args, **kwargs)
        byte_mode = not (kwargs.get("text") or kwargs.get("encoding") or kwargs.get("universal_newlines"))
        if list(command)[:1] == ["git"] and byte_mode and done.returncode == 0:
            touched.append(list(command)[1:])
            return subprocess.CompletedProcess(done.args, done.returncode, done.stdout,
                                               (done.stderr or b"") + _LOCALIZED_WARNING)
        return done

    monkeypatch.setattr(subprocess, "run", run)
    return touched


def test_the_branch_diagnosis_is_unchanged_by_a_successful_exits_undecodable_stderr(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
) -> None:
    main = repository(tmp_path / "main")
    stand_store(main)
    side = worktree_of(main, tmp_path / "side")
    plain = {site: diagnose_branch(site) for site in (main, side)}
    assert all(answer.inside_git and not answer.unavailable for answer in plain.values()), plain

    touched = _append_undecodable_stderr_to_successes(monkeypatch)
    caplog.set_level(logging.WARNING)
    wrapped = {site: diagnose_branch(site) for site in (main, side)}

    assert any(arguments[:1] == ["rev-parse"] for arguments in touched), touched
    assert wrapped == plain
    undetermined = [record for record in caplog.records
                    if record.name == branch_diagnosis.__name__ and "branch_git_undecodable" in record.getMessage()]
    assert undetermined == []
    successes = [record.getMessage() for record in caplog.records if "why=stderr_undecodable" in record.getMessage()]
    assert successes and all("63 61 66 e9 0a" in text for text in successes)
