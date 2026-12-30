"""Message body reclaim once every delivery is settled.

A message body is retained while any of its deliveries can still be claimed or read through
the queue: ``queued``, ``claimed`` and ``dead_letter`` (a dead letter can be retried). When the
last delivery settles — ``acknowledged`` or ``skipped`` — the settling operation reclaims the body
in its own transaction: ``payload`` becomes NULL and ``payload_state`` becomes ``reclaimed``. The
header (sender, request id, digest, kind, ``payload_bytes``) stays, so a replay of the same request
still answers its original receipt and a different digest is still ``request_conflict``.

Capacity budgets count only retained bodies (:mod:`lnmpmc.capacity`). A composition layer that
reads a body after settlement must keep its own copy while the delivery is unsettled; lnmpmc restores a
reclaimed body only when an acknowledged delivery returns to its queue
(:meth:`lnmpmc.DeliveryQueue.return_acknowledged`), from the caller's copy verified against the request
digest. Only lnmpmc writes ``payload``/``payload_state``.

A store written before reclaim existed still holds settled bodies. :func:`reclaim_settled_payloads`
is the public sweep for them: the composition layer calls it inside its own transaction once it has
kept every copy it reads after settlement, never before.

A reclaimed message's identity — its header, its delivery rows and its capacity row — is retired by
:func:`retire_message_identities` once nothing can resend it: its sender address is retired (a
retired sender's resend is ``address_retired``), or ``first_sent_at`` is older than the broker's
``identity_retention_seconds`` (such a resend is ``request_expired``, refused before any header
lookup). The composition layer names the message ids its own live records still need; lnmpmc never
reads the composition layer's tables.
"""

from __future__ import annotations

import logging
import sqlite3

from collections.abc import Collection

from lnmpmc.broker import Broker
from lnmpmc.transaction import BrokerTransaction
from lnmpmc.values import BrokerRefusal

logger = logging.getLogger(__name__)

SETTLED_STATES = ("acknowledged", "skipped")
# A reclaimed message nothing unsettled points at, whose sender is retired or whose window passed (cutoff twice).
_RETIRABLE_MESSAGES = (
    "SELECT m.message_id,a.state='retired',m.first_sent_at<? FROM mpmc_message m "
    "JOIN mpmc_address a ON a.address_id=m.sender_id WHERE m.payload_state='reclaimed' "
    "AND (a.state='retired' OR m.first_sent_at<?) "
    "AND NOT EXISTS(SELECT 1 FROM mpmc_delivery d WHERE d.message_id=m.message_id "
    "AND d.state NOT IN (?,?))")


def reclaim_if_settled(db: sqlite3.Connection, delivery_id: str) -> bool:
    """Reclaim the body of *delivery_id*'s message when all its deliveries are settled.

    Runs inside the settling operation's open transaction on the broker's connection; answers
    whether this call reclaimed. A message that is already reclaimed while a delivery is being
    settled breaks the retention invariant (a settled delivery never returns to the queue) and is
    logged as an error; nothing is changed then.
    """
    row = db.execute("SELECT m.message_id,m.payload_state,m.payload_bytes,c.class FROM mpmc_delivery d "
                     "JOIN mpmc_message m USING(message_id) LEFT JOIN mpmc_message_capacity c USING(message_id) "
                     "WHERE d.delivery_id=?", (delivery_id,)).fetchone()
    if row is None:
        raise BrokerRefusal("delivery_absent")
    message_id, state, size, capacity_class = row
    if db.execute("SELECT 1 FROM mpmc_delivery WHERE message_id=? AND state NOT IN (?,?) LIMIT 1",
                  (message_id, *SETTLED_STATES)).fetchone():
        logger.debug("body retained — message=%s delivery=%s has unsettled deliveries", message_id, delivery_id)
        return False
    if state != "retained":
        logger.error("body already reclaimed when its last delivery settled — message=%s delivery=%s state=%s",
                     message_id, delivery_id, state)
        return False
    db.execute("UPDATE mpmc_message SET payload=NULL,payload_state='reclaimed' "
               "WHERE message_id=? AND payload_state='retained'", (message_id,))
    logger.info("message body reclaimed — message=%s class=%s bytes=%s delivery=%s",
                message_id, capacity_class, size, delivery_id)
    return True


