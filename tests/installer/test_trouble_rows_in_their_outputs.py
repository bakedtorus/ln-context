"""The trouble table of the README gave way to the outputs of the failures themselves.

Each case below makes the failure happen in a stand-in and reads the output that stands in front of the person or the
agent at that moment: the Codex hook step that wrote hook groups says they wait for approval in Codex, a server started
without its embedding address says how the value is set, and a search answered from an index still being filled says
to search again later. A throwaway HOME and directory only.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from lncontext.interface_text import ENGLISH, TEMPLATE_TABLES
from lncontextservice.installer import codex_hook_wiring as cx
from lncontextservice.installer.wiring_intent import WiringIntent
from lncontextservice.search_settings import (EMBED_HOST_KEY, MISSING_EMBED_HOST_ACTION,
                                              SEARCH_SETTINGS_FILE_NAME)
from lninstallbase.install_outcome import STATE_SAME, STATE_WROTE
from lninstallbase.installer_names import help_command
from lninstallbase.locations import InstallerLocations

SOURCE = Path(__file__).resolve().parents[2] / "src"
STAMP = "20261126T000000"


def _intent() -> WiringIntent:
    return WiringIntent(InstallerLocations(interpreter=sys.executable, source_root=str(SOURCE)))


def test_written_codex_hooks_say_they_wait_for_approval_and_unchanged_ones_do_not(tmp_path: Path) -> None:
    path = tmp_path / "hooks.json"
    wrote = cx.install_codex_hooks(path, tmp_path / "config.toml", _intent(), STAMP, "codex")
    assert wrote.state == STATE_WROTE, wrote
    assert cx.APPROVAL_LINE in wrote.detail and "/hooks" in cx.APPROVAL_LINE
    again = cx.install_codex_hooks(path, tmp_path / "config.toml", _intent(), STAMP, "codex")
    assert again.state == STATE_SAME and cx.APPROVAL_LINE not in again.detail


def test_a_server_started_without_its_embedding_address_says_how_the_value_is_set(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    environment = {name: value for name, value in os.environ.items()
                   if name != "PYTHONHOME" and not name.startswith("LN_CONTEXT_")}
    environment.update({"HOME": str(home), "PYTHONPATH": str(SOURCE),
                        "LN_CONTEXT_PROFILE_HOME": str(home / "profile"),
                        "LN_CONTEXT_RUNTIME_HOME": str(home / "runtime")})
    done = subprocess.run([sys.executable, "-m", "lncontextservice.surface.mcp_server"], cwd=str(tmp_path),
                          env=environment, stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", timeout=120,
                          check=False)
    assert done.returncode != 0, done.stderr
    stderr = " ".join(done.stderr.split())
    # the failure names the search settings file of the profile home and the key, not an env name.
    assert f"{EMBED_HOST_KEY} is not set in {home / 'profile' / SEARCH_SETTINGS_FILE_NAME}" in stderr
    assert " ".join(MISSING_EMBED_HOST_ACTION.split()) in stderr
    assert help_command("embedding") in MISSING_EMBED_HOST_ACTION


def test_the_search_descriptions_say_what_an_index_behind_the_newest_means() -> None:
    for tool in ("retrieve_nodes", "create_draft"):
        text = " ".join(TEMPLATE_TABLES[ENGLISH][f"tool.{tool}"].split())
        assert "index_behind_newest (the index is still being filled in the background" in text, tool
        assert "search again later" in text, tool
