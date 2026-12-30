"""windows_short_path — the Windows 8.3 short name of an existing path.

cmd.exe reads a ``.cmd`` file in the console code page, so a launcher must not carry a non-ASCII path. The short
name is another name the system gives the same file or directory, and it is ASCII when the volume makes 8.3
names. :func:`windows_short_path` answers it through ``GetShortPathNameW``, or ``None`` when there is none
(not Windows, the path does not exist, the volume makes no short names, the call fails) — the caller decides
what a missing name means.

Module boundary: standard library only; the caller passes the path and whether to make the
directory first.
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path
from typing import Callable, Optional

logger = logging.getLogger(__name__)

ShortPath = Callable[..., Optional[str]]


def windows_short_path(path: str, *, make_directory: bool = False) -> Optional[str]:
    """The short name of *path*, or ``None``; with *make_directory* the directory is made first (Windows only)."""
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes

    if make_directory:
        try:
            Path(path).mkdir(parents=True, exist_ok=True)
        except OSError as unmade:
            logger.debug("no short name for %s — the directory could not be made: %s", path, unmade)
            return None
    get_short_path = ctypes.WinDLL("kernel32", use_last_error=True).GetShortPathNameW
    get_short_path.argtypes = [wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.DWORD]
    get_short_path.restype = wintypes.DWORD
    needed = get_short_path(path, None, 0)
    if needed == 0:
        logger.debug("no short name for %s — GetShortPathNameW error %d", path, ctypes.get_last_error())
        return None
    buffer = ctypes.create_unicode_buffer(needed)
    written = get_short_path(path, buffer, needed)
    if written == 0 or written >= needed:
        logger.debug("no short name for %s — GetShortPathNameW error %d", path, ctypes.get_last_error())
        return None
    return buffer.value


__all__ = ["ShortPath", "windows_short_path"]
