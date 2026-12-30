"""WSL 링크 따라가기 — Windows 가 기록을 읽어 옮기는 갈래를 대역으로 세운다.

이 Mac 에서는 LX 링크를 만들 수 없으므로 이름 걷기의 두 문(``_reparse_tag``·``_read_record``)을 대역 파일
시스템으로 바꾸고 Windows 이름(``PureWindowsPath``)으로 걷는다. 부르는 자리(발견·자격 판정·훅 자리)는 실제 디렉터리 위에서 ``follow_wsl_links`` 를 «링크 하나를 옮기는 대역»으로 바꿔, 그 자리들이
옮긴 경로를 쓰는지를 본다. 실제 링크의 측정은 설계 진다.
"""

from __future__ import annotations

import logging
import struct
from pathlib import Path, PurePath, PureWindowsPath
from types import SimpleNamespace
from typing import Dict, Optional

import pytest

from environment_plugin import skip_unless
from lncontextservice.hooks import hook_site
from lncontext.store import store_discovery, store_qualification, wsl_link_path
from lncontext.store.store_discovery import STORE_DIRECTORY_NAME, STORE_FILE_NAME, discover_store
from lncontext.store.wsl_link_path import (
    IO_REPARSE_TAG_LX_SYMLINK,
    MAX_FOLLOWED_LINKS,
    LinkNotFollowed,
    follow_wsl_links,
    parse_lx_symlink_buffer,
    windows_path_of,
    wsl_share_of,
)

LX = IO_REPARSE_TAG_LX_SYMLINK


class FakeVolume:
    """Windows 이름 → reparse tag(0 은 보통 항목), 링크 이름 → 기록된 대상."""

    def __init__(self, entries: Dict[str, int], records: Dict[str, str]) -> None:
        self.entries = entries
        self.records = records
        self.read: list[str] = []

    def tag(self, path: str) -> Optional[int]:
        return self.entries.get(path)

    def record(self, link: str) -> str:
        self.read.append(link)
        if link not in self.records:
            raise LinkNotFollowed(f"the reparse buffer of {link} could not be read — WinError 1: Incorrect function.")
        return self.records[link]


@pytest.fixture
def volume(monkeypatch: pytest.MonkeyPatch):
    def install(entries: Dict[str, int], records: Dict[str, str]) -> FakeVolume:
        fake = FakeVolume(entries, records)
        monkeypatch.setattr(wsl_link_path, "_FOLLOWS", True)
        monkeypatch.setattr(wsl_link_path, "_reparse_tag", fake.tag)
        monkeypatch.setattr(wsl_link_path, "_read_record", fake.record)
        return fake
    return install


def _dirs(*names: str) -> Dict[str, int]:
    return {name: 0 for name in names}


# ------------------------------------------------------------------ 걷기


def test_a_link_in_the_middle_of_the_path_is_followed_and_the_rest_kept(volume, caplog):
    volume({**_dirs("C:\\w", "C:\\w\\real", "C:\\w\\real\\proj", "C:\\w\\real\\proj\\.ln_context"),
            "C:\\w\\link": LX}, {"C:\\w\\link": "real"})
    with caplog.at_level(logging.INFO, logger=wsl_link_path.__name__):
        got = follow_wsl_links(PureWindowsPath("C:\\w\\link\\proj\\.ln_context"))
    assert got == PureWindowsPath("C:\\w\\real\\proj\\.ln_context")
    assert any("WSL link followed: C:\\w\\link -> C:\\w\\real" in r.getMessage() for r in caplog.records)


def test_an_absolute_mnt_target_moves_to_its_drive(volume):
    volume({**_dirs("C:\\x", "D:\\data"), "C:\\x\\l": LX}, {"C:\\x\\l": "/mnt/d/data"})
    assert follow_wsl_links(PureWindowsPath("C:\\x\\l")) == PureWindowsPath("D:\\data")


def test_an_absolute_target_under_a_wsl_share_stays_in_that_distribution(volume):
    share = "\\\\wsl.localhost\\Ubuntu"
    volume({**_dirs(f"{share}\\root", f"{share}\\home\\u\\p", f"{share}\\home\\u\\p\\.ln_context"),
            f"{share}\\root\\l": LX}, {f"{share}\\root\\l": "/home/u/p"})
    got = follow_wsl_links(PureWindowsPath(f"{share}\\root\\l\\.ln_context"))
    assert got == PureWindowsPath(f"{share}\\home\\u\\p\\.ln_context")


def test_a_chain_of_links_is_followed_to_its_end(volume):
    volume({**_dirs("C:\\a", "C:\\a\\real"), "C:\\a\\one": LX, "C:\\a\\two": LX},
           {"C:\\a\\one": "two", "C:\\a\\two": "real"})
    assert follow_wsl_links(PureWindowsPath("C:\\a\\one")) == PureWindowsPath("C:\\a\\real")


