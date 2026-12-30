"""The credentials one ingress accepts and the scope each holds.

A credential is a secret token named by its ``credential_ref``. Each holds one scope, ``read`` or ``write``, and
``write`` includes ``read``. Authentication compares the presented token with every accepted token in constant time
and to the end, so which entry matched does not leak through timing; the match is the verified sender. The handler and
lnmpmc read the sender from here, never from a field of the request body.

:class:`CredentialTable` holds the values the service gave at mount (a profile's credential files, say).
:class:`CredentialTableReadAtEachRequest` asks the service for its table at every question instead, so a credential the
service grants or revokes holds from the next request; where the table comes from is the service's.
:class:`IssuedCredentialTable` holds the credentials issued while the service runs — the pattern's connection grants
— added when a grant is delivered and removed when it is revoked or its delivery failed.

★**An issued credential may hold an expiry, and a renewal keeps the old token for an overlap**: ``add``
takes an optional ``expires_at`` (seconds of the table's clock); authentication refuses a token at or past its end. A
renewal (:meth:`IssuedCredentialTable.renew`) gives the same ``credential_ref`` a new token: the new one is accepted
from then on, and the token it replaces until the overlap ends (never past its own expiry), so a call already carrying
the old value goes through while the client's file is being replaced. The ref — the verified sender, and with it the
durable message key's sender address — stays the same across a renewal, so a write resent with the renewed credential
and the same request id folds into the first. ``remove`` stops every token of the ref at once
(회수). A credential added without ``expires_at`` never expires — the static table and today's grants are unchanged.
The values of the window and the overlap are the caller's (the design leaves them out).
"""

from __future__ import annotations

import hmac
import logging
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field

logger = logging.getLogger(__name__)

SCOPE_READ = "read"
SCOPE_WRITE = "write"
# Applying a definition is granted apart from writing; it holds what write holds.
SCOPE_APPLY_DEFINITION = "apply_definition"
SCOPE_TOKENS = (SCOPE_READ, SCOPE_WRITE, SCOPE_APPLY_DEFINITION)
_RANK = {SCOPE_READ: 0, SCOPE_WRITE: 1, SCOPE_APPLY_DEFINITION: 2}


@dataclass(frozen=True)
class VerifiedSender:
    """The identity an ingress proved for one connection or request, and the scope it holds."""

    credential_ref: str
    scope: str


# the sender of a door frame on an open local ingress, which takes no authenticate frame — the
# owner-only socket is its only gate. A service that judges further (an ACL layer) reads this credential_ref.
OPEN_LOCAL_CREDENTIAL_REF = "open_local"
OPEN_LOCAL_SENDER = VerifiedSender(OPEN_LOCAL_CREDENTIAL_REF, SCOPE_WRITE)


def scope_allows(held: str, required: str) -> bool:
    """Whether a credential holding *held* may call a door requiring *required*."""
    return _RANK[held] >= _RANK[required]


@dataclass(frozen=True)
class _Entry:
    credential_ref: str
    token: str = field(repr=False)
    scope: str


class CredentialTable:
    """``credential_ref → (token, scope)``; a malformed entry is refused with ``ValueError`` at construction."""

    def __init__(self, entries: Mapping[str, tuple[str, str]]) -> None:
        built: list[_Entry] = []
        tokens: set[str] = set()
        for ref, value in sorted(entries.items()):
            if not isinstance(ref, str) or not ref:
                raise ValueError(f"credential_ref has to be a non-empty string, got {ref!r}")
            if not isinstance(value, tuple) or len(value) != 2:
                raise ValueError(f"credential {ref!r} has to be a (token, scope) pair")
            token, scope = value
            if not isinstance(token, str) or len(token) < 16 or not token.isascii():
                raise ValueError(f"credential {ref!r} needs an ASCII token of at least 16 characters")
            if scope not in SCOPE_TOKENS:
                raise ValueError(f"credential {ref!r} scope has to be one of {SCOPE_TOKENS}, got {scope!r}")
            if token in tokens:
                raise ValueError(f"credential {ref!r} repeats another credential's token")
            tokens.add(token)
            built.append(_Entry(ref, token, scope))
        self._entries = tuple(built)

    def __len__(self) -> int:
        return len(self._entries)

    def holds(self, credential_ref: str) -> bool:
        return any(entry.credential_ref == credential_ref for entry in self._entries)

    def __repr__(self) -> str:
        return f"CredentialTable(refs={[entry.credential_ref for entry in self._entries]!r})"

    def authenticate(self, presented: object) -> VerifiedSender | None:
        """The sender whose token equals *presented*, or ``None``; every entry is compared."""
        if not isinstance(presented, str) or not presented or not presented.isascii():
            return None
        matched: _Entry | None = None
        for entry in self._entries:
            if hmac.compare_digest(presented.encode("ascii"), entry.token.encode("ascii")) and matched is None:
                matched = entry
        if matched is None:
            return None
        return VerifiedSender(matched.credential_ref, matched.scope)


