"""One process owns a store: the OS lock beside it, counted inside the owner, refused to every other process.

* a memory or URI store has no file and passes without a lock;
* inside one process holds nest: the first takes ``store.lock``, the last release lets it go, a second release of one
  hold does nothing;
* a second OS process that takes the store (directly, through ``ServiceAssembly.open`` or through a write CLI) is
  refused at once with :class:`StoreAlreadyOwnedError` naming the store and its lock, and holds
  nothing afterwards; once the owner lets go, the store can be taken again;
* a ``ServiceAssembly.open`` that fails after taking the store lets it go, and ``stop`` lets it go last;
* the assembly's hold is exclusive: a second assembly of the same store in the same process is refused
  ``within_process`` before it opens anything, while counted CLI holds still nest; a ``stop`` whose writer fails still
  closes the read connection and the index and keeps the store held until a retried stop closes everything; a
  hold taken under another process id counts for nothing; ``migrate_site``, ``stage_definition_outcome`` and ``open_for_migration`` change nothing (journal mode,
  answer file, cache) when another process owns the store.

The second process is real (``store_owner_child.py``): ``flock`` binds to an open file description, so only another
process shows the refusal the OS gives.
"""

from __future__ import annotations

import io
import os
import sqlite3
import subprocess
import sys
import threading
from pathlib import Path
from typing import Iterator, List

import pytest
from surface_stage import FakeEmbedder, stage_settings

from test_store_stage_migration import _old_site, _product_names

from lncontext.archive.cli import main as archive_main
from lncontext.body.stage_names_answer import ANSWER_FILE_NAME
from lncontext.store.store_ownership import (
    STORE_LOCK_NAME,
    StoreAlreadyOwnedError,
    acquire_store,
    held_count,
    holds_exclusively,
    store_lock_path,
    store_ownership,
)
from lncontext.store.store_qualification import CACHE_FILE_NAME, STORE_FILE_NAME
from lncontextservice.installer.index_form_step import HeldStore, index_form_outcome, open_for_migration
from lncontextservice.installer.stage_definition_step import stage_definition_outcome
from lncontextservice.installer.store_label_step import store_label_step
from lncontextservice.surface.service_assembly import ServiceAssembly
from lncontextservice.surface.store_stage_migration import migrate_site
from lninstallbase.install_outcome import STATE_FAILED

ROOT = Path(__file__).resolve().parents[2]
CHILD = Path(__file__).with_name("store_owner_child.py")

pytestmark = pytest.mark.environment("posix", reason="the owner child is held open on its standard input")


class Owner:
    """A child process that owns the store until :meth:`let_go`."""

    def __init__(self, mode: str, database: Path) -> None:
        env = {**os.environ, "PYTHONPATH": os.pathsep.join(filter(None, (str(ROOT / "src"), os.environ.get("PYTHONPATH"))))}
        self.process = subprocess.Popen([sys.executable, str(CHILD), mode, str(database)], stdin=subprocess.PIPE,
                                        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env,
                                        encoding="utf-8")
        assert self.process.stdout is not None
        self.first_line = self.process.stdout.readline().strip()

    def let_go(self) -> List[str]:
        assert self.process.stdin is not None and self.process.stdout is not None
        self.process.stdin.close()
        rest = self.process.stdout.read().split()
        self.process.wait(timeout=60)
        return rest


@pytest.fixture
def database(tmp_path: Path) -> Path:
    site = tmp_path / "project" / ".ln_context"
    site.mkdir(parents=True)
    return site / STORE_FILE_NAME


@pytest.fixture
def owner(database: Path) -> Iterator[Owner]:
    held = Owner("hold", database)
    assert held.first_line == "READY", held.process.stderr.read() if held.process.stderr else held.first_line
    try:
        yield held
    finally:
        if held.process.poll() is None:
            held.let_go()


