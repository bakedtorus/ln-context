"""Stream retention never consumes a durable queue or rewinds its own cursor."""

import time
import logging
import os
import sqlite3
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from contextlib import closing

import pytest

from lnmpmc import (
    Broker,
    BrokerRefusal,
    EventStreams,
    PublishLimits,
    PublishRequest,
    StreamLimits,
    StreamPolicy,
)

BUDGET = PublishLimits(10, 10000, 10)
LIMITS = StreamLimits(2, 32)
POLICY = StreamPolicy(3, 12, 10)
CLASS = "c"


@pytest.fixture
def streams(tmp_path):
    path = tmp_path / "stream.db"
    db = sqlite3.connect(path)
    broker = Broker(db, BUDGET, identity_retention_seconds=604800.0)
    store = EventStreams(db, broker, LIMITS, stream_class=CLASS)
    store.configure("s", POLICY)
    yield path, db, broker, store
    db.close()


def test_empty_pages_unicode_byte_retention_and_cursor(streams):
    _, _, _, store = streams
    empty = store.read_stream("s", 0, 3, now=0)
    assert empty.events == () and empty.next_seq == 0 and empty.retained_from == 1 and empty.eof
    for seq, body in enumerate(("가나다", "ab", "라"), 1):
        store.append("s", seq, body, now=seq)
    page = store.read_stream("s", 0, 1, now=3)
    assert page.gap == (1, 1) and page.retained_from == 2
    assert page.events[0].text == "ab" and page.next_seq == 2 and not page.eof
    last = store.read_stream("s", page.next_seq, 1, now=3)
    assert last.gap is None and last.events[0].text == "라" and last.eof
    assert store.read_stream("s", 3, 3, now=3).events == ()


def test_empty_texts_obey_row_limit_and_independent_equal_events(streams):
    _, db, _, store = streams
    for seq in range(1, 6):
        store.append("s", seq, "", now=1)
    page = store.read_stream("s", 0, 3, now=1)
    assert [e.seq for e in page.events] == [3, 4, 5] and page.gap == (1, 2)
    assert db.execute("SELECT COUNT(*),SUM(bytes) FROM mpmc_stream_event").fetchone() == (3, 0)


def test_expiry_empty_tail_and_clock_rollback_do_not_resurrect(streams):
    _, _, _, store = streams
    store.append("s", 1, "one", now=1)
    store.append("s", 2, "two", now=2)
    page = store.read_stream("s", 0, 3, now=11)
    assert [e.seq for e in page.events] == [2] and page.gap == (1, 1)
    gone = store.read_stream("s", 0, 3, now=12)
    assert gone.events == () and gone.gap == (1, 2) and gone.next_seq == 2 and gone.retained_from == 3 and gone.eof
    assert store.read_stream("s", 0, 3, now=0) == gone
    store.append("s", 3, "new", now=0)
    assert store.read_stream("s", 2, 3, now=0).events[0].recorded_at == 12


def test_retry_reopens_same_sequence_and_conflict_expired_refusals(streams):
    path, _, _, store = streams
    assert store.append("s", 1, "same", now=1) == 1
    with closing(sqlite3.connect(path)) as db, db:
        other = EventStreams(db, Broker(db, BUDGET, identity_retention_seconds=604800.0), LIMITS, stream_class=CLASS)
        other.configure("s", POLICY)
        assert other.append("s", 1, "same", now=2) == 1
        with pytest.raises(BrokerRefusal, match="stream_event_conflict"):
            other.append("s", 1, "different", now=2)
        with pytest.raises(BrokerRefusal, match="stream_sequence_gap"):
            other.append("s", 3, "gap", now=2)
        other.read_stream("s", 0, 3, now=11)
        with pytest.raises(BrokerRefusal, match="stream_event_expired"):
            other.append("s", 1, "same", now=11)
        assert other.append("s", 2, "next", now=11) == 2


def test_configuration_limits_and_policy_change(streams):
    _, db, _, store = streams
    store.configure("s", POLICY)
    store.configure("t", POLICY)
    with pytest.raises(BrokerRefusal, match="stream_capacity_full"):
        store.configure("third", POLICY)
    # A policy given again is an operating value and replaces the recorded one.
    store.configure("s", StreamPolicy(4, 12, 10))
    assert db.execute("SELECT max_events FROM mpmc_stream WHERE stream_id='s'").fetchone() == (4,)
    store.configure("s", POLICY)
    with pytest.raises(BrokerRefusal, match="invalid_stream_id"):
        store.configure("가" * 11, POLICY)
    with pytest.raises(BrokerRefusal, match="stream_missing"):
        store.read_stream("unknown", 0, 1, now=1)
    with pytest.raises(BrokerRefusal, match="stream_event_too_large"):
        store.append("s", 1, "가" * 5, now=1)
    assert store.read_stream("s", 0, 3, now=1).next_seq == 0


