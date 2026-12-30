"""선 자리에 디렉터리가 없을 때의 발견과 git 부품 — 설계.

발견은 git 에게 묻지 않고 그 자리를 사유로 답하며, git 부품은 띄우지 못한 실패에서 작업
디렉터리 부재를 git 부재(PATH)와 가른다.
"""

from __future__ import annotations

import logging
from pathlib import Path

import pytest

from lncontext.store import store_discovery
from lnportableio.git_checkout import main_checkout_of
from lncontext.store.store_discovery import ABSENT_START_MISSING, discover_store


def _never_ask_git(cwd: Path) -> None:
    raise AssertionError(f"git was asked at {cwd}, where there is no directory")


@pytest.mark.parametrize("shape", ["nothing", "file"])
def test_discovery_names_the_missing_start_and_never_asks_git(
    tmp_path: Path, shape: str, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
) -> None:
    start = tmp_path / "moved-project"
    if shape == "file":
        start.write_text("not a directory", encoding="utf-8")
    monkeypatch.setattr(store_discovery, "main_checkout_of", _never_ask_git)
    with caplog.at_level(logging.ERROR, logger=store_discovery.__name__):
        resolution = discover_store(start)
    assert not resolution.found()
    assert resolution.absence_reason == ABSENT_START_MISSING
    assert resolution.detail == ("nothing is there" if shape == "nothing" else "it is not a directory")
    assert resolution.repair_first()
    statement = resolution.statement()
    assert str(start) in statement and "no store is created there" in statement
    assert "git runnable" not in statement
    assert any("there is no directory at" in record.getMessage() for record in caplog.records)
    assert not start.with_name(".ln_context").exists()


@pytest.mark.parametrize("shape", ["nothing", "file"])
def test_git_is_not_blamed_for_a_working_directory_that_is_not_there(tmp_path: Path, shape: str) -> None:
    where = tmp_path / "gone"
    if shape == "file":
        where.write_text("not a directory", encoding="utf-8")
    answer = main_checkout_of(where)
    assert answer.unasked()
    assert f"the working directory {where} does not exist or is not a directory" in answer.detail
    assert "PATH" not in answer.detail


def test_a_git_missing_from_path_is_still_named_as_such(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    empty = tmp_path / "empty-bin"
    empty.mkdir()
    monkeypatch.setenv("PATH", str(empty))
    answer = main_checkout_of(tmp_path)
    assert answer.unasked()
    assert answer.detail == "git could not be run: it is not on this process's PATH"
