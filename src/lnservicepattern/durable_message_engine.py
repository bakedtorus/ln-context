"""The durable message pattern over lnmpmc, for one service.

Receive: the ingress hands over the verified sender, the door, the request id with its ``first_sent_at`` and the
payload. The intake thread publishes it to the service's queue from the sender's broker address
(``sender/<service>/<credential_ref>``): the same key with the same body folds into the message already accepted, the
same key with another body is ``request_conflict``, a key past its retention is ``request_expired``.
A failure before the publication is committed answers ``not_accepted`` or the broker's storage code, and the sender may
send again.

Process: the processing thread claims the queue's head, calls the door's handler and records the reply it returns
against the message (:mod:`lnservicepattern.durable_reply_ledger`) in one transaction, then acknowledges the claim in
the next. The handler records the message key with its effect and folds a key it has seen, so a crash
between the effect and the reply record, or between the reply record and the acknowledgement, redelivers the message
after the restart and the reply stands again, once. A handler exception is a nack (the handler's own transaction did
not commit, so no effect was made); past ``max_attempts`` the message is a dead letter. A message also passes its
attempt limit when a host died holding its claim, and then its effect may well have been made. So before settling a
dead letter, whichever road led there, the engine asks the door's recorded reply lookup with the message key.
A recorded reply is the message's reply, and the dead letter is settled as acknowledged; no effect is made
again. No record means the key made no effect: the reply is «processing failed» with the reason
and the dead letter is settled by skip, so a sender who wants another try may send a new request with a
new key. Either way the reply and the settlement are one transaction: the body is reclaimed there, the service's
capacity budget comes back at once, and the identity and the reply go together in the identity retirement after the
retention. A lookup that raises settles nothing: the delivery stays a dead letter without a reply and an error line
says so, because the engine does not answer without knowing whether the effect was made; the daemon's status and the
maintenance session deal with it. A lookup the engine cannot call is the same case: when the
current definition has no durable door of the message's name (``door_absent`` — a host started with a definition that
dropped the door) or that door has no lookup (``lookup_absent``), «no record» would not prove that no effect was made,
so the dead letter is left unsettled and unanswered with an error line naming the reason. This pattern has no
dead-letter retry exit.

Unresolved dead letters. Each dead letter left unsettled has its reason (``lookup_failed`` with the cause,
``door_absent``, ``lookup_absent``) staged in the transaction that made it
(:mod:`lnservicepattern.unresolved_dead_letter_ledger`). :meth:`DurableMessageEngine.read_unresolved_dead_letters`
lists them without bodies and :meth:`~DurableMessageEngine.count_unresolved_dead_letters` counts them. Two doors resolve
one by its message key: :meth:`~DurableMessageEngine.retry_dead_letter_lookup` calls the current definition's lookup
again and takes the branches above (a recorded reply settles by acknowledgement, no record answers «processing
failed» and settles by skip, a lookup that fails again leaves it as it was, with the new cause); and
:meth:`~DurableMessageEngine.settle_dead_letter_as_failed` takes a person's reason that the effect was not made and
writes the «processing failed» reply carrying that reason and the skip settlement in one transaction. Settling a
message whose effect was made that way lets the sender's retry with a new key make the effect twice, so that door is
a person's alone: nothing in the engine, the patterns or the daemon calls it on its own (a static test holds this).

Answer: the connection waits up to ``reply_wait_seconds`` for the reply and otherwise answers ``processing``; the
sender asks again with the same key and gets the recorded reply. Replies are retired with their message identities
every ``identity_retirement_interval_seconds``.

Threads. lnmpmc binds a broker to the thread that opened it, so the pattern runs two: the intake thread (publication,
reply reads, identity retirement) and the processing thread (claims, handlers, reply records, acknowledgements), each
with its own connection to the ledger. A slow handler holds back no publication. The engine is started only by the
process holding its host's singleton lock: that lock is what fences a previous owner of the queue, and the host says
so by passing ``previous_owner_fenced=True``.

What this does not cover: the content of an effect (the handler's), and a sender process that dies and loses the key
it held in memory — its caller does not know the outcome and confirms by reading the service's state.
"""

from __future__ import annotations

