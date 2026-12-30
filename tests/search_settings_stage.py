"""search_settings_stage — a test's search settings file in a profile home of its own.

The MCP server, the owner process and the installer read the search addresses from ``search_settings.json`` in the
profile home the process's environment selects. A test that starts one of them stands that file here instead of the
retired ``LN_CONTEXT_EMBED_HOST``: :func:`stand_search_settings` writes it and answers the profile home's root;
:func:`profile_home_environment` gives the one environment name that selects it, for a child process.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, Optional

from lncontextservice.search_settings import SEARCH_SETTINGS_FILE_NAME
from lncontextservice.surface.server_environment import ENV_PROFILE_HOME


def stand_search_settings(profile_home: Path, embed_host: Optional[str] = "http://127.0.0.1:1",
                          rerank_host: Optional[str] = None, managed_ollama_directory: Optional[str] = None) -> Path:
    """Write ``search_settings.json`` in *profile_home* with the given keys (``None`` leaves a key out)."""
    values = {key: value for key, value in (("embed_host", embed_host), ("rerank_host", rerank_host),
                                            ("managed_ollama_directory", managed_ollama_directory))
              if value is not None}
    profile_home.mkdir(parents=True, exist_ok=True)
    (profile_home / SEARCH_SETTINGS_FILE_NAME).write_text(json.dumps(values, indent=2) + "\n", encoding="utf-8")
    return profile_home


def profile_home_environment(profile_home: Path) -> Dict[str, str]:
    """The environment entry that makes a process read *profile_home*."""
    return {ENV_PROFILE_HOME: str(profile_home)}


__all__ = ["profile_home_environment", "stand_search_settings"]
