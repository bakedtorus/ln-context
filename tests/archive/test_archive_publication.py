"""Competing processes publish complete snapshots under one destination lock."""
import json
import multiprocessing
import pytest

from environment_plugin import skip_unless
from pathlib import Path
from typing import Any

from lncontext.body.product_stage_ids import (
    CONCEPT_ID,
)
from lncontext.body.schema import install_schema
from lncontext.body.item_store import ItemStore
from lncontext.body.edge_store import EdgeStore
from lncontext.body.citation_role_store import CitationRoleStore
from lncontext.body.product_stages import product_process_definition
from lncontext.body.projection import Projection
from lncontext.body.reflection_closure import ReflectionClosure
from lncontext.body.tree_state_table import TreeStateTable
from lncontext.store.birth import Birth

from lncontext.archive.cli import main as archive_main
from lncontext.archive.store_archive import StoreArchive
from lncontext.store.sqlite_database import open_database


def _publish(database: str, destination: str, first: bool,
             entered: Any, release: Any, blocked: Any) -> None:
    from lnportableio import file_lock
    from lncontext.archive import store_archive

    original_swap = store_archive.swap_directories
    original_acquire = file_lock.acquire_backend

    def observed_swap(target: Path, incoming: Path, previous: Path) -> None:
        entered.set()
        if first and not release.wait(20):
            raise RuntimeError("publication barrier timed out")
        original_swap(target, incoming, previous)

    def observed_acquire(stream: Any) -> None:
        try:
            original_acquire(stream)
        except OSError as error:
            if error.errno in file_lock.CONTENDED_ERRNOS:
                blocked.set()
            raise

    store_archive.swap_directories = observed_swap
    file_lock.acquire_backend = observed_acquire
    connection = open_database(database)
    try:
        StoreArchive(connection).export_to(Path(destination))
    finally:
        connection.close()


def _files(path: Path) -> dict[str, bytes]:
    return {one.name: one.read_bytes() for one in path.iterdir()}


@pytest.mark.parametrize("through_link", [False, True])
def test_two_processes_publish_one_whole_snapshot(tmp_path: Path, through_link: bool) -> None:
    databases = []
    expected = []
    for index in range(2):
        database = tmp_path / f"source-{index}.sqlite3"
        connection = open_database(str(database))
        try:
            install_schema(connection)
            items = ItemStore(connection)
            number = index + 1
            body = f"source {index} body"
            items.append_revision(
                birth=Birth(1000 + index), item_no=number, verb="add",
                gist=f"source {index}", body=body, body_digest=ItemStore.digest_of(body),
                captured_at=float(number), stage_tag=CONCEPT_ID, actor="test",
            )
            connection.execute(
                "INSERT INTO derivation (item_no, born_parent, current_parent) VALUES (?, 0, 0)",
                (number,),
            )
            edges = EdgeStore(connection)
            closure = ReflectionClosure(items, edges, CitationRoleStore(connection), product_process_definition())
            TreeStateTable(connection, Projection(items, edges, closure)).rebuild()
            connection.commit()
        finally:
            connection.close()
        snapshot = tmp_path / f"expected-{index}"
        assert archive_main(["export", str(database), str(snapshot)]) == 0
        databases.append(database)
        expected.append(_files(snapshot))
    context = multiprocessing.get_context("spawn")
    entered = [context.Event(), context.Event()]
    release = context.Event()
    blocked = context.Event()
    destination = tmp_path / "shared-backup"
    alias = tmp_path / "linked-backup"
    skip_unless("symlink_privilege", reason="plants a symbolic link")
    alias.symlink_to(destination, target_is_directory=True)
    workers = [context.Process(target=_publish,
                               args=(str(database), str(alias if through_link and index else destination), index == 0,
                                     entered[index], release, blocked))
               for index, database in enumerate(databases)]
    assert expected[0]["item_revision.jsonl"] != expected[1]["item_revision.jsonl"]
    assert expected[0]["derivation.jsonl"] != expected[1]["derivation.jsonl"]
    try:
        workers[0].start()
        assert entered[0].wait(20), "first process holds publication lock before rename"
        workers[1].start()
        assert blocked.wait(20), "second process actually attempted and was denied the lock"
        assert not entered[1].is_set(), "second process cannot enter swap while first holds lock"
        release.set()
        for worker in workers:
            worker.join(20)
            assert worker.exitcode == 0
        assert entered[1].is_set()
    finally:
        release.set()
        for worker in workers:
            if worker.is_alive():
                worker.terminate()
            if worker.pid is not None:
                worker.join(5)
    assert _files(destination) in expected
    restored = tmp_path / "restored.sqlite3"
    assert archive_main(["import", str(restored), str(destination)]) == 0
    again = tmp_path / "again"
    assert archive_main(["export", str(restored), str(again)]) == 0
    after, before = _files(again), _files(destination)
    restored_identity = json.loads(after.pop("store_identity.jsonl"))
    source_identity = json.loads(before.pop("store_identity.jsonl"))
    assert restored_identity["incarnation"] != source_identity["incarnation"]
    assert restored_identity["store_id"] == source_identity["store_id"]
    assert after == before
    assert alias.is_symlink()
    assert not list(tmp_path.glob("shared-backup.previous-*"))
