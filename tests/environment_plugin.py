"""Environment separation of the test tree — the pytest side of the design.

Two ways to say "this holds only in some environment", both read the one vocabulary in
``environment_requirements``:

* the marker ``@pytest.mark.environment(<name>…, reason="…")`` on a test, a class or a module (``pytestmark``) —
  at collection the plugin turns it into a skip where a named requirement does not hold;
* :func:`skip_unless` (``<name>…, reason="…"``) for a module whose imports need the environment, or a fixture or
  test body whose need depends on a parameter — it skips in place, at module level too.

A name outside the vocabulary or an empty reason is a usage error that stops the run and names the place. Every
environment skip carries ``environment: needs <name> (<description>) — <reason>``, and the run's summary counts
them per name and says which requirements hold here, so a run on another machine shows what it left out and why.

``tests/conftest.py`` loads this plugin; leaving it out leaves the markers unapplied and the rest of the tree as it
is.
"""

from __future__ import annotations

import logging
from collections import Counter
from typing import Dict, Iterable, List, Sequence, Set

import pytest

import environment_requirements as vocabulary

logger = logging.getLogger("tests.environment_plugin")

MARKER = "environment"
SKIP_PREFIX = "environment: needs "

_MARKED: pytest.StashKey[Set[str]] = pytest.StashKey()
_COUNTS: pytest.StashKey[Counter] = pytest.StashKey()


def _checked(names: Sequence[object], reason: object, where: str) -> List[str]:
    if not names:
        raise pytest.UsageError(f"{where}: the environment requirement names no environment")
    checked: List[str] = []
    for name in names:
        if not isinstance(name, str):
            raise pytest.UsageError(f"{where}: an environment name must be a string, got {name!r}")
        try:
            vocabulary.requirement(name)
        except vocabulary.UnknownRequirement as unknown:
            raise pytest.UsageError(f"{where}: {unknown}") from None
        checked.append(name)
    if not isinstance(reason, str) or not reason.strip():
        raise pytest.UsageError(f"{where}: the environment requirement {checked} gives no reason")
    return checked


def _requirement_name(skip_reason: str) -> str:
    return skip_reason[len(SKIP_PREFIX):].split(" ", 1)[0]


def skip_unless(*names: str, reason: str) -> None:
    """Skip the calling module, fixture or test unless every named requirement holds here.

    The skip is reported at the caller's line, not this one, so a ``-rs`` summary names the module it left out.

    """
    __tracebackhide__ = True
    checked = _checked(names, reason, "skip_unless")
    unmet = vocabulary.first_unmet(checked)
    if unmet is not None:
        pytest.skip(vocabulary.skip_text(unmet, reason), allow_module_level=True)


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line(
        "markers",
        f"{MARKER}(*names, reason): run only where every named requirement of tests/environment_requirements.py "
        "holds; elsewhere skip with that name and reason",
    )
    config.stash[_MARKED] = set()
    config.stash[_COUNTS] = Counter()
    _SKIPPED_MODULES.clear()
    _SKIPPED_IN_PLACE.clear()


def pytest_collection_modifyitems(config: pytest.Config, items: Iterable[pytest.Item]) -> None:
    marked = config.stash[_MARKED]
    counts = config.stash[_COUNTS]
    for item in items:
        for mark in item.iter_markers(name=MARKER):
            names = _checked(mark.args, mark.kwargs.get("reason"), item.nodeid)
            unmet = vocabulary.first_unmet(names)
            if unmet is None:
                continue
            item.add_marker(pytest.mark.skip(reason=vocabulary.skip_text(unmet, str(mark.kwargs["reason"]))))
            marked.add(item.nodeid)
            counts[unmet.name] += 1
            logger.debug("environment skip — test=%s needs=%s", item.nodeid, unmet.name)
            break


def _environment_reason(report: pytest.TestReport | pytest.CollectReport) -> str:
    """The environment skip reason of a skipped report, or "" when the skip is not an environment skip."""
    if not report.skipped:
        return ""
    longrepr = report.longrepr
    reason = str(longrepr[2]) if isinstance(longrepr, tuple) and len(longrepr) == 3 else str(longrepr)
    reason = reason.removeprefix("Skipped: ")
    return reason if reason.startswith(SKIP_PREFIX) else ""


def pytest_collectreport(report: pytest.CollectReport) -> None:
    reason = _environment_reason(report)
    if reason:
        _SKIPPED_MODULES.append(_requirement_name(reason))


def pytest_runtest_logreport(report: pytest.TestReport) -> None:
    reason = _environment_reason(report)
    if reason:
        _SKIPPED_IN_PLACE.append((report.nodeid, _requirement_name(reason)))


# Collect and run reports reach these hooks without the config; the lists are emptied when a session configures.
_SKIPPED_MODULES: List[str] = []
_SKIPPED_IN_PLACE: List[tuple] = []


def _summary_counts(config: pytest.Config) -> Dict[str, int]:
    counts: Counter = Counter(config.stash.get(_COUNTS, Counter()))
    marked = config.stash.get(_MARKED, set())
    for nodeid, name in _SKIPPED_IN_PLACE:
        if nodeid not in marked:
            counts[name] += 1
    for name in _SKIPPED_MODULES:
        counts[f"{name} (module)"] += 1
    return dict(counts)


def pytest_terminal_summary(terminalreporter: pytest.TerminalReporter, config: pytest.Config) -> None:
    counts = _summary_counts(config)
    held = [name for name in sorted(vocabulary.REQUIREMENTS) if vocabulary.holds(name)]
    left = ", ".join(f"{name} {counts[name]}" for name in sorted(counts)) or "none"
    terminalreporter.write_line(f"environment skips: {left}")
    terminalreporter.write_line(
        f"environment here: {vocabulary.this_platform()}; holds: {', '.join(held) or 'nothing'}")


__all__ = ["MARKER", "SKIP_PREFIX", "skip_unless"]
