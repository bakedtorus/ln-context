"""Bounded observation streams, separate from delivery responsibility.

Trusted assembly supplies stream identity, authorization and an explicit clock.
Sequences belong to the producer: retry the same sequence and text after an
unknown commit. Expired sequences are never reinserted. Nothing here
acknowledges a message or alters execution responsibility.

Retention maintenance belongs to the writer: an append prunes its
stream before it adds, :meth:`EventStreams.prune_in` prunes one stream on its own
(the writer's periodic pass finds the streams due with :func:`streams_due_for_prune`,
because the age limit passes without an append), and :func:`read_retained` reads a
page from the stored retention start only, through any transaction token on any
connection — a read-only snapshot (:func:`~lnmpmc.transaction.read_transaction`)
included — and writes nothing. :meth:`EventStreams.read_stream_in` is the writer's
prune-then-read of one stream.

Limits and policies are operating values given at every open,
never the store's identity. ``mpmc_stream_settings`` keeps the limits the store was
created with only for its schema; they are not read as limits. ``max_id_bytes`` and
``max_streams`` bound only the creation of a new stream, so an existing stream stays
readable and writable after either is lowered. A stream's policy given again with
other values replaces the recorded one, and the next append or read prunes to it.

Stream classes: the caller names a class explicitly when it opens the
store, every stream it creates is recorded with that class, and ``max_streams``
counts only the streams of that class. The class is an opaque nonempty text; this
module gives no class a meaning. Schema version 2 added the class column. A version 1
store is upgraded on the first open without a caller transaction; its streams are
then unclassified (NULL) and, until a caller classifies them with
:meth:`EventStreams.classify_in`, each counts toward every class's limit, so no
limit is ever undercounted. The upgrade and every open with unclassified streams
left say so in the log.

An open without limits (``limits=None``) is an attachment to streams that already
exist, for a caller that holds no operating limits: it never creates
the schema or a stream, and it skips the open-time usage check instead of comparing
usage with a value that is not the operating one. The skip is logged at INFO.
"""

import logging
import math
import sqlite3
from dataclasses import dataclass

from lnmpmc.broker import Broker
from lnmpmc.transaction import BrokerTransaction
from lnmpmc.values import BrokerRefusal, nonempty

logger = logging.getLogger(__name__)
_MAX_SEQ = 2**63 - 1


@dataclass(frozen=True)
class StreamLimits:
    max_streams: int
    max_id_bytes: int

    def __post_init__(self) -> None:
        _positive(self.max_streams)
        _positive(self.max_id_bytes)


@dataclass(frozen=True)
class StreamPolicy:
    max_events: int
    max_bytes: int
    max_age_seconds: float

    def __post_init__(self) -> None:
        _positive(self.max_events)
        _positive(self.max_bytes)
        if (type(self.max_age_seconds) not in (int, float) or not math.isfinite(self.max_age_seconds)
                or self.max_age_seconds <= 0):
            raise BrokerRefusal("invalid_stream_policy")


@dataclass(frozen=True)
class StreamEvent:
    seq: int
    recorded_at: float
    text: str


@dataclass(frozen=True)
class StreamPage:
    events: tuple[StreamEvent, ...]
    next_seq: int
    retained_from: int
    gap: tuple[int, int] | None
    eof: bool


@dataclass(frozen=True)
class StreamWindow:
    """The latest events before a point: *events* ascending; *oldest_seq* the first of them (``None``
    when there are none); *has_older* whether a retained event stands before it; *tail_cursor* the forward cursor of
    this snapshot's tail — :func:`read_retained` after it reads only what came later; *retained_from* the stored
    retention start."""

    events: tuple[StreamEvent, ...]
    oldest_seq: int | None
    has_older: bool
    tail_cursor: int
    retained_from: int


def _positive(value: int) -> None:
    if type(value) is not int or not 0 < value < _MAX_SEQ:
        raise BrokerRefusal("invalid_stream_policy")


