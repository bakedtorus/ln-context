"""host_places — where the agent hosts keep the settings the installers write, gathered in one place.

The installer writes its MCP entry and hooks into the settings of Claude Code, Codex and the other hosts. Those places
and the entry name are host facts, not one step's, so every step reads them here.

This module never reads the process environment: the installer's entry reads it once and passes the mapping in.


Module boundary: standard library only.
"""

from __future__ import annotations

from pathlib import Path
from typing import Mapping

# The name the ln-context MCP entry stands under in both hosts' user settings — apart from any other server.
SERVER_KEY = "ln-context"

# Claude Code's user settings.
CLAUDE_DIRECTORY_NAME = ".claude"
CLAUDE_SETTINGS_NAME = "settings.json"

# Codex reads its settings from CODEX_HOME when that is set, else from ~/.codex.
CODEX_HOME_ENVIRONMENT = "CODEX_HOME"
CODEX_HOME_NAME = ".codex"
CODEX_CONFIG_NAME = "config.toml"
CODEX_HOOKS_NAME = "hooks.json"


def default_claude_settings(home: Path) -> Path:
    """CC 전역 설정의 관례 자리 — 이름은 협상하지 않는다."""
    return home / CLAUDE_DIRECTORY_NAME / CLAUDE_SETTINGS_NAME


def configuration_home(home: Path, environ: Mapping[str, str]) -> Path:
    """The Codex configuration directory — ``CODEX_HOME`` if set, else ``home/.codex``.

    A set value must expand to a non-empty absolute directory; anything else is
    refused rather than silently replaced by the default home.
    """
    value = environ.get(CODEX_HOME_ENVIRONMENT)
    if value is None:
        return home / CODEX_HOME_NAME
    target = Path(value).expanduser()
    if not value.strip() or not target.is_absolute():
        raise ValueError(
            f"{CODEX_HOME_ENVIRONMENT} must be a non-empty absolute directory"
        )
    return target


__all__ = [
    "CLAUDE_DIRECTORY_NAME",
    "CLAUDE_SETTINGS_NAME",
    "CODEX_CONFIG_NAME",
    "CODEX_HOME_ENVIRONMENT",
    "CODEX_HOME_NAME",
    "CODEX_HOOKS_NAME",
    "SERVER_KEY",
    "configuration_home",
    "default_claude_settings",
]
