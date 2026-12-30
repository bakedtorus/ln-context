"""snapshot_book — snapshots a read hands out in pieces, kept for their lifetime and reached by signed cursors.

``get_upstream_report`` and ``get_work_chain_omitting_bodies_in_context`` fix what they answer at the first call and
give it piece by piece. The book keeps each snapshot under a fresh id for a lifetime and drops it after; it remembers
the ids it dropped, so a late cursor is told apart from an unknown one. A cursor is ``<body>.<HMAC-SHA256>`` signed
with the server lifetime's key over the book's label and the store, so an altered cursor, one of another server
lifetime, of another store or of another book does not open.

Module boundary: the standard library only; the doors turn the three errors into their own refusals.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import logging
import secrets
import threading
from dataclasses import dataclass
from typing import Callable, Dict, Generic, List, Sequence, Tuple, TypeVar

logger = logging.getLogger(__name__)

_SEPARATOR = "."
_FORMAT = 1
# The dropped ids remembered, so a late cursor gets «expired» rather than «unknown».
_DROPPED_REMEMBERED = 1024

S = TypeVar("S")


class CursorUnreadable(ValueError):
    """The text is not a cursor this book gave."""


class SnapshotUnknown(LookupError):
    """The cursor is this book's, but no such snapshot is held (another server lifetime of the same key)."""


class SnapshotExpired(LookupError):
    """The snapshot of the cursor outlived its lifetime."""


@dataclass(frozen=True)
class Kept(Generic[S]):
    snapshot_id: str
    snapshot: S
    expires_at: float


class SnapshotBook(Generic[S]):
    """The snapshots of one door, each kept for *lifetime_seconds* of *clock*."""

    def __init__(self, key: bytes, label: str, binding: str, clock: Callable[[], float],
                 lifetime_seconds: float) -> None:
        self._key = key
        self._label = label.encode("utf-8")
        self._binding = binding.encode("utf-8")
        self._clock = clock
        self._lifetime = lifetime_seconds
        self._kept: Dict[str, Kept[S]] = {}
        self._dropped: List[str] = []
        self._lock = threading.Lock()

    def keep(self, snapshot: S) -> Kept[S]:
        now = self._clock()
        kept = Kept(secrets.token_hex(8), snapshot, now + self._lifetime)
        with self._lock:
            self._sweep(now)
            self._kept[kept.snapshot_id] = kept
        return kept

    def held(self) -> Tuple[Kept[S], ...]:
        """Every snapshot still kept."""
        with self._lock:
            self._sweep(self._clock())
            return tuple(self._kept.values())

    def cursor(self, kept: Kept[S], position: Sequence[int]) -> str:
        body = base64.urlsafe_b64encode(json.dumps([_FORMAT, kept.snapshot_id, *position]).encode()).decode()
        return body + _SEPARATOR + self._signature(body)

    def opened(self, cursor_text: str, position_length: int) -> Tuple[Kept[S], Tuple[int, ...]]:
        """The snapshot and the position *cursor_text* names, or one of the three errors."""
        body, separator, signature = cursor_text.rpartition(_SEPARATOR)
        try:
            if not separator or not hmac.compare_digest(signature, self._signature(body)):
                raise ValueError("the signature does not match")
            loaded = json.loads(base64.urlsafe_b64decode(body.encode()))
            if (not isinstance(loaded, list) or len(loaded) != 2 + position_length or loaded[0] != _FORMAT
                    or not isinstance(loaded[1], str)
                    or not all(isinstance(part, int) and part >= 0 for part in loaded[2:])):
                raise ValueError("not a cursor of this book")
        except (ValueError, TypeError, binascii.Error) as unreadable:
            raise CursorUnreadable(str(unreadable)) from unreadable
        snapshot_id = loaded[1]
        with self._lock:
            self._sweep(self._clock())
            kept = self._kept.get(snapshot_id)
            dropped = snapshot_id in self._dropped
        if kept is None:
            raise SnapshotExpired(snapshot_id) if dropped else SnapshotUnknown(snapshot_id)
        return kept, tuple(loaded[2:])

    def _signature(self, body: str) -> str:
        message = self._binding + b"|" + self._label + b"|" + body.encode()
        return hmac.new(self._key, message, hashlib.sha256).hexdigest()

    def _sweep(self, now: float) -> None:
        """Drop the snapshots past their lifetime, remembering their ids. Caller holds the lock."""
        for snapshot_id in [key for key, kept in self._kept.items() if kept.expires_at <= now]:
            del self._kept[snapshot_id]
            self._dropped.append(snapshot_id)
            logger.info("snapshot %s of %s — expired and dropped", snapshot_id, self._label.decode())
        del self._dropped[:-_DROPPED_REMEMBERED]


__all__ = ["CursorUnreadable", "Kept", "SnapshotBook", "SnapshotExpired", "SnapshotUnknown"]
