"""output_sections — the order of an installer run's output: results, then the manual, then the errors.

Both layers print what is made here, and the same text goes into the run log (:mod:`~lninstallbase.installer_log`):

1. the first line names the run log; the title and the progress lines follow, written as each step ends
   (:mod:`~lninstallbase.progress`) — they are not a section;
2. the **results** section — the lines of the steps that ended normally (``[same]``, ``[wrote]``, ``[skipped]``,
   ``[archived]`` and the like);
3. the **manual** section, under a title that says it is not a result of this run — what the next command is and what
   the agent does after the run (start again from a new terminal, ask for a credential file). It is printed whether
   or not the run had errors;
4. the **errors** section — every ``[failed]``, ``[different]`` and ``WARNING`` line with its cause and action lines
   (:mod:`~lninstallbase.problem_report`), or the one line :data:`NO_PROBLEMS_LINE`. A refusal of the project
   layer is a ``[failed]`` line too, with its cause and action, and its paragraph as detail lines;
5. the last line — how many error and warning lines there were by mark, their first words, whether the run was refused
   and what it had written by then, the exit code and the run log again.

So what stays last in the terminal is always the verdict. A step's line is in one section only: a step that failed or
differs is not also in the results.

Module boundary: this module only orders lines it is given; it decides no outcome and reads nothing.
"""

from __future__ import annotations

from typing import Sequence, Tuple

from lninstallbase.problem_report import MARK_DIFFERENT, MARK_FAILED, MARK_WARNING, Problem

RESULTS_TITLE = "== Results =="
MANUAL_TITLE = "== Manual — not a result of this run =="
ERRORS_TITLE = "== Errors and warnings =="
NO_PROBLEMS_LINE = "no errors or warnings"
LOG_LINE_HEAD = "installer log:"
SUMMARY_HEAD = "errors and warnings:"


REFUSED_BEFORE_WRITING = "refused before anything was written"
REFUSED_AFTER_WRITING = "refused after writing"


def refusal_words(written: Sequence[str]) -> str:
    """What the last line says of a refused run — read from the steps that wrote, never a fixed phrase."""
    if not written:
        return REFUSED_BEFORE_WRITING
    return f"{REFUSED_AFTER_WRITING}: {', '.join(written)} — check them with git status"


def summary_line(problems: Sequence[Problem], *, exit_code: int, log_place: str, refused: bool = False,
                 written: Sequence[str] = ()) -> str:
    """The run's last line."""
    counted = ((mark, sum(1 for one in problems if one.mark == mark))
               for mark in (MARK_FAILED, MARK_DIFFERENT, MARK_WARNING))
    counts = " · ".join(f"{mark} {count}" for mark, count in counted if count)
    names = " · ".join(one.name() for one in problems)
    refusal = f" · {refusal_words(written)}" if refused else ""
    return (f"{SUMMARY_HEAD} {len(problems)}" + (f" ({counts}): {names}" if problems else "") + refusal
            + f" · exit {exit_code} · log {log_place}")


def render_sections(*, log_place: str, results: Sequence[str], manual: Sequence[str],
                    problems: Sequence[Problem], exit_code: int, refused: bool = False,
                    written: Sequence[str] = ()) -> str:
    """The three sections and the last line, newline-terminated — what follows the progress lines (module doc)."""
    lines = ["", RESULTS_TITLE, *results, "", MANUAL_TITLE, *manual, "", ERRORS_TITLE]
    if not problems:
        lines.append(NO_PROBLEMS_LINE)
    for index, problem in enumerate(problems):
        if index:
            lines.append("")
        lines.extend(problem.lines())
    lines.extend(("", summary_line(problems, exit_code=exit_code, log_place=log_place, refused=refused,
                                   written=written)))
    return "\n".join(lines) + "\n"


def split_run_output(text: str) -> Tuple[str, str]:
    """A run's output read in its two parts: the head with the progress lines, and the sections from the
    results title on. An output without the results title (a run cut before its end) is all head."""
    marker = f"\n{RESULTS_TITLE}\n"
    index = text.find(marker)
    if index < 0:
        return text, ""
    return text[:index + 1], text[index + 1:]


def sections_of(text: str) -> str:
    """The sections part of a run's output — what follows the progress lines (:func:`split_run_output`)."""
    return split_run_output(text)[1]


__all__ = [
    "ERRORS_TITLE",
    "LOG_LINE_HEAD",
    "MANUAL_TITLE",
    "NO_PROBLEMS_LINE",
    "RESULTS_TITLE",
    "SUMMARY_HEAD",
    "REFUSED_AFTER_WRITING",
    "REFUSED_BEFORE_WRITING",
    "refusal_words",
    "render_sections",
    "sections_of",
    "split_run_output",
    "summary_line",
]