@pytest.mark.parametrize("database_path", ["", ":memory:", "file:memdb1?mode=memory&cache=shared"])
def test_a_store_that_is_no_file_takes_no_lock(database_path: str, tmp_path: Path,
                                               monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    with store_ownership(database_path) as hold:
        assert hold.holds_lock() is False
        assert held_count(database_path) == 0
    assert list(tmp_path.iterdir()) == []


def test_holds_nest_in_one_process_and_the_last_release_lets_the_lock_go(database: Path) -> None:
    first = acquire_store(str(database))
    second = acquire_store(str(database.with_name("other.sqlite3")))  # the same directory is the same store lock
    assert store_lock_path(str(database)) == database.parent / STORE_LOCK_NAME
    assert (database.parent / STORE_LOCK_NAME).is_file()
    assert held_count(str(database)) == 2
    first.release()
    first.release()  # a second release of one hold does nothing
    assert held_count(str(database)) == 1
    refused = Owner("hold", database)
    assert refused.first_line.startswith("REFUSED "), "this process still holds the store"
    refused.process.wait(timeout=60)
    second.release()
    assert held_count(str(database)) == 0
    taken = Owner("hold", database)
    assert taken.first_line == "READY", "the last release let the OS lock go"
    assert taken.let_go() == ["RELEASED"]


def test_a_second_process_is_refused_at_once_and_holds_nothing(database: Path, owner: Owner) -> None:
    with pytest.raises(StoreAlreadyOwnedError) as refused:
        acquire_store(str(database))
    assert refused.value.database_path == str(database)
    assert refused.value.lock_path == database.parent.resolve() / STORE_LOCK_NAME
    message = str(refused.value)
    assert str(database) in message and STORE_LOCK_NAME in message and "one local owner process" in message
    assert held_count(str(database)) == 0
    assert owner.let_go() == ["RELEASED"]
    with store_ownership(str(database)) as hold:
        assert hold.holds_lock() is True and held_count(str(database)) == 1
    assert held_count(str(database)) == 0


def test_the_write_clis_are_refused_while_another_process_owns_the_store(database: Path, owner: Owner,
                                                                         tmp_path: Path) -> None:
    out = io.StringIO()
    assert archive_main(["export", str(database), str(tmp_path / "export")], sink=out) == 1
    assert out.getvalue().startswith("export refused — ") and "owned by another process" in out.getvalue()
    assert not (tmp_path / "export").exists()
    labelled = store_label_step(database.parent.parent)
    assert labelled.acted is False and "owned by another process" in labelled.detail
    assert not database.exists(), "nothing opened the store"
    assert held_count(str(database)) == 0


def test_service_assembly_in_a_second_process_is_refused_before_it_opens_anything(database: Path,
                                                                                  tmp_path: Path) -> None:
    first = Owner("assembly", database)
    assert first.first_line == "READY", first.process.stderr.read() if first.process.stderr else first.first_line
    threads_before = {thread.ident for thread in threading.enumerate()}
    with pytest.raises(StoreAlreadyOwnedError):
        ServiceAssembly.open(database_path=str(database), cache_path=str(tmp_path / "cache"),
                             settings=stage_settings(), embedder=FakeEmbedder())
    assert {thread.ident for thread in threading.enumerate()} == threads_before, "no writer or fill thread started"
    assert not (tmp_path / "cache").exists() or not any((tmp_path / "cache").iterdir())
    assert held_count(str(database)) == 0
    assert first.let_go() == ["RELEASED"]
    assembly = ServiceAssembly.open(database_path=str(database), cache_path=str(tmp_path / "cache"),
                                    settings=stage_settings(), embedder=FakeEmbedder())
    assert held_count(str(database)) == 1
    assembly.stop()
    assert held_count(str(database)) == 0


def _assembly(database: Path, cache: Path) -> ServiceAssembly:
    return ServiceAssembly.open(database_path=str(database), cache_path=str(cache), settings=stage_settings(),
                                embedder=FakeEmbedder())


def test_a_second_assembly_in_one_process_is_refused_and_cli_holds_still_nest(database: Path, tmp_path: Path) -> None:
    one = _assembly(database, tmp_path / "cache-1")
    assert holds_exclusively(str(database)) is True
    threads_before = {thread.ident for thread in threading.enumerate()}
    with pytest.raises(StoreAlreadyOwnedError) as refused:
        _assembly(database, tmp_path / "cache-2")
    assert refused.value.within_process is True
    assert "this process" in str(refused.value)
    assert {thread.ident for thread in threading.enumerate()} == threads_before, "no second writer thread started"
    assert not (tmp_path / "cache-2").exists() or not any((tmp_path / "cache-2").iterdir())
    assert held_count(str(database)) == 1
    with store_ownership(str(database)):  # a writer CLI the running assembly calls still passes
        assert held_count(str(database)) == 2
    assert one._read_ctx.items().latest_birth() >= 0  # the first assembly still reads
    one.stop()
    assert held_count(str(database)) == 0 and holds_exclusively(str(database)) is False
    two = _assembly(database, tmp_path / "cache-2")
    assert held_count(str(database)) == 1
    two.stop()
    two.stop()  # a second stop releases nothing twice
    assert held_count(str(database)) == 0


def test_a_stop_whose_writer_fails_closes_the_rest_and_keeps_the_store(database: Path, tmp_path: Path,
                                                                     monkeypatch: pytest.MonkeyPatch) -> None:
    assembly = _assembly(database, tmp_path / "cache")
    writer_stop = assembly._writer.stop
    index_closes: List[str] = []
    index_close = assembly._indexer.close

    def close_index() -> None:
        index_closes.append("closed")
        index_close()

    monkeypatch.setattr(assembly._indexer, "close", close_index)
    failing = [True]

    def stop_writer() -> None:
        if failing[0]:
            raise RuntimeError("DurableWriter: context close failed (injected)")
        writer_stop()

    monkeypatch.setattr(assembly._writer, "stop", stop_writer)
    with pytest.raises(RuntimeError, match="writer unclosed .*injected") as raised:
        assembly.stop()
    assert "injected" in str(raised.value.__cause__)
    with pytest.raises(sqlite3.ProgrammingError):
        assembly._read_ctx.items().latest_birth()  # the read connection was closed all the same
    assert index_closes == ["closed"], "the index was closed all the same"
    assert held_count(str(database)) == 1, "the store stays held while a part is unclosed"
    refused = Owner("hold", database)
    assert refused.first_line.startswith("REFUSED "), "no other process may own the store yet"
    refused.process.wait(timeout=60)
    failing[0] = False
    assembly.stop()  # the retry closes only what is left: the writer
    assert index_closes == ["closed"]
    assert held_count(str(database)) == 0
    taken = Owner("hold", database)
    assert taken.first_line == "READY"
    assert taken.let_go() == ["RELEASED"]


def test_a_hold_taken_under_another_process_id_counts_for_nothing_here(
    database: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """What a child that inherited the parent's memory reads: the holds name the parent's id, not its own."""
    hold = acquire_store(str(database))
    parent = os.getpid()
    with monkeypatch.context() as child:
        child.setattr("lncontext.store.store_ownership.os.getpid", lambda: parent + 1)
        assert hold.holds_lock() is False
        assert held_count(str(database)) == 0
    assert hold.holds_lock() is True and held_count(str(database)) == 1
    refused = Owner("hold", database)
    assert refused.first_line.startswith("REFUSED "), "the parent still holds the OS lock"
    refused.process.wait(timeout=60)
    hold.release()
    assert held_count(str(database)) == 0


def _journal_mode(database: Path) -> str:
    connection = sqlite3.connect(database)
    try:
        return str(connection.execute("PRAGMA journal_mode").fetchone()[0])
    finally:
        connection.close()


def _old_store_in_delete_journal(tmp_path: Path) -> Path:
    site = _old_site(tmp_path / "project", _product_names())
    connection = sqlite3.connect(site / STORE_FILE_NAME)
    connection.execute("PRAGMA journal_mode = DELETE")
    connection.close()
    assert _journal_mode(site / STORE_FILE_NAME) == "delete"
    return site


def test_a_refused_migration_leaves_the_journal_mode(tmp_path: Path) -> None:
    site = _old_store_in_delete_journal(tmp_path)
    owner = Owner("hold", site / STORE_FILE_NAME)
    assert owner.first_line == "READY"
    try:
        with pytest.raises(StoreAlreadyOwnedError):
            migrate_site(site)
        assert _journal_mode(site / STORE_FILE_NAME) == "delete"
    finally:
        assert owner.let_go() == ["RELEASED"]
    assert migrate_site(site, answer=True).moved is True


def test_a_refused_stage_definition_writes_no_answer(tmp_path: Path) -> None:
    site = _old_store_in_delete_journal(tmp_path)
    owner = Owner("hold", site / STORE_FILE_NAME)
    assert owner.first_line == "READY"
    try:
        outcome = stage_definition_outcome(site, answer=True)
        assert outcome.state == STATE_FAILED and "another process" in outcome.why
        assert not (site / ANSWER_FILE_NAME).exists()
        assert _journal_mode(site / STORE_FILE_NAME) == "delete"
    finally:
        assert owner.let_go() == ["RELEASED"]
    assert held_count(str(site / STORE_FILE_NAME)) == 0


def test_the_index_form_step_is_refused_before_it_opens_the_store(database: Path, tmp_path: Path) -> None:
    _assembly(database, tmp_path / "cache").stop()  # a store that stands
    site = database.parent
    owner = Owner("hold", database)
    assert owner.first_line == "READY"
    store = HeldStore(directory=site, embed_host="http://127.0.0.1:9", origin="test")
    try:
        with pytest.raises(StoreAlreadyOwnedError):
            with open_for_migration(store, stage_settings()):
                pytest.fail("the store was opened while another process owns it")
        outcome = index_form_outcome(store, lambda held: open_for_migration(held, stage_settings()))
        assert outcome.state == STATE_FAILED and "another process" in outcome.why
        assert not (site / CACHE_FILE_NAME).exists(), "no embedding cache was opened"
    finally:
        assert owner.let_go() == ["RELEASED"]
    assert held_count(str(database)) == 0


def test_a_failed_open_lets_the_store_go(database: Path, tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="embed_host"):
        # No embedder and no host: the open fails after it took the store and opened the read connection.
        ServiceAssembly.open(database_path=str(database), cache_path=str(tmp_path / "cache"), settings=stage_settings())
    assert held_count(str(database)) == 0
    taken = Owner("hold", database)
    assert taken.first_line == "READY", "the OS lock was let go"
    assert taken.let_go() == ["RELEASED"]
