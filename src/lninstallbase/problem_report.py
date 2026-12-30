"""problem_report — the one output function of the installer's error and warning lines.

Every ``[failed]``, ``[different]`` and ``WARNING`` line of both installer layers is made here, by
:func:`problem_lines`, and nowhere else. The function takes the cause and the action as required arguments and
refuses a blank one, so a line that says only «something went wrong» cannot be written:

* the **cause** line says what is off — the expected and the actual value, the command that failed with its exit code
  and the first stderr line, and so on. When the installer cannot tell the cause (an OS command failed for a reason
  it does not know), the cause line carries the command, its exit code and its stderr as they came, and the action
  line points at the run log;
* the **action** line says what to do next in a form that can be carried out — the command to run again with its
  arguments, what to ask the person when their consent is needed, and for a ``[different]`` value the person set,
  not to delete it and what to check.

The reader of these lines is the agent that ran the installer: the lines are made so that the
agent can act on them without asking the person to copy the output anywhere.

A structure test (``tests/installer/test_problem_lines_structure.py``) reads every string literal of the installer
package and refuses a ``[failed]``·``[different]``·``WARNING`` line made anywhere but in this module.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Tuple

MARK_FAILED = "[failed]"
MARK_DIFFERENT = "[different]"
MARK_WARNING = "WARNING:"
PROBLEM_MARKS: Tuple[str, ...] = (MARK_FAILED, MARK_DIFFERENT, MARK_WARNING)

CAUSE_LABEL = "cause:"
ACTION_LABEL = "action:"
PROBLEM_INDENT = "    "


def problem_lines(
    mark: str, subject: str, *, cause: str, action: str, detail: Tuple[str, ...] = (),
) -> Tuple[str, ...]:
    """The lines of one error or warning — the mark line, its cause line, its action line, then *detail*.

    *mark* is one of :data:`PROBLEM_MARKS`; *subject* follows it on the first line («<where> — <what happened>»).
    A blank *subject*, *cause* or *action* is refused with :class:`ValueError`: the line cannot be written without
    them.
    """
    if mark not in PROBLEM_MARKS:
        raise ValueError(f"an installer problem line takes one of {PROBLEM_MARKS}, not {mark!r}")
    for name, value in (("subject", subject), ("cause", cause), ("action", action)):
        if not value or not value.strip():
            raise ValueError(f"an installer {mark} line needs a {name} — {subject!r} was given an empty {name}")
    return (
        f"{mark} {subject}",
        f"{PROBLEM_INDENT}{CAUSE_LABEL} {cause}",
        f"{PROBLEM_INDENT}{ACTION_LABEL} {action}",
        *(f"{PROBLEM_INDENT}{line}" for line in detail),
    )


@dataclass(frozen=True)
class Problem:
    """One error or warning of an installer run — what :func:`problem_lines` prints, kept as a value.

    *fails_the_run* says whether it makes the installer's exit code non-zero. A ``[failed]`` always does; a
    ``[different]`` is a state, not a failure (the installer's exit code says «ran»); a ``WARNING`` does when the
    layer that raised it says so (an unresolved profile migration).
    """

    mark: str
    subject: str
    cause: str
    action: str
    detail: Tuple[str, ...] = ()
    fails_the_run: bool = False

    def __post_init__(self) -> None:
        self.lines()  # refuses a blank subject, cause or action, or an unknown mark
        if self.mark == MARK_FAILED and not self.fails_the_run:
            object.__setattr__(self, "fails_the_run", True)

    @classmethod
    def failed(cls, subject: str, *, cause: str, action: str, detail: Tuple[str, ...] = ()) -> "Problem":
        return cls(MARK_FAILED, subject, cause, action, detail, True)

    @classmethod
    def different(cls, subject: str, *, cause: str, action: str, detail: Tuple[str, ...] = ()) -> "Problem":
        return cls(MARK_DIFFERENT, subject, cause, action, detail, False)

    @classmethod
    def warning(cls, subject: str, *, cause: str, action: str, detail: Tuple[str, ...] = (),
                fails_the_run: bool = False) -> "Problem":
        return cls(MARK_WARNING, subject, cause, action, detail, fails_the_run)

    def lines(self) -> Tuple[str, ...]:
        return problem_lines(self.mark, self.subject, cause=self.cause, action=self.action, detail=self.detail)

    def name(self) -> str:
        """The first words of the mark line — the mark and the place, for the run's last line."""
        return f"{self.mark} {self.subject.split(' — ', 1)[0]}"


__all__ = [
    "ACTION_LABEL",
    "CAUSE_LABEL",
    "MARK_DIFFERENT",
    "MARK_FAILED",
    "MARK_WARNING",
    "PROBLEM_INDENT",
    "PROBLEM_MARKS",
    "Problem",
    "problem_lines",
]
