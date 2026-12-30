"""server_start_check — the global layer starts the wired server once without its protocol.

A server that dies before it speaks the protocol leaves the agent one line, «Connection closed», and nothing about why.
So right after the MCP entries are written, this step runs the interpreter and arguments they name with
``--self-check`` and the same environment: the server imports what it needs (numpy included), says «self-check ok» and
exits 0, or names what failed on stderr and exits 1. A failure is a ``[failed]`` line whose cause is the exit code and
the last line of stderr, and whose action says what to do; the entries already written are left as they are.

Module boundary: it knows the wiring intent (what the entries name) and the installer's child process runner; it opens
no store and reaches no embedding server. The step (:mod:`lncontextservice.installer.global_steps`) passes the runner
as a seam, so a test without stand-ins never starts an interpreter.
"""

from __future__ import annotations

import logging
import os
import subprocess
from typing import Callable, Mapping, Sequence

from lninstallbase.child_process import ChildTimedOut, run_child
from lninstallbase.install_outcome import InstallOutcome
from lncontextservice.installer.wiring_intent import SERVER_ARGUMENTS, WiringIntent
from lncontextservice.surface.server_environment import SELF_CHECK_OPTION

logger = logging.getLogger(__name__)

WHERE = "ln-context server start check"
# 서버의 import 는 한 번에 끝나야 한다 — 이 안에 끝나지 않으면 그 인터프리터로 뜬 서버도 악수 마감을 넘긴다.
START_CHECK_TIMEOUT_SECONDS = 30.0

# (argv, env) → 끝난 자식. 걸음이 seam 으로 받는다 — 실 실행은 run_child, 시험은 대역.
StartRunner = Callable[[Sequence[str], Mapping[str, str]], "subprocess.CompletedProcess[str]"]


def run_start_check(argv: Sequence[str], env: Mapping[str, str]) -> "subprocess.CompletedProcess[str]":
    """The real runner: the child runs with its input closed and the limit above."""
    return run_child(argv, timeout_seconds=START_CHECK_TIMEOUT_SECONDS, env=env,
                     waiting_for="the ln-context server's self-check")


def check_server_start(intent: WiringIntent, environ: Mapping[str, str], runner: StartRunner) -> InstallOutcome:
    """Start the server the entries name with ``--self-check``; ``[same]`` when it can start, ``[failed]`` otherwise."""
    argv = (intent.locations.interpreter, *SERVER_ARGUMENTS, SELF_CHECK_OPTION)
    env = {**environ, **intent.environment()}
    rerun = intent.installer_rerun_line()
    try:
        done = runner(argv, env)
    except ChildTimedOut:
        logger.error("server start check timed out — interpreter=%s why=start_check_timed_out", argv[0])
        return InstallOutcome.failure(
            WHERE, "the server did not finish its self-check",
            cause=f"{' '.join(argv)} did not finish in {START_CHECK_TIMEOUT_SECONDS:g} s",
            action=f"run that command by hand to see what it waits for, then run the installer again: {rerun}")
    except OSError as unstartable:
        logger.error("server start check could not start — interpreter=%s why=start_check_unstartable", argv[0])
        return InstallOutcome.failure(
            WHERE, "the interpreter the MCP entries name cannot be started",
            cause=f"{argv[0]}: {unstartable}",
            action=f"run the installer with an absolute Python 3.11 or newer that has numpy: {rerun}")
    if done.returncode == 0:
        logger.info("server start check ok — interpreter=%s", argv[0])
        return InstallOutcome.unchanged(WHERE, "the server the MCP entries name can start")
    last = _last_line(done.stderr)
    logger.error("server start check failed — interpreter=%s exit=%d why=start_check_failed", argv[0],
                 done.returncode)
    if "numpy" in last:
        action = (f"install numpy into {argv[0]} ({argv[0]} -m pip install numpy), or run the installer with a "
                  f"Python that has it: {rerun}")
    else:
        action = (f"run the installer with an absolute Python 3.11 or newer that has numpy: {rerun}; to see the "
                  f"whole error, run {' '.join(argv)} by hand")
    return InstallOutcome.failure(
        WHERE, "the server the MCP entries name dies before it can answer an agent",
        cause=f"{os.path.basename(argv[0])} --self-check exited {done.returncode}: {last}", action=action)


def _last_line(text: str) -> str:
    """The last non-empty line of a child's stderr — the exception or the self-check's own failure line."""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return lines[-1] if lines else "(no output on stderr)"


__all__ = ["START_CHECK_TIMEOUT_SECONDS", "StartRunner", "WHERE", "check_server_start", "run_start_check"]
