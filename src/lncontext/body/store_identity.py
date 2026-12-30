"""Persistent store identity and restore fencing."""

from __future__ import annotations

import logging
import sqlite3
import uuid
from dataclasses import dataclass

logger = logging.getLogger(__name__)
IDENTITY_TABLE = "store_identity"
IDENTITY_DDL = """
CREATE TABLE IF NOT EXISTS store_identity (
    singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
    store_id TEXT NOT NULL CHECK (length(trim(store_id)) > 0),
    incarnation TEXT NOT NULL CHECK (length(trim(incarnation)) > 0)
);
"""


@dataclass(frozen=True)
class StoreIdentity:
    store_id: str
    incarnation: str

    @classmethod
    def read(cls, connection: sqlite3.Connection) -> StoreIdentity:
        row = connection.execute(
            "SELECT store_id, incarnation FROM store_identity WHERE singleton=1"
        ).fetchone()
        if row is None:
            raise RuntimeError("store identity is missing")
        return cls(str(row[0]), str(row[1]))


def bootstrap_identity(connection: sqlite3.Connection) -> None:
    """Called under the schema install's writer transaction; never commits."""
    if not connection.in_transaction:
        raise RuntimeError("store identity requires a transaction")
    connection.execute(
        "INSERT OR IGNORE INTO store_identity VALUES (1, ?, ?)",
        (uuid.uuid4().hex, uuid.uuid4().hex),
    )


def renew_incarnation(connection: sqlite3.Connection) -> StoreIdentity:
    """Keep restored store ownership, fence all pre-restore request identities."""
    if not connection.in_transaction:
        raise RuntimeError("restore fencing requires a transaction")
    old = StoreIdentity.read(connection)
    connection.execute(
        "UPDATE store_identity SET incarnation=? WHERE singleton=1",
        (uuid.uuid4().hex,),
    )
    current = StoreIdentity.read(connection)
    logger.info("store restored — store=%s incarnation=%s previous=%s",
                current.store_id, current.incarnation, old.incarnation)
    return current
