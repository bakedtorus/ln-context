"""Publication invariants on independent SQLite connections and processes."""

import time
import ast
import os
import sqlite3
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from contextlib import closing

import pytest

from lnmpmc import Broker, BrokerAddress, BrokerRefusal, PublishLimits, PublishRequest

LIMITS = PublishLimits(100, 100000, 20)


@pytest.fixture
def setup(tmp_path):
    path = tmp_path / "broker.db"
    connection = sqlite3.connect(path)
    broker = Broker(connection, LIMITS, identity_retention_seconds=604800.0)
    sender = broker.register_address("sender")
    targets = (broker.register_address("a"), broker.register_address("b"))
    yield path, connection, broker, sender, targets
    connection.close()


def request(targets, key="key", payload="body"):
    return PublishRequest(key, targets, "chat", payload, first_sent_at=time.time())


def refused(code, call):
    with pytest.raises(BrokerRefusal) as caught:
        call()
    assert caught.value.code == code
    return caught.value


def test_replay_set_order_payload_keys_and_independent_equal_bodies(setup):
    _, connection, broker, sender, targets = setup
    first = broker.publish(sender, request(targets, payload={"a": 1, "b": 2}))
    again = broker.publish(sender, request((targets[1], targets[0], targets[0]), payload={"b": 2, "a": 1}))
    assert again.message_id == first.message_id and again.replayed
    assert again.deliveries == first.deliveries
    next_one = broker.publish(sender, request(targets, "independent", {"a": 1, "b": 2}))
    assert next_one.message_id != first.message_id
    assert [d.queue_seq for d in next_one.deliveries] == [2, 2]
    assert connection.execute("SELECT COUNT(*) FROM mpmc_message").fetchone()[0] == 2


@pytest.mark.parametrize("change", [
    {"payload": "different"}, {"kind": "result"}, {"correlation_id": "other"},
    {"causation": {"id": "cause"}}, {"payload": "body "},
])
def test_entire_request_fingerprint_conflicts(setup, change):
    _, _, broker, sender, targets = setup
    original = request(targets)
    receipt = broker.publish(sender, original)
    refused("request_conflict", lambda: broker.publish(sender, replace(original, **change)))
    assert broker.lookup_publish(sender, original.request_id).message_id == receipt.message_id
    refused("request_conflict", lambda: broker.publish(sender, replace(original, recipients=targets[:1])))


def test_retirement_preserves_known_publications_and_cannot_reuse_id(setup):
    _, _, broker, sender, targets = setup
    first = broker.publish(sender, request(targets))
    broker.retire_address(sender)
    broker.retire_address(targets[0])
    assert broker.publish(sender, request(targets)).message_id == first.message_id
    assert broker.lookup_publish(sender, "key").deliveries == first.deliveries
    refused("address_retired", lambda: broker.register_address(sender.address_id))
    refused("address_retired", lambda: broker.publish(sender, request(targets, "new")))


def test_queue_full_is_atomic_and_preserves_counter(tmp_path):
    with closing(sqlite3.connect(tmp_path / "capacity.db")) as db, db:
        broker = Broker(db, PublishLimits(10, 10000, 1), identity_retention_seconds=604800.0)
        sender, a, b = [broker.register_address(x) for x in ("sender", "a", "b")]
        broker.publish(sender, request((b,)))
        refused("queue_full", lambda: broker.publish(sender, request((a, b), "full")))
        assert broker.lookup_publish(sender, "full") is None
        assert broker.publish(sender, request((a,), "free")).deliveries[0].queue_seq == 1


@pytest.mark.parametrize("limits", [PublishLimits(1, 10000, 5), PublishLimits(100, 1, 5)])
def test_identity_and_payload_capacity(tmp_path, limits):
    with closing(sqlite3.connect(tmp_path / "limits.db")) as db, db:
        broker = Broker(db, limits, identity_retention_seconds=604800.0)
        sender, a = [broker.register_address(x) for x in ("sender", "a")]
        if limits.max_messages == 1:
            broker.publish(sender, request((a,)))
            assert broker.publish(sender, request((a,))).replayed
        refused("queue_full", lambda: broker.publish(sender, request((a,), "new")))


