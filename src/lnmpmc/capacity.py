"""Independent retained-message budgets for trusted traffic classes.

Message count and bytes count only retained bodies: a message whose deliveries all settled has its
body reclaimed (:mod:`lnmpmc.retention`) and no longer consumes its class's budget.

Classification belongs to the service, never to an untrusted payload or kind.
This reserves storage budgets, not disk space or a separate consumer queue.

The budgets are operating values given at every open, never the store's identity:
:func:`configure` records the values this open runs on in
``mpmc_capacity_limit`` (the row also anchors each class's foreign key) and never
compares them with what an earlier open recorded. A budget below the current usage
refuses only new admission — loudly, naming class, usage and limit — while retained
messages and their deliveries keep being claimed, resumed and processed.

``mpmc_capacity_change`` (schema 4) keeps the receipts of the retired administrative
change path as history; nothing writes it any more.
"""

from __future__ import annotations

import logging
import sqlite3

from lnmpmc.values import BrokerRefusal, PublishLimits

logger = logging.getLogger(__name__)

CHANGE_SCHEMA = """CREATE TABLE IF NOT EXISTS mpmc_capacity_change (
    request_id TEXT PRIMARY KEY, configuration TEXT NOT NULL)"""

CAPACITY_MIGRATION = (
    """CREATE TABLE mpmc_capacity_limit (
        class TEXT PRIMARY KEY CHECK(class IN ('general','result','control')),
        max_messages INTEGER NOT NULL CHECK(max_messages>0),
        max_payload_bytes INTEGER NOT NULL CHECK(max_payload_bytes>0),
        max_pending_per_address INTEGER NOT NULL CHECK(max_pending_per_address>0))""",
    """CREATE TABLE mpmc_message_capacity (
        message_id TEXT PRIMARY KEY REFERENCES mpmc_message(message_id),
        class TEXT NOT NULL REFERENCES mpmc_capacity_limit(class))""",
    "CREATE INDEX mpmc_capacity_class ON mpmc_message_capacity(class)",
    ("INSERT INTO mpmc_capacity_limit SELECT 'general',max_messages,max_payload_bytes,"
     "max_pending_per_address FROM mpmc_identity"),
    "INSERT INTO mpmc_message_capacity SELECT message_id,'general' FROM mpmc_message",
    "UPDATE mpmc_identity SET version=3 WHERE singleton=1",
)


def class_usage(db: sqlite3.Connection, name: str) -> tuple[int, int, int]:
    """Retained messages, their canonical bytes and the largest per-recipient backlog of one class."""
    count, used = db.execute("SELECT COUNT(*),COALESCE(SUM(m.payload_bytes),0) FROM mpmc_message m "
                             "JOIN mpmc_message_capacity c USING(message_id) WHERE c.class=? AND m.payload_state='retained'",
                             (name,)).fetchone()
    pending = db.execute("SELECT COALESCE(MAX(n),0) FROM (SELECT COUNT(*) n FROM mpmc_delivery d "
                         "JOIN mpmc_message_capacity c USING(message_id) WHERE c.class=? "
                         "AND d.state NOT IN ('acknowledged','skipped') GROUP BY d.recipient_id)",
                         (name,)).fetchone()[0]
    return int(count), int(used), int(pending)


def _over(usage: tuple[int, int, int], budget: PublishLimits) -> bool:
    count, used, pending = usage
    return (count > budget.max_messages or used > budget.max_payload_bytes
            or pending > budget.max_pending_per_address)


def configure(db: sqlite3.Connection, limits: dict[str, PublishLimits], *, upgrading: bool) -> None:
    """Called inside initialization's transaction; records this open's operating budgets."""
    if upgrading:
        for statement in CAPACITY_MIGRATION:
            db.execute(statement)
    stored = {row[0]: tuple(row[1:]) for row in db.execute(
        "SELECT class,max_messages,max_payload_bytes,max_pending_per_address FROM mpmc_capacity_limit")}
    for name, budget in limits.items():
        values = (budget.max_messages, budget.max_payload_bytes, budget.max_pending_per_address)
        if stored.get(name) != values:
            if name in stored:
                logger.info("capacity budget changed on open — class=%s recorded=%s operating=%s",
                            name, stored[name], values)
            db.execute("INSERT INTO mpmc_capacity_limit VALUES(?,?,?,?) ON CONFLICT(class) DO UPDATE SET "
                       "max_messages=excluded.max_messages,max_payload_bytes=excluded.max_payload_bytes,"
                       "max_pending_per_address=excluded.max_pending_per_address", (name, *values))
        usage = class_usage(db, name)
        if _over(usage, budget):
            logger.error("capacity budget below current usage — class=%s messages=%s/%s bytes=%s/%s "
                         "pending=%s/%s; new admission in this class is refused until usage drains, retained "
                         "deliveries are still processed", name, usage[0], budget.max_messages, usage[1],
                         budget.max_payload_bytes, usage[2], budget.max_pending_per_address)
    general = limits["general"]
    db.execute("UPDATE mpmc_identity SET max_messages=?,max_payload_bytes=?,max_pending_per_address=? "
               "WHERE singleton=1", (general.max_messages, general.max_payload_bytes, general.max_pending_per_address))
    if db.execute("SELECT 1 FROM mpmc_message m LEFT JOIN mpmc_message_capacity c USING(message_id) "
                  "WHERE c.message_id IS NULL LIMIT 1").fetchone():
        raise BrokerRefusal("schema_mismatch")


def check_capacity(db: sqlite3.Connection, limits: dict[str, PublishLimits], name: str,
                   recipients: tuple[str, ...], size: int, request_id: str) -> None:
    budget = limits[name]
    count, used = db.execute("SELECT COUNT(*),COALESCE(SUM(m.payload_bytes),0) FROM mpmc_message m "
                            "JOIN mpmc_message_capacity c USING(message_id) WHERE c.class=? AND m.payload_state='retained'",
                            (name,)).fetchone()
    if count >= budget.max_messages or used + size > budget.max_payload_bytes:
        if count > budget.max_messages or used > budget.max_payload_bytes:
            logger.error("publication refused — class=%s usage above its operating budget: messages=%s/%s "
                         "bytes=%s/%s request=%s", name, count, budget.max_messages, used,
                         budget.max_payload_bytes, request_id)
        else:
            logger.warning("publication capacity exhausted — class=%s messages=%s/%s bytes=%s+%s/%s request=%s",
                           name, count, budget.max_messages, used, size, budget.max_payload_bytes, request_id)
        raise BrokerRefusal("queue_full", request_id)
    for recipient in recipients:
        pending = db.execute("SELECT COUNT(*) FROM mpmc_delivery d JOIN mpmc_message_capacity c USING(message_id) "
                             "WHERE d.recipient_id=? AND c.class=? AND d.state NOT IN ('acknowledged','skipped')",
                             (recipient, name)).fetchone()[0]
        if pending >= budget.max_pending_per_address:
            if pending > budget.max_pending_per_address:
                logger.error("publication refused — class=%s recipient=%s pending above its operating budget: "
                             "%s/%s request=%s", name, recipient, pending, budget.max_pending_per_address,
                             request_id)
            else:
                logger.warning("recipient capacity exhausted — class=%s recipient=%s pending=%s/%s request=%s",
                               name, recipient, pending, budget.max_pending_per_address, request_id)
            raise BrokerRefusal("queue_full", request_id)
