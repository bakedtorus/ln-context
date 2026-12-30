"""read_retained_before reads a stream's latest events back from its tail or from a seq, ascending, inside a
read snapshot that writes nothing; windows walked back meet the retention start with every event once; the forward
cursor of read_retained is untouched; every bad request is refused and the next good one still reads."""

from __future__ import annotations

import sqlite3

import pytest

from lnmpmc import Broker, BrokerRefusal, EventStreams, PublishLimits, StreamLimits, StreamPolicy
from lnmpmc.streams import read_retained, read_retained_before
from lnmpmc.transaction import read_transaction

BUDGET = PublishLimits(10, 10000, 10)
LIMITS = StreamLimits(2, 32)
CLASS = "c"


def _store(tmp_path, policy: StreamPolicy):  # type: ignore[no-untyped-def]
    db = sqlite3.connect(tmp_path / "stream.db")
    store = EventStreams(db, Broker(db, BUDGET, identity_retention_seconds=604800.0), LIMITS, stream_class=CLASS)
    store.configure("s", policy)
    return db, store


def _append(store: EventStreams, first: int, last: int) -> None:
    for seq in range(first, last + 1):
        store.append("s", seq, f"e{seq}", now=1.0)


def _window(db: sqlite3.Connection, before: int | None, limit: int, stream: str = "s"):  # type: ignore[no-untyped-def]
    with read_transaction(db) as tx:
        return read_retained_before(tx, db, stream, before, limit)


def test_windows_back_from_the_tail_meet_the_start_with_every_event_once_and_forward_goes_on(tmp_path) -> None:
    db, store = _store(tmp_path, StreamPolicy(2000, 10**8, 10**6))
    _append(store, 1, 1500)
    first = _window(db, None, 200)
    assert [event.seq for event in first.events] == list(range(1301, 1501))
    assert (first.oldest_seq, first.has_older, first.tail_cursor, first.retained_from) == (1301, True, 1500, 1)
    assert first.events[0].text == "e1301" and first.events[-1].text == "e1500"
    seen = [event.seq for event in first.events]
    before = first.oldest_seq
    walked = 0
    for _ in range(100):
        window = _window(db, before, 200)
        walked += 1
        seen = [event.seq for event in window.events] + seen
        assert window.tail_cursor == 1500, "every window names the same tail"
        if not window.has_older:
            break
        before = window.oldest_seq
    assert walked == 7 and seen == list(range(1, 1501)), "no event missing, none twice"
    assert window.oldest_seq == 1 and len(window.events) == 100
    # The forward cursor of the tail reads only what comes after it.
    with read_transaction(db) as tx:
        assert read_retained(tx, db, "s", first.tail_cursor, 10).events == ()
    _append(store, 1501, 1502)
    with read_transaction(db) as tx:
        assert [event.seq for event in read_retained(tx, db, "s", first.tail_cursor, 10).events] == [1501, 1502]
    assert [event.seq for event in _window(db, 1301, 2).events] == [1299, 1300], "an older window stays the same"
    db.close()


def test_a_window_stops_at_the_retention_start_and_an_empty_stream_has_none(tmp_path) -> None:
    db, store = _store(tmp_path, StreamPolicy(5, 10**6, 10**6))
    empty = _window(db, None, 3)
    assert (empty.events, empty.oldest_seq, empty.has_older, empty.tail_cursor) == ((), None, False, 0)
    _append(store, 1, 12)  # five kept: 8..12
    tail = _window(db, None, 3)
    assert [event.seq for event in tail.events] == [10, 11, 12] and tail.has_older and tail.retained_from == 8
    older = _window(db, 10, 5)
    assert [event.seq for event in older.events] == [8, 9] and older.has_older is False
    assert _window(db, 8, 5).events == () and _window(db, 8, 5).oldest_seq is None
    db.close()


@pytest.mark.parametrize(("before", "limit", "reason"), [
    (0, 3, "invalid_stream_cursor"), (-1, 3, "invalid_stream_cursor"), ("3", 3, "invalid_stream_cursor"),
    (True, 3, "invalid_stream_cursor"), (None, 0, "invalid_stream_cursor"), (None, True, "invalid_stream_cursor"),
    (7, 3, "stream_cursor_ahead"),
])
def test_a_bad_window_is_refused_and_the_next_one_still_reads(tmp_path, before, limit, reason) -> None:
    db, store = _store(tmp_path, StreamPolicy(5, 10**6, 10**6))
    _append(store, 1, 5)
    with pytest.raises(BrokerRefusal, match=reason):
        _window(db, before, limit)
    with pytest.raises(BrokerRefusal, match="stream_missing"):
        _window(db, None, 3, stream="absent")
    assert [event.seq for event in _window(db, None, 2).events] == [4, 5]
    # A limit past the stream's own bound reads every retained event before the point.
    wide = _window(db, None, 500)
    assert [event.seq for event in wide.events] == [1, 2, 3, 4, 5] and wide.has_older is False
    assert db.execute("SELECT COUNT(*) FROM mpmc_stream_event").fetchone()[0] == 5, "a read writes nothing"
    db.close()
