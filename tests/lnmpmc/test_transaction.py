"""Shared commit boundaries, token lifetime, and failure containment."""

import time
import os
import sqlite3
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from lnmpmc import Broker, BrokerRefusal, PublishLimits, PublishRequest
from lnmpmc.transaction import BrokerTransaction

LIMITS = PublishLimits(100, 100000, 20)


@pytest.fixture
def stage(tmp_path):
    path = tmp_path / "shared.db"
    db = sqlite3.connect(path)
    broker = Broker(db, LIMITS, identity_retention_seconds=604800.0)
    sender, parent = broker.register_address("child"), broker.register_address("parent")
    db.execute("CREATE TABLE execution_probe(id TEXT PRIMARY KEY, state TEXT NOT NULL)")
    yield path, db, broker, sender, PublishRequest("completion", (parent,), "child_result", "result", first_sent_at=time.time())
    db.close()


def expect(code):
    return pytest.raises(BrokerRefusal, match=f"^{code}$")


def test_record_and_parent_message_commit_together(stage):
    path, db, broker, sender, request = stage
    observer = sqlite3.connect(path)
    try:
        with broker.transaction("finish") as tx:
            tx.execute(db, "INSERT INTO execution_probe VALUES('e','terminal')")
            receipt = broker.publish_in(tx, sender, request)
            assert observer.execute("SELECT COUNT(*) FROM execution_probe").fetchone()[0] == 0
            assert observer.execute("SELECT COUNT(*) FROM mpmc_message").fetchone()[0] == 0
        assert observer.execute("SELECT COUNT(*) FROM execution_probe").fetchone()[0] == 1
        assert broker.lookup_publish(sender, request.request_id).message_id == receipt.message_id
        with expect("transaction_mismatch"):
            tx.execute(db, "DELETE FROM execution_probe")
    finally:
        observer.close()


@pytest.mark.parametrize("where", ["record", "publish"])
def test_failure_on_either_side_rolls_back_everything(stage, where):
    _, db, broker, sender, request = stage
    with pytest.raises(RuntimeError, match="stop"), broker.transaction("finish") as tx:
        tx.execute(db, "INSERT INTO execution_probe VALUES('e','terminal')")
        if where == "publish":
            broker.publish_in(tx, sender, request)
        raise RuntimeError("stop")
    assert db.execute("SELECT COUNT(*) FROM execution_probe").fetchone()[0] == 0
    assert broker.lookup_publish(sender, request.request_id) is None
    assert broker.publish(sender, request).deliveries[0].queue_seq == 1


def test_caught_sql_error_cannot_commit_partial_work(stage):
    _, db, broker, sender, request = stage
    with expect("transaction_aborted"), broker.transaction("finish") as tx:
        broker.publish_in(tx, sender, request)
        with pytest.raises(sqlite3.IntegrityError):
            tx.execute(db, "INSERT INTO execution_probe VALUES('e',NULL)")
    assert broker.lookup_publish(sender, request.request_id) is None


def test_caught_partial_publish_failure_poisoned(stage):
    _, db, broker, sender, request = stage
    db.execute("CREATE TEMP TRIGGER fail_delivery BEFORE INSERT ON mpmc_delivery "
               "BEGIN SELECT RAISE(ABORT,'injected'); END")
    with expect("transaction_aborted"), broker.transaction("finish") as tx:
        tx.execute(db, "INSERT INTO execution_probe VALUES('e','terminal')")
        with pytest.raises(sqlite3.IntegrityError):
            broker.publish_in(tx, sender, request)
    assert db.execute("SELECT COUNT(*) FROM execution_probe").fetchone()[0] == 0
    assert broker.lookup_publish(sender, request.request_id) is None


def test_nested_transaction_is_refused_without_ending_outer(stage):
    _, db, broker, _, _ = stage
    with broker.transaction("outer") as tx:
        with expect("transaction_mismatch"), broker.transaction("inner"):
            pytest.fail("must not enter")
        tx.execute(db, "INSERT INTO execution_probe VALUES('e','accepted')")
    assert db.execute("SELECT COUNT(*) FROM execution_probe").fetchone()[0] == 1


def test_other_connection_and_thread_and_issuer_refused(stage):
    path, db, broker, sender, request = stage
    other = sqlite3.connect(path)
    foreign = Broker(other, LIMITS, identity_retention_seconds=604800.0)
    try:
        with broker.transaction("outer") as tx:
            with expect("transaction_mismatch"):
                foreign.publish_in(tx, sender, request)
            with expect("transaction_mismatch"):
                tx.execute(other, "SELECT 1")
            with ThreadPoolExecutor(max_workers=1) as pool:
                future = pool.submit(tx.execute, db, "SELECT 1")
                with expect("transaction_mismatch"):
                    future.result()
            forged = BrokerTransaction(db, object())
            with expect("transaction_mismatch"):
                broker.publish_in(forged, sender, request)
    finally:
        other.close()


