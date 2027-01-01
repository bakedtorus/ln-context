"""Install the user MCP entry and named hook definition the Antigravity app, CLI and IDE share."""

import json
import os
from pathlib import Path
from stat import S_IMODE
from typing import Any

from lncontextservice.hooks import antigravity
from lncontextservice.hooks.agy_response_spool import (
    PRE_INVOCATION_ABSENT,
    PRE_INVOCATION_UNRECOGNIZED,
    PRE_INVOCATION_WIRED,
)
from lncontextservice.hooks.post_tool_budget import HOST_TIMEOUT_SECONDS
from lncontextservice.installer.claude_wiring import BACKUP_INFIX, SERVERS_KEY
from lncontextservice.installer.server_rewiring import relocated_entry
from lncontextservice.installer.wiring_intent import WiringIntent
from lninstallbase.config_reading import decode_config_bytes, parse_json_config
from lninstallbase.host_places import SERVER_KEY
from lninstallbase.install_outcome import InstallOutcome
from lnportableio.binary_file import open_binary_descriptor
from lnportableio.file_lock import exclusive_file_lock
from lnportableio.preserved_text import encode_in_line_ending, line_ending_of
from lnportableio.replacing_file import replace_bytes, DURABILITY_NONE

MCP_WHERE = "Antigravity MCP"
HOOK_WHERE = "Antigravity hooks"
MCP_FILE = "mcp_config.json"
HOOK_FILE = "hooks.json"
# Each product makes its own directory under ~/.gemini when it first runs; all of them read ~/.gemini/config.
PRODUCT_DIRECTORIES = ("antigravity", "antigravity-cli", "antigravity-ide")
PRE_INVOCATION_EVENT = "PreInvocation"
PREVIOUS_HOOK_EVENTS = ("SessionStart", "PreToolUse", "PostToolUse", "Stop")


def config_dir(home: Path) -> Path:
    return home / ".gemini" / "config"


def installed(home: Path) -> bool:
    """Whether the Antigravity app, CLI or IDE has run for this user."""
    return any((home / ".gemini" / name).is_dir() for name in PRODUCT_DIRECTORIES)


def _hooks_for(events: tuple[str, ...]) -> dict[str, Any]:
    command = WiringIntent.hook_command_global(antigravity.__name__)
    handler = {"type": "command", "command": command, "timeout": HOST_TIMEOUT_SECONDS}
    return {
        event: [{"matcher": "*", "hooks": [handler]}] if event in ("PreToolUse", "PostToolUse") else [handler]
        for event in events
    }


def hooks() -> dict[str, Any]:
    return _hooks_for(antigravity.EVENTS)


def missing_hooks(document: dict) -> tuple[str, ...]:
    entry = document.get(SERVER_KEY)
    if not isinstance(entry, dict) or entry.get("enabled") is False:
        return antigravity.EVENTS
    expected = hooks()
    missing = []
    for event, groups in expected.items():
        rows = entry.get(event)
        if not isinstance(rows, list):
            missing.append(event)
            continue
        command = groups[0].get("command")
        if command:
            present = any(isinstance(row, dict) and row.get("command") == command for row in rows)
        else:
            command = groups[0]["hooks"][0]["command"]
            present = any(isinstance(row, dict) and row.get("matcher", "") in ("", "*")
                          and isinstance(row.get("hooks"), list)
                          and any(isinstance(h, dict) and h.get("command") == command for h in row["hooks"])
                          for row in rows)
        if not present:
            missing.append(event)
    return tuple(missing)


def pre_invocation_state(document: dict) -> str:
    """What our entry of a readable *document* says of ``PreInvocation``: our command stands, a command
    this check does not know stands, or none does. An entry switched off holds none."""
    entry = document.get(SERVER_KEY)
    rows = entry.get(PRE_INVOCATION_EVENT) if isinstance(entry, dict) and entry.get("enabled") is not False else None
    handlers = [
        handler
        for row in (rows if isinstance(rows, list) else ()) if isinstance(row, dict)
        for handler in (row, *(row["hooks"] if isinstance(row.get("hooks"), list) else ()))
    ]
    if not any(isinstance(one, dict) and isinstance(one.get("command"), str) and one["command"].strip()
               for one in handlers):
        return PRE_INVOCATION_ABSENT
    return PRE_INVOCATION_UNRECOGNIZED if PRE_INVOCATION_EVENT in missing_hooks(document) else PRE_INVOCATION_WIRED


def install(home: Path, intent: WiringIntent, stamp: str, *, mcp: bool, rewire: bool = False) -> InstallOutcome:
    where = MCP_WHERE if mcp else HOOK_WHERE
    if not installed(home):
        return InstallOutcome.skipped(where, "start the Antigravity app, CLI (agy) or IDE once, then run the global "
                                             "installer")
    path = config_dir(home) / (MCP_FILE if mcp else HOOK_FILE)
    with exclusive_file_lock(path.with_suffix(".ln-context.lock"), timeout=5):
        original = path.read_bytes() if path.exists() else None
        document = parse_json_config(path, decode_config_bytes(path, original)) if original and original.strip() else {}
        if not isinstance(document, dict):
            raise ValueError(f"{path} must contain a JSON object")
        entries = document.setdefault(SERVERS_KEY, {}) if mcp else document
        if not isinstance(entries, dict):
            raise ValueError(f"{SERVERS_KEY} in {path} must be an object")
        entry = intent.stdio_entry() if mcp else hooks()
        if SERVER_KEY in entries:
            found = entries[SERVER_KEY]
            if mcp and rewire:
                moved = relocated_entry(found, intent, claude=True)
                if moved is not None and "serverUrl" not in found:
                    entry = moved
                elif found != entry:
                    return InstallOutcome.different(where, str(path), cause="unrecognised MCP entry",
                                                    action=f"review {SERVER_KEY} in {path}")
            if found == entry:
                return InstallOutcome.unchanged(where, str(path))
            upgradable_hooks = not mcp and found == _hooks_for(PREVIOUS_HOOK_EVENTS)
            if not (mcp and rewire) and not upgradable_hooks:
                return InstallOutcome.different(where, str(path), cause=f"{SERVER_KEY} is customised",
                                                action=f"review the existing {SERVER_KEY} entry in {path}")
        entries[SERVER_KEY] = entry
        mode = S_IMODE(path.stat().st_mode) if original is not None else 0o600
        data = json.dumps(document, ensure_ascii=False, indent=2)
        if original is None or original.endswith(b"\n"):
            data += "\n"
        encoded = encode_in_line_ending(data, line_ending_of(original or b""))
        if original is not None:
            backup = path.with_name(f"{path.name}{BACKUP_INFIX}{stamp}")
            # The MCP file may contain credentials. Create its backup private from the first byte.
            fd = open_binary_descriptor(backup, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            with os.fdopen(fd, "wb") as out:
                out.write(original)
        replace_bytes(path, encoded, durability=DURABILITY_NONE, mode=mode)
        return InstallOutcome.wrote(where, str(path))
