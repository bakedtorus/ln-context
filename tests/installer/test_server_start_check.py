"""The global layer starts the wired server once with --self-check.

The server's ``--self-check`` imports what the server needs (numpy included) without its protocol, a store or an
embedding server, and answers 0 or names what failed. The installer step runs it with the interpreter and environment the
MCP entries name: ``[same]`` when it can start, ``[failed]`` with cause and action when it cannot (a missing numpy, an
interpreter that cannot start, one that hangs). A test caller without a runner starts no interpreter.
"""

from __future__ import annotations

import io
import os
import subprocess
import sys
from pathlib import Path
from typing import Mapping, Sequence

import pytest

from lninstallbase.child_process import ChildTimedOut
from lninstallbase.install_outcome import STATE_FAILED, STATE_SAME
from lninstallbase.locations import InstallerLocations
from lncontextservice.installer import server_start_check
from lncontextservice.installer.wiring_intent import WiringIntent
from lncontextservice.surface import mcp_server

REPOSITORY = Path(__file__).resolve().parents[2]


def test_the_self_check_answers_ok_for_this_interpreter() -> None:
    out, err = io.StringIO(), io.StringIO()
    assert mcp_server.self_check([], out, err) == 0
    assert out.getvalue().startswith("self-check ok — ")
    assert err.getvalue() == ""


def test_the_self_check_names_a_module_it_cannot_import(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(mcp_server, "SELF_CHECK_MODULES", ("numpy", "no_such_module_for_the_self_check"))
    out, err = io.StringIO(), io.StringIO()
    assert mcp_server.self_check([], out, err) == 1
    assert "self-check failed — no_such_module_for_the_self_check: ModuleNotFoundError" in err.getvalue()
    assert out.getvalue() == ""


def test_the_self_check_reads_no_input_and_opens_no_store(tmp_path: Path) -> None:
    done = subprocess.run(
        [sys.executable, "-m", "lncontextservice.surface.mcp_server", "--self-check"],
        cwd=tmp_path, stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", timeout=120,
        env={"PYTHONPATH": str(REPOSITORY / "src"), "PATH": "/usr/bin:/bin"},
    )
    assert done.returncode == 0, done.stderr
    assert "self-check ok" in done.stdout
    assert not (tmp_path / ".ln_context").exists()


def test_the_self_check_answers_in_utf8_whatever_the_locale_s_encoding_is(tmp_path: Path) -> None:
    """The installer reads the child as UTF-8; Windows' own code page would write another «—»."""
    done = subprocess.run(
        [sys.executable, "-m", "lncontextservice.surface.mcp_server", "--self-check"],
        cwd=tmp_path, stdin=subprocess.DEVNULL, capture_output=True, timeout=120,
        env={**os.environ, "PYTHONPATH": str(REPOSITORY / "src"), "PYTHONUTF8": "0", "PYTHONIOENCODING": "cp949"},
    )
    assert done.returncode == 0, done.stderr
    assert "—" in done.stdout.decode("utf-8")


def _intent() -> WiringIntent:
    return WiringIntent(InstallerLocations.from_runtime())


def _answering(code: int, stderr: str):
    def runner(argv: Sequence[str], env: Mapping[str, str]) -> "subprocess.CompletedProcess[str]":
        assert argv[-1] == "--self-check"
        # The wired entry's environment, which no longer carries the search addresses.
        assert env["PYTHONPATH"] and "LN_CONTEXT_EMBED_HOST" not in env
        return subprocess.CompletedProcess(list(argv), code, "", stderr)
    return runner


def test_a_server_that_can_start_is_a_same_line() -> None:
    outcome = server_start_check.check_server_start(_intent(), {}, _answering(0, ""))
    assert outcome.state == STATE_SAME


def test_a_missing_numpy_is_a_failed_line_that_says_how_to_install_it() -> None:
    outcome = server_start_check.check_server_start(
        _intent(), {}, _answering(1, "Traceback ...\nModuleNotFoundError: No module named 'numpy'\n"))
    assert outcome.state == STATE_FAILED
    assert "No module named 'numpy'" in (outcome.cause or "")
    assert "pip install numpy" in (outcome.action or "")


def test_another_failure_names_the_last_stderr_line_and_the_rerun() -> None:
    outcome = server_start_check.check_server_start(
        _intent(), {}, _answering(1, "Traceback ...\nImportError: cannot import name 'Concatenate' from 'typing'\n"))
    assert outcome.state == STATE_FAILED
    assert "cannot import name 'Concatenate'" in (outcome.cause or "")
    assert "Python 3.11 or newer" in (outcome.action or "")


def test_an_interpreter_that_cannot_start_or_hangs_is_a_failed_line() -> None:
    def unstartable(argv: Sequence[str], env: Mapping[str, str]) -> "subprocess.CompletedProcess[str]":
        raise FileNotFoundError(2, "No such file", argv[0])

    def hanging(argv: Sequence[str], env: Mapping[str, str]) -> "subprocess.CompletedProcess[str]":
        raise ChildTimedOut(list(argv), server_start_check.START_CHECK_TIMEOUT_SECONDS, None)

    for runner in (unstartable, hanging):
        outcome = server_start_check.check_server_start(_intent(), {}, runner)
        assert outcome.state == STATE_FAILED
        assert outcome.cause and outcome.action
