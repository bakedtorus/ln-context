"""Atomic publication and lookup; authenticated addresses enter here.

The caller owns the connection and authenticates/authorizes sender and routes.
No payload field can select the sender. DeliveryQueue owns claim operations.

Every write transaction begins with ``BEGIN IMMEDIATE``, which takes the ledger's write lock before any
statement runs. sqlite's refusal to take that lock within the connection's own wait ("database is
locked" / busy) is the lock contention of the design: nothing was written, so the broker begins the
whole transaction again after the wait :func:`lnmpmc.backoff.next_wait` answers for the broker's
``contention_backoff``, and raises ``storage_busy`` when that answer is stop (or when no bounds were
given). A lock wait refused later inside a transaction that is confirmed rolled back is also
``storage_busy``. A failure during commit (``publish_unknown`` / ``transaction_unknown``) and every other
storage error (``storage_unavailable``) are never retried.
"""

from __future__ import annotations

import logging
import math
import sqlite3
import threading
import time
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager

from lnmpmc.backoff import BackoffBounds, next_wait
from lnmpmc.capacity import CHANGE_SCHEMA, check_capacity, configure
from lnmpmc.schema import CLAIM_MIGRATION, FIRST_SENT_BACKFILL, FIRST_SENT_MIGRATION, STATEMENTS
from lnmpmc.transaction import BrokerTransaction
from lnmpmc.values import (
    BrokerAddress,
    BrokerRefusal,
    DeliveryReceipt,
    PublishLimits,
    PublishReceipt,
    PublishRequest,
    nonempty,
)

logger = logging.getLogger(__name__)

# A first_sent_at ahead of this broker's clock by more than this is refused as invalid_request.
# Senders and the broker read the same host's wall clock; the bound absorbs an NTP
# step between two reads, while a value from a broken clock cannot extend a key's life by more.
FIRST_SENT_FUTURE_SKEW_SECONDS = 300.0
SCHEMA_VERSION = 5
# sqlite's own words for a lock it could not take within the connection's wait.
_LOCK_WAIT_MESSAGES = ("database is locked", "database is busy", "database table is locked")


def _lock_wait(failed: BaseException) -> bool:
    """Whether *failed* is sqlite's lock-wait refusal (``SQLITE_BUSY`` / ``SQLITE_LOCKED``)."""
    if not isinstance(failed, sqlite3.OperationalError):
        return False
    message = str(failed).lower()
    return any(words in message for words in _LOCK_WAIT_MESSAGES)


def _storage_code(failed: BaseException) -> str:
    """``storage_busy`` for a lock wait, else ``storage_unavailable`` — for failures that wrote nothing."""
    return "storage_busy" if _lock_wait(failed) else "storage_unavailable"


