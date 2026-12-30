"""A thread's failure carried into the test with the call it was raised at.

A test that runs its work in threads and collects their exceptions in a list loses where each was raised: the
assertion shows ``PermissionError(13, 'Permission denied')`` and nothing else. :class:`ThreadFailures`
keeps the whole ``traceback.format_exception`` text of every exception it records, and :meth:`ThreadFailures.report`
is the failure message, so a failure that happens once leaves its raising call in the raw record.
"""

from __future__ import annotations

import threading
import traceback
from typing import List, Tuple


class ThreadFailures:
    """Exceptions threads raised, each with its full traceback text; safe to record from many threads."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._recorded: List[Tuple[BaseException, str]] = []

    def record(self, failed: BaseException) -> None:
        """Keep *failed* with its traceback; call it inside the thread's ``except`` block."""
        text = "".join(traceback.format_exception(type(failed), failed, failed.__traceback__))
        with self._lock:
            self._recorded.append((failed, f"[{threading.current_thread().name}] {text}"))

    @property
    def exceptions(self) -> List[BaseException]:
        with self._lock:
            return [failed for failed, _ in self._recorded]

    def report(self) -> str:
        """Every recorded traceback, in the order recorded — the message for ``assert not failures.exceptions``."""
        with self._lock:
            return "\n".join(text for _, text in self._recorded)


__all__ = ["ThreadFailures"]
