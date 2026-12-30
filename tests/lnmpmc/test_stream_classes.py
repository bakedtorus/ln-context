"""``max_streams`` counts only the streams of the class the caller names.

Two classes fill to their own limits independently; streams of a version 1 store are upgraded to
unclassified, counted toward every class until classified, and then counted only in their class;
reopening with other limits keeps working.
"""

import logging
import sqlite3

import pytest

from lnmpmc import Broker, BrokerRefusal, EventStreams, PublishLimits, StreamLimits, StreamPolicy

BUDGET = PublishLimits(10, 10000, 10)
POLICY = StreamPolicy(3, 12, 10)

# The version 1 stream schema exactly as it was written before stream classes.
V1_SCHEMA = (
    ("CREATE TABLE mpmc_stream_settings(singleton INTEGER PRIMARY KEY CHECK(singleton=1),"
     "version INTEGER NOT NULL,max_streams INTEGER NOT NULL,max_id_bytes INTEGER NOT NULL)"),
    ("CREATE TABLE mpmc_stream(stream_id TEXT PRIMARY KEY,next_seq INTEGER NOT NULL,"
     "retained_from INTEGER NOT NULL,last_time REAL NOT NULL,max_events INTEGER NOT NULL,"
     "max_bytes INTEGER NOT NULL,max_age REAL NOT NULL)"),
    ("CREATE TABLE mpmc_stream_event(stream_id TEXT NOT NULL REFERENCES mpmc_stream(stream_id),"
     "seq INTEGER NOT NULL,recorded_at REAL NOT NULL,text TEXT NOT NULL,bytes INTEGER NOT NULL,"
     "PRIMARY KEY(stream_id,seq))"),
    "INSERT INTO mpmc_stream_settings VALUES(1,1,1024,256)",
)


@pytest.fixture
def ledger(tmp_path):
    db = sqlite3.connect(tmp_path / "classes.db")
    broker = Broker(db, BUDGET, identity_retention_seconds=604800.0)
    yield db, broker
    db.close()


def classes(db):
    return dict(db.execute("SELECT stream_id,stream_class FROM mpmc_stream").fetchall())


def test_two_classes_fill_to_their_own_limits_independently(ledger, caplog):
    db, broker = ledger
    a = EventStreams(db, broker, StreamLimits(2, 32), stream_class="a")
    b = EventStreams(db, broker, StreamLimits(3, 32), stream_class="b")
    a.configure("a1", POLICY)
    a.configure("a2", POLICY)
    with caplog.at_level(logging.ERROR, logger="lnmpmc"), pytest.raises(BrokerRefusal, match="stream_capacity_full"):
        a.configure("a3", POLICY)
    assert any(r.levelno == logging.ERROR and "class=a streams=2/2 stream=a3" in r.getMessage()
               for r in caplog.records)
    # Class a is full; class b still admits up to its own limit.
    for stream in ("b1", "b2", "b3"):
        b.configure(stream, POLICY)
    with pytest.raises(BrokerRefusal, match="stream_capacity_full"):
        b.configure("b4", POLICY)
    assert classes(db) == {"a1": "a", "a2": "a", "b1": "b", "b2": "b", "b3": "b"}
    # Existing streams of a full class are still configured, written and read.
    a.configure("a1", POLICY)
    assert a.append("a1", 1, "x", now=1) == 1
    assert a.read_stream("a1", 0, 3, now=1).events[0].text == "x"


def test_a_stream_of_another_class_is_not_configured_as_this_class(ledger, caplog):
    db, broker = ledger
    EventStreams(db, broker, StreamLimits(2, 32), stream_class="a").configure("s", POLICY)
    with caplog.at_level(logging.ERROR, logger="lnmpmc"), pytest.raises(BrokerRefusal, match="stream_schema_mismatch"):
        EventStreams(db, broker, StreamLimits(2, 32), stream_class="b").configure("s", POLICY)
    assert any("recorded_class=a class=b" in r.getMessage() for r in caplog.records)
    assert classes(db) == {"s": "a"}


@pytest.mark.parametrize("stream_class", ["", None, 3])
def test_the_class_is_a_nonempty_text(ledger, stream_class):
    db, broker = ledger
    with pytest.raises(BrokerRefusal, match="invalid_request"):
        EventStreams(db, broker, StreamLimits(2, 32), stream_class=stream_class)