def test_a_path_without_links_and_a_missing_tail_come_back_unchanged(volume):
    fake = volume(_dirs("C:\\a"), {})
    path = PureWindowsPath("C:\\a\\not-yet\\store.sqlite3")
    assert follow_wsl_links(path) is path
    assert fake.read == []


@pytest.mark.parametrize("case", ["unreadable", "no_distribution", "dangling", "cycle"])
def test_a_link_that_cannot_be_followed_leaves_the_path_and_says_why(volume, caplog, case):
    """``no_distribution`` is the first narrowing the design takes as it stands (an NTFS link recording an
    absolute path outside /mnt); test_wsl_link_fallback shows discovery then stops."""
    entries = {**_dirs("C:\\x"), "C:\\x\\l": LX, "C:\\x\\m": LX}
    records = {"no_distribution": {"C:\\x\\l": "/root/p"},
               "dangling": {"C:\\x\\l": "missing"},
               "cycle": {"C:\\x\\l": "m", "C:\\x\\m": "l"},
               "unreadable": {}}[case]
    volume(entries, records)
    path = PureWindowsPath("C:\\x\\l\\.ln_context")
    with caplog.at_level(logging.ERROR, logger=wsl_link_path.__name__):
        assert follow_wsl_links(path) is path
    said = " ".join(r.getMessage() for r in caplog.records if r.levelno == logging.ERROR)
    expected = {"unreadable": "could not be read", "no_distribution": "does not say which one",
                "dangling": "does not exist", "cycle": f"more than {MAX_FOLLOWED_LINKS} links"}[case]
    assert "WSL link not followed" in said and expected in said, said


def test_a_share_link_to_a_non_mnt_drive_root_moves_inside_the_share(volume):
    """The second narrowing the design takes as it stands: a distribution whose drives are not under /mnt
    records «/c/…», which is not moved to C:; under the share it stays in the distribution's file system."""
    share = "\\\\wsl.localhost\\Ubuntu"
    volume({**_dirs(f"{share}\\root", f"{share}\\c\\Users\\p\\store"), f"{share}\\root\\l": LX},
           {f"{share}\\root\\l": "/c/Users/p/store"})
    got = follow_wsl_links(PureWindowsPath(f"{share}\\root\\l"))
    assert got == PureWindowsPath(f"{share}\\c\\Users\\p\\store")


def test_a_local_store_a_share_link_moved_into_the_distribution_is_refused(tmp_path, monkeypatch):
    """the design, second narrowing, to its end: the store the link was moved to stands on WSL's file system, so
    discovery refuses it."""
    moved = _store(tmp_path / "share" / "c" / "Users" / "p" / STORE_DIRECTORY_NAME).resolve()
    project = tmp_path / "project"
    project.mkdir()
    _one_link(monkeypatch, project.resolve() / STORE_DIRECTORY_NAME, moved)
    monkeypatch.setattr(store_discovery, "wsl_share_of",
                        lambda path: ("Ubuntu", "/c/Users/p/.ln_context") if path == str(moved) else None)
    resolution = discover_store(project)
    assert not resolution.found()
    assert resolution.absence_reason == store_discovery.ABSENT_ON_WSL_FILE_SYSTEM


def test_off_windows_nothing_is_read(monkeypatch):
    monkeypatch.setattr(wsl_link_path, "_FOLLOWS", False)
    monkeypatch.setattr(wsl_link_path, "_reparse_tag", lambda path: pytest.fail("read off Windows"))
    path = PurePath("/somewhere/link/.ln_context")
    assert follow_wsl_links(path) is path


# ------------------------------------------------------------------ 기록과 이름


def _lx_buffer(target: bytes, version: int = 2, tag: int = LX) -> bytes:
    return struct.pack("<IHHI", tag, 4 + len(target), 0, version) + target + b"\0" * 8


def test_the_lx_buffer_gives_its_utf8_target_and_refuses_anything_else():
    assert parse_lx_symlink_buffer(_lx_buffer("../한글/.ln_context".encode("utf-8"))) == "../한글/.ln_context"
    for bad, why in ((_lx_buffer(b"x", tag=0xA000000C), "not an LX symlink"),
                     (_lx_buffer(b"x", version=1), "version 1"),
                     (_lx_buffer(b"\xff"), "not UTF-8"),
                     (b"\0" * 4, "shorter")):
        with pytest.raises(LinkNotFollowed, match=why):
            parse_lx_symlink_buffer(bad)


