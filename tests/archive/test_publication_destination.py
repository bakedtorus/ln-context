"""Publication preserves user files, source databases and destination links."""

from pathlib import Path
import sqlite3

import pytest

from environment_plugin import skip_unless
from lncontext.archive.store_archive import StoreArchive
from lncontext.archive.sealed_record_tables import VERSION_MIX_HINT
from lncontext.body.schema import install_schema
from lncontext.store.sqlite_database import open_database


@pytest.fixture
def archive(tmp_path: Path):
    connection = open_database(str(tmp_path / "source.sqlite3"))
    install_schema(connection)
    connection.commit()
    try:
        yield StoreArchive(connection)
    finally:
        connection.close()


@pytest.mark.parametrize("kind", ["file", "directory", "symlink"])
def test_unrelated_content_is_preserved(archive: StoreArchive, tmp_path: Path, kind: str) -> None:
    target = tmp_path / "backup"
    archive.export_to(target)
    manifest = (target / "manifest.json").read_bytes()
    entry = target / "notes"
    if kind == "directory":
        entry.mkdir()
        (entry / "keep.txt").write_text("keep", encoding="utf-8")
    elif kind == "symlink":
        skip_unless("symlink_privilege", reason="plants a symbolic link")
        entry.symlink_to(tmp_path / "source.sqlite3")
    else:
        entry.write_text("keep", encoding="utf-8")
    with pytest.raises(OSError, match="non-backup entry"):
        archive.export_to(target)
    assert entry.exists()
    assert (target / "manifest.json").read_bytes() == manifest
    assert not list(tmp_path.glob("backup.previous-*"))


@pytest.mark.parametrize("nested", [False, True])
def test_source_database_cannot_be_inside_destination(tmp_path: Path, nested: bool) -> None:
    target = tmp_path / "backup"
    parent = target / "nested" if nested else target
    parent.mkdir(parents=True)
    # Even a source DB with an otherwise permitted archive filename is protected.
    database = parent / "manifest.json"
    connection = open_database(str(database))
    install_schema(connection)
    connection.commit()
    before = database.read_bytes()
    try:
        with pytest.raises(OSError, match="contains an open database"):
            StoreArchive(connection).export_to(target)
        assert database.read_bytes() == before
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    finally:
        connection.close()


@pytest.mark.parametrize("existing", [False, True])
def test_export_preserves_destination_link(archive: StoreArchive, tmp_path: Path, existing: bool) -> None:
    target = tmp_path / "elsewhere" / "backup"
    if existing:
        archive.export_to(target)
    link = tmp_path / "ln_context_backup"
    skip_unless("symlink_privilege", reason="plants a symbolic link")
    link.symlink_to(Path("elsewhere") / "backup", target_is_directory=True)
    archive.export_to(link)
    assert link.is_symlink()
    assert (target / "manifest.json").is_file()
    restored = sqlite3.connect(":memory:")
    try:
        install_schema(restored)
        StoreArchive(restored).import_from(link)
    finally:
        restored.close()
    assert (target.parent / ".backup.publish.lock").exists()
    assert not (tmp_path / ".ln_context_backup.publish.lock").exists()


def test_new_user_file_during_staging_prevents_swap(archive: StoreArchive, tmp_path: Path) -> None:
    target = tmp_path / "backup"
    archive.export_to(target)
    before = (target / "manifest.json").read_bytes()

    def intervened(staged: Path) -> None:
        (target / "notes.txt").write_text("keep", encoding="utf-8")

    with pytest.raises(OSError, match="non-backup entry"):
        archive.export_to(target, on_staged=intervened)
    assert (target / "notes.txt").read_text(encoding="utf-8") == "keep"
    assert (target / "manifest.json").read_bytes() == before


def test_recovery_does_not_delete_unrelated_previous_directory(archive: StoreArchive, tmp_path: Path) -> None:
    target = tmp_path / "backup"
    archive.export_to(target)
    previous = tmp_path / "backup.previous-personal"
    previous.mkdir()
    (previous / "notes.txt").write_text("keep", encoding="utf-8")
    with pytest.raises(OSError, match="non-backup entry"):
        archive.export_to(target)
    assert (previous / "notes.txt").read_text(encoding="utf-8") == "keep"
    assert (target / "manifest.json").exists()


def test_failed_swap_preserves_link_and_old_backup(
    archive: StoreArchive, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    target = tmp_path / "backup"
    archive.export_to(target)
    before = {entry.name: entry.read_bytes() for entry in target.iterdir()}
    link = tmp_path / "link"
    skip_unless("symlink_privilege", reason="plants a symbolic link")
    link.symlink_to(target, target_is_directory=True)
    rename = Path.rename

    def fail_incoming(self: Path, destination: Path) -> Path:
        if self.name.startswith(".backup.export-"):
            raise OSError("injected publication failure")
        return rename(self, destination)

    monkeypatch.setattr(Path, "rename", fail_incoming)
    with pytest.raises(OSError, match="injected publication failure"):
        archive.export_to(link)
    assert link.is_symlink()
    assert {entry.name: entry.read_bytes() for entry in target.iterdir()} == before


def test_a_stray_table_file_names_the_version_mix_and_other_entries_do_not(archive: StoreArchive, tmp_path: Path) -> None:
    # a plain .jsonl this code does not know is what a newer export leaves, so its refusal names that
    # cause and what to do; a stray directory cannot come from a version mix and keeps the plain refusal.
    target = tmp_path / "backup"
    archive.export_to(target)
    stray = target / "a_newer_table.jsonl"
    stray.write_text("{}\n", encoding="utf-8")
    with pytest.raises(OSError, match="non-backup entry") as refused:
        archive.export_to(target)
    assert VERSION_MIX_HINT in str(refused.value) and stray.exists()
    stray.unlink()
    (target / "notes").mkdir()
    with pytest.raises(OSError, match="non-backup entry") as plain:
        archive.export_to(target)
    assert VERSION_MIX_HINT not in str(plain.value)
