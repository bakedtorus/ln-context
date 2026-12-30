"""child_process — the one function through which the installer starts a child process.

The installer reads no standard input, and neither do its children: every child runs with its standard
input closed (``stdin=DEVNULL``), so a child that would ask on the terminal reads end-of-file instead of waiting for a
person's hand. Every child also runs under a time limit. A child that does not finish in it is ended and
:class:`ChildTimedOut` is raised; the step that started it becomes ``[failed]`` with the cause «<command> did not
finish in <N> s» and the action :func:`timed_out_action` (the step's own containment says so, through
:mod:`~lninstallbase.step_failure`, or the step catches it to keep its own words).

A child whose limit is at least :data:`~lninstallbase.progress.ANNOUNCED_WAIT_SECONDS` writes one waiting line
before it starts; a short git query does not.

A structure test reads the installer package and refuses ``subprocess`` calls anywhere but here.

Module boundary: the command, its directory, its environment and its time limit are arguments; the module
imports nothing of the installer but the progress seam.
"""

from __future__ import annotations

import logging
import subprocess
from pathlib import Path
from typing import Literal, Mapping, Optional, Sequence, Union, overload

from lninstallbase import progress
from lnportableio.child_output import UNDECODABLE_CONTEXT_BYTES, decode_child_output

logger = logging.getLogger(__name__)


class ChildTimedOut(subprocess.SubprocessError):
    """A child process did not finish in its time limit; it was ended."""

    def __init__(self, command: Sequence[str], seconds: float, cwd: Optional[Path]) -> None:
        self.command = tuple(str(part) for part in command)
        self.seconds = seconds
        self.cwd = cwd
        super().__init__(f"{self.command_text()} did not finish in {seconds:g} s")

    def command_text(self) -> str:
        return " ".join(self.command)


def timed_out_action(timed_out: ChildTimedOut) -> str:
    """The action line of a child that timed out."""
    where = f" in {timed_out.cwd}" if timed_out.cwd is not None else ""
    return (f"run `{timed_out.command_text()}`{where} by hand to see what it waits for (an answer it asks for, a lock, "
            "the network); this run's log is named on the first line of the output. Then run the same installer "
            "command again")


@overload
def run_child(command: Sequence[str], *, timeout_seconds: float, cwd: Optional[Path] = ...,
              env: Optional[Mapping[str, str]] = ..., text: Literal[True] = ...,
              waiting_for: Optional[str] = ...) -> "subprocess.CompletedProcess[str]": ...


@overload
def run_child(command: Sequence[str], *, timeout_seconds: float, cwd: Optional[Path] = ...,
              env: Optional[Mapping[str, str]] = ..., text: Literal[False],
              waiting_for: Optional[str] = ...) -> "subprocess.CompletedProcess[bytes]": ...


def run_child(
    command: Sequence[str], *, timeout_seconds: float, cwd: Optional[Path] = None,
    env: Optional[Mapping[str, str]] = None, text: bool = True, waiting_for: Optional[str] = None,
) -> Union["subprocess.CompletedProcess[str]", "subprocess.CompletedProcess[bytes]"]:
    """Run *command* (an argv array) with its standard input closed, its output captured and *timeout_seconds* as its
    limit; :class:`ChildTimedOut` when it does not finish in it. :class:`OSError` when it cannot be started.

    *waiting_for* names the wait on the waiting line (default: the command).
    """
    argv = [str(part) for part in command]
    if timeout_seconds >= progress.ANNOUNCED_WAIT_SECONDS:
        progress.waiting(waiting_for or " ".join(argv), timeout_seconds)
    try:
        done = subprocess.run(argv, cwd=None if cwd is None else str(cwd), env=None if env is None else dict(env),
                              stdin=subprocess.DEVNULL, capture_output=True, timeout=timeout_seconds, check=False)
    except subprocess.TimeoutExpired as expired:
        logger.error("installer child process timed out — command=%s cwd=%s limit=%gs why=child_timed_out",
                     " ".join(argv), cwd, timeout_seconds)
        raise ChildTimedOut(argv, timeout_seconds, cwd) from expired
    if not text:
        return done
    # The installer's children (git, codex) promise UTF-8; a byte that is not raises — except in
    # the stderr of a successful exit, which no step judges by: that one is logged and read as empty.
    stderr = decode_child_output(done.stderr) if done.returncode != 0 else _successful_stderr(argv, done.stderr)
    return subprocess.CompletedProcess(done.args, done.returncode, decode_child_output(done.stdout), stderr)



def _successful_stderr(argv: Sequence[str], data: bytes) -> str:
    """The stderr of a child that exited 0 — undecodable bytes leave one warning with their hex, and an empty text."""
    try:
        return decode_child_output(data)
    except UnicodeDecodeError as undecodable:
        start = max(0, undecodable.start - UNDECODABLE_CONTEXT_BYTES)
        end = min(len(data), undecodable.start + UNDECODABLE_CONTEXT_BYTES)
        logger.warning(
            "installer child wrote stderr that is not UTF-8 — command=%s offset=%d of %d bytes %d..%d: %s; "
            "the exit succeeded, so stderr is not used and is read as empty why=stderr_undecodable",
            " ".join(argv), undecodable.start, len(data), start, end, data[start:end].hex(" "))
        return ""


__all__ = [
    "ChildTimedOut",
    "run_child",
    "timed_out_action",
]
