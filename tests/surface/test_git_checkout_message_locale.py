"""Git's message locale is pinned to C each time git_checkout starts Git.

«Outside Git» is read from the English «not a git repository» text of a failing exit's stderr. A Git with a
translation catalog would answer the same situation in the user's locale, and the lookup would then read it as
«could not ask Git». So ``_run`` hands Git a copy of the process environment taken at that moment, with
``LC_ALL=C`` set and ``LANGUAGE`` removed.

Three pins:

* a fake git that answers in Korean unless ``LC_ALL`` is ``C`` and ``LANGUAGE`` is absent: an outside-Git directory
  answers ``outside_git`` and discovery gives its outside-Git reason (without the pin it falls to ``unasked``);
* the copy itself: the two keys are pinned, every other key is passed on, a value the process changed before the
  call (``PATH``) reaches Git, and the process environment is left as it was;
* real Git on a repository whose path is not ASCII answers the same checkout judgement with Korean locale variables
  in the parent environment as with none.
"""
from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Any, Dict, List

import pytest
from git_layouts import repository, stand_store, worktree_of

from lnportableio import git_checkout
from lnportableio.git_checkout import main_checkout_of
from lncontext.store.store_discovery import ABSENT_OUTSIDE_GIT, discover_store

posix_only = pytest.mark.environment("posix", reason="the fake git is a POSIX shell script")

_KOREAN_OUTSIDE = "치명적: git 저장소가 아닙니다 (또는 상위 디렉터리 중 하나): .git"
_ENGLISH_OUTSIDE = "fatal: not a git repository (or any of the parent directories): .git"

# A git that speaks Korean unless the caller pinned the message locale — what a Git with a Korean catalog does.
_FAKE_GIT = f"""#!/bin/sh
if [ "${{LC_ALL-}}" = "C" ] && [ -z "${{LANGUAGE+set}}" ]; then
  echo "{_ENGLISH_OUTSIDE}" >&2
else
  echo "{_KOREAN_OUTSIDE}" >&2
fi
exit 128
"""

_LOCALE_KEYS = ("LANG", "LC_ALL", "LC_MESSAGES", "LC_CTYPE", "LANGUAGE")


def _korean_parent_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LANG", "ko_KR.UTF-8")
    monkeypatch.setenv("LC_ALL", "ko_KR.UTF-8")
    monkeypatch.setenv("LANGUAGE", "ko")


def _put_fake_git_first(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    bin_directory = tmp_path / "fake-bin"
    bin_directory.mkdir()
    fake = bin_directory / "git"
    fake.write_text(_FAKE_GIT, encoding="utf-8")
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", str(bin_directory) + os.pathsep + os.environ.get("PATH", ""))
    return fake


@posix_only
def test_a_translating_git_outside_a_repository_answers_outside_git(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    _korean_parent_environment(monkeypatch)
    _put_fake_git_first(monkeypatch, tmp_path)
    outside = tmp_path / "outside"
    outside.mkdir()

    # The stage is real: started with the parent's environment, this git answers in Korean.
    unpinned = subprocess.run(("git", "rev-parse"), cwd=str(outside), capture_output=True, check=False)
    assert unpinned.stderr.decode("utf-8").strip() == _KOREAN_OUTSIDE

    checkout = main_checkout_of(outside)
    assert checkout.outside_git(), checkout
    assert discover_store(outside).absence_reason == ABSENT_OUTSIDE_GIT


def test_git_gets_a_copy_with_the_message_locale_pinned_taken_at_the_call(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    _korean_parent_environment(monkeypatch)
    monkeypatch.setenv("LN_I5563_KEPT", "kept")
    seen: List[Dict[str, str]] = []
    real_run = subprocess.run

    def run(command: Any, *args: Any, **kwargs: Any) -> Any:
        seen.append(dict(kwargs["env"]))
        return real_run(command, *args, **kwargs)

    monkeypatch.setattr(git_checkout.subprocess, "run", run)
    # Changed after import and before the call: the copy is taken when Git starts, so Git sees it.
    changed_path = str(tmp_path / "late-bin") + os.pathsep + os.environ.get("PATH", "")
    monkeypatch.setenv("PATH", changed_path)

    main_checkout_of(tmp_path)

    assert seen
    for environment in seen:
        assert environment["LC_ALL"] == "C"
        assert "LANGUAGE" not in environment
        assert environment["LANG"] == "ko_KR.UTF-8"
        assert environment["LN_I5563_KEPT"] == "kept"
        assert environment["PATH"] == changed_path
    # The process environment itself is not touched.
    assert os.environ["LC_ALL"] == "ko_KR.UTF-8"
    assert os.environ["LANGUAGE"] == "ko"


def _judgements(sites: List[Path]) -> List[Any]:
    answers = []
    for site in sites:
        resolution = discover_store(site)
        answers.append((
            main_checkout_of(site),
            resolution.origin,
            resolution.directory,
            resolution.main_checkout,
            resolution.absence_reason,
        ))
    return answers


def test_real_git_judges_a_non_ascii_repository_alike_under_a_korean_locale(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    main = repository(tmp_path / "저장소 본체 ü")
    stand_store(main)
    side = worktree_of(main, tmp_path / "곁 작업 é")
    inner = main / "하위 폴더"
    inner.mkdir()
    outside = tmp_path / "깃 밖"
    outside.mkdir()
    sites = [main, inner, side, outside]

    for key in _LOCALE_KEYS:
        monkeypatch.delenv(key, raising=False)
    without_locale = _judgements(sites)
    _korean_parent_environment(monkeypatch)
    with_korean_locale = _judgements(sites)

    assert with_korean_locale == without_locale
    assert without_locale[0][0].main_checkout == main.resolve()
    assert without_locale[2][0].main_checkout == main.resolve()
    assert without_locale[3][0].outside_git()
    assert without_locale[3][4] == ABSENT_OUTSIDE_GIT
