"""따라갈 수 없는 항목 — Windows 가 WSL 링크를 만나는 두 자리의 꼴을 대역으로 세운다.

WSL 이 만든 링크는 Windows 에서 LX reparse(``0xA000001D``)를 단 보통 파일로 보이고,
따라가면 NTFS 자리에서는 WinError 1920(pathlib 이 삼키지 않음), ``\\\\wsl.localhost``
자리에서는 ENOENT(pathlib 이 삼켜 «없음»)가 난다. 이 Mac 에서는 그런 링크를
만들 수 없으므로 ``os.lstat``·``os.stat`` 을 그 한 이름에서만 바꿔 같은 답을 내게 한다
— pathlib 도 같은 ``os`` 를 부르므로, 제품이 ``exists``·``is_dir`` 을 먼저 부르면
NTFS 꼴에서 그대로 터진다.
"""

from __future__ import annotations

import errno
import logging
import os
import stat
from pathlib import Path
from types import SimpleNamespace

import pytest

from environment_plugin import skip_unless

from lncontextservice.hooks.hook_site import site_from_payload_cwd
from lncontext.store.store_discovery import (
    ABSENT_START_UNREADABLE,
    ABSENT_STORE_UNREADABLE,
    STORE_DIRECTORY_NAME,
    STORE_FILE_NAME,
    discover_store,
)
from lncontext.store.store_qualification import (
    QUALIFICATION_UNREADABLE,
    qualify_store_directory,
)
from lncontext.store.unfollowable_entry import (
    ENTRY_ABSENT,
    ENTRY_FOLLOWABLE,
    ENTRY_UNFOLLOWABLE,
    IO_REPARSE_TAG_LX_SYMLINK,
    read_entry,
)

WSL_REASON = "a WSL symbolic link (reparse tag 0xa000001d), which Windows does not follow"

# 따라갈 때의 두 실패 — NTFS 자리(/mnt/c)와 \\wsl.localhost 자리.
NTFS_FOLLOW_FAILURE = OSError(1920, "The file cannot be accessed by the system")
WSL_SHARE_FOLLOW_FAILURE = FileNotFoundError(
    errno.ENOENT, "The system cannot find the path specified"
)
FOLLOW_FAILURES = pytest.mark.parametrize(
    "failure", [NTFS_FOLLOW_FAILURE, WSL_SHARE_FOLLOW_FAILURE], ids=["ntfs", "wsl-share"]
)


def _wsl_link_at(monkeypatch: pytest.MonkeyPatch, name: Path, failure: OSError) -> None:
    """*name* 을 Windows 가 본 WSL 링크로 만든다 — lstat 은 LX tag 의 보통 파일, 따라가면 *failure*."""
    name = name.resolve()
    real_lstat, real_stat = os.lstat, os.stat

    def lstat(path, *args, **kwargs):  # type: ignore[no-untyped-def]
        if Path(path) == name:
            return SimpleNamespace(
                st_mode=stat.S_IFREG | 0o666, st_reparse_tag=IO_REPARSE_TAG_LX_SYMLINK
            )
        return real_lstat(path, *args, **kwargs)

    def follow(path, *args, **kwargs):  # type: ignore[no-untyped-def]
        given = Path(path)
        if given == name or name in given.parents:
            raise type(failure)(failure.errno, failure.strerror, str(path))
        return real_stat(path, *args, **kwargs)

    monkeypatch.setattr(os, "lstat", lstat)
    monkeypatch.setattr(os, "stat", follow)


# ------------------------------------------------------------------ 읽기


def test_a_missing_name_is_absent_and_a_real_directory_is_followable(tmp_path: Path) -> None:
    assert read_entry(tmp_path / "nowhere").kind == ENTRY_ABSENT
    assert read_entry(tmp_path / "nowhere" / "below").kind == ENTRY_ABSENT
    assert read_entry(tmp_path).kind == ENTRY_FOLLOWABLE


@FOLLOW_FAILURES
def test_a_wsl_link_is_unfollowable_and_named_as_such(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failure: OSError
) -> None:
    link = tmp_path / "link"
    link.write_text("", encoding="utf-8")
    _wsl_link_at(monkeypatch, link, failure)

    reading = read_entry(link)

    assert reading.kind == ENTRY_UNFOLLOWABLE
    assert reading.reason == WSL_REASON


def test_another_follow_failure_carries_its_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    entry = tmp_path / "entry"
    entry.write_text("", encoding="utf-8")
    # Resolved before the stand-in goes in: Windows' realpath calls os.stat itself.
    entry = entry.resolve()
    real_stat = os.stat
    monkeypatch.setattr(
        os,
        "stat",
        lambda path, *a, **k: (_ for _ in ()).throw(PermissionError(errno.EACCES, "denied"))
        if Path(path) == entry
        else real_stat(path, *a, **k),
    )

    reading = read_entry(entry)

    assert reading.kind == ENTRY_UNFOLLOWABLE
    assert reading.reason.startswith("an entry that cannot be followed — ")
    assert "denied" in reading.reason


def test_an_unreadable_name_is_unfollowable_with_its_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    entry = tmp_path / "entry"
    real_lstat = os.lstat
    monkeypatch.setattr(
        os,
        "lstat",
        lambda path, *a, **k: (_ for _ in ()).throw(PermissionError(errno.EACCES, "denied"))
        if Path(path) == entry
        else real_lstat(path, *a, **k),
    )

    reading = read_entry(entry)

    assert reading.kind == ENTRY_UNFOLLOWABLE
    assert reading.reason.startswith("the entry could not be read — ")


