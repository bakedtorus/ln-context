"""installer_log — every installer run keeps its whole output in one file.

Both layers write what they print, byte for byte, into ``<runtime area>/logs/installer/<UTC time>-<layer>.log`` (the
runtime area of :func:`lnportableio.local_paths.runtime_area`). The output names that file on its first and its
last line, so the agent that ran the installer — or the agent asked about a run the person made — reads the file
instead of asking anyone to copy the terminal (the design clause).

* The file is created when the run starts, with an exclusive create: two runs in the same second get ``-1``, ``-2``
  … after the layer name, and neither overwrites the other.
* After the create, the oldest files beyond :data:`KEPT_RUN_LOGS` are removed (one count for both layers). This is
  the operating space ``installer_run_logs`` of :mod:`lncontextservice.operational_space.space_policy`.
* The output is appended as the run goes: every line the terminal receives is appended to the file and
  flushed at once, so a run that is interrupted leaves in the file what it printed until then.
* When the file cannot be created, the run goes on: the reason is a WARNING (with its cause and action) at the end of
  the output, and the summary counts it. When an append fails during the run, the file is left as it stands, nothing
  more is appended, and the same kind of WARNING is counted at the end. When the last append fails, that WARNING goes
  to the terminal only and an error line goes to the logger.

Module boundary: the directory, the layer name and the clock are arguments; the module imports nothing
of the installer but the problem value it reports with, and its kept count from the operating space table.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Optional, TextIO

from lninstallbase.problem_report import Problem
from lnportableio.text_file import open_text

logger = logging.getLogger(__name__)

INSTALLER_LOG_PARTS = ("logs", "installer")
LOG_SUFFIX = ".log"
STAMP_FORMAT = "%Y%m%dT%H%M%SZ"
# How many run logs stay (both layers together) — a provisional value. The operating space table
# (:mod:`lncontextservice.operational_space.space_policy`) reads it from here to describe this space.
INSTALLER_RUN_LOG_KEPT_COUNT = 30
KEPT_RUN_LOGS = INSTALLER_RUN_LOG_KEPT_COUNT
# The «log» place of a run whose caller asked for none (a test that brought its own output and no home).
NOT_KEPT = "not kept — this caller passed its own output and no home"

LOG_WHERE = "installer run log"


def installer_log_directory(runtime_root: Path) -> Path:
    """Where the run logs stand under a runtime area's root."""
    return runtime_root.joinpath(*INSTALLER_LOG_PARTS)


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass
class RunLog:
    """One run's log file: where it is, its open stream, or why there is none."""

    path: Optional[Path]
    stream: Optional[TextIO]
    problem: Optional[Problem] = None
    asked_for_none: bool = False

    def place(self) -> str:
        """What the first and last lines say about the log."""
        if self.path is not None:
            return str(self.path)
        if self.asked_for_none:
            return NOT_KEPT
        return "not written — see the WARNING at the end"

    def append(self, text: str) -> Optional[Problem]:
        """Append *text* to the file and flush it; the WARNING the first time that fails, then nothing.

        After a failed append the stream is closed and every later append is a no-op: a file that holds a gap in the
        middle would read as a whole run.
        """
        if self.stream is None:
            return None
        try:
            self.stream.write(text)
            self.stream.flush()
        except OSError as failed:
            logger.error("installer run log could not be written — path=%s failure=%s why=log_write_failed",
                         self.path, failed)
            self.close()
            return Problem.warning(
                f"{LOG_WHERE} — {self.path} holds only part of this run",
                cause=f"writing {self.path} failed — {type(failed).__name__}: {failed}",
                action="this terminal output is the whole record of this run; free the disk or fix the permission "
                       "of that directory, then run the installer again for a complete log")
        return None

    def close(self) -> None:
        """Close the file; a close that fails is logged (what was appended was already flushed)."""
        stream, self.stream = self.stream, None
        if stream is None:
            return
        try:
            stream.close()
        except OSError as failed:
            logger.error("installer run log could not be closed — path=%s failure=%s why=log_close_failed",
                         self.path, failed)


def no_run_log() -> RunLog:
    """The log of a caller that asked for none — said on the first and last lines, never silently absent."""
    return RunLog(None, None, None, asked_for_none=True)


def open_run_log(directory: Path, layer: str, now: Callable[[], datetime] = utc_now) -> RunLog:
    """Create this run's log file in *directory* and rotate the old ones (module doc)."""
    stamp = now().astimezone(timezone.utc).strftime(STAMP_FORMAT)
    try:
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        stream, path = _create(directory, f"{stamp}-{layer}")
    except OSError as failed:
        logger.error("installer run log could not be created — directory=%s failure=%s why=log_create_failed",
                     directory, failed)
        return RunLog(None, None, Problem.warning(
            f"{LOG_WHERE} — this run was not written to a file",
            cause=f"creating a file in {directory} failed — {type(failed).__name__}: {failed}",
            action="this terminal output is the only record of this run; fix the permission of that directory "
                   "(or point LN_CONTEXT_RUNTIME_HOME at a writable one), then run the installer again"))
    logger.debug("installer run log — path=%s why=log_created", path)
    problem = _rotate(directory, keep=path)
    return RunLog(path, stream, problem)


def _create(directory: Path, base: str) -> tuple[TextIO, Path]:
    for attempt in range(1000):
        name = base + (f"-{attempt}" if attempt else "") + LOG_SUFFIX
        path = directory / name
        try:
            return open_text(path, "x"), path
        except FileExistsError:
            continue
    raise FileExistsError(f"{directory} already holds a thousand run logs named {base}")


def _rotate(directory: Path, keep: Path) -> Optional[Problem]:
    """Remove the oldest run logs beyond :data:`KEPT_RUN_LOGS` (names start with their UTC time, so the name order
    is the time order); the WARNING when one could not be removed."""
    logs = sorted(one for one in directory.glob("*" + LOG_SUFFIX) if one.is_file())
    surplus = [one for one in logs[:max(0, len(logs) - KEPT_RUN_LOGS)] if one != keep]
    left: list[str] = []
    for old in surplus:
        try:
            old.unlink()
        except OSError as failed:
            logger.error("installer run log rotation could not remove %s — %s why=log_rotation_failed", old, failed)
            left.append(f"{old}: {type(failed).__name__}: {failed}")
    if surplus:
        logger.debug("installer run log rotation — removed=%d kept=%d why=log_rotated", len(surplus) - len(left),
                     KEPT_RUN_LOGS)
    if not left:
        return None
    return Problem.warning(
        f"{LOG_WHERE} — {len(left)} old run log(s) could not be removed",
        cause="; ".join(left),
        action=f"remove those files from {directory} by hand; the run itself is not affected")


__all__ = [
    "INSTALLER_LOG_PARTS",
    "KEPT_RUN_LOGS",
    "LOG_WHERE",
    "NOT_KEPT",
    "RunLog",
    "installer_log_directory",
    "no_run_log",
    "open_run_log",
    "utc_now",
]
