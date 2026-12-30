"""Real SQLite crash/locking boundaries for request evidence."""

import json
import sqlite3
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from lncontext.archive.archive_manifest import MANIFEST_NAME
from lncontext.archive.store_archive import StoreArchive
from lncontext.body.request_outcome import (
    REQUEST_TABLES,
    EffectRef,
    RequestEvidenceError,
    RequestIdentity,
    RequestOutcome,
    RequestOutcomeStore,
)
from lncontext.body.schema import install_schema
from lncontext.store.sqlite_database import open_database

REQUEST = RequestIdentity("store", "generation", "client", "request", "write", "digest")
REF = EffectRef("reservation_event", "1", 10, 0)
SUCCESS = RequestOutcome("committed", (REF,), (REF,))
SENT = 1_800_000_000.0


def port(connection: sqlite3.Connection, scope: str = "client",
         incarnation: str = "generation") -> RequestOutcomeStore:
    return RequestOutcomeStore(connection, store_id="store",
                               incarnation=incarnation, authorized_scope=scope)


def mutate(connection: sqlite3.Connection) -> None:
    connection.execute(
        "INSERT INTO reservation_event(res_no, kind, at, payload)"
        " VALUES (10, 'opened', 1, '{}')"
    )


@pytest.mark.parametrize("failure_point", ["after_domain", "after_receipt", "after_commit"])
def test_connection_loss_never_leaves_partial_success(tmp_path: Path,
                                                      failure_point: str) -> None:
    path = str(tmp_path / "store.sqlite3")
    writer = open_database(path)
    install_schema(writer)
    writer.execute("BEGIN IMMEDIATE")
    mutate(writer)
    if failure_point != "after_domain":
        port(writer).append(REQUEST, SUCCESS, SENT)
    if failure_point == "after_commit":
        writer.commit()
    writer.close()  # crash-like loss before the caller receives a response
    reader = open_database(path)
    try:
        count = reader.execute("SELECT count(*) FROM reservation_event").fetchone()[0]
        receipt = port(reader).inspect(REQUEST)
        assert (count, receipt) == ((1, SUCCESS) if failure_point == "after_commit"
                                    else (0, None))
    finally:
        reader.close()


def test_receipt_insert_failure_rolls_back_domain_and_receipt(connection: sqlite3.Connection) -> None:
    connection.execute(
        "CREATE TRIGGER fail_effect BEFORE INSERT ON request_effect_ref"
        " BEGIN SELECT RAISE(ABORT, 'injected failure'); END"
    )
    connection.execute("BEGIN IMMEDIATE")
    try:
        mutate(connection)
        with pytest.raises(sqlite3.IntegrityError, match="injected failure"):
            port(connection).append(REQUEST, SUCCESS, SENT)
    finally:
        connection.rollback()
    assert port(connection).inspect(REQUEST) is None
    assert connection.execute("SELECT count(*) FROM reservation_event").fetchone()[0] == 0


def test_refusal_savepoint_keeps_write_lock_and_only_receipt(connection: sqlite3.Connection) -> None:
    connection.execute("BEGIN IMMEDIATE")
    connection.execute("SAVEPOINT domain_request")
    mutate(connection)
    connection.execute("ROLLBACK TO domain_request")
    connection.execute("RELEASE domain_request")
    refused = RequestOutcome("refused", refusal=("FIX_ARGUMENT",))
    port(connection).append(REQUEST, refused, SENT)
    assert connection.in_transaction
    connection.commit()
    assert port(connection).inspect(REQUEST) == refused
    assert connection.execute("SELECT count(*) FROM reservation_event").fetchone()[0] == 0


@pytest.mark.parametrize("field,value,code", [
    ("request_digest", "other", "request_conflict"),
    ("method", "other", "request_conflict"),
    ("caller_scope", "other", "request_scope_mismatch"),
    ("incarnation", "other", "request_store_mismatch"),
    ("store_id", "other", "request_store_mismatch"),
])
def test_identity_and_authority_are_checked_before_replay(connection: sqlite3.Connection,
                                                        field: str, value: str,
                                                        code: str) -> None:
    connection.execute("BEGIN IMMEDIATE")
    port(connection).append(REQUEST, SUCCESS, SENT)
    connection.commit()
    with pytest.raises(RequestEvidenceError, match=code):
        port(connection).inspect(replace(REQUEST, **{field: value}))
    assert port(connection).inspect(REQUEST) == SUCCESS


def test_append_needs_transaction_and_never_overwrites(connection: sqlite3.Connection) -> None:
    with pytest.raises(RequestEvidenceError, match="request_transaction_required"):
        port(connection).append(REQUEST, SUCCESS, SENT)
    connection.execute("BEGIN IMMEDIATE")
    port(connection).append(REQUEST, SUCCESS, SENT)
    with pytest.raises(RequestEvidenceError, match="request_already_settled"):
        port(connection).append(REQUEST, RequestOutcome("committed"), SENT)
    connection.commit()
    assert port(connection).inspect(REQUEST) == SUCCESS


def test_reverse_lookup_is_scope_and_incarnation_bound(connection: sqlite3.Connection) -> None:
    connection.execute("BEGIN IMMEDIATE")
    port(connection).append(REQUEST, SUCCESS, SENT)
    connection.commit()
    assert port(connection).requests_for_effect("reservation_event", "1") == (REQUEST,)
    assert port(connection, scope="other").requests_for_effect("reservation_event", "1") == ()
    assert port(connection, incarnation="restored").requests_for_effect("reservation_event", "1") == ()


