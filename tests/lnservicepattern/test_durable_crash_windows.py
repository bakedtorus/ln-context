"""The two crash windows of the durable message pattern, with a real process kill.

A host process mounts the test service and is killed with SIGKILL either right after the handler committed its effect
(before the reply is recorded) or right after the reply was recorded (before the acknowledgement). A second host
process opens the same ledger. The sender keeps the key in memory and sends again across the restart. In both
windows the effect is made once, and the sender — and any later ask with the same key — gets the same reply.
"""

from __future__ import annotations

import json
import os
import selectors
import signal
import sqlite3
import subprocess
import sys
import threading
import time
from contextlib import closing
from pathlib import Path

import pytest
from lnservicepattern_test_service import (
    WRITER_TOKEN,
    ServiceBodyUnderTest,
    local_ingress,
)

from lnmpmc import BackoffBounds
from lnservicepattern.service_client import DurableSendOutcome, ServiceClient
from lnservicepattern.service_wire import DURABLE_REPLIED

HERE = Path(__file__).resolve().parent
CHILD = HERE / "durable_service_child.py"
SRC = HERE.parents[1] / "src"

pytestmark = pytest.mark.environment("posix", reason="SIGKILL and the local socket kind are POSIX here")


def _start(socket_path: Path, ledger: Path, effects: Path, mode: str) -> subprocess.Popen[str]:
    env = dict(os.environ, PYTHONPATH=os.pathsep.join([str(SRC), str(HERE)]))
    process = subprocess.Popen([sys.executable, str(CHILD), str(socket_path), str(ledger), str(effects), mode],
                               env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                               text=True, encoding="utf-8")
    assert _line(process)["ready"] is True
    return process


def _line(process: subprocess.Popen[str]) -> dict[str, object]:
    assert process.stdout is not None
    with selectors.DefaultSelector() as select:
        select.register(process.stdout, selectors.EVENT_READ)
        if not select.select(20):
            raise AssertionError("child printed nothing within 20s")
    line = process.stdout.readline()
    if not line:
        _, error = process.communicate(timeout=5)
        raise AssertionError("child ended without a line:\n" + error[-4000:])
    value = json.loads(line)
    assert isinstance(value, dict)
    return value


def _stop(process: subprocess.Popen[str]) -> None:
    if process.poll() is None:
        assert process.stdin is not None
        process.stdin.close()
        try:
            process.wait(15)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(5)


@pytest.mark.parametrize("mode", ["kill_after_effect", "kill_after_reply"])
def test_crash_window_makes_one_effect_and_the_resent_key_gets_the_same_reply(mode: str, short_root: Path) -> None:
    socket_path, ledger, effects = short_root / "s.sock", short_root / "ledger.db", short_root / "effects.db"
    body = ServiceBodyUnderTest(effects)
    first = _start(socket_path, ledger, effects, mode)
    second: subprocess.Popen[str] | None = None
    client = ServiceClient(local_ingress(socket_path), WRITER_TOKEN, request_timeout_seconds=5.0)
    sent_at = time.time()
    outcomes: list[DurableSendOutcome] = []
    sender = threading.Thread(target=lambda: outcomes.append(client.send_durable(
        "append", "crash", resend=BackoffBounds(0.1, 0.5, 60.0), request_id="crash-key", first_sent_at=sent_at)))
    try:
        sender.start()
        killed = _line(first)
        assert "killing" in killed
        assert first.wait(15) == -signal.SIGKILL
        # The window: the effect is committed; the message is claimed and not acknowledged.
        assert [row[2] for row in body.effects()] == ["crash"]
        with closing(sqlite3.connect(ledger)) as db:
            assert db.execute("SELECT state FROM mpmc_delivery").fetchall() == [("claimed",)]
            replies = db.execute("SELECT COUNT(*) FROM lnservice_durable_reply").fetchone()[0]
        assert replies == (0 if mode == "kill_after_effect" else 1)
        second = _start(socket_path, ledger, effects, "normal")
        sender.join(60)
        assert not sender.is_alive()
        assert len(outcomes) == 1 and outcomes[0].state == DURABLE_REPLIED
        reply = outcomes[0].reply
        assert reply == {"effect_no": 1, "text": "crash", "sender": "writer"}
        # Any later ask with the same key gets the same reply; the effect stays one.
        again = client.send_durable("append", "crash", resend=BackoffBounds(0.1, 0.5, 20.0), request_id="crash-key",
                                    first_sent_at=sent_at)
        assert again.state == DURABLE_REPLIED and again.reply == reply
        assert [row[2] for row in body.effects()] == ["crash"]
        # The restart redelivered the message: the handler ran again and folded the key.
        assert body.handler_calls() == 2
        deadline = time.monotonic() + 10
        for _ in range(1000):
            with closing(sqlite3.connect(ledger)) as db:
                states = db.execute("SELECT state FROM mpmc_delivery").fetchall()
                assert db.execute("SELECT COUNT(*) FROM mpmc_message").fetchone()[0] == 1
            if states == [("acknowledged",)] or time.monotonic() > deadline:
                break
            time.sleep(0.05)
        assert states == [("acknowledged",)]
    finally:
        for process in (first, second):
            if process is not None:
                _stop(process)
