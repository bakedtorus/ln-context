"""A RecordTable declaration that cannot stand says why, and a standing one makes its table and index once."""

from __future__ import annotations

import sqlite3

import pytest

from lnsealedrecord.record_table import RecordTable


@pytest.mark.parametrize(
    "build, fragment",
    [
        (lambda: RecordTable("bad name", (("a", "TEXT"),)), "not a plain identifier"),
        (lambda: RecordTable("t", ()), "declares no key column"),
        (lambda: RecordTable("t", (("sealed", "BLOB"),)), "column this package owns"),
        (lambda: RecordTable("t", (("a", "TEXT"), ("a", "TEXT"))), "declared twice"),
        (lambda: RecordTable("t", (("a", "REAL"),)), "has type 'REAL'"),
        (lambda: RecordTable("t", (("a", "INTEGER"),), word_columns=("a",)), "not a TEXT key column"),
        (lambda: RecordTable("t", (("a", "TEXT"),), fts_columns=("b",)), "not a TEXT key column"),
    ],
)
def test_a_declaration_that_cannot_stand_says_why(build, fragment) -> None:
    with pytest.raises(ValueError) as caught:
        build()
    assert fragment in str(caught.value)


def test_ensure_creates_the_table_and_the_fts_index_once() -> None:
    table = RecordTable("rec", (("case_id", "TEXT"),), fts_columns=("case_id",))
    connection = sqlite3.connect(":memory:")
    table.ensure(connection)
    table.ensure(connection)
    names = {row[0] for row in connection.execute("SELECT name FROM sqlite_master")}
    assert {"rec", "rec_fts"} <= names
    columns = [row[1] for row in connection.execute("PRAGMA table_info(rec)")]
    assert columns == ["row_no", "case_id", "revision", "key_name", "sealed"]
