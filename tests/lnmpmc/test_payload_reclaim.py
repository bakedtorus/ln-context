"""A message body is reclaimed by the settlement of its last delivery."""

import time
import logging
import sqlite3

import pytest

from lnmpmc import (
    Broker,
    BrokerAddress,
    BrokerRefusal,
    DeliveryQueue,
    PublishLimits,
    PublishRequest,
    RetryPolicy,
    reclaim_settled_payloads,
)

LIMITS = PublishLimits(100, 100000, 100)


@pytest.fixture
def stage(tmp_path):
    db = sqlite3.connect(tmp_path / "reclaim.db")
    broker = Broker(db, LIMITS, control_limits=LIMITS, identity_retention_seconds=604800.0)
    sender, first, second = (broker.register_address(n) for n in ("sender", "first", "second"))
    queue = DeliveryQueue(db, broker, RetryPolicy(1, 0, 60))
    with broker.transaction("owners") as tx:
        for address in (first, second):
            queue.activate_owner(tx, address, 0, previous_owner_fenced=False)
    yield db, broker, queue, sender, first, second
    db.close()


def body(db, message_id):
    return db.execute("SELECT payload_state,payload IS NULL,payload_bytes FROM mpmc_message WHERE message_id=?",
                      (message_id,)).fetchone()


def acknowledge(broker, queue, address):
    with broker.transaction("ack-" + address.address_id) as tx:
        claimed = queue.claim_next(tx, address, 1)
        assert claimed.status == "claimed"
        queue.acknowledge(tx, claimed.token)


def test_ack_of_the_only_recipient_reclaims_in_the_same_transaction(stage, caplog):
    db, broker, queue, sender, first, _ = stage
    receipt = broker.publish(sender, PublishRequest("one", (first,), "chat", "본문", first_sent_at=time.time()))
    size = body(db, receipt.message_id)[2]
    assert body(db, receipt.message_id) == ("retained", 0, size)
    with caplog.at_level(logging.INFO, logger="lnmpmc"), broker.transaction("ack") as tx:
        claimed = queue.claim_next(tx, first, 1)
        queue.acknowledge(tx, claimed.token)
        assert body(db, receipt.message_id) == ("reclaimed", 1, size)
    assert body(db, receipt.message_id) == ("reclaimed", 1, size)
    logged = [r.getMessage() for r in caplog.records if r.levelno == logging.INFO]
    assert any(f"message body reclaimed — message={receipt.message_id} class=general bytes={size}" in m
               for m in logged)


def test_rolled_back_ack_keeps_the_body(stage):
    db, broker, queue, sender, first, _ = stage
    receipt = broker.publish(sender, PublishRequest("one", (first,), "chat", "본문", first_sent_at=time.time()))
    with pytest.raises(RuntimeError), broker.transaction("ack") as tx:
        queue.acknowledge(tx, queue.claim_next(tx, first, 1).token)
        raise RuntimeError("caller failure after ack")
    assert body(db, receipt.message_id)[:2] == ("retained", 0)


def test_fan_out_keeps_the_body_until_the_last_recipient_settles(stage):
    db, broker, queue, sender, first, second = stage
    receipt = broker.publish(sender, PublishRequest("two", (first, second), "chat", "본문", first_sent_at=time.time()))
    acknowledge(broker, queue, first)
    assert body(db, receipt.message_id)[:2] == ("retained", 0)
    acknowledge(broker, queue, second)
    assert body(db, receipt.message_id)[:2] == ("reclaimed", 1)


def dead_letter(broker, queue, address):
    with broker.transaction("nack-" + address.address_id) as tx:
        claimed = queue.claim_next(tx, address, 1)
        queue.nack(tx, claimed.token, retryable=False, no_effect_confirmed=True, reason="failed")
    return claimed.token.delivery_id


def test_dead_letter_keeps_the_body_and_its_skip_reclaims(stage):
    db, broker, queue, sender, first, _ = stage
    receipt = broker.publish(sender, PublishRequest("one", (first,), "chat", "본문", first_sent_at=time.time()))
    delivery = dead_letter(broker, queue, first)
    assert body(db, receipt.message_id)[:2] == ("retained", 0)
    with broker.transaction("retry") as tx:
        queue.retry_dead_letter(tx, first, 1, delivery, reason="again")
    assert body(db, receipt.message_id)[:2] == ("retained", 0)
    dead_letter(broker, queue, first)
    with broker.transaction("skip") as tx:
        queue.skip_dead_letter(tx, first, 1, delivery, reason="give up")
    assert body(db, receipt.message_id)[:2] == ("reclaimed", 1)


