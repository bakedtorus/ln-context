"""A message identity lives while its sender can resend it, and an old resend is refused."""

import logging
import sqlite3

import pytest

from lnmpmc import (
    Broker,
    BrokerRefusal,
    DeliveryQueue,
    PublishLimits,
    PublishRequest,
    RetryPolicy,
    retire_message_identities,
)
from lnmpmc.broker import FIRST_SENT_FUTURE_SKEW_SECONDS
from lnmpmc.schema import CLAIM_MIGRATION, STATEMENTS

LIMITS = PublishLimits(100, 100000, 100)
RETENTION = 1000.0
START = 1_000_000.0


class Clock:
    def __init__(self) -> None:
        self.now = START

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def stage(tmp_path):
    db = sqlite3.connect(tmp_path / "identity.db")
    clock = Clock()
    broker = Broker(db, LIMITS, identity_retention_seconds=RETENTION, clock=clock)
    sender, target = broker.register_address("sender"), broker.register_address("target")
    queue = DeliveryQueue(db, broker, RetryPolicy(3, 0, 60))
    with broker.transaction("owner") as tx:
        queue.activate_owner(tx, target, 0, previous_owner_fenced=False)
    yield db, broker, queue, sender, target, clock
    db.close()


def request(target, key="one", body="본문", sent=START):
    return PublishRequest(key, (target,), "chat", body, first_sent_at=sent)


def settle(broker, queue, target):
    with broker.transaction("ack") as tx:
        claimed = queue.claim_next(tx, target, 1)
        queue.acknowledge(tx, claimed.token)


def retire(broker, db, keep=()):
    with broker.transaction("retire") as tx:
        return retire_message_identities(broker, tx, db, keep)


def headers(db):
    return db.execute("SELECT COUNT(*) FROM mpmc_message").fetchone()[0]


def test_first_sent_at_is_stored_and_not_part_of_the_digest(stage):
    db, broker, _, sender, target, clock = stage
    first = broker.publish(sender, request(target, sent=START - 10))
    assert db.execute("SELECT first_sent_at FROM mpmc_message").fetchone() == (START - 10,)
    clock.now += 5
    replay = broker.publish(sender, request(target, sent=START - 3))
    assert replay.replayed and replay.message_id == first.message_id
    assert request(target, sent=1.0).canonical() == request(target, sent=2.0).canonical()
    # The stored value is the first send's; a resend never rewrites it.
    assert db.execute("SELECT first_sent_at FROM mpmc_message").fetchone() == (START - 10,)


@pytest.mark.parametrize("value", [float("nan"), float("inf"), -1.0, True, "now", None])
def test_first_sent_at_must_be_finite_epoch_seconds(stage, value):
    _, broker, _, sender, target, _ = stage
    with pytest.raises(BrokerRefusal, match="invalid_request"):
        broker.publish(sender, PublishRequest("bad", (target,), "chat", "x", first_sent_at=value))


def test_a_first_sent_at_ahead_of_the_clock_beyond_the_skew_is_refused(stage, caplog):
    db, broker, _, sender, target, _ = stage
    assert not broker.publish(sender, request(target, "near", sent=START + FIRST_SENT_FUTURE_SKEW_SECONDS)).replayed
    with caplog.at_level(logging.WARNING, logger="lnmpmc"), pytest.raises(BrokerRefusal, match="invalid_request"):
        broker.publish(sender, request(target, "far", sent=START + FIRST_SENT_FUTURE_SKEW_SECONDS + 1))
    assert any("ahead of the broker clock" in r.getMessage() for r in caplog.records)
    assert headers(db) == 1


def test_a_request_older_than_the_retention_is_expired_even_while_its_header_exists(stage, caplog):
    db, broker, _, sender, target, clock = stage
    original = broker.publish(sender, request(target))
    clock.now = START + RETENTION
    assert broker.publish(sender, request(target)).message_id == original.message_id  # at the bound: still live
    clock.now = START + RETENTION + 1
    with caplog.at_level(logging.WARNING, logger="lnmpmc"), pytest.raises(BrokerRefusal, match="request_expired"):
        broker.publish(sender, request(target))
    with pytest.raises(BrokerRefusal, match="request_expired"):
        broker.publish(sender, request(target, "fresh-key"))  # an old first send under a new key, too
    assert any("older than the identity retention" in r.getMessage() for r in caplog.records)
    assert headers(db) == 1


