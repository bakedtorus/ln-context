"""A host process for the crash-window tests: mounts the test service on a local socket and waits to be killed.

``python durable_service_child.py <socket> <ledger> <effects> <mode>`` where mode is

* ``normal`` — serve until stdin closes;
* ``kill_after_effect`` — the durable handler commits its effect and the process sends itself SIGKILL before the
  pattern records the reply;
* ``kill_after_reply`` — the pattern records the reply and the process sends itself SIGKILL at the acknowledgement.

The kills are real (``os.kill(os.getpid, SIGKILL)``): no ``finally``, no atexit, no socket cleanup runs. The
process prints one JSON line ``{"ready": true, "pid": ...}`` once the service is mounted. Test support only.
"""

from __future__ import annotations

import json
import logging
import os
import signal
import sys
from pathlib import Path
from typing import Any

from lnservicepattern_test_service import ServiceBodyUnderTest, local_ingress

import lnmpmc
from lnservicepattern.local_service_host import LocalServiceHost
from lnservicepattern.service_definition import DurableMessage


def _kill_self(where: str) -> None:
    print(json.dumps({"killing": where}), flush=True)
    os.kill(os.getpid(), signal.SIGTERM if os.name == "nt" else signal.SIGKILL)


def main() -> None:
    socket_path, ledger, effects, mode = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3]), sys.argv[4]
    logging.basicConfig(level=logging.INFO, stream=sys.stderr)
    body = ServiceBodyUnderTest(effects)
    if mode == "kill_after_effect":
        def after_effect(message: DurableMessage) -> None:
            _kill_self(f"after_effect {message.message_key}")
        body.after_effect = after_effect  # type: ignore[method-assign]
    elif mode == "kill_after_reply":
        def acknowledge(self: Any, tx: Any, claim: Any) -> None:
            _kill_self(f"before_ack {claim.delivery_id}")
        lnmpmc.DeliveryQueue.acknowledge = acknowledge  # type: ignore[method-assign]
    elif mode != "normal":
        raise SystemExit(f"unknown mode {mode}")
    host = LocalServiceHost()
    # This process is the only host of the ledger; the previous one was killed and reaped by the test.
    host.mount(body.definition("svc", local_ingress(socket_path), ledger, reply_wait=1.0), previous_owner_fenced=True)
    print(json.dumps({"ready": True, "pid": os.getpid()}), flush=True)
    sys.stdin.read()
    host.drain(grace_seconds=5.0)


if __name__ == "__main__":
    main()
