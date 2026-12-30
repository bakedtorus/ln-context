"""Store generations survive reopening and fence restored requests."""

import json
import sqlite3
from pathlib import Path

import pytest

from lncontext.archive.archive_manifest import MANIFEST_NAME
from lncontext.archive.store_archive import StoreArchive
from lncontext.body.schema import install_schema
from lncontext.body.store_identity import StoreIdentity
from lncontext.store.sqlite_database import open_database


def test_repeated_install_and_reopen_preserve_identity(tmp_path: Path) -> None:
    """the owner may install and reopen any number of times; the identity minted first stays (the old
    test raced four connections installing at once, which single ownership refuses)."""
    path = str(tmp_path / "store.db")

    def open_one() -> StoreIdentity:
        connection = open_database(path)
        try:
            install_schema(connection)
            return StoreIdentity.read(connection)
        finally:
            connection.close()

    identities = [open_one() for _ in range(4)]
    assert len(set(identities)) == 1
    assert open_one() == identities[0]


@pytest.mark.parametrize("legacy", [False, True])
def test_restore_fences_previous_incarnation(connection: sqlite3.Connection,
                                             tmp_path: Path, legacy: bool) -> None:
    backup = tmp_path / "backup"
    source = StoreIdentity.read(connection)
    StoreArchive(connection).export_to(backup)
    if legacy:
        manifest_path = backup / MANIFEST_NAME
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        del manifest["store_identity"]
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        (backup / "store_identity.jsonl").unlink()
    restored = open_database(str(tmp_path / "restored.db"))
    try:
        install_schema(restored)
        initial = StoreIdentity.read(restored)
        StoreArchive(restored).import_from(backup)
        current = StoreIdentity.read(restored)
        assert current.store_id == (initial.store_id if legacy else source.store_id)
        assert current.incarnation not in (source.incarnation, initial.incarnation)
        install_schema(restored)
        assert StoreIdentity.read(restored) == current
    finally:
        restored.close()


def test_failed_restore_rolls_back_identity_and_rows(connection: sqlite3.Connection,
                                                    tmp_path: Path) -> None:
    backup = tmp_path / "backup"
    StoreArchive(connection).export_to(backup)
    manifest_path = backup / MANIFEST_NAME
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["store_identity"]["rows"] = 2
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    restored = open_database(str(tmp_path / "restored.db"))
    try:
        install_schema(restored)
        before = tuple(restored.iterdump())
        with pytest.raises(RuntimeError, match="row count mismatch"):
            StoreArchive(restored).import_from(backup)
        assert not restored.in_transaction
        assert tuple(restored.iterdump()) == before
    finally:
        restored.close()
