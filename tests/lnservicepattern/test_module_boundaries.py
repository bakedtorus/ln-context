"""The pattern package's detach boundaries, seen in fresh interpreters through ``sys.modules``.

* importing the client side loads no server side: no ``http.server``, no listener, mount, seam, interaction, engine
  or server-side answer module, and none of lnmpmc's broker, claims or retention;
* a host that mounts a request-reply-only service and answers a call loads no durable message engine, no reply
  ledger and no lnmpmc broker;
* the package head imports no submodule.

Each case runs in its own ``python -c`` so modules other tests loaded do not count.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path

SRC = Path(__file__).resolve().parents[2] / "src"
HERE = Path(__file__).resolve().parent

SERVER_SIDE = (
    "http.server",
    "lnservicepattern.door_answer",
    "lnservicepattern.durable_message_engine",
    "lnservicepattern.durable_reply_ledger",
    "lnservicepattern.interaction_seam",
    "lnservicepattern.local_socket_listener",
    "lnservicepattern.request_reply_interaction",
    "lnservicepattern.service_mount",
    "lnmpmc.broker",
    "lnmpmc.claims",
    "lnmpmc.retention",
)


def _loaded_after(code: str) -> set[str]:
    script = textwrap.dedent(code) + "\nimport json, sys\nprint(json.dumps(sorted(sys.modules)))\n"
    run = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, timeout=60,
                         env=dict(os.environ, PYTHONPATH=os.pathsep.join([str(SRC), str(HERE)])), check=False, encoding="utf-8")
    assert run.returncode == 0, run.stderr
    return set(json.loads(run.stdout.strip().splitlines()[-1]))


def test_the_client_side_loads_no_server_side() -> None:
    loaded = _loaded_after("import lnservicepattern.service_client")
    assert "lnservicepattern.service_client" in loaded and "lnservicepattern.service_wire" in loaded
    assert "lnmpmc.backoff" in loaded
    assert not loaded & set(SERVER_SIDE), sorted(loaded & set(SERVER_SIDE))


def test_a_request_reply_host_loads_no_durable_engine() -> None:
    loaded = _loaded_after("""
        import shutil, sys, tempfile
        from pathlib import Path
        from lnservicepattern.credential_table import SCOPE_READ, CredentialTable
        from lnservicepattern.local_service_host import LocalServiceHost
        from lnservicepattern.service_client import ServiceClient
        from lnservicepattern.service_definition import ServiceDefinition
        from lnservicepattern.service_settings import (
            INGRESS_LOCAL_SOCKET, INTERACTION_REQUEST_REPLY, DoorSettings, IngressSettings, ServiceSettings)
        root = Path(tempfile.mkdtemp(prefix="lnsp-", dir=None if sys.platform == "win32" else "/tmp")).resolve()
        root.chmod(0o700)
        token = "reader-token-0123456789abcdef"
        ingress = IngressSettings(INGRESS_LOCAL_SOCKET, "rr", socket_path=root / "s.sock")
        settings = ServiceSettings("rr", ingress, CredentialTable({"reader": (token, SCOPE_READ)}),
                                   (DoorSettings("echo", SCOPE_READ, INTERACTION_REQUEST_REPLY),))
        host = LocalServiceHost()
        host.mount(ServiceDefinition(settings, request_reply_handlers={"echo": lambda sender, p: p}),
                   previous_owner_fenced=True)
        try:
            assert ServiceClient(ingress, token, request_timeout_seconds=10.0).call("echo", 7) == 7
        finally:
            host.drain(grace_seconds=5.0)
            shutil.rmtree(root, ignore_errors=True)
    """)
    assert "lnservicepattern.request_reply_interaction" in loaded
    durable = {"lnservicepattern.durable_message_engine", "lnservicepattern.durable_reply_ledger", "lnmpmc.broker",
               "lnmpmc.claims"}
    assert not loaded & durable, sorted(loaded & durable)


def test_the_package_head_imports_no_submodule() -> None:
    loaded = _loaded_after("import lnservicepattern")
    assert not {name for name in loaded if name.startswith("lnservicepattern.")}
