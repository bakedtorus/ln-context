"""Atomic request evidence, owned by the body transaction.

The caller supplies the authenticated scope and the owner's store incarnation;
neither is derived from request text. This store never commits or retries. Forms
must inspect before mutation and append before their one commit. An absent
receipt is not evidence that a request was never executed.

Receipts live only for the resend window: every receipt carries
the sender's first-send time, and :func:`retire_request_outcomes` deletes the
receipts (with their effect references) first sent before the window's cutoff,
except a receipt whose effects point at a draft that is still open. The lasting
record of what was written is the node revision itself; this request-to-node
receipt is a copy that grows with every call. Rows of an older shape take the
open time when the column is added (:mod:`~lncontext.body.schema`).
"""

from __future__ import annotations

import json
import logging
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

logger = logging.getLogger(__name__)

REQUEST_TABLES = ("request_outcome", "request_effect_ref")
REQUEST_DDL = """
CREATE TABLE IF NOT EXISTS request_outcome (
    incarnation TEXT NOT NULL,
    caller_scope TEXT NOT NULL,
    request_id TEXT NOT NULL,
    store_id TEXT NOT NULL,
    method TEXT NOT NULL,
    request_digest TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('committed', 'refused')),
    result_refs TEXT NOT NULL,
    refusal TEXT,
    first_sent_at REAL,
    CHECK ((kind = 'refused') = (refusal IS NOT NULL)),
    PRIMARY KEY (incarnation, caller_scope, request_id)
);
CREATE TABLE IF NOT EXISTS request_effect_ref (
    incarnation TEXT NOT NULL,
    caller_scope TEXT NOT NULL,
    request_id TEXT NOT NULL,
    table_kind TEXT NOT NULL,
    row_identity TEXT NOT NULL,
    node_no INTEGER NOT NULL CHECK (node_no >= 0),
    revision INTEGER NOT NULL CHECK (revision >= 0),
    PRIMARY KEY (incarnation, caller_scope, request_id, table_kind, row_identity)
);
CREATE INDEX IF NOT EXISTS request_effect_reverse
    ON request_effect_ref (incarnation, table_kind, row_identity);
"""
# The column added after the first receipt shape; an older store gains it
# additively and fills it with the open time.
REQUEST_FIRST_SENT_COLUMN = "first_sent_at"
# Effects of this kind name a draft (reservation number in ``node_no``).
DRAFT_EFFECT_KIND = "reservation_event"


def _nonblank(*values: str) -> None:
    if any(not isinstance(value, str) or not value.strip() for value in values):
        raise ValueError("request identity fields must be nonblank strings")


@dataclass(frozen=True)
class RequestIdentity:
    store_id: str
    incarnation: str
    caller_scope: str
    request_id: str
    method: str
    request_digest: str

    def __post_init__(self) -> None:
        _nonblank(self.store_id, self.incarnation, self.caller_scope,
                  self.request_id, self.method, self.request_digest)


@dataclass(frozen=True)
class EffectRef:
    table_kind: str
    row_identity: str
    node_no: int
    revision: int

    def __post_init__(self) -> None:
        _nonblank(self.table_kind, self.row_identity)
        if (type(self.node_no) is not int or self.node_no < 0
                or type(self.revision) is not int or self.revision < 0):
            raise ValueError("effect coordinates must be nonnegative integers")