def test_insert_failure_rolls_back_message_delivery_and_counter(setup):
    _, db, broker, sender, targets = setup
    db.execute("CREATE TEMP TRIGGER fail_second BEFORE INSERT ON mpmc_delivery "
               "WHEN NEW.recipient_id='b' BEGIN SELECT RAISE(ABORT,'injected'); END")
    refused("storage_unavailable", lambda: broker.publish(sender, request(targets)))
    assert broker.lookup_publish(sender, "key") is None
    assert db.execute("SELECT COUNT(*) FROM mpmc_delivery").fetchone()[0] == 0
    db.execute("DROP TRIGGER fail_second")
    assert [d.queue_seq for d in broker.publish(sender, request(targets)).deliveries] == [1, 1]


def test_concurrent_same_key_and_fifo(setup):
    path, _, broker, sender, targets = setup
    barrier = threading.Barrier(8)

    def publish(index):
        with closing(sqlite3.connect(path, timeout=10)) as db, db:
            local = Broker(db, LIMITS, identity_retention_seconds=604800.0)
            barrier.wait(timeout=10)
            same = local.publish(sender, request(targets))
            own = local.publish(sender, request(targets, f"own-{index}"))
            return same, own

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(publish, range(8)))
    assert len({same.message_id for same, _ in results}) == 1
    assert sum(not same.replayed for same, _ in results) == 1
    assert sorted(own.deliveries[0].queue_seq for _, own in results) == list(range(2, 10))
    assert broker.lookup_publish(sender, "key") is not None


def test_sender_scope_other_broker_and_unknown_recipient(setup):
    _, _, broker, sender, targets = setup
    other = broker.register_address("other-sender")
    one = broker.publish(sender, request(targets))
    assert broker.lookup_publish(other, "key") is None
    assert broker.publish(other, request(targets)).message_id != one.message_id
    refused("broker_mismatch", lambda: broker.publish(BrokerAddress("elsewhere", "sender"), request(targets)))
    refused("address_absent", lambda: broker.publish(sender, request((BrokerAddress(broker.broker_id, "missing"),), "new")))


@pytest.mark.parametrize("payload", [float("nan"), float("inf"), {1: "bad"}, (1, 2), "\ud800"])
def test_invalid_json_is_not_sent(setup, payload):
    _, _, broker, sender, targets = setup
    refused("invalid_request", lambda: broker.publish(sender, request(targets, payload=payload)))
    assert broker.lookup_publish(sender, "key") is None


def test_transaction_and_configuration_boundaries(setup):
    path, db, broker, sender, targets = setup
    db.execute("BEGIN")
    refused("transaction_mismatch", lambda: broker.publish(sender, request(targets)))
    assert db.in_transaction
    db.rollback()
    with ThreadPoolExecutor(max_workers=1) as pool:
        assert pool.submit(lambda: refused("transaction_mismatch", lambda: broker.publish(sender, request(targets)))).result()
    with closing(sqlite3.connect(path)) as other, other:
        # Other budgets on reopen are operating values, not a mismatch.
        assert Broker(other, PublishLimits(1, 2, 3), identity_retention_seconds=604800.0).broker_id == broker.broker_id


@pytest.mark.parametrize("committed", [False, True])
def test_process_death_at_commit_and_restart(setup, committed):
    path, db, broker, sender, targets = setup
    script = '''
import os, sqlite3, sys
from lnmpmc import Broker, PublishLimits, PublishRequest
class CrashConnection(sqlite3.Connection):
    crash = False
    def commit(self):
        if not self.crash:
            return super().commit()
        if sys.argv[2] == "yes":
            super().commit()
        os._exit(73)
db = sqlite3.connect(sys.argv[1], factory=CrashConnection)
b = Broker(db, PublishLimits(100,100000,20), identity_retention_seconds=604800.0)
s, a = b.register_address("sender"), b.register_address("a")
db.crash = True
b.publish(s, PublishRequest("crash", (a,), "chat", "body", first_sent_at=__import__("time").time()))
'''
    env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[2] / "src"))
    result = subprocess.run([sys.executable, "-c", script, str(path), "yes" if committed else "no"], env=env, check=False)
    assert result.returncode == 73
    receipt = broker.lookup_publish(sender, "crash")
    assert (receipt is not None) == committed
    assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    if committed:
        assert broker.publish(sender, request(targets[:1], "crash")).message_id == receipt.message_id