_VERSION = 2
_SCHEMA = (
    ("CREATE TABLE mpmc_stream_settings(singleton INTEGER PRIMARY KEY CHECK(singleton=1),"
    "version INTEGER NOT NULL,max_streams INTEGER NOT NULL,max_id_bytes INTEGER NOT NULL)"),
    ("CREATE TABLE mpmc_stream(stream_id TEXT PRIMARY KEY,next_seq INTEGER NOT NULL,"
    "retained_from INTEGER NOT NULL,last_time REAL NOT NULL,max_events INTEGER NOT NULL,"
    "max_bytes INTEGER NOT NULL,max_age REAL NOT NULL,stream_class TEXT)"),
    ("CREATE TABLE mpmc_stream_event(stream_id TEXT NOT NULL REFERENCES mpmc_stream(stream_id),"
    "seq INTEGER NOT NULL,recorded_at REAL NOT NULL,text TEXT NOT NULL,bytes INTEGER NOT NULL,"
    "PRIMARY KEY(stream_id,seq))"),
)
# Version 1 streams stay intact and unclassified; version 1 readers refuse version 2.
_CLASS_MIGRATION = (
    "ALTER TABLE mpmc_stream ADD COLUMN stream_class TEXT",
    "UPDATE mpmc_stream_settings SET version=2 WHERE singleton=1",
)
# A stream of the counted class, or one created before classes.
_COUNTED = "SELECT COUNT(*) FROM mpmc_stream WHERE stream_class=? OR stream_class IS NULL"


