"""The outbox's store order — ``order_no`` in commit order, the cursor read, the upgrade, the archive.

``order_no`` counts every outbox row of one store in commit order. :meth:`ProjectMessageStore.coordinates_after` reads
the rows past each partner's cursor in that order, without a body, up to a limit. A store whose table stood before the
column gets it from the install's upgrade in rowid (insertion) order, and a backup from before it pours in pour order.
"""

from __future__ import annotations

import dataclasses
import json
import sqlite3
from pathlib import Path

import pytest

from lncontext.archive.archive_manifest import MANIFEST_NAME
from lncontext.archive.store_archive import LINES_SUFFIX, StoreArchive
from lncontext.body.project_message import OutboxCoordinate, ProjectMessageStore
from lncontext.body.schema import install_schema
from lncontext.store.sqlite_database import open_database

PARTNER = "p" * 32
OTHER = "q" * 32
THIRD = "r" * 32

# The table as the first deployment laid it: no order_no, a composite primary key.
OLD_TABLE = """
CREATE TABLE project_message (
    thread_id TEXT NOT NULL CHECK (length(thread_id) = 32),
    partner_store_id TEXT NOT NULL CHECK (length(partner_store_id) > 0),
    seq INTEGER NOT NULL CHECK (seq >= 1),
    reply_to_seq INTEGER CHECK (reply_to_seq IS NULL OR reply_to_seq >= 1),
    author_text TEXT,
    caller_key TEXT,
    sent_at REAL NOT NULL,
    body_text TEXT NOT NULL CHECK (length(body_text) > 0),
    PRIMARY KEY (thread_id, seq)
);
CREATE INDEX project_message_by_partner ON project_message (partner_store_id, thread_id);
"""


def _fresh(path: Path) -> sqlite3.Connection:
    opened = open_database(str(path))
    install_schema(opened)
    return opened


def _send(connection: sqlite3.Connection, thread: str, partner: str, seq: int, sent_at: float) -> None:
    ProjectMessageStore(connection).append(thread, partner, seq, None, None, "claude:s1", sent_at, f"{thread[0]}{seq}")
    connection.commit()


def test_order_no_grows_in_commit_order_and_the_cursor_read_takes_what_follows(tmp_path: Path) -> None:
    store = _fresh(tmp_path / "store.sqlite3")
    try:
        # sent_at runs backwards on purpose: the order is the commit's, not the sender's clock.
        _send(store, "b" * 32, PARTNER, 1, 9.0)
        _send(store, "d" * 32, OTHER, 1, 8.0)
        _send(store, "a" * 32, PARTNER, 1, 7.0)
        _send(store, "c" * 32, THIRD, 1, 6.0)
        _send(store, "a" * 32, PARTNER, 2, 5.0)
        messages = ProjectMessageStore(store)
        everything = messages.coordinates_after({PARTNER: 0, OTHER: 0, THIRD: 0}, 100)
        past = messages.coordinates_after({PARTNER: 1, OTHER: 0}, 100)
        capped = messages.coordinates_after({PARTNER: 0, OTHER: 0}, 2)
    finally:
        store.close()
    assert [one.order_no for one in everything] == [1, 2, 3, 4, 5]
    assert [(one.partner_store_id, one.thread_id[0], one.seq) for one in everything] == [
        (PARTNER, "b", 1), (OTHER, "d", 1), (PARTNER, "a", 1), (THIRD, "c", 1), (PARTNER, "a", 2)]
    # Past each partner's cursor, only the partners named, in store order.
    assert [(one.partner_store_id, one.order_no) for one in past] == [(OTHER, 2), (PARTNER, 3), (PARTNER, 5)]
    assert [one.order_no for one in capped] == [1, 2]
    assert everything[0].caller_key == "claude:s1"
    assert "body_text" not in {field.name for field in dataclasses.fields(OutboxCoordinate)}


