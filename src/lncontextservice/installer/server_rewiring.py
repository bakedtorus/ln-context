"""Explicit relocation of recognised direct Python MCP wiring; preserve user options."""

from __future__ import annotations

import copy
import json
import re
import tomllib
from collections.abc import Mapping
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any

from lncontextservice.installer.wiring_intent import SERVER_ARGUMENTS, WiringIntent


def _absolute(value: str) -> bool:
    return PureWindowsPath(value).is_absolute() or PurePosixPath(value).is_absolute()


def relocated_entry(
    found: Any,
    intent: WiringIntent,
    *,
    claude: bool = False,
) -> dict[str, Any] | None:
    """--rewire authorises relocation, never wrappers or custom arguments."""
    if not isinstance(found, dict):
        return None
    command, env = found.get("command"), found.get("env")
    if not isinstance(command, str) or not _absolute(command):
        return None
    if not re.fullmatch(
        r"python(?:\d+(?:\.\d+)*)?(?:\.exe)?",
        PureWindowsPath(command).name,
        re.IGNORECASE,
    ):
        return None
    if found.get("args") != list(SERVER_ARGUMENTS):
        return None
    if "url" in found or found.get("type", "stdio") != "stdio":
        return None
    if not isinstance(env, dict) or not all(
        isinstance(k, str) and isinstance(v, str) for k, v in env.items()
    ):
        return None
    source = env.get("PYTHONPATH")
    if not isinstance(source, str) or not _absolute(source):
        return None
    if ";" in source or (not PureWindowsPath(source).is_absolute() and ":" in source):
        return None
    updated = copy.deepcopy(found)
    target = intent.environment() if claude else intent.codex_environment()
    updated["command"] = intent.locations.interpreter
    updated["env"]["PYTHONPATH"] = target["PYTHONPATH"]
    # Only recognised machine defaults are migrated. Custom caches stay intact.
    cache = env.get("PYTHONPYCACHEPREFIX")
    if (
        cache is None
        or Path(cache) == Path(intent.bytecode_cache)
    ) and "PYTHONPYCACHEPREFIX" in target:
        updated["env"]["PYTHONPYCACHEPREFIX"] = target["PYTHONPYCACHEPREFIX"]
    for key, value in target.items():
        updated["env"].setdefault(key, value)
    return updated


def relocate_toml(raw: str, entry: Mapping[str, Any]) -> str:
    """Patch conventional Codex string assignments; verify the entire parsed result.

    `codex mcp add` drops server options it cannot express. Unsupported TOML
    layouts fail closed instead of serialising or resetting the user's document.
    Diagnostic messages never include user environment values.
    """
    original = tomllib.loads(raw)
    found = original["mcp_servers"]["ln-context"]
    changes: dict[str, dict[str, Any]] = {"server": {}, "env": {}}
    if entry["command"] != found["command"]:
        changes["server"]["command"] = entry["command"]
    if entry.get("args") != found.get("args"):
        # A JSON array of strings is also a TOML array; the whole-document check below confirms the parse.
        changes["server"]["args"] = entry["args"]
    for key, value in entry["env"].items():
        if found["env"].get(key) != value:
            changes["env"][key] = value
    lines = raw.splitlines(keepends=True)
    section = ""
    positions: dict[str, int] = {}
    newline = "\r\n" if "\r\n" in raw else "\n"
    for index, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith("["):
            section = ""
            try:
                header = tomllib.loads(stripped + "\n__rewire_probe__ = true\n")
                node = header.get("mcp_servers", {}).get("ln-context", {})
                if node.get("__rewire_probe__") is True:
                    section = "server"
                elif node.get("env", {}).get("__rewire_probe__") is True:
                    section = "env"
            except (ValueError, AttributeError):
                pass
            if section:
                positions[section] = index + 1
        if not section:
            continue
        for key in list(changes[section]):
            if re.match(r"^\s*" + re.escape(key) + r"\s*=", line):
                lines[index] = (
                    key + " = " + json.dumps(changes[section].pop(key), ensure_ascii=False) + newline
                )
    ordered = sorted(
        changes.items(), key=lambda pair: positions.get(pair[0], -1), reverse=True
    )
    for section, pending in ordered:
        if pending and section not in positions:
            raise ValueError("unsupported MCP table layout; configuration unchanged")
        if pending:
            lines[positions[section] : positions[section]] = [
                key + " = " + json.dumps(value, ensure_ascii=False) + newline
                for key, value in pending.items()
            ]
    candidate = "".join(lines)
    expected = copy.deepcopy(original)
    expected["mcp_servers"]["ln-context"] = dict(entry)
    if tomllib.loads(candidate) != expected:
        raise ValueError(
            "MCP relocation would change other settings; configuration unchanged"
        )
    return candidate
