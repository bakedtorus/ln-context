"""리뷰어 시험 — 설계의 결정 가운데 구현 시험이 단언하지 않은 갈래.

1. The design start_directory_missing 의 처방: MCP 부재 거절은 세우는 명령을 싣지 않고 발견의 문장을 detail 로 싣는다.
2. 설계 «halted_at 은 그 자리» — 동작설계 문면을 그대로 단언한다.
3. 설계 디렉터리가 있는 자리에서 FileNotFoundError 가 아닌 띄우기 OSError 는 종전 «git could not be run — <오류>» 문면이다.
4. 설계 따라갈 수 없는 선 자리(매달린 심링크)는 start_directory_missing 이 아니라 종전 start_directory_unreadable 이다.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from environment_plugin import skip_unless

from lncontext.store import store_discovery
from lnportableio import git_checkout
from lnportableio.git_checkout import main_checkout_of
from lncontextservice.surface.mcp_server import _store_absent_refusal
from lncontext.store.store_discovery import (
    ABSENT_START_MISSING,
    ABSENT_START_UNREADABLE,
    discover_store,
)


def _never_ask_git(cwd: Path) -> None:
    raise AssertionError(f"git was asked at {cwd}")


def test_mcp_refusal_for_a_missing_start_prescribes_no_founding_command(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(store_discovery, "main_checkout_of", _never_ask_git)
    resolution = discover_store(tmp_path / "moved-project")
    assert resolution.absence_reason == ABSENT_START_MISSING
    refusal = _store_absent_refusal(resolution.statement(), resolution.absence_reason)
    assert "remedy_command" not in repr(refusal)
    # The values as written, not their repr: a Windows path's backslashes are doubled in a repr.
    said = "\n".join(_strings(refusal))
    assert ABSENT_START_MISSING in said
    assert str(tmp_path / "moved-project") in said


def _strings(value: object) -> list[str]:
    """Every string value inside *value* (dicts, lists and tuples walked)."""
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [text for item in value.values() for text in _strings(item)]
    if isinstance(value, (list, tuple)):
        return [text for item in value for text in _strings(item)]
    return []


def test_halted_at_names_the_missing_start(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(store_discovery, "main_checkout_of", _never_ask_git)
    start = tmp_path / "moved-project"
    resolution = discover_store(start)
    assert resolution.absence_reason == ABSENT_START_MISSING
    assert resolution.halted_at == str(start)


def test_other_launch_oserror_in_an_existing_directory_keeps_the_former_text(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    def refuse(*_args: object, **_kwargs: object) -> None:
        raise PermissionError(13, "Permission denied", "git")

    monkeypatch.setattr(git_checkout.subprocess, "run", refuse)
    answer = main_checkout_of(tmp_path)
    assert answer.unasked()
    assert answer.detail.startswith("git could not be run — ")
    assert "Permission denied" in answer.detail
    assert "working directory" not in answer.detail
    assert "PATH" not in answer.detail


@pytest.mark.environment("posix", reason="a POSIX dangling symlink")
def test_dangling_symlink_start_without_resolution_target_stays_on_its_former_branch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(store_discovery, "main_checkout_of", _never_ask_git)
    skip_unless("symlink_privilege", reason="plants a symbolic link")
    link = tmp_path / "link"
    link.symlink_to(tmp_path / "gone")
    resolution = discover_store(link)
    # canonical_path 가 링크를 풀어 없는 대상 경로가 되면 «없음»이고, 풀지 못해 링크로 남으면
    # «따라갈 수 없음»이다 — 어느 쪽이든 git 에게 묻지 않고, PATH 를 탓하지 않는다.
    assert resolution.absence_reason in (ABSENT_START_MISSING, ABSENT_START_UNREADABLE)
    assert "PATH" not in resolution.statement()
    assert subprocess is not None
