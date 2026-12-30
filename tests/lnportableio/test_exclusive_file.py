"""A text file created exclusively; a failure after the create removes it.

* the bytes are the text in UTF-8 with LF, nothing more;
* a file, a directory or a dangling link at the path: False, nothing touched;
* a text that cannot be UTF-8 fails before the create call;
* a write or close that fails after the create: the file is removed and the failure goes up;
* a SIGINT right after the create call, before the descriptor is held: the empty file stays and is named on an
  error line (the accepted cost); a SIGINT while writing: the file is removed;
* an exception from no signal right after the create call: the file is not removed, and an error line names it;
* an OSError of the create itself (no parent directory) is raised as it is.
"""

from __future__ import annotations

import logging
import os
import signal
from pathlib import Path

from typing import Iterator

import pytest

from environment_plugin import skip_unless
from lnportableio import exclusive_file
from lnportableio.exclusive_file import create_text_exclusively

TEXT = "store: ../a/.ln_context\n한글\n"

@pytest.fixture(autouse=True)
def _sigint_raises_keyboard_interrupt() -> Iterator[None]:
    """These cases send a real SIGINT and expect KeyboardInterrupt: Python's default handler is put in place for
    the case and the one found is put back, whatever an earlier test in the run left there."""
    found = signal.getsignal(signal.SIGINT)
    signal.signal(signal.SIGINT, signal.default_int_handler)
    yield
    if found is not None:
        signal.signal(signal.SIGINT, found)


def test_the_bytes_are_the_text_in_utf8_with_lf(tmp_path: Path) -> None:
    path = tmp_path / "file"
    assert create_text_exclusively(path, TEXT) is True
    assert path.read_bytes() == TEXT.encode("utf-8")
    assert b"\r" not in path.read_bytes()


def test_a_file_that_stands_is_left_as_it_is(tmp_path: Path) -> None:
    path = tmp_path / "file"
    path.write_bytes(b"someone else's\r\n")
    assert create_text_exclusively(path, TEXT) is False
    assert path.read_bytes() == b"someone else's\r\n"


def test_a_directory_that_stands_is_left_as_it_is(tmp_path: Path) -> None:
    path = tmp_path / "directory"
    path.mkdir()
    assert create_text_exclusively(path, TEXT) is False
    assert path.is_dir() and list(path.iterdir()) == []


def test_a_dangling_link_is_neither_followed_nor_replaced(tmp_path: Path) -> None:
    skip_unless("symlink_privilege", reason="plants a dangling link at the path")
    elsewhere = tmp_path / "elsewhere"
    path = tmp_path / "link"
    path.symlink_to(elsewhere)
    assert create_text_exclusively(path, TEXT) is False
    assert path.is_symlink() and not elsewhere.exists()


def test_a_text_that_cannot_be_utf8_fails_before_the_create(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    opened: list = []
    monkeypatch.setattr(exclusive_file, "open_binary_descriptor", lambda *arguments: opened.append(arguments))
    path = tmp_path / "file"
    with pytest.raises(UnicodeEncodeError):
        create_text_exclusively(path, "x\udcff")
    assert opened == [] and not path.exists()


def test_a_write_that_fails_after_the_create_removes_the_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def broken(descriptor: int, data: bytes) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(exclusive_file, "_write_all", broken)
    path = tmp_path / "file"
    with caplog.at_level(logging.ERROR, logger=exclusive_file.__name__):
        with pytest.raises(OSError, match="disk full"):
            create_text_exclusively(path, TEXT)
    assert not path.exists()
    assert any("why=exclusive_create_write_failed" in r.getMessage() for r in caplog.records)


def test_a_close_that_fails_removes_the_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    real_close = os.close

    def closed_then_failing(descriptor: int) -> None:
        real_close(descriptor)
        raise OSError("close failed")

    monkeypatch.setattr(exclusive_file.os, "close", closed_then_failing)
    path = tmp_path / "file"
    with pytest.raises(OSError, match="close failed"):
        create_text_exclusively(path, TEXT)
    monkeypatch.undo()
    assert not path.exists()


def test_a_sigint_right_after_the_create_leaves_the_empty_file_and_says_so(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    # No signal is held off: a Ctrl-C before the descriptor is held is the accepted cost.
    real_open = exclusive_file.open_binary_descriptor
    made: list = []

    def signalled(path: Path, flags: int, mode: int = 0o600) -> int:
        made.append(real_open(path, flags, mode))
        signal.raise_signal(signal.SIGINT)
        return made[-1]

    monkeypatch.setattr(exclusive_file, "open_binary_descriptor", signalled)
    path = tmp_path / "file"
    with caplog.at_level(logging.ERROR, logger=exclusive_file.__name__):
        with pytest.raises(KeyboardInterrupt):
            create_text_exclusively(path, TEXT)
    os.close(made[0])
    assert path.read_bytes() == b""
    assert any("why=exclusive_create_interrupted" in r.getMessage() and str(path) in r.getMessage()
               for r in caplog.records)


def test_a_sigint_while_writing_removes_the_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def interrupted(descriptor: int, data: bytes) -> None:
        signal.raise_signal(signal.SIGINT)

    monkeypatch.setattr(exclusive_file, "_write_all", interrupted)
    path = tmp_path / "file"
    with pytest.raises(KeyboardInterrupt):
        create_text_exclusively(path, TEXT)
    assert not path.exists()


def test_an_exception_from_no_signal_after_the_create_call_leaves_the_file_and_says_so(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    real_open = exclusive_file.open_binary_descriptor
    made: list = []

    def created_then_out_of_memory(path: Path, flags: int, mode: int = 0o600) -> int:
        made.append(real_open(path, flags, mode))
        raise MemoryError

    monkeypatch.setattr(exclusive_file, "open_binary_descriptor", created_then_out_of_memory)
    path = tmp_path / "file"
    with caplog.at_level(logging.ERROR, logger=exclusive_file.__name__):
        with pytest.raises(MemoryError):
            create_text_exclusively(path, TEXT)
    os.close(made[0])
    assert path.exists()  # not proved to be this run's file, so not removed
    assert any("why=exclusive_create_interrupted" in r.getMessage() and str(path) in r.getMessage()
               for r in caplog.records)


def test_an_oserror_of_the_create_is_raised_as_it_is(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    path = tmp_path / "missing" / "file"
    with caplog.at_level(logging.ERROR, logger=exclusive_file.__name__):
        with pytest.raises(FileNotFoundError):
            create_text_exclusively(path, TEXT)
    assert not any("why=exclusive_create" in r.getMessage() for r in caplog.records)
