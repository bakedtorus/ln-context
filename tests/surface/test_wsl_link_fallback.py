"""WSL 링크를 따라가지 못한 발견은 판독 불가로 멈추고, 링크인 구성원은 기록된 자리에서 읽힌다.

``follow_wsl_links`` 의 실제 걷기(``_FOLLOWS`` 참)가 기록을 읽지 못하거나 기록이 가리키는 자리가 없으면 경로를 그대로
돌려주고, 그 뒤 자격 판정의 ``read_entry`` 가 판독 불가로 멈춘다.

macOS 와 Linux 에서는 LX 링크를 만들 수 없으므로 ``os.lstat``·``os.stat`` 을 그 한 이름에서만 바꾸고 기록 읽기
``_read_record`` 를 대역으로 바꾼다.
"""

from __future__ import annotations

import logging
import os
import stat
from pathlib import Path
from types import SimpleNamespace

import pytest

from lncontextservice.hooks import hook_site
from lncontext.store import store_discovery, store_qualification, wsl_link_path
from lncontext.store.store_discovery import (
    ABSENT_STORE_UNREADABLE,
    STORE_DIRECTORY_NAME,
    discover_store,
)
from lncontext.store.wsl_link_path import IO_REPARSE_TAG_LX_SYMLINK, LinkNotFollowed

WSL_REASON = "a WSL symbolic link (reparse tag 0xa000001d), which Windows does not follow"
NTFS_FOLLOW_FAILURE = OSError(1920, "The file cannot be accessed by the system")


def _wsl_link_at(monkeypatch: pytest.MonkeyPatch, name: Path) -> Path:
    """*name* 을 Windows 가 본 WSL 링크로 만든다 — lstat 은 LX tag 의 보통 파일, 따라가면 WinError 1920."""
    name = name.resolve()
    real_lstat, real_stat = os.lstat, os.stat

    def lstat(path, *args, **kwargs):  # type: ignore[no-untyped-def]
        if Path(path) == name:
            return SimpleNamespace(st_mode=stat.S_IFREG | 0o666, st_reparse_tag=IO_REPARSE_TAG_LX_SYMLINK)
        return real_lstat(path, *args, **kwargs)

    def follow(path, *args, **kwargs):  # type: ignore[no-untyped-def]
        given = Path(path)
        if given == name or name in given.parents:
            raise OSError(NTFS_FOLLOW_FAILURE.errno, NTFS_FOLLOW_FAILURE.strerror, str(path))
        return real_stat(path, *args, **kwargs)

    monkeypatch.setattr(os, "lstat", lstat)
    monkeypatch.setattr(os, "stat", follow)
    return name


@pytest.mark.parametrize("record", ["unreadable", "dangling", "outside_mnt"])
def test_a_link_the_walk_cannot_follow_still_stops_discovery_as_unreadable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, record: str
) -> None:
    """``outside_mnt`` is the first narrowing the design takes as it stands: a link on a local volume that
    records an absolute path outside /mnt names no distribution, so it is not followed and discovery stops."""
    project = tmp_path / "project"
    project.mkdir()
    (project / STORE_DIRECTORY_NAME).write_text("", encoding="utf-8")
    link = _wsl_link_at(monkeypatch, project / STORE_DIRECTORY_NAME)
    monkeypatch.setattr(wsl_link_path, "_FOLLOWS", True)

    def read_record(path: str) -> str:
        if record == "unreadable":
            raise LinkNotFollowed(f"the reparse buffer of {path} could not be read — WinError 1: Incorrect function.")
        if record == "outside_mnt":
            return "/home/u/store/.ln_context"
        return "../store_that_is_gone/.ln_context"

    monkeypatch.setattr(wsl_link_path, "_read_record", read_record)

    with caplog.at_level(logging.INFO):
        resolution = discover_store(project)

    said = [r.getMessage() for r in caplog.records]
    assert resolution.absence_reason == ABSENT_STORE_UNREADABLE
    assert resolution.halted_at == str(link)
    assert resolution.detail == WSL_REASON
    expected = {"unreadable": "could not be read", "dangling": "does not exist",
                "outside_mnt": "does not say which one"}[record]
    assert any("WSL link not followed" in m and expected in m for m in said), said
    assert not any("WSL link followed:" in m for m in said), said


def _one_link(monkeypatch: pytest.MonkeyPatch, link: Path, target: Path) -> None:
    """*link* 이름(과 그 아래)을 *target* 으로 옮기는 대역 — 부르는 자리 모두가 같은 것을 쓴다."""
    def follow(path):  # type: ignore[no-untyped-def]
        text, prefix = str(path), str(link)
        if text == prefix or text.startswith(prefix + "/"):
            return type(path)(str(target) + text[len(prefix):])
        return path

    for module in (store_discovery, store_qualification, hook_site):
        monkeypatch.setattr(module, "follow_wsl_links", follow)


def test_a_linked_local_marker_is_judged_by_the_marker_it_records(tmp_path: Path) -> None:
    """local-store.json 은 저장소 구성원 가운데 하나다 — 그것이 WSL 링크면 형식 판정도 기록된 자리를 읽어야 한다."""
    from lncontext.store.store_qualification import (
        LOCAL_STORE_MARKER_NAME,
        QUALIFICATION_LOCAL,
        marker_document_text,
        qualify_store_directory,
    )

    store = tmp_path / "project" / STORE_DIRECTORY_NAME
    store.mkdir(parents=True)
    # Windows reads the bytes of the name WSL planted as an LX reparse file it cannot open; here a
    # placeholder that is not the marker stands for that name.
    (store / LOCAL_STORE_MARKER_NAME).write_text("not the marker", encoding="utf-8")
    shared = tmp_path / "shared"
    shared.mkdir()
    (shared / LOCAL_STORE_MARKER_NAME).write_text(marker_document_text(), encoding="utf-8")

    with pytest.MonkeyPatch.context() as patch:
        _one_link(patch, store.resolve() / LOCAL_STORE_MARKER_NAME, shared.resolve() / LOCAL_STORE_MARKER_NAME)
        qualification = qualify_store_directory(store.resolve())

    assert qualification.kind == QUALIFICATION_LOCAL, qualification
