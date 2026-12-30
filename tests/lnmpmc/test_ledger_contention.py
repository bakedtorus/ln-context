"""Ledger write lock contention: the broker begins the whole transaction again within its backoff.

Another connection holds the write lock with ``BEGIN IMMEDIATE``. The broker's own connection waits only
``LOCK_WAIT`` per attempt (the product keeps sqlite's 5 s; here it is shortened so one attempt is cheap),
so a hold longer than one attempt and shorter than the deadline proves the retry. Past the deadline the
refusal is ``storage_busy``, distinct from ``storage_unavailable``; a commit failure is never retried.
"""

import logging
import sqlite3
import threading
import time

import pytest

from lnmpmc import BackoffBounds, Broker, BrokerRefusal, PublishLimits, PublishRequest

LIMITS = PublishLimits(100, 100000, 20)
LOCK_WAIT = 0.05
BOUNDS = BackoffBounds(0.01, 0.05, 2.0)


def opened(path, *, bounds=BOUNDS, factory=sqlite3.Connection):
    db = sqlite3.connect(path, timeout=LOCK_WAIT, factory=factory)
    broker = Broker(db, LIMITS, identity_retention_seconds=604800.0, contention_backoff=bounds)
    db.execute("CREATE TABLE IF NOT EXISTS probe(id TEXT PRIMARY KEY)")
    db.commit()
    return db, broker


def hold(path, seconds=None):
    """Take the write lock on another connection; release it after *seconds* (or by hand)."""
    holder = sqlite3.connect(path, timeout=0, isolation_level=None, check_same_thread=False)
    holder.execute("BEGIN IMMEDIATE")
    timer = None
    if seconds is not None:
        timer = threading.Timer(seconds, lambda: (holder.rollback(), holder.close()))
        timer.start()
    return holder, timer


def request(target, key="key"):
    return PublishRequest("result", (target,), key, {"n": 1}, first_sent_at=time.time())


def test_a_transaction_waiting_longer_than_one_attempt_succeeds_after_retrying(tmp_path, caplog):
    """The lock goes when the broker says it waits, not on a timer: one attempt's own lock wait is sqlite's sum of
    sleeps it asked for, which launchd's Standard class stretches past a timer's 0.4 s."""
    db, broker = opened(tmp_path / "l.db")
    holder, _ = hold(tmp_path / "l.db")
    waits = []

    def release_at_the_retry_wait(seconds):
        waits.append(seconds)
        holder.rollback()
        holder.close()

    with caplog.at_level(logging.DEBUG, logger="lnmpmc"):
        with broker.transaction("busy-op", contention_wait=release_at_the_retry_wait) as tx:
            tx.execute(db, "INSERT INTO probe VALUES('written')")
    assert len(waits) == 1
    assert db.execute("SELECT id FROM probe").fetchall() == [("written",)]
    retries = [r for r in caplog.records if "ledger write lock busy" in r.getMessage()]
    assert retries and all(r.levelno == logging.DEBUG for r in retries)
    assert any("taken after retry" in r.getMessage() for r in caplog.records)
    db.close()


def test_a_publication_and_an_address_registration_retry_the_same_way(tmp_path):
    db, broker = opened(tmp_path / "l.db")
    sender, target = broker.register_address("s"), broker.register_address("t")
    _, timer = hold(tmp_path / "l.db", seconds=0.3)
    receipt = broker.publish(sender, request(target))
    timer.join()
    assert not receipt.replayed
    _, timer = hold(tmp_path / "l.db", seconds=0.3)
    broker.register_address("u")
    timer.join()
    db.close()


def test_a_lock_held_past_the_deadline_is_refused_storage_busy(tmp_path, caplog):
    db, broker = opened(tmp_path / "l.db", bounds=BackoffBounds(0.01, 0.05, 0.3))
    holder, _ = hold(tmp_path / "l.db")
    try:
        started = time.monotonic()
        with caplog.at_level(logging.DEBUG, logger="lnmpmc"), pytest.raises(BrokerRefusal) as refused:
            with broker.transaction("busy-op") as tx:
                tx.execute(db, "INSERT INTO probe VALUES('never')")
        elapsed = time.monotonic() - started
    finally:
        holder.rollback()
        holder.close()
    assert refused.value.code == "storage_busy" and refused.value.request_id == "busy-op"
    assert isinstance(refused.value.__cause__, sqlite3.OperationalError)
    # The deadline bounds the retries; one more attempt's own lock wait may run past it.
    assert 0.3 - 0.05 <= elapsed < 0.3 + LOCK_WAIT + 0.5
    exhausted = [r for r in caplog.records if "ledger write lock not taken" in r.getMessage()]
    assert len(exhausted) == 1 and exhausted[0].levelno == logging.ERROR
    assert "attempts=" in exhausted[0].getMessage() and "elapsed=" in exhausted[0].getMessage()
    assert not db.in_transaction and db.execute("SELECT COUNT(*) FROM probe").fetchone()[0] == 0
    # The broker stays usable once the lock is free.
    with broker.transaction("after") as tx:
        tx.execute(db, "INSERT INTO probe VALUES('after')")
    db.close()


