"""Serialize a complete index file operation across processes.

The lock file is permanent. SQLite transactions do not protect the current
pointer, matrix files, or the lifetime of a ledger being replaced. Each caller
opens its own descriptor so separate objects and threads contend on flock too.
"""

from __future__ import annotations

import logging
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from lnportableio.file_lock import exclusive_file_lock
from lnsealedrecord.index_ledger import BUSY_WAIT_SECONDS

logger = logging.getLogger(__name__)


class IndexAccess:
    """One operation holds both the object mutex and the directory file lock."""

    def __init__(self, directory: Path) -> None:
        self._path = directory / "access.lock"
        self._mutex = threading.RLock()
        self._depth = 0

    @contextmanager
    def hold(self) -> Iterator[None]:
        with self._mutex:
            if self._depth:
                yield
                return
            # 플랫폼 백엔드는 file_lock 이 고르고, 대기 시한은
            # 장부의 busy 시한과 같은 값 — 같은 디렉터리를 두고 두 시한이
            # 다르면 어느 쪽이 먼저 포기하는지가 우연이 된다.
            with exclusive_file_lock(self._path, timeout=BUSY_WAIT_SECONDS):
                self._depth = 1
                try:
                    logger.debug("index access acquired — %s", self._path)
                    yield
                finally:
                    self._depth = 0


def is_index_corruption(failure: BaseException) -> bool:
    """Only SQLite corruption codes authorize replacement; never BUSY or I/O."""
    code = getattr(failure, "sqlite_errorcode", None)
    return isinstance(code, int) and (code & 0xff) in (
        sqlite3.SQLITE_CORRUPT, sqlite3.SQLITE_NOTADB
    )