class CredentialTableReadAtEachRequest:
    """The service's table as it stands now: *read_table* is called once at every question.

    The ingress authenticates a request once, so one request is judged by one table; a call that began is not stopped.
    *read_table* answers the table in force when it cannot read anything newer — that judgement is the service's.
    """

    def __init__(self, read_table: Callable[[], CredentialTable]) -> None:
        self._read_table = read_table

    def __len__(self) -> int:
        return len(self._read_table())

    def holds(self, credential_ref: str) -> bool:
        return self._read_table().holds(credential_ref)

    def __repr__(self) -> str:
        return f"CredentialTableReadAtEachRequest({self._read_table()!r})"

    def authenticate(self, presented: object) -> VerifiedSender | None:
        """The sender whose token equals *presented* in the table read now, or ``None``."""
        return self._read_table().authenticate(presented)


@dataclass(frozen=True)
class _IssuedToken:
    token: str = field(repr=False)
    accepted_until: float | None


@dataclass(frozen=True)
class _IssuedEntry:
    credential_ref: str
    scope: str
    current: _IssuedToken
    previous: _IssuedToken | None = None

    def tokens(self) -> tuple[_IssuedToken, ...]:
        return (self.current,) if self.previous is None else (self.current, self.previous)


def _check_token(credential_ref: str, token: object) -> str:
    if not isinstance(token, str) or len(token) < 16 or not token.isascii():
        raise ValueError(f"credential {credential_ref!r} needs an ASCII token of at least 16 characters")
    return token


def _check_end(credential_ref: str, name: str, value: object) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"credential {credential_ref!r} {name} has to be a number of seconds, got {value!r}")
    return float(value)


