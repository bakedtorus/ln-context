"""A text file created exclusively; a failure after the create removes it.

:func:`create_text_exclusively` encodes the text first (UTF-8, ``\\n`` as one LF byte — our files' rule),
so a text that cannot be written fails before anything is created. Then it creates the file with ``O_CREAT | O_EXCL``,
writes the bytes on the descriptor and closes it: no text stream is built. Whatever stands at the path — a file, a
directory, a dangling link — refuses the create; nothing is touched and the answer is False. Windows refuses a
create over a directory with PermissionError, which is read as that directory standing. Once the
descriptor is held, any failure (an OSError, a Ctrl-C's KeyboardInterrupt) removes the file this run made and goes up.

No signal is held off here (Python cannot make that guarantee, and it is not asked of it). An exception
that lands around the create call, before the descriptor is held, cannot tell whether the file was made, and a file
not proved to be this run's is never removed; an error line names the path for a person to look at. That
empty file is the same cost as SIGKILL or power loss: a reader that meets it halts loudly.
"""

from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

from lnportableio.binary_file import open_binary_descriptor
from lnportableio.text_file import ENCODING

logger = logging.getLogger(__name__)

_CREATE_FLAGS = os.O_WRONLY | os.O_CREAT | os.O_EXCL
# The permission the builtin open gives a new file, before the umask.
NEW_FILE_MODE = 0o666
_NO_DESCRIPTOR = -1


def create_text_exclusively(path: str | os.PathLike[str], text: str) -> bool:
    """True: *path* was created holding *text* whole. False: something already stood there; nothing was touched."""
    data = text.encode(ENCODING)
    descriptor = _NO_DESCRIPTOR
    closed = False
    try:
        descriptor = open_binary_descriptor(path, _CREATE_FLAGS, NEW_FILE_MODE)
        _write_all(descriptor, data)
        closed = True
        os.close(descriptor)
    except BaseException as failure:
        if descriptor == _NO_DESCRIPTOR:
            if isinstance(failure, FileExistsError) or _windows_directory_stands(failure, path):
                return False
            if not isinstance(failure, OSError):
                logger.error("exclusive create of %s cut by %s around the create call — if the create had "
                             "happened, an empty file stands there; look at it before removing anything "
                             "why=exclusive_create_interrupted", path, type(failure).__name__)
            raise
        _withdraw(path, descriptor, closed)
        raise
    return True


def _windows_directory_stands(failure: BaseException, path: str | os.PathLike[str]) -> bool:
    """Windows answers a create over a directory with PermissionError, not FileExistsError."""
    return sys.platform == "win32" and isinstance(failure, PermissionError) and os.path.isdir(path)


def _write_all(descriptor: int, data: bytes) -> None:
    """Every byte of *data*, short writes repeated."""
    view = memoryview(data)
    while view:
        view = view[os.write(descriptor, view):]


def _withdraw(path: str | os.PathLike[str], descriptor: int, closed: bool) -> None:
    """The file this run created is closed and removed; a removal that fails is said, not raised."""
    logger.error("exclusive create of %s failed after the create — the file is removed again "
                 "why=exclusive_create_write_failed", path, exc_info=True)
    if not closed:
        try:
            os.close(descriptor)
        except OSError as unclosed:
            logger.error("exclusive create of %s: the descriptor could not be closed: %s "
                         "why=exclusive_create_close_failed", path, unclosed)
    try:
        Path(path).unlink(missing_ok=True)
    except OSError as kept:
        logger.error("exclusive create of %s: the file could not be removed and stays: %s "
                     "why=exclusive_create_withdraw_failed", path, kept)


__all__ = ["NEW_FILE_MODE", "create_text_exclusively"]