@pytest.mark.parametrize("after,limit,reason", [
    (1, 1, "stream_cursor_ahead"), (-1, 1, "invalid_stream_cursor"),
    (True, 1, "invalid_stream_cursor"), (0, True, "invalid_stream_cursor"),
    (0, 0, "invalid_stream_cursor"), (0, 4, "stream_read_too_large"),
])
def test_invalid_cursors_never_rewind(streams, after, limit, reason):
    _, _, _, store = streams
    with pytest.raises(BrokerRefusal, match=reason):
        store.read_stream("s", after, limit, now=1)


@pytest.mark.parametrize("time", [float("nan"), float("inf"), -1, True])
def test_invalid_clock_is_refused(streams, time):
    _, db, _, store = streams
    with pytest.raises(BrokerRefusal, match="invalid_stream_time"):
        store.append("s", 1, "body", now=time)
    assert db.execute("SELECT COUNT(*) FROM mpmc_stream_event").fetchone()[0] == 0


def test_stream_eviction_never_changes_queue_or_publish_keys(streams):
    _, db, broker, store = streams
    sender, receiver = broker.register_address("sender"), broker.register_address("receiver")
    request = PublishRequest("key", (receiver,), "result", "durable", first_sent_at=time.time())
    receipt = broker.publish(sender, request)
    before = tuple(db.execute("SELECT * FROM mpmc_delivery"))
    for seq in range(1, 8):
        store.append("s", seq, "progress", now=seq)
    store.read_stream("s", 0, 3, now=100)
    assert tuple(db.execute("SELECT * FROM mpmc_delivery")) == before
    assert broker.publish(sender, request).message_id == receipt.message_id
    assert db.execute("SELECT payload_state FROM mpmc_message").fetchone() == ("retained",)


def test_caught_append_failure_aborts_entire_composition(streams):
    _, db, broker, store = streams
    with pytest.raises(BrokerRefusal, match="transaction_aborted"), broker.transaction("atomic") as tx:
        tx.execute(db, "UPDATE mpmc_stream SET last_time=5 WHERE stream_id='s'")
        with pytest.raises(BrokerRefusal, match="stream_event_too_large"):
            store.append_in(tx, "s", 1, "x" * 13, now=5)
    assert db.execute("SELECT next_seq,last_time FROM mpmc_stream WHERE stream_id='s'").fetchone() == (1, 0)


def test_retention_delete_failure_rolls_back_append_and_counter(streams):
    _, db, _, store = streams
    store.append("s", 1, "old", now=1)
    db.execute("CREATE TEMP TRIGGER no_delete BEFORE DELETE ON mpmc_stream_event "
               "BEGIN SELECT RAISE(ABORT,'fail'); END")
    with pytest.raises(BrokerRefusal, match="storage_unavailable"):
        store.append("s", 2, "new", now=11)
    assert db.execute("SELECT next_seq,retained_from FROM mpmc_stream").fetchone() == (2, 1)
    assert db.execute("SELECT text FROM mpmc_stream_event").fetchone() == ("old",)
    db.execute("DROP TRIGGER no_delete")
    assert store.append("s", 2, "new", now=11) == 2


def test_independent_producers_same_sequence_commit_once(streams):
    path, db, _, _ = streams
    barrier = threading.Barrier(2)

    def append():
        with closing(sqlite3.connect(path)) as conn, conn:
            store = EventStreams(conn, Broker(conn, BUDGET, identity_retention_seconds=604800.0), LIMITS, stream_class=CLASS)
            barrier.wait(3)
            return store.append("s", 1, "same", now=1)
    with ThreadPoolExecutor(2) as pool:
        a, b = pool.submit(append), pool.submit(append)
        assert a.result(5) == b.result(5) == 1
    assert db.execute("SELECT COUNT(*) FROM mpmc_stream_event").fetchone()[0] == 1
    assert db.execute("SELECT next_seq FROM mpmc_stream").fetchone()[0] == 2