def test_acknowledging_a_dead_letter_settles_it_as_acknowledged_and_reclaims(stage):
    """a consumer that finds the effect made settles the dead letter as acknowledged."""
    db, broker, queue, sender, first, _ = stage
    receipt = broker.publish(sender, PublishRequest("one", (first,), "chat", "본문", first_sent_at=time.time()))
    delivery = dead_letter(broker, queue, first)
    with broker.transaction("ack-dead") as tx:
        queue.acknowledge_dead_letter(tx, first, 1, delivery, reason="recorded reply found")
    assert db.execute("SELECT state,failure_reason FROM mpmc_delivery WHERE delivery_id=?",
                      (delivery,)).fetchone() == ("acknowledged", "recorded reply found")
    assert body(db, receipt.message_id)[:2] == ("reclaimed", 1)
    with pytest.raises(BrokerRefusal) as refused, broker.transaction("again") as tx:
        queue.acknowledge_dead_letter(tx, first, 1, delivery, reason="twice")
    assert refused.value.code == "not_dead_letter"


def test_skip_of_one_recipient_waits_for_the_other(stage):
    db, broker, queue, sender, first, second = stage
    receipt = broker.publish(sender, PublishRequest("two", (first, second), "chat", "본문", first_sent_at=time.time()))
    delivery = dead_letter(broker, queue, first)
    with broker.transaction("skip") as tx:
        queue.skip_dead_letter(tx, first, 1, delivery, reason="give up")
    assert body(db, receipt.message_id)[:2] == ("retained", 0)
    acknowledge(broker, queue, second)
    assert body(db, receipt.message_id)[:2] == ("reclaimed", 1)


def test_replay_after_reclaim_answers_the_original_receipt_and_a_new_digest_conflicts(stage):
    db, broker, queue, sender, first, _ = stage
    request = PublishRequest("one", (first,), "chat", "본문", first_sent_at=time.time())
    original = broker.publish(sender, request)
    acknowledge(broker, queue, first)
    assert body(db, original.message_id)[:2] == ("reclaimed", 1)
    replay = broker.publish(sender, request)
    assert replay.replayed and replay.message_id == original.message_id
    assert [d.state for d in replay.deliveries] == ["acknowledged"]
    assert broker.lookup_publish(sender, "one").message_id == original.message_id
    with pytest.raises(BrokerRefusal, match="request_conflict"):
        broker.publish(sender, PublishRequest("one", (first,), "chat", "다른 본문", first_sent_at=time.time()))


def test_one_message_budget_admits_again_after_acknowledgement(tmp_path):
    db = sqlite3.connect(tmp_path / "budget.db")
    try:
        broker = Broker(db, PublishLimits(1, 100000, 10), identity_retention_seconds=604800.0)
        sender, target = broker.register_address("sender"), broker.register_address("target")
        queue = DeliveryQueue(db, broker, RetryPolicy(3, 0, 60))
        with broker.transaction("owner") as tx:
            queue.activate_owner(tx, target, 0, previous_owner_fenced=False)
        broker.publish(sender, PublishRequest("first", (target,), "chat", "a", first_sent_at=time.time()))
        with pytest.raises(BrokerRefusal, match="queue_full"):
            broker.publish(sender, PublishRequest("blocked", (target,), "chat", "b", first_sent_at=time.time()))
        acknowledge(broker, queue, target)
        assert not broker.publish(sender, PublishRequest("second", (target,), "chat", "b", first_sent_at=time.time())).replayed
    finally:
        db.close()


