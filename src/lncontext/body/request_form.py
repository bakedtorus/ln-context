"""Form-owned receipt finalization.

The generic writer is unchanged. Forms explicitly enter this boundary, settle
their result before commit, and retain ordinary legacy behavior without a key.
"""

from __future__ import annotations

import logging
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass

from lncontext.body.request_outcome import (
    EffectRef,
    RequestEvidenceError,
    RequestIdentity,
    RequestOutcome,
    RequestOutcomeStore,
)
from lncontext.body.store_identity import StoreIdentity
from lncontext.body.write_rejection import WriteRejection

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class RequestBinding:
    """Trusted owner/authentication values, separate from the request identity."""

    store_id: str
    incarnation: str
    authorized_scope: str


@dataclass(frozen=True)
class FormRequest:
    identity: RequestIdentity
    binding: RequestBinding
    # The sender's first-send time; the receipt keeps it for retirement.
    first_sent_at: float


class RequestReplayed(Exception):
    """A settled request's evidence, not a reconstructed original response."""

    def __init__(self, identity: RequestIdentity, outcome: RequestOutcome) -> None:
        super().__init__(f"request already settled: {identity.request_id!r}")
        self.identity = identity
        self.outcome = outcome


# Only append-only authoritative events. Derived tables are not receipt effects.
# (table, monotonic key, affected node expression, revision expression)
_EVENTS = (
    ("item_revision", "birth", "item_no", "ordinal"),
    ("reservation_event", "seq", "res_no", "0"),
    ("derivation_migration", "seq", "child_no", "0"),
    ("citation", "seq", "from_no", "0"),
    # 대면의 related 답이 남긴 연결 — 근거 인용과 다른 제 표다.
    ("related_link", "seq", "from_no", "0"),
    ("parallel", "seq", "from_no", "0"),
    ("citation_role_event", "seq",
     "(SELECT from_no FROM citation WHERE citation.seq=citation_seq)", "0"),
)


class RequestForm:
    def __init__(self, connection: sqlite3.Connection,
                 request: FormRequest | None, method: str,
                 *, commit: Callable[[], None]) -> None:
        self._connection = connection
        self._commit = commit
        self._request = request
        self._store: RequestOutcomeStore | None = None
        self._finished = False
        self._starts: dict[str, int] = {}
        if request is None:
            return
        if not connection.in_transaction:
            raise RequestEvidenceError("request_transaction_required")
        binding = request.binding
        current = StoreIdentity.read(connection)
        if (binding.store_id, binding.incarnation) != (current.store_id, current.incarnation):
            raise RequestEvidenceError("request_store_mismatch")
        self._store = RequestOutcomeStore(
            connection, store_id=binding.store_id, incarnation=binding.incarnation,
            authorized_scope=binding.authorized_scope,
        )
        if request.identity.method != method:
            raise RequestEvidenceError("request_method_mismatch")
        existing = self._store.inspect(request.identity)
        if existing is not None:
            # No business validation, search, indexing or in-memory draft replay.
            connection.rollback()
            raise RequestReplayed(request.identity, existing)
        self._starts = {
            table: int(connection.execute(
                f"SELECT COALESCE(MAX({key}), 0) FROM {table}"
            ).fetchone()[0]) for table, key, _, _ in _EVENTS
        }
        connection.execute("SAVEPOINT request_domain")

    def _effects(self) -> tuple[EffectRef, ...]:
        return tuple(
            EffectRef(table, str(row[0]), int(row[1]), int(row[2]))
            for table, key, node, revision in _EVENTS
            for row in self._connection.execute(
                f"SELECT {key}, {node}, {revision} FROM {table}"
                f" WHERE {key}>? ORDER BY {key}", (self._starts[table],)
            ).fetchall()
        )

    def commit(self, *, node_nos: tuple[int, ...] = ()) -> None:
        if self._request is not None:
            assert self._store is not None
            effects = self._effects()
            refs = tuple(
                EffectRef("item_revision", str(row[0]), no, int(row[1]))
                for no in dict.fromkeys(node_nos)
                for row in self._connection.execute(
                    "SELECT birth, ordinal FROM item_revision WHERE item_no=?"
                    " ORDER BY ordinal DESC LIMIT 1", (no,)
                ).fetchall()
            )
            self._store.append(self._request.identity, RequestOutcome(
                "committed", result_refs=refs or effects, effect_refs=effects,
            ), self._request.first_sent_at)
        self._commit()
        self._finished = True
        logger.debug("body form committed with receipt=%s", self._request is not None)

    def refuse(self, error: WriteRejection, *, retain_observation: bool = False) -> None:
        if self._finished:
            return
        if self._request is None:
            if retain_observation:
                self._commit()
            else:
                self._connection.rollback()
            self._finished = True
            return
        assert self._store is not None
        try:
            effects = self._effects() if retain_observation else ()
            if any(ref.table_kind != "reservation_event" for ref in effects):
                raise RequestEvidenceError("request_refusal_has_domain_effects")
            if not retain_observation:
                self._connection.execute("ROLLBACK TO request_domain")
            self._store.append(self._request.identity, RequestOutcome(
                "refused", effect_refs=effects, refusal=error.codes(),
            ), self._request.first_sent_at)
            self._commit()
            self._finished = True
        except BaseException:
            self._connection.rollback()
            raise