def reclaim_settled_payloads(broker: Broker, transaction: BrokerTransaction,
                             connection: sqlite3.Connection) -> dict[str, tuple[int, int]]:
    """Reclaim every retained body whose deliveries are all settled, inside *transaction*.

    Answers ``{class: (messages, bytes)}`` of what this call reclaimed; provisional until the outer
    commit. Faults abort the token.
    """
    broker.validate_transaction(transaction, connection)
    try:
        rows = connection.execute(
            "SELECT m.message_id,m.payload_bytes,COALESCE(c.class,'unclassified') FROM mpmc_message m "
            "LEFT JOIN mpmc_message_capacity c USING(message_id) WHERE m.payload_state='retained' "
            "AND EXISTS(SELECT 1 FROM mpmc_delivery d WHERE d.message_id=m.message_id) "
            "AND NOT EXISTS(SELECT 1 FROM mpmc_delivery d WHERE d.message_id=m.message_id "
            "AND d.state NOT IN (?,?))", SETTLED_STATES).fetchall()
        reclaimed: dict[str, tuple[int, int]] = {}
        for message_id, size, capacity_class in rows:
            connection.execute("UPDATE mpmc_message SET payload=NULL,payload_state='reclaimed' "
                               "WHERE message_id=? AND payload_state='retained'", (message_id,))
            count, total = reclaimed.get(capacity_class, (0, 0))
            reclaimed[capacity_class] = (count + 1, total + int(size))
            logger.debug("settled body reclaimed by sweep — message=%s class=%s bytes=%s",
                         message_id, capacity_class, size)
        logger.info("settled bodies swept — messages=%s by_class=%s", len(rows),
                    {name: {"messages": n, "bytes": b} for name, (n, b) in sorted(reclaimed.items())})
        return reclaimed
    except BaseException:
        transaction.abort()
        raise


def retire_message_identities(broker: Broker, transaction: BrokerTransaction, connection: sqlite3.Connection,
                              keep_message_ids: Collection[str], *, max_messages: int | None = None) -> dict[str, int]:
    """Delete the identity of every reclaimed message nothing can resend, inside *transaction*.

    A message is retired when its body is reclaimed, none of its deliveries is unsettled, it is not in
    *keep_message_ids*, and its sender is retired or ``now - first_sent_at`` exceeds the broker's
    ``identity_retention_seconds``. Answers ``{"messages", "deliveries", "by_sender_retired",
    "by_window", "kept", "more"}``; provisional until the outer commit. Faults abort the token.

    *max_messages* bounds one call: at most that many messages are retired, and ``more`` is 1 when
    retirable messages were left for a next call — the writer splits a large retirement into transactions
    other work runs between. Without it every retirable message goes in this call and ``more`` is 0.
    """
    broker.validate_transaction(transaction, connection)
    try:
        keep = frozenset(keep_message_ids)
        if any(not isinstance(item, str) for item in keep):
            raise BrokerRefusal("invalid_request")
        if max_messages is not None and (type(max_messages) is not int or max_messages < 1):
            raise BrokerRefusal("invalid_request")
        cutoff = broker.wall_time() - broker.identity_retention_seconds
        rows = connection.execute(_RETIRABLE_MESSAGES, (cutoff, cutoff, *SETTLED_STATES)).fetchall()
        counts = {"messages": 0, "deliveries": 0, "by_sender_retired": 0, "by_window": 0, "kept": 0, "more": 0}
        for message_id, sender_retired, expired in rows:
            if message_id in keep:
                counts["kept"] += 1
                continue
            if max_messages is not None and counts["messages"] >= max_messages:
                counts["more"] = 1
                break
            counts["deliveries"] += connection.execute("DELETE FROM mpmc_delivery WHERE message_id=?",
                                                       (message_id,)).rowcount
            connection.execute("DELETE FROM mpmc_message_capacity WHERE message_id=?", (message_id,))
            connection.execute("DELETE FROM mpmc_message WHERE message_id=?", (message_id,))
            counts["messages"] += 1
            counts["by_window" if expired else "by_sender_retired"] += 1
            logger.debug("message identity retired — message=%s sender_retired=%s window_passed=%s",
                         message_id, bool(sender_retired), bool(expired))
        logger.info("message identities retired — messages=%s deliveries=%s by_window=%s by_sender_retired=%s "
                    "kept_for_live_records=%s more=%s retention=%s", counts["messages"], counts["deliveries"],
                    counts["by_window"], counts["by_sender_retired"], counts["kept"], counts["more"],
                    broker.identity_retention_seconds)
        return counts
    except BaseException:
        transaction.abort()
        raise


def retirable_message_identities(transaction: BrokerTransaction, connection: sqlite3.Connection, *, cutoff: float,
                                 keep_message_ids: Collection[str]) -> int:
    """How many identities :func:`retire_message_identities` would delete now, read only.

    *transaction* is any live token on *connection* — a read snapshot on a read-only connection included — and
    *cutoff* is the broker clock's now minus ``identity_retention_seconds``. The writer asks this before it
    takes the write lock, so a periodic retirement with nothing to retire writes nothing.
    """
    transaction.validate(connection)
    keep = frozenset(keep_message_ids)
    rows = transaction.execute(connection, _RETIRABLE_MESSAGES, (cutoff, cutoff, *SETTLED_STATES)).fetchall()
    return sum(1 for row in rows if row[0] not in keep)