def test_version_1_streams_are_upgraded_unclassified_and_counted_toward_every_class(ledger, caplog):
    db, broker = ledger
    for statement in V1_SCHEMA:
        db.execute(statement)
    for stream in ("old-a", "old-b"):
        db.execute("INSERT INTO mpmc_stream VALUES(?,1,1,0,3,12,10)", (stream,))
    db.execute("INSERT INTO mpmc_stream_event VALUES('old-a',1,1,'kept',4)")
    db.execute("UPDATE mpmc_stream SET next_seq=2 WHERE stream_id='old-a'")
    db.commit()
    # A caller-owned transaction never upgrades: version 1 is refused loudly there.
    with caplog.at_level(logging.ERROR, logger="lnmpmc"), \
            pytest.raises(BrokerRefusal, match="stream_schema_mismatch"), broker.transaction("attach") as tx:
        EventStreams(db, broker, StreamLimits(3, 32), stream_class="a", transaction=tx)
    assert any("version=1" in r.getMessage() and "upgrade" in r.getMessage() for r in caplog.records)
    caplog.clear()
    with caplog.at_level(logging.WARNING, logger="lnmpmc"):
        a = EventStreams(db, broker, StreamLimits(3, 32), stream_class="a")
    messages = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert any("upgraded to version 2" in m and "streams=2" in m for m in messages)
    assert any("unclassified=2" in m for m in messages)
    assert db.execute("SELECT version FROM mpmc_stream_settings").fetchone() == (2,)
    assert classes(db) == {"old-a": None, "old-b": None}
    # The old streams and their events are intact.
    assert a.read_stream("old-a", 0, 3, now=1).events[0].text == "kept"
    b = EventStreams(db, broker, StreamLimits(3, 32), stream_class="b")
    # Unclassified streams count toward both classes: each admits only one more.
    a.configure("new-a", POLICY)
    b.configure("new-b", POLICY)
    with pytest.raises(BrokerRefusal, match="stream_capacity_full"):
        a.configure("new-a2", POLICY)
    with pytest.raises(BrokerRefusal, match="stream_capacity_full"):
        b.configure("new-b2", POLICY)
    # Configuring an unclassified stream does not classify it.
    a.configure("old-a", POLICY)
    assert classes(db)["old-a"] is None
    with broker.transaction("unclassified") as tx:
        assert a.unclassified_in(tx) == ("old-a", "old-b")
    caplog.clear()
    with broker.transaction("classify") as tx, caplog.at_level(logging.WARNING, logger="lnmpmc"):
        assert a.classify_in(tx, ("old-a",)) == 1
        assert b.classify_in(tx, ("old-b",)) == 1
        assert a.classify_in(tx, ("old-a",)) == 0
    assert any("classified — class=a streams=1" in r.getMessage() for r in caplog.records)
    assert classes(db) == {"old-a": "a", "old-b": "b", "new-a": "a", "new-b": "b"}
    # Now each class counts only its own two streams.
    a.configure("new-a2", POLICY)
    b.configure("new-b2", POLICY)
    with pytest.raises(BrokerRefusal, match="stream_capacity_full"):
        a.configure("new-a3", POLICY)
    # Reopen after the upgrade is quiet about classes and keeps the version.
    caplog.clear()
    with caplog.at_level(logging.WARNING, logger="lnmpmc"):
        EventStreams(db, broker, StreamLimits(3, 32), stream_class="a")
    assert not [r for r in caplog.records if r.levelno >= logging.WARNING]


def test_classification_refuses_a_missing_stream_or_another_class_and_keeps_nothing(ledger):
    db, broker = ledger
    for statement in V1_SCHEMA:
        db.execute(statement)
    db.execute("INSERT INTO mpmc_stream VALUES('old',1,1,0,3,12,10)")
    db.commit()
    a = EventStreams(db, broker, StreamLimits(3, 32), stream_class="a")
    b = EventStreams(db, broker, StreamLimits(3, 32), stream_class="b")
    b.configure("mine", POLICY)
    with pytest.raises(BrokerRefusal, match="stream_missing"), broker.transaction("missing") as tx:
        a.classify_in(tx, ("old", "absent"))
    with pytest.raises(BrokerRefusal, match="stream_schema_mismatch"), broker.transaction("other") as tx:
        a.classify_in(tx, ("old", "mine"))
    assert classes(db) == {"old": None, "mine": "b"}


def test_reopen_with_changed_limits_counts_per_class(ledger, caplog):
    db, broker = ledger
    a = EventStreams(db, broker, StreamLimits(3, 32), stream_class="a")
    for stream in ("a1", "a2", "a3"):
        a.configure(stream, POLICY)
    EventStreams(db, broker, StreamLimits(1, 32), stream_class="b").configure("b1", POLICY)
    # Lowered for a: loud about class a only; b is under its own limit.
    with caplog.at_level(logging.ERROR, logger="lnmpmc"):
        lowered = EventStreams(db, broker, StreamLimits(2, 32), stream_class="a")
        EventStreams(db, broker, StreamLimits(2, 32), stream_class="b")
    errors = [r.getMessage() for r in caplog.records if r.levelno == logging.ERROR]
    assert len(errors) == 1 and "class=a streams=3/2" in errors[0]
    lowered.configure("a1", POLICY)
    assert lowered.append("a1", 1, "x", now=1) == 1
    with pytest.raises(BrokerRefusal, match="stream_capacity_full"):
        lowered.configure("a4", POLICY)
    # Raised for b: b admits again although the store holds more streams than b's limit.
    EventStreams(db, broker, StreamLimits(2, 32), stream_class="b").configure("b2", POLICY)
    EventStreams(db, broker, StreamLimits(4, 32), stream_class="a").configure("a4", POLICY)
    assert sorted(classes(db).items()) == [("a1", "a"), ("a2", "a"), ("a3", "a"), ("a4", "a"),
                                           ("b1", "b"), ("b2", "b")]