class EventStreams:
    def __init__(self, db: sqlite3.Connection, broker: Broker, limits: StreamLimits | None, *,
                 stream_class: str, transaction: BrokerTransaction | None = None) -> None:
        if not isinstance(stream_class, str) or not stream_class:
            raise BrokerRefusal("invalid_request")
        self._db, self._broker, self._limits = db, broker, limits
        self.stream_class = stream_class
        if transaction is not None:
            # Attach to an existing store inside a caller-owned atomic change.
            # Never create/configure schema in this path.
            try:
                self._check(transaction)
            except BaseException:
                transaction.abort()
                raise
            return
        with broker.transaction("stream-schema") as tx:
            broker.validate_transaction(tx, db)
            tables = {r[0] for r in tx.execute(db, "SELECT name FROM sqlite_master WHERE type='table' "
                                             "AND name IN ('mpmc_stream_settings','mpmc_stream','mpmc_stream_event')")}
            if tables and len(tables) != 3:
                raise BrokerRefusal("stream_schema_mismatch")
            if not tables and limits is None:
                logger.error("stream schema absent — an open without operating limits never creates it; "
                             "class=%s", stream_class)
                raise BrokerRefusal("stream_schema_mismatch")
            if not tables:
                assert limits is not None
                _create_schema(tx, db, limits)
            else:
                self._upgrade(tx)
            self._check(tx)
            unclassified = tx.execute(db, "SELECT COUNT(*) FROM mpmc_stream WHERE stream_class IS NULL").fetchone()[0]
            if unclassified:
                logger.warning("stream ledger has unclassified streams — unclassified=%s; each counts toward "
                               "every class's limit until its owner classifies it", unclassified)
            streams = tx.execute(db, _COUNTED, (stream_class,)).fetchone()[0]
            if limits is None:
                logger.info("stream usage check skipped — class=%s streams=%s; opened without operating limits, "
                            "so existing streams only and no new stream", stream_class, streams)
            elif streams > limits.max_streams:
                logger.error("stream limit below current usage — class=%s streams=%s/%s; new streams of this "
                             "class are refused until usage drains, existing streams continue",
                             stream_class, streams, limits.max_streams)

    def _upgrade(self, tx: BrokerTransaction) -> None:
        """Version 1 → 2: add the class column; existing streams stay unclassified."""
        row = tx.execute(self._db, "SELECT version FROM mpmc_stream_settings WHERE singleton=1").fetchone()
        if row is None or row[0] != 1:
            return
        for statement in _CLASS_MIGRATION:
            tx.execute(self._db, statement)
        streams = tx.execute(self._db, "SELECT COUNT(*) FROM mpmc_stream").fetchone()[0]
        logger.warning("stream ledger upgraded to version 2 (stream classes) — streams=%s left unclassified; "
                       "each counts toward every class's limit until its owner classifies it", streams)

    def _check(self, tx: BrokerTransaction) -> None:
        self._broker.validate_transaction(tx, self._db)
        row = tx.execute(self._db, "SELECT version FROM mpmc_stream_settings WHERE singleton=1").fetchone()
        if row is None or row[0] != _VERSION:
            logger.error("stream schema refused — version=%s expected=%s%s", None if row is None else row[0],
                         _VERSION, "; open it once without a caller transaction to upgrade"
                         if row is not None and row[0] == 1 else "")
            raise BrokerRefusal("stream_schema_mismatch")

    def _identity(self, stream_id: str, *, creating: bool = False) -> None:
        """Every id is nonempty UTF-8; only a new stream is held to ``max_id_bytes``."""
        nonempty(stream_id)
        try:
            size = len(stream_id.encode("utf-8"))
        except UnicodeError:
            raise BrokerRefusal("invalid_stream_id") from None
        if creating and self._limits is None:
            logger.error("new stream refused — stream=%s class=%s; opened without operating limits",
                         stream_id, self.stream_class)
            raise BrokerRefusal("invalid_request")
        if creating and self._limits is not None and size > self._limits.max_id_bytes:
            logger.warning("new stream refused — id is %s bytes, the limit is %s", size, self._limits.max_id_bytes)
            raise BrokerRefusal("invalid_stream_id")

    def configure(self, stream_id: str, policy: StreamPolicy) -> None:
        with self._broker.transaction("configure-stream") as tx:
            self.configure_in(tx, stream_id, policy)

    def configure_in(self, tx: BrokerTransaction, stream_id: str, policy: StreamPolicy) -> None:
        self._broker.validate_transaction(tx, self._db)
        try:
            self._check(tx)
            self._identity(stream_id)
            row = tx.execute(self._db, "SELECT max_events,max_bytes,max_age,stream_class FROM mpmc_stream "
                             "WHERE stream_id=?", (stream_id,)).fetchone()
            values = (policy.max_events, policy.max_bytes, policy.max_age_seconds)
            if row is not None:
                if row[3] is not None and row[3] != self.stream_class:
                    logger.error("stream configure refused — stream=%s recorded_class=%s class=%s",
                                 stream_id, row[3], self.stream_class)
                    raise BrokerRefusal("stream_schema_mismatch")
                if tuple(row[:3]) != values:
                    logger.info("stream policy changed — stream=%s recorded=%s operating=%s",
                                stream_id, tuple(row[:3]), values)
                    tx.execute(self._db, "UPDATE mpmc_stream SET max_events=?,max_bytes=?,max_age=? "
                               "WHERE stream_id=?", (*values, stream_id))
                return
            self._identity(stream_id, creating=True)
            assert self._limits is not None  # _identity refused a creation without limits
            count = tx.execute(self._db, _COUNTED, (self.stream_class,)).fetchone()[0]
            if count >= self._limits.max_streams:
                logger.error("new stream refused — class=%s streams=%s/%s stream=%s", self.stream_class, count,
                             self._limits.max_streams, stream_id)
                raise BrokerRefusal("stream_capacity_full")
            tx.execute(self._db, "INSERT INTO mpmc_stream(stream_id,next_seq,retained_from,last_time,max_events,"
                       "max_bytes,max_age,stream_class) VALUES(?,1,1,0,?,?,?,?)",
                       (stream_id, *values, self.stream_class))
        except BaseException:
            tx.abort()
            raise

    def unclassified_in(self, tx: BrokerTransaction) -> tuple[str, ...]:
        """Streams created before stream classes, in id order."""
        self._broker.validate_transaction(tx, self._db)
        try:
            self._check(tx)
            return tuple(str(row[0]) for row in tx.execute(
                self._db, "SELECT stream_id FROM mpmc_stream WHERE stream_class IS NULL ORDER BY stream_id"))
        except BaseException:
            tx.abort()
            raise

    def classify_in(self, tx: BrokerTransaction, stream_ids: tuple[str, ...]) -> int:
        """Record this store's class on the given existing streams; returns how many were unclassified.

        A stream already of this class is left as it is. A missing stream or one of
        another class is refused and nothing in the transaction is kept. No limit is
        checked: classifying never creates a stream, and an unclassified stream was
        already counted toward this class.
        """
        self._broker.validate_transaction(tx, self._db)
        try:
            self._check(tx)
            classified = 0
            for stream_id in stream_ids:
                self._identity(stream_id)
                row = tx.execute(self._db, "SELECT stream_class FROM mpmc_stream WHERE stream_id=?",
                                 (stream_id,)).fetchone()
                if row is None:
                    raise BrokerRefusal("stream_missing")
                if row[0] == self.stream_class:
                    continue
                if row[0] is not None:
                    logger.error("stream classification refused — stream=%s recorded_class=%s class=%s",
                                 stream_id, row[0], self.stream_class)
                    raise BrokerRefusal("stream_schema_mismatch")
                tx.execute(self._db, "UPDATE mpmc_stream SET stream_class=? WHERE stream_id=?",
                           (self.stream_class, stream_id))
                classified += 1
            if classified:
                logger.warning("unclassified streams classified — class=%s streams=%s", self.stream_class,
                               classified)
            return classified
        except BaseException:
            tx.abort()
            raise

    def prune_in(self, tx: BrokerTransaction, stream_id: str, *, now: float) -> int:
        """Prune one stream to its age limit inside *tx*; answers the new retention start."""
        self._broker.validate_transaction(tx, self._db)
        try:
            _, floor, _, _, _ = self._prune(tx, stream_id, now)
            return floor
        except BaseException:
            tx.abort()
            raise

    def _prune(self, tx: BrokerTransaction, stream_id: str, now: float) -> tuple[int, int, float, int, int]:
        self._check(tx)
        self._identity(stream_id)
        if type(now) not in (int, float) or not math.isfinite(now) or now < 0:
            raise BrokerRefusal("invalid_stream_time")
        row = tx.execute(self._db, "SELECT next_seq,retained_from,last_time,max_events,max_bytes,max_age "
                         "FROM mpmc_stream WHERE stream_id=?", (stream_id,)).fetchone()
        if row is None:
            raise BrokerRefusal("stream_missing")
        next_seq, floor, last_time, count_limit, byte_limit, age = row
        current = max(float(now), last_time)
        # Producer times are clamped to this persisted high-water mark. A wall
        # clock rollback can delay expiry, but cannot resurrect an expired event.
        expired = tx.execute(self._db, "SELECT MAX(seq) FROM mpmc_stream_event "
                             "WHERE stream_id=? AND recorded_at<=?", (stream_id, current - age)).fetchone()[0]
        if expired is not None:
            floor = max(floor, expired + 1)
        tx.execute(self._db, "DELETE FROM mpmc_stream_event WHERE stream_id=? AND seq<?", (stream_id, floor))
        tx.execute(self._db, "UPDATE mpmc_stream SET retained_from=?,last_time=? WHERE stream_id=?",
                   (floor, current, stream_id))
        return next_seq, floor, current, count_limit, byte_limit

    def append(self, stream_id: str, seq: int, text: str, *, now: float) -> int:
        with self._broker.transaction("append-stream") as tx:
            return self.append_in(tx, stream_id, seq, text, now=now)

    def append_in(self, tx: BrokerTransaction, stream_id: str, seq: int, text: str, *, now: float) -> int:
        self._broker.validate_transaction(tx, self._db)
        try:
            if type(seq) is not int or not 0 < seq < _MAX_SEQ or not isinstance(text, str):
                raise BrokerRefusal("invalid_stream_event")
            try:
                size = len(text.encode("utf-8"))
            except UnicodeError:
                raise BrokerRefusal("invalid_stream_event") from None
            next_seq, floor, current, count_limit, byte_limit = self._prune(tx, stream_id, now)
            if seq < floor:
                raise BrokerRefusal("stream_event_expired")
            if seq < next_seq:
                row = tx.execute(self._db, "SELECT text FROM mpmc_stream_event WHERE stream_id=? AND seq=?",
                                 (stream_id, seq)).fetchone()
                if row is None or row[0] != text:
                    raise BrokerRefusal("stream_event_conflict")
                return seq
            if seq != next_seq:
                raise BrokerRefusal("stream_sequence_gap")
            if size > byte_limit:
                raise BrokerRefusal("stream_event_too_large")
            tx.execute(self._db, "INSERT INTO mpmc_stream_event VALUES(?,?,?,?,?)", (stream_id, seq, current, text, size))
            tx.execute(self._db, "UPDATE mpmc_stream SET next_seq=? WHERE stream_id=?", (seq + 1, stream_id))
            # Keep a contiguous suffix, including zero-byte events under the row cap.
            rows = tx.execute(self._db, "SELECT seq,bytes FROM mpmc_stream_event WHERE stream_id=? ORDER BY seq DESC",
                              (stream_id,)).fetchall()
            used, retained = 0, seq
            for count, (event_seq, event_bytes) in enumerate(rows):
                if count == count_limit or used + event_bytes > byte_limit:
                    break
                used += event_bytes
                retained = event_seq
            tx.execute(self._db, "DELETE FROM mpmc_stream_event WHERE stream_id=? AND seq<?", (stream_id, retained))
            tx.execute(self._db, "UPDATE mpmc_stream SET retained_from=? WHERE stream_id=?", (retained, stream_id))
            logger.debug("stream append staged — stream=%s seq=%s retained_from=%s", stream_id, seq, retained)
            return seq
        except BaseException:
            tx.abort()
            raise

    def read_stream(self, stream_id: str, after_seq: int, limit: int, *, now: float) -> StreamPage:
        """next_seq is the last delivered/skipped cursor; eof is snapshot-local.

        gap is the inclusive lost range. No cursor silently rewinds, and an
        unknown/future cursor is refused. Retention maintenance commits with
        the page snapshot; no queue ack or execution mutation occurs here.
        """
        with self._broker.transaction("read-stream") as tx:
            return self.read_stream_in(tx, stream_id, after_seq, limit, now=now)

    def read_stream_in(self, tx: BrokerTransaction, stream_id: str, after_seq: int,
                       limit: int, *, now: float) -> StreamPage:
        """The writer's prune-then-read of one stream in the same transaction."""
        self._broker.validate_transaction(tx, self._db)
        try:
            if type(after_seq) is not int or not 0 <= after_seq < _MAX_SEQ or type(limit) is not int or limit < 1:
                raise BrokerRefusal("invalid_stream_cursor")
            self._prune(tx, stream_id, now)
            return read_retained(tx, self._db, stream_id, after_seq, limit)
        except BaseException:
            tx.abort()
            raise


