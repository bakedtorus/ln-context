"""Fenced FIFO claims before durable execution handoff.

All results are provisional until the caller's BrokerTransaction commits. Owner
rotation is a trusted composition-layer operation: its fence confirmation must
come from actual termination/isolation, never from a lease timeout.

A delivery whose retries are exhausted, or that a nack failed for good, becomes ``dead_letter``.
It no longer blocks its queue: :meth:`DeliveryQueue.claim_next` passes over it, so the
next delivery is claimed. The transition is returned to the caller in the same transaction as a
:class:`DeadLetterTransition` (delivery and message ids, queue, message kind, attempts, reason) —
lnmpmc does not know what an error result means and never makes one; the composition layer turns the
record into one inside the caller's transaction. Retry and skip of a dead letter stay as the emergency
exit (:meth:`DeliveryQueue.retry_dead_letter`, :meth:`DeliveryQueue.skip_dead_letter`). A consumer that finds the
dead letter's effect already made settles it as acknowledged instead (:meth:`DeliveryQueue.acknowledge_dead_letter`).
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import os
import sqlite3
import time
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

from lnmpmc.backoff import BackoffBounds, next_wait
from lnmpmc.broker import Broker
from lnmpmc.retention import reclaim_if_settled
from lnmpmc.transaction import BrokerTransaction
from lnmpmc.values import BrokerAddress, BrokerRefusal, nonempty

logger = logging.getLogger(__name__)
_PROCESS_NONCE = uuid.uuid4().hex


@dataclass(frozen=True)
class RetryPolicy:
    max_attempts: int
    backoff: float
    claim_timeout: float

    def __post_init__(self) -> None:
        if type(self.max_attempts) is not int or self.max_attempts < 1:
            raise BrokerRefusal("invalid_retry_policy")
        for value, positive in ((self.backoff, False), (self.claim_timeout, True)):
            if (type(value) not in (int, float) or not math.isfinite(value)
                    or value < 0 or (positive and value == 0)):
                raise BrokerRefusal("invalid_retry_policy")


@dataclass(frozen=True)
class ClaimToken:
    delivery_id: str
    claim_id: str
    owner_epoch: int
    queue: BrokerAddress


@dataclass(frozen=True)
class MessageEnvelope:
    message_id: str
    sender: BrokerAddress
    request_id: str
    kind: str
    payload: Any
    correlation_id: str | None
    causation: Any
    digest: str


@dataclass(frozen=True)
class DeadLetterTransition:
    """One delivery that became ``dead_letter`` in the caller's transaction; provisional until commit."""

    delivery_id: str
    message_id: str
    queue: BrokerAddress
    message_kind: str
    attempts: int
    failure_reason: str


@dataclass(frozen=True)
class ClaimResult:
    status: str  # claimed / empty / head_blocked
    token: ClaimToken | None = None
    envelope: MessageEnvelope | None = None
    # Deliveries this claim turned into dead letters on its way to the head, in queue order.
    dead_lettered: tuple[DeadLetterTransition, ...] = ()