import logging
import queue
import sqlite3
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from lnmpmc import (
    BackoffBounds,
    Broker,
    BrokerAddress,
    BrokerRefusal,
    DeadLetterTransition,
    DeliveryQueue,
    PublishLimits,
    PublishRequest,
    RetryPolicy,
    retire_message_identities,
)
from lnservicepattern.credential_table import VerifiedSender
from lnservicepattern.door_answer import DoorAnswer, durable_answer, refusal
from lnservicepattern.durable_reply_ledger import (
    OUTCOME_FAILED,
    OUTCOME_REPLIED,
    create_reply_table_in,
    read_reply,
    record_reply_in,
    retire_orphan_replies_in,
)
from lnservicepattern.reply_sealing import ReplySealing
from lnservicepattern.service_definition import (
    DurableMessage,
    DurableMessageHandler,
    DurableReply,
    RecordedReplyLookup,
    ServiceDefinition,
)
from lnservicepattern.service_settings import DoorSettings, DurableMessageSettings
from lnservicepattern.unresolved_dead_letter_ledger import (
    REASON_DOOR_ABSENT,
    REASON_LOOKUP_ABSENT,
    REASON_LOOKUP_FAILED,
    UnresolvedDeadLetter,
    count_unresolved,
    create_unresolved_table_in,
    forget_unresolved_in,
    read_unresolved,
    read_unresolved_of_key,
    record_unresolved_in,
)
from lnservicepattern.service_wire import (
    DURABLE_FAILED,
    DURABLE_PROCESSING,
    DURABLE_REPLIED,
    REASON_BAD_REQUEST,
    REASON_NOT_ACCEPTED,
    REASON_PROCESSING_FAILED,
)

logger = logging.getLogger(__name__)

# Lock contention on the ledger between the two threads (and the host's other writers) is retried within these bounds.
_CONTENTION_BACKOFF = BackoffBounds(0.005, 0.25, 10.0)
_SQLITE_BUSY_TIMEOUT_SECONDS = 5.0
# How often an idle processing thread looks at its queue; a publication wakes it at once.
_IDLE_POLL_SECONDS = 0.05
# How often a waiting connection re-reads its reply when no reply was signalled.
_REPLY_POLL_SECONDS = 0.05
_THREAD_JOIN_SECONDS = 10.0


# Why a dead letter's recorded reply lookup could not be called; carried on the error line and kept
# as the unresolved dead letter's reason.
_LOOKUP_DOOR_ABSENT = REASON_DOOR_ABSENT
_LOOKUP_ABSENT = REASON_LOOKUP_ABSENT

# What one dead letter's settlement came to.
RESOLUTION_ANSWERED_FROM_RECORD = "answered_from_record"
RESOLUTION_ANSWERED_FAILED = "answered_failed"
RESOLUTION_STILL_UNRESOLVED = "still_unresolved"
RESOLUTION_SETTLED_AS_FAILED = "settled_as_failed"


class UnresolvedDeadLetterAbsent(LookupError):
    """No unresolved dead letter of this message key in this service's queue."""

    def __init__(self, service_name: str, message_key: str) -> None:
        super().__init__(f"service {service_name!r} has no unresolved dead letter of key {message_key!r}")
        self.message_key = message_key


@dataclass(frozen=True)
class DeadLetterResolution:
    """What one resolution door did to one dead letter: ``outcome`` is one of the ``RESOLUTION_*`` values."""

    message_key: str
    outcome: str
    detail: str = ""


class _RecordedReplyLookupAbsent(Exception):
    """The engine has no lookup to call for a dead letter's door; ``reason_tag`` says which part is missing."""

    def __init__(self, reason_tag: str, door: str) -> None:
        super().__init__(f"{reason_tag}: door {door!r}")
        self.reason_tag = reason_tag


class DurableSubmissionRefused(Exception):
    """The request was not accepted as a new or known message; ``code`` is the reason tag."""

    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code
        self.detail = detail


@dataclass(frozen=True)
class DurableSubmission:
    """``state`` is replied, failed or processing; ``reply`` is the recorded body for the first two."""

    state: str
    request_id: str
    reply: Any = None


class _Job:
    """One call run on the intake thread; a pending job can be withdrawn, a running one is waited for."""

    def __init__(self, call: Callable[[], Any]) -> None:
        self._call = call
        self._lock = threading.Lock()
        self._state = "pending"
        self._done = threading.Event()
        self._result: Any = None
        self._failure: BaseException | None = None

    def run(self) -> None:
        with self._lock:
            if self._state != "pending":
                return
            self._state = "running"
        try:
            self._result = self._call()
        except BaseException as failure:  # noqa: BLE001 — handed to the waiting thread, which raises it.
            self._failure = failure
        finally:
            self._done.set()

    def withdraw_if_pending(self) -> bool:
        with self._lock:
            if self._state != "pending":
                return False
            self._state = "withdrawn"
            return True

    def wait(self, timeout: float | None) -> bool:
        return self._done.wait(timeout)

    def outcome(self) -> Any:
        if self._failure is not None:
            raise self._failure
        return self._result


