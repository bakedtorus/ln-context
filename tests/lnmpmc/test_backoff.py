"""The one retry interval calculation: its interval sequence, its stop and its relation rules."""

import ast
import math
from pathlib import Path

import pytest

from lnmpmc import BackoffBounds
from lnmpmc.backoff import next_wait


def test_the_wait_doubles_from_initial_and_stops_growing_at_max():
    bounds = BackoffBounds(0.1, 0.5, math.inf)
    assert [next_wait(bounds, attempt, 0.0) for attempt in range(1, 7)] == [0.1, 0.2, 0.4, 0.5, 0.5, 0.5]


def test_the_ledger_contention_defaults_reach_their_cap_and_stop_inside_the_deadline():
    bounds = BackoffBounds(0.1, 5.0, 45.0)
    elapsed, waits = 0.0, []
    for attempt in range(1, 100):
        wait = next_wait(bounds, attempt, elapsed)
        if wait is None:
            break
        waits.append(wait)
        elapsed += wait
    assert waits[:7] == pytest.approx([0.1, 0.2, 0.4, 0.8, 1.6, 3.2, 5.0])
    assert set(waits[7:]) == {5.0}
    assert elapsed < 45.0 and 45.0 - elapsed <= 5.0


def test_stop_when_the_remaining_deadline_is_not_greater_than_the_next_wait():
    bounds = BackoffBounds(1.0, 4.0, 10.0)
    assert next_wait(bounds, 1, 8.9) == 1.0
    assert next_wait(bounds, 1, 9.0) is None  # remaining 1.0 is not greater than the wait 1.0
    assert next_wait(bounds, 3, 5.9) == 4.0
    assert next_wait(bounds, 3, 6.0) is None
    assert next_wait(bounds, 1, 30.0) is None  # an attempt that overran the deadline


def test_a_constant_interval_without_a_deadline_never_stops():
    bounds = BackoffBounds(1.5, 1.5, math.inf)
    assert {next_wait(bounds, attempt, 1e9) for attempt in (1, 2, 50, 10_000)} == {1.5}
    assert next_wait(BackoffBounds(0.0, 0.0, math.inf), 3, 0.0) == 0.0


def test_a_huge_attempt_number_is_capped_not_overflowed():
    assert next_wait(BackoffBounds(0.25, 4.0, math.inf), 10**9, 0.0) == 4.0


@pytest.mark.parametrize(("initial", "maximum", "deadline", "words"), [
    (2.0, 1.0, 10.0, "backoff_max 1.0 must be at least backoff_initial 2.0"),
    (2.0, 4.0, 1.0, "deadline 1.0 must be at least backoff_initial 2.0"),
    (-0.1, 1.0, 10.0, "backoff_initial must be a finite non-negative"),
    (math.inf, math.inf, math.inf, "backoff_initial must be a finite"),
    (math.nan, 1.0, 10.0, "backoff_initial must be a finite"),
    (0.1, math.inf, 10.0, "backoff_max must be a finite"),
    (0.1, 1.0, math.nan, "deadline must be a number"),
    (True, 1.0, 10.0, "backoff_initial must be a finite"),
    ("0.1", 1.0, 10.0, "backoff_initial must be a finite"),
])
def test_a_broken_relationship_is_refused(initial, maximum, deadline, words):
    with pytest.raises(ValueError, match=words):
        BackoffBounds(initial, maximum, deadline)


def test_the_relationship_edges_are_accepted():
    BackoffBounds(1.0, 1.0, 1.0)
    BackoffBounds(0.0, 0.0, 0.0)
    assert next_wait(BackoffBounds(1.0, 1.0, 1.0), 1, 0.0) is None


@pytest.mark.parametrize(("attempt", "elapsed"), [(0, 0.0), (-1, 0.0), (1.0, 0.0), (True, 0.0),
                                                  (1, -0.1), (1, math.nan), (1, math.inf)])
def test_unreadable_attempts_and_elapsed_times_are_refused(attempt, elapsed):
    with pytest.raises(ValueError):
        next_wait(BackoffBounds(0.1, 1.0, 10.0), attempt, elapsed)


def test_bounds_are_required():
    with pytest.raises(TypeError):
        next_wait((0.1, 1.0, 10.0), 1, 0.0)  # type: ignore[arg-type]


def test_the_module_reads_no_clock_sleeps_never_and_reads_no_settings():
    tree = ast.parse((Path(__file__).resolve().parents[2] / "src/lnmpmc/backoff.py").read_text(encoding="utf-8"))
    imported = {alias.name.split(".")[0] for node in ast.walk(tree) if isinstance(node, ast.Import)
                for alias in node.names}
    imported |= {(node.module or "").split(".")[0] for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
    assert imported <= {"__future__", "math", "dataclasses"}
