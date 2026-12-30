"""Reserved traffic budgets survive saturation, rollback and restart."""

import time
import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest

from lnmpmc import Broker, BrokerRefusal, PublishLimits, PublishRequest
from lnmpmc.schema import CLAIM_MIGRATION, STATEMENTS

BUDGET = PublishLimits(1, 10000, 1)


def opened(path, *, factory=sqlite3.Connection, general=BUDGET):
    db = sqlite3.connect(path, factory=factory)
    broker = Broker(db, general, control_limits=BUDGET, result_limits=BUDGET, identity_retention_seconds=604800.0)
    sender = broker.register_address("sender")
    target = broker.register_address("target")
    return db, broker, sender, target


def request(target, key):
    return PublishRequest(key, (target,), "approval", {"capacity_class": "control"}, first_sent_at=time.time())


@pytest.mark.parametrize("general", [BUDGET, PublishLimits(10, 1, 10), PublishLimits(10, 10000, 1)])
def test_general_saturation_does_not_consume_control_or_result(tmp_path, general):
    db, broker, sender, target = opened(tmp_path / "q.db", general=general)
    if general.max_payload_bytes > 1:
        broker.publish(sender, request(target, "general"))
    with pytest.raises(BrokerRefusal, match="queue_full"):
        broker.publish(sender, request(target, "full"))
    control = broker.publish(sender, request(target, "control"), capacity_class="control")
    result = broker.publish(sender, request(target, "result"), capacity_class="result")
    for name, receipt in (("control", control), ("result", result)):
        with pytest.raises(BrokerRefusal, match="queue_full"):
            broker.publish(sender, request(target, "full-" + name), capacity_class=name)
        assert broker.publish(sender, request(target, name), capacity_class=name).message_id == receipt.message_id
    db.close()


def test_full_reserves_do_not_consume_general_and_kind_cannot_choose_budget(tmp_path):
    db, broker, sender, target = opened(tmp_path / "q.db")
    for name in ("control", "result"):
        broker.publish(sender, request(target, name), capacity_class=name)
    receipt = broker.publish(sender, request(target, "general"))
    assert db.execute("SELECT class FROM mpmc_message_capacity WHERE message_id=?", (receipt.message_id,)).fetchone() == (
        "general",)
    db.close()


def test_class_is_part_of_replay_identity_and_reopen_configuration(tmp_path):
    path = tmp_path / "q.db"
    db, broker, sender, target = opened(path)
    first = broker.publish(sender, request(target, "key"), capacity_class="control")
    with pytest.raises(BrokerRefusal, match="request_conflict"):
        broker.publish(sender, request(target, "key"), capacity_class="result")
    db.close()
    db, broker, sender, target = opened(path)
    assert broker.publish(sender, request(target, "key"), capacity_class="control").message_id == first.message_id
    # Budgets are operating values: a reopen without the reserved classes is admitted,
    # and only that broker refuses them.
    general_only = Broker(db, BUDGET, identity_retention_seconds=604800.0)
    with pytest.raises(BrokerRefusal, match="capacity_class_unavailable"):
        general_only.publish(sender, request(target, "other"), capacity_class="control")
    db.close()


def test_classification_failure_rolls_back_message_and_sequence(tmp_path):
    db, broker, sender, target = opened(tmp_path / "q.db")
    db.execute("CREATE TEMP TRIGGER fail BEFORE INSERT ON mpmc_message_capacity BEGIN SELECT RAISE(ABORT,'injected'); END")
    with pytest.raises(BrokerRefusal, match="storage_unavailable"):
        broker.publish(sender, request(target, "key"), capacity_class="control")
    assert broker.lookup_publish(sender, "key") is None
    assert db.execute("SELECT COUNT(*) FROM mpmc_message").fetchone()[0] == 0
    db.execute("DROP TRIGGER fail")
    assert broker.publish(sender, request(target, "key"), capacity_class="control").deliveries[0].queue_seq == 1
    db.close()