class DurableMessageEngine:
    """One service's durable message pattern: an intake thread and a processing thread over one lnmpmc ledger."""

    def __init__(self, service_name: str, settings: DurableMessageSettings,
                 handlers: Mapping[str, DurableMessageHandler],
                 recorded_reply_lookups: Mapping[str, RecordedReplyLookup], *,
                 clock: Callable[[], float] | None = None, reply_sealing: ReplySealing | None = None) -> None:
        self._service_name = service_name
        # the replies this sealing seals are kept sealed and opened when answered; None keeps all plain.
        self._reply_sealing = reply_sealing
        self._settings = settings
        self._handlers = dict(handlers)
        self._recorded_reply_lookups = dict(recorded_reply_lookups)
        self._clock = clock
        self._queue_id = f"service/{service_name}"
        self._sender_prefix = f"sender/{service_name}/"
        self._limits = PublishLimits(settings.max_messages, settings.max_payload_bytes, settings.max_pending_messages)
        self._policy = RetryPolicy(settings.max_attempts, settings.retry_backoff_seconds, settings.claim_timeout_seconds)
        self._jobs: queue.Queue[_Job | None] = queue.Queue()
        self._stopping = threading.Event()
        self._work_available = threading.Event()
        self._reply_signal = threading.Condition()
        self._intake_thread: threading.Thread | None = None
        self._processing_thread: threading.Thread | None = None
        self._intake_ready = threading.Event()
        self._processing_ready = threading.Event()
        self._startup_failure: BaseException | None = None
        self._previous_owner_fenced = False
        self._owner_epoch = 0
        self._intake: _IntakeState | None = None

    @property
    def service_name(self) -> str:
        return self._service_name

    # ------------------------------------------------------------------ lifetime

    def start(self, *, previous_owner_fenced: bool, startup_timeout_seconds: float = 30.0) -> None:
        """Open both threads; raise the startup failure, or ``TimeoutError``, if either does not stand."""
        if self._intake_thread is not None:
            raise RuntimeError(f"durable engine of {self._service_name!r} already started")
        self._previous_owner_fenced = previous_owner_fenced
        self._intake_thread = threading.Thread(target=self._intake_loop, daemon=True,
                                               name=f"lnservice-intake-{self._service_name}")
        self._intake_thread.start()
        self._await_ready(self._intake_ready, startup_timeout_seconds, "intake")
        self._processing_thread = threading.Thread(target=self._processing_loop, daemon=True,
                                                   name=f"lnservice-processing-{self._service_name}")
        self._processing_thread.start()
        self._await_ready(self._processing_ready, startup_timeout_seconds, "processing")
        logger.info("durable engine started — service=%s ledger=%s queue=%s owner_epoch=%s",
                    self._service_name, self._settings.ledger_path, self._queue_id, self._owner_epoch)

    def _await_ready(self, ready: threading.Event, timeout: float, which: str) -> None:
        deadline = time.monotonic() + timeout
        while not ready.wait(0.02):
            if self._startup_failure is not None:
                break
            if time.monotonic() >= deadline:
                self.stop()
                raise TimeoutError(f"durable engine of {self._service_name!r}: {which} thread did not stand "
                                   f"within {timeout}s")
        if self._startup_failure is not None:
            failure = self._startup_failure
            logger.error("durable engine failed to start — service=%s thread=%s failure=%r",
                         self._service_name, which, failure)
            self.stop()
            raise failure

    def stop(self) -> None:
        """Finish the message in hand, then end both threads and close their connections."""
        self._stopping.set()
        self._work_available.set()
        self._jobs.put(None)
        for thread in (self._processing_thread, self._intake_thread):
            if thread is not None and thread is not threading.current_thread():
                thread.join(_THREAD_JOIN_SECONDS)
                if thread.is_alive():
                    logger.error("durable engine thread did not end within %ss — service=%s thread=%s",
                                 _THREAD_JOIN_SECONDS, self._service_name, thread.name)
        logger.info("durable engine stopped — service=%s", self._service_name)

    def _open(self) -> tuple[sqlite3.Connection, Broker]:
        connection = sqlite3.connect(str(self._settings.ledger_path), timeout=_SQLITE_BUSY_TIMEOUT_SECONDS)
        try:
            broker = Broker(connection, self._limits,
                            identity_retention_seconds=self._settings.message_identity_retention_seconds,
                            clock=self._clock, contention_backoff=_CONTENTION_BACKOFF)
        except BaseException:
            connection.close()
            raise
        return connection, broker

    # ------------------------------------------------------------------ intake thread

    def _intake_loop(self) -> None:
        try:
            connection, broker = self._open()
        except BaseException as failure:  # noqa: BLE001 — reported by start.
            self._startup_failure = failure
            return
        try:
            try:
                broker.register_address(self._queue_id)
                with broker.transaction(f"lnservice-reply-table-{self._service_name}") as tx:
                    create_reply_table_in(tx, connection)
                    create_unresolved_table_in(tx, connection)
            except BaseException as failure:  # noqa: BLE001 — reported by start.
                self._startup_failure = failure
                return
            self._intake = _IntakeState(connection, broker, set())
            self._intake_ready.set()
            interval = self._settings.identity_retirement_interval_seconds
            next_retirement = time.monotonic() + interval
            while True:
                try:
                    job = self._jobs.get(timeout=max(0.0, min(next_retirement - time.monotonic(), 1.0)))
                except queue.Empty:
                    job = None
                    if self._stopping.is_set():
                        break
                if job is None:
                    if self._stopping.is_set():
                        break
                else:
                    job.run()
                if time.monotonic() >= next_retirement and not self._stopping.is_set():
                    try:
                        self._retire_on_intake()
                    except BrokerRefusal as refused:
                        logger.error("durable identity retirement refused — service=%s code=%s",
                                     self._service_name, refused.code)
                    next_retirement = time.monotonic() + interval
        finally:
            self._drain_jobs()
            connection.close()
            logger.debug("durable intake thread ended — service=%s", self._service_name)

    def _drain_jobs(self) -> None:
        while True:
            try:
                job = self._jobs.get_nowait()
            except queue.Empty:
                return
            if job is not None and job.withdraw_if_pending():
                logger.debug("durable intake job withdrawn at stop — service=%s", self._service_name)

    def _run_on_intake(self, call: Callable[[], Any], timeout: float) -> Any:
        """Run *call* on the intake thread; a job not started within *timeout* is withdrawn (``not_accepted``)."""
        if self._stopping.is_set() or not self._intake_ready.is_set():
            raise DurableSubmissionRefused(REASON_NOT_ACCEPTED, "the durable engine is not running")
        job = _Job(call)
        self._jobs.put(job)
        if not job.wait(timeout) and job.withdraw_if_pending():
            raise DurableSubmissionRefused(REASON_NOT_ACCEPTED, "the intake did not take the request in time")
        job.wait(None)
        return job.outcome()

    def _intake_state(self) -> _IntakeState:
        if self._intake is None:
            raise DurableSubmissionRefused(REASON_NOT_ACCEPTED, "the durable intake has not opened")
        return self._intake

    def _sender_address(self, state: _IntakeState, credential_ref: str) -> BrokerAddress:
        address_id = self._sender_prefix + credential_ref
        if address_id not in state.registered:
            state.broker.register_address(address_id)
            state.registered.add(address_id)
            logger.debug("durable sender address registered — service=%s sender=%s", self._service_name, address_id)
        return BrokerAddress(state.broker.broker_id, address_id)

    def _publish_on_intake(self, sender: VerifiedSender, door: str, request_id: str, first_sent_at: float,
                           payload: Any) -> tuple[str, bool]:
        state = self._intake_state()
        address = self._sender_address(state, sender.credential_ref)
        recipient = BrokerAddress(state.broker.broker_id, self._queue_id)
        receipt = state.broker.publish(address, PublishRequest(request_id, (recipient,), door, payload,
                                                               first_sent_at=first_sent_at))
        return receipt.message_id, receipt.replayed

    def _read_reply_on_intake(self, message_id: str) -> tuple[str, Any] | None:
        return read_reply(self._intake_state().connection, message_id, sealing=self._reply_sealing)

    def _retire_on_intake(self) -> dict[str, int]:
        state = self._intake_state()
        with state.broker.transaction(f"lnservice-retire-{self._service_name}") as tx:
            counts = retire_message_identities(state.broker, tx, state.connection, ())
            counts["replies"] = retire_orphan_replies_in(tx, state.connection)
        logger.info("durable identities retired — service=%s counts=%s", self._service_name, counts)
        return counts

    # ------------------------------------------------------------------ the ingress's calls

    def submit(self, sender: VerifiedSender, door: str, request_id: str, first_sent_at: float,
               payload: Any) -> DurableSubmission:
        """Accept one durable request and wait for its reply up to ``reply_wait_seconds``.

        Raises :class:`DurableSubmissionRefused` with the broker's code (``request_conflict``, ``request_expired``,
        ``invalid_request``, a storage or capacity code) or ``not_accepted``.
        """
        wait = self._settings.reply_wait_seconds
        deadline = time.monotonic() + wait
        try:
            message_id, replayed = self._run_on_intake(
                lambda: self._publish_on_intake(sender, door, request_id, first_sent_at, payload), wait)
        except BrokerRefusal as refused:
            logger.warning("durable request refused — service=%s door=%s sender=%s request=%s code=%s",
                           self._service_name, door, sender.credential_ref, request_id, refused.code)
            raise DurableSubmissionRefused(refused.code) from refused
        logger.debug("durable request accepted — service=%s door=%s sender=%s request=%s message=%s replayed=%s",
                     self._service_name, door, sender.credential_ref, request_id, message_id, replayed)
        self._work_available.set()
        while True:
            remaining = deadline - time.monotonic()
            try:
                recorded = self._run_on_intake(lambda: self._read_reply_on_intake(message_id), max(remaining, 0.5))
            except DurableSubmissionRefused:
                recorded = None
            if recorded is not None:
                outcome, body = recorded
                state = DURABLE_REPLIED if outcome == OUTCOME_REPLIED else DURABLE_FAILED
                return DurableSubmission(state, request_id, body)
            remaining = deadline - time.monotonic()
            if remaining <= 0 or self._stopping.is_set():
                logger.debug("durable reply not yet recorded — service=%s request=%s message=%s; answering processing",
                             self._service_name, request_id, message_id)
                return DurableSubmission(DURABLE_PROCESSING, request_id)
            with self._reply_signal:
                self._reply_signal.wait(min(remaining, _REPLY_POLL_SECONDS))

    def retire_identities_now(self) -> dict[str, int]:
        """Retire expired message identities and their replies now; answers the counts."""
        result: dict[str, int] = self._run_on_intake(self._retire_on_intake, _THREAD_JOIN_SECONDS)
        return result

    # ------------------------------------------------------------------ unresolved dead letters

    def read_unresolved_dead_letters(self) -> tuple[UnresolvedDeadLetter, ...]:
        """Every dead letter of this service left unresolved, with its reason; never a body."""
        found: tuple[UnresolvedDeadLetter, ...] = self._run_on_intake(
            lambda: read_unresolved(self._intake_state().connection, self._queue_id), _THREAD_JOIN_SECONDS)
        return found

    def count_unresolved_dead_letters(self) -> int:
        count: int = self._run_on_intake(
            lambda: count_unresolved(self._intake_state().connection, self._queue_id), _THREAD_JOIN_SECONDS)
        return count

    def retry_dead_letter_lookup(self, message_key: str) -> DeadLetterResolution:
        """Call the current definition's recorded reply lookup for *message_key*'s dead letter again.

        Raises :class:`UnresolvedDeadLetterAbsent` when the key has no unresolved dead letter here.
        """
        resolution: DeadLetterResolution = self._run_on_intake(
            lambda: self._resolve_on_intake(message_key, None), _THREAD_JOIN_SECONDS)
        logger.info("dead letter lookup retried — service=%s key=%s outcome=%s why=retry_lookup", self._service_name,
                    message_key, resolution.outcome)
        self._signal_replies()
        return resolution

    def settle_dead_letter_as_failed(self, message_key: str, reason: str) -> DeadLetterResolution:
        """A person found *message_key*'s effect not made: its «processing failed» reply carrying *reason* and its skip
        settlement in one transaction. Only a person's command calls this.
        """
        if not isinstance(reason, str) or not reason.strip():
            raise ValueError("settling a dead letter as failed needs a person's reason")
        resolution: DeadLetterResolution = self._run_on_intake(
            lambda: self._resolve_on_intake(message_key, reason), _THREAD_JOIN_SECONDS)
        self._signal_replies()
        return resolution

    def _resolve_on_intake(self, message_key: str, human_reason: str | None) -> DeadLetterResolution:
        state = self._intake_state()
        found = read_unresolved_of_key(state.connection, self._queue_id, message_key)
        if found is None:
            logger.warning("dead letter resolution refused — service=%s key=%s why=not_unresolved", self._service_name,
                           message_key)
            raise UnresolvedDeadLetterAbsent(self._service_name, message_key)
        delivery = DeliveryQueue(state.connection, state.broker, self._policy)
        address = BrokerAddress(state.broker.broker_id, self._queue_id)
        with state.broker.transaction(f"lnservice-dead-letter-{self._service_name}") as tx:
            if human_reason is None:
                transition = DeadLetterTransition(found.delivery_id, found.message_id, address, found.door,
                                                  found.attempts, "unresolved_dead_letter_retry")
                return self._settle_dead_letter(tx, state.connection, delivery, transition)
            record_reply_in(tx, state.connection, found.message_id, OUTCOME_FAILED, {
                "reason_tag": REASON_PROCESSING_FAILED, "failure_reason": f"settled by a person: {human_reason}",
                "attempts": found.attempts, "settled_by": "person"}, sealing=self._reply_sealing)
            delivery.skip_dead_letter(tx, address, self._owner_epoch, found.delivery_id,
                                      reason=f"{REASON_PROCESSING_FAILED}: settled by a person: {human_reason}")
            forget_unresolved_in(tx, state.connection, found.message_id)
        logger.warning("dead letter settled as processing failed by a person — service=%s door=%s key=%s message=%s "
                       "reason=%s why=settled_as_failed", self._service_name, found.door, message_key,
                       found.message_id, human_reason)
        return DeadLetterResolution(message_key, RESOLUTION_SETTLED_AS_FAILED, human_reason)

    # ------------------------------------------------------------------ processing thread

    def _processing_loop(self) -> None:
        try:
            connection, broker = self._open()
        except BaseException as failure:  # noqa: BLE001 — reported by start.
            self._startup_failure = failure
            return
        try:
            try:
                delivery = DeliveryQueue(connection, broker, self._policy)
                address = BrokerAddress(broker.broker_id, self._queue_id)
                with broker.transaction(f"lnservice-owner-{self._service_name}") as tx:
                    row = connection.execute("SELECT epoch FROM mpmc_owner WHERE queue_id=?",
                                             (self._queue_id,)).fetchone()
                    expected = int(row[0]) if row else 0
                    self._owner_epoch = delivery.activate_owner(
                        tx, address, expected, previous_owner_fenced=self._previous_owner_fenced)
            except BaseException as failure:  # noqa: BLE001 — reported by start.
                self._startup_failure = failure
                return
            self._processing_ready.set()
            while not self._stopping.is_set():
                try:
                    handled = self._process_one(connection, broker, delivery, address)
                except BrokerRefusal as refused:
                    logger.error("durable processing step refused — service=%s code=%s; retrying after the poll",
                                 self._service_name, refused.code)
                    handled = False
                if not handled:
                    self._work_available.wait(_IDLE_POLL_SECONDS)
                    self._work_available.clear()
        finally:
            connection.close()
            logger.debug("durable processing thread ended — service=%s", self._service_name)

    def _signal_replies(self) -> None:
        with self._reply_signal:
            self._reply_signal.notify_all()

    def _settle_dead_letters(self, tx: Any, connection: sqlite3.Connection, delivery: DeliveryQueue,
                             transitions: tuple[DeadLetterTransition, ...]) -> None:
        """In *tx*: answer and settle each dead letter by what its door's recorded reply lookup says.

        A recorded reply becomes the message's reply and the dead letter is acknowledged; no record becomes the
        «processing failed» reply and the dead letter is skipped. Reply and settlement are staged in the
        caller's one transaction, so a reply never stands for an unsettled dead letter and a settled dead letter never
        lacks its reply. A lookup that raises, or one the current definition does not have, leaves its
        dead letter unsettled and unanswered, with an error line and its reason kept.
        """
        for transition in transitions:
            self._settle_dead_letter(tx, connection, delivery, transition)

    def _settle_dead_letter(self, tx: Any, connection: sqlite3.Connection, delivery: DeliveryQueue,
                            transition: DeadLetterTransition) -> DeadLetterResolution:
        key = "?"
        try:
            key = self._message_key_of(connection, transition.message_id)
            recorded = self._look_up_recorded_reply(transition.message_kind, key)
        except _RecordedReplyLookupAbsent as absent:
            logger.error("durable recorded reply lookup absent — service=%s door=%s key=%s message=%s "
                         "attempts=%s reason=%s; whether the effect was made is unknown, left as a dead letter "
                         "without a reply for the daemon status and the maintenance session",
                         self._service_name, transition.message_kind, key, transition.message_id,
                         transition.attempts, absent.reason_tag)
            self._keep_unresolved(tx, connection, transition, absent.reason_tag, str(absent))
            return DeadLetterResolution(key, RESOLUTION_STILL_UNRESOLVED, absent.reason_tag)
        except Exception as fault:  # noqa: BLE001 — not knowing whether the effect was made answers nothing.
            cause = f"{type(fault).__name__}: {fault}"
            logger.error("durable recorded reply lookup failed — service=%s door=%s key=%s message=%s "
                         "attempts=%s failure=%s: %s; left as a dead letter without a reply for the daemon status "
                         "and the maintenance session", self._service_name, transition.message_kind, key,
                         transition.message_id, transition.attempts, type(fault).__name__, fault, exc_info=True)
            self._keep_unresolved(tx, connection, transition, REASON_LOOKUP_FAILED, cause)
            return DeadLetterResolution(key, RESOLUTION_STILL_UNRESOLVED, f"{REASON_LOOKUP_FAILED}: {cause}")
        if recorded is not None:
            record_reply_in(tx, connection, transition.message_id,
                            OUTCOME_FAILED if recorded.failed else OUTCOME_REPLIED, recorded.body,
                            sealing=self._reply_sealing)
            delivery.acknowledge_dead_letter(tx, transition.queue, self._owner_epoch, transition.delivery_id,
                                             reason=f"recorded_reply: {transition.failure_reason}")
            forget_unresolved_in(tx, connection, transition.message_id)
            logger.warning("durable message past its attempt limit had a recorded reply — service=%s door=%s "
                           "key=%s message=%s attempts=%s reason=%s; answered with the recorded reply and "
                           "settled by acknowledgement", self._service_name, transition.message_kind, key,
                           transition.message_id, transition.attempts, transition.failure_reason)
            return DeadLetterResolution(key, RESOLUTION_ANSWERED_FROM_RECORD)
        record_reply_in(tx, connection, transition.message_id, OUTCOME_FAILED, {
            "reason_tag": REASON_PROCESSING_FAILED, "failure_reason": transition.failure_reason,
            "attempts": transition.attempts}, sealing=self._reply_sealing)
        delivery.skip_dead_letter(tx, transition.queue, self._owner_epoch, transition.delivery_id,
                                  reason=f"{REASON_PROCESSING_FAILED}: {transition.failure_reason}")
        forget_unresolved_in(tx, connection, transition.message_id)
        logger.error("durable message failed for good — service=%s door=%s key=%s message=%s attempts=%s "
                     "reason=%s; no recorded reply, answered as processing failed and settled by skip",
                     self._service_name, transition.message_kind, key, transition.message_id,
                     transition.attempts, transition.failure_reason)
        return DeadLetterResolution(key, RESOLUTION_ANSWERED_FAILED)

    def _keep_unresolved(self, tx: Any, connection: sqlite3.Connection, transition: DeadLetterTransition,
                         reason_tag: str, cause: str) -> None:
        now = self._clock() if self._clock is not None else time.time()
        record_unresolved_in(tx, connection, message_id=transition.message_id, delivery_id=transition.delivery_id,
                             door=transition.message_kind, reason_tag=reason_tag, cause=cause, now=now)

    def _look_up_recorded_reply(self, door: str, key: str) -> DurableReply | None:
        """The reply recorded with *key*'s effect through *door*'s lookup; ``None`` when there is none.

        A door the current definition does not hold as a durable door raises :class:`_RecordedReplyLookupAbsent` with
        ``door_absent``, and a durable door without a lookup raises it with ``lookup_absent``: an earlier host's
        definition may have made the effect, so no lookup is not «no record». A lookup answering anything
        but a :class:`DurableReply` or ``None`` raises ``TypeError``.
        """
        lookup = self._recorded_reply_lookups.get(door)
        if lookup is None:
            reason_tag = _LOOKUP_ABSENT if door in self._handlers else _LOOKUP_DOOR_ABSENT
            logger.debug("no recorded reply lookup to call — service=%s door=%s key=%s reason=%s",
                         self._service_name, door, key, reason_tag)
            raise _RecordedReplyLookupAbsent(reason_tag, door)
        recorded = lookup(key)
        if recorded is not None and not isinstance(recorded, DurableReply):
            raise TypeError(f"the recorded reply lookup of door {door!r} returned {type(recorded).__name__}, "
                            "not DurableReply or None")
        logger.debug("recorded reply looked up — service=%s door=%s key=%s found=%s", self._service_name, door, key,
                     recorded is not None)
        return recorded

    @staticmethod
    def _message_key_of(connection: sqlite3.Connection, message_id: str) -> str:
        """The message key (sender address/request id) of *message_id*: the ``message_key`` its handler saw.

        The dead letter's message row is read in the transaction that made the transition, so it stands; a missing
        row breaks that and raises.
        """
        row = connection.execute("SELECT sender_id,request_id FROM mpmc_message WHERE message_id=?",
                                 (message_id,)).fetchone()
        if row is None:
            raise LookupError(f"dead letter of message {message_id} has no message row")
        return f"{row[0]}/{row[1]}"

    def _first_sent_at_of(self, connection: sqlite3.Connection, message_id: str) -> float | None:
        """The first-send time the broker accepted *message_id* with.

        The header of a claimed message stands with its time (schema version 5 gave every older row one), so a missing
        row or time breaks that: it is said as an error and the handler gets ``None``, never a guessed time.
        """
        row = connection.execute("SELECT first_sent_at FROM mpmc_message WHERE message_id=?",
                                 (message_id,)).fetchone()
        if row is None or row[0] is None:
            logger.error("claimed message has no first_sent_at in its header — service=%s message=%s; the handler "
                         "gets none", self._service_name, message_id)
            return None
        return float(row[0])

    def _process_one(self, connection: sqlite3.Connection, broker: Broker, delivery: DeliveryQueue,
                     address: BrokerAddress) -> bool:
        """Claim and settle one message; ``False`` when there was nothing to claim."""
        with broker.transaction(f"lnservice-claim-{self._service_name}") as tx:
            claim = delivery.claim_next(tx, address, self._owner_epoch)
            self._settle_dead_letters(tx, connection, delivery, claim.dead_lettered)
        if claim.dead_lettered:
            self._signal_replies()
        if claim.status != "claimed" or claim.token is None or claim.envelope is None:
            return False
        token, envelope = claim.token, claim.envelope
        sender_ref = envelope.sender.address_id[len(self._sender_prefix):]
        message = DurableMessage(f"{envelope.sender.address_id}/{envelope.request_id}", envelope.message_id,
                                 envelope.kind, sender_ref, envelope.request_id, envelope.payload,
                                 self._first_sent_at_of(connection, envelope.message_id))
        logger.debug("durable message claimed — service=%s message=%s door=%s key=%s",
                     self._service_name, message.message_id, message.door, message.message_key)
        handler = self._handlers.get(envelope.kind)
        try:
            if handler is None:
                raise LookupError(f"no handler for door {envelope.kind!r}")
            reply = handler(message)
            if not isinstance(reply, DurableReply):
                raise TypeError(f"the handler of door {envelope.kind!r} returned {type(reply).__name__}, "
                                "not DurableReply")
        except Exception as fault:  # noqa: BLE001 — a handler fault is a nack, never a crash of the engine.
            reason = f"{type(fault).__name__}: {fault}"
            logger.error("durable handler failed — service=%s message=%s door=%s reason=%s: %s",
                         self._service_name, message.message_id, message.door, type(fault).__name__, fault,
                         exc_info=True)
            with broker.transaction(f"lnservice-nack-{self._service_name}") as tx:
                transition = delivery.nack(tx, token, retryable=handler is not None, no_effect_confirmed=True,
                                           reason=reason)
                if transition is not None:
                    self._settle_dead_letters(tx, connection, delivery, (transition,))
            if transition is not None:
                self._signal_replies()
            return True
        outcome = OUTCOME_FAILED if reply.failed else OUTCOME_REPLIED
        with broker.transaction(f"lnservice-reply-{self._service_name}") as tx:
            record_reply_in(tx, connection, message.message_id, outcome, reply.body, sealing=self._reply_sealing)
        self._signal_replies()
        logger.debug("durable reply recorded — service=%s message=%s outcome=%s", self._service_name,
                     message.message_id, outcome)
        with broker.transaction(f"lnservice-ack-{self._service_name}") as tx:
            delivery.acknowledge(tx, token)
        logger.debug("durable message acknowledged — service=%s message=%s", self._service_name, message.message_id)
        return True


