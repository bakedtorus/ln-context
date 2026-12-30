"""A short runtime home, and a project with real MCP server processes, for tests of the direct store owner.

A direct store's owner process puts its socket under the runtime home, and the socket path has to stay under the
platform's bound (104 bytes on macOS); a pytest ``tmp_path`` is too deep for it. :func:`short_runtime_home` makes a
short owner-only directory under the short temporary parent and, when the test ends, ends the owner processes launched
under it (they outlive their servers by design and would otherwise keep their idle time) and removes it.

:func:`owner_stage` stands a project with a direct store, a local fake embedding server and the environment its MCP
servers run in; :class:`Server` is one ``python -m lncontextservice.surface.mcp_server`` process of it. Both take the
interpreter and the source tree to run, so a test of a staged distribution drives its own bundle the same way.

"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional

from short_temp_parent import short_temp_parent  # noqa: E402

from search_settings_stage import stand_search_settings  # noqa: E402

from lncontext.body.corpus_assembly import MEASURED_DIMENSION  # noqa: E402
from lncontext.store.store_qualification import STORE_FILE_NAME  # noqa: E402
from lncontextservice.access.local_owner_ipc import endpoint_for  # noqa: E402

OWNER_MODULE_MARK = "direct_owner_service"
ROOT = Path(__file__).resolve().parents[1]

# The most messages read while waiting for one answer; the others are notifications.
MESSAGES_READ_MAX = 1000


def owners_under(runtime: Path) -> List[int]:
    """The live owner processes whose socket stands under *runtime*, found by their command lines (POSIX ``ps``)."""
    listing = subprocess.run(["ps", "-ww", "-Ao", "pid=,command="], capture_output=True, text=True,
                                 encoding="utf-8").stdout
    return sorted(int(line.split(None, 1)[0]) for line in listing.splitlines()
                  if OWNER_MODULE_MARK in line and str(runtime) in line)


def end_owners(runtime: Path, seconds: float = 10.0) -> List[int]:
    """Ask the owners under *runtime* to end (SIGTERM closes them as their idle end does); the ones still alive."""
    for pid in owners_under(runtime):
        try:
            os.kill(pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
    deadline = time.monotonic() + seconds
    while owners_under(runtime) and time.monotonic() < deadline:
        time.sleep(0.1)
    return owners_under(runtime)


@contextmanager
def short_runtime_home(prefix: str = "lnrt-") -> Iterator[Path]:
    runtime = Path(tempfile.mkdtemp(prefix=prefix, dir=short_temp_parent())).resolve()
    try:
        yield runtime
    finally:
        end_owners(runtime)
        shutil.rmtree(runtime, ignore_errors=True)


def _vector(text: str) -> List[float]:
    """A bag-of-words vector of the measured dimension — deterministic, as the store's index expects."""
    vector = [0.0] * MEASURED_DIMENSION
    for word in text[:900].split():
        vector[int(hashlib.sha256(word.encode("utf-8")).hexdigest()[:8], 16) % MEASURED_DIMENSION] += 1.0
    if not any(vector):
        vector[0] = 1.0
    return vector


class _FakeOllama(BaseHTTPRequestHandler):
    def do_POST(self) -> None:  # noqa: N802
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        texts = body["input"] if isinstance(body["input"], list) else [body["input"]]
        self._answer({"model": body["model"], "embeddings": [_vector(text) for text in texts]})

    def do_GET(self) -> None:  # noqa: N802
        self._answer({"models": []})

    def _answer(self, document: Dict[str, Any]) -> None:
        raw = json.dumps(document).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, *arguments: Any) -> None:
        del arguments


