"""The reply a durable message's handler gave, kept beside its lnmpmc message.

One row per message id, in the same ledger file as the lnmpmc tables and written through the broker's transaction
token, so the reply and the claim it settles live in one store. A row is written once: a redelivered message whose
handler folded its key writes the same reply again, and the first row stays. A row lives as long as its message's
identity: when lnmpmc retires the identity (:func:`lnmpmc.retire_message_identities`), the same transaction deletes the
replies whose message is gone, so a later resend of that key is ``request_expired`` and never finds a stale reply.

A reply may be kept sealed. The service hands a sealing when its replies can carry text the
deployment keeps encrypted (:class:`~lnservicepattern.reply_sealing.ReplySealing`); for each reply it says whether to seal it, and the sealed octets go into the sealed table
beside the plain one, under the same message id and the same retirement. A reply it does not seal (receipts and
numbers) stays plain JSON as before. Reading a sealed row asks the same sealing to open it; a sealed row with no
sealing to open it raises, because answering it any other way would be a silent fallback. Without a sealing nothing
is sealed and nothing changes. This module does not know what is sealed or with what: the octets are the sealing's.

lnmpmc does not know these tables; this module reads ``mpmc_message`` only to find the identities that are gone.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from typing import Any

from lnmpmc import BrokerTransaction
from lnservicepattern.reply_sealing import SEALED_REPLY_TABLE, ReplySealing

logger = logging.getLogger(__name__)

OUTCOME_REPLIED = "replied"
OUTCOME_FAILED = "failed"

PLAIN_REPLY_TABLE = "lnservice_durable_reply"

_TABLES = (
    f"CREATE TABLE IF NOT EXISTS {PLAIN_REPLY_TABLE} ("
    "message_id TEXT PRIMARY KEY, "
    "outcome TEXT NOT NULL CHECK(outcome IN ('replied','failed')), "
    "body TEXT NOT NULL)",
    f"CREATE TABLE IF NOT EXISTS {SEALED_REPLY_TABLE} ("
    "message_id TEXT PRIMARY KEY, "
    "outcome TEXT NOT NULL CHECK(outcome IN ('replied','failed')), "
    "sealed BLOB NOT NULL)",
)


class SealedReplyUnopenable(RuntimeError):
    """A sealed reply row was read where no sealing was handed to open it."""


def create_reply_table_in(transaction: BrokerTransaction, connection: sqlite3.Connection) -> None:
    for statement in _TABLES:
        transaction.execute(connection, statement)


def _recorded(connection: sqlite3.Connection, message_id: str) -> bool:
    for table in (PLAIN_REPLY_TABLE, SEALED_REPLY_TABLE):
        if connection.execute(f"SELECT 1 FROM {table} WHERE message_id=?", (message_id,)).fetchone() is not None:
            return True
    return False


def record_reply_in(transaction: BrokerTransaction, connection: sqlite3.Connection, message_id: str, outcome: str,
                    body: Any, *, sealing: ReplySealing | None = None) -> bool:
    """Stage the reply of *message_id*; ``False`` when a reply was already recorded (the first one stays).

    With *sealing*, a reply it seals goes into the sealed table and a reply it leaves goes plain.
    """
    if outcome not in (OUTCOME_REPLIED, OUTCOME_FAILED):
        raise ValueError(f"reply outcome has to be replied or failed, got {outcome!r}")
    encoded = json.dumps(body, ensure_ascii=False, sort_keys=True, allow_nan=False)
    if _recorded(connection, message_id):
        logger.debug("durable reply staged — message=%s outcome=%s inserted=False (already recorded)", message_id,
                     outcome)
        return False
    sealed = None if sealing is None else sealing.seal_reply(message_id, outcome, body)
    if sealed is None:
        cursor = transaction.execute(
            connection, f"INSERT INTO {PLAIN_REPLY_TABLE}(message_id,outcome,body) VALUES(?,?,?) "
            "ON CONFLICT(message_id) DO NOTHING", (message_id, outcome, encoded))
    else:
        cursor = transaction.execute(
            connection, f"INSERT INTO {SEALED_REPLY_TABLE}(message_id,outcome,sealed) VALUES(?,?,?) "
            "ON CONFLICT(message_id) DO NOTHING", (message_id, outcome, bytes(sealed)))
    inserted = cursor.rowcount == 1
    logger.debug("durable reply staged — message=%s outcome=%s inserted=%s sealed=%s", message_id, outcome, inserted,
                 sealed is not None)
    return inserted


def read_reply(connection: sqlite3.Connection, message_id: str, *,
               sealing: ReplySealing | None = None) -> tuple[str, Any] | None:
    """The recorded ``(outcome, body)`` of *message_id*, or ``None``; a plain read outside any transaction.

    A sealed row is opened with *sealing*; a sealed row and no *sealing* raises :class:`SealedReplyUnopenable`.
    """
    row = connection.execute(f"SELECT outcome,body FROM {PLAIN_REPLY_TABLE} WHERE message_id=?",
                             (message_id,)).fetchone()
    if row is not None:
        return str(row[0]), json.loads(row[1])
    sealed_row = connection.execute(f"SELECT outcome,sealed FROM {SEALED_REPLY_TABLE} WHERE message_id=?",
                                    (message_id,)).fetchone()
    if sealed_row is None:
        return None
    outcome = str(sealed_row[0])
    if sealing is None:
        logger.error("durable reply of message %s is sealed and no sealing was handed to open it", message_id)
        raise SealedReplyUnopenable(f"the reply of message {message_id} is sealed; the service handed no sealing to "
                                    "open it")
    body = sealing.open_reply(message_id, outcome, bytes(sealed_row[1]))
    logger.debug("durable sealed reply opened — message=%s outcome=%s", message_id, outcome)
    return outcome, body


def retire_orphan_replies_in(transaction: BrokerTransaction, connection: sqlite3.Connection) -> int:
    """Delete, in the identity retirement's transaction, every reply (plain or sealed) whose message identity is
    gone."""
    retired = 0
    for table in (PLAIN_REPLY_TABLE, SEALED_REPLY_TABLE):
        cursor = transaction.execute(
            connection, f"DELETE FROM {table} WHERE message_id NOT IN (SELECT message_id FROM mpmc_message)")
        retired += int(cursor.rowcount)
    return retired


__all__ = [
    "OUTCOME_FAILED",
    "OUTCOME_REPLIED",
    "PLAIN_REPLY_TABLE",
    "ReplySealing",
    "SEALED_REPLY_TABLE",
    "SealedReplyUnopenable",
    "create_reply_table_in",
    "read_reply",
    "record_reply_in",
    "retire_orphan_replies_in",
]
