"""Connection- and lifetime-bound composition token.

Only the broker transaction context commits. Stores execute statements through
the token with their own expected connection. Values produced inside the context
are provisional until that context exits successfully.

:func:`read_transaction` issues the same token over a read snapshot that never commits: a
reader on a read-only connection composes the same store reads through it, and the snapshot is rolled back
when the context ends. No broker is involved, so nothing is written to open it.
"""

from __future__ import annotations

import logging
import sqlite3
import threading
import uuid
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from typing import Any

from lnmpmc.values import BrokerRefusal

logger = logging.getLogger(__name__)


class BrokerTransaction:
    """A live token, not a reusable connection wrapper or a commit permission."""

    def __init__(self, connection: sqlite3.Connection, authority: object) -> None:
        self._connection = connection
        self._authority = authority
        self._thread = threading.get_ident()
        self.transaction_id = uuid.uuid4().hex
        self._marker = "mpmc_tx_" + self.transaction_id
        self._active = True
        self._failed = False
        if not connection.in_transaction:
            raise BrokerRefusal("transaction_mismatch")
        connection.execute(f"SAVEPOINT {self._marker}")

    def validate(self, connection: sqlite3.Connection, authority: object | None = None) -> None:
        if (not self._active or connection is not self._connection
                or threading.get_ident() != self._thread
                or (authority is not None and authority is not self._authority)):
            raise BrokerRefusal("transaction_mismatch")
        if self._failed:
            raise BrokerRefusal("transaction_aborted")
        try:
            if not connection.in_transaction:
                raise BrokerRefusal("transaction_mismatch")
            # in_transaction alone misses COMMIT followed by a new BEGIN. The
            # marker survives only in the exact transaction which issued us.
            connection.execute(f"RELEASE SAVEPOINT {self._marker}")
            connection.execute(f"SAVEPOINT {self._marker}")
        except sqlite3.Error as failed:
            self._failed = True
            raise BrokerRefusal("transaction_mismatch") from failed

    def execute(
        self, connection: sqlite3.Connection, statement: str, parameters: Sequence[Any] = (),
    ) -> sqlite3.Cursor:
        """Execute a store statement; errors poison the entire composition.

        Transaction SQL is not part of this interface. The connection is supplied
        by the store, so accidentally composing another store cannot redirect it.
        """
        self.validate(connection)
        try:
            # Store statements are internal SQL, not arbitrary user programs.
            # A single-statement API also excludes executescript's implicit commit.
            operation = statement.lstrip().split(None, 1)[0].upper() if statement.strip() else ""
            if operation not in {"SELECT", "INSERT", "UPDATE", "DELETE", "CREATE", "ALTER", "DROP"}:
                raise BrokerRefusal("transaction_statement_refused")
            return connection.execute(statement, parameters)
        except BaseException:
            self._failed = True
            raise

    def abort(self) -> None:
        """A caught operation failure must not allow the rest to commit."""
        if threading.get_ident() != self._thread:
            raise BrokerRefusal("transaction_mismatch")
        self._failed = True

    def finish(self) -> None:
        """End token lifetime on commit, rollback, or failed commit."""
        self._active = False


@contextmanager
def read_transaction(connection: sqlite3.Connection) -> Iterator[BrokerTransaction]:
    """One read snapshot on *connection* (a read-only connection), as a token the store reads accept.

    ``BEGIN`` takes no write lock; every statement inside sees one snapshot. The snapshot always ends in a
    rollback, so a statement that tried to write would have failed on a read-only connection and nothing can
    be kept. A storage failure while opening the snapshot is ``storage_unavailable``.
    """
    try:
        if connection.in_transaction:
            raise BrokerRefusal("transaction_mismatch")
        connection.execute("BEGIN")
    except sqlite3.Error as failed:
        raise BrokerRefusal("storage_unavailable") from failed
    try:
        token = BrokerTransaction(connection, object())
    except BaseException as failed:
        _end_snapshot(connection)
        if isinstance(failed, sqlite3.Error):
            raise BrokerRefusal("storage_unavailable") from failed
        raise
    try:
        yield token
    finally:
        token.finish()
        _end_snapshot(connection)


def _end_snapshot(connection: sqlite3.Connection) -> None:
    try:
        connection.rollback()
    except sqlite3.Error:
        logger.exception("read snapshot rollback failed")
