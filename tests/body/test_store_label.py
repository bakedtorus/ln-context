"""store_label — 저장소가 드는 프로젝트 이름 하나."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from lncontext.archive.store_archive import StoreArchive
from lncontext.body.schema import install_schema
from lncontext.body.store_label import (
    LABEL_TABLE,
    LabelRefused,
    checked_label,
    label_from_directory_name,
    read_label,
    rename_label,
    write_label_if_absent,
)
from lncontext.store.sqlite_database import open_database


def test_a_fresh_store_has_no_name(connection: sqlite3.Connection) -> None:
    assert read_label(connection) is None


def test_the_name_is_written_only_when_absent(connection: sqlite3.Connection) -> None:
    connection.execute("BEGIN IMMEDIATE")
    assert write_label_if_absent(connection, "ln_context", "installer", 1.0) is True
    assert write_label_if_absent(connection, "other", "installer", 2.0) is False
    connection.commit()
    label = read_label(connection)
    assert label is not None
    assert (label.name, label.set_at, label.set_by) == ("ln_context", 1.0, "installer")


def test_a_rename_replaces_the_name(connection: sqlite3.Connection) -> None:
    connection.execute("BEGIN IMMEDIATE")
    write_label_if_absent(connection, "first", "installer", 1.0)
    rename_label(connection, "second", "console", 2.0)
    connection.commit()
    label = read_label(connection)
    assert label is not None
    assert (label.name, label.set_by) == ("second", "console")


def test_writes_outside_a_transaction_are_refused(connection: sqlite3.Connection) -> None:
    with pytest.raises(RuntimeError):
        write_label_if_absent(connection, "name", "installer", 1.0)


@pytest.mark.parametrize(
    "name, reason",
    [
        ("", "label_empty"),
        ("x" * 65, "label_too_long"),
        (" padded", "label_edge_space"),
        ("tab\there", "label_control_character"),
        ("a#b", "label_separator"),
        ("a:b", "label_separator"),
    ],
)
def test_names_that_break_the_rules_are_refused(name: str, reason: str) -> None:
    with pytest.raises(LabelRefused) as refused:
        checked_label(name)
    assert refused.value.reason_tag == reason


def test_a_refused_name_writes_nothing(connection: sqlite3.Connection) -> None:
    connection.execute("BEGIN IMMEDIATE")
    with pytest.raises(LabelRefused):
        write_label_if_absent(connection, "a#b", "installer", 1.0)
    connection.rollback()
    assert read_label(connection) is None


def test_the_directory_name_keeps_its_characters_or_says_it_changed_them() -> None:
    assert label_from_directory_name("ln_context") == ("ln_context", False)
    assert label_from_directory_name("a#b:c") == ("a-b-c", True)
    assert label_from_directory_name("##") == ("--", True)
    assert label_from_directory_name("   ") == (None, True)
    name, adjusted = label_from_directory_name("y" * 80)
    assert name == "y" * 64 and adjusted is True


def test_the_name_survives_an_archive_round_trip(connection: sqlite3.Connection, tmp_path: Path) -> None:
    connection.execute("BEGIN IMMEDIATE")
    write_label_if_absent(connection, "kept", "installer", 3.0)
    connection.commit()
    StoreArchive(connection).export_to(tmp_path / "backup")
    restored = open_database(str(tmp_path / "restored.db"))
    try:
        install_schema(restored)
        StoreArchive(restored).import_from(tmp_path / "backup")
        label = read_label(restored)
        assert label is not None and label.name == "kept"
    finally:
        restored.close()


def test_a_backup_without_the_table_restores_a_store_without_a_name(
    connection: sqlite3.Connection, tmp_path: Path
) -> None:
    StoreArchive(connection).export_to(tmp_path / "backup")
    (tmp_path / "backup" / f"{LABEL_TABLE}.jsonl").unlink()
    manifest = tmp_path / "backup" / "manifest.json"
    document = json.loads(manifest.read_text(encoding="utf-8"))
    document.pop(LABEL_TABLE)
    manifest.write_text(json.dumps(document), encoding="utf-8")
    restored = open_database(str(tmp_path / "restored.db"))
    try:
        install_schema(restored)
        StoreArchive(restored).import_from(tmp_path / "backup")
        assert read_label(restored) is None
    finally:
        restored.close()
