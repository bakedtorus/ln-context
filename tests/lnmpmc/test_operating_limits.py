"""Budgets and stream limits are operating values given at every open.

A reopen with other budgets keeps the broker's identity and records the new ones; a budget
lowered below the current usage refuses only new admission — loudly, naming class, usage and
limit — while retained deliveries are still claimed and acknowledged. Two open brokers never
fence each other over budgets. Stream limits bound only the creation of new streams, and a
stream's policy given again replaces the recorded one.
"""

import time
import logging
import sqlite3

import pytest

from lnmpmc import (
    Broker,
    BrokerRefusal,
    DeliveryQueue,
    EventStreams,
    PublishLimits,
    PublishRequest,
    RetryPolicy,
    StreamLimits,
    StreamPolicy,
)

OLD = PublishLimits(10, 10000, 10)
NEW = PublishLimits(20, 20000, 20)


def open_broker(path, limits=OLD, **kwargs):
    db = sqlite3.connect(path)
    return db, Broker(db, limits, **kwargs, identity_retention_seconds=604800.0)


def publish(broker, address, key, body="body"):
    return broker.publish(address, PublishRequest(key, (address,), "chat", body, first_sent_at=time.time()))


def recorded(db, name="general"):
    return db.execute("SELECT max_messages,max_payload_bytes,max_pending_per_address FROM mpmc_capacity_limit "
                      "WHERE class=?", (name,)).fetchone()


def test_reopen_with_other_budgets_keeps_identity_and_records_them(tmp_path, caplog):
    path = tmp_path / "q.db"
    db, broker = open_broker(path)
    address = broker.register_address("a")
    publish(broker, address, "one")
    db.close()
    with caplog.at_level(logging.INFO, logger="lnmpmc"):
        db, reopened = open_broker(path, NEW, control_limits=OLD)
    try:
        assert reopened.broker_id == broker.broker_id
        assert recorded(db) == (20, 20000, 20) and recorded(db, "control") == (10, 10000, 10)
        assert db.execute("SELECT max_messages FROM mpmc_identity").fetchone()[0] == 20
        assert any("capacity budget changed on open" in record.getMessage() for record in caplog.records)
        # Lowering again is just another open.
        assert Broker(db, OLD, identity_retention_seconds=604800.0).broker_id == broker.broker_id and recorded(db) == (10, 10000, 10)
    finally:
        db.close()


@pytest.mark.parametrize("operation", ["publish", "register", "retire", "transaction"])
def test_open_brokers_with_other_budgets_do_not_fence_each_other(tmp_path, operation):
    path = tmp_path / "q.db"
    db, old = open_broker(path)
    address = old.register_address("a")
    other_db, _ = open_broker(path, NEW)
    try:
        if operation == "publish":
            assert not publish(old, address, "input").replayed
        elif operation == "register":
            old.register_address("new")
        elif operation == "retire":
            old.retire_address(address)
        else:
            with old.transaction("composed"):
                pass
    finally:
        db.close()
        other_db.close()


@pytest.mark.parametrize("dimension", ["messages", "bytes", "pending"])
def test_lowered_budget_refuses_only_new_admission_and_retained_work_continues(tmp_path, caplog, dimension):
    path = tmp_path / "q.db"
    db, broker = open_broker(path)
    address = broker.register_address("a")
    for n in range(3):
        publish(broker, address, str(n), "한글")
    db.close()
    lowered = PublishLimits(1 if dimension == "messages" else 10,
                            1 if dimension == "bytes" else 10000,
                            1 if dimension == "pending" else 10)
    with caplog.at_level(logging.INFO, logger="lnmpmc"):
        db, low = open_broker(path, lowered)
    try:
        errors = [record.getMessage() for record in caplog.records if record.levelno == logging.ERROR]
        assert any("capacity budget below current usage — class=general" in message for message in errors)
        caplog.clear()
        with caplog.at_level(logging.INFO, logger="lnmpmc"):
            with pytest.raises(BrokerRefusal, match="queue_full"):
                publish(low, address, "late")
        refused = [record.getMessage() for record in caplog.records if record.levelno == logging.ERROR]
        assert any("class=general" in message and "above" in message for message in refused)
        # Existing responsibilities are still claimed and acknowledged under the lowered budget.
        queue = DeliveryQueue(db, low, RetryPolicy(3, 0, 60))
        with low.transaction("drain") as tx:
            epoch = queue.activate_owner(tx, address, 0, previous_owner_fenced=False)
            for _ in range(3):
                claimed = queue.claim_next(tx, address, epoch)
                assert claimed.status == "claimed"
                queue.acknowledge(tx, claimed.token)
        if dimension != "bytes":
            # The backlog drained and the settled bodies were reclaimed: admission resumes.
            assert not publish(low, address, "after-drain").replayed
        else:
            # A one-byte budget holds no message at all, drained or not.
            with pytest.raises(BrokerRefusal, match="queue_full"):
                publish(low, address, "too-large")
    finally:
        db.close()


def test_admission_observation_below_usage_is_loud(tmp_path, caplog):
    path = tmp_path / "q.db"
    db, broker = open_broker(path)
    address = broker.register_address("a")
    for n in range(2):
        publish(broker, address, str(n))
    db.close()
    db, low = open_broker(path, PublishLimits(1, 10000, 10))
    try:
        with caplog.at_level(logging.INFO, logger="lnmpmc"), low.transaction("observe") as tx:
            assert low.capacity_available(tx, address, capacity_class="general", messages=1, payload_bytes=1) is False
        assert any(record.levelno == logging.ERROR and "above_budget=True" in record.getMessage()
                   for record in caplog.records)
    finally:
        db.close()


