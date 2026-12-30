"""A read-only opening that writes no file beside another process's SQLite file.

* a snapshot of a WAL database whose owner closed it is immutable and makes no -wal or -shm, during or after the read;
* with the owner open (a -wal stands) it is mode=ro and sees the rows still in the WAL;
* a write by the owner during an immutable read is said by :meth:`ReadOnlyOpening.changed`, and the next opening reads
  the new state;
* in a directory this account cannot write, the closed WAL database is still read;
* :func:`read_read_only` reads again once when the owner wrote meanwhile, and says so loudly when it wrote under both
  reads — nothing is kept from a read the file moved under;
* a ``?`` or ``#`` in the path stays part of the path;
* an owner write inside the read is read again on every one of 50 stores, on every platform — on Windows through the
  shared bytes the opening holds, which keep the owner's close from deleting its ``-wal``;
* on Windows, while an immutable opening holds the shared bytes another handle cannot take SQLite's EXCLUSIVE lock,
  and after :meth:`ReadOnlyOpening.release` it can; an owner holding EXCLUSIVE makes every read refused and
  :class:`ReadMovedWhileRead` loud; a lock that fails for another reason is refused the same way and logged.
"""

from __future__ import annotations

import logging
import sqlite3
import sys
from pathlib import Path
from typing import List

import pytest

from lnportableio.sqlite_read_only import READ_ATTEMPTS, ReadMovedWhileRead, open_read_only, read_read_only


def _owned_wal_database(directory: Path) -> Path:
    path = directory / "store.sqlite3"
    owner = sqlite3.connect(str(path))
    owner.execute("PRAGMA journal_mode=WAL")
    owner.execute("CREATE TABLE t (x)")
    owner.execute("INSERT INTO t VALUES (1), (2)")
    owner.commit()
    owner.close()
    return path


def _names(directory: Path) -> List[str]:
    return sorted(path.name for path in directory.iterdir())


def test_a_closed_wal_database_is_read_immutable_and_nothing_is_made_beside_it(tmp_path: Path) -> None:
    path = _owned_wal_database(tmp_path)
    assert _names(tmp_path) == ["store.sqlite3"]

    connection, opening = open_read_only(path)
    try:
        assert connection.execute("SELECT count(*) FROM t").fetchone() == (2,)
        assert _names(tmp_path) == ["store.sqlite3"]
    finally:
        connection.close()

    assert opening.immutable and opening.changed() is None
    opening.release()
    assert _names(tmp_path) == ["store.sqlite3"]


def test_with_the_owner_open_the_opening_reads_the_rows_still_in_the_wal(tmp_path: Path) -> None:
    path = _owned_wal_database(tmp_path)
    owner = sqlite3.connect(str(path))
    try:
        owner.execute("INSERT INTO t VALUES (3)")
        owner.commit()
        connection, opening = open_read_only(path)
        try:
            assert connection.execute("SELECT count(*) FROM t").fetchone() == (3,)
        finally:
            connection.close()
        assert not opening.immutable and opening.changed() is None and opening.guard is None
        opening.release()
    finally:
        owner.close()


def test_an_owner_writing_during_an_immutable_read_is_said_and_the_next_opening_reads_it(tmp_path: Path) -> None:
    path = _owned_wal_database(tmp_path)
    connection, opening = open_read_only(path)
    try:
        assert connection.execute("SELECT count(*) FROM t").fetchone() == (2,)
        owner = sqlite3.connect(str(path))
        owner.execute("INSERT INTO t VALUES (3)")
        owner.commit()
        moved = opening.changed()
        owner.close()
    finally:
        connection.close()
        opening.release()

    assert moved is not None and "owner" in moved
    again, fresh = open_read_only(path)
    try:
        assert again.execute("SELECT count(*) FROM t").fetchone() == (3,)
    finally:
        again.close()
    assert fresh.changed() is None
    fresh.release()


@pytest.mark.environment("not_root", reason="a directory this account cannot write stops only POSIX non-root")
def test_a_closed_wal_database_in_a_directory_this_account_cannot_write_is_read(tmp_path: Path) -> None:
    path = _owned_wal_database(tmp_path)
    tmp_path.chmod(0o555)
    try:
        connection, opening = open_read_only(path)
        try:
            assert connection.execute("SELECT count(*) FROM t").fetchone() == (2,)
        finally:
            connection.close()
            opening.release()
    finally:
        tmp_path.chmod(0o755)
    assert opening.immutable and _names(tmp_path) == ["store.sqlite3"]