def test_without_bounds_a_lock_wait_is_refused_storage_busy_at_once(tmp_path):
    db, broker = opened(tmp_path / "l.db", bounds=None)
    sender, target = broker.register_address("s"), broker.register_address("t")
    holder, _ = hold(tmp_path / "l.db")
    try:
        started = time.monotonic()
        with pytest.raises(BrokerRefusal, match="^storage_busy$"):
            broker.publish(sender, request(target))
        assert time.monotonic() - started < 1.0
    finally:
        holder.rollback()
        holder.close()
    db.close()


def test_a_lock_wait_inside_a_rolled_back_transaction_is_storage_busy(tmp_path):
    db, broker = opened(tmp_path / "l.db")
    with pytest.raises(BrokerRefusal, match="^storage_busy$"), broker.transaction("inner") as tx:
        tx.execute(db, "INSERT INTO probe VALUES('rolled back')")
        raise sqlite3.OperationalError("database is locked")
    assert not db.in_transaction and db.execute("SELECT COUNT(*) FROM probe").fetchone()[0] == 0
    db.close()


def test_any_other_storage_error_stays_storage_unavailable(tmp_path):
    db, broker = opened(tmp_path / "l.db")
    with pytest.raises(BrokerRefusal, match="^storage_unavailable$"), broker.transaction("inner") as tx:
        tx.execute(db, "INSERT INTO probe VALUES('a')")
        tx.execute(db, "INSERT INTO probe VALUES('a')")  # IntegrityError
    with pytest.raises(BrokerRefusal, match="^storage_unavailable$"), broker.transaction("disk") as tx:
        raise sqlite3.OperationalError("disk I/O error")
    db.close()


class LockedCommit(sqlite3.Connection):
    """A commit that sqlite refuses with its lock words after the statements ran: the outcome is unknown."""

    armed = False
    commits = 0

    def commit(self):
        if self.armed:
            self.armed = False
            LockedCommit.commits += 1
            raise sqlite3.OperationalError("database is locked")
        super().commit()


def test_a_failure_during_commit_is_never_retried_and_keeps_its_code(tmp_path):
    db, broker = opened(tmp_path / "l.db", factory=LockedCommit)
    sender, target = broker.register_address("s"), broker.register_address("t")
    LockedCommit.commits = 0
    db.armed = True
    with pytest.raises(BrokerRefusal, match="^transaction_unknown$"), broker.transaction("commit-op") as tx:
        tx.execute(db, "INSERT INTO probe VALUES('maybe')")
    db.armed = True
    with pytest.raises(BrokerRefusal, match="^publish_unknown$"):
        broker.publish(sender, request(target))
    db.armed = True
    with pytest.raises(BrokerRefusal, match="^storage_unavailable$"):
        broker.register_address("u")
    assert LockedCommit.commits == 3  # one commit each: none was begun again
    db.close()


def test_bounds_of_the_wrong_type_are_refused(tmp_path):
    db = sqlite3.connect(tmp_path / "l.db")
    with pytest.raises(BrokerRefusal, match="invalid_limits"):
        Broker(db, LIMITS, identity_retention_seconds=604800.0, contention_backoff=(0.1, 5.0, 45.0))  # type: ignore[arg-type]
    db.close()


def test_a_deadline_counted_from_an_earlier_submission_is_spent_sooner(tmp_path, caplog):
    db, broker = opened(tmp_path / "l.db", bounds=BackoffBounds(0.01, 0.05, 0.5))
    holder, _ = hold(tmp_path / "l.db")
    try:
        with caplog.at_level(logging.ERROR, logger="lnmpmc"), pytest.raises(BrokerRefusal) as refused, \
                broker.transaction("queued-op", deadline_from=time.monotonic() - 0.45) as tx:
            tx.execute(db, "INSERT INTO probe VALUES('no')")
        assert refused.value.code == "storage_busy"
        # One attempt and no retry: 0.45 s of the 0.5 s were spent before it began. Counted in attempts, not in wall
        # time — sqlite counts its lock wait in the sleeps it asked for, and launchd's timer coalescing stretches
        # each, so one attempt of LOCK_WAIT has been seen to take 0.4 s.
        [line] = [record.getMessage() for record in caplog.records if "ledger write lock not taken" in
                  record.getMessage()]
        assert "request=queued-op attempts=1 " in line, line
    finally:
        holder.rollback()
        holder.close()
    with broker.transaction("free", deadline_from=time.monotonic() - 100) as tx:
        tx.execute(db, "INSERT INTO probe VALUES('first attempt needs no deadline')")
    db.close()
