"""Codex deployment input — the CLI path; the configuration home is :func:`~lninstallbase.host_places.configuration_home`.

Codex reads its settings from ``CODEX_HOME`` when that is set, so the global
installer must write ``config.toml`` and ``hooks.json`` there, not under the
user's ``~/.codex``. This module never reads the process environment: the
installer's cli boundary reads it once through
:func:`~lncontextservice.surface.server_environment.process_environment` and passes
the mapping in.
"""

from __future__ import annotations

import os
from pathlib import Path
import shutil

from lncontextservice.installer.codex_wiring import CODEX_EXECUTABLE


def find_executable(explicit: str | None = None) -> str | None:
    """The Codex CLI — an explicit absolute path, or a PATH search when none is given."""
    if explicit is None:
        return shutil.which(CODEX_EXECUTABLE)
    path = Path(explicit).expanduser()
    if not path.is_absolute() or not path.is_file():
        raise ValueError("--codex-executable must name an existing absolute CLI path")
    if os.name == "nt" and path.suffix.lower() != ".exe":
        raise ValueError("Use the native codex.exe for --codex-executable on Windows")
    return str(path)