def _owner_writes(path: Path, value: int) -> None:
    owner = sqlite3.connect(str(path))
    try:
        owner.execute("INSERT INTO t VALUES (?)", (value,))
        owner.commit()
    finally:
        owner.close()


OWNER_LEFT_ON_WINDOWS = ["store.sqlite3", "store.sqlite3-shm", "store.sqlite3-wal"]


def _nothing_of_the_reader_stays(directory: Path) -> None:
    """On POSIX nothing stands beside the store. On Windows the owner that wrote under the held shared bytes could not
    delete its own -wal and -shm; its next close does, and then nothing stands either."""
    if sys.platform == "win32":
        assert _names(directory) == OWNER_LEFT_ON_WINDOWS
        # A connection opens the WAL only when it reads; its close then checkpoints and deletes the -wal and -shm.
        owner = sqlite3.connect(str(directory / "store.sqlite3"))
        try:
            owner.execute("SELECT count(*) FROM t").fetchone()
        finally:
            owner.close()
    assert _names(directory) == ["store.sqlite3"]


def test_a_read_the_owner_wrote_under_is_read_again_on_a_new_opening(tmp_path: Path) -> None:
    path = _owned_wal_database(tmp_path)
    seen: List[int] = []

    def read(connection: sqlite3.Connection) -> int:
        count = int(connection.execute("SELECT count(*) FROM t").fetchone()[0])
        seen.append(count)
        if len(seen) == 1:
            _owner_writes(path, 3)
        return count

    assert read_read_only(path, read) == 3
    assert seen == [2, 3]
    _nothing_of_the_reader_stays(tmp_path)


@pytest.mark.environment("posix", reason="on Windows the owner's -wal stays after the first read, so the second "
                                         "opening is mode=ro and stands; the Windows loud case is an owner holding "
                                         "EXCLUSIVE")
def test_an_owner_writing_under_every_read_is_said_loudly_and_nothing_is_kept(tmp_path: Path) -> None:
    path = _owned_wal_database(tmp_path)
    reads: List[int] = []

    def read(connection: sqlite3.Connection) -> int:
        reads.append(int(connection.execute("SELECT count(*) FROM t").fetchone()[0]))
        _owner_writes(path, 10 + len(reads))
        return reads[-1]

    with pytest.raises(ReadMovedWhileRead) as moved:
        read_read_only(path, read)

    assert len(reads) == READ_ATTEMPTS and "store.sqlite3" in str(moved.value)
    again = read_read_only(path, lambda connection: int(connection.execute("SELECT count(*) FROM t").fetchone()[0]))
    assert again == 2 + READ_ATTEMPTS


def test_a_question_mark_or_hash_in_the_path_stays_part_of_the_path(tmp_path: Path) -> None:
    # A Windows file name cannot hold «?»; there the same URI case stands with «#» and «%».
    directory = tmp_path / ("odd#name%1" if sys.platform == "win32" else "odd?name#1")
    directory.mkdir()
    path = _owned_wal_database(directory)

    assert read_read_only(path, lambda connection: connection.execute("SELECT count(*) FROM t").fetchone()) == (2,)
    assert _names(directory) == ["store.sqlite3"]


READ_AGAIN_STORES = 50


def test_an_owner_write_inside_the_read_is_read_again_on_every_store(tmp_path: Path) -> None:
    # Windows NTFS mtime missed about a third of these writes; the shared bytes catch each.
    missed = []
    for index in range(READ_AGAIN_STORES):
        directory = tmp_path / str(index)
        directory.mkdir()
        path = _owned_wal_database(directory)
        seen: List[int] = []

        def read(connection: sqlite3.Connection) -> int:
            count = int(connection.execute("SELECT count(*) FROM t").fetchone()[0])
            seen.append(count)
            if len(seen) == 1:
                _owner_writes(path, 3)
            return count

        if read_read_only(path, read) != 3 or seen != [2, 3]:
            missed.append((index, seen))
    assert missed == []


def _rollback_database(directory: Path) -> Path:
    # A rollback-journal database: SQLite's own EXCLUSIVE lock on its file is what a write takes.
    path = directory / "store.sqlite3"
    owner = sqlite3.connect(str(path))
    owner.execute("CREATE TABLE t (x)")
    owner.execute("INSERT INTO t VALUES (1), (2)")
    owner.commit()
    owner.close()
    return path