def test_publish_in_rolls_back_both_classes_together(tmp_path):
    db, broker, sender, target = opened(tmp_path / "q.db")
    with pytest.raises(BrokerRefusal, match="queue_full"), broker.transaction("batch") as tx:
        broker.publish_in(tx, sender, request(target, "g"))
        broker.publish_in(tx, sender, request(target, "c"), capacity_class="control")
        broker.publish_in(tx, sender, request(target, "c2"), capacity_class="control")
    assert db.execute("SELECT COUNT(*) FROM mpmc_message_capacity").fetchone()[0] == 0
    assert db.execute("SELECT next_seq FROM mpmc_address WHERE address_id='target'").fetchone()[0] == 1
    db.close()


def test_version_two_upgrade_preserves_existing_class_and_payload(tmp_path):
    db = sqlite3.connect(tmp_path / "v2.db")
    for statement in (*STATEMENTS, *CLAIM_MIGRATION):
        db.execute(statement)
    db.execute("INSERT INTO mpmc_identity VALUES(1,2,'old',1,10000,1)")
    db.execute("INSERT INTO mpmc_address VALUES('sender','active',1)")
    db.execute("INSERT INTO mpmc_message VALUES('old','sender','old','digest','chat','retained','{}',2)")
    db.commit()
    Broker(db, BUDGET, control_limits=BUDGET, identity_retention_seconds=604800.0)
    assert db.execute("SELECT message_id,class FROM mpmc_message_capacity").fetchall() == [("old", "general")]
    assert db.execute("SELECT payload FROM mpmc_message").fetchone()[0] == "{}"
    assert db.execute("SELECT version FROM mpmc_identity").fetchone()[0] == 5
    db.close()


@pytest.mark.parametrize("name", ["control", "result", "arbitrary"])
def test_unconfigured_class_is_refused(tmp_path, name):
    db = sqlite3.connect(tmp_path / "q.db")
    broker = Broker(db, BUDGET, identity_retention_seconds=604800.0)
    sender = broker.register_address("sender")
    with pytest.raises(BrokerRefusal, match="capacity_class_unavailable"):
        broker.publish(sender, request(sender, "key"), capacity_class=name)
    assert broker.lookup_publish(sender, "key") is None
    db.close()


def test_independent_connections_cannot_overbook_reserve(tmp_path):
    path = tmp_path / "q.db"
    db, _, _, _ = opened(path)
    db.close()
    barrier = threading.Barrier(2)

    def publish(key):
        db, broker, sender, target = opened(path)
        try:
            barrier.wait(timeout=10)
            broker.publish(sender, request(target, key), capacity_class="control")
            return "accepted"
        except BrokerRefusal as failed:
            return failed.code
        finally:
            db.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(publish, ["one", "two"]))
    assert sorted(results) == ["accepted", "queue_full"]


class LostCommit(sqlite3.Connection):
    armed = False

    def commit(self):
        super().commit()
        if self.armed:
            self.armed = False
            raise sqlite3.OperationalError("lost response")


def test_unknown_commit_replay_uses_same_reserve_identity(tmp_path):
    db, broker, sender, target = opened(tmp_path / "q.db", factory=LostCommit)
    db.armed = True
    with pytest.raises(BrokerRefusal, match="publish_unknown"):
        broker.publish(sender, request(target, "key"), capacity_class="control")
    original = broker.lookup_publish(sender, "key")
    assert broker.publish(sender, request(target, "key"), capacity_class="control").message_id == original.message_id
    assert db.execute("SELECT COUNT(*) FROM mpmc_message_capacity").fetchone()[0] == 1
    db.close()


@pytest.mark.parametrize("limits", [PublishLimits(10, 1, 10), PublishLimits(10, 10000, 1)])
def test_control_byte_and_pending_limits_remain_finite(tmp_path, limits):
    db = sqlite3.connect(tmp_path / "q.db")
    broker = Broker(db, BUDGET, control_limits=limits, identity_retention_seconds=604800.0)
    sender = broker.register_address("sender")
    target = broker.register_address("target")
    if limits.max_payload_bytes > 1:
        broker.publish(sender, request(target, "c"), capacity_class="control")
    with pytest.raises(BrokerRefusal, match="queue_full"):
        broker.publish(sender, request(target, "full"), capacity_class="control")
    broker.publish(sender, request(target, "g"))
    db.close()


