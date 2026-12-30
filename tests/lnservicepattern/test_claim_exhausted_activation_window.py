"""Reviewer reproduction of the design — the window between the next owner's activation and its first claim.

``test_recorded_reply_review.test_a_claim_exhausted_message_of_a_door_the_next_host_dropped_stays_a_dead_letter_without_a_reply``
waits until ``mpmc_delivery`` is no longer ``[('claimed',)]`` and then asserts ``[('dead_letter',)]``. The next host's
processing thread activates its owner in one transaction (``DeliveryQueue.activate_owner`` turns the previous
generation's ``claimed`` delivery back to ``queued``) and only in its next transaction (``claim_next``) moves the
claim-exhausted delivery to ``dead_letter``. A read between the two sees ``queued``.

The order is forced here, not raced: the first engine holds its claim inside a handler, the ledger is
copied while that claim stands (a previous owner that stopped mid-claim), and the second engine's first
``claim_next`` waits on an event until the test has read the ledger. No SIGKILL and no repeated runs.
"""

from __future__ import annotations

import sqlite3
import threading
import time
from contextlib import closing
from pathlib import Path
from typing import Any

import pytest
from lnservicepattern_test_service import durable_settings

from lnmpmc import DeliveryQueue
from lnservicepattern.credential_table import SCOPE_WRITE, VerifiedSender
from lnservicepattern.durable_message_engine import DurableMessageEngine
from lnservicepattern.service_definition import DurableMessage, DurableReply


def _states(ledger: Path) -> list[tuple[str]]:
    with closing(sqlite3.connect(ledger)) as db:
        return db.execute("SELECT state FROM mpmc_delivery").fetchall()


def _ledger_with_a_stranded_claim(short_root: Path) -> Path:
    """A ledger whose only delivery is ``claimed`` with its one attempt spent, by an owner that is gone."""
    ledger = short_root / "first.db"
    entered, release = threading.Event(), threading.Event()

    def hold(message: DurableMessage) -> DurableReply:
        entered.set()
        assert release.wait(30)
        return DurableReply({"held": message.request_id})

    engine = DurableMessageEngine("svc", durable_settings(ledger, max_attempts=1, reply_wait=0.5),
                                  {"hold": hold}, {"hold": lambda key: None})
    engine.start(previous_owner_fenced=True)
    sender = threading.Thread(target=lambda: engine.submit(VerifiedSender("writer", SCOPE_WRITE), "hold",
                                                           "window-key", time.time(), "x"))
    snapshot = short_root / "next.db"
    try:
        sender.start()
        assert entered.wait(30), "the first engine never claimed the message"
        assert _states(ledger) == [("claimed",)]
        with closing(sqlite3.connect(ledger)) as db:
            db.execute("VACUUM INTO ?", (str(snapshot),))
    finally:
        release.set()
        sender.join(30)
        engine.stop()
    assert _states(snapshot) == [("claimed",)]
    with closing(sqlite3.connect(snapshot)) as db:
        assert db.execute("SELECT attempts FROM mpmc_delivery").fetchone()[0] == 1
    return snapshot


def test_a_read_between_owner_activation_and_the_first_claim_sees_queued_not_dead_letter(
        short_root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ledger = _ledger_with_a_stranded_claim(short_root)
    original = DeliveryQueue.claim_next
    gate_entered, gate_open = threading.Event(), threading.Event()
    calls: list[int] = []

    def gated_claim_next(self: DeliveryQueue, *args: Any, **kwargs: Any) -> Any:
        if not calls:
            calls.append(1)
            gate_entered.set()
            assert gate_open.wait(30), "the test never opened the gate"
        return original(self, *args, **kwargs)

    monkeypatch.setattr(DeliveryQueue, "claim_next", gated_claim_next)
    # The next host's definition has no «hold» door: the dead letter stays without a reply.
    engine = DurableMessageEngine("svc", durable_settings(ledger, max_attempts=1, reply_wait=0.5), {}, {})
    engine.start(previous_owner_fenced=True)
    try:
        assert gate_entered.wait(30), "the processing thread never reached its first claim"
        # The owner activation has committed; the first claim has not run. This is the wait loop, verbatim.
        deadline = time.monotonic() + 30
        iterations = 0
        while time.monotonic() < deadline:
            iterations += 1
            if _states(ledger) != [("claimed",)]:
                break
            time.sleep(0.05)
        assert iterations == 1, "the «not claimed» condition is already true at the first read"
        observed = _states(ledger)
        assert observed == [("queued",)], observed  # an assertion of «== [('dead_letter',)]» would fail here
        # A wait that ends only on an end state is not satisfied in this window.
        assert observed[0][0] in ("claimed", "queued")
        gate_open.set()
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline and _states(ledger)[0][0] in ("claimed", "queued"):
            time.sleep(0.05)
        # The product's end state: a dead letter, body kept, no reply.
        assert _states(ledger) == [("dead_letter",)]
        with closing(sqlite3.connect(ledger)) as db:
            assert db.execute("SELECT payload IS NULL FROM mpmc_message").fetchall() == [(0,)]
            assert db.execute("SELECT COUNT(*) FROM lnservice_durable_reply").fetchone()[0] == 0
    finally:
        gate_open.set()
        engine.stop()
