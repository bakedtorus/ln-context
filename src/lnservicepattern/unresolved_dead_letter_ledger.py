"""Why a durable message's dead letter was left unresolved, kept beside its lnmpmc delivery.

The engine leaves a dead letter unsettled and unanswered when it cannot tell whether the message's effect was made:
its door's recorded reply lookup raised (``lookup_failed``), the current definition has no durable door of that name
(``door_absent``) or that door has no lookup (``lookup_absent``). This table keeps one row per
such message — the delivery, the door, the reason tag, the cause text and when it first became unresolved — staged in
the same broker transaction that made the dead letter, so a dead letter never stands without its reason. A later
lookup that fails again updates the reason and the cause and keeps the first time. The row goes in the transaction
that settles the dead letter.

The read (:func:`read_unresolved`) lists every ``dead_letter`` delivery of one queue with its message key
(``<sender address>/<request id>``, the key its handler saw), its door, its attempts and the recorded reason; never
its body. A dead letter of that queue without a row (one left before this table) reads ``unrecorded``.

lnmpmc does not know this table; this module reads ``mpmc_delivery`` and ``mpmc_message`` only.
"""

from __future__ import annotations

import logging
import sqlite3
from dataclasses import dataclass

from lnmpmc import BrokerTransaction

logger = logging.getLogger(__name__)

REASON_LOOKUP_FAILED = "lookup_failed"
REASON_DOOR_ABSENT = "door_absent"
REASON_LOOKUP_ABSENT = "lookup_absent"
REASON_UNRECORDED = "unrecorded"
UNRESOLVED_REASONS = (REASON_LOOKUP_FAILED, REASON_DOOR_ABSENT, REASON_LOOKUP_ABSENT)

_TABLE = (
    "CREATE TABLE IF NOT EXISTS lnservice_unresolved_dead_letter ("
    "message_id TEXT PRIMARY KEY, "
    "delivery_id TEXT NOT NULL, "
    "door TEXT NOT NULL, "
    "reason_tag TEXT NOT NULL CHECK(reason_tag IN ('lookup_failed','door_absent','lookup_absent')), "
    "cause TEXT NOT NULL, "
    "first_unresolved_at REAL NOT NULL)"
)


@dataclass(frozen=True)
class UnresolvedDeadLetter:
    """One unresolved dead letter as the read door shows it; no body."""

    message_key: str
    message_id: str
    delivery_id: str
    door: str
    attempts: int
    reason_tag: str
    cause: str
    first_unresolved_at: float | None

    def fields(self) -> dict[str, object]:
        return {"message_key": self.message_key, "door": self.door, "attempts": self.attempts,
                "reason_tag": self.reason_tag, "cause": self.cause, "first_unresolved_at": self.first_unresolved_at}


def create_unresolved_table_in(transaction: BrokerTransaction, connection: sqlite3.Connection) -> None:
    transaction.execute(connection, _TABLE)


def record_unresolved_in(transaction: BrokerTransaction, connection: sqlite3.Connection, *, message_id: str,
                         delivery_id: str, door: str, reason_tag: str, cause: str, now: float) -> None:
    """Stage why *message_id*'s dead letter stays unresolved; a second record keeps the first time."""
    if reason_tag not in UNRESOLVED_REASONS:
        raise ValueError(f"unresolved reason has to be one of {UNRESOLVED_REASONS}, got {reason_tag!r}")
    transaction.execute(
        connection, "INSERT INTO lnservice_unresolved_dead_letter"
        "(message_id,delivery_id,door,reason_tag,cause,first_unresolved_at) VALUES(?,?,?,?,?,?) "
        "ON CONFLICT(message_id) DO UPDATE SET reason_tag=excluded.reason_tag, cause=excluded.cause, "
        "delivery_id=excluded.delivery_id, door=excluded.door",
        (message_id, delivery_id, door, reason_tag, cause, now))
    logger.debug("unresolved dead letter staged — message=%s door=%s reason=%s", message_id, door, reason_tag)


def forget_unresolved_in(transaction: BrokerTransaction, connection: sqlite3.Connection, message_id: str) -> None:
    """Delete *message_id*'s row in the transaction that settles its dead letter."""
    transaction.execute(connection, "DELETE FROM lnservice_unresolved_dead_letter WHERE message_id=?", (message_id,))


_READ = (
    "SELECT m.sender_id || '/' || m.request_id, m.message_id, d.delivery_id, m.kind, d.attempts, "
    "u.reason_tag, u.cause, u.first_unresolved_at FROM mpmc_delivery d JOIN mpmc_message m USING(message_id) "
    "LEFT JOIN lnservice_unresolved_dead_letter u ON u.message_id=m.message_id "
    "WHERE d.queue_id=? AND d.state='dead_letter'"
)


def _row(row: tuple[object, ...]) -> UnresolvedDeadLetter:
    key, message, delivery, door, attempts, reason, cause, first = row
    return UnresolvedDeadLetter(str(key), str(message), str(delivery), str(door), int(str(attempts)),
                                REASON_UNRECORDED if reason is None else str(reason),
                                "" if cause is None else str(cause), None if first is None else float(str(first)))


def read_unresolved(connection: sqlite3.Connection, queue_id: str) -> tuple[UnresolvedDeadLetter, ...]:
    """Every ``dead_letter`` delivery of *queue_id* with its recorded reason, oldest first; a plain read."""
    rows = connection.execute(_READ + " ORDER BY u.first_unresolved_at, d.delivery_id", (queue_id,)).fetchall()
    return tuple(_row(row) for row in rows)


def read_unresolved_of_key(connection: sqlite3.Connection, queue_id: str,
                           message_key: str) -> UnresolvedDeadLetter | None:
    """The unresolved dead letter of *message_key* in *queue_id*, or ``None``."""
    row = connection.execute(_READ + " AND m.sender_id || '/' || m.request_id=?", (queue_id, message_key)).fetchone()
    return None if row is None else _row(row)


def count_unresolved(connection: sqlite3.Connection, queue_id: str) -> int:
    row = connection.execute("SELECT COUNT(*) FROM mpmc_delivery WHERE queue_id=? AND state='dead_letter'",
                             (queue_id,)).fetchone()
    return int(row[0])


__all__ = [
    "REASON_DOOR_ABSENT",
    "REASON_LOOKUP_ABSENT",
    "REASON_LOOKUP_FAILED",
    "REASON_UNRECORDED",
    "UNRESOLVED_REASONS",
    "UnresolvedDeadLetter",
    "count_unresolved",
    "create_unresolved_table_in",
    "forget_unresolved_in",
    "read_unresolved",
    "read_unresolved_of_key",
    "record_unresolved_in",
]
