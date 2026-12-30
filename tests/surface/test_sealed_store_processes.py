"""Real processes at a sealed store: the MCP server answers at once with the refusal and the project command exits 1.

No owner process is launched for such a store, so nothing is launched again and again, and no file of it changes.
"""

from __future__ import annotations

import sqlite3
import subprocess
import time
from pathlib import Path
from typing import Dict

import pytest
from direct_owner_stage import Server, owner_stage

from lncontext.store.sealed_store import REVISION_TEXT_TABLE_NAME
from lncontext.store.store_qualification import STORE_FILE_NAME

pytestmark = pytest.mark.environment("posix", reason="the owner processes are found by their command lines")

# Starting the interpreter is most of it; an owner that is launched and asked again takes up to 60 seconds.
ANSWER_SECONDS = 15.0


def _held(store: Path) -> Dict[str, bytes]:
    return {one.relative_to(store).as_posix(): one.read_bytes() for one in store.rglob("*") if one.is_file()}


def test_a_sealed_store_is_refused_at_once_and_stays_as_it_is() -> None:
    with owner_stage() as stage:
        sealing = sqlite3.connect(stage.store / STORE_FILE_NAME)
        sealing.execute(f"CREATE TABLE {REVISION_TEXT_TABLE_NAME} (row_no INTEGER PRIMARY KEY, sealed BLOB)")
        sealing.commit()
        sealing.close()
        before = _held(stage.store)

        started = time.monotonic()
        server = Server(stage, "sealed")
        try:
            server.initialize()
            answers = [server.tool("get_nodes", {"node_nos": [1]}), server.tool("get_subtree", {})]
            took = time.monotonic() - started
            for answered in answers:
                assert not answered["ok"], answered
                said = str(answered)
                assert "external_store" in said and "keeps its revision text sealed" in said
                assert "work with the ln-context edition that sealed it" in said
            assert took < ANSWER_SECONDS, f"the refusal took {took:.1f}s"
            assert server.end() == 0
        finally:
            if server.process.poll() is None:
                server.process.kill()
                server.process.wait(timeout=30)
        assert stage.owners() == []
        assert "launching one" not in server.log.read_text(encoding="utf-8")
        assert not stage.endpoint.log_path.exists()

        project = subprocess.run([stage.python, "-m", "lninstaller", "project"], cwd=stage.project,
                                 env=stage.environment, capture_output=True, text=True, timeout=120, encoding="utf-8")
        said = " ".join((project.stdout + project.stderr).split())
        assert project.returncode == 1, said
        assert "keeps its revision text sealed" in said and "move" in said
        assert _held(stage.store) == before