def test_the_cursor_read_refuses_a_limit_that_is_not_a_count_and_reads_nothing_for_no_partner(tmp_path: Path) -> None:
    store = _fresh(tmp_path / "store.sqlite3")
    try:
        _send(store, "a" * 32, PARTNER, 1, 1.0)
        messages = ProjectMessageStore(store)
        assert messages.coordinates_after({}, 10) == ()
        with pytest.raises(ValueError):
            messages.coordinates_after({PARTNER: 0}, 0)
    finally:
        store.close()


def test_a_table_from_before_the_column_is_upgraded_in_insertion_order(tmp_path: Path) -> None:
    path = tmp_path / "old.sqlite3"
    old = sqlite3.connect(str(path))
    old.executescript(OLD_TABLE)
    # Inserted out of key order: (thread, seq) order would be a1, a2, b1; the insertion order is b1, a1, a2.
    for thread, seq, sent_at in (("b", 1, 3.0), ("a", 1, 2.0), ("a", 2, 1.0)):
        old.execute("INSERT INTO project_message (thread_id, partner_store_id, seq, reply_to_seq, author_text,"
                    " caller_key, sent_at, body_text) VALUES (?, ?, ?, NULL, NULL, NULL, ?, ?)",
                    (thread * 32, PARTNER, seq, sent_at, f"{thread}{seq}"))
    old.commit()
    old.close()

    store = _fresh(path)
    try:
        rows = store.execute("SELECT order_no, thread_id, seq, body_text FROM project_message ORDER BY order_no").fetchall()
        indexes = {row[1] for row in store.execute("PRAGMA index_list(project_message)")}
        install_schema(store)  # once more: nothing to upgrade, nothing moves
        again = store.execute("SELECT order_no, thread_id, seq FROM project_message ORDER BY order_no").fetchall()
        _send(store, "c" * 32, PARTNER, 1, 0.5)
        newest = store.execute("SELECT MAX(order_no) FROM project_message").fetchone()[0]
    finally:
        store.close()
    assert [(row[0], row[1][0], row[2], row[3]) for row in rows] == [(1, "b", 1, "b1"), (2, "a", 1, "a1"), (3, "a", 2, "a2")]
    assert {"project_message_by_partner", "project_message_by_partner_order"} <= indexes
    assert [(row[0], row[1][0], row[2]) for row in again] == [(1, "b", 1), (2, "a", 1), (3, "a", 2)]
    assert newest == 4


def test_the_archive_carries_order_no_and_pours_a_backup_from_before_it(tmp_path: Path) -> None:
    store = _fresh(tmp_path / "store.sqlite3")
    try:
        _send(store, "b" * 32, PARTNER, 1, 2.0)
        _send(store, "a" * 32, PARTNER, 1, 1.0)
        directory = tmp_path / "archive"
        StoreArchive(store).export_to(directory)
    finally:
        store.close()

    restored = _fresh(tmp_path / "restored.sqlite3")
    try:
        StoreArchive(restored).import_from(directory)
        carried = restored.execute("SELECT order_no, thread_id FROM project_message ORDER BY order_no").fetchall()
    finally:
        restored.close()
    assert [(row[0], row[1][0]) for row in carried] == [(1, "b"), (2, "a")]

    # The same backup as it was before the column: no order_no in the manifest or the lines.
    manifest = json.loads((directory / MANIFEST_NAME).read_text(encoding="utf-8"))
    manifest["project_message"]["columns"] = [name for name in manifest["project_message"]["columns"]
                                              if name != "order_no"]
    (directory / MANIFEST_NAME).write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
    lines = directory / f"project_message{LINES_SUFFIX}"
    older = []
    for line in lines.read_text(encoding="utf-8").splitlines():
        record = json.loads(line)
        record.pop("order_no")
        older.append(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")
    lines.write_text("".join(older), encoding="utf-8")

    poured = _fresh(tmp_path / "poured.sqlite3")
    try:
        StoreArchive(poured).import_from(directory)
        rows = poured.execute("SELECT order_no, thread_id FROM project_message ORDER BY order_no").fetchall()
    finally:
        poured.close()
    assert [row[0] for row in rows] == [1, 2] and {row[1][0] for row in rows} == {"a", "b"}
