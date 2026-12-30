"""A whole file replaced in one rename (first finishing condition).

* after a replace the target holds the bytes, with the given mode, or the umask's mode with MODE_FROM_UMASK;
* an exception while writing — an OSError or a KeyboardInterrupt — leaves the target as it was and no temporary file;
* a temporary file that cannot be removed is named on an error line and the first exception still goes up;
* the three durabilities call fsync 0, 1 and 2 times (the file, then its directory);
* on Windows the directory step is skipped; a directory fsync that fails leaves the target replaced, an error line and
  the OSError;
* a file already standing at a temporary name is never written through; a missing parent is FileNotFoundError;
* replace_text writes UTF-8 with LF as it is, and a text that cannot be encoded creates nothing.
"""

from __future__ import annotations

import logging
import os
import stat
from pathlib import Path

import pytest

from environment_plugin import skip_unless
from lnportableio import replacing_file
from lnportableio.replacing_file import (
    DURABILITY_FILE,
    DURABILITY_FILE_AND_DIRECTORY,
    DURABILITY_NONE,
    MODE_FROM_UMASK,
    replace_bytes,
    replace_text,
)


_REAL_WRITE = os.write


def _leftovers(directory: Path) -> list[str]:
    return sorted(path.name for path in directory.iterdir() if path.name.endswith(".tmp"))


def test_a_replace_leaves_the_bytes_and_the_given_mode(tmp_path: Path) -> None:
    target = tmp_path / "state.json"
    target.write_bytes(b"old")
    replace_bytes(target, b"new \x00 bytes", durability=DURABILITY_NONE, mode=0o600)
    assert target.read_bytes() == b"new \x00 bytes" and _leftovers(tmp_path) == []
    skip_unless("posix", reason="POSIX permission bits")
    assert stat.S_IMODE(target.stat().st_mode) == 0o600
    replace_bytes(target, b"again", durability=DURABILITY_NONE, mode=0o640)
    assert stat.S_IMODE(target.stat().st_mode) == 0o640


def test_mode_from_umask_is_the_mode_open_gives_a_new_file(tmp_path: Path) -> None:
    skip_unless("posix", reason="POSIX permission bits")
    previous = os.umask(0o027)
    try:
        replace_text(tmp_path / "marker", "x\n", durability=DURABILITY_NONE, mode=MODE_FROM_UMASK)
        (tmp_path / "opened").write_text("x\n", encoding="utf-8")
    finally:
        os.umask(previous)
    assert stat.S_IMODE((tmp_path / "marker").stat().st_mode) == 0o640
    assert stat.S_IMODE((tmp_path / "opened").stat().st_mode) == 0o640


@pytest.mark.parametrize("raised", [OSError(28, "No space left on device"), KeyboardInterrupt()])
def test_an_exception_while_writing_leaves_the_target_and_no_temporary_file(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, raised: BaseException) -> None:
    target = tmp_path / "state.json"
    target.write_bytes(b"old")
    calls = []

    def failing_write(descriptor: int, data: memoryview) -> int:
        calls.append(len(data))
        if len(calls) == 1:
            return _REAL_WRITE(descriptor, data[:3])
        raise raised

    monkeypatch.setattr(replacing_file.os, "write", failing_write)
    with pytest.raises(type(raised)):
        replace_bytes(target, b"0123456789", durability=DURABILITY_FILE, mode=0o600)
    monkeypatch.undo()
    assert calls == [10, 7]  # a short write is followed by the rest, then the failure
    assert target.read_bytes() == b"old" and _leftovers(tmp_path) == []