def test_unsettled_messages_keep_their_identity_past_the_window(stage):
    db, broker, _, sender, target, clock = stage
    broker.publish(sender, request(target))
    clock.now = START + RETENTION * 10
    assert retire(broker, db)["messages"] == 0
    assert headers(db) == 1


def test_reclaimed_and_past_the_window_is_retired_and_its_resend_is_expired_not_new(stage, caplog):
    db, broker, queue, sender, target, clock = stage
    broker.publish(sender, request(target))
    settle(broker, queue, target)
    clock.now = START + RETENTION / 2
    assert retire(broker, db)["messages"] == 0  # reclaimed, but the sender can still resend it
    clock.now = START + RETENTION + 1
    with caplog.at_level(logging.INFO, logger="lnmpmc"):
        counts = retire(broker, db)
    assert counts == {"messages": 1, "deliveries": 1, "by_sender_retired": 0, "by_window": 1, "kept": 0, "more": 0}
    assert any("message identities retired — messages=1" in r.getMessage() for r in caplog.records)
    assert headers(db) == 0
    assert db.execute("SELECT COUNT(*) FROM mpmc_delivery").fetchone()[0] == 0
    assert db.execute("SELECT COUNT(*) FROM mpmc_message_capacity").fetchone()[0] == 0
    # The same key with its original first_sent_at: refused, never a second message.
    with pytest.raises(BrokerRefusal, match="request_expired"):
        broker.publish(sender, request(target))
    assert headers(db) == 0


def test_a_retired_sender_frees_its_reclaimed_identities_at_once_and_its_resend_is_refused(stage):
    db, broker, queue, sender, target, _ = stage
    broker.publish(sender, request(target))
    settle(broker, queue, target)
    broker.retire_address(sender)
    assert retire(broker, db) == {"messages": 1, "deliveries": 1, "by_sender_retired": 1, "by_window": 0,
                                  "kept": 0, "more": 0}
    with pytest.raises(BrokerRefusal, match="address_retired"):
        broker.publish(sender, request(target))


def test_identities_the_caller_still_needs_are_kept(stage):
    db, broker, queue, sender, target, clock = stage
    needed = broker.publish(sender, request(target, "needed"))
    settle(broker, queue, target)
    broker.publish(sender, request(target, "other"))
    settle(broker, queue, target)
    clock.now = START + RETENTION + 1
    counts = retire(broker, db, keep={needed.message_id})
    assert (counts["messages"], counts["kept"]) == (1, 1)
    assert db.execute("SELECT message_id FROM mpmc_message").fetchall() == [(needed.message_id,)]


def test_retirement_refuses_a_foreign_transaction(stage, tmp_path):
    db, broker, *_ = stage
    other_db = sqlite3.connect(tmp_path / "other.db")
    try:
        other = Broker(other_db, LIMITS, identity_retention_seconds=RETENTION)
        with other.transaction("foreign") as tx, pytest.raises(BrokerRefusal, match="transaction_mismatch"):
            retire_message_identities(broker, tx, db, ())
    finally:
        other_db.close()


@pytest.mark.parametrize("value", [0, -1, float("inf"), float("nan"), True])
def test_the_retention_is_a_finite_positive_operating_value(tmp_path, value):
    db = sqlite3.connect(tmp_path / "r.db")
    try:
        with pytest.raises(BrokerRefusal, match="invalid_limits"):
            Broker(db, LIMITS, identity_retention_seconds=value)
    finally:
        db.close()


