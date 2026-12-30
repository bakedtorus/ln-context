"""Descriptors of byte files and of directories.

On Windows ``os.open`` without ``O_BINARY`` opens in the C runtime's text mode: a write turns LF into CRLF and a read
stops at 0x1a. :func:`open_binary_descriptor` always adds ``O_BINARY`` where the platform has it, so the
bytes written are the bytes read. :func:`open_directory_descriptor` opens a directory for an fsync; its failure
(a platform that cannot open directories) is the caller's to handle, as before.

:func:`open_append_descriptor` is for files that several processes append to without a lock. The
C runtime emulates ``O_APPEND`` on Windows as «move to the end, then WriteFile» for every write, so two processes
that find the same end overwrite each other. A handle opened with ``FILE_APPEND_DATA`` and without
``FILE_WRITE_DATA`` makes the operating system put every write at the end, which is what POSIX ``O_APPEND`` does.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

_BINARY = getattr(os, "O_BINARY", 0)
# Where the platform has it, a path that is not a directory is refused at the open.
_DIRECTORY = getattr(os, "O_DIRECTORY", 0)
_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
DEFAULT_FILE_MODE = 0o600

# Windows access, sharing and disposition values for the append-only handle (winnt.h, fileapi.h).
_FILE_APPEND_DATA = 0x0004
_SYNCHRONIZE = 0x00100000
_FILE_SHARE_READ_WRITE = 0x00000001 | 0x00000002
_OPEN_EXISTING = 3
_OPEN_ALWAYS = 4
_FILE_ATTRIBUTE_NORMAL = 0x00000080


def open_binary_descriptor(path: str | os.PathLike[str], flags: int, mode: int = DEFAULT_FILE_MODE, *,
                           dir_fd: int | None = None) -> int:
    """``os.open(path, flags | O_BINARY, mode, dir_fd=dir_fd)``; OSError as ``os.open`` raises it.

    *dir_fd* opens *path* relative to an open directory descriptor, as ``os.open`` does — the walk that refuses a name
    swapped between a check and the open opens each name under the one before.
    """
    return os.open(path, flags | _BINARY, mode, dir_fd=dir_fd)


def open_directory_descriptor(path: str | os.PathLike[str], *, dir_fd: int | None = None,
                              follow_symlinks: bool = True) -> int:
    """A read-only descriptor of the directory *path*; OSError as ``os.open`` raises it.

    It serves ``os.fsync`` of a directory and a descriptor walk: *dir_fd* opens *path* under an open directory, and
    ``follow_symlinks=False`` adds ``O_NOFOLLOW`` where the platform has it, so a link in that place is refused.
    """
    flags = os.O_RDONLY | _DIRECTORY | (0 if follow_symlinks else _NOFOLLOW)
    return os.open(path if dir_fd is not None else Path(path), flags, dir_fd=dir_fd)


def open_append_descriptor(path: str | os.PathLike[str], *, create: bool = False,
                           mode: int = DEFAULT_FILE_MODE) -> int:
    """A byte descriptor whose every write lands at the end of *path*, even when other processes append too.

    POSIX: ``os.open(path, O_WRONLY | O_APPEND [| O_CREAT], mode)``. Windows: a handle with ``FILE_APPEND_DATA``
    only, handed to the C runtime without ``O_APPEND`` so the runtime never moves the position (*mode* does not
    apply there). Without *create* a missing file is ``FileNotFoundError``, as with ``os.open``.
    """
    if sys.platform != "win32":
        flags = os.O_WRONLY | os.O_APPEND | _BINARY | (os.O_CREAT if create else 0)
        return os.open(path, flags, mode)
    import _winapi
    import msvcrt

    try:
        handle = _winapi.CreateFile(
            os.fspath(path), _FILE_APPEND_DATA | _SYNCHRONIZE, _FILE_SHARE_READ_WRITE, 0,
            _OPEN_ALWAYS if create else _OPEN_EXISTING, _FILE_ATTRIBUTE_NORMAL, 0,
        )
    except OSError as refused:
        raise OSError(refused.errno, refused.strerror, os.fspath(path), getattr(refused, "winerror", None)) from None
    try:
        return msvcrt.open_osfhandle(handle, _BINARY | os.O_NOINHERIT)
    except BaseException:
        _winapi.CloseHandle(handle)
        raise


__all__ = ["DEFAULT_FILE_MODE", "open_append_descriptor", "open_binary_descriptor", "open_directory_descriptor"]