def _takes_exclusive(path: Path) -> bool:
    other = sqlite3.connect(str(path), timeout=0, isolation_level=None)
    try:
        other.execute("BEGIN EXCLUSIVE")
        other.execute("ROLLBACK")
        return True
    except sqlite3.OperationalError as locked:
        assert "locked" in str(locked)
        return False
    finally:
        other.close()


@pytest.mark.environment("windows", reason="the shared bytes are held on Windows only")
def test_the_held_shared_bytes_refuse_an_exclusive_lock_until_released_and_keep_the_wal(tmp_path: Path) -> None:
    rollback = _rollback_database(tmp_path)
    connection, opening = open_read_only(rollback)
    try:
        assert opening.immutable and opening.guard is not None and opening.guard.held
        assert not _takes_exclusive(rollback)
    finally:
        connection.close()
        opening.release()
    assert _takes_exclusive(rollback)
    opening.release()  # a second release does nothing

    wal_directory = tmp_path / "wal"
    wal_directory.mkdir()
    path = _owned_wal_database(wal_directory)
    connection, opening = open_read_only(path)
    try:
        _owner_writes(path, 3)
        assert _names(wal_directory) == OWNER_LEFT_ON_WINDOWS
        moved = opening.changed()
    finally:
        connection.close()
        opening.release()
    assert moved is not None and "-wal appeared" in moved
    _owner_writes(path, 4)  # the next owner close checkpoints and deletes the -wal again
    assert _names(wal_directory) == ["store.sqlite3"]


@pytest.mark.environment("windows", reason="the shared bytes are held on Windows only")
def test_an_owner_holding_exclusive_makes_every_read_refused_and_loud(tmp_path: Path,
                                                                     caplog: pytest.LogCaptureFixture) -> None:
    path = _rollback_database(tmp_path)
    owner = sqlite3.connect(str(path), isolation_level=None)
    reads: List[int] = []
    try:
        owner.execute("BEGIN EXCLUSIVE")
        caplog.set_level(logging.INFO, logger="lnportableio")
        with pytest.raises(ReadMovedWhileRead) as moved:
            read_read_only(path, lambda connection: reads.append(1))
    finally:
        owner.execute("ROLLBACK")
        owner.close()
    assert len(reads) == READ_ATTEMPTS and "its owner is writing" in str(moved.value)
    assert any("why=owner_exclusive" in record.getMessage() for record in caplog.records)
    assert any("why=read_moved" in record.getMessage() for record in caplog.records)
    # The owner let go: the next read stands, and nothing was left beside the store.
    assert read_read_only(path, lambda connection: connection.execute("SELECT count(*) FROM t").fetchone()) == (2,)
    assert _names(tmp_path) == ["store.sqlite3"]


@pytest.mark.environment("windows", reason="the shared bytes are held on Windows only")
def test_a_lock_failing_for_another_reason_is_refused_and_logged_as_an_error(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    from lnportableio import sqlite_shared_byte_lock

    path = _owned_wal_database(tmp_path)
    monkeypatch.setattr(sqlite_shared_byte_lock, "_lock", lambda stream: 1)  # ERROR_INVALID_FUNCTION, as on a share
    caplog.set_level(logging.ERROR, logger="lnportableio")
    with pytest.raises(ReadMovedWhileRead) as moved:
        read_read_only(path, lambda connection: connection.execute("SELECT count(*) FROM t").fetchone())
    assert "Windows error 1" in str(moved.value)
    assert any("why=lock_failed" in record.getMessage() for record in caplog.records)
    monkeypatch.undo()
    assert read_read_only(path, lambda connection: connection.execute("SELECT count(*) FROM t").fetchone()) == (2,)


@pytest.mark.environment("windows", reason="the owner's -wal kept by the held shared bytes")
def test_on_windows_the_read_after_an_owner_write_is_a_mode_ro_read_of_the_kept_wal_and_stands(tmp_path: Path) -> None:
    path = _owned_wal_database(tmp_path)
    reads: List[int] = []

    def read(connection: sqlite3.Connection) -> int:
        reads.append(int(connection.execute("SELECT count(*) FROM t").fetchone()[0]))
        _owner_writes(path, 10 + len(reads))
        return reads[-1]

    # The first read is thrown away (its owner's -wal stayed); the second reads that -wal under mode=ro, a snapshot
    # sqlite keeps consistent itself, so its answer stands even though the owner wrote again.
    assert read_read_only(path, read) == 3
    assert reads == [2, 3]
    _nothing_of_the_reader_stays(tmp_path)
    assert read_read_only(path, lambda connection: int(connection.execute("SELECT count(*) FROM t").fetchone()[0])) == 4
