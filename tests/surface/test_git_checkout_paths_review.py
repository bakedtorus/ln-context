"""Review pins for the design beyond the implementer's two cases.

1. A success exit whose stdout decodes but whose stderr is not UTF-8 keeps the
   valid checkout answer: stderr is not used on a success exit, so its decode
   failure leaves one warning (command, stream, offset, nearby hex) and no error.
2. The byte-mode read keeps the line-end normalisation text mode did: a CRLF
   path line answers the same checkout as an LF one (the design claims the
   answer equals the earlier text=True reading).

A fake git (a real child process run through this interpreter) answers every
git command with the given stdout, stderr and exit code.
"""
from __future__ import annotations

import logging
import subprocess
import sys
from pathlib import Path
from typing import Any, Optional

import pytest

from lnportableio import git_checkout
from lnportableio.git_checkout import main_checkout_of

_FAKE_GIT = """\
import sys
sys.stdout.buffer.write(bytes.fromhex(sys.argv[1]))
sys.stderr.buffer.write(bytes.fromhex(sys.argv[2]))
sys.exit(int(sys.argv[3]))
"""


def _route_git_to_fake(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, stdout: bytes, stderr: bytes, code: int,
    stderr_only_with: Optional[str] = None,
) -> None:
    """Answer every git command; with *stderr_only_with*, write *stderr* only for
    the git commands carrying that argument and an empty stderr for the rest."""
    script = tmp_path / "fake_git.py"
    script.write_text(_FAKE_GIT, encoding="utf-8")
    real_run = subprocess.run

    def run(command: Any, *args: Any, **kwargs: Any) -> Any:
        if list(command)[:1] == ["git"]:
            written = stderr if stderr_only_with in (None, *command) else b""
            command = [sys.executable, "-I", str(script), stdout.hex(), written.hex(), str(code)]
        return real_run(command, *args, **kwargs)

    monkeypatch.setattr(git_checkout.subprocess, "run", run)


def test_success_with_undecodable_stderr_keeps_the_answer_with_one_warning(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
) -> None:
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    stdout = (str(checkout.resolve()) + "\n").encode("utf-8")
    # Only the one ``--show-toplevel`` question writes the undecodable stderr, so
    # exactly one git call has a success exit with stderr that is not UTF-8.
    _route_git_to_fake(
        monkeypatch, tmp_path, stdout, b"warning: caf\xe9\n", 0,
        stderr_only_with="--show-toplevel",
    )
    caplog.set_level(logging.WARNING, logger=git_checkout.__name__)

    result = main_checkout_of(checkout)

    assert result.found(), result.detail
    assert result.main_checkout == checkout.resolve()
    ours = [record for record in caplog.records if record.name == git_checkout.__name__]
    errors = [record.getMessage() for record in ours if record.levelno >= logging.ERROR]
    warnings = [record.getMessage() for record in ours if record.levelno == logging.WARNING]
    assert errors == []
    assert len(warnings) == 1, warnings
    message = warnings[0]
    assert "git rev-parse --path-format=absolute --show-toplevel" in message
    assert "wrote stderr that is not UTF-8" in message
    assert "first undecodable byte at offset 12 of 14" in message
    assert "bytes 0..14: 77 61 72 6e 69 6e 67 3a 20 63 61 66 e9 0a" in message
    assert "\ufffd" not in message
    assert "caf" not in message


@pytest.mark.parametrize("line_end", [b"\n", b"\r\n"])
def test_crlf_and_lf_path_lines_answer_the_same_checkout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, line_end: bytes,
) -> None:
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    stdout = str(checkout.resolve()).encode("utf-8") + line_end
    _route_git_to_fake(monkeypatch, tmp_path, stdout, b"", 0)

    result = main_checkout_of(checkout)

    assert not result.unasked(), result.detail
    assert result.main_checkout == checkout.resolve()