class DurableMessageInteraction:
    """The durable doors of one service as the interaction seam calls them.

    A durable door needs ``request_id`` (a non-empty string) and ``first_sent_at`` (a number) in the request, or answers
    ``bad_request``; the request then goes to :meth:`DurableMessageEngine.submit`, and a refusal of the engine is
    answered with its code and the request id.
    """

    def __init__(self, engine: DurableMessageEngine) -> None:
        self.engine = engine

    def answer(self, sender: VerifiedSender, door: DoorSettings, request: Mapping[str, Any]) -> DoorAnswer:
        request_id = request.get("request_id")
        first_sent_at = request.get("first_sent_at")
        if not isinstance(request_id, str) or not request_id:
            return refusal(REASON_BAD_REQUEST, f"durable door {door.name!r} needs a request_id string")
        if isinstance(first_sent_at, bool) or not isinstance(first_sent_at, (int, float)):
            return refusal(REASON_BAD_REQUEST, f"durable door {door.name!r} needs a first_sent_at number")
        try:
            submission = self.engine.submit(sender, door.name, request_id, float(first_sent_at),
                                            request.get("payload"))
        except DurableSubmissionRefused as refused:
            return refusal(refused.code, refused.detail or refused.code, request_id=request_id)
        return durable_answer(submission.state, submission.request_id, submission.reply)

    def stop(self) -> None:
        self.engine.stop()


