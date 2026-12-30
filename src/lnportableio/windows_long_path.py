r"""windows_long_path — a Windows path past the 260-character limit, written so the system takes it whole.

Windows refuses a file path of 260 characters or more (a directory from 248) unless it is absolute, normalised and
written with the ``\\?\`` prefix. :func:`extended_length_text` writes a drive or share path that way; a path that is
neither stays as given. :func:`extended_length` does so for a :class:`~pathlib.Path` on Windows and answers the path
itself elsewhere.

Module boundary: the standard library only.
"""

from __future__ import annotations

import ntpath
import os
import sys
from pathlib import Path

_PREFIX = "\\\\?\\"
_SHARE_PREFIX = "\\\\?\\UNC\\"


def extended_length_text(path: str) -> str:
    r"""*path*, a Windows path, with the ``\\?\`` prefix; as given when it has it already or names no drive or share."""
    if path.startswith(_PREFIX):
        return path
    normal = ntpath.normpath(path)
    drive, tail = ntpath.splitdrive(normal)
    if not drive or not tail.startswith("\\"):
        return path
    if drive.startswith("\\\\"):
        return _SHARE_PREFIX + normal[2:]
    return _PREFIX + normal


def extended_length(path: Path) -> Path:
    """*path* made absolute and written without the length limit on Windows; *path* itself elsewhere."""
    if sys.platform != "win32":
        return path
    return Path(extended_length_text(os.path.abspath(path)))


__all__ = ["extended_length", "extended_length_text"]
