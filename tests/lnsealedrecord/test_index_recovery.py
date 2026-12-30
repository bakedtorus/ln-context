"""The file lifecycle spans pointer selection, use and publication."""
from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
import threading
from pathlib import Path

import pytest
from index_stage import open_index, pieces

from lnportableio.file_lock import HeldFileLock
from lnsealedrecord.index_ledger import IndexLedger, IndexLedgerBroken
from lnsealedrecord.index_access import IndexAccess
from lnsealedrecord.result_breadth import ResultBreadth
from lnsealedrecord.routing_epoch import RoutingEpoch

CHILD = Path(__file__).with_name("index_race_child.py")


def spawn(mode, root):
    return subprocess.Popen(
        [sys.executable, str(CHILD), mode, str(root)],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}, encoding="utf-8"
    )


def ready(child):
    # A thread reads the barrier line, so the wait holds where select takes only sockets.
    line = []
    reader = threading.Thread(target=lambda: line.append(child.stdout.readline()), daemon=True)
    reader.start()
    reader.join(10)
    assert line, "child barrier timed out"
    assert line[0].strip() == "ready"


def finish(child, release=True):
    out, err = child.communicate("go\n" if release else None, timeout=15)
    assert child.returncode == 0, err
    assert "done" in out


def plant(root):
    index = open_index(root)
    index.admit(1, pieces(1, 1), [[1., 0.]])
    return index


def corrupt_error(code=sqlite3.SQLITE_CORRUPT):
    failure = sqlite3.DatabaseError("synthetic sqlite failure")
    failure.sqlite_errorcode = code
    return failure


def test_stale_rebuilder_cannot_delete_the_active_pair(tmp_path):
    index = plant(tmp_path)
    child = spawn("stale-rebuild", tmp_path)
    try:
        ready(child)
        index.rebuild()
        index.admit(2, pieces(2, 1), [[0., 1.]])
        active = index._layout.current_pair()
        finish(child)
        assert index.live_items() == {1, 2}
        assert index._layout.current_pair() > active
        assert index._layout.ledger_path(active).exists()
        assert index._layout.matrix_path(active).exists()
    finally:
        if child.poll() is None:
            child.kill()
            child.communicate()
        index.close()


def test_writer_keeps_pair_locked_until_its_commit(tmp_path):
    index = plant(tmp_path)
    child = spawn("paused-writer", tmp_path)
    rebuilder = None
    # The product's lock door says whether a writer holds the pair.
    probe = HeldFileLock(index._layout.directory() / "access.lock")
    try:
        ready(child)
        assert not probe.try_acquire(), "the paused writer does not hold the pair's lock"
        rebuilder = spawn("rebuild", tmp_path)
        # The child opens the index before reporting ready, so it too must wait.
        finish(child)
        ready(rebuilder)
        finish(rebuilder, release=False)
        assert index.live_items() == {1, 999}
        assert index.row_totals() == (2, 2)
        assert probe.try_acquire(), "the pair's lock is still held after both writers ended"
    finally:
        probe.release()
        for process in (child, rebuilder):
            if process is not None and process.poll() is None:
                process.kill()
                process.communicate()
        index.close()


def test_real_broken_ledger_is_retained_and_replaced(tmp_path, caplog):
    index = plant(tmp_path)
    layout = index._layout
    index.close()
    layout.ledger_path(0).write_bytes(b"not a SQLite database")
    sibling = open_index(tmp_path)
    try:
        assert sibling.covered() == 0
        token, pending = sibling.recovery_state()
        assert pending and token > 0
        assert layout.ledger_path(0).read_bytes() == b"not a SQLite database"
        assert "Old files retained" in caplog.text
        sibling.admit(900, pieces(900, 1), [[0., 1.]])
        assert sibling.max_covered_item() == 0
        sibling.rebuild()
        assert sibling.recovery_state() == (token, True)
        assert not sibling.finish_recovery(token + 1)
        assert sibling.finish_recovery(token)
        assert sibling.max_covered_item() == 900
    finally:
        sibling.close()


def test_query_time_corruption_rotates_once_and_exposes_pending(tmp_path, monkeypatch):
    index = plant(tmp_path)
    original = IndexLedger.live_rows
    calls = []

    def fail_old(self, buckets=None):
        calls.append(self.path())
        if self.path().name == "ledger-0.sqlite3":
            raise corrupt_error()
        return original(self, buckets)

    monkeypatch.setattr(IndexLedger, "live_rows", fail_old)
    assert index.search([1., 0.], ResultBreadth()) == []
    assert len(calls) == 1  # Retry sees an empty pair, never repeats the old SQL.
    assert index.recovery_state() == (1, True)
    assert index._layout.ledger_path(0).exists()
    index.close()


