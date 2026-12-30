"""sealed_store — whether a store file keeps its revision text sealed, asked before anything opens the store.

Another ln-context edition can keep the summary, body and note of every revision in a separate encrypted table
(:data:`REVISION_TEXT_TABLE_NAME`); the columns of the revision table then hold placeholders only. This edition holds no
key for that table, so such a store belongs to the edition that sealed it, as a store with an external marker does.
:func:`sealed_store_file` asks the file through :mod:`lnportableio.sqlite_read_only`, which writes no file beside it.

A file that cannot be read as a database is not called sealed here: the opening that follows reports its own cause.
"""

from __future__ import annotations

import logging
import sqlite3
from pathlib import Path

from lnportableio.sqlite_read_only import ReadMovedWhileRead, read_read_only

logger = logging.getLogger(__name__)

# The table that carries the sealed text of the revisions; its presence alone says the store is sealed.
REVISION_TEXT_TABLE_NAME = "item_revision_text"
# A store file another process holds is asked again by the opening that follows, so this question does not wait long.
SEAL_QUESTION_BUSY_SECONDS = 1.0


def is_sealed_store(connection: sqlite3.Connection) -> bool:
    """Whether the revision text of this store stands in the sealed table."""
    row = connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (REVISION_TEXT_TABLE_NAME,)
    ).fetchone()
    return row is not None


def sealed_store_file(database: Path) -> bool:
    """Whether the store file *database* is sealed; ``False`` for a missing, empty or unreadable file (module doc)."""
    try:
        if not database.is_file() or database.stat().st_size == 0:
            return False
        return read_read_only(database, is_sealed_store, busy_seconds=SEAL_QUESTION_BUSY_SECONDS)
    except (sqlite3.Error, OSError, ReadMovedWhileRead) as unread:
        logger.warning("could not ask %s whether it is sealed — %s: %s; its opening decides why=seal_unread",
                       database, type(unread).__name__, unread)
        return False


def sealed_store_statement(database: Path) -> str:
    """The cause and the remedy, in the words every refusal uses."""
    return (
        f"{database} keeps its revision text sealed (it holds the table {REVISION_TEXT_TABLE_NAME}), and this edition of "
        "ln-context opens plain-text stores only, so the store was not opened and nothing was created or changed. To "
        "keep using this store, work with the ln-context edition that sealed it. To use a plain-text store here instead, "
        f"move {database.parent} aside, set up a new store with the project install command, and restore a plain-text "
        "backup into it."
    )


__all__ = ["REVISION_TEXT_TABLE_NAME", "is_sealed_store", "sealed_store_file", "sealed_store_statement"]