def test_commit_reply_loss_keeps_original_key(tmp_path):
    class LostCommit(sqlite3.Connection):
        lose = False

        def commit(self):
            super().commit()
            if self.lose:
                raise sqlite3.OperationalError("commit reply lost")

    db = sqlite3.connect(tmp_path / "lost.db", factory=LostCommit)
    try:
        broker = Broker(db, LIMITS, identity_retention_seconds=604800.0)
        sender, a = broker.register_address("sender"), broker.register_address("a")
        db.lose = True
        error = refused("publish_unknown", lambda: broker.publish(sender, request((a,))))
        assert error.request_id == "key"
        assert broker.lookup_publish(sender, "key") is not None
    finally:
        db.close()


def test_sequence_not_reused_after_delivery_removal(setup):
    _, db, broker, sender, targets = setup
    first = broker.publish(sender, request(targets))
    # Simulates later retention; public consumption/retention is a separate increment.
    db.execute("DELETE FROM mpmc_delivery WHERE message_id=?", (first.message_id,))
    db.commit()
    second = broker.publish(sender, request(targets, "second"))
    assert [d.queue_seq for d in second.deliveries] == [2, 2]


def test_restart_keeps_broker_identity_and_refuses_future_schema(setup):
    path, db, broker, sender, targets = setup
    first = broker.publish(sender, request(targets))
    with closing(sqlite3.connect(path)) as other, other:
        reopened = Broker(other, LIMITS, identity_retention_seconds=604800.0)
        assert reopened.broker_id == broker.broker_id
        assert reopened.lookup_publish(sender, "key").message_id == first.message_id
    db.execute("UPDATE mpmc_identity SET version=99")
    db.commit()
    before = list(db.iterdump())
    with closing(sqlite3.connect(path)) as other, other:
        refused("schema_mismatch", lambda: Broker(other, LIMITS, identity_retention_seconds=604800.0))
    assert list(db.iterdump()) == before


def test_recipient_retired_refuses_entire_new_publication(setup):
    _, db, broker, sender, targets = setup
    broker.retire_address(targets[1])
    refused("address_retired", lambda: broker.publish(sender, request(targets)))
    assert db.execute("SELECT COUNT(*) FROM mpmc_delivery").fetchone()[0] == 0
    assert broker.publish(sender, request(targets[:1], "new")).deliveries[0].queue_seq == 1


def test_incomplete_schema_is_not_recreated(tmp_path):
    with closing(sqlite3.connect(tmp_path / "partial.db")) as db, db:
        db.execute("CREATE TABLE mpmc_address(address_id TEXT)")
        before = list(db.iterdump())
        refused("schema_mismatch", lambda: Broker(db, LIMITS, identity_retention_seconds=604800.0))
        assert list(db.iterdump()) == before


def test_cyclic_payload_refused_before_sql(setup):
    _, _, broker, sender, targets = setup
    payload = []
    payload.append(payload)
    refused("invalid_request", lambda: broker.publish(sender, request(targets, payload=payload)))


def test_package_has_no_session_or_context_dependency():
    for path in (Path(__file__).resolve().parents[2] / "src/lnmpmc").glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            imports = []
            if isinstance(node, ast.Import):
                imports = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                imports = [node.module or ""]
            assert not any(name.split(".")[0] in {"lncontext", "lncontextservice", "lnhermes"} for name in imports)


def test_closed_connection_has_structured_storage_failure(setup):
    _, db, broker, sender, targets = setup
    db.close()
    refused("storage_unavailable", lambda: broker.publish(sender, request(targets)))
    refused("storage_unavailable", lambda: broker.lookup_publish(sender, "key"))


def test_nonpersistent_connection_cannot_claim_durable_acceptance():
    with closing(sqlite3.connect(":memory:")) as db, db:
        refused("storage_unavailable", lambda: Broker(db, LIMITS, identity_retention_seconds=604800.0))