class IssuedCredentialTable:
    """The credentials issued to one mounted service while it runs; thread-safe, compared like :class:`CredentialTable`.

    *clock* answers now in the same seconds as ``expires_at`` (wall time by default); a test injects its own.
    """

    def __init__(self, clock: Callable[[], float] = time.time) -> None:
        self._lock = threading.Lock()
        self._clock = clock
        self._entries: dict[str, _IssuedEntry] = {}

    def __len__(self) -> int:
        with self._lock:
            return len(self._entries)

    def __repr__(self) -> str:
        with self._lock:
            return f"IssuedCredentialTable(refs={sorted(self._entries)!r})"

    def _repeats(self, token: str) -> bool:
        """Whether *token* equals a token the table still holds (caller holds the lock)."""
        presented = token.encode("ascii")
        return any(hmac.compare_digest(held.token.encode("ascii"), presented)
                   for entry in self._entries.values() for held in entry.tokens())

    def add(self, credential_ref: str, token: str, scope: str, *, expires_at: float | None = None) -> None:
        """Accept *token* as *credential_ref* from now on, until *expires_at* when given.

        ``ValueError`` for a malformed or repeated entry, or an *expires_at* that is not a number of seconds.
        """
        if not isinstance(credential_ref, str) or not credential_ref:
            raise ValueError(f"credential_ref has to be a non-empty string, got {credential_ref!r}")
        _check_token(credential_ref, token)
        if scope not in SCOPE_TOKENS:
            raise ValueError(f"credential {credential_ref!r} scope has to be one of {SCOPE_TOKENS}, got {scope!r}")
        end = _check_end(credential_ref, "expires_at", expires_at)
        with self._lock:
            if credential_ref in self._entries:
                raise ValueError(f"credential {credential_ref!r} is already issued")
            if self._repeats(token):
                raise ValueError(f"credential {credential_ref!r} repeats another issued credential's token")
            self._entries[credential_ref] = _IssuedEntry(credential_ref, scope, _IssuedToken(token, end))
        logger.debug("credential issued — ref=%s expires_at=%s", credential_ref, end)

    def renew(self, credential_ref: str, token: str, *, expires_at: float | None, overlap_seconds: float) -> None:
        """Give *credential_ref* the new *token*, accepted until *expires_at*; the replaced token stays accepted for
        *overlap_seconds* from now, never past its own expiry.

        The ref and its scope do not change. A token two renewals old is no longer accepted. ``ValueError`` for an
        unknown ref, a malformed or repeated token, or a negative overlap.
        """
        _check_token(credential_ref, token)
        end = _check_end(credential_ref, "expires_at", expires_at)
        overlap = _check_end(credential_ref, "overlap_seconds", overlap_seconds)
        if overlap is None or overlap < 0:
            raise ValueError(f"credential {credential_ref!r} overlap_seconds has to be zero or more")
        with self._lock:
            entry = self._entries.get(credential_ref)
            if entry is None:
                raise ValueError(f"credential {credential_ref!r} is not issued, so it cannot be renewed")
            if self._repeats(token):
                raise ValueError(f"credential {credential_ref!r} renewal repeats an issued credential's token")
            old_end = self._clock() + overlap
            if entry.current.accepted_until is not None:
                old_end = min(old_end, entry.current.accepted_until)
            self._entries[credential_ref] = _IssuedEntry(
                credential_ref, entry.scope, _IssuedToken(token, end), _IssuedToken(entry.current.token, old_end))
        logger.info("credential renewed — ref=%s expires_at=%s; the replaced token is accepted until %.3f",
                    credential_ref, end, old_end)

    def remove(self, credential_ref: str) -> bool:
        """Stop accepting every token of *credential_ref* at once; ``False`` when it was not issued (or already
        removed)."""
        with self._lock:
            removed = self._entries.pop(credential_ref, None) is not None
        if removed:
            logger.info("credential withdrawn — ref=%s; none of its tokens is accepted from now", credential_ref)
        return removed

    def holds(self, credential_ref: str) -> bool:
        with self._lock:
            return credential_ref in self._entries

    def authenticate(self, presented: object) -> VerifiedSender | None:
        """The issued sender whose token equals *presented* and is still accepted, or ``None``.

        Every token of every entry is compared, expired or not, so neither the match nor the expiry leaks through
        timing; a token at or past its end is refused.
        """
        if not isinstance(presented, str) or not presented or not presented.isascii():
            return None
        now = self._clock()
        with self._lock:
            entries = tuple(self._entries.values())
        candidate = presented.encode("ascii")
        matched: tuple[_IssuedEntry, _IssuedToken] | None = None
        for entry in entries:
            for held in entry.tokens():
                if hmac.compare_digest(candidate, held.token.encode("ascii")) and matched is None:
                    matched = (entry, held)
        if matched is None:
            return None
        entry, held = matched
        if held.accepted_until is not None and now >= held.accepted_until:
            logger.info("credential refused — ref=%s presented a token whose acceptance ended at %.3f (now %.3f)",
                        entry.credential_ref, held.accepted_until, now)
            return None
        return VerifiedSender(entry.credential_ref, entry.scope)


__all__ = ["OPEN_LOCAL_CREDENTIAL_REF", "OPEN_LOCAL_SENDER", "SCOPE_APPLY_DEFINITION", "SCOPE_READ", "SCOPE_TOKENS", "SCOPE_WRITE",
           "CredentialTable", "CredentialTableReadAtEachRequest", "IssuedCredentialTable", "VerifiedSender", "scope_allows"]