@pytest.mark.parametrize("end", ["commit", "rollback"])
def test_commit_then_begin_cannot_reuse_token(stage, end):
    _, db, broker, _, _ = stage
    with expect("transaction_mismatch"), broker.transaction("outer") as tx:
        # Simulate accidental use of the raw connection by a future adapter.
        getattr(db, end)()
        db.execute("BEGIN IMMEDIATE")
        tx.execute(db, "INSERT INTO execution_probe VALUES('e','terminal')")
    assert not db.in_transaction
    assert db.execute("SELECT COUNT(*) FROM execution_probe").fetchone()[0] == 0


@pytest.mark.parametrize("sql", ["COMMIT", "ROLLBACK", "SAVEPOINT x", "PRAGMA user_version=1", "-- comment\nCOMMIT"])
def test_store_cannot_end_transaction_through_statement_port(stage, sql):
    _, db, broker, _, _ = stage
    with expect("transaction_statement_refused"), broker.transaction("outer") as tx:
        tx.execute(db, "INSERT INTO execution_probe VALUES('e','terminal')")
        tx.execute(db, sql)
    assert db.execute("SELECT COUNT(*) FROM execution_probe").fetchone()[0] == 0


def test_rollback_token_cannot_enter_later_transaction(stage):
    _, db, broker, sender, request = stage
    with pytest.raises(RuntimeError), broker.transaction("old") as old:
        raise RuntimeError()
    with broker.transaction("new") as new:
        assert new.transaction_id != old.transaction_id
        with expect("transaction_mismatch"):
            broker.publish_in(old, sender, request)
        new.execute(db, "INSERT INTO execution_probe VALUES('e','accepted')")


@pytest.mark.parametrize("committed", [False, True])
def test_process_death_preserves_both_or_neither(stage, committed):
    path, db, broker, sender, request = stage
    script = '''
import os, sqlite3, sys
from lnmpmc import Broker, PublishLimits, PublishRequest
db=sqlite3.connect(sys.argv[1])
b=Broker(db, PublishLimits(100,100000,20), identity_retention_seconds=604800.0)
s,p=b.register_address("child"),b.register_address("parent")
with b.transaction("finish") as tx:
    tx.execute(db,"INSERT INTO execution_probe VALUES('e','terminal')")
    b.publish_in(tx,s,PublishRequest("completion",(p,),"child_result","result",first_sent_at=__import__("time").time()))
    if sys.argv[2]=="before": os._exit(73)
os._exit(73)
'''
    env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[2] / "src"))
    result = subprocess.run([sys.executable, "-c", script, str(path), "after" if committed else "before"],
                            env=env, check=False)
    assert result.returncode == 73
    assert db.execute("SELECT COUNT(*) FROM execution_probe").fetchone()[0] == int(committed)
    assert (broker.lookup_publish(sender, request.request_id) is not None) == committed


def test_commit_failure_invalidates_token_and_retains_operation_key(tmp_path):
    class LostCommit(sqlite3.Connection):
        lose = False

        def commit(self):
            super().commit()
            if self.lose:
                raise sqlite3.OperationalError("lost reply")

    db = sqlite3.connect(tmp_path / "lost.db", factory=LostCommit)
    try:
        broker = Broker(db, LIMITS, identity_retention_seconds=604800.0)
        sender, parent = broker.register_address("child"), broker.register_address("parent")
        request = PublishRequest("completion", (parent,), "result", "body", first_sent_at=time.time())
        db.lose = True
        with expect("transaction_unknown") as caught, broker.transaction("finish") as tx:
            broker.publish_in(tx, sender, request)
        assert caught.value.request_id == "finish"
        assert broker.lookup_publish(sender, request.request_id) is not None
        with expect("transaction_mismatch"):
            tx.execute(db, "SELECT 1")
    finally:
        db.close()


def test_caught_publish_refusal_aborts_prior_record(stage):
    _, db, broker, sender, request = stage
    broker.publish(sender, request)
    with expect("transaction_aborted"), broker.transaction("finish") as tx:
        tx.execute(db, "INSERT INTO execution_probe VALUES('e','terminal')")
        with expect("request_conflict"):
            broker.publish_in(tx, sender, PublishRequest(
                request.request_id, request.recipients, "child_result", "different", first_sent_at=time.time()))
    assert db.execute("SELECT COUNT(*) FROM execution_probe").fetchone()[0] == 0
    assert db.execute("SELECT COUNT(*) FROM mpmc_message").fetchone()[0] == 1


def test_two_producers_compose_one_record_and_one_publication(stage):
    path, db, _, sender, request = stage
    ready = threading.Barrier(2)

    def complete():
        connection = sqlite3.connect(path, timeout=10)
        try:
            local = Broker(connection, LIMITS, identity_retention_seconds=604800.0)
            ready.wait(timeout=10)
            with local.transaction("finish") as tx:
                tx.execute(connection, "INSERT OR IGNORE INTO execution_probe VALUES('e','terminal')")
                return local.publish_in(tx, sender, request)
        finally:
            connection.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(complete) for _ in range(2)]
        receipts = [future.result() for future in futures]
    assert len({receipt.message_id for receipt in receipts}) == 1
    assert sum(not receipt.replayed for receipt in receipts) == 1
    assert db.execute("SELECT COUNT(*) FROM execution_probe").fetchone()[0] == 1
    assert db.execute("SELECT COUNT(*) FROM mpmc_delivery").fetchone()[0] == 1