def test_foreign_and_finished_transaction_refused(streams, tmp_path):
    _, _, broker, store = streams
    with broker.transaction("old") as old:
        pass
    with pytest.raises(BrokerRefusal, match="transaction_mismatch"):
        store.append_in(old, "s", 1, "no", now=1)
    with closing(sqlite3.connect(tmp_path / "other.db")) as db, db:
        other = Broker(db, BUDGET, identity_retention_seconds=604800.0)
        with other.transaction("foreign") as tx, pytest.raises(BrokerRefusal, match="transaction_mismatch"):
            store.append_in(tx, "s", 1, "no", now=1)


def test_unknown_commit_replays_original_event(tmp_path):
    class LostCommit(sqlite3.Connection):
        lose = False

        def commit(self):
            super().commit()
            if self.lose:
                self.lose = False
                raise sqlite3.OperationalError("reply lost")

    with closing(sqlite3.connect(tmp_path / "lost.db", factory=LostCommit)) as db, db:
        store = EventStreams(db, Broker(db, BUDGET, identity_retention_seconds=604800.0), LIMITS, stream_class=CLASS)
        store.configure("s", POLICY)
        db.lose = True
        with pytest.raises(BrokerRefusal, match="transaction_unknown"):
            store.append("s", 1, "body", now=1)
        assert store.append("s", 1, "body", now=2) == 1
        page = store.read_stream("s", 0, 3, now=2)
        assert len(page.events) == 1 and page.events[0].recorded_at == 1


def test_unknown_schema_is_not_repaired_and_other_limits_open(streams):
    _, db, broker, _ = streams
    # Other limits on reopen are operating values.
    EventStreams(db, broker, StreamLimits(3, 32), stream_class=CLASS).configure("third", POLICY)
    db.execute("UPDATE mpmc_stream_settings SET version=99")
    db.commit()
    with pytest.raises(BrokerRefusal, match="stream_schema_mismatch"):
        EventStreams(db, broker, LIMITS, stream_class=CLASS)
    assert db.execute("SELECT version FROM mpmc_stream_settings").fetchone()[0] == 99


@pytest.mark.parametrize("phase", ["before", "after"])
def test_process_exit_at_commit_preserves_sequence_and_retention(tmp_path, phase):
    path = tmp_path / "crash.db"
    with closing(sqlite3.connect(path)) as db, db:
        store = EventStreams(db, Broker(db, BUDGET, identity_retention_seconds=604800.0), LIMITS, stream_class=CLASS)
        store.configure("s", POLICY)
        store.append("s", 1, "old", now=1)
    script = '''
import os, sqlite3, sys
from lnmpmc import Broker, EventStreams, PublishLimits, StreamLimits
class ExitCommit(sqlite3.Connection):
    armed = False
    def commit(self):
        if self.armed and sys.argv[2] == "before": os._exit(23)
        super().commit()
        if self.armed: os._exit(23)
db = sqlite3.connect(sys.argv[1], factory=ExitCommit)
store = EventStreams(db, Broker(db, PublishLimits(10,10000,10), identity_retention_seconds=604800.0), StreamLimits(2,32), stream_class="c")
db.armed = True
store.append("s", 2, "new", now=11)
'''
    result = subprocess.run([sys.executable, "-c", script, str(path), phase],
        env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[2] / "src")},
        capture_output=True, timeout=5, check=False)
    assert result.returncode == 23, result.stderr
    with closing(sqlite3.connect(path)) as db, db:
        expected = [(1, "old")] if phase == "before" else [(2, "new")]
        assert db.execute("SELECT seq,text FROM mpmc_stream_event").fetchall() == expected
        assert db.execute("SELECT next_seq,retained_from FROM mpmc_stream").fetchone() == (
            (2, 1) if phase == "before" else (3, 2))
        store = EventStreams(db, Broker(db, BUDGET, identity_retention_seconds=604800.0), LIMITS, stream_class=CLASS)
        store.append("s", 2, "new", now=11)
        assert db.execute("SELECT seq,text FROM mpmc_stream_event").fetchall() == [(2, "new")]


@pytest.mark.parametrize("args", [(0, 12, 10), (3, 0, 10), (3, 12, 0), (True, 12, 10),
                                  (3, 12, float("nan")), (3, 12, float("inf"))])
def test_invalid_policy_requires_finite_explicit_budgets(args):
    with pytest.raises(BrokerRefusal, match="invalid_stream_policy"):
        StreamPolicy(*args)


def test_partial_schema_is_refused_without_repair(streams):
    _, db, broker, _ = streams
    db.execute("DROP TABLE mpmc_stream_event")
    db.commit()
    with pytest.raises(BrokerRefusal, match="stream_schema_mismatch"):
        EventStreams(db, broker, LIMITS, stream_class=CLASS)
    assert db.execute("SELECT name FROM sqlite_master WHERE name='mpmc_stream_event'").fetchone() is None