class Stage:
    """A project with a direct store, an environment for its servers and the owner's address."""

    def __init__(self, base: Path, embed_host: str, python: str = sys.executable,
                 source: Path = ROOT / "src") -> None:
        self.base = base
        self.python = python
        self.project = base / "p"
        self.project.mkdir()
        self.runtime = base / "rt"
        profile = base / "profile"
        stand_search_settings(profile, embed_host)
        self.environment = {key: value for key, value in os.environ.items()
                            if not key.startswith("LN_CONTEXT")}
        self.environment.update({
            "PYTHONPATH": str(source), "LN_CONTEXT_PROFILE_HOME": str(profile),
            "LN_CONTEXT_CACHE_HOME": str(base / "cache"), "LN_CONTEXT_RUNTIME_HOME": str(self.runtime),
        })
        made = subprocess.run([python, "-m", "lninstaller", "project"], cwd=self.project, env=self.environment,
                              capture_output=True, text=True, timeout=120, encoding="utf-8")
        self.store = self.project / ".ln_context"
        assert (self.store / STORE_FILE_NAME).is_file(), made.stdout + made.stderr
        self.endpoint = endpoint_for(self.store, self.runtime)

    def owners(self) -> List[int]:
        """The live owner processes of this store, found by their socket argument."""
        listing = subprocess.run(["ps", "-ww", "-Ao", "pid=,command="], capture_output=True, text=True,
                                 encoding="utf-8").stdout
        needle = f"--socket {self.endpoint.address}"
        return sorted(int(line.split(None, 1)[0]) for line in listing.splitlines()
                      if "direct_owner_service" in line and needle in line)

    def wait_owners(self, count: int, seconds: float = 20.0) -> List[int]:
        deadline = time.monotonic() + seconds
        found = self.owners()
        while len(found) != count and time.monotonic() < deadline:
            time.sleep(0.1)
            found = self.owners()
        return found


class Server:
    """One MCP server process of the stage's project."""

    def __init__(self, stage: Stage, name: str) -> None:
        self.name = name
        self._ids = 0
        self.log = stage.base / f"{name}.log"
        self.process = subprocess.Popen([stage.python, "-m", "lncontextservice.surface.mcp_server"],
                                        cwd=stage.project, env=stage.environment, text=True,
                                        stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                        stderr=self.log.open("w", encoding="utf-8"), encoding="utf-8")

    def rpc(self, method: str, params: Dict[str, Any]) -> Dict[str, Any]:
        self._ids += 1
        identity = self._ids
        assert self.process.stdin is not None and self.process.stdout is not None
        self.process.stdin.write(json.dumps({"jsonrpc": "2.0", "id": identity, "method": method, "params": params}) + "\n")
        self.process.stdin.flush()
        for _ in range(MESSAGES_READ_MAX):
            line = self.process.stdout.readline()
            assert line, f"{self.name} ended: {self.log.read_text(encoding='utf-8')[-3000:]}"
            message = json.loads(line)
            if message.get("id") == identity:
                return message
        raise AssertionError(f"{self.name} sent {MESSAGES_READ_MAX} messages and no answer to {method}")

    def initialize(self) -> None:
        answered = self.rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                           "clientInfo": {"name": self.name, "version": "0"}})
        assert answered["result"]["serverInfo"]["name"] == "ln_context", answered

    def tool(self, name: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
        answered = self.rpc("tools/call", {"name": name, "arguments": arguments})
        assert "result" in answered, answered
        payload: Dict[str, Any] = json.loads(answered["result"]["content"][0]["text"])
        assert "StoreAlreadyOwned" not in json.dumps(payload), payload
        return payload

    def write_generation(self, label: str) -> int:
        roles = self.tool("declare_roles", {"role_names": ["designer"]})
        assert roles["ok"], roles
        drafted = self.tool("create_draft", {"summary_text": f"{label} 세대", "body_text": f"{label}가 쓴 세대",
                                             "stage_name": "generation", "parent_no": 0})
        assert drafted["ok"], drafted
        arguments = dict(drafted["result"]["commit_calls"]["commit_draft"]["arguments"])
        committed = self.tool("commit_draft", arguments)
        assert committed["ok"], committed
        return int(committed["result"]["node_no"])

    def read(self, numbers: List[int]) -> List[str]:
        answered = self.tool("get_nodes", {"node_nos": numbers})
        assert answered["ok"], answered
        return [entry["kind_tag"] for entry in answered["result"]["entries"]]

    def end(self) -> int:
        assert self.process.stdin is not None
        self.process.stdin.close()
        return self.process.wait(timeout=60)


@contextmanager
def owner_stage(python: str = sys.executable, source: Optional[Path] = None) -> Iterator[Stage]:
    """A project with a direct store under a short base directory, its fake embedding server running; on the way out
    the owners its servers launched are ended and the directory removed."""
    server = ThreadingHTTPServer(("127.0.0.1", 0), _FakeOllama)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = Path(tempfile.mkdtemp(prefix="lndo-", dir=short_temp_parent())).resolve()
    try:
        yield Stage(base, f"http://127.0.0.1:{server.server_address[1]}", python, source or ROOT / "src")
    finally:
        end_owners(base / "rt")  # owners launched by servers keep their default idle time: end them here
        server.shutdown()
        server.server_close()
        shutil.rmtree(base, ignore_errors=True)


__all__ = ["Server", "Stage", "end_owners", "owner_stage", "owners_under", "short_runtime_home"]