def test_budget_equal_to_usage_is_full_not_above(tmp_path, caplog):
    path = tmp_path / "q.db"
    db, broker = open_broker(path)
    address = broker.register_address("a")
    publish(broker, address, "one")
    used = db.execute("SELECT payload_bytes FROM mpmc_message").fetchone()[0]
    db.close()
    with caplog.at_level(logging.INFO, logger="lnmpmc"):
        db, exact = open_broker(path, PublishLimits(1, used, 1))
        try:
            with pytest.raises(BrokerRefusal, match="queue_full"):
                publish(exact, address, "two")
        finally:
            db.close()
    assert not any(record.levelno == logging.ERROR for record in caplog.records)
    assert any(record.levelno == logging.WARNING and "exhausted" in record.getMessage() for record in caplog.records)


def test_historical_change_receipts_stay_and_missing_journal_on_version_four_is_refused(tmp_path):
    path = tmp_path / "q.db"
    db, _ = open_broker(path)
    try:
        assert db.execute("SELECT version FROM mpmc_identity").fetchone()[0] == 5
        db.execute("INSERT INTO mpmc_capacity_change VALUES('old','{}')")
        db.commit()
        Broker(db, NEW, identity_retention_seconds=604800.0)
        assert db.execute("SELECT * FROM mpmc_capacity_change").fetchall() == [("old", "{}")]
        db.execute("DROP TABLE mpmc_capacity_change")
        db.commit()
        with pytest.raises(BrokerRefusal, match="schema_mismatch"):
            Broker(db, NEW, identity_retention_seconds=604800.0)
        assert db.execute("SELECT 1 FROM sqlite_master WHERE name='mpmc_capacity_change'").fetchone() is None
    finally:
        db.close()


def test_schema_three_upgrade_preserves_publications_and_records_operating_budgets(tmp_path):
    from lnmpmc.capacity import configure
    from lnmpmc.schema import CLAIM_MIGRATION, STATEMENTS

    db = sqlite3.connect(tmp_path / "v3.db")
    try:
        for statement in (*STATEMENTS, *CLAIM_MIGRATION):
            db.execute(statement)
        db.execute("INSERT INTO mpmc_identity VALUES(1,2,'original',10,10000,10)")
        db.execute("INSERT INTO mpmc_address VALUES('a','active',1)")
        db.execute("INSERT INTO mpmc_message VALUES('m','a','r','digest','chat','retained','{}',2)")
        configure(db, {"general": OLD, "control": NEW}, upgrading=True)
        db.commit()
        before = db.execute("SELECT * FROM mpmc_message").fetchall()
        broker = Broker(db, NEW, control_limits=NEW, identity_retention_seconds=604800.0)
        assert broker.broker_id == "original"
        assert db.execute("SELECT version FROM mpmc_identity").fetchone()[0] == 5
        assert db.execute("SELECT message_id,sender_id,request_id,request_digest,kind,payload_state,payload,"
                          "payload_bytes FROM mpmc_message").fetchall() == before
        # Version 5 gives an upgraded header the opening time as its first_sent_at.
        assert db.execute("SELECT first_sent_at IS NOT NULL FROM mpmc_message").fetchall() == [(1,)]
        assert db.execute("SELECT * FROM mpmc_message_capacity").fetchall() == [("m", "general")]
        assert recorded(db) == (20, 20000, 20)
    finally:
        db.close()


# ------------------------------------------------------------ streams


POLICY = StreamPolicy(3, 12, 10)
CLASS = "c"


def test_lowered_stream_limits_keep_existing_streams_and_refuse_only_new_ones(tmp_path, caplog):
    path = tmp_path / "s.db"
    db, broker = open_broker(path)
    try:
        store = EventStreams(db, broker, StreamLimits(3, 32), stream_class=CLASS)
        for stream in ("s", "t", "가" * 8):
            store.configure(stream, POLICY)
        with caplog.at_level(logging.INFO, logger="lnmpmc"):
            lowered = EventStreams(db, broker, StreamLimits(1, 4), stream_class=CLASS)
        assert any(record.levelno == logging.ERROR and "streams=3/1" in record.getMessage()
                   for record in caplog.records)
        # Existing streams, even with an id over the lowered byte bound, are written and read.
        for stream in ("s", "가" * 8):
            lowered.configure(stream, POLICY)
            assert lowered.append(stream, 1, "x", now=1) == 1
            assert lowered.read_stream(stream, 0, 3, now=1).events[0].text == "x"
        with pytest.raises(BrokerRefusal, match="stream_capacity_full"):
            lowered.configure("new", POLICY)
        with pytest.raises(BrokerRefusal, match="invalid_stream_id"):
            lowered.configure("too-long", POLICY)
        # Raised again: new streams are admitted.
        EventStreams(db, broker, StreamLimits(4, 32), stream_class=CLASS).configure("new", POLICY)
    finally:
        db.close()


def test_stream_policy_given_again_replaces_the_recorded_one(tmp_path):
    path = tmp_path / "s.db"
    db, broker = open_broker(path)
    try:
        store = EventStreams(db, broker, StreamLimits(2, 32), stream_class=CLASS)
        store.configure("s", StreamPolicy(5, 100, 10))
        for seq in range(1, 6):
            store.append("s", seq, "e", now=1)
        store.configure("s", StreamPolicy(2, 100, 10))
        assert db.execute("SELECT max_events,max_bytes,max_age FROM mpmc_stream WHERE stream_id='s'").fetchone() == (
            2, 100, 10.0)
        store.append("s", 6, "e", now=1)
        assert [event.seq for event in store.read_stream("s", 0, 2, now=1).events] == [5, 6]
    finally:
        db.close()
