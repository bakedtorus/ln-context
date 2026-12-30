"""A whole file replaced in one rename.

:func:`replace_bytes` writes *data* to a temporary file in the target's own directory and renames it over the target
with :func:`os.replace` — in one file system that rename is atomic, so a reader sees the old file or the whole new one.
The temporary file is ``.<name>.<random>.tmp``, created exclusively (``O_CREAT | O_EXCL``): a file or link already
standing at such a name is never written through. A missing parent directory is the create's ``FileNotFoundError``;
making it is the caller's work.

*durability* is one of three:

* :data:`DURABILITY_NONE` — rename without ``fsync``;
* :data:`DURABILITY_FILE` — ``fsync`` the temporary file, then rename;
* :data:`DURABILITY_FILE_AND_DIRECTORY` — that, then ``fsync`` the parent directory so the rename survives a power
  failure. Windows has no directory ``fsync`` (a directory cannot be opened as a file there), so on Windows this step
  is skipped: the rename is atomic but not promised to survive a power failure — the contract
  ``lnportableio.file_lock.fsync_directory`` states, kept here with the standard library alone. A failed directory
  ``fsync`` leaves the target already replaced; it is not undone — an error line (why=replace_directory_sync_failed)
  and the ``OSError`` go up.

*mode* is the permission the new file gets: an ``int`` is given to the temporary file with ``chmod`` (``fchmod`` where
the platform has it), or :data:`MODE_FROM_UMASK` creates it as ``open`` creates a new file — ``0o666`` less the
process umask — and changes nothing after.

Before the rename, whatever goes up — an ``OSError``, a Ctrl-C's ``KeyboardInterrupt`` — closes and removes the
temporary file and goes up unchanged; the target is untouched. A removal that fails leaves an error line
(why=replace_temp_withdraw_failed) naming the temporary file, and the original exception still goes up.

:func:`replace_text` encodes *text* as UTF-8 with ``\\n`` as one LF byte (our files' rule) — a text that
cannot be encoded fails before anything is created — and calls :func:`replace_bytes`.

Not covered: a Windows target another process holds open refuses the rename; that refusal goes up as it is, with no
retry. Module boundary: the standard library and :mod:`lnportableio` only.
"""

from __future__ import annotations

import logging
import os
import secrets
import sys
from pathlib import Path
from typing import Final

from lnportableio.binary_file import open_binary_descriptor, open_directory_descriptor
from lnportableio.text_file import ENCODING
from lnportableio.binary_file import DEFAULT_FILE_MODE
from lnportableio.exclusive_file import NEW_FILE_MODE

logger = logging.getLogger(__name__)

DURABILITY_NONE: Final = "none"
DURABILITY_FILE: Final = "file"
DURABILITY_FILE_AND_DIRECTORY: Final = "file_and_directory"
DURABILITIES: Final = (DURABILITY_NONE, DURABILITY_FILE, DURABILITY_FILE_AND_DIRECTORY)


class _FromUmask:
    def __repr__(self) -> str:
        return "MODE_FROM_UMASK"


# The mode a new file gets from ``open``: 0o666 less the process umask.
MODE_FROM_UMASK: Final = _FromUmask()

_CREATE_FLAGS = os.O_WRONLY | os.O_CREAT | os.O_EXCL
_PRIVATE_CREATE_MODE = DEFAULT_FILE_MODE  # owner read and write, owned by binary_file
_CREATE_ATTEMPTS = 100
_NO_DESCRIPTOR = -1


def replace_bytes(path: str | os.PathLike[str], data: bytes, *, durability: str,
                  mode: int | _FromUmask) -> None:
    """Replace *path* with *data* whole, in one rename (module doc)."""
    if durability not in DURABILITIES:
        raise ValueError(f"durability is one of {DURABILITIES}, not {durability!r}")
    if not isinstance(mode, (int, _FromUmask)) or isinstance(mode, bool):
        raise TypeError(f"mode is an int or MODE_FROM_UMASK, not {mode!r}")
    target = Path(path)
    descriptor, temporary = _create_temporary(target, mode)
    try:
        _write_all(descriptor, data)
        if durability != DURABILITY_NONE:
            os.fsync(descriptor)
        if isinstance(mode, int) and hasattr(os, "fchmod"):
            os.fchmod(descriptor, mode)
        os.close(descriptor)
        descriptor = _NO_DESCRIPTOR
        if isinstance(mode, int) and not hasattr(os, "fchmod"):
            os.chmod(temporary, mode)
        os.replace(temporary, target)
    except BaseException:
        if descriptor != _NO_DESCRIPTOR:
            os.close(descriptor)
        _withdraw(temporary)
        raise
    if durability == DURABILITY_FILE_AND_DIRECTORY:
        _sync_directory(target.parent)


def replace_text(path: str | os.PathLike[str], text: str, *, durability: str, mode: int | _FromUmask) -> None:
    """Replace *path* with *text* as UTF-8, ``\\n`` as LF (module doc)."""
    replace_bytes(path, text.encode(ENCODING), durability=durability, mode=mode)


def _create_temporary(target: Path, mode: int | _FromUmask) -> tuple[int, Path]:
    create_mode = NEW_FILE_MODE if isinstance(mode, _FromUmask) else _PRIVATE_CREATE_MODE
    for _ in range(_CREATE_ATTEMPTS):
        temporary = target.with_name(f".{target.name}.{secrets.token_hex(6)}.tmp")
        try:
            return open_binary_descriptor(temporary, _CREATE_FLAGS, create_mode), temporary
        except FileExistsError:
            continue
    raise FileExistsError(f"no free temporary name beside {target} after {_CREATE_ATTEMPTS} tries")


def _write_all(descriptor: int, data: bytes) -> None:
    view = memoryview(data)
    while view:
        written = os.write(descriptor, view)
        view = view[written:]


def _withdraw(temporary: Path) -> None:
    try:
        temporary.unlink(missing_ok=True)
    except OSError as stuck:
        logger.error("replace — the temporary file %s could not be removed why=replace_temp_withdraw_failed: %r",
                     temporary, stuck)


def _sync_directory(directory: Path) -> None:
    if sys.platform == "win32":
        logger.debug("replace — no directory fsync on Windows; the rename in %s is atomic but not promised to "
                     "survive a power failure", directory)
        return
    try:
        handle = open_directory_descriptor(directory)
        try:
            os.fsync(handle)
        finally:
            os.close(handle)
    except OSError as failed:
        logger.error("replace — the target in %s is replaced but its directory fsync failed "
                     "why=replace_directory_sync_failed: %r", directory, failed)
        raise


__all__ = ["DURABILITIES", "DURABILITY_FILE", "DURABILITY_FILE_AND_DIRECTORY", "DURABILITY_NONE", "MODE_FROM_UMASK",
           "replace_bytes", "replace_text"]
