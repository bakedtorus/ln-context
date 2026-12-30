"""other_project — 다른 프로젝트를 읽기 전용으로 여는 한 자리."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

import pytest

from lncontextservice.access.project_registry import ProjectRegistry, RegistryEntry
from lncontext.body.store_identity import StoreIdentity
from lncontextservice.installer.project_registry_step import project_registry_step
from lncontextservice.installer.store_label_step import store_label_step
from lncontext.store.sqlite_database import open_database
from lncontextservice.surface.other_project import (
    OTHER_PROJECT_UNREADABLE,
    PROJECT_IS_SELF,
    PROJECT_REGISTRY_STALE,
    OtherProjectRefused,
    OtherProjectUnreadable,
    open_other_project,
)
from lncontext.store.store_discovery import STORE_DIRECTORY_NAME
from lncontext.store.store_qualification import STORE_FILE_NAME


def _registered(path: Path, home: Path) -> str:
    (path / STORE_DIRECTORY_NAME).mkdir(parents=True)
    store_label_step(path)
    project_registry_step(path, home)
    connection = open_database(str(path / STORE_DIRECTORY_NAME / STORE_FILE_NAME))
    try:
        return StoreIdentity.read(connection).store_id
    finally:
        connection.close()


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_another_project_opens_by_name_and_by_store_id_prefix(tmp_path: Path) -> None:
    home = tmp_path / "runtime"
    other_id = _registered(tmp_path / "beta", home)

    with open_other_project("beta", home, own_store_id="0" * 32) as opened:
        assert opened.store_id == other_id
        assert opened.node_coordinate(7) == f"beta#{other_id[:8]}:7"
    with open_other_project(other_id[:8], home, own_store_id="0" * 32) as again:
        assert again.name == "beta"


def test_opening_does_not_change_the_other_store_file(tmp_path: Path) -> None:
    home = tmp_path / "runtime"
    _registered(tmp_path / "beta", home)
    database = tmp_path / "beta" / STORE_DIRECTORY_NAME / STORE_FILE_NAME
    before = _digest(database)

    with open_other_project("beta", home, own_store_id="0" * 32) as opened:
        opened.connection.execute("SELECT COUNT(*) FROM item_revision").fetchone()

    assert _digest(database) == before


def test_the_own_store_is_refused(tmp_path: Path) -> None:
    home = tmp_path / "runtime"
    own = _registered(tmp_path / "alpha", home)

    with pytest.raises(OtherProjectRefused) as refused:
        open_other_project("alpha", home, own_store_id=own)
    assert refused.value.reason_tag == PROJECT_IS_SELF


def test_a_registry_entry_whose_place_holds_another_store_is_stale(tmp_path: Path) -> None:
    home = tmp_path / "runtime"
    _registered(tmp_path / "beta", home)
    (entry,) = ProjectRegistry(home).entries()
    ProjectRegistry(home).replace_entries((RegistryEntry(
        store_id="f" * 32, mode=entry.mode, name="beta", registered_at=1.0, registered_from=entry.registered_from,
        store_directory=entry.store_directory),))

    with pytest.raises(OtherProjectRefused) as refused:
        open_other_project("beta", home, own_store_id="0" * 32)
    assert refused.value.reason_tag == PROJECT_REGISTRY_STALE


# each defence of the OS judgment at its own step. No connection of this process is
# open on the store when it is denied, so SQLite cannot reuse a descriptor and the OS answers each open.
_NOT_ROOT = pytest.mark.environment("not_root", reason="root reads a file whatever its mode")


def _refused_as_unreadable(home: Path, place: Path, cause: str) -> None:
    with pytest.raises(OtherProjectUnreadable) as refused:
        open_other_project("beta", home, own_store_id="0" * 32)
    assert refused.value.reason_tag == OTHER_PROJECT_UNREADABLE
    assert str(place) in refused.value.detail and cause in refused.value.detail, refused.value.detail


@_NOT_ROOT
def test_a_store_directory_the_os_will_not_search_is_refused_at_the_look(tmp_path: Path) -> None:
    home = tmp_path / "runtime"
    _registered(tmp_path / "beta", home)
    directory = tmp_path / "beta" / STORE_DIRECTORY_NAME
    os.chmod(directory, 0)
    try:
        _refused_as_unreadable(home, directory / STORE_FILE_NAME, "PermissionError")
    finally:
        os.chmod(directory, 0o700)


@_NOT_ROOT
def test_a_store_file_the_os_will_not_open_is_refused_at_the_open(tmp_path: Path) -> None:
    # The directory stays searchable, so the look sees the file and the sqlite open meets the permission.
    home = tmp_path / "runtime"
    _registered(tmp_path / "beta", home)
    database = tmp_path / "beta" / STORE_DIRECTORY_NAME / STORE_FILE_NAME
    os.chmod(database, 0)
    try:
        _refused_as_unreadable(home, database, "OperationalError")
    finally:
        os.chmod(database, 0o600)


def test_a_store_file_sqlite_cannot_read_is_refused_at_the_identity_and_left_as_it_is(tmp_path: Path) -> None:
    # The open succeeds (SQLite reads nothing until asked), and reading the identity meets a file that is no database.
    home = tmp_path / "runtime"
    _registered(tmp_path / "beta", home)
    database = tmp_path / "beta" / STORE_DIRECTORY_NAME / STORE_FILE_NAME
    for companion in (Path(f"{database}-wal"), Path(f"{database}-shm")):
        companion.unlink(missing_ok=True)
    database.write_bytes(b"not a database " * 64)
    before = _digest(database)

    _refused_as_unreadable(home, database, "DatabaseError")

    assert _digest(database) == before


# an opening refused after it was made lets go of what it holds. On Windows that is
# SQLite's SHARED bytes on a handle of the store file; the refusal's traceback keeps the refused frame
# alive, so a handle it did not let go would still stand when the checks below run.


def test_a_stale_refusal_after_the_open_lets_the_owner_close_delete_its_wal(tmp_path: Path) -> None:
    home = tmp_path / "runtime"
    _registered(tmp_path / "beta", home)
    database = tmp_path / "beta" / STORE_DIRECTORY_NAME / STORE_FILE_NAME
    assert not Path(f"{database}-wal").exists()  # the opening is immutable and, on Windows, takes the shared bytes
    (entry,) = ProjectRegistry(home).entries()
    ProjectRegistry(home).replace_entries((RegistryEntry(
        store_id="f" * 32, mode=entry.mode, name="beta", registered_at=1.0, registered_from=entry.registered_from,
        store_directory=entry.store_directory),))

    with pytest.raises(OtherProjectRefused) as refused:
        open_other_project("beta", home, own_store_id="0" * 32)
    assert refused.value.reason_tag == PROJECT_REGISTRY_STALE

    owner = open_database(str(database))
    try:
        owner.execute("CREATE TABLE refusal_release_probe (x)")
        owner.commit()
    finally:
        owner.close()  # the close checkpoints and deletes the -wal only under SQLite's EXCLUSIVE lock
    assert not Path(f"{database}-wal").exists()


def test_an_identity_refusal_after_the_open_leaves_no_handle_on_the_store_file(tmp_path: Path) -> None:
    home = tmp_path / "runtime"
    _registered(tmp_path / "beta", home)
    database = tmp_path / "beta" / STORE_DIRECTORY_NAME / STORE_FILE_NAME
    database.write_bytes(b"not a database " * 64)

    with pytest.raises(OtherProjectUnreadable) as refused:
        open_other_project("beta", home, own_store_id="0" * 32)
    assert refused.value.reason_tag == OTHER_PROJECT_UNREADABLE

    # A Windows handle opened without delete sharing keeps the file from being moved while it stands.
    moved = database.with_name("moved.sqlite3")
    os.replace(database, moved)
    os.replace(moved, database)