def _create_schema(tx: BrokerTransaction, db: sqlite3.Connection, limits: StreamLimits) -> None:
    for statement in _SCHEMA:
        tx.execute(db, statement)
    tx.execute(db, "INSERT INTO mpmc_stream_settings VALUES(1,?,?,?)", (_VERSION, limits.max_streams, limits.max_id_bytes))


def ensure_schema_in(tx: BrokerTransaction, db: sqlite3.Connection, limits: StreamLimits) -> bool:
    """Create the stream tables in the caller's transaction when none stand; ``True`` when it created them.

    For a writer that appends to a stream class of its own on a ledger no stream store opened yet.
    *limits* is recorded for the schema only, as the plain open records it; a partial schema is refused.
    """
    tx.validate(db)
    tables = {r[0] for r in tx.execute(db, "SELECT name FROM sqlite_master WHERE type='table' "
                                       "AND name IN ('mpmc_stream_settings','mpmc_stream','mpmc_stream_event')")}
    if tables and len(tables) != 3:
        raise BrokerRefusal("stream_schema_mismatch")
    if tables:
        return False
    _create_schema(tx, db, limits)
    logger.info("stream schema created in the caller's transaction — max_streams=%s", limits.max_streams)
    return True


def read_retained(tx: BrokerTransaction, db: sqlite3.Connection, stream_id: str, after_seq: int,
                  limit: int) -> StreamPage:
    """A page of *stream_id* after *after_seq* from the stored retention start, writing nothing.

    *tx* is any live token on *db* — a read snapshot on a read-only connection or a writer's transaction.
    next_seq is the last delivered/skipped cursor; eof is snapshot-local; gap is the inclusive lost range
    below the stored retention start. No cursor silently rewinds, and an unknown/future cursor is refused.
    Events past the age limit stay readable until the writer prunes them.
    """
    tx.validate(db)
    try:
        if type(after_seq) is not int or not 0 <= after_seq < _MAX_SEQ or type(limit) is not int or limit < 1:
            raise BrokerRefusal("invalid_stream_cursor")
        nonempty(stream_id)
        version = tx.execute(db, "SELECT version FROM mpmc_stream_settings WHERE singleton=1").fetchone()
        if version is None or version[0] != _VERSION:
            logger.error("stream read refused — schema version=%s expected=%s", None if version is None else version[0],
                         _VERSION)
            raise BrokerRefusal("stream_schema_mismatch")
        row = tx.execute(db, "SELECT next_seq,retained_from,max_events FROM mpmc_stream WHERE stream_id=?",
                         (stream_id,)).fetchone()
        if row is None:
            raise BrokerRefusal("stream_missing")
        tail, floor, count_limit = int(row[0]), int(row[1]), int(row[2])
        if after_seq >= tail:
            raise BrokerRefusal("stream_cursor_ahead")
        if limit > count_limit:
            raise BrokerRefusal("stream_read_too_large")
        cursor = max(after_seq, floor - 1)
        events = tuple(StreamEvent(*event) for event in tx.execute(db,
            "SELECT seq,recorded_at,text FROM mpmc_stream_event WHERE stream_id=? AND seq>? ORDER BY seq LIMIT ?",
            (stream_id, cursor, limit)))
        cursor = events[-1].seq if events else cursor
        return StreamPage(events, cursor, floor, (after_seq + 1, floor - 1) if after_seq < floor - 1 else None,
                          cursor == tail - 1)
    except BaseException:
        tx.abort()
        raise


