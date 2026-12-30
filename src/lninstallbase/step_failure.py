"""step_failure — the words of one installer step that raised.

Both installer layers contain each step's exception in that step: the step's result becomes one [failed] line and the
next step runs. What that line says about the exception is decided here, once, for both layers: a configuration file
that could not be parsed (:class:`~lninstallbase.config_reading.ConfigUnreadable`) is «the config could not be
read», and every other exception is reported by its kind and its text. Giving the config words to any other exception
is the misattribution the design found. A child process that did not finish in its time limit
(:class:`~lninstallbase.child_process.ChildTimedOut`) has its own cause and action: «<command> did
not finish in <N> s», and run that command by hand to see what it waits for.
"""

from __future__ import annotations

from lninstallbase.child_process import ChildTimedOut, timed_out_action
from lninstallbase.config_reading import CONFIG_UNREADABLE_WORDS, ConfigUnreadable

# The log's reason for a step that raised, by what it raised.
WHY_CONFIG_UNREADABLE = "config_unreadable"
WHY_STEP_RAISED = "layer_raised"


def step_failure_detail(raised: Exception) -> str:
    """What the [failed] line of a step that raised *raised* says after «<step> failed — »."""
    if isinstance(raised, ConfigUnreadable):
        return f"{CONFIG_UNREADABLE_WORDS}: {raised}"
    return f"{type(raised).__name__}: {raised}"


def step_failure_why(raised: Exception) -> str:
    """The ``why=`` of the error log line of a step that raised *raised*."""
    return WHY_CONFIG_UNREADABLE if isinstance(raised, ConfigUnreadable) else WHY_STEP_RAISED


def step_failure_cause(where: str, raised: Exception) -> str:
    """The cause line of a step *where* that raised *raised*."""
    if isinstance(raised, ChildTimedOut):
        return str(raised)
    return f"{where} raised {type(raised).__name__}: {raised}"


def step_failure_action(raised: Exception, otherwise: str) -> str:
    """The action line of a step that raised *raised* — *otherwise* unless a child timed out."""
    if isinstance(raised, ChildTimedOut):
        return timed_out_action(raised)
    return otherwise
