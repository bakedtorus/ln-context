"""sqlite_shared_byte_lock — hold SQLite's SHARED bytes of a database file in shared mode for one read (Windows).

On Windows SQLite (``os_win.c``) takes a reader's SHARED lock as a shared ``LockFileEx`` on :data:`SQLITE_SHARED_SIZE`
bytes from :data:`SQLITE_SHARED_FIRST`, and an EXCLUSIVE lock as an exclusive ``LockFileEx`` on the same range. A
connection that closes a WAL database checkpoints and deletes the ``-wal`` only under EXCLUSIVE. So while another
handle holds that range in shared mode, an owner that writes and closes leaves its ``-wal`` standing, and the write
shows as that ``-wal`` (100 of 100, with no error on the owner's side).

:func:`hold_shared_bytes` opens its own read handle on the database file and takes the range with
``LOCKFILE_FAIL_IMMEDIATELY``. It does not wait: a refused lock means the owner holds EXCLUSIVE at that moment, and
:attr:`SharedByteLock.refusal` says so — the caller treats the read as one the owner wrote under. A lock that fails
for any other reason is refused too, with the Windows error number, and logged as an error. Nothing is written and no
file is made; :meth:`SharedByteLock.release` lets the range go and closes the handle, and may be called more than once.

Module boundary: the standard library only, Windows only (``ctypes.WinDLL``);
:mod:`lnportableio.sqlite_read_only` is the one caller and calls it only on win32.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import IO, Optional

logger = logging.getLogger(__name__)

# sqlite os_win.c: PENDING_BYTE 0x40000000, RESERVED_BYTE +1, SHARED_FIRST +2, SHARED_SIZE 510.
SQLITE_SHARED_FIRST = 0x40000000 + 2
SQLITE_SHARED_SIZE = 510

_LOCKFILE_FAIL_IMMEDIATELY = 0x1
# The range is held by another handle in a conflicting mode — what an owner's EXCLUSIVE gives.
_ERROR_LOCK_VIOLATION = 33


class SharedByteLock:
    """A read handle on a database file holding SQLite's SHARED bytes in shared mode, or saying why it could not."""

    def __init__(self, path: Path, stream: IO[bytes], refusal: Optional[str]) -> None:
        self.path = path
        self._stream: Optional[IO[bytes]] = stream
        # None while the range is held; else why the lock was not taken.
        self.refusal = refusal

    @property
    def held(self) -> bool:
        return self.refusal is None and self._stream is not None

    @property
    def released(self) -> bool:
        return self._stream is None

    def release(self) -> None:
        """Let the range go and close the handle; a second call does nothing."""
        stream, self._stream = self._stream, None
        if stream is None:
            return
        try:
            if self.refusal is None and not _unlock(stream):
                logger.error("shared byte lock not let go — %s why=unlock_failed (closing the handle lets it go)",
                             self.path)
        finally:
            stream.close()
        logger.debug("shared byte lock released — %s", self.path)


def hold_shared_bytes(path: Path) -> SharedByteLock:
    """Open *path* for reading and take its SHARED bytes in shared mode without waiting (module doc).

    Raises what opening the file raises; a refused lock is :attr:`SharedByteLock.refusal`, not an exception.
    """
    stream = open(path, "rb")
    try:
        error = _lock(stream)
    except BaseException:
        stream.close()
        raise
    if error == 0:
        logger.debug("shared byte lock held — %s", path)
        return SharedByteLock(path, stream, None)
    if error == _ERROR_LOCK_VIOLATION:
        refusal = f"{path} is held exclusively — its owner is writing"
        logger.info("shared byte lock refused — %s why=owner_exclusive", path)
    else:
        refusal = f"{path}: SQLite's shared bytes could not be locked (Windows error {error})"
        logger.error("shared byte lock failed — %s Windows error %d why=lock_failed", path, error)
    return SharedByteLock(path, stream, refusal)


def _kernel():  # type: ignore[no-untyped-def]
    import ctypes
    from ctypes import wintypes

    class Overlapped(ctypes.Structure):
        _fields_ = [("Internal", ctypes.c_size_t), ("InternalHigh", ctypes.c_size_t), ("Offset", wintypes.DWORD),
                    ("OffsetHigh", wintypes.DWORD), ("hEvent", wintypes.HANDLE)]

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]
    kernel.LockFileEx.argtypes = (wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD,
                                  ctypes.POINTER(Overlapped))
    kernel.LockFileEx.restype = wintypes.BOOL
    kernel.UnlockFileEx.argtypes = (wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD,
                                    ctypes.POINTER(Overlapped))
    kernel.UnlockFileEx.restype = wintypes.BOOL
    return ctypes, kernel, Overlapped


def _handle(stream: IO[bytes]) -> int:
    import msvcrt

    return int(msvcrt.get_osfhandle(stream.fileno()))  # type: ignore[attr-defined]


def _lock(stream: IO[bytes]) -> int:
    """0 when the range is held in shared mode; else the Windows error number."""
    ctypes, kernel, overlapped = _kernel()
    lapped = overlapped(0, 0, SQLITE_SHARED_FIRST, 0, None)
    if kernel.LockFileEx(_handle(stream), _LOCKFILE_FAIL_IMMEDIATELY, 0, SQLITE_SHARED_SIZE, 0, ctypes.byref(lapped)):
        return 0
    return int(ctypes.get_last_error()) or -1


def _unlock(stream: IO[bytes]) -> bool:
    ctypes, kernel, overlapped = _kernel()
    lapped = overlapped(0, 0, SQLITE_SHARED_FIRST, 0, None)
    return bool(kernel.UnlockFileEx(_handle(stream), 0, SQLITE_SHARED_SIZE, 0, ctypes.byref(lapped)))


__all__ = ["SQLITE_SHARED_FIRST", "SQLITE_SHARED_SIZE", "SharedByteLock", "hold_shared_bytes"]
