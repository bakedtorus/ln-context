"""the wording of the exclusive_create_interrupted line (설계 위험).

과녁: an exception from no signal around the create call cannot tell whether the file
was made, so nothing is removed and the line names the path for a person to look at. The line must not
tell a person to remove the file: when the exception came before the create, what stands there is someone else's.

* an exception before the create call with a file already standing: the file is untouched, and the line names the
  path, says to look before removing anything, and no longer says to remove it by hand.
"""

from __future__ import annotations

import logging
from pathlib import Path

import pytest

from lnportableio import exclusive_file
from lnportableio.exclusive_file import create_text_exclusively


def test_an_exception_before_the_create_does_not_tell_a_person_to_remove_what_stands(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    path = tmp_path / "file"
    path.write_bytes(b"someone else's\n")

    def out_of_memory_before(path: Path, flags: int, mode: int = 0o600) -> int:
        raise MemoryError

    monkeypatch.setattr(exclusive_file, "open_binary_descriptor", out_of_memory_before)
    with caplog.at_level(logging.ERROR, logger=exclusive_file.__name__):
        with pytest.raises(MemoryError):
            create_text_exclusively(path, "store: ../a/.ln_context\n")
    assert path.read_bytes() == b"someone else's\n"
    lines = [r.getMessage() for r in caplog.records if "why=exclusive_create_interrupted" in r.getMessage()]
    assert len(lines) == 1, lines
    assert str(path) in lines[0]
    assert "look at it before removing anything" in lines[0]
    assert "remove it by hand" not in lines[0]
