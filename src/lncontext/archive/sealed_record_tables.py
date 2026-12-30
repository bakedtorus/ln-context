"""sealed_record_tables — the backup carries the sealed-record tables that stand outside the DDL.

The sealed-record layer (``lnsealedrecord``) creates its tables with ``RecordTable.ensure`` beside the schema, so
:func:`~lncontext.body.schema.expected_shape` does not name them: ``item_revision_text`` (its name is
:data:`~lncontext.body.revision_text_port.REVISION_TEXT_TABLE_NAME`),
``reservation_text`` and ``map_prose``. A backup that reads only the expected shape drops their rows,
and pouring it back gives a store whose bodies are empty placeholders while nothing refuses. This module finds
those tables in the store and carries them, rows unopened, in one file of a fixed name:

- a table outside the expected shape that has the four columns the sealed-record layer owns (``row_no``,
  ``revision``, ``key_name``, ``sealed``) is a sealed-record table; its ``CREATE`` statement, columns and row count go
  into the manifest and its rows, ordered by ``row_no``, into :data:`SEALED_RECORDS_NAME`, one JSON line per row with
  the table name and every BLOB as hex — the sealed value is never opened;
- any other table outside the expected shape, or a sealed-record table with an FTS index beside it, refuses the export
  loudly (:class:`UnknownStoreTable`): leaving it out quietly would lose it on restore;
- restoring creates each table from its ``CREATE`` statement in the empty store, then pours the rows; the statement is
  checked first to make exactly that one sealed-record table and nothing else, since a plaintext manifest is not
  authenticated.

A store with no such table writes nothing here, so an unsealed deployment's backup bytes stay what they were.
The owned columns are the sealed-record layer's own list, read from it when a candidate table is met; this module
does not import the layer before then, so a deployment without it loads the archive as before.
"""

from __future__ import annotations

import json
import logging
import re
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Sequence, Tuple

logger = logging.getLogger(__name__)

SEALED_RECORDS_NAME = "sealed_records.jsonl"
TABLE_FIELD = "table"


class UnknownStoreTable(RuntimeError):
    """The store holds a table the backup does not know how to carry; the export stops instead of dropping it."""


# The cause a refusal of something this code does not know may have: a newer ln-context made it and this
# process still runs older code. One sentence, read by this module's refusal and by the backup directory's refusal of a
# stray table file (it lives here because publication already reads this module).
VERSION_MIX_HINT = (
    "If a newer ln-context made it, this process runs older code than the store: restart this agent session (or the "
    "owner service) so it runs the installed code, then export again."
)


@dataclass(frozen=True)
class SealedTableShape:
    """One sealed-record table as the manifest records it: its ``CREATE`` statement, columns in order and row count."""

    create: str
    columns: Tuple[str, ...]
    rows: int


def _owned_columns() -> Tuple[str, ...]:
    from lnsealedrecord.record_table import OWNED_COLUMNS  # the layer's own list (SSOT), read only when needed

    return tuple(OWNED_COLUMNS)


def _store_tables(connection: sqlite3.Connection) -> Dict[str, str]:
    return {
        str(name): str(sql or "")
        for name, sql in connection.execute(
            "SELECT name, sql FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
        )
    }


def _columns(connection: sqlite3.Connection, table: str) -> Tuple[str, ...]:
    return tuple(str(column[1]) for column in connection.execute(f"PRAGMA table_info({table})"))


def find_sealed_tables(connection: sqlite3.Connection, shape_tables: Iterable[str]) -> Dict[str, Tuple[str, Tuple[str, ...]]]:
    """``{name: (create, columns)}`` of the sealed-record tables beside *shape_tables*; anything else refuses."""
    known = set(shape_tables)
    tables = _store_tables(connection)
    extra = sorted(name for name in tables if name not in known)
    if not extra:
        return {}
    owned = set(_owned_columns())
    found: Dict[str, Tuple[str, Tuple[str, ...]]] = {}
    unknown: List[str] = []
    for name in extra:
        columns = _columns(connection, name)
        if owned.issubset(columns) and tables[name].upper().startswith("CREATE TABLE"):
            found[name] = (tables[name], columns)
        else:
            unknown.append(name)
    with_fts = sorted(name for name in found if f"{name}_fts" in tables)
    if unknown or with_fts:
        said = []
        if unknown:
            said.append("tables outside the schema that are not sealed-record tables: " + " · ".join(unknown))
        if with_fts:
            said.append("sealed-record tables with an FTS index, which this backup does not carry: " + " · ".join(with_fts))
        logger.error("backup export refused — %s", "; ".join(said))
        raise UnknownStoreTable(
            "the store holds " + "; ".join(said) + ". Leaving them out would lose them on restore, so the export "
            "stops. " + VERSION_MIX_HINT
        )
    logger.debug("backup export — sealed-record tables beside the schema: %s", " · ".join(sorted(found)))
    return found