def read_retained_before(tx: BrokerTransaction, db: sqlite3.Connection, stream_id: str, before_seq: int | None,
                         limit: int) -> StreamWindow:
    """The latest *limit* retained events of *stream_id* before *before_seq*, ascending, writing nothing.

    ``None`` reads back from the tail; a number reads the events with ``seq < before_seq``. The window never reaches
    below the stored retention start, and ``has_older`` says whether a retained event stands before its first. The
    forward cursor of :func:`read_retained` is untouched: ``tail_cursor`` is where a forward read goes on from. A
    *before_seq* past the tail is ``stream_cursor_ahead``. A window holds at most the stream's own event bound — a
    larger *limit* reads every retained event before the point, as no more can stand.
    """
    tx.validate(db)
    try:
        if (before_seq is not None and (type(before_seq) is not int or not 0 < before_seq < _MAX_SEQ)
                or type(limit) is not int or limit < 1):
            raise BrokerRefusal("invalid_stream_cursor")
        nonempty(stream_id)
        version = tx.execute(db, "SELECT version FROM mpmc_stream_settings WHERE singleton=1").fetchone()
        if version is None or version[0] != _VERSION:
            logger.error("stream window read refused — schema version=%s expected=%s",
                         None if version is None else version[0], _VERSION)
            raise BrokerRefusal("stream_schema_mismatch")
        row = tx.execute(db, "SELECT next_seq,retained_from,max_events FROM mpmc_stream WHERE stream_id=?",
                         (stream_id,)).fetchone()
        if row is None:
            raise BrokerRefusal("stream_missing")
        tail, floor, count_limit = int(row[0]), int(row[1]), int(row[2])
        if before_seq is not None and before_seq > tail:
            raise BrokerRefusal("stream_cursor_ahead")
        end = tail if before_seq is None else before_seq
        newest_first = [StreamEvent(*event) for event in tx.execute(db,
            "SELECT seq,recorded_at,text FROM mpmc_stream_event WHERE stream_id=? AND seq>=? AND seq<? "
            "ORDER BY seq DESC LIMIT ?", (stream_id, floor, end, min(limit, count_limit)))]
        events = tuple(reversed(newest_first))
        oldest = events[0].seq if events else None
        has_older = oldest is not None and bool(tx.execute(db,
            "SELECT EXISTS(SELECT 1 FROM mpmc_stream_event WHERE stream_id=? AND seq>=? AND seq<?)",
            (stream_id, floor, oldest)).fetchone()[0])
        return StreamWindow(events, oldest, has_older, tail - 1, floor)
    except BaseException:
        tx.abort()
        raise