def test_the_same_key_settles_once_and_a_racing_connection_fails_at_once(tmp_path: Path) -> None:
    """the owner's two settlements of one key meet in order (the first writes, the second finds it);
    a second connection that takes the write lock while the first holds it fails at once instead of waiting."""
    path = str(tmp_path / "race.sqlite3")
    initial = open_database(path)
    install_schema(initial)
    initial.close()

    holder = open_database(path)
    racer = open_database(path)
    try:
        holder.execute("BEGIN IMMEDIATE")
        with pytest.raises(sqlite3.OperationalError, match="locked|busy"):
            racer.execute("BEGIN IMMEDIATE")
        holder.rollback()
    finally:
        racer.close()
        holder.close()

    def write() -> bool:
        connection = open_database(path)
        try:
            connection.execute("BEGIN IMMEDIATE")
            existing = port(connection).inspect(REQUEST)
            if existing is None:
                mutate(connection)
                port(connection).append(REQUEST, SUCCESS, SENT)
            connection.commit()
            return existing is None
        finally:
            connection.close()

    assert [write(), write()] == [True, False]
    reader = open_database(path)
    try:
        assert reader.execute("SELECT count(*) FROM reservation_event").fetchone()[0] == 1
        assert port(reader).inspect(REQUEST) == SUCCESS
    finally:
        reader.close()


def test_backup_preserves_receipt_but_does_not_authorize_old_incarnation(
        connection: sqlite3.Connection, tmp_path: Path) -> None:
    connection.execute("BEGIN IMMEDIATE")
    mutate(connection)
    port(connection).append(REQUEST, SUCCESS, SENT)
    connection.commit()
    archive = tmp_path / "archive"
    StoreArchive(connection).export_to(archive)
    restored = open_database(":memory:")
    try:
        install_schema(restored)
        StoreArchive(restored).import_from(archive)
        assert port(restored).inspect(REQUEST) == SUCCESS
        with pytest.raises(RequestEvidenceError, match="request_store_mismatch"):
            port(restored, incarnation="restored").inspect(REQUEST)
    finally:
        restored.close()


def test_old_backup_without_receipts_remains_readable(
        connection: sqlite3.Connection, tmp_path: Path) -> None:
    archive = tmp_path / "old"
    StoreArchive(connection).export_to(archive)
    manifest_path = archive / MANIFEST_NAME
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    for table in REQUEST_TABLES:
        del manifest[table]
        (archive / f"{table}.jsonl").unlink()
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    restored = open_database(":memory:")
    try:
        install_schema(restored)
        StoreArchive(restored).import_from(archive)
        assert port(restored).inspect(REQUEST) is None
    finally:
        restored.close()


def test_no_change_success_and_refused_effects(connection: sqlite3.Connection) -> None:
    no_change = RequestOutcome("committed", result_refs=(REF,))
    connection.execute("BEGIN IMMEDIATE")
    port(connection).append(REQUEST, no_change, SENT)
    connection.commit()
    assert port(connection).inspect(REQUEST) == no_change
    assert port(connection).requests_for_effect(REF.table_kind, REF.row_identity) == ()
    with pytest.raises(ValueError, match="domain effects"):
        RequestOutcome("refused", effect_refs=(
            EffectRef("item_revision", "1", 10, 1),
        ), refusal=("FIX_ARGUMENT",))


@pytest.mark.parametrize("missing", REQUEST_TABLES)
def test_partial_receipt_backup_is_rejected_before_import(
        connection: sqlite3.Connection, tmp_path: Path, missing: str) -> None:
    archive = tmp_path / "partial"
    StoreArchive(connection).export_to(archive)
    manifest_path = archive / MANIFEST_NAME
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    del manifest[missing]
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    restored = open_database(":memory:")
    try:
        install_schema(restored)
        with pytest.raises(RuntimeError, match="incomplete request evidence"):
            StoreArchive(restored).import_from(archive)
        assert port(restored).inspect(REQUEST) is None
        assert not restored.in_transaction
    finally:
        restored.close()


@pytest.mark.parametrize("commit", [False, True])
def test_process_exit_at_commit_boundary(tmp_path: Path, commit: bool) -> None:
    path = str(tmp_path / "crash.sqlite3")
    script = """
import os, sys
sys.path.insert(0, sys.argv[3])
from lncontext.store.sqlite_database import open_database
from lncontext.body.schema import install_schema
from lncontext.body.request_outcome import RequestIdentity, RequestOutcome, RequestOutcomeStore
c = open_database(sys.argv[1])
install_schema(c)
c.execute('BEGIN IMMEDIATE')
c.execute("INSERT INTO reservation_event(res_no,kind,at,payload) VALUES (10,'opened',1,'{}')")
p = RequestOutcomeStore(c, store_id='store', incarnation='generation', authorized_scope='client')
p.append(RequestIdentity('store','generation','client','request','write','digest'), RequestOutcome('committed'), 1.0)
if sys.argv[2] == 'yes':
    c.commit()
os._exit(23)
"""
    completed = subprocess.run(
        [sys.executable, "-c", script, path, "yes" if commit else "no",
         str(Path(__file__).resolve().parents[2] / "src")],
        capture_output=True, text=True, timeout=20, check=False, encoding="utf-8")
    assert completed.returncode == 23, completed.stderr
    reader = open_database(path)
    try:
        assert reader.execute("SELECT count(*) FROM reservation_event").fetchone()[0] == int(commit)
        assert (port(reader).inspect(REQUEST) is not None) == commit
    finally:
        reader.close()