def open_durable_message_interaction(definition: ServiceDefinition, *, previous_owner_fenced: bool,
                                     clock: Callable[[], float] | None = None) -> DurableMessageInteraction:
    """Build and start the engine of *definition*'s durable doors; raise its startup failure."""
    settings = definition.settings
    if settings.durable is None:
        raise ValueError(f"service {settings.service_name!r} has no durable message settings")
    engine = DurableMessageEngine(settings.service_name, settings.durable, definition.durable_handlers,
                                  definition.recorded_reply_lookups, clock=clock,
                                  reply_sealing=definition.reply_sealing)
    engine.start(previous_owner_fenced=previous_owner_fenced)
    return DurableMessageInteraction(engine)


@dataclass
class _IntakeState:
    connection: sqlite3.Connection
    broker: Broker
    registered: set[str]


__all__ = ["RESOLUTION_ANSWERED_FAILED", "RESOLUTION_ANSWERED_FROM_RECORD", "RESOLUTION_SETTLED_AS_FAILED",
           "RESOLUTION_STILL_UNRESOLVED", "DeadLetterResolution", "DurableMessageEngine", "DurableMessageInteraction",
           "DurableSubmission", "DurableSubmissionRefused", "UnresolvedDeadLetterAbsent",
           "open_durable_message_interaction"]
