"""the exclusive create's branches not yet pinned.

* the new file's mode is what the builtin open gave before: 0o666 cut by the umask;
* short writes are repeated until every byte is written;
* a withdrawal that fails after a failed write: the original failure goes up, the file stays, and an error line
  names it (why=exclusive_create_withdraw_failed).
"""

from __future__ import annotations

import logging
import os
import stat
from pathlib import Path
from typing import Any, Iterator

import pytest

from lnportableio import exclusive_file
from lnportableio.exclusive_file import create_text_exclusively

TEXT = "store: ../a/.ln_context\n한글\n"


@pytest.fixture
def umask_027() -> Iterator[None]:
    previous = os.umask(0o027)
    yield
    os.umask(previous)


@pytest.mark.environment("posix", reason="permission bits under a umask are POSIX")
def test_the_mode_is_the_builtin_opens_under_the_umask(tmp_path: Path, umask_027: None) -> None:
    created = tmp_path / "created"
    builtin = tmp_path / "builtin"
    assert create_text_exclusively(created, TEXT) is True
    with open(builtin, "x", encoding="utf-8"):
        pass
    assert stat.S_IMODE(created.stat().st_mode) == stat.S_IMODE(builtin.stat().st_mode) == 0o640


def test_short_writes_are_repeated_until_every_byte_is_written(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real_write = os.write
    sizes: list = []

    def one_byte(descriptor: int, data: Any) -> int:
        sizes.append(len(data))
        return real_write(descriptor, bytes(data[:1]))

    monkeypatch.setattr(exclusive_file.os, "write", one_byte)
    path = tmp_path / "file"
    assert create_text_exclusively(path, TEXT) is True
    monkeypatch.undo()
    assert path.read_bytes() == TEXT.encode("utf-8")
    assert len(sizes) == len(TEXT.encode("utf-8"))


def test_a_withdrawal_that_fails_keeps_the_original_failure_and_names_the_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def broken(descriptor: int, data: bytes) -> None:
        raise OSError("disk full")

    def refused(self: Path, missing_ok: bool = False) -> None:
        raise PermissionError("cannot remove")

    monkeypatch.setattr(exclusive_file, "_write_all", broken)
    monkeypatch.setattr(exclusive_file.Path, "unlink", refused)
    path = tmp_path / "file"
    with caplog.at_level(logging.ERROR, logger=exclusive_file.__name__):
        with pytest.raises(OSError, match="disk full"):
            create_text_exclusively(path, TEXT)
    monkeypatch.undo()
    assert path.exists()
    assert any("why=exclusive_create_withdraw_failed" in r.getMessage() and str(path) in r.getMessage()
               for r in caplog.records)