def test_a_temporary_file_that_cannot_be_removed_is_named_and_the_first_exception_goes_up(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    target = tmp_path / "state.json"

    def refused_replace(source: object, destination: object) -> None:
        raise PermissionError(13, "held by another process")

    def stuck_unlink(self: Path, missing_ok: bool = False) -> None:
        raise OSError(16, "busy")

    monkeypatch.setattr(replacing_file.os, "replace", refused_replace)
    monkeypatch.setattr(Path, "unlink", stuck_unlink)
    with pytest.raises(PermissionError, match="held by another process"):
        replace_bytes(target, b"x", durability=DURABILITY_NONE, mode=0o600)
    monkeypatch.undo()
    lines = [r.getMessage() for r in caplog.records if r.levelno == logging.ERROR]
    assert len(lines) == 1 and "why=replace_temp_withdraw_failed" in lines[0]
    assert _leftovers(tmp_path)[0] in lines[0] and not target.exists()


@pytest.mark.parametrize(("durability", "fsyncs"), [(DURABILITY_NONE, 0), (DURABILITY_FILE, 1),
                                                    (DURABILITY_FILE_AND_DIRECTORY, 2)])
def test_each_durability_calls_fsync_so_many_times(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, durability: str,
                                                   fsyncs: int) -> None:
    skip_unless("posix", reason="a directory fsync is POSIX")
    calls: list[int] = []
    real = os.fsync
    monkeypatch.setattr(replacing_file.os, "fsync", lambda descriptor: (calls.append(descriptor), real(descriptor)))
    replace_text(tmp_path / "pointer", "7\n", durability=durability, mode=0o600)
    assert len(calls) == fsyncs and (tmp_path / "pointer").read_text(encoding="utf-8") == "7\n"


def test_on_windows_the_directory_step_is_skipped(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                  caplog: pytest.LogCaptureFixture) -> None:
    calls: list[int] = []
    real = os.fsync
    monkeypatch.setattr(replacing_file.os, "fsync", lambda descriptor: (calls.append(descriptor), real(descriptor)))
    monkeypatch.setattr(replacing_file.sys, "platform", "win32")
    caplog.set_level(logging.DEBUG, logger="lnportableio.replacing_file")
    replace_text(tmp_path / "pointer", "7\n", durability=DURABILITY_FILE_AND_DIRECTORY, mode=0o600)
    monkeypatch.undo()
    assert len(calls) == 1 and any("no directory fsync on Windows" in r.getMessage() for r in caplog.records)


def test_a_failed_directory_fsync_leaves_the_target_replaced_and_is_loud(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    skip_unless("posix", reason="a directory fsync is POSIX")
    target = tmp_path / "pointer"
    target.write_text("6\n", encoding="utf-8")

    def refused(path: object) -> int:
        raise OSError(5, "I/O error")

    monkeypatch.setattr(replacing_file, "open_directory_descriptor", refused)
    with pytest.raises(OSError, match="I/O error"):
        replace_text(target, "7\n", durability=DURABILITY_FILE_AND_DIRECTORY, mode=0o600)
    assert target.read_text(encoding="utf-8") == "7\n" and _leftovers(tmp_path) == []
    assert any("why=replace_directory_sync_failed" in r.getMessage() for r in caplog.records)


def test_a_file_at_a_temporary_name_is_never_written_through(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    target = tmp_path / "state.json"
    theirs = tmp_path / ".state.json.aaaaaaaaaaaa.tmp"
    theirs.write_text("someone's\n", encoding="utf-8")
    names = iter(["aaaaaaaaaaaa", "bbbbbbbbbbbb"])
    monkeypatch.setattr(replacing_file.secrets, "token_hex", lambda size: next(names))
    replace_bytes(target, b"ours", durability=DURABILITY_NONE, mode=0o600)
    assert target.read_bytes() == b"ours" and theirs.read_text(encoding="utf-8") == "someone's\n"
    assert _leftovers(tmp_path) == [theirs.name]


def test_a_missing_parent_is_file_not_found_and_nothing_is_made(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        replace_bytes(tmp_path / "absent" / "state.json", b"x", durability=DURABILITY_NONE, mode=0o600)
    assert list(tmp_path.iterdir()) == []


def test_replace_text_is_utf8_with_lf_as_it_is_and_an_unencodable_text_creates_nothing(tmp_path: Path) -> None:
    target = tmp_path / "notes"
    replace_text(target, "한글\nline\r\n", durability=DURABILITY_NONE, mode=MODE_FROM_UMASK)
    assert target.read_bytes() == "한글\nline\r\n".encode("utf-8")
    with pytest.raises(UnicodeEncodeError):
        replace_text(target, "broken \ud800", durability=DURABILITY_NONE, mode=0o600)
    assert target.read_bytes() == "한글\nline\r\n".encode("utf-8") and _leftovers(tmp_path) == []


@pytest.mark.parametrize(("durability", "mode", "error"), [("always", 0o600, ValueError), (DURABILITY_NONE, None, TypeError),
                                                            (DURABILITY_NONE, True, TypeError)])
def test_a_wrong_durability_or_mode_is_refused_before_anything(tmp_path: Path, durability: str, mode: object,
                                                               error: type) -> None:
    with pytest.raises(error):
        replace_bytes(tmp_path / "x", b"x", durability=durability, mode=mode)  # type: ignore[arg-type]
    assert list(tmp_path.iterdir()) == []