class Broker:
    """Budgets are this open's operating values, never the store's identity.

    ``identity_retention_seconds`` is an operating value like the budgets: a request whose
    ``first_sent_at`` is older than it is refused ``request_expired`` whether or not its header still
    exists, so retiring a header never turns a late resend into a new message.

    The service explicitly selects a capacity class after authorization. The
    broker does not infer priority from message kind or payload. Unconfigured
    reserved classes refuse publication; limits are not deployment defaults.
    Each open records its budgets without comparing them with an earlier open's;
    a budget below the current usage refuses only new admission (loudly).
    Schema upgrades require the caller to exclude older running writers.

    ``contention_backoff`` bounds the retry of a write transaction whose write lock was not taken;
    without it such a transaction is refused ``storage_busy`` at once.
    """
    def __init__(self, connection: sqlite3.Connection, limits: PublishLimits, *,
                 control_limits: PublishLimits | None = None, result_limits: PublishLimits | None = None,
                 identity_retention_seconds: float, clock: Callable[[], float] | None = None,
                 contention_backoff: BackoffBounds | None = None,
                 contention_wait: Callable[[float], None] | None = None) -> None:
        if (isinstance(identity_retention_seconds, bool) or not isinstance(identity_retention_seconds, (int, float))
                or not math.isfinite(identity_retention_seconds) or identity_retention_seconds <= 0):
            raise BrokerRefusal("invalid_limits")
        if contention_backoff is not None and not isinstance(contention_backoff, BackoffBounds):
            raise BrokerRefusal("invalid_limits")
        self._contention_backoff = contention_backoff
        self._contention_wait = contention_wait
        self.identity_retention_seconds = float(identity_retention_seconds)
        # The wall clock is read at each use, so it is the process's time.time unless a clock is given.
        self._clock: Callable[[], float] = clock if clock is not None else (lambda: time.time())
        self._db = connection
        self._thread = threading.get_ident()
        self._transaction_authority = object()
        self._capacity_limits = {"general": limits}
        for name, budget in (("control", control_limits), ("result", result_limits)):
            if budget is not None:
                self._capacity_limits[name] = budget
        self._check_idle()
        # An explicit connection keeps composition independent of path discovery.
        try:
            self._db.execute("PRAGMA foreign_keys=ON")
            mode = self._db.execute("PRAGMA journal_mode=WAL").fetchone()[0]
            if mode != "wal":
                raise BrokerRefusal("storage_unavailable")
            self._db.execute("PRAGMA synchronous=FULL")
        except sqlite3.Error as failed:
            raise BrokerRefusal(_storage_code(failed)) from failed
        with self._write():
            tables = {row[0] for row in self._db.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name GLOB 'mpmc_*'")}
            required = {"mpmc_identity", "mpmc_address", "mpmc_message", "mpmc_delivery"}
            if tables:
                if not required <= tables:
                    raise BrokerRefusal("schema_mismatch")
                row = self._db.execute("SELECT version FROM mpmc_identity WHERE singleton=1").fetchone()
                if row is None or row[0] not in (1, 2, 3, 4, SCHEMA_VERSION):
                    raise BrokerRefusal("schema_mismatch")
                if row[0] >= 2 and "mpmc_owner" not in tables:
                    raise BrokerRefusal("schema_mismatch")
                if row[0] >= 3 and not {"mpmc_capacity_limit", "mpmc_message_capacity"} <= tables:
                    raise BrokerRefusal("schema_mismatch")
                if row[0] >= 4 and "mpmc_capacity_change" not in tables:
                    raise BrokerRefusal("schema_mismatch")
                columns = {column[1] for column in self._db.execute("PRAGMA table_info(mpmc_message)")}
                if row[0] == SCHEMA_VERSION and "first_sent_at" not in columns:
                    raise BrokerRefusal("schema_mismatch")
            for statement in STATEMENTS:
                self._db.execute(statement)
            self._db.execute("INSERT OR IGNORE INTO mpmc_identity VALUES(1,1,?,?,?,?)", (
                uuid.uuid4().hex, limits.max_messages, limits.max_payload_bytes,
                limits.max_pending_per_address))
            row = self._db.execute("SELECT broker_id FROM mpmc_identity WHERE singleton=1").fetchone()
            assert row is not None
            self.broker_id: str = row[0]
            version = self._db.execute("SELECT version FROM mpmc_identity").fetchone()[0]
            if version == 1:
                for statement in CLAIM_MIGRATION:
                    self._db.execute(statement)
            configure(self._db, self._capacity_limits, upgrading=version < 3)
            if version < 4:
                self._db.execute(CHANGE_SCHEMA)
                self._db.execute("UPDATE mpmc_identity SET version=4 WHERE singleton=1")
            if version < SCHEMA_VERSION:
                for statement in FIRST_SENT_MIGRATION:
                    self._db.execute(statement)
                opened = self.wall_time()
                upgraded = self._db.execute(FIRST_SENT_BACKFILL, (opened,)).rowcount
                self._db.execute("UPDATE mpmc_identity SET version=? WHERE singleton=1", (SCHEMA_VERSION,))
                if upgraded:
                    logger.info("message headers given first_sent_at on upgrade — headers=%s first_sent_at=%s "
                                "(the opening time: they live one more retention window)", upgraded, opened)

    @property
    def connection(self) -> sqlite3.Connection:
        """The one connection this broker writes on; a composition binds its stores to it."""
        return self._db

    def check_request_age(self, sender_id: str, request_id: str, first_sent_at: object) -> float:
        """The one rule for a keyed request's age; answers the validated ``first_sent_at``.

        Not a finite non-negative number, or ahead of this broker's clock by more than
        :data:`FIRST_SENT_FUTURE_SKEW_SECONDS`, is ``invalid_request``; older than
        ``identity_retention_seconds`` is ``request_expired``. A composition layer's own dedup ledger asks the
        same question before its receipt lookup, so a retired receipt never turns a late resend into a new request.
        """
        if (isinstance(first_sent_at, bool) or not isinstance(first_sent_at, (int, float))
                or not math.isfinite(first_sent_at) or first_sent_at < 0):
            raise BrokerRefusal("invalid_request", request_id)
        sent = float(first_sent_at)
        now = self.wall_time()
        if sent > now + FIRST_SENT_FUTURE_SKEW_SECONDS:
            logger.warning("request refused — first_sent_at ahead of the broker clock: sender=%s request=%s "
                           "first_sent_at=%s now=%s skew_limit=%s", sender_id, request_id, sent,
                           now, FIRST_SENT_FUTURE_SKEW_SECONDS)
            raise BrokerRefusal("invalid_request", request_id)
        if now - sent > self.identity_retention_seconds:
            logger.warning("request refused — older than the identity retention: sender=%s request=%s "
                           "first_sent_at=%s now=%s retention=%s", sender_id, request_id, sent,
                           now, self.identity_retention_seconds)
            raise BrokerRefusal("request_expired", request_id)
        return sent

    def wall_time(self) -> float:
        """This broker's wall clock in epoch seconds — the clock ``first_sent_at`` is compared with."""
        value = self._clock()
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
            raise BrokerRefusal("invalid_clock")
        return float(value)

    def validate_transaction(self, transaction: BrokerTransaction, connection: sqlite3.Connection) -> None:
        """Bind an adjacent store to this broker's exact connection and issuer."""
        if connection is not self._db:
            raise BrokerRefusal("transaction_mismatch")
        transaction.validate(self._db, self._transaction_authority)

    def _check_idle(self) -> None:
        if threading.get_ident() != self._thread:
            raise BrokerRefusal("transaction_mismatch")
        try:
            active = self._db.in_transaction
        except sqlite3.Error as failed:
            raise BrokerRefusal("storage_unavailable") from failed
        if active:
            raise BrokerRefusal("transaction_mismatch")

    @contextmanager
    def _write(self, request_id: str = "", deadline_from: float | None = None,
               contention_wait: Callable[[float], None] | None = None) -> Iterator[None]:
        self._check_idle()
        if contention_wait is None:
            self._begin_write(request_id, deadline_from)
        else:
            self._begin_write(request_id, deadline_from, contention_wait=contention_wait)
        committing = False
        try:
            yield
            committing = True
            self._db.commit()
        except BaseException as failed:
            # Never let a rollback error replace an indeterminate commit outcome.
            try:
                self._db.rollback()
            except sqlite3.Error:
                logger.exception("broker rollback failed — request=%s", request_id)
            if isinstance(failed, sqlite3.Error):
                if committing:
                    code = "publish_unknown" if request_id else "storage_unavailable"
                elif _lock_wait(failed) and not self._in_transaction():
                    code = "storage_busy"  # refused before commit and confirmed rolled back
                else:
                    code = "storage_unavailable"
                logger.error("broker storage failure — code=%s request=%s", code, request_id)
                raise BrokerRefusal(code, request_id) from failed
            raise

    def _in_transaction(self) -> bool:
        """Whether the connection still holds a transaction; an unreadable state counts as held."""
        try:
            return bool(self._db.in_transaction)
        except sqlite3.Error:
            return True

    def _begin_write(self, request_id: str, deadline_from: float | None = None, *,
                     contention_wait: Callable[[float], None] | None = None) -> None:
        """Take the write lock, retrying lock contention within ``contention_backoff``.

        ``BEGIN IMMEDIATE`` takes the lock before the transaction runs anything, so a refused begin is a
        whole transaction not yet started; beginning again is running it again from the start. Each
        attempt waits on the lock as long as the connection's own timeout allows. The retry deadline counts
        from *deadline_from* (a :func:`time.monotonic` value) when given — a caller that queued the
        transaction gives its submission time, so the queue wait and the lock wait share one deadline
        — else from this call.
        """
        started = time.monotonic() if deadline_from is None else deadline_from
        attempt = 0
        while True:
            attempt += 1
            try:
                self._db.execute("BEGIN IMMEDIATE")
            except sqlite3.Error as failed:
                if not _lock_wait(failed) or self._in_transaction():
                    logger.error("broker storage failure — code=storage_unavailable request=%s", request_id)
                    raise BrokerRefusal("storage_unavailable", request_id) from failed
                elapsed = time.monotonic() - started
                bounds = self._contention_backoff
                wait = None if bounds is None else next_wait(bounds, attempt, elapsed)
                if wait is None:
                    logger.error("ledger write lock not taken — code=storage_busy request=%s attempts=%d "
                                 "elapsed=%.3fs bounds=%s", request_id, attempt, elapsed, bounds)
                    raise BrokerRefusal("storage_busy", request_id) from failed
                logger.debug("ledger write lock busy — request=%s attempt=%d elapsed=%.3fs retry_in=%.3fs",
                             request_id, attempt, elapsed, wait)
                waiter = self._contention_wait if contention_wait is None else contention_wait
                if waiter is None:
                    time.sleep(wait)
                else:
                    waiter(wait)
                continue
            if attempt > 1:
                logger.debug("ledger write lock taken after retry — request=%s attempts=%d elapsed=%.3fs",
                             request_id, attempt, time.monotonic() - started)
            return

    def register_address(self, address_id: str) -> BrokerAddress:
        nonempty(address_id)
        with self._write():
            row = self._db.execute("SELECT state FROM mpmc_address WHERE address_id=?", (address_id,)).fetchone()
            if row and row[0] == "retired":
                raise BrokerRefusal("address_retired")
            self._db.execute("INSERT OR IGNORE INTO mpmc_address VALUES(?,'active',1)", (address_id,))
        return BrokerAddress(self.broker_id, address_id)

    def register_address_in(self, tx: BrokerTransaction, address_id: str) -> BrokerAddress:
        """Stage an address with a composition-layer record; provisional until outer commit.

        Same rules as :meth:`register_address`: an active address is kept, a
        retired one is never revived.
        """
        self.validate_transaction(tx, self._db)
        try:
            nonempty(address_id)
            row = tx.execute(self._db, "SELECT state FROM mpmc_address WHERE address_id=?", (address_id,)).fetchone()
            if row and row[0] == "retired":
                raise BrokerRefusal("address_retired")
            tx.execute(self._db, "INSERT OR IGNORE INTO mpmc_address VALUES(?,'active',1)", (address_id,))
            logger.debug("address staged — address=%s", address_id)
        except BaseException:
            tx.abort()
            raise
        return BrokerAddress(self.broker_id, address_id)

    @contextmanager
    def transaction(self, operation_id: str, *, deadline_from: float | None = None,
                    contention_wait: Callable[[float], None] | None = None) -> Iterator[BrokerTransaction]:
        """Compose stores on this connection; success means the outer commit ran.

        A failed commit reports transaction_unknown with the original operation
        key. The caller must inspect its durable records instead of rerunning an
        external effect. No host or network call belongs inside this context.
        *deadline_from* moves the start of the lock contention deadline back to a
        :func:`time.monotonic` value the caller took earlier.
        """
        nonempty(operation_id)
        if deadline_from is not None and (isinstance(deadline_from, bool) or not isinstance(deadline_from, (int, float))
                                          or not math.isfinite(deadline_from)):
            raise BrokerRefusal("invalid_request", operation_id)
        token = None
        try:
            scope = (self._write(operation_id, deadline_from) if contention_wait is None else
                     self._write(operation_id, deadline_from, contention_wait))
            with scope:
                token = BrokerTransaction(self._db, self._transaction_authority)
                logger.debug("broker transaction started — operation=%s transaction=%s",
                             operation_id, token.transaction_id)
                yield token
                token.validate(self._db, self._transaction_authority)
            logger.info("broker transaction committed — operation=%s transaction=%s",
                        operation_id, token.transaction_id)
        except BrokerRefusal as failed:
            if failed.code == "publish_unknown":
                raise BrokerRefusal("transaction_unknown", operation_id) from failed
            raise
        finally:
            if token is not None:
                token.finish()

    def retire_address(self, address: BrokerAddress) -> None:
        self._scope(address)
        with self._write():
            row = self._db.execute("UPDATE mpmc_address SET state='retired' WHERE address_id=?", (address.address_id,))
            if not row.rowcount:
                raise BrokerRefusal("address_absent")

    def retire_address_in(self, tx: BrokerTransaction, address: BrokerAddress) -> None:
        """Fence new publications atomically with a composition-layer receipt."""
        self.validate_transaction(tx, self._db)
        try:
            self._scope(address)
            row = tx.execute(self._db, "UPDATE mpmc_address SET state='retired' WHERE address_id=?",
                             (address.address_id,))
            if not row.rowcount:
                raise BrokerRefusal("address_absent")
        except BaseException:
            tx.abort()
            raise

    def _scope(self, address: BrokerAddress) -> None:
        if address.broker_id != self.broker_id:
            raise BrokerRefusal("broker_mismatch")

    def _active(self, address: BrokerAddress) -> None:
        self._scope(address)
        row = self._db.execute("SELECT state FROM mpmc_address WHERE address_id=?", (address.address_id,)).fetchone()
        if row is None:
            raise BrokerRefusal("address_absent")
        if row[0] != "active":
            raise BrokerRefusal("address_retired")

    def _receipt(self, message_id: str, replayed: bool) -> PublishReceipt:
        rows = self._db.execute(
            "SELECT delivery_id,recipient_id,queue_seq,state FROM mpmc_delivery "
            "WHERE message_id=? ORDER BY recipient_id", (message_id,)).fetchall()
        return PublishReceipt(message_id, tuple(
            DeliveryReceipt(row[0], BrokerAddress(self.broker_id, row[1]), row[2], row[3]) for row in rows
        ), replayed)

    def lookup_publish(self, sender: BrokerAddress, request_id: str) -> PublishReceipt | None:
        self._check_idle()
        self._scope(sender)
        nonempty(request_id)
        # A single read snapshot covers identity and every recipient's state.
        try:
            self._db.execute("BEGIN")
            row = self._db.execute("SELECT message_id FROM mpmc_message WHERE sender_id=? AND request_id=?",
                                   (sender.address_id, request_id)).fetchone()
            return None if row is None else self._receipt(row[0], True)
        except sqlite3.Error as failed:
            raise BrokerRefusal(_storage_code(failed), request_id) from failed
        finally:
            try:
                self._db.rollback()
            except sqlite3.Error as failed:
                raise BrokerRefusal("storage_unavailable", request_id) from failed

    def publish(self, sender: BrokerAddress, request: PublishRequest, *, capacity_class: str = "general") -> PublishReceipt:
        with self._write(request.request_id):
            receipt = self._publish(sender, request, capacity_class)
        logger.info("publication committed — message=%s class=%s replayed=%s recipients=%d",
                    receipt.message_id, capacity_class, receipt.replayed, len(receipt.deliveries))
        return receipt

    def capacity_available(self, transaction: BrokerTransaction, recipient: BrokerAddress, *,
                           capacity_class: str, messages: int, payload_bytes: int) -> bool:
        """Observe explicit headroom in the caller's write transaction.

        This does not reserve capacity. Payload bytes include canonical envelope
        overhead; only retained bodies consume the budget — a message whose deliveries
        all settled has its body reclaimed and keeps only its identity.
        Only an ordinary capacity shortage returns False; faults abort the token.
        """
        transaction.validate(self._db, self._transaction_authority)
        try:
            self._active(recipient)
            if type(capacity_class) is not str or capacity_class not in self._capacity_limits:
                raise BrokerRefusal("capacity_class_unavailable")
            if any(type(n) is not int or n < 1 for n in (messages, payload_bytes)):
                raise BrokerRefusal("invalid_capacity_requirement")
            budget = self._capacity_limits[capacity_class]
            count, used = self._db.execute(
                "SELECT COUNT(*),COALESCE(SUM(m.payload_bytes),0) FROM mpmc_message m "
                "JOIN mpmc_message_capacity c USING(message_id) WHERE c.class=? AND m.payload_state='retained'",
                (capacity_class,)).fetchone()
            pending = self._db.execute(
                "SELECT COUNT(*) FROM mpmc_delivery d JOIN mpmc_message_capacity c USING(message_id) "
                "WHERE d.recipient_id=? AND c.class=? AND d.state NOT IN ('acknowledged','skipped')",
                (recipient.address_id, capacity_class)).fetchone()[0]
            available = (count + messages <= budget.max_messages
                         and used + payload_bytes <= budget.max_payload_bytes
                         and pending + messages <= budget.max_pending_per_address)
            if not available:
                over = (count > budget.max_messages or used > budget.max_payload_bytes
                        or pending > budget.max_pending_per_address)
                logger.log(logging.ERROR if over else logging.INFO,
                           "capacity admission blocked — class=%s recipient=%s messages=%s/%s bytes=%s/%s "
                           "pending=%s/%s above_budget=%s", capacity_class, recipient.address_id, count,
                           budget.max_messages, used, budget.max_payload_bytes, pending,
                           budget.max_pending_per_address, over)
            return bool(available)
        except BaseException:
            transaction.abort()
            raise

    def publish_in(
        self, transaction: BrokerTransaction, sender: BrokerAddress, request: PublishRequest, *,
        capacity_class: str = "general",
    ) -> PublishReceipt:
        """Stage a publication; the receipt is provisional until outer commit."""
        transaction.validate(self._db, self._transaction_authority)
        try:
            return self._publish(sender, request, capacity_class)
        except BaseException:
            transaction.abort()
            raise

    def _publish(self, sender: BrokerAddress, request: PublishRequest, capacity_class: str) -> PublishReceipt:
        self._scope(sender)
        if type(capacity_class) is not str or capacity_class not in self._capacity_limits:
            raise BrokerRefusal("capacity_class_unavailable", request.request_id)
        recipients, canonical, digest = request.canonical()
        size = len(canonical.encode("utf-8"))
        # Before the header lookup: a retired identity must not turn an old request into a new one.
        sent = self.check_request_age(sender.address_id, request.request_id, request.first_sent_at)
        known = self._db.execute(
            "SELECT message_id,request_digest FROM mpmc_message WHERE sender_id=? AND request_id=?",
            (sender.address_id, request.request_id)).fetchone()
        if known:
            recorded = self._db.execute("SELECT class FROM mpmc_message_capacity WHERE message_id=?",
                                        (known[0],)).fetchone()
            if recorded is None:
                raise BrokerRefusal("schema_mismatch")
            if known[1] != digest or recorded[0] != capacity_class:
                raise BrokerRefusal("request_conflict", request.request_id)
            return self._receipt(known[0], True)
        self._active(sender)
        for recipient in recipients:
            self._active(recipient)
        check_capacity(self._db, self._capacity_limits, capacity_class,
                       tuple(r.address_id for r in recipients), size, request.request_id)
        message_id = uuid.uuid4().hex
        self._db.execute("INSERT INTO mpmc_message (message_id,sender_id,request_id,request_digest,kind,"
                         "payload_state,payload,payload_bytes,first_sent_at) VALUES(?,?,?,?,?,'retained',?,?,?)", (
            message_id, sender.address_id, request.request_id, digest, request.kind, canonical, size, sent))
        self._db.execute("INSERT INTO mpmc_message_capacity VALUES(?,?)", (message_id, capacity_class))
        for recipient in recipients:
            sequence = self._db.execute("SELECT next_seq FROM mpmc_address WHERE address_id=?",
                                        (recipient.address_id,)).fetchone()[0]
            self._db.execute("UPDATE mpmc_address SET next_seq=next_seq+1 WHERE address_id=?",
                             (recipient.address_id,))
            self._db.execute("INSERT INTO mpmc_delivery "
                             "(delivery_id,message_id,recipient_id,queue_id,queue_seq,state,attempts) "
                             "VALUES(?,?,?,?,?,'queued',0)", (
                uuid.uuid4().hex, message_id, recipient.address_id, recipient.address_id, sequence))
        return self._receipt(message_id, False)