def write_sealed_records(
    connection: sqlite3.Connection, found: Mapping[str, Tuple[str, Tuple[str, ...]]], directory: Path, write_text
) -> Dict[str, SealedTableShape]:
    """Write every found table's rows, unopened, to :data:`SEALED_RECORDS_NAME`; answer the manifest's shapes."""
    shapes: Dict[str, SealedTableShape] = {}
    lines: List[str] = []
    for name in sorted(found):
        create, columns = found[name]
        rows = 0
        cursor = connection.execute(f"SELECT {', '.join(columns)} FROM {name} ORDER BY row_no")
        for row in cursor:
            record: Dict[str, Any] = {TABLE_FIELD: name}
            for column, value in zip(columns, row):
                record[column] = value.hex() if isinstance(value, bytes) else value
            lines.append(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")
            rows += 1
        shapes[name] = SealedTableShape(create=create, columns=columns, rows=rows)
    write_text(directory / SEALED_RECORDS_NAME, "".join(lines))
    logger.info(
        "backup export — %d sealed-record tables · %d rows carried unopened",
        len(shapes), sum(shape.rows for shape in shapes.values()),
    )
    return shapes


_PLAIN_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")


def _checked_create(name: str, shape: SealedTableShape) -> str:
    """The manifest's ``CREATE`` statement, only when it makes exactly that one sealed-record table.

    A plaintext backup's manifest is not authenticated, so the statement is tried on a throwaway in-memory database
    first: it must be one ``CREATE TABLE`` that leaves that table and nothing else (no trigger, index or view), the
    name must be a plain identifier, and the columns must be the manifest's and hold the four owned ones.
    """
    if not _PLAIN_NAME.match(name):
        raise RuntimeError(f"the manifest names sealed-record table {name!r}, which is not a plain identifier")
    statement = shape.create.strip()
    if not statement.upper().startswith("CREATE TABLE"):
        raise RuntimeError(f"the manifest's statement for {name!r} is not a CREATE TABLE statement")
    scratch = sqlite3.connect(":memory:")
    try:
        try:
            scratch.execute(statement)
        except sqlite3.Error as failure:
            raise RuntimeError(f"the manifest's statement for {name!r} does not run: {failure}") from failure
        made = [(str(kind), str(made_name)) for kind, made_name in scratch.execute(
            "SELECT type, name FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'"
        )]
        if made != [("table", name)]:
            raise RuntimeError(f"the manifest's statement for {name!r} makes {made}, not that one table alone")
        columns = _columns(scratch, name)
    finally:
        scratch.close()
    if columns != tuple(shape.columns) or not set(_owned_columns()).issubset(columns):
        raise RuntimeError(
            f"the manifest's statement for {name!r} makes columns {list(columns)}; the manifest says "
            f"{list(shape.columns)} and a sealed-record table holds {list(_owned_columns())}"
        )
    return statement


def pour_sealed_records(
    connection: sqlite3.Connection, shapes: Mapping[str, SealedTableShape], directory: Path, open_text
) -> None:
    """Create each table from its checked ``CREATE`` statement and pour its rows; counts are checked."""
    if not shapes:
        return
    checked = {}
    for name in sorted(shapes):
        try:
            checked[name] = _checked_create(name, shapes[name])
        except RuntimeError as refused:
            logger.error("backup import refused — %s", refused)
            raise
    for name in sorted(shapes):
        if connection.execute("SELECT 1 FROM sqlite_master WHERE name = ?", (name,)).fetchone():
            count = int(connection.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0])
            if count:
                raise RuntimeError(f"the target store already holds {count} rows of sealed-record table {name!r}")
        else:
            connection.execute(checked[name])
    blobs = {
        name: {
            str(column[1])
            for column in connection.execute(f"PRAGMA table_info({name})")
            if str(column[2]).upper() == "BLOB"
        }
        for name in shapes
    }
    poured = {name: 0 for name in shapes}
    with open_text(directory / SEALED_RECORDS_NAME) as source:
        for line in source:
            if not line.strip():
                continue
            record = json.loads(line)
            name = record.pop(TABLE_FIELD, None)
            if name not in shapes:
                raise RuntimeError(f"{SEALED_RECORDS_NAME} holds a row of {name!r}, which the manifest does not declare")
            columns: Sequence[str] = shapes[name].columns
            if set(record) != set(columns):
                raise RuntimeError(f"a row of {name!r} has columns {sorted(record)}; the manifest says {list(columns)}")
            connection.execute(
                f"INSERT INTO {name} ({', '.join(columns)}) VALUES ({', '.join('?' for _ in columns)})",
                [
                    bytes.fromhex(record[column]) if column in blobs[name] and record[column] is not None
                    else record[column]
                    for column in columns
                ],
            )
            poured[name] += 1
    for name, shape in sorted(shapes.items()):
        if poured[name] != shape.rows:
            raise RuntimeError(
                f"row count mismatch on import — sealed-record table {name!r}: poured {poured[name]}, "
                f"the manifest says {shape.rows}"
            )
    logger.info("backup import — %d sealed-record tables · %d rows poured", len(shapes), sum(poured.values()))


__all__ = [
    "SEALED_RECORDS_NAME",
    "SealedTableShape",
    "UnknownStoreTable",
    "VERSION_MIX_HINT",
    "find_sealed_tables",
    "pour_sealed_records",
    "write_sealed_records",
]
