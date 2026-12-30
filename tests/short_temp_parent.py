"""The short temporary parent the tests put runtime homes under, so that a Unix socket path stays in its bound."""

from __future__ import annotations

import os
import tempfile


def short_temp_parent() -> str:
    """``/tmp`` on POSIX, where ``TMPDIR`` can be too long for a socket path; the system's own place on Windows."""
    return "/tmp" if os.name == "posix" else tempfile.gettempdir()