@dataclass(frozen=True)
class RequestOutcome:
    kind: Literal["committed", "refused"]
    result_refs: tuple[EffectRef, ...] = ()
    effect_refs: tuple[EffectRef, ...] = ()
    # Structured refusal codes only: no original body or response cache.
    refusal: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.kind not in ("committed", "refused"):
            raise ValueError("unknown request outcome kind")
        if (self.kind == "refused") != bool(self.refusal):
            raise ValueError("only a refused outcome carries refusal codes")
        if self.kind == "refused" and any(
            ref.table_kind != "reservation_event" or ref.revision != 0
            for ref in self.effect_refs
        ):
            raise ValueError("a refused transaction cannot retain domain effects")
        _nonblank(*self.refusal)
        for refs in (self.result_refs, self.effect_refs):
            keys = [(ref.table_kind, ref.row_identity) for ref in refs]
            if len(set(keys)) != len(keys):
                raise ValueError("duplicate effect identity")
        object.__setattr__(self, "result_refs", tuple(self.result_refs))
        object.__setattr__(self, "effect_refs", tuple(sorted(
            self.effect_refs, key=lambda ref: (ref.table_kind, ref.row_identity)
        )))
        object.__setattr__(self, "refusal", tuple(self.refusal))


class RequestEvidenceError(ValueError):
    """An explicit boundary refusal, never a replay permission."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class RequestOutcomeStore:
    """Transaction-local evidence; binding values come from trusted owner state.

    Transport wiring must establish the binding before constructing this port.
    Restoring a backup does not itself establish a valid current incarnation.
    """

    def __init__(self, connection: sqlite3.Connection, *, store_id: str,
                 incarnation: str, authorized_scope: str) -> None:
        _nonblank(store_id, incarnation, authorized_scope)
        self._connection = connection
        self._store_id = store_id
        self._incarnation = incarnation
        self._scope = authorized_scope

    def _key(self, request: RequestIdentity) -> tuple[str, str, str]:
        if request.caller_scope != self._scope:
            raise RequestEvidenceError("request_scope_mismatch")
        if (request.store_id, request.incarnation) != (
                self._store_id, self._incarnation):
            raise RequestEvidenceError("request_store_mismatch")
        return request.incarnation, request.caller_scope, request.request_id

    def inspect(self, request: RequestIdentity) -> RequestOutcome | None:
        """None means absent_receipt, including unsupported or unsettled work."""
        key = self._key(request)
        row = self._connection.execute(
            "SELECT store_id, method, request_digest, kind, result_refs, refusal"
            " FROM request_outcome WHERE incarnation=? AND caller_scope=?"
            " AND request_id=?", key,
        ).fetchone()
        if row is None:
            return None
        if tuple(row[:3]) != (request.store_id, request.method,
                              request.request_digest):
            raise RequestEvidenceError("request_conflict")
        effects = self._connection.execute(
            "SELECT table_kind, row_identity, node_no, revision"
            " FROM request_effect_ref WHERE incarnation=? AND caller_scope=?"
            " AND request_id=? ORDER BY table_kind, row_identity", key,
        ).fetchall()
        return RequestOutcome(
            kind=row[3],
            result_refs=tuple(EffectRef(*ref) for ref in json.loads(row[4])),
            effect_refs=tuple(EffectRef(*ref) for ref in effects),
            refusal=tuple(json.loads(row[5])) if row[5] is not None else (),
        )

    def inspect_recorded(self, request_id: str) -> tuple[RequestIdentity, RequestOutcome] | None:
        """The receipt of *request_id* in this scope and incarnation, with the identity it was recorded under.

        A consumer that keys requests itself knows the
        request id but not the method and digest of a message whose body it no longer reads; the broker already
        refused a second body under one key, so the key alone names one receipt. ``None`` is absent_receipt. Read only.
        """
        _nonblank(request_id)
        key = (self._incarnation, self._scope, request_id)
        row = self._connection.execute(
            "SELECT store_id, method, request_digest FROM request_outcome"
            " WHERE incarnation=? AND caller_scope=? AND request_id=?", key,
        ).fetchone()
        if row is None:
            return None
        identity = RequestIdentity(str(row[0]), self._incarnation, self._scope,
                                   request_id, str(row[1]), str(row[2]))
        outcome = self.inspect(identity)
        if outcome is None:  # the row was read a moment ago in the same connection
            raise RequestEvidenceError("request_receipt_vanished")
        return identity, outcome

    def append(self, request: RequestIdentity, outcome: RequestOutcome,
               first_sent_at: float) -> None:
        """Append with domain changes; all failures leave rollback to the form.

        *first_sent_at* is the sender's first-send time; retirement reads it.
        """
        key = self._key(request)
        if (isinstance(first_sent_at, bool) or not isinstance(first_sent_at, (int, float))
                or not first_sent_at > 0):
            raise RequestEvidenceError("request_metadata_invalid")
        if not self._connection.in_transaction:
            raise RequestEvidenceError("request_transaction_required")
        # Never silently replace a receipt or accept a second set of effects.
        if self.inspect(request) is not None:
            raise RequestEvidenceError("request_already_settled")
        refs = [[r.table_kind, r.row_identity, r.node_no, r.revision]
                for r in outcome.result_refs]
        self._connection.execute(
            "INSERT INTO request_outcome (incarnation, caller_scope, request_id,"
            " store_id, method, request_digest, kind, result_refs, refusal,"
            " first_sent_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (*key, request.store_id, request.method, request.request_digest,
             outcome.kind, json.dumps(refs, ensure_ascii=False),
             json.dumps(outcome.refusal) if outcome.refusal else None,
             float(first_sent_at)),
        )
        self._connection.executemany(
            "INSERT INTO request_effect_ref VALUES (?, ?, ?, ?, ?, ?, ?)",
            [(*key, r.table_kind, r.row_identity, r.node_no, r.revision)
             for r in outcome.effect_refs],
        )
        logger.debug(
            "request evidence appended before commit: request=%r method=%r kind=%s",
            request.request_id, request.method, outcome.kind,
        )

    def requests_for_effect(self, table_kind: str,
                            row_identity: str) -> tuple[RequestIdentity, ...]:
        """Reverse lookup stays inside the authenticated scope and incarnation."""
        _nonblank(table_kind, row_identity)
        rows = self._connection.execute(
            "SELECT o.store_id, o.incarnation, o.caller_scope, o.request_id,"
            " o.method, o.request_digest FROM request_outcome o"
            " JOIN request_effect_ref e USING (incarnation, caller_scope, request_id)"
            " WHERE o.store_id=? AND o.incarnation=? AND o.caller_scope=?"
            " AND e.table_kind=? AND e.row_identity=? ORDER BY o.request_id",
            (self._store_id, self._incarnation, self._scope,
             table_kind, row_identity),
        ).fetchall()
        return tuple(RequestIdentity(*row) for row in rows)


def retire_request_outcomes(connection: sqlite3.Connection, cutoff: float,
                            draft_is_open: Callable[[int], bool]) -> int:
    """Delete receipts first sent before *cutoff*, with their effect references.

    Every incarnation and scope is covered: a receipt of an older incarnation
    can no longer be inspected at all. A receipt with an effect on a draft for
    which *draft_is_open* answers true is kept. The caller owns
    the transaction and its commit. Returns the number of receipts deleted.
    """
    due = connection.execute(
        "SELECT incarnation, caller_scope, request_id FROM request_outcome"
        " WHERE first_sent_at < ?", (cutoff,),
    ).fetchall()
    kept = 0
    retired = 0
    for key in due:
        drafts = [int(row[0]) for row in connection.execute(
            "SELECT node_no FROM request_effect_ref WHERE incarnation=?"
            " AND caller_scope=? AND request_id=? AND table_kind=?",
            (*key, DRAFT_EFFECT_KIND),
        ).fetchall()]
        if any(draft_is_open(no) for no in drafts):
            kept += 1
            continue
        connection.execute(
            "DELETE FROM request_effect_ref WHERE incarnation=? AND caller_scope=?"
            " AND request_id=?", key,
        )
        connection.execute(
            "DELETE FROM request_outcome WHERE incarnation=? AND caller_scope=?"
            " AND request_id=?", key,
        )
        retired += 1
    logger.info(
        "request receipts — retired %d first sent before %.0f; kept %d past the "
        "window because their draft is still open", retired, cutoff, kept,
    )
    return retired
