"""worktree_of answers from real Git layouts.

The stage is real: ``git init`` and ``git worktree add`` make the layouts, because the part asks Git and a hand-made
marker would only measure the Git we imagined. Each branch of the answer is asserted, and the failure the part must
not fold (Git could not be asked) is made inside the test by a Git that cannot start.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from git_layouts import repository, worktree_of as add_worktree

from lnportableio import git_checkout
from lnportableio.git_checkout import CHECKOUT_FOUND, worktree_of


def _layout(tmp_path: Path) -> tuple[Path, Path, Path]:
    main = repository(tmp_path / "project")
    sibling = add_worktree(main, tmp_path / "project-0.4", branch="develop")
    nested = add_worktree(main, main / ".claude" / "worktrees" / "agent", branch="agent")
    return main.resolve(), sibling.resolve(), nested.resolve()


def test_each_worktree_answers_its_own_root_and_the_one_common_directory(tmp_path: Path) -> None:
    main, sibling, nested = _layout(tmp_path)
    answers = {place: worktree_of(place) for place in (main, sibling, nested)}
    for place, answer in answers.items():
        assert answer.kind == CHECKOUT_FOUND
        assert answer.root == place
    common = {answer.common_directory for answer in answers.values()}
    assert common == {(main / ".git").resolve()}


def test_a_subfolder_answers_the_worktree_it_is_in(tmp_path: Path) -> None:
    main, sibling, _nested = _layout(tmp_path)
    inside = sibling / "src" / "deep"
    inside.mkdir(parents=True)
    assert worktree_of(inside).root == sibling
    assert worktree_of(main / ".claude").root == main


def test_outside_git_is_outside_git(tmp_path: Path) -> None:
    plain = tmp_path / "plain"
    plain.mkdir()
    answer = worktree_of(plain)
    assert answer.outside_git()
    assert answer.root is None and answer.common_directory is None


def test_git_that_cannot_start_is_not_asked_and_never_outside_git(tmp_path: Path,
                                                                   monkeypatch: pytest.MonkeyPatch) -> None:
    main, _sibling, _nested = _layout(tmp_path)

    def refuse(*_arguments: object, **_options: object) -> None:
        raise FileNotFoundError("git")

    monkeypatch.setattr(git_checkout.subprocess, "run", refuse)
    answer = worktree_of(main)
    assert answer.unasked() and not answer.outside_git()
    assert answer.detail


def test_git_that_does_not_answer_in_time_is_not_asked(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    main, _sibling, _nested = _layout(tmp_path)

    def slow(*_arguments: object, **_options: object) -> None:
        raise subprocess.TimeoutExpired("git", git_checkout.GIT_TIMEOUT_SECONDS)

    monkeypatch.setattr(git_checkout.subprocess, "run", slow)
    assert worktree_of(main).unasked()