def test_settled_control_answer_bytes_no_longer_block_the_control_class(tmp_path):
    db = sqlite3.connect(tmp_path / "control.db")
    try:
        answer = {"execution_id": "e", "decision": "allow", "summary": "x" * 400}
        # A broker id is 32 hex characters, so a stand-in address of that shape gives the exact size.
        shaped = BrokerAddress("0" * 32, "control")
        size = len(PublishRequest("a", (shaped,), "approval_answer", answer, first_sent_at=time.time()).canonical()[1].encode())
        control = PublishLimits(10, size + 10, 10)
        broker = Broker(db, LIMITS, control_limits=control, identity_retention_seconds=604800.0)
        console, target = broker.register_address("console"), broker.register_address("control")
        queue = DeliveryQueue(db, broker, RetryPolicy(3, 0, 60))
        with broker.transaction("owner") as tx:
            queue.activate_owner(tx, target, 0, previous_owner_fenced=False)
        broker.publish(console, PublishRequest("a", (target,), "approval_answer", answer, first_sent_at=time.time()), capacity_class="control")
        with broker.transaction("full") as tx:
            assert not broker.capacity_available(tx, target, capacity_class="control", messages=1, payload_bytes=size)
        acknowledge(broker, queue, target)
        with broker.transaction("free") as tx:
            assert broker.capacity_available(tx, target, capacity_class="control", messages=1, payload_bytes=size)
        assert not broker.publish(console, PublishRequest("b", (target,), "approval_answer", answer, first_sent_at=time.time()),
                                  capacity_class="control").replayed
    finally:
        db.close()


def test_sweep_reclaims_only_settled_bodies_a_pre_reclaim_store_still_holds(tmp_path, caplog):
    db = sqlite3.connect(tmp_path / "sweep.db")
    try:
        broker = Broker(db, PublishLimits(2, 100000, 10), identity_retention_seconds=604800.0)
        sender, target = broker.register_address("sender"), broker.register_address("target")
        queue = DeliveryQueue(db, broker, RetryPolicy(3, 0, 60))
        with broker.transaction("owner") as tx:
            queue.activate_owner(tx, target, 0, previous_owner_fenced=False)
        settled = broker.publish(sender, PublishRequest("settled", (target,), "chat", "a", first_sent_at=time.time()))
        acknowledge(broker, queue, target)
        waiting = broker.publish(sender, PublishRequest("waiting", (target,), "chat", "b", first_sent_at=time.time()))
        # The shape of a store written before reclaim existed: the settled body still retained.
        content = PublishRequest("settled", (target,), "chat", "a", first_sent_at=time.time()).canonical()[1]
        db.execute("UPDATE mpmc_message SET payload_state='retained',payload=? WHERE message_id=?",
                   (content, settled.message_id))
        db.commit()
        with pytest.raises(BrokerRefusal, match="queue_full"):
            broker.publish(sender, PublishRequest("blocked", (target,), "chat", "c", first_sent_at=time.time()))
        size = body(db, settled.message_id)[2]
        with caplog.at_level(logging.INFO, logger="lnmpmc"), broker.transaction("sweep") as tx:
            assert reclaim_settled_payloads(broker, tx, db) == {"general": (1, size)}
        assert any("settled bodies swept — messages=1" in r.getMessage() for r in caplog.records)
        assert body(db, settled.message_id)[:2] == ("reclaimed", 1)
        assert body(db, waiting.message_id)[:2] == ("retained", 0)
        with broker.transaction("again") as tx:
            assert reclaim_settled_payloads(broker, tx, db) == {}
        assert not broker.publish(sender, PublishRequest("admitted", (target,), "chat", "c", first_sent_at=time.time())).replayed
    finally:
        db.close()


def test_sweep_refuses_a_foreign_transaction(stage, tmp_path):
    db, broker, *_ = stage
    other_db = sqlite3.connect(tmp_path / "other.db")
    try:
        other = Broker(other_db, LIMITS, identity_retention_seconds=604800.0)
        with other.transaction("foreign") as tx, pytest.raises(BrokerRefusal, match="transaction_mismatch"):
            reclaim_settled_payloads(broker, tx, db)
    finally:
        other_db.close()


def test_claim_of_an_unsettled_delivery_without_a_body_is_refused_loudly(stage, caplog):
    db, broker, queue, sender, first, _ = stage
    receipt = broker.publish(sender, PublishRequest("one", (first,), "chat", "본문", first_sent_at=time.time()))
    db.execute("UPDATE mpmc_message SET payload_state='reclaimed',payload=NULL WHERE message_id=?",
               (receipt.message_id,))
    db.commit()
    with caplog.at_level(logging.ERROR, logger="lnmpmc"), pytest.raises(BrokerRefusal, match="payload_reclaimed"):
        with broker.transaction("claim") as tx:
            queue.claim_next(tx, first, 1)
    assert any("claimed delivery has no retained body" in r.getMessage() for r in caplog.records)
    assert db.execute("SELECT state,attempts FROM mpmc_delivery").fetchone() == ("queued", 0)