def test_a_version_four_store_gets_first_sent_at_from_its_opening_time(tmp_path, caplog):
    db = sqlite3.connect(tmp_path / "v4.db")
    try:
        for statement in (*STATEMENTS, *CLAIM_MIGRATION):
            db.execute(statement)
        db.execute("INSERT INTO mpmc_identity VALUES(1,2,'old',10,10000,10)")
        db.execute("INSERT INTO mpmc_address VALUES('sender','active',1)")
        db.execute("INSERT INTO mpmc_message VALUES('old','sender','r','digest','chat','reclaimed',NULL,2)")
        db.commit()
        clock = Clock()
        with caplog.at_level(logging.INFO, logger="lnmpmc"):
            broker = Broker(db, LIMITS, identity_retention_seconds=RETENTION, clock=clock)
        assert db.execute("SELECT version FROM mpmc_identity").fetchone() == (5,)
        assert db.execute("SELECT first_sent_at FROM mpmc_message").fetchone() == (START,)
        assert any("given first_sent_at on upgrade — headers=1" in r.getMessage() for r in caplog.records)
        # No delivery is unsettled, yet the upgraded header lives one more window from the open.
        clock.now = START + RETENTION
        with broker.transaction("retire") as tx:
            assert retire_message_identities(broker, tx, db, ())["messages"] == 0
        clock.now = START + RETENTION + 1
        with broker.transaction("retire-later") as tx:
            assert retire_message_identities(broker, tx, db, ())["messages"] == 1
    finally:
        db.close()


def test_a_version_five_store_without_the_column_is_refused(tmp_path):
    db = sqlite3.connect(tmp_path / "v5.db")
    try:
        Broker(db, LIMITS, identity_retention_seconds=RETENTION).register_address("a")
        db.execute("UPDATE mpmc_identity SET version=5")
        db.execute("ALTER TABLE mpmc_message DROP COLUMN first_sent_at")
        db.commit()
        with pytest.raises(BrokerRefusal, match="schema_mismatch"):
            Broker(db, LIMITS, identity_retention_seconds=RETENTION)
    finally:
        db.close()


def test_a_bounded_pass_retires_at_most_its_bound_and_says_more_remain(stage):
    db, broker, queue, sender, target, clock = stage
    for key in ("a", "b", "c"):
        broker.publish(sender, request(target, key=key))
        settle(broker, queue, target)
    clock.now = START + RETENTION + 1
    parts = []
    for _ in range(100):
        with broker.transaction("retire-part") as tx:
            counts = retire_message_identities(broker, tx, db, (), max_messages=2)
        parts.append((counts["messages"], counts["more"]))
        if not counts["more"]:
            break
    assert parts == [(2, 1), (1, 0)]
    assert headers(db) == 0


@pytest.mark.parametrize("bound", [0, -1, 1.5, True])
def test_an_invalid_bound_is_refused(stage, bound):
    db, broker, *_ = stage
    with pytest.raises(BrokerRefusal, match="invalid_request"), broker.transaction("retire") as tx:
        retire_message_identities(broker, tx, db, (), max_messages=bound)


def test_the_read_only_look_counts_what_a_retirement_would_delete(stage, tmp_path):
    from lnmpmc.retention import retirable_message_identities
    from lnmpmc.transaction import read_transaction

    db, broker, queue, sender, target, clock = stage
    broker.publish(sender, request(target, key="a"))
    settle(broker, queue, target)
    broker.publish(sender, request(target, key="b"))
    settle(broker, queue, target)
    reader = sqlite3.connect((tmp_path / "identity.db").as_uri() + "?mode=ro", uri=True)
    try:
        def look(now, keep=()):
            with read_transaction(reader) as tx:
                return retirable_message_identities(tx, reader, cutoff=now - RETENTION, keep_message_ids=keep)

        assert look(START) == 0
        later = START + RETENTION + 1
        kept = db.execute("SELECT message_id FROM mpmc_message WHERE request_id='a'").fetchone()[0]
        assert look(later) == 2 and look(later, keep=(kept,)) == 1
        clock.now = later
        expected = look(later, keep=(kept,))
        assert retire(broker, db, keep=(kept,))["messages"] == expected == 1
        assert look(later, keep=(kept,)) == 0
    finally:
        reader.close()