def test_open_without_limits_attaches_to_existing_streams_only(streams, tmp_path, caplog):
    # a holder of no operating limits never creates and never compares usage with a stale value.
    _, db, broker, _ = streams
    with caplog.at_level(logging.INFO, logger="lnmpmc"):
        attached = EventStreams(db, broker, None, stream_class=CLASS)
    assert not any(record.levelno >= logging.ERROR for record in caplog.records)
    assert any(record.levelno == logging.INFO and "stream usage check skipped — class=c streams=1" in
               record.getMessage() for record in caplog.records)
    attached.configure("s", StreamPolicy(4, 12, 10))
    assert db.execute("SELECT max_events FROM mpmc_stream WHERE stream_id='s'").fetchone() == (4,)
    assert attached.append("s", 1, "x", now=1) == 1
    assert [event.text for event in attached.read_stream("s", 0, 3, now=1).events] == ["x"]
    with pytest.raises(BrokerRefusal, match="invalid_request"):
        attached.configure("new", POLICY)
    assert db.execute("SELECT COUNT(*) FROM mpmc_stream").fetchone() == (1,)
    empty = sqlite3.connect(tmp_path / "empty.db")
    with pytest.raises(BrokerRefusal, match="stream_schema_mismatch"):
        EventStreams(empty, Broker(empty, BUDGET, identity_retention_seconds=604800.0), None, stream_class=CLASS)
    assert empty.execute("SELECT COUNT(*) FROM sqlite_master WHERE name LIKE 'mpmc_stream%'").fetchone() == (0,)
    empty.close()


def test_a_read_snapshot_reads_the_stored_retention_and_writes_nothing(streams):
    path, db, _, store = streams
    from lnmpmc.streams import read_retained
    from lnmpmc.transaction import read_transaction

    store.append("s", 1, "one", now=1)
    store.append("s", 2, "two", now=2)
    reader = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
    try:
        before = reader.execute("PRAGMA data_version").fetchone()[0]
        with read_transaction(reader) as tx:
            page = read_retained(tx, reader, "s", 0, 3)
        # Past the age limit, but nothing pruned it yet: still readable, nothing written.
        assert [event.seq for event in page.events] == [1, 2] and page.gap is None and page.eof
        assert reader.execute("PRAGMA data_version").fetchone()[0] == before
        assert not reader.in_transaction
        with read_transaction(reader) as tx, pytest.raises(BrokerRefusal, match="stream_cursor_ahead"):
            read_retained(tx, reader, "s", 3, 1)
        with pytest.raises(sqlite3.OperationalError, match="readonly"), read_transaction(reader) as tx:
            tx.execute(reader, "DELETE FROM mpmc_stream_event")
        # The writer prunes; the reader then answers the lost range from the stored start.
        with store._broker.transaction("prune") as write:
            assert store.prune_in(write, "s", now=12.5) == 3
        with read_transaction(reader) as tx:
            page = read_retained(tx, reader, "s", 0, 3)
        assert page.events == () and page.gap == (1, 2) and page.retained_from == 3 and page.next_seq == 2
    finally:
        reader.close()


def test_the_streams_due_for_prune_are_found_by_a_plain_read(streams):
    path, db, _, store = streams
    from lnmpmc.streams import streams_due_for_prune

    store.append("s", 1, "one", now=1)
    assert streams_due_for_prune(db, CLASS, now=5, limit=10) == ()
    assert streams_due_for_prune(db, CLASS, now=11, limit=10) == ("s",)
    assert streams_due_for_prune(db, "other", now=11, limit=10) == ()
    assert not db.in_transaction
    with store._broker.transaction("prune") as tx:
        store.prune_in(tx, "s", now=11)
    assert streams_due_for_prune(db, CLASS, now=11, limit=10) == ()


def test_the_unclassified_streams_due_for_prune_are_found_apart(streams):
    path, db, _, store = streams
    from lnmpmc.streams import streams_due_for_prune

    store.append("s", 1, "one", now=1)
    db.execute("UPDATE mpmc_stream SET stream_class=NULL WHERE stream_id='s'")
    db.commit()
    assert streams_due_for_prune(db, CLASS, now=11, limit=10) == ()
    assert streams_due_for_prune(db, None, now=11, limit=10) == ("s",)
    with store._broker.transaction("prune") as tx:
        store.prune_in(tx, "s", now=11)  # any class's store prunes it by the stream's own age limit
    assert streams_due_for_prune(db, None, now=11, limit=10) == ()
