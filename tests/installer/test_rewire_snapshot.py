"""Reviewer edge — _rewire decodes the byte snapshot it read, line endings untouched.

The rewire uses config_reading.decode_config_bytes and not read_config_text, because a second read opens a new race and
Path.read_text turns CRLF into LF, so a person's CRLF config.toml would be written back as LF. test_rewiring.py's CRLF
case compares the parsed TOML only; this test pins the bytes: every line the rewire leaves still ends in CRLF.
"""

from __future__ import annotations

import json
from pathlib import Path

from lncontextservice.installer.codex_wiring import install_codex
from lninstallbase.locations import InstallerLocations
from lncontextservice.installer.wiring_intent import WiringIntent


def _intent(root: Path, label: str) -> WiringIntent:
    source = root / label / "src"
    source.mkdir(parents=True, exist_ok=True)
    (source.parent / "pyproject.toml").write_text('[project]\nname = "lncontext"\n', encoding="utf-8")
    return WiringIntent(InstallerLocations(r"C:\Python\python.exe", str(source)), windows_flag=True,
                        bytecode_cache=str(root / "local cache"))


def _toml(entry: dict) -> str:
    text = '# keep this comment\nmodel = "user-model"\n[mcp_servers.ln-context]\n'
    text += "".join(f"{key} = {json.dumps(value)}\n" for key, value in entry.items() if key != "env")
    text += "[mcp_servers.ln-context.env]\n"
    text += "".join(f"{key} = {json.dumps(value)}\n" for key, value in entry["env"].items())
    return text


def test_a_crlf_config_keeps_its_crlf_line_endings_through_a_rewire(tmp_path: Path) -> None:
    old, new = _intent(tmp_path, "old release"), _intent(tmp_path, "new release")
    path = tmp_path / "config.toml"
    path.write_bytes(_toml(old.codex_entry()).replace("\n", "\r\n").encode("utf-8"))
    assert install_codex(path, new, "fake-codex", rewire=True).state == "wrote"
    after = path.read_bytes()
    assert new.locations.source_root.encode("utf-8").replace(b"\\", b"\\\\") in after or \
        new.locations.source_root.encode("utf-8") in after, after
    assert b"# keep this comment\r\n" in after, after
    assert after.count(b"\n") == after.count(b"\r\n"), after
