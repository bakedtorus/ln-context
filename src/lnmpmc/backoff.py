"""The one retry interval calculation.

Every site that retries — the pipe tools resend, the approval answer retry,
the session restart interval, the delivery retry and the ledger write lock contention — asks this module
for its next wait. A :class:`BackoffBounds` holds the first wait, the cap on one wait and the total
deadline; :func:`next_wait` answers, from the number of attempts made and the time elapsed since the
first one, the wait before the next attempt or ``None`` (stop).

The wait starts at ``initial``, doubles after each attempt and stops growing at ``max``. When the time
left before ``deadline`` is not longer than that wait, the answer is stop. A constant interval is
``initial == max``; a site whose retries another rule ends (an attempt count, a crash loop verdict) uses
``deadline = math.inf``.

The relationship of the three values (finite ``initial >= 0``, finite ``max >= initial``,
``deadline >= initial``) is checked here and nowhere else. This module reads no clock, never sleeps
and reads no settings: the caller measures the elapsed time and does the waiting.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

# 2 ** 1000 already exceeds any finite cap; a larger exponent would overflow the float.
_MAX_DOUBLINGS = 1000


def _seconds(value: object) -> bool:
    return not isinstance(value, bool) and isinstance(value, (int, float)) and not math.isnan(value)


@dataclass(frozen=True)
class BackoffBounds:
    """The first wait, the cap on one wait and the total deadline, all in seconds.

    A violated relationship raises ``ValueError`` with the broken rule as a sentence; the settings load
    turns it into a settings error before anything retries.
    """

    initial: float
    max: float
    deadline: float

    def __post_init__(self) -> None:
        if not _seconds(self.initial) or not math.isfinite(self.initial) or self.initial < 0:
            raise ValueError(f"backoff_initial must be a finite non-negative number of seconds, not {self.initial!r}")
        if not _seconds(self.max) or not math.isfinite(self.max):
            raise ValueError(f"backoff_max must be a finite number of seconds, not {self.max!r}")
        if not _seconds(self.deadline):
            raise ValueError(f"deadline must be a number of seconds, not {self.deadline!r}")
        if self.max < self.initial:
            raise ValueError(f"backoff_max {self.max!r} must be at least backoff_initial {self.initial!r}")
        if self.deadline < self.initial:
            raise ValueError(f"deadline {self.deadline!r} must be at least backoff_initial {self.initial!r}")


def next_wait(bounds: BackoffBounds, attempt: int, elapsed: float) -> float | None:
    """The wait before attempt ``attempt + 1``, or ``None`` when the retry must stop.

    *attempt* is the number of attempts already made (1 after the first failure); *elapsed* is the time
    since the first attempt began. The wait is ``min(initial * 2 ** (attempt - 1), max)``; it is ``None``
    when ``deadline - elapsed`` is not greater than that wait.
    """
    if not isinstance(bounds, BackoffBounds):
        raise TypeError("BackoffBounds required")
    if type(attempt) is not int or attempt < 1:
        raise ValueError(f"attempt must be a positive integer, not {attempt!r}")
    if not _seconds(elapsed) or not math.isfinite(elapsed) or elapsed < 0:
        raise ValueError(f"elapsed must be a finite non-negative number of seconds, not {elapsed!r}")
    wait = min(bounds.initial * 2.0 ** min(attempt - 1, _MAX_DOUBLINGS), bounds.max)
    if bounds.deadline - elapsed <= wait:
        return None
    return float(wait)


__all__ = ["BackoffBounds", "next_wait"]
