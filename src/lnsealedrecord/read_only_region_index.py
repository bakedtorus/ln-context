"""read_only_region_index — another project's disk index, read without writing a byte.

A project reading another project's records may search its index but must not write to it: no
directory, lock file, ledger schema, routing epoch, rebuild or recovery. This index is a :class:`DiskRegionIndex` whose
reads follow the read order of the design — the pointer file names the current pair, the ledger opens ``mode=ro`` and
the matrix maps read-only — and whose every write refuses loudly. It takes no lock: a ledger row only ever points at a
matrix row that was appended and synced before that row's transaction committed, so a reader sees a consistent prefix
while the owner keeps writing.

Module boundary: this module depends on :mod:`lnsealedrecord.disk_region_index` and nothing depends on
it inside the package — the owner's own index never imports it.
"""

from __future__ import annotations

import logging
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator, NoReturn, Optional

from lnsealedrecord.disk_region_index import DiskRegionIndex
from lnsealedrecord.index_layout import IndexLayout
from lnsealedrecord.index_ledger import IndexLedger, IndexLedgerBroken
from lnsealedrecord.routing_policy import RoutingPolicy

logger = logging.getLogger(__name__)


class IndexAbsent(LookupError):
    """There is no index of this generation at the place — nothing was created there."""

    def __init__(self, directory: Path, detail: str) -> None:
        super().__init__(detail)
        self.directory = directory
        self.detail = detail


class IndexUnreadable(RuntimeError):
    """The index is there but cannot be read as this generation — a broken or foreign ledger."""

    def __init__(self, directory: Path, detail: str) -> None:
        super().__init__(detail)
        self.directory = directory
        self.detail = detail


class _NoAccess:
    """The owner's per-operation lock is not taken by a reader (module doc)."""

    @contextmanager
    def hold(self) -> Iterator[None]:
        yield


class ReadOnlyRegionIndex(DiskRegionIndex):
    """A :class:`DiskRegionIndex` over another project's directory that reads and never writes."""

    def __init__(self, layout: IndexLayout, policy: RoutingPolicy) -> None:  # noqa: D107 — see open
        # The parent's constructor prepares the directory (a write); this one only sets the reading state.
        self._layout = layout
        self._policy = policy
        self._access = _NoAccess()  # type: ignore[assignment]
        self._lock = threading.Lock()
        self._pair = -1
        self._ledger = None
        self._matrix = None
        self._epoch = None
        self._rebuild_wanted = False
        self._closed = False

    @classmethod
    def open(cls, layout: IndexLayout, policy: RoutingPolicy) -> "ReadOnlyRegionIndex":
        """Open the index at *layout* read-only; :class:`IndexAbsent` or :class:`IndexUnreadable` when it cannot be."""
        directory = layout.directory()
        if not directory.is_dir():
            raise IndexAbsent(directory, f"no index of generation {layout.generation()!r} at {directory}")
        try:
            pair = layout.current_pair()
        except (OSError, ValueError) as broken:
            raise IndexUnreadable(directory, f"the pair pointer of {directory} cannot be read: {broken}") from broken
        ledger = layout.ledger_path(pair)
        if not ledger.is_file():
            raise IndexAbsent(directory, f"the index at {directory} has no ledger for its current pair ({ledger.name})")
        index = cls(layout, policy)
        try:
            index._ledger_now()
        except (IndexLedgerBroken, sqlite3.Error) as broken:
            index.close()
            raise IndexUnreadable(directory, f"the index ledger {ledger} cannot be read: {broken}") from broken
        logger.info("read-only index opened — %s (pair %d)", directory, pair)
        return index

    # ------------------------------------------------------------ reading

    def _adopt(self, pair: int) -> None:
        if self._matrix is not None:
            self._matrix.close()
        if self._ledger is not None:
            self._ledger.close_all()
        self._matrix = None
        self._ledger = None
        self._epoch = None
        self._pair = pair
        ledger = IndexLedger(self._layout.ledger_path(pair), self._layout.generation(), read_only=True)
        try:
            ledger.check_generation()
        except BaseException:
            ledger.close()
            raise
        self._ledger = ledger

    def _recover(self, broken: sqlite3.DatabaseError) -> NoReturn:
        # The owner recovers its index; a reader only says what it found.
        raise IndexUnreadable(self._layout.directory(), f"the index ledger is corrupt: {broken}")

    def changed_while_read(self) -> Optional[str]:
        """What moved under the ledger's snapshot opening; None when the answer stands."""
        ledger = self._ledger
        return None if ledger is None else ledger.changed_while_read()

    def close(self) -> None:
        with self._lock:
            self._closed = True
            if self._ledger is not None:
                self._ledger.close_all()
            if self._matrix is not None:
                self._matrix.close()

    # ------------------------------------------------------------ writing refuses

    def _refuse(self, operation: str) -> NoReturn:
        raise PermissionError(f"{operation} on a read-only index ({self._layout.directory()})")

    def admit(self, *args: Any, **kwargs: Any) -> Any:
        self._refuse("admit")

    def retract(self, item_no: int) -> None:
        self._refuse("retract")

    def train(self) -> bool:
        self._refuse("train")

    def rebuild(self) -> bool:
        self._refuse("rebuild")

    def finish_recovery(self, expected: int) -> bool:
        self._refuse("finish_recovery")


__all__ = ["IndexAbsent", "IndexUnreadable", "ReadOnlyRegionIndex"]
