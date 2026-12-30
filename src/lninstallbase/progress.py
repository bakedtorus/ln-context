"""progress — the installer writes each step's line where it happens, not only at the end.

An installer run's output has two parts. The first is written while the run goes: the log line, the title and, under
:data:`PROGRESS_TITLE`, one line per step as that step ends (its result line, or the mark line of its error), a
waiting line before each wait that may be long, and the branch WARNING of a new store before the first write.
The second is the three sections of the design and the last line, written when the layer has ended.
Every text goes to the terminal and is appended to the run log at once, both flushed, so the log stays byte for byte
the terminal output and an interrupted run leaves what it had printed.

The progress lines are not a section: the sections that follow repeat each line in its one section with its cause and
action, so the design's «a line stands in one section only» is not touched.

When a run is interrupted (KeyboardInterrupt or an exception nothing contained), the layer's caller writes
:func:`interrupted_lines` here — the step that was running and the kind of the interruption, then what to do — and
raises the interruption again (:meth:`ProgressStream.interrupted`).

The steps reach the stream of the run through one seam, :func:`step_began` · :func:`step_ended` · :func:`waiting` ·
:func:`advanced` (a progress line of a step that works in many units) · :func:`wrote` (the record of the
steps that wrote, which the last line of a refused run reads),
which write to the stream made active by :meth:`ProgressStream.active` and do nothing when none is active (a test that
calls one layer function, or a module used outside a run). That is the only state this module keeps.

Module boundary: this module knows the terminal stream and the run log it is given; it decides no
outcome. The step modules call the seam functions only, and the installer runs without this module's lines when
no stream is active.
"""

from __future__ import annotations

import logging
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Iterator, List, Optional, Sequence, TextIO

from lninstallbase.installer_log import RunLog
from lninstallbase.problem_report import ACTION_LABEL, PROBLEM_INDENT, Problem

logger = logging.getLogger(__name__)

PROGRESS_TITLE = "== Progress — as each step ran =="
# A child process announces its wait when its time limit is at least this long — a short git query is not announced.
ANNOUNCED_WAIT_SECONDS = 10.0
INTERRUPTED_HEAD = "interrupted at"
INTERRUPTED_ACTION = "what was written so far is above; run the same command again"
# The step named when the run is interrupted before its first step began.
BEFORE_THE_FIRST_STEP = "the start of the run"
# Between two steps the interruption names the last step that ended.
AFTER_STEP = "the step after"


def waiting_line(what: str, seconds: float) -> str:
    """«waiting for <what> (up to <N> s)»."""
    return f"waiting for {what} (up to {seconds:g} s)"


def interrupted_lines(step: str, raised: BaseException) -> tuple[str, str]:
    """The two lines of an interrupted run — where and what, then what to do."""
    return (f"{INTERRUPTED_HEAD} {step} — {type(raised).__name__}",
            f"{PROBLEM_INDENT}{ACTION_LABEL} {INTERRUPTED_ACTION}")


class ProgressStream:
    """One run's live output: the terminal *out* and the run log *run_log*, written together (module doc)."""

    def __init__(self, out: TextIO, run_log: RunLog) -> None:
        self.out = out
        self.run_log = run_log
        self.current_step = BEFORE_THE_FIRST_STEP
        # WARNINGs of appends to the run log that failed during the run — counted at the end.
        self.log_problems: List[Problem] = []
        # The places the run's steps actually wrote, in order — what a refusal's last line reads.
        self.written: List[str] = []

    # ------------------------------------------------------------ writing

    def write(self, text: str) -> None:
        """Write *text* to the terminal and append it to the run log, both flushed."""
        self.out.write(text)
        try:
            self.out.flush()
        except (OSError, ValueError) as failed:
            logger.error("installer progress — the terminal could not be flushed: %s why=terminal_flush_failed",
                         failed)
        late = self.run_log.append(text)
        if late is not None:
            self.log_problems.append(late)

    def lines(self, lines: Sequence[str]) -> None:
        if lines:
            self.write("\n".join(lines) + "\n")

    def open(self, title: str) -> None:
        """The head of the output: the log line, the title, the progress title."""
        from lninstallbase.output_sections import LOG_LINE_HEAD

        self.lines((f"{LOG_LINE_HEAD} {self.run_log.place()}", title, "", PROGRESS_TITLE))

    def finish(self, text: str) -> None:
        """The sections and the last line; a log append that fails here is said on the terminal only."""
        self.out.write(text)
        late = self.run_log.append(text)
        if late is not None:
            self.out.write("\n".join(("", *late.lines())) + "\n")
        self.run_log.close()

    def interrupted(self, raised: BaseException) -> None:
        """Write where the run was interrupted, then close the log; the caller raises *raised* again."""
        logger.error("installer interrupted — step=%s kind=%s why=run_interrupted", self.current_step,
                     type(raised).__name__)
        self.lines(interrupted_lines(self.current_step, raised))
        self.run_log.close()

    # ------------------------------------------------------------ the seam

    @contextmanager
    def active(self) -> Iterator["ProgressStream"]:
        """Make this the stream the seam functions write to, for the run inside the block."""
        token = _ACTIVE.set(self)
        try:
            yield self
        finally:
            _ACTIVE.reset(token)


_ACTIVE: ContextVar[Optional[ProgressStream]] = ContextVar("lncontext_installer_progress", default=None)


def step_began(where: str) -> None:
    """The step *where* starts — the name an interruption names."""
    stream = _ACTIVE.get()
    if stream is not None:
        stream.current_step = where


def step_ended(lines: Sequence[str]) -> None:
    """A step ended; its result line (or the mark line of its error) goes out now."""
    stream = _ACTIVE.get()
    if stream is not None:
        stream.lines(lines)
        if not stream.current_step.startswith(AFTER_STEP):
            stream.current_step = f"{AFTER_STEP} {stream.current_step}"


def wrote(where: str) -> None:
    """The step *where* wrote a file — recorded in order for the last line of a refused run."""
    stream = _ACTIVE.get()
    if stream is not None:
        stream.written.append(where)


def advanced(line: str) -> None:
    """A step that works in many units (a migration in batches) says each unit as it ends.

    The line is a progress line only: the step's result line still goes out once, through :func:`step_ended` or the
    sections."""
    stream = _ACTIVE.get()
    if stream is not None:
        stream.lines((line,))


def waiting(what: str, seconds: float) -> None:
    """Before a wait of up to *seconds* that may be long: one waiting line.

    The steps the design names (the old server's stop, the ready check) call it before each wait; the child runner
    calls it for a child whose time limit is at least :data:`ANNOUNCED_WAIT_SECONDS`."""
    stream = _ACTIVE.get()
    if stream is not None:
        stream.lines((waiting_line(what, seconds),))


__all__ = [
    "AFTER_STEP",
    "advanced",
    "ANNOUNCED_WAIT_SECONDS",
    "BEFORE_THE_FIRST_STEP",
    "INTERRUPTED_ACTION",
    "INTERRUPTED_HEAD",
    "PROGRESS_TITLE",
    "ProgressStream",
    "interrupted_lines",
    "step_began",
    "step_ended",
    "waiting",
    "waiting_line",
    "wrote",
]