class DeliveryQueue:
    def __init__(self, connection: sqlite3.Connection, broker: Broker,
                 policy: RetryPolicy, *, clock: Callable[[], float] = time.monotonic) -> None:
        self._db = connection
        self._broker = broker
        self._policy = policy
        self._clock = clock
        # The delivery retry interval is constant (initial == max) and the attempt count ends it, so it
        # has no deadline of its own.
        self._retry_backoff = BackoffBounds(policy.backoff, policy.backoff, math.inf)

    @property
    def broker(self) -> Broker:
        """The broker this queue claims on — the composition layer publishes its error results there."""
        return self._broker

    @contextmanager
    def operation(self, tx: BrokerTransaction) -> Iterator[None]:
        self._broker.validate_transaction(tx, self._db)
        try:
            yield
        except BaseException:
            tx.abort()
            raise

    def _now(self) -> float:
        value = self._clock()
        if not math.isfinite(value) or value < 0:
            raise BrokerRefusal("invalid_clock")
        return value

    def _address(self, queue: BrokerAddress) -> None:
        if queue.broker_id != self._broker.broker_id:
            raise BrokerRefusal("broker_mismatch")
        if not self._db.execute("SELECT 1 FROM mpmc_address WHERE address_id=?", (queue.address_id,)).fetchone():
            raise BrokerRefusal("address_absent")

    def _owner(self, queue: BrokerAddress, epoch: int) -> None:
        self._address(queue)
        row = self._db.execute("SELECT epoch,lifetime,max_attempts,backoff,claim_timeout "
                               "FROM mpmc_owner WHERE queue_id=?", (queue.address_id,)).fetchone()
        if not row or row[0] != epoch or row[1] != self._lifetime():
            raise BrokerRefusal("stale_owner")
        if tuple(row[2:]) != (self._policy.max_attempts, self._policy.backoff, self._policy.claim_timeout):
            raise BrokerRefusal("retry_policy_mismatch")

    @staticmethod
    def _lifetime() -> str:
        # PID also fences a fork that inherited the module nonce.
        return f"{os.getpid()}:{_PROCESS_NONCE}"

    def activate_owner(self, tx: BrokerTransaction, queue: BrokerAddress, expected_epoch: int,
                       *, previous_owner_fenced: bool) -> int:
        with self.operation(tx):
            self._address(queue)
            if type(expected_epoch) is not int or expected_epoch < 0:
                raise BrokerRefusal("invalid_request")
            row = self._db.execute("SELECT epoch FROM mpmc_owner WHERE queue_id=?", (queue.address_id,)).fetchone()
            if (row[0] if row else 0) != expected_epoch:
                raise BrokerRefusal("stale_owner")
            if row and previous_owner_fenced is not True:
                raise BrokerRefusal("owner_not_fenced")
            epoch = expected_epoch + 1
            self._db.execute("INSERT INTO mpmc_owner VALUES(?,?,?,?,?,?) "
                             "ON CONFLICT(queue_id) DO UPDATE SET epoch=excluded.epoch,lifetime=excluded.lifetime,"
                             "max_attempts=excluded.max_attempts,backoff=excluded.backoff,claim_timeout=excluded.claim_timeout",
                             (queue.address_id, epoch, self._lifetime(), self._policy.max_attempts,
                              self._policy.backoff, self._policy.claim_timeout))
            # Never compare previous-process monotonic timestamps. Acknowledged
            # deliveries stay acknowledged; execution recovery owns them.
            self._db.execute("UPDATE mpmc_delivery SET state='queued',claim_id=NULL,owner_epoch=NULL,"
                             "claim_deadline=NULL,available_at=NULL WHERE queue_id=? AND state='claimed'",
                             (queue.address_id,))
            self._db.execute("UPDATE mpmc_delivery SET available_at=NULL WHERE queue_id=? AND state='queued'",
                             (queue.address_id,))
            logger.debug("owner staged — queue=%s epoch=%s", queue.address_id, epoch)
            return epoch

    def retake_owner(self, tx: BrokerTransaction, queue: BrokerAddress, epoch: int, *,
                     previous_owner_fenced: bool = False) -> int:
        """Take a fenced previous process's ownership at the same *epoch*: this process becomes the
        owner without a new epoch, so the records bound to *epoch* stay this owner's. The previous process is fenced as
        by :meth:`activate_owner` (its lifetime no longer matches); its claimed deliveries go back to the queue and
        queued ones lose their previous-process backoff."""
        with self.operation(tx):
            self._address(queue)
            if type(epoch) is not int or epoch < 1:
                raise BrokerRefusal("invalid_request")
            row = self._db.execute("SELECT epoch FROM mpmc_owner WHERE queue_id=?", (queue.address_id,)).fetchone()
            if row is None or row[0] != epoch:
                raise BrokerRefusal("stale_owner")
            if previous_owner_fenced is not True:
                # as activate_owner, the caller vouches that the previous owner can no longer write.
                raise BrokerRefusal("owner_not_fenced")
            self._db.execute("UPDATE mpmc_owner SET lifetime=?,max_attempts=?,backoff=?,claim_timeout=? "
                             "WHERE queue_id=?", (self._lifetime(), self._policy.max_attempts, self._policy.backoff,
                                                  self._policy.claim_timeout, queue.address_id))
            self._db.execute("UPDATE mpmc_delivery SET state='queued',claim_id=NULL,owner_epoch=NULL,"
                             "claim_deadline=NULL,available_at=NULL WHERE queue_id=? AND state='claimed'",
                             (queue.address_id,))
            self._db.execute("UPDATE mpmc_delivery SET available_at=NULL WHERE queue_id=? AND state='queued'",
                             (queue.address_id,))
            logger.debug("owner retaken — queue=%s epoch=%s", queue.address_id, epoch)
            return epoch

    def validate_owner(self, tx: BrokerTransaction, queue: BrokerAddress, epoch: int) -> None:
        with self.operation(tx):
            self._owner(queue, epoch)

    def claim_next(self, tx: BrokerTransaction, queue: BrokerAddress, owner_epoch: int) -> ClaimResult:
        """Claim the queue's head; a ``dead_letter`` is passed over.

        A head whose attempts are exhausted becomes ``dead_letter`` (``attempts_exhausted``) and the next
        delivery is looked at; every such transition is in :attr:`ClaimResult.dead_lettered`. A head in
        backoff or under another live claim blocks the queue (``head_blocked``).
        """
        with self.operation(tx):
            self._owner(queue, owner_epoch)
            transitions: list[DeadLetterTransition] = []
            while True:
                row = self._db.execute("SELECT delivery_id,state,attempts,owner_epoch,claim_deadline,available_at "
                                       "FROM mpmc_delivery WHERE queue_id=? "
                                       "AND state NOT IN ('acknowledged','skipped','dead_letter') "
                                       "ORDER BY queue_seq LIMIT 1", (queue.address_id,)).fetchone()
                if row is None:
                    return ClaimResult("empty", dead_lettered=tuple(transitions))
                delivery, state, attempts, epoch, deadline, available = row
                now = self._now()
                if available is not None and available > now:
                    return ClaimResult("head_blocked", dead_lettered=tuple(transitions))
                if state == "claimed" and (epoch != owner_epoch or deadline > now):
                    return ClaimResult("head_blocked", dead_lettered=tuple(transitions))
                if attempts < self._policy.max_attempts:
                    break
                transitions.append(self._dead_letter(queue, delivery, int(attempts), "attempts_exhausted"))
            claim = ClaimToken(delivery, uuid.uuid4().hex, owner_epoch, queue)
            self._db.execute("UPDATE mpmc_delivery SET state='claimed',attempts=attempts+1,claim_id=?,"
                             "owner_epoch=?,claim_deadline=?,available_at=NULL WHERE delivery_id=?",
                             (claim.claim_id, owner_epoch, now + self._policy.claim_timeout, delivery))
            envelope = self._envelope(queue, delivery)
            logger.debug("claim staged — delivery=%s claim=%s epoch=%s", delivery, claim.claim_id, owner_epoch)
            return ClaimResult("claimed", claim, envelope, tuple(transitions))

    def head_envelope(self, tx: BrokerTransaction, queue: BrokerAddress, owner_epoch: int) -> MessageEnvelope | None:
        """The envelope :meth:`claim_next` would claim now, read without changing anything; ``None`` when it would
        claim nothing (an empty queue or a blocked head).

        A head whose attempts are exhausted is passed over as :meth:`claim_next` would dead-letter it, so the answer
        is the delivery that call claims — for a consumer that decides whether to take the head before claiming it.
        """
        with self.operation(tx):
            self._owner(queue, owner_epoch)
            rows = self._db.execute("SELECT delivery_id,state,attempts,owner_epoch,claim_deadline,available_at "
                                    "FROM mpmc_delivery WHERE queue_id=? "
                                    "AND state NOT IN ('acknowledged','skipped','dead_letter') "
                                    "ORDER BY queue_seq", (queue.address_id,))
            now = self._now()
            for delivery, state, attempts, epoch, deadline, available in rows:
                if available is not None and available > now:
                    return None
                if state == "claimed" and (epoch != owner_epoch or deadline > now):
                    return None
                if attempts < self._policy.max_attempts:
                    return self._envelope(queue, delivery)
            return None

    def claim_matching(self, tx: BrokerTransaction, queue: BrokerAddress, owner_epoch: int,
                       match: Callable[[str, Any], bool]) -> ClaimResult:
        """Claim the first ``queued`` delivery, in queue order, whose kind and payload *match* answers true for —
        leaving every delivery before it where it is. For a consumer that takes one kind of input out of order while
        the head waits for its own turn; :meth:`claim_next` stays the FIFO claim. ``empty`` when none matches; one
        still in backoff is passed over, and nothing is dead-lettered here.
        """
        with self.operation(tx):
            self._owner(queue, owner_epoch)
            now = self._now()
            rows = self._db.execute("SELECT delivery_id,available_at FROM mpmc_delivery WHERE queue_id=? "
                                    "AND state='queued' ORDER BY queue_seq", (queue.address_id,)).fetchall()
            for delivery, available in rows:
                if available is not None and available > now:
                    continue
                envelope = self._envelope(queue, delivery)
                if match(envelope.kind, envelope.payload):
                    return self.claim_delivery(tx, queue, owner_epoch, delivery)
            return ClaimResult("empty")

    def claim_delivery(self, tx: BrokerTransaction, queue: BrokerAddress, owner_epoch: int,
                       delivery_id: str) -> ClaimResult:
        """Claim one named ``queued`` delivery out of FIFO order.

        For a consumer that will not run its queue again — a stopped session whose queue is returned as error
        results — so a delivery that has to wait stays while the ones behind it are settled. A delivery that is
        not ``queued`` or is still in backoff answers ``head_blocked`` and nothing changes; the attempts limit is
        not applied, since nothing is delivered to a consumer.
        """
        with self.operation(tx):
            self._owner(queue, owner_epoch)
            row = self._db.execute("SELECT state,available_at FROM mpmc_delivery WHERE delivery_id=? AND queue_id=?",
                                   (delivery_id, queue.address_id)).fetchone()
            if row is None:
                raise BrokerRefusal("delivery_absent")
            now = self._now()
            if row[0] != "queued" or (row[1] is not None and row[1] > now):
                return ClaimResult("head_blocked")
            claim = ClaimToken(delivery_id, uuid.uuid4().hex, owner_epoch, queue)
            self._db.execute("UPDATE mpmc_delivery SET state='claimed',attempts=attempts+1,claim_id=?,"
                             "owner_epoch=?,claim_deadline=?,available_at=NULL WHERE delivery_id=?",
                             (claim.claim_id, owner_epoch, now + self._policy.claim_timeout, delivery_id))
            envelope = self._envelope(queue, delivery_id)
            logger.debug("named claim staged — delivery=%s claim=%s epoch=%s", delivery_id, claim.claim_id, owner_epoch)
            return ClaimResult("claimed", claim, envelope)

    def return_acknowledged(self, tx: BrokerTransaction, queue: BrokerAddress, owner_epoch: int,
                            delivery_id: str, *, content: str) -> None:
        """Put an acknowledged delivery back at its own place in its queue.

        For a handoff the composition layer proved never reached its consumer: the delivery is ``queued``
        again with its queue position (``queue_seq``) unchanged — so it is the queue's head again — and the
        attempt its claim counted stays counted. Its acknowledgement may have reclaimed the body; the caller's
        kept copy *content* restores it only when it matches the request digest, otherwise
        ``content_mismatch`` and nothing changes. A delivery that is not ``acknowledged`` on *queue* is
        ``delivery_not_acknowledged``.
        """
        with self.operation(tx):
            self._owner(queue, owner_epoch)
            row = self._db.execute("SELECT d.state,m.message_id,m.payload_state,m.request_digest FROM mpmc_delivery d "
                                   "JOIN mpmc_message m USING(message_id) WHERE d.delivery_id=? AND d.queue_id=?",
                                   (delivery_id, queue.address_id)).fetchone()
            if row is None or row[0] != "acknowledged":
                raise BrokerRefusal("delivery_not_acknowledged")
            if row[2] != "retained":
                if hashlib.sha256(content.encode("utf-8")).hexdigest() != row[3]:
                    logger.error("returned delivery's kept content does not match its digest — delivery=%s message=%s",
                                 delivery_id, row[1])
                    raise BrokerRefusal("content_mismatch")
                self._db.execute("UPDATE mpmc_message SET payload=?,payload_state='retained' WHERE message_id=?",
                                 (content, row[1]))
            self._db.execute("UPDATE mpmc_delivery SET state='queued',claim_id=NULL,owner_epoch=NULL,"
                             "claim_deadline=NULL,available_at=NULL WHERE delivery_id=?", (delivery_id,))
            logger.warning("acknowledged delivery returned to its queue — delivery=%s queue=%s body_restored=%s",
                           delivery_id, queue.address_id, row[2] != "retained")

    def _dead_letter(self, queue: BrokerAddress, delivery: str, attempts: int, reason: str) -> DeadLetterTransition:
        """Stage one ``dead_letter`` transition and answer its record."""
        self._db.execute("UPDATE mpmc_delivery SET state='dead_letter',failure_reason=?,claim_id=NULL,"
                         "claim_deadline=NULL WHERE delivery_id=?", (reason, delivery))
        message = self._db.execute("SELECT m.message_id,m.kind FROM mpmc_message m JOIN mpmc_delivery d "
                                   "USING(message_id) WHERE d.delivery_id=?", (delivery,)).fetchone()
        transition = DeadLetterTransition(delivery, str(message[0]), queue, str(message[1]), attempts, reason)
        logger.warning("dead letter staged — delivery=%s message=%s queue=%s kind=%s attempts=%s reason=%s; the "
                       "queue is not blocked and the record goes to the caller", delivery, transition.message_id,
                       queue.address_id, transition.message_kind, attempts, reason)
        return transition

    def _envelope(self, queue: BrokerAddress, delivery: str) -> MessageEnvelope:
        message = self._db.execute("SELECT m.message_id,m.sender_id,m.request_id,m.kind,m.payload,m.request_digest "
                                  "FROM mpmc_message m JOIN mpmc_delivery d USING(message_id) "
                                  "WHERE d.delivery_id=?", (delivery,)).fetchone()
        if message[4] is None:
            # A settled delivery never returns to the queue, so this breaks the retention invariant.
            logger.error("claimed delivery has no retained body — delivery=%s message=%s; refused",
                         delivery, message[0])
            raise BrokerRefusal("payload_reclaimed")
        content = json.loads(message[4])
        return MessageEnvelope(message[0], BrokerAddress(queue.broker_id, message[1]), message[2],
                               message[3], content["payload"], content["correlation_id"], content["causation"],
                               message[5])

    def _claim(self, claim: ClaimToken) -> int:
        self._owner(claim.queue, claim.owner_epoch)
        row = self._db.execute("SELECT attempts FROM mpmc_delivery WHERE delivery_id=? AND queue_id=? "
                               "AND state='claimed' AND claim_id=? AND owner_epoch=? AND claim_deadline>?",
                               (claim.delivery_id, claim.queue.address_id, claim.claim_id,
                                claim.owner_epoch, self._now())).fetchone()
        if row is None:
            raise BrokerRefusal("stale_claim")
        return int(row[0])

    def _change_claim(self, claim: ClaimToken, assignments: str, parameters: tuple[Any, ...]) -> None:
        changed = self._db.execute(
            "UPDATE mpmc_delivery SET " + assignments + " WHERE delivery_id=? AND queue_id=? "
            "AND claim_id=? AND owner_epoch=? AND state='claimed' AND claim_deadline>?",
            (*parameters, claim.delivery_id, claim.queue.address_id, claim.claim_id,
             claim.owner_epoch, self._now()))
        if not changed.rowcount:
            raise BrokerRefusal("stale_claim")

    def acknowledge(self, tx: BrokerTransaction, claim: ClaimToken) -> None:
        with self.operation(tx):
            self._claim(claim)
            self._change_claim(claim, "state='acknowledged'", ())
            logger.debug("ack staged — delivery=%s claim=%s", claim.delivery_id, claim.claim_id)
            # The last settlement reclaims the body in this same transaction.
            reclaim_if_settled(self._db, claim.delivery_id)

    def renew_claim(self, tx: BrokerTransaction, claim: ClaimToken) -> None:
        with self.operation(tx):
            self._claim(claim)
            self._change_claim(claim, "claim_deadline=?", (self._now() + self._policy.claim_timeout,))
            logger.debug("claim renewal staged — delivery=%s claim=%s", claim.delivery_id, claim.claim_id)

    def nack(self, tx: BrokerTransaction, claim: ClaimToken, *, retryable: bool,
             no_effect_confirmed: bool, reason: str) -> DeadLetterTransition | None:
        """Release a claim before handoff; the record of the ``dead_letter`` transition when it failed for good."""
        with self.operation(tx):
            nonempty(reason)
            if type(retryable) is not bool:
                raise BrokerRefusal("invalid_request")
            attempts = self._claim(claim)
            if no_effect_confirmed is not True:
                raise BrokerRefusal("effect_not_excluded")
            retry = retryable and attempts < self._policy.max_attempts
            if not retry:  # _claim above fenced the token in this transaction
                return self._dead_letter(claim.queue, claim.delivery_id, attempts, reason)
            wait = next_wait(self._retry_backoff, max(attempts, 1), 0.0)
            if wait is None:  # unreachable without a deadline; never turn it into an immediate retry
                raise BrokerRefusal("invalid_retry_policy")
            self._change_claim(claim, "state=?,available_at=?,failure_reason=?,claim_id=NULL,claim_deadline=NULL",
                               ("queued", self._now() + wait, reason))
            logger.debug("nack staged — delivery=%s retry=%s attempts=%s", claim.delivery_id, retry, attempts)
            return None

    def retry_dead_letter(self, tx: BrokerTransaction, queue: BrokerAddress, owner_epoch: int,
                          delivery_id: str, *, reason: str) -> None:
        self._resolve_dead_letter(tx, queue, owner_epoch, delivery_id, resolved_state="queued", reason=reason)

    def skip_dead_letter(self, tx: BrokerTransaction, queue: BrokerAddress, owner_epoch: int,
                         delivery_id: str, *, reason: str) -> None:
        self._resolve_dead_letter(tx, queue, owner_epoch, delivery_id, resolved_state="skipped", reason=reason)

    def acknowledge_dead_letter(self, tx: BrokerTransaction, queue: BrokerAddress, owner_epoch: int,
                                delivery_id: str, *, reason: str) -> None:
        """Settle a dead letter as ``acknowledged``: its consumer found the effect already made.

        Like a skip it is a settlement, so the body is reclaimed in this transaction when it was the last one; unlike a
        skip the delivery's record says the message was consumed. A delivery that is not ``dead_letter`` on *queue*
        is ``not_dead_letter``.
        """
        self._resolve_dead_letter(tx, queue, owner_epoch, delivery_id, resolved_state="acknowledged", reason=reason)

    def _resolve_dead_letter(self, tx: BrokerTransaction, queue: BrokerAddress, owner_epoch: int,
                             delivery_id: str, *, resolved_state: str, reason: str) -> None:
        with self.operation(tx):
            nonempty(reason)
            self._owner(queue, owner_epoch)
            row = self._db.execute("UPDATE mpmc_delivery SET state=?,attempts=0,available_at=NULL,"
                                   "claim_id=NULL,owner_epoch=NULL,claim_deadline=NULL,failure_reason=? "
                                   "WHERE queue_id=? AND delivery_id=? AND state='dead_letter'",
                                   (resolved_state, reason, queue.address_id, delivery_id))
            if not row.rowcount:
                raise BrokerRefusal("not_dead_letter")
            logger.debug("dead letter resolution staged — delivery=%s state=%s", delivery_id, resolved_state)
            if resolved_state != "queued":
                reclaim_if_settled(self._db, delivery_id)  # a skip or an acknowledgement is a settlement
