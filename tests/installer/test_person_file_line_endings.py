"""A person's file the installer edits keeps its own line endings (the design end condition).

The onboarding block appended to a CRLF ``CLAUDE.md``, and the server entry added to a CRLF ``~/.claude.json``, are
written in CRLF; what was there keeps its bytes. LF files stay LF.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

from test_global_wiring import STAMP, _claude_document, _intent  # noqa: E402
from test_project_wiring import _locations  # noqa: E402

from lninstallbase.host_places import SERVER_KEY  # noqa: E402
from lncontextservice.installer.claude_wiring import SERVERS_KEY, install_claude  # noqa: E402
from lninstallbase.install_outcome import STATE_WROTE  # noqa: E402
from lncontextservice.installer.project_wiring import ONBOARDING_SENTINEL, install_project  # noqa: E402


def _only_crlf(data: bytes) -> bool:
    return data.count(b"\n") == data.count(b"\r\n") and b"\r\n" in data


def test_an_onboarding_block_appended_to_a_crlf_document_is_crlf(tmp_path: Path) -> None:
    root = tmp_path / "project"
    root.mkdir()
    mine = "# 내 문서\r\n\r\n사람이 쓴 줄.\r\n".encode("utf-8")
    (root / "CLAUDE.md").write_bytes(mine)
    install_project(root, _locations(tmp_path), make_store=True)
    after = (root / "CLAUDE.md").read_bytes()
    assert after.startswith(mine)
    assert ONBOARDING_SENTINEL.encode("utf-8") in after
    assert _only_crlf(after), after[len(mine):len(mine) + 120]


def test_an_onboarding_block_appended_to_an_lf_document_is_lf(tmp_path: Path) -> None:
    root = tmp_path / "project"
    root.mkdir()
    mine = "# 내 문서\n\n사람이 쓴 줄.\n".encode("utf-8")
    (root / "AGENTS.md").write_bytes(mine)
    install_project(root, _locations(tmp_path), make_store=True)
    after = (root / "AGENTS.md").read_bytes()
    assert after.startswith(mine) and b"\r" not in after


def test_a_crlf_claude_config_stays_crlf_when_the_server_entry_is_added(tmp_path: Path) -> None:
    path = tmp_path / ".claude.json"
    path.write_bytes(json.dumps(_claude_document(), indent=2).replace("\n", "\r\n").encode("utf-8") + b"\r\n")
    intent = _intent()
    outcome = install_claude(path, intent, STAMP)
    assert outcome.state == STATE_WROTE
    after = path.read_bytes()
    assert _only_crlf(after)
    assert json.loads(after)[SERVERS_KEY][SERVER_KEY] == intent.claude_entry()
