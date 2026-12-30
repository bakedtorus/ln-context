"""Git output that is not UTF-8 answers «could not ask Git», never an exception.

A fake git (a real child process run through this interpreter) writes bytes that
strict UTF-8 cannot decode, on stdout with a success exit or on stderr with a
failure exit. The checkout lookup must return the unasked answer, log an error
naming the command, the stream, the first undecodable offset and the nearby
bytes, and the callers must refuse as they do whenever Git could not be asked.
"""
from __future__ import annotations

import logging
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from lninstaller.cli import main as installer_main
from lnportableio import git_checkout
from lnportableio.git_checkout import main_checkout_of
from lncontext.store.store_discovery import ABSENT_GIT_UNASKED, discover_store

_FAKE_GIT = """\
import sys
stream = sys.argv[1]
payload = bytes.fromhex(sys.argv[2])
if stream == "stdout":
    sys.stdout.buffer.write(payload)
    sys.exit(0)
sys.stderr.buffer.write(payload)
sys.exit(128)
"""

# (stream, payload, first undecodable offset, a hex fragment around it)
_CASES = [
    ("stdout", b"/tmp/caf\xe9/.git\n", 8, "63 61 66 e9 2f"),
    ("stderr", b"fatal: \xff\xfe chemin introuvable\n", 7, "3a 20 ff fe 20"),
]


def _route_git_to_fake(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, stream: str, payload: bytes,
) -> None:
    script = tmp_path / "fake_git.py"
    script.write_text(_FAKE_GIT, encoding="utf-8")
    real_run = subprocess.run

    def run(command: Any, *args: Any, **kwargs: Any) -> Any:
        if list(command)[:1] == ["git"]:
            command = [sys.executable, "-I", str(script), stream, payload.hex()]
        return real_run(command, *args, **kwargs)

    monkeypatch.setattr(git_checkout.subprocess, "run", run)


@pytest.mark.parametrize(("stream", "payload", "offset", "nearby"), _CASES)
def test_undecodable_git_output_is_unasked_with_an_error_log(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
    stream: str, payload: bytes, offset: int, nearby: str,
) -> None:
    _route_git_to_fake(monkeypatch, tmp_path, stream, payload)
    caplog.set_level(logging.ERROR, logger=git_checkout.__name__)

    result = main_checkout_of(tmp_path)

    assert result.unasked() and result.main_checkout is None
    errors = [
        record.getMessage() for record in caplog.records
        if record.name == git_checkout.__name__ and record.levelno == logging.ERROR
    ]
    assert len(errors) == 1, errors
    message = errors[0]
    assert "git rev-parse --path-format=absolute --git-common-dir" in message
    assert f"wrote {stream} that is not UTF-8" in message
    assert f"first undecodable byte at offset {offset} of {len(payload)}" in message
    assert nearby in message
    assert "�" not in message
    assert result.detail == message


@pytest.mark.parametrize(("stream", "payload", "offset", "nearby"), _CASES)
def test_callers_refuse_undecodable_git_output_as_unasked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    stream: str, payload: bytes, offset: int, nearby: str,
) -> None:
    project = tmp_path / "project"
    project.mkdir()
    _route_git_to_fake(monkeypatch, tmp_path, stream, payload)

    assert discover_store(project).absence_reason == ABSENT_GIT_UNASKED
    assert installer_main(["project"], cwd=project, home=tmp_path / "home") == 1
    assert not (project / ".ln_context").exists()