def streams_due_for_prune(db: sqlite3.Connection, stream_class: str | None, *, now: float,
                          limit: int) -> tuple[str, ...]:
    """Streams of *stream_class* holding an event past their age limit, at most *limit*.

    ``None`` asks for the unclassified streams — written before stream classes and not yet
    classified by their owner; each stream carries its own age limit, so any class's store may prune them.
    A plain read on any connection outside a write transaction, so the writer asks it before it takes the
    write lock and an idle ledger is never written to. A ledger without stream tables has none.
    """
    if (stream_class is not None and (not isinstance(stream_class, str) or not stream_class)
            or type(limit) is not int or limit < 1
            or type(now) not in (int, float) or not math.isfinite(now) or now < 0):
        raise BrokerRefusal("invalid_request")
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='mpmc_stream_event'").fetchone():
        return ()
    belongs = "s.stream_class IS NULL" if stream_class is None else "s.stream_class=?"
    return tuple(str(row[0]) for row in db.execute(
        f"SELECT s.stream_id FROM mpmc_stream s WHERE {belongs} AND EXISTS(SELECT 1 FROM mpmc_stream_event e "
        "WHERE e.stream_id=s.stream_id AND e.seq>=s.retained_from AND e.recorded_at<=MAX(?,s.last_time)-s.max_age) "
        "ORDER BY s.stream_id LIMIT ?", (*(() if stream_class is None else (stream_class,)), float(now), limit)))