def test_names_move_between_linux_and_windows():
    assert windows_path_of("../store/.ln_context", "C:\\u\\p\\.ln_context", None) == "C:\\u\\store\\.ln_context"
    assert windows_path_of("/mnt/c", "C:\\x\\l", None) == "C:\\"
    assert windows_path_of("/opt/x", "C:\\x\\l", "Debian") == "\\\\wsl.localhost\\Debian\\opt\\x"
    with pytest.raises(LinkNotFollowed):
        windows_path_of("/opt/x", "C:\\x\\l", None)
    # 절대 대상은 링크가 놓인 공유의 접두를 그대로 쓴다 — 한 저장소가 두 문자열이 되지 않게.
    assert windows_path_of("/home/u/p", "\\\\wsl$\\Ubuntu\\root\\l", "Ubuntu") == "\\\\wsl$\\Ubuntu\\home\\u\\p"
    assert windows_path_of("/home/u/p", "\\\\wsl.localhost\\Ubuntu\\root\\l", "Ubuntu") == (
        "\\\\wsl.localhost\\Ubuntu\\home\\u\\p")
    assert wsl_share_of("\\\\wsl.localhost\\Ubuntu\\root\\l") == ("Ubuntu", "/root/l")
    assert wsl_share_of("\\\\WSL$\\Ubuntu") == ("Ubuntu", "/")
    assert wsl_share_of("C:\\x") is None and wsl_share_of("\\\\Mac\\Home\\x") is None


def test_a_record_under_a_wsl_share_is_asked_of_the_distribution_and_a_local_one_of_the_volume(monkeypatch):
    asked: list = []

    def run(argv, **kwargs):
        asked.append(argv)
        if argv[-1] == "/root/broken":
            return SimpleNamespace(returncode=1, stdout=b"", stderr=b"readlink: No such file")
        return SimpleNamespace(returncode=0, stdout=b"../store", stderr=b"")

    monkeypatch.setattr(wsl_link_path, "subprocess", SimpleNamespace(
        run=run, DEVNULL=-3, SubprocessError=RuntimeError, CREATE_NO_WINDOW=0x08000000))
    assert wsl_link_path._read_record("\\\\wsl.localhost\\Ubuntu\\root\\l") == "../store"
    assert asked[-1] == ["wsl.exe", "-d", "Ubuntu", "--", "readlink", "-n", "/root/l"]
    with pytest.raises(LinkNotFollowed, match="exited 1: readlink: No such file"):
        wsl_link_path._read_record("\\\\wsl.localhost\\Ubuntu\\root\\broken")
    monkeypatch.setattr(wsl_link_path, "_reparse_buffer", lambda link: _lx_buffer(b"real"))
    assert wsl_link_path._read_record("C:\\x\\l") == "real"


# ------------------------------------------------------------------ 부르는 자리


def _one_link(monkeypatch: pytest.MonkeyPatch, link: Path, target: Path) -> None:
    """*link* 이름(과 그 아래)을 *target* 으로 옮기는 대역 — 부르는 자리 셋이 같은 것을 쓴다."""
    def follow(path):
        text, prefix = str(path), str(link)
        if text == prefix or text.startswith(prefix + "/"):
            return type(path)(str(target) + text[len(prefix):])
        return path

    for module in (store_discovery, store_qualification, hook_site):
        monkeypatch.setattr(module, "follow_wsl_links", follow)


def _store(directory: Path) -> Path:
    directory.mkdir(parents=True)
    (directory / STORE_FILE_NAME).touch()
    return directory


def test_discovery_reads_the_store_a_linked_ln_context_records(tmp_path, monkeypatch):
    elsewhere = _store(tmp_path / "elsewhere" / STORE_DIRECTORY_NAME).resolve()
    project = tmp_path / "project"
    project.mkdir()
    _one_link(monkeypatch, project.resolve() / STORE_DIRECTORY_NAME, elsewhere)
    resolution = discover_store(project)
    assert resolution.found() and resolution.directory == str(elsewhere)
    assert resolution.database_path == str(elsewhere / STORE_FILE_NAME)


def test_discovery_and_the_hook_site_start_where_a_linked_working_folder_records(tmp_path, monkeypatch):
    real = tmp_path / "real"
    _store(real / STORE_DIRECTORY_NAME)
    link = tmp_path / "link"
    _one_link(monkeypatch, link.resolve(), real.resolve())
    resolution = discover_store(link)
    assert resolution.found() and resolution.searched_from == str(real.resolve())
    site = hook_site.site_from_payload_cwd(str(link), "S", namespace="claude", global_reminder_policy=False)
    assert site is not None and site.database_path() == str(real.resolve() / STORE_DIRECTORY_NAME / STORE_FILE_NAME)


def test_a_linked_member_is_read_and_opened_where_it_records(tmp_path, monkeypatch):
    skip_unless("symlink_privilege", reason="a member name that cannot be followed")
    elsewhere = _store(tmp_path / "elsewhere").resolve()
    store = tmp_path / "project" / STORE_DIRECTORY_NAME
    store.mkdir(parents=True)
    # The name WSL planted cannot be followed here; only its record names the real file.
    (store / STORE_FILE_NAME).symlink_to(tmp_path / "gone")
    _one_link(monkeypatch, store.resolve() / STORE_FILE_NAME, elsewhere / STORE_FILE_NAME)
    resolution = discover_store(tmp_path / "project")
    assert resolution.found()
    assert resolution.database_path == str(elsewhere / STORE_FILE_NAME)
