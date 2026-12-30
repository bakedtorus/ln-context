"""An issued credential's expiry and a renewal's overlap.

the design's conditions the ingress table answers: an expired credential is refused, the old credential passes
inside the overlap and not after it, withdrawal stops every token of a ref at once, and a credential issued without an
expiry behaves as before. A renewal keeps the ref, so the verified sender — the durable message key's sender address —
does not change. The clock is injected; nothing waits.
"""

from __future__ import annotations

import logging
from typing import List

import pytest

from lnservicepattern.credential_table import SCOPE_READ, SCOPE_WRITE, IssuedCredentialTable, VerifiedSender

OLD = "old-issued-token-canary-0123456789"
NEW = "new-issued-token-canary-9876543210"
NEWER = "newer-issued-token-canary-55555555"


class Clock:
    def __init__(self, now: float = 1000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


def test_a_credential_without_expiry_is_accepted_as_before() -> None:
    table = IssuedCredentialTable(clock=Clock(1e12))
    table.add("grant-a", OLD, SCOPE_WRITE)
    assert table.authenticate(OLD) == VerifiedSender("grant-a", SCOPE_WRITE)
    assert table.authenticate(NEW) is None


def test_an_expired_credential_is_refused() -> None:
    clock = Clock()
    table = IssuedCredentialTable(clock=clock)
    table.add("lnctx-user-a", OLD, SCOPE_WRITE, expires_at=1060.0)
    assert table.authenticate(OLD) == VerifiedSender("lnctx-user-a", SCOPE_WRITE)
    clock.now = 1059.999
    assert table.authenticate(OLD) is not None
    clock.now = 1060.0
    assert table.authenticate(OLD) is None
    assert table.holds("lnctx-user-a")


def test_the_old_credential_passes_inside_the_overlap_and_not_after(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    clock = Clock()
    table = IssuedCredentialTable(clock=clock)
    table.add("lnctx-user-a", OLD, SCOPE_READ, expires_at=1060.0)
    clock.now = 1030.0  # half the window: the daemon renews
    table.renew("lnctx-user-a", NEW, expires_at=1090.0, overlap_seconds=10.0)
    # Both pass inside the overlap, as the same sender.
    assert table.authenticate(OLD) == VerifiedSender("lnctx-user-a", SCOPE_READ)
    assert table.authenticate(NEW) == VerifiedSender("lnctx-user-a", SCOPE_READ)
    clock.now = 1040.0
    assert table.authenticate(OLD) is None
    assert table.authenticate(NEW) == VerifiedSender("lnctx-user-a", SCOPE_READ)
    clock.now = 1090.0
    assert table.authenticate(NEW) is None
    texts: List[str] = [record.getMessage() for record in caplog.records]
    assert texts and all(OLD not in text and NEW not in text for text in texts)


def test_the_overlap_never_runs_past_the_old_credentials_own_expiry() -> None:
    clock = Clock()
    table = IssuedCredentialTable(clock=clock)
    table.add("lnctx-user-a", OLD, SCOPE_WRITE, expires_at=1060.0)
    clock.now = 1055.0
    table.renew("lnctx-user-a", NEW, expires_at=1120.0, overlap_seconds=30.0)
    clock.now = 1060.0
    assert table.authenticate(OLD) is None
    assert table.authenticate(NEW) is not None


def test_a_token_two_renewals_old_is_no_longer_accepted() -> None:
    clock = Clock()
    table = IssuedCredentialTable(clock=clock)
    table.add("lnctx-user-a", OLD, SCOPE_WRITE, expires_at=2000.0)
    table.renew("lnctx-user-a", NEW, expires_at=2000.0, overlap_seconds=500.0)
    table.renew("lnctx-user-a", NEWER, expires_at=2000.0, overlap_seconds=500.0)
    assert table.authenticate(OLD) is None
    assert table.authenticate(NEW) is not None and table.authenticate(NEWER) is not None


def test_withdrawal_stops_every_token_of_the_ref_at_once() -> None:
    clock = Clock()
    table = IssuedCredentialTable(clock=clock)
    table.add("lnctx-user-a", OLD, SCOPE_WRITE, expires_at=2000.0)
    table.renew("lnctx-user-a", NEW, expires_at=2000.0, overlap_seconds=500.0)
    assert table.remove("lnctx-user-a")
    assert table.authenticate(OLD) is None and table.authenticate(NEW) is None
    with pytest.raises(ValueError):
        table.renew("lnctx-user-a", NEWER, expires_at=3000.0, overlap_seconds=0.0)


def test_a_renewal_refuses_a_repeated_token_a_negative_overlap_and_an_unknown_ref() -> None:
    table = IssuedCredentialTable(clock=Clock())
    table.add("lnctx-user-a", OLD, SCOPE_WRITE, expires_at=2000.0)
    table.add("lnctx-user-b", NEW, SCOPE_WRITE)
    with pytest.raises(ValueError):
        table.renew("lnctx-user-a", NEW, expires_at=3000.0, overlap_seconds=1.0)
    with pytest.raises(ValueError):
        table.renew("lnctx-user-a", OLD, expires_at=3000.0, overlap_seconds=1.0)
    with pytest.raises(ValueError):
        table.renew("lnctx-user-a", NEWER, expires_at=3000.0, overlap_seconds=-1.0)
    with pytest.raises(ValueError):
        table.renew("lnctx-user-z", NEWER, expires_at=3000.0, overlap_seconds=1.0)
    with pytest.raises(ValueError):
        table.add("lnctx-user-c", NEWER, SCOPE_WRITE, expires_at="soon")  # type: ignore[arg-type]
    assert OLD not in repr(table) and NEW not in repr(table)
