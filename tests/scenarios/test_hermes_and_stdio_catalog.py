"""Hermes' directory loader and the stdio process expose the same tools."""
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys

from host_stage import FakeHostContext
from search_settings_stage import stand_search_settings


def test_the_directory_plugin_and_stdio_advertise_the_same_catalog(tmp_path):
    root = Path(__file__).resolve().parents[2]
    host = FakeHostContext()
    runpy.run_path(str(root / "__init__.py"))["register"](host)
    environment = {k: v for k, v in os.environ.items() if not k.startswith("LN_CONTEXT")}
    environment.update(HOME=str(tmp_path), LN_CONTEXT_PROFILE_HOME=str(stand_search_settings(tmp_path / "profile")))
    environment["PYTHONPATH"] = os.pathsep.join([str(root / "src"), environment.get("PYTHONPATH", "")])
    answer = subprocess.run(
        [sys.executable, "-m", "lncontextservice.surface.mcp_server"],
        input=json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}) + "\n",
        text=True, encoding="utf-8", cwd=tmp_path, capture_output=True, env=environment, timeout=30, check=False,
    )
    assert answer.returncode == 0, answer.stderr
    tools = json.loads(answer.stdout)["result"]["tools"]
    names = {tool["name"] for tool in tools}
    assert "retrieve_nodes" in names
    assert names == {tool["name"] for tool in host.tools}
