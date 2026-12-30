"""``item_structured_spec`` through the backup (:class:`StoreArchive`).

A backup made before the table existed — built inside the test by taking the table's file and manifest entry out —
restores with the table empty; a new backup carries the spec rows, restores them unchanged, and exports the same
bytes twice.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Iterator

import pytest

from lncontext.archive.archive_manifest import MANIFEST_NAME
from lncontext.archive.store_archive import ABSENT_MEANS_EMPTY, StoreArchive
from lncontext.body.schema import STRUCTURED_SPEC_TABLE, install_schema
from lncontext.body.structured_specs import KIND_CONCEPT, KIND_NOUN, NUMBER_SINGULAR, ConceptSpec, NounSpec

ROWS = [(1, 1, KIND_NOUN, NounSpec("사용자", NUMBER_SINGULAR, "가입한 사람 하나").to_json()),
        (2, 3, KIND_CONCEPT, ConceptSpec((1,), (), "탈퇴한다", "계정을 지울 길이 필요하다").to_json())]


@pytest.fixture()
def stocked() -> Iterator[sqlite3.Connection]:
    connection = sqlite3.connect(":memory:")
    install_schema(connection)
    connection.executemany(f"INSERT INTO {STRUCTURED_SPEC_TABLE} VALUES (?, ?, ?, ?)", ROWS)
    connection.commit()
    try:
        yield connection
    finally:
        connection.close()


def _restored(directory: Path, path: Path) -> sqlite3.Connection:
    restored = sqlite3.connect(str(path))
    install_schema(restored)
    StoreArchive(restored).import_from(directory)
    return restored


def _rows(connection: sqlite3.Connection) -> list:
    return connection.execute(f"SELECT * FROM {STRUCTURED_SPEC_TABLE} ORDER BY node_no, revision_ordinal").fetchall()


def test_the_table_is_one_an_older_backup_may_lack() -> None:
    assert STRUCTURED_SPEC_TABLE in ABSENT_MEANS_EMPTY


def test_a_new_backup_carries_the_specs_and_exports_the_same_bytes_twice(
        stocked: sqlite3.Connection, tmp_path: Path) -> None:
    first, second = tmp_path / "first", tmp_path / "second"
    StoreArchive(stocked).export_to(first)
    StoreArchive(stocked).export_to(second)
    lines = (first / f"{STRUCTURED_SPEC_TABLE}.jsonl").read_bytes()
    assert lines == (second / f"{STRUCTURED_SPEC_TABLE}.jsonl").read_bytes()
    assert [json.loads(line)["node_no"] for line in lines.decode("utf-8").splitlines()] == [1, 2]
    restored = _restored(first, tmp_path / "restored.sqlite3")
    try:
        assert _rows(restored) == ROWS
    finally:
        restored.close()


def test_an_older_backup_without_the_table_restores_it_empty(stocked: sqlite3.Connection, tmp_path: Path) -> None:
    directory = tmp_path / "older"
    StoreArchive(stocked).export_to(directory)
    (directory / f"{STRUCTURED_SPEC_TABLE}.jsonl").unlink()
    manifest_path = directory / MANIFEST_NAME
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    del manifest[STRUCTURED_SPEC_TABLE]
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, sort_keys=True), encoding="utf-8")
    restored = _restored(directory, tmp_path / "restored.sqlite3")
    try:
        assert _rows(restored) == []
        assert restored.execute("SELECT COUNT(*) FROM item_revision").fetchone()[0] >= 1
    finally:
        restored.close()
