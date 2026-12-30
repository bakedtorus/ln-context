"""RecordTable — the upper layer's declaration of one sealed-record table.

The declaration names the table, its plain key columns in order with their sqlite types, the key columns that word
overlap may read, and the key columns an FTS5 index carries. Every row also has four columns the package owns:
``row_no`` (the row's number), ``revision`` (the revision ordinal bound into the AAD), ``key_name`` (the name of the key the
value was sealed under) and ``sealed`` (the record BLOB). Key columns are NOT NULL and INTEGER, TEXT or BLOB, because
each key value goes into the AAD and a float or a missing value has no single spelling there.

A declaration that cannot stand is a wiring fault in the upper layer, not user input, so it raises ValueError with
what is wrong.
"""

from __future__ import annotations

import logging
import re
import sqlite3
from dataclasses import dataclass
from typing import Tuple

logger = logging.getLogger(__name__)

KEY_TYPES = ("INTEGER", "TEXT", "BLOB")
OWNED_COLUMNS = ("row_no", "revision", "key_name", "sealed")
_IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")


@dataclass(frozen=True)
class RecordTable:
    """One table: ``name``, ``key_columns`` as ``(column, type)`` pairs, and the columns the two text matches read."""

    name: str
    key_columns: Tuple[Tuple[str, str], ...]
    word_columns: Tuple[str, ...] = ()
    fts_columns: Tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not _IDENTIFIER.match(self.name):
            raise ValueError(f"table name {self.name!r} is not a plain identifier ([A-Za-z_][A-Za-z0-9_]*)")
        if not self.key_columns:
            raise ValueError(f"table {self.name!r} declares no key column; a record needs a key to be matched by")
        seen = set()
        for column, kind in self.key_columns:
            if not _IDENTIFIER.match(column):
                raise ValueError(f"key column {column!r} of {self.name!r} is not a plain identifier")
            if column in OWNED_COLUMNS:
                raise ValueError(f"key column {column!r} of {self.name!r} is a column this package owns: {OWNED_COLUMNS}")
            if column in seen:
                raise ValueError(f"key column {column!r} of {self.name!r} is declared twice")
            if kind not in KEY_TYPES:
                raise ValueError(f"key column {column!r} of {self.name!r} has type {kind!r}; allowed {KEY_TYPES}")
            seen.add(column)
        for label, columns in (("word", self.word_columns), ("fts", self.fts_columns)):
            for column in columns:
                if dict(self.key_columns).get(column) != "TEXT":
                    raise ValueError(f"{label} column {column!r} of {self.name!r} is not a TEXT key column")

    def column_names(self) -> Tuple[str, ...]:
        """The key columns in declared order — the order the AAD binds them in."""
        return tuple(column for column, _ in self.key_columns)

    def type_of(self, column: str) -> str:
        """The declared type of a key column; KeyError when it is not one."""
        for name, kind in self.key_columns:
            if name == column:
                return kind
        raise KeyError(f"{column!r} is not a key column of {self.name!r}: {self.column_names()}")

    def fts_table(self) -> str:
        """The FTS5 table beside this one; it exists only when fts_columns are declared."""
        return f"{self.name}_fts"

    def ensure(self, connection: sqlite3.Connection) -> None:
        """Create the table (and its FTS5 index) when absent; an existing table is left as it is."""
        keys = ", ".join(f"{column} {kind} NOT NULL" for column, kind in self.key_columns)
        connection.execute(
            f"CREATE TABLE IF NOT EXISTS {self.name} ("
            f"row_no INTEGER PRIMARY KEY AUTOINCREMENT, {keys}, "
            "revision INTEGER NOT NULL, key_name BLOB NOT NULL, sealed BLOB NOT NULL)"
        )
        if self.fts_columns:
            connection.execute(
                f"CREATE VIRTUAL TABLE IF NOT EXISTS {self.fts_table()} USING fts5({', '.join(self.fts_columns)})"
            )
        logger.debug(
            "sealed-record table %s ensured — keys %s, word %s, fts %s",
            self.name, self.column_names(), self.word_columns, self.fts_columns,
        )


__all__ = ["KEY_TYPES", "OWNED_COLUMNS", "RecordTable"]
