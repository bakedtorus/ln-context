"""Review pins for the design at the callers, on layouts real git built.

The design splits Git's streams by use: stdout decides the answer and stays
strict at any exit, a failing exit's stderr is the reason reported and stays
strict, and a success exit's stderr is not used, so its decode failure leaves
one warning and the answer stands. The implementer pinned that at
``main_checkout_of`` with a fake git. These pins stand on a real repository and
a real linked worktree and wrap only the byte-mode git calls the checkout lookup
makes: each success exit gets a stderr that is not UTF-8 appended (what a
localized Git writing a warning in another code page would add), and the
callers -- store discovery, the installer's worktree choice and the branch
diagnosis -- must answer exactly as they do without it.

A failing exit whose stderr is not UTF-8 stays «could not ask Git»: its detail
and its error carry the bytes in hex only, never the decoded or replaced text.
"""
from __future__ import annotations

import logging
import subprocess
from pathlib import Path
from typing import Any, List

import pytest
from git_layouts import repository, stand_store, worktree_of

from lncontextservice.installer.branch_diagnosis import diagnose_branch
from lncontextservice.installer.worktree_choice import examine
from lnportableio import git_checkout
from lnportableio.git_checkout import main_checkout_of
from lncontext.store.store_discovery import (
    ABSENT_GIT_UNASKED,
    ORIGIN_MAIN_CHECKOUT,
    discover_store,
)

# «warning: café» with é in cp1252 -- not UTF-8 at offset 12 of 14.
_LOCALIZED_WARNING = b"warning: caf\xe9\n"


def _append_undecodable_stderr(
    monkeypatch: pytest.MonkeyPatch, *, on_failure: bool = False,
) -> List[int]:
    """Wrap byte-mode git calls; append the warning to each success exit's stderr
    (and to each failing exit's stderr when *on_failure*). Returns the exit codes
    of the git calls that got it."""
    real_run = subprocess.run
    touched: List[int] = []

    def run(command: Any, *args: Any, **kwargs: Any) -> Any:
        done = real_run(command, *args, **kwargs)
        byte_mode = not (
            kwargs.get("text") or kwargs.get("encoding") or kwargs.get("universal_newlines")
        )
        if list(command)[:1] == ["git"] and byte_mode and (done.returncode == 0 or on_failure):
            touched.append(done.returncode)
            return subprocess.CompletedProcess(
                done.args, done.returncode, done.stdout, done.stderr + _LOCALIZED_WARNING,
            )
        return done

    monkeypatch.setattr(git_checkout.subprocess, "run", run)
    return touched


def _layout(tmp_path: Path) -> tuple[Path, Path]:
    main = repository(tmp_path / "main")
    stand_store(main)
    side = worktree_of(main, tmp_path / "side")
    return main, side


def _answers(site: Path) -> tuple[Any, ...]:
    resolution = discover_store(site)
    situation = examine(site)
    return (
        main_checkout_of(site),
        resolution.origin,
        resolution.directory,
        resolution.main_checkout,
        resolution.absence_reason,
        situation.main_checkout,
        situation.main_store,
        situation.git_unasked,
        diagnose_branch(site).inside_git,
    )


def test_callers_answer_the_same_when_success_exits_carry_undecodable_stderr(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
) -> None:
    main, side = _layout(tmp_path)
    plain = {site: _answers(site) for site in (main, side)}

    touched = _append_undecodable_stderr(monkeypatch)
    caplog.set_level(logging.WARNING, logger=git_checkout.__name__)
    wrapped = {site: _answers(site) for site in (main, side)}

    assert touched and set(touched) == {0}
    assert wrapped == plain
    resolution = discover_store(side)
    assert resolution.origin == ORIGIN_MAIN_CHECKOUT
    assert resolution.main_checkout == str(main.resolve())
    assert examine(side).main_store is not None
    ours = [record for record in caplog.records if record.name == git_checkout.__name__]
    assert [record for record in ours if record.levelno >= logging.ERROR] == []
    warnings = [record.getMessage() for record in ours if record.levelno == logging.WARNING]
    assert warnings and all("wrote stderr that is not UTF-8" in text for text in warnings)
    assert all("77 61 72 6e 69 6e 67 3a 20 63 61 66 e9 0a" in text for text in warnings)
    assert not any("�" in text or "caf" in text for text in warnings)


def test_a_failing_exit_with_undecodable_stderr_is_unasked_in_hex_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.resolve()))
    assert main_checkout_of(outside).outside_git()

    touched = _append_undecodable_stderr(monkeypatch, on_failure=True)
    caplog.set_level(logging.WARNING, logger=git_checkout.__name__)
    result = main_checkout_of(outside)
    resolution = discover_store(outside)

    assert touched and all(code != 0 for code in touched)
    assert result.unasked()
    assert resolution.absence_reason == ABSENT_GIT_UNASKED
    ours = [record for record in caplog.records if record.name == git_checkout.__name__]
    errors = [record.getMessage() for record in ours if record.levelno >= logging.ERROR]
    assert errors and all("wrote stderr that is not UTF-8" in text for text in errors)
    for text in (result.detail, resolution.detail, *errors):
        assert "�" not in text
        assert "not a git repository" not in text
        assert "caf" not in text
