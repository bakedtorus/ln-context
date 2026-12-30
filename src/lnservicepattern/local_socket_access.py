"""Owner-only checks of a local socket ingress, on POSIX and on Windows.

The socket of the local socket kind is this OS account's alone. Before the server
binds, the directory it binds in has to be a directory only this account can enter; the socket file is made this
account's alone (``0600`` on POSIX; on Windows it inherits the private directory's DACL) and its device and inode are
kept. When a connection is accepted, the file at the path has to still be that socket and still private. Before a
client connects, the file at the path has to be a socket only this account can open. Every refusal is
:class:`LocalSocketNotPrivate` naming the step and the path; nothing is repaired silently.

One gate judges both platforms: POSIX by owner and mode bits; Windows by
:mod:`lnservicepattern.windows_security` (the owner and DACL of the directory, and of the socket file itself on one
handle with its AF_UNIX reparse tag), with the stream from :mod:`lnservicepattern.local_channel` (the Windows AF_UNIX
adapter). When the Windows layer does not load (no AF_UNIX support, no Windows API), or the platform has no AF_UNIX at
all, the local socket kind is refused loudly with :class:`LocalSocketPlatformUnsupported` rather than opened without
its owner check.

The rule guards against other OS accounts, not against hostile processes of this account; a connection's identity is
proved by the credential it presents, not by the socket.
"""

from __future__ import annotations

import logging
import os
import socket
import stat
import sys
from pathlib import Path
from types import ModuleType

from lnservicepattern import local_channel

logger = logging.getLogger(__name__)

# AF_UNIX sun_path, NUL included.
SUN_PATH_BYTES = 104 if sys.platform == "darwin" or "bsd" in sys.platform else 108
OWNER_READ_WRITE = stat.S_IRUSR | stat.S_IWUSR  # owner read and write, named by the standard library
# The reparse tag Windows gives an AF_UNIX socket file (IO_REPARSE_TAG_AF_UNIX).
AF_UNIX_REPARSE_TAG = 0x80000023


class LocalSocketNotPrivate(PermissionError):
    """A local socket or its directory is not this account's alone."""


class LocalSocketPlatformUnsupported(OSError):
    """The local socket kind has no owner-only implementation that loads on this platform."""


def _on_windows() -> bool:
    return sys.platform == "win32"


def _windows_security() -> ModuleType:
    """The Windows owner and DACL layer, or :class:`LocalSocketPlatformUnsupported` when it does not load here."""
    try:
        from lnservicepattern import windows_security
    except (ImportError, OSError, AttributeError) as unavailable:
        logger.error("local socket ingress refused on Windows — the Windows AF_UNIX transport and DACL layer did not "
                     "load here: %s: %s", type(unavailable).__name__, unavailable)
        raise LocalSocketPlatformUnsupported(
            f"the local socket ingress has no Windows owner-only layer here: {unavailable}") from unavailable
    return windows_security


def require_supported_platform() -> None:
    """Refuse loudly where no owner-only local socket can stand."""
    if _on_windows():
        _windows_security()
        return
    if not hasattr(socket, "AF_UNIX"):
        logger.error("local socket ingress refused — platform %s has no AF_UNIX", sys.platform)
        raise LocalSocketPlatformUnsupported(f"platform {sys.platform} has no AF_UNIX local socket")


def require_path_fits(path: Path) -> None:
    size = len(os.fsencode(str(path)))
    if size >= SUN_PATH_BYTES:
        raise ValueError(f"local socket path {path} is {size} bytes; it has to be under {SUN_PATH_BYTES} here")


def _private_mode(info: os.stat_result) -> bool:
    """POSIX owner and mode bits; Windows is judged by its DACL layer instead and never reaches here."""
    if sys.platform == "win32":
        return False
    return info.st_uid == os.getuid() and not stat.S_IMODE(info.st_mode) & 0o077


def is_socket_file(info: os.stat_result) -> bool:
    """Whether *info* is a local socket file: ``S_ISSOCK`` on POSIX, the AF_UNIX reparse tag on Windows."""
    return stat.S_ISSOCK(info.st_mode) or (
        _on_windows() and getattr(info, "st_reparse_tag", 0) == AF_UNIX_REPARSE_TAG)


def require_private_directory(directory: Path) -> None:
    if _on_windows():
        try:
            _windows_security().require_private(directory, directory=True)
        except LocalSocketPlatformUnsupported:
            raise
        except PermissionError as refused:
            logger.error("local socket refused — step=directory path=%s not private: %s winerror=%s", directory,
                         refused, getattr(refused, "winerror", None))
            raise LocalSocketNotPrivate(f"{directory} is not a directory only this account can enter") from refused
        return
    info = directory.lstat()
    if not stat.S_ISDIR(info.st_mode) or not _private_mode(info):
        logger.error("local socket refused — step=directory path=%s mode=%o uid=%s", directory,
                     stat.S_IMODE(info.st_mode), info.st_uid)
        raise LocalSocketNotPrivate(f"{directory} is not a directory only this account can enter")


def require_private_socket(path: Path) -> os.stat_result:
    """The socket at *path* is this account's alone; answers its ``lstat`` for the identity check."""
    if _on_windows():
        try:
            _windows_security().require_private_socket(path)
        except LocalSocketPlatformUnsupported:
            raise
        except PermissionError as refused:
            logger.error("local socket refused — step=socket path=%s not private: %s winerror=%s", path, refused,
                         getattr(refused, "winerror", None))
            raise LocalSocketNotPrivate(f"{path} is not a socket only this account can open") from refused
        return path.lstat()
    info = path.lstat()
    if not stat.S_ISSOCK(info.st_mode) or not _private_mode(info):
        logger.error("local socket refused — step=socket path=%s mode=%o uid=%s", path, stat.S_IMODE(info.st_mode),
                     info.st_uid)
        raise LocalSocketNotPrivate(f"{path} is not a socket only this account can open")
    return info


def require_same_socket(path: Path, identity: tuple[int, int]) -> None:
    """At accept: the path still holds the socket this listener bound, still owner-only."""
    info = require_private_socket(path)
    if (info.st_dev, info.st_ino) != identity:
        logger.error("local socket refused — step=accept path=%s is no longer the socket this listener bound", path)
        raise LocalSocketNotPrivate(f"{path} is no longer the socket this listener bound")


def make_socket_file_private(path: Path) -> None:
    """Right after bind: ``0600`` on POSIX; on Windows the file already carries the private directory's DACL."""
    if not _on_windows():
        os.chmod(path, OWNER_READ_WRITE)


def new_stream_socket() -> socket.socket:
    require_supported_platform()
    return local_channel.local_stream()


__all__ = [
    "AF_UNIX_REPARSE_TAG",
    "OWNER_READ_WRITE",
    "SUN_PATH_BYTES",
    "LocalSocketNotPrivate",
    "LocalSocketPlatformUnsupported",
    "is_socket_file",
    "make_socket_file_private",
    "new_stream_socket",
    "require_path_fits",
    "require_private_directory",
    "require_private_socket",
    "require_same_socket",
    "require_supported_platform",
]