@pytest.mark.parametrize("code", [sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED,
                                   sqlite3.SQLITE_IOERR, sqlite3.SQLITE_READONLY,
                                   sqlite3.SQLITE_CONSTRAINT])
def test_non_corruption_errors_never_replace_files(tmp_path, monkeypatch, code):
    index = plant(tmp_path)
    old = index._layout.ledger_path(0).stat().st_ino
    monkeypatch.setattr(IndexLedger, "live_item_count", lambda _: (_ for _ in ()).throw(corrupt_error(code)))
    with pytest.raises(sqlite3.DatabaseError):
        index.covered()
    assert index._layout.current_pair() == 0
    assert index._layout.ledger_path(0).stat().st_ino == old
    index.close()


def test_generation_mismatch_is_not_treated_as_corruption(tmp_path, monkeypatch):
    index = plant(tmp_path)
    index.close()
    sibling = open_index(tmp_path)

    def mismatch(_):
        raise IndexLedgerBroken("generation mismatch")

    monkeypatch.setattr(IndexLedger, "align", mismatch)
    with pytest.raises(IndexLedgerBroken):
        sibling.covered()
    assert index._layout.current_pair() == 0
    sibling.close()


def test_failed_compaction_preserves_current_and_does_not_reuse_partial(tmp_path, monkeypatch):
    index = plant(tmp_path)
    original = index._layout.point_at

    def fail_publish(_):
        raise OSError("synthetic disk failure")

    monkeypatch.setattr(index._layout, "point_at", fail_publish)
    with pytest.raises(OSError):
        index.rebuild()
    assert index._layout.current_pair() == 0
    assert index.live_items() == {1}
    partial = index._layout.ledger_path(1)
    inode = partial.stat().st_ino
    monkeypatch.setattr(index._layout, "point_at", original)
    index.rebuild()
    assert index._layout.current_pair() == 2
    assert partial.stat().st_ino == inode
    assert index.live_items() == {1}
    index.close()


def test_training_result_is_rejected_if_the_pair_changed_during_computation(tmp_path, monkeypatch):
    index = plant(tmp_path)
    original = RoutingEpoch.trained

    def rebuild_during_training(*args, **kwargs):
        index.rebuild()  # Computation must not hold the file lock.
        return original(*args, **kwargs)

    monkeypatch.setattr(RoutingEpoch, "trained", rebuild_during_training)
    assert index.train() is False
    assert index.epoch_number() == 0
    assert index.live_items() == {1}
    index.close()


def test_repeated_corruption_is_bounded_to_one_replacement(tmp_path, monkeypatch):
    index = plant(tmp_path)

    def always_broken(_):
        raise corrupt_error()

    monkeypatch.setattr(IndexLedger, "live_item_count", always_broken)
    with pytest.raises(sqlite3.DatabaseError):
        index.covered()
    assert index._layout.current_pair() == 1
    index.close()


def test_concurrent_writers_and_rebuilds_preserve_all_rows(tmp_path):
    index = plant(tmp_path)
    modes = ["stress-write-100", "stress-write-200", "stress-write-300", "stress-rebuild"]
    children = [spawn(mode, tmp_path) for mode in modes]
    try:
        for child in children:
            finish(child, release=False)
        expected = {1} | {n for start in (100, 200, 300) for n in range(start, start + 30)}
        assert index.live_items() == expected
        ledger, matrix = index._current()
        assert ledger.reading().execute("PRAGMA integrity_check").fetchall() == [("ok",)]
        assert matrix.row_count() == index.row_totals()[0]
        assert len(index.search([1., 0.], ResultBreadth(cap=100))) == len(expected)
    finally:
        for child in children:
            if child.poll() is None:
                child.kill()
                child.communicate()
        index.close()


def test_lock_contention_times_out_without_replacing_the_lock(tmp_path, monkeypatch):
    first, second = IndexAccess(tmp_path), IndexAccess(tmp_path)
    monkeypatch.setattr("lnsealedrecord.index_access.BUSY_WAIT_SECONDS", 0)
    with first.hold():
        inode = (tmp_path / "access.lock").stat().st_ino
        with pytest.raises(TimeoutError):
            with second.hold():
                pytest.fail("second lock acquired while first held")
    with second.hold():
        assert (tmp_path / "access.lock").stat().st_ino == inode