def test_incomplete_classification_is_not_silently_recreated(tmp_path):
    path = tmp_path / "q.db"
    db, broker, sender, target = opened(path)
    broker.publish(sender, request(target, "key"), capacity_class="control")
    db.execute("DELETE FROM mpmc_message_capacity")
    db.commit()
    with pytest.raises(BrokerRefusal, match="schema_mismatch"):
        Broker(db, BUDGET, control_limits=BUDGET, result_limits=BUDGET, identity_retention_seconds=604800.0)
    assert db.execute("SELECT COUNT(*) FROM mpmc_message_capacity").fetchone()[0] == 0
    db.close()


@pytest.mark.parametrize("messages,size,expected", [(1, 10000, True), (2, 1, False), (1, 10001, False)])
def test_capacity_admission_uses_explicit_aggregate_requirement(tmp_path, messages, size, expected):
    db, broker, sender, target = opened(tmp_path / "q.db")
    with broker.transaction("check") as tx:
        assert broker.capacity_available(tx, target, capacity_class="control", messages=messages,
                                         payload_bytes=size) is expected
    broker.publish(sender, request(target, "general"))
    with broker.transaction("separate") as tx:
        assert broker.capacity_available(tx, target, capacity_class="control", messages=1, payload_bytes=1)
    broker.publish(sender, request(target, "control"), capacity_class="control")
    with broker.transaction("full") as tx:
        assert not broker.capacity_available(tx, target, capacity_class="control", messages=1, payload_bytes=1)
    db.close()


@pytest.mark.parametrize("messages,size", [(0, 1), (1, 0), (True, 1), (1, -1)])
def test_invalid_admission_requirement_aborts_even_if_caught(tmp_path, messages, size):
    db, broker, sender, target = opened(tmp_path / "q.db")
    with pytest.raises(BrokerRefusal, match="transaction_aborted"), broker.transaction("bad") as tx:
        broker.publish_in(tx, sender, request(target, "staged"))
        with pytest.raises(BrokerRefusal, match="invalid_capacity_requirement"):
            broker.capacity_available(tx, target, capacity_class="control", messages=messages, payload_bytes=size)
    assert broker.lookup_publish(sender, "staged") is None
    with pytest.raises(BrokerRefusal, match="transaction_mismatch"):
        broker.capacity_available(tx, target, capacity_class="control", messages=1, payload_bytes=1)
    db.close()


@pytest.mark.parametrize("dimension", ["messages", "bytes", "pending"])
def test_capacity_boundaries_and_settlement_release(tmp_path, dimension):
    from lnmpmc import DeliveryQueue, RetryPolicy

    db = sqlite3.connect(tmp_path / "q.db")
    budget = PublishLimits(1 if dimension == "messages" else 10, 10000, 1 if dimension == "pending" else 10)
    broker = Broker(db, BUDGET, control_limits=budget, identity_retention_seconds=604800.0)
    sender, target = [broker.register_address(n) for n in ("sender", "target")]
    queue = DeliveryQueue(db, broker, RetryPolicy(3, 0, 60))
    with broker.transaction("owner") as tx:
        queue.activate_owner(tx, target, 0, previous_owner_fenced=False)
    req = request(target, "one")
    size = len(req.canonical()[1].encode())
    broker.publish(sender, req, capacity_class="control")
    needed = 10000 - size + 1 if dimension == "bytes" else 1
    with broker.transaction("full") as tx:
        assert not broker.capacity_available(tx, target, capacity_class="control", messages=1, payload_bytes=needed)
        if dimension == "bytes":
            assert broker.capacity_available(tx, target, capacity_class="control", messages=1, payload_bytes=needed - 1)
        claim = queue.claim_next(tx, target, 1)
        queue.acknowledge(tx, claim.token)
        # The settled message's body is reclaimed, so every dimension is free again.
        assert broker.capacity_available(tx, target, capacity_class="control", messages=1,
                                         payload_bytes=needed) is True
    db.close()
