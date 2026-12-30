"""sqlite_read_only — open another process's SQLite file for one read without writing a file there.

``mode=ro`` alone still makes sqlite create the WAL index files (``-wal``, ``-shm``) beside a WAL database whose owner has
closed it, and leaves them behind; in a directory this account cannot write, that opening fails. ``immutable=1``
creates nothing, but it does not read the WAL, so it is only right while no ``-wal`` stands. So an opening takes
``immutable=1`` when the ``-wal`` is absent and ``mode=ro`` otherwise (the ``-shm`` already stands then, and nothing new
is made; a ``mode=ro`` read writes SQLite's read marks into that ``-shm``, which the design allows). An immutable read cannot see an owner that starts writing in the middle of it; :meth:`ReadOnlyOpening.changed`
says, after the read, whether the file moved since it was opened, and the caller throws the answer away when it did.

On Windows the file's (size, mtime) misses about a third of an owner's writes (NTFS moves mtime in
about 2 ms steps), so an immutable opening there first holds SQLite's SHARED bytes in shared mode on its own handle
(:mod:`lnportableio.sqlite_shared_byte_lock`) and keeps them until :meth:`ReadOnlyOpening.release`.
While they are held an owner that writes and closes cannot checkpoint or delete its ``-wal``, so the write shows as
the ``-wal`` :meth:`ReadOnlyOpening.changed` looks for; a lock the owner refuses says the owner is writing. POSIX
keeps (size, mtime) alone: an fcntl lock there would drop this process's own sqlite locks on the file, and the mtime
moved on every write measured.

There is no other way to open here: a connection is held for one read and closed, never kept to watch
another process's file — that watch is what made the files above, and its last consumer is gone.
Every read-only opening of an lnctx store goes through this module; :func:`read_read_only` is the
one-read form — it reads again once when the owner wrote meanwhile and says so loudly when the file moved twice.
A caller of :func:`open_read_only` asks :meth:`ReadOnlyOpening.changed` after its read and then calls
:meth:`ReadOnlyOpening.release`.
The path goes into the URI escaped (:meth:`pathlib.Path.as_uri`), so a ``?`` or ``#`` in it stays part of the path.

Module boundary: the standard library and, on win32 only, :mod:`lnportableio.sqlite_shared_byte_lock`;
callers pass the path and read the opening's verdict.
"""

from __future__ import annotations

import logging
import sqlite3
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Callable, Optional, Tuple, TypeVar

if TYPE_CHECKING:
    from lnportableio.sqlite_shared_byte_lock import SharedByteLock

logger = logging.getLogger(__name__)

WAL_SUFFIX = "-wal"
# How many times :func:`read_read_only` reads when the owner keeps writing under it.
READ_ATTEMPTS = 2

T = TypeVar("T")


class ReadMovedWhileRead(RuntimeError):
    """The file moved under every attempt of :func:`read_read_only` — no answer was kept."""

    def __init__(self, path: Path, moved: str, attempts: int) -> None:
        super().__init__(f"{path} moved under each of {attempts} reads — {moved}; read it again when its owner is quiet")
        self.path = path
        self.moved = moved


@dataclass(frozen=True)
class ReadOnlyOpening:
    """How a read-only connection was opened, and what the file was at that moment."""

    path: Path
    immutable: bool
    size: int
    mtime_ns: int
    # Windows only: SQLite's SHARED bytes held for the read; None on POSIX and for a mode=ro opening.
    guard: Optional["SharedByteLock"] = field(default=None, compare=False, repr=False)

    def changed(self) -> Optional[str]:
        """``None`` when an immutable read still stands on the file it opened; else what moved (always ``None`` for
        a ``mode=ro`` opening, which reads the WAL itself). Asked before :meth:`release` (module doc)."""
        if not self.immutable:
            return None
        if self.guard is not None:
            if self.guard.refusal is not None:
                return self.guard.refusal
            if self.guard.released:
                logger.warning("read-only verdict asked after the shared bytes were let go — %s; only (size, mtime) "
                               "stand behind it why=verdict_after_release", self.path)
        wal = Path(f"{self.path}{WAL_SUFFIX}")
        if wal.exists():
            return f"{wal.name} appeared while {self.path} was read — its owner started writing"
        try:
            now = self.path.stat()
        except OSError as gone:
            return f"{self.path} could not be looked at again after the read: {gone}"
        if (now.st_size, now.st_mtime_ns) != (self.size, self.mtime_ns):
            return f"{self.path} changed while it was read — its owner wrote"
        return None

    def release(self) -> None:
        """Let go of what the opening holds beside the connection (the Windows shared bytes); a second call and a
        POSIX opening do nothing."""
        if self.guard is not None:
            self.guard.release()


def _hold_owner_close(path: Path) -> Optional["SharedByteLock"]:
    """On win32 the shared bytes of *path* (module doc); None elsewhere."""
    if sys.platform != "win32":
        return None
    from lnportableio.sqlite_shared_byte_lock import hold_shared_bytes

    return hold_shared_bytes(path)


def open_read_only(path: Path, *, busy_seconds: float = 5.0) -> Tuple[sqlite3.Connection, ReadOnlyOpening]:
    """A read-only connection to *path* and how it was opened (module doc). Raises what sqlite or the OS raise.

    The caller closes the connection, asks :meth:`ReadOnlyOpening.changed` and then calls
    :meth:`ReadOnlyOpening.release`.
    """
    path = Path(path)
    guard = _hold_owner_close(path)
    try:
        stat = path.stat()
        immutable = not Path(f"{path}{WAL_SUFFIX}").exists()
        if guard is not None and not immutable:
            guard.release()  # a mode=ro opening reads the WAL itself and needs no guard
            guard = None
        query = "mode=ro&immutable=1" if immutable else "mode=ro"
        connection = sqlite3.connect(f"{path.absolute().as_uri()}?{query}", uri=True, timeout=busy_seconds,
                                     check_same_thread=False)
    except BaseException:
        if guard is not None:
            guard.release()
        raise
    logger.debug("read-only opening — %s (%s%s)", path, query,
                 "" if guard is None else f", shared bytes {'held' if guard.held else 'refused'}")
    return connection, ReadOnlyOpening(path, immutable, stat.st_size, stat.st_mtime_ns, guard)


def read_read_only(path: Path, read: Callable[[sqlite3.Connection], T], *, busy_seconds: float = 5.0) -> T:
    """*read* on a read-only connection to *path*, closed after.

    When the owner wrote while *read* ran, the answer is thrown away and *read* runs again on a new opening, up to
    :data:`READ_ATTEMPTS` times; then :class:`ReadMovedWhileRead`. What sqlite, the OS or *read* raise goes through.
    """
    moved = ""
    for attempt in range(1, READ_ATTEMPTS + 1):
        connection, opening = open_read_only(path, busy_seconds=busy_seconds)
        try:
            try:
                answer = read(connection)
            finally:
                connection.close()
            moved = opening.changed() or ""
        finally:
            opening.release()
        if not moved:
            return answer
        logger.warning("read-only read thrown away — %s (attempt %d of %d)", moved, attempt, READ_ATTEMPTS)
    logger.error("read-only read gave up — %s moved under %d reads why=read_moved", path, READ_ATTEMPTS)
    raise ReadMovedWhileRead(Path(path), moved, READ_ATTEMPTS)


__all__ = ["READ_ATTEMPTS", "ReadMovedWhileRead", "ReadOnlyOpening", "WAL_SUFFIX", "open_read_only",
           "read_read_only"]