def test_a_real_dangling_symlink_keeps_its_wording(tmp_path: Path) -> None:
    link = tmp_path / "link"
    skip_unless("symlink_privilege", reason="plants a symbolic link")
    link.symlink_to(tmp_path / "nowhere")

    reading = read_entry(link)

    assert reading.kind == ENTRY_UNFOLLOWABLE
    assert reading.reason == "a symbolic link whose target is gone"


# ------------------------------------------------------------- 쓰는 자리


@FOLLOW_FAILURES
def test_a_store_directory_that_is_a_wsl_link_is_unreadable_not_absent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failure: OSError
) -> None:
    store = tmp_path / STORE_DIRECTORY_NAME
    store.write_text("", encoding="utf-8")
    _wsl_link_at(monkeypatch, store, failure)

    qualification = qualify_store_directory(store.resolve())

    assert qualification.kind == QUALIFICATION_UNREADABLE
    assert qualification.detail == WSL_REASON


@FOLLOW_FAILURES
def test_discovery_stops_at_a_store_directory_that_is_a_wsl_link(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    failure: OSError,
) -> None:
    project = tmp_path / "project"
    project.mkdir()
    (project / STORE_DIRECTORY_NAME).write_text("", encoding="utf-8")
    _wsl_link_at(monkeypatch, project / STORE_DIRECTORY_NAME, failure)

    with caplog.at_level(logging.ERROR, logger="lncontext.store.store_discovery"):
        resolution = discover_store(project)

    assert resolution.absence_reason == ABSENT_STORE_UNREADABLE
    assert resolution.halted_at == str((project / STORE_DIRECTORY_NAME).resolve())
    assert resolution.repair_first()
    assert any(WSL_REASON in record.getMessage() for record in caplog.records)


@FOLLOW_FAILURES
def test_discovery_stops_where_it_stands_in_a_wsl_link_and_does_not_blame_git(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    failure: OSError,
) -> None:
    project = tmp_path / "project_dir_link"
    project.write_text("", encoding="utf-8")
    _wsl_link_at(monkeypatch, project, failure)

    with caplog.at_level(logging.ERROR, logger="lncontext.store.store_discovery"):
        resolution = discover_store(project)

    assert resolution.absence_reason == ABSENT_START_UNREADABLE
    assert resolution.halted_at == str(project.resolve())
    assert resolution.detail == WSL_REASON
    assert resolution.main_checkout is None
    assert resolution.repair_first()
    assert "cannot be entered" in resolution.statement()
    assert any("cannot be entered" in record.getMessage() for record in caplog.records)


@FOLLOW_FAILURES
def test_the_hook_site_does_not_stand_in_a_wsl_link_and_says_why(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    failure: OSError,
) -> None:
    project = tmp_path / "project_dir_link"
    project.write_text("", encoding="utf-8")
    _wsl_link_at(monkeypatch, project, failure)

    with caplog.at_level(logging.ERROR, logger="lncontextservice.hooks.hook_site"):
        site = site_from_payload_cwd(str(project.resolve()), "S", namespace="claude")

    assert site is None
    assert any(
        "cannot be entered" in record.getMessage() and WSL_REASON in record.getMessage()
        for record in caplog.records
    )


def test_a_plain_project_still_finds_its_store(tmp_path: Path) -> None:
    store = tmp_path / STORE_DIRECTORY_NAME
    store.mkdir()
    (store / STORE_FILE_NAME).touch()

    resolution = discover_store(tmp_path)

    assert resolution.found()
    assert resolution.directory == str(store.resolve())


# ------------------------------------------------------------------ 구성원

MEMBER_NAMES = pytest.mark.parametrize("member", ["store.sqlite3", "domain.json"])


@MEMBER_NAMES
@FOLLOW_FAILURES
def test_a_store_member_that_is_a_wsl_link_makes_the_directory_unreadable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failure: OSError, member: str
) -> None:
    store = tmp_path / STORE_DIRECTORY_NAME
    store.mkdir()
    (store / STORE_FILE_NAME).touch()
    (store / member).write_text("", encoding="utf-8")
    _wsl_link_at(monkeypatch, store / member, failure)

    qualification = qualify_store_directory(store.resolve())

    assert qualification.kind == QUALIFICATION_UNREADABLE
    assert qualification.detail == f"{member} — {WSL_REASON}"


@MEMBER_NAMES
@FOLLOW_FAILURES
def test_discovery_and_the_hook_site_stop_at_a_member_link_without_a_raw_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    failure: OSError,
    member: str,
) -> None:
    project = tmp_path / "project_member_links"
    store = project / STORE_DIRECTORY_NAME
    store.mkdir(parents=True)
    (store / STORE_FILE_NAME).touch()
    (store / member).write_text("", encoding="utf-8")
    _wsl_link_at(monkeypatch, store / member, failure)

    with caplog.at_level(logging.ERROR):
        resolution = discover_store(project)
        site = site_from_payload_cwd(str(project.resolve()), "S", namespace="claude")

    assert resolution.absence_reason == ABSENT_STORE_UNREADABLE
    assert resolution.halted_at == str(store.resolve())
    assert member in resolution.statement() and WSL_REASON in resolution.statement()
    assert site is None
    assert any(member in record.getMessage() and WSL_REASON in record.getMessage() for record in caplog.records)


def test_a_followable_member_link_is_still_a_local_store(tmp_path: Path) -> None:
    skip_unless("symlink_privilege", reason="a live symbolic link member")
    elsewhere = tmp_path / "elsewhere.sqlite3"
    elsewhere.touch()
    store = tmp_path / STORE_DIRECTORY_NAME
    store.mkdir()
    (store / STORE_FILE_NAME).symlink_to(elsewhere)

    resolution = discover_store(tmp_path)

    assert resolution.found()
    assert resolution.directory == str(store.resolve())
