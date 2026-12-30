"""MemoryChannel and ReplySlot — the in-memory side of lnmpmc: threads of one process talking.

lnmpmc is how threads and processes talk to each other; the threads belong to the services that use it. Between
processes the talk is the durable message pattern; between threads of one process it is this module. A channel is a
FIFO that any number of threads send to and receive from; each message is received by exactly one receiver, in the
order it was sent, and lives only in memory, so it ends with the process. A closed channel refuses a send loudly
(:class:`ChannelClosed`) and hands its remaining messages out before it answers receivers with the same refusal. A
:class:`ReplySlot` carries the answer of a hand-off that needs one: it is filled once, with a value or a failure, and
the sender waits on it.

A channel may be bounded (*max_pending*): a send that finds that many messages still waiting is refused loudly
(:class:`ChannelFull`) and the message is not appended, so the sender learns of the back-pressure instead of growing
the queue without end. Unbounded is the default.

Module boundary: the standard library only. It imports none of lnmpmc's durable modules (broker,
claims, retention), so a process that only hands work between threads does not load them.
"""

from __future__ import annotations

import logging
import threading
import time
from collections import deque
from typing import Deque, Generic, Optional, TypeVar

logger = logging.getLogger(__name__)

T = TypeVar("T")

_FILLED_VALUE = "value"
_FILLED_FAILURE = "failure"


class ChannelFull(Exception):
    """A bounded channel already holds its *max_pending* messages; the send was refused and nothing was appended."""


class ChannelClosed(Exception):
    """The channel is closed: a send is refused, and a receive finds nothing left."""


class ReceiveTimedOut(Exception):
    """No message arrived within the receive's timeout."""


class ReplyAlreadyFilled(Exception):
    """A reply slot was filled a second time."""


class ReplyTimedOut(Exception):
    """The reply slot was not filled within the wait's timeout."""


class MemoryChannel(Generic[T]):
    """A FIFO between threads of one process; *name* goes into its refusals and logs.

    *max_pending* bounds the messages waiting at once (``None`` is unbounded); it must be positive.
    """

    def __init__(self, name: str, max_pending: Optional[int] = None) -> None:
        if max_pending is not None and max_pending <= 0:
            raise ValueError(f"memory channel {name}: max_pending must be positive or None, got {max_pending}")
        self._name = name
        self._max_pending = max_pending
        self._items: Deque[T] = deque()
        self._closed = False
        self._changed = threading.Condition(threading.Lock())

    def name(self) -> str:
        return self._name

    def max_pending(self) -> Optional[int]:
        """The bound on waiting messages, or ``None`` when the channel is unbounded."""
        return self._max_pending

    def send(self, item: T) -> None:
        """Append *item*; a closed channel refuses it, and so does a bounded one already at *max_pending*."""
        with self._changed:
            if self._closed:
                logger.error("memory channel %s refused a send: it is closed", self._name)
                raise ChannelClosed(f"memory channel {self._name} is closed; the message was not sent")
            if self._max_pending is not None and len(self._items) >= self._max_pending:
                logger.error("memory channel %s refused a send: %d messages already wait (max_pending)", self._name,
                             len(self._items))
                raise ChannelFull(f"memory channel {self._name} holds its {self._max_pending} pending messages; "
                                  "the message was not sent")
            self._items.append(item)
            self._changed.notify()

    def receive(self, timeout: Optional[float] = None) -> T:
        """The oldest message; waits while empty. A closed and empty channel raises :class:`ChannelClosed`."""
        deadline = None if timeout is None else time.monotonic() + timeout
        with self._changed:
            while not self._items:
                if self._closed:
                    raise ChannelClosed(f"memory channel {self._name} is closed and empty")
                if deadline is None:
                    self._changed.wait()
                    continue
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise ReceiveTimedOut(f"memory channel {self._name}: nothing arrived within {timeout} seconds")
                self._changed.wait(remaining)
            return self._items.popleft()

    def close(self) -> None:
        """Refuse later sends and wake every waiting receiver. Idempotent."""
        with self._changed:
            if self._closed:
                return
            self._closed = True
            self._changed.notify_all()
        logger.debug("memory channel %s closed", self._name)

    def drain(self) -> list:
        """Take every message still in the channel (a receiver that stops hands them back with a failure)."""
        with self._changed:
            left = list(self._items)
            self._items.clear()
            return left

    @property
    def closed(self) -> bool:
        with self._changed:
            return self._closed

    def __len__(self) -> int:
        with self._changed:
            return len(self._items)


class ReplySlot(Generic[T]):
    """The one answer of a hand-off: filled once with a value or a failure, waited on by the sender."""

    def __init__(self) -> None:
        self._filled = threading.Event()
        self._lock = threading.Lock()
        self._kind: Optional[str] = None
        self._value: Optional[T] = None
        self._failure: Optional[BaseException] = None

    def _fill(self, kind: str, value: Optional[T], failure: Optional[BaseException]) -> None:
        with self._lock:
            if self._kind is not None:
                raise ReplyAlreadyFilled(f"this reply slot already holds a {self._kind}")
            self._kind, self._value, self._failure = kind, value, failure
        self._filled.set()

    def fill(self, value: T) -> None:
        self._fill(_FILLED_VALUE, value, None)

    def fail(self, failure: BaseException) -> None:
        self._fill(_FILLED_FAILURE, None, failure)

    def wait(self, timeout: Optional[float] = None) -> T:
        """The value, or the failure raised; :class:`ReplyTimedOut` when not filled within *timeout*."""
        if not self._filled.wait(timeout):
            raise ReplyTimedOut(f"no reply within {timeout} seconds")
        if self._kind == _FILLED_FAILURE:
            assert self._failure is not None
            raise self._failure
        return self._value  # type: ignore[return-value]

    @property
    def filled(self) -> bool:
        return self._filled.is_set()


__all__ = [
    "ChannelClosed",
    "ChannelFull",
    "MemoryChannel",
    "ReceiveTimedOut",
    "ReplyAlreadyFilled",
    "ReplySlot",
    "ReplyTimedOut",
]
