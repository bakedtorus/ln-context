"""index_form — which piece rule a node index was built with.

A node index is a directory of vectors beside the embedding cache. Its *form* says how a node's text became pieces:

* :data:`LEGACY_FORM` (1) — every node's «summary + newline + body» goes through
  :class:`~lncontext.search.document_chunking.DocumentChunking` (900-character windows, 20% overlap);
* :data:`ONE_PIECE_FORM` (2) — a node whose body is the store's body limit or shorter is one piece,
  and the embedding server cuts what lies past its window; a longer (older) body keeps the legacy pieces.

The form lives in one file in the index directory, :data:`INDEX_FORM_FILE` (``{"form": 2}``). No file is form 1:
every index built before the form existed is a legacy index. The embedding generation string is not touched — a new
generation folds the embedding cache and the index together, and every node would be embedded again.

★**An unreadable or unknown form fails loudly**: a file that is there but is not JSON, carries no
integer ``form``, or names a form this code does not know raises :class:`IndexFormUnreadable` with the file and what to
run. Reading it as form 1 would build pieces of the wrong shape into an index that says otherwise.

:class:`IndexFormReader` reads the file again only when its modification time or size changed, so a running server
follows the installer's migration on its next write without a restart.

Module boundary: the directory comes in as an argument; this module knows no index, store or embedder.
"""

from __future__ import annotations

import json
import logging
import os
import threading
from pathlib import Path
from typing import Optional, Tuple

from lnportableio.replacing_file import DURABILITY_FILE_AND_DIRECTORY, MODE_FROM_UMASK, replace_text
from lnportableio.text_file import read_text

logger = logging.getLogger(__name__)

INDEX_FORM_FILE = "index_form.json"
LEGACY_FORM = 1
ONE_PIECE_FORM = 2
KNOWN_FORMS = (LEGACY_FORM, ONE_PIECE_FORM)
# The form the installer migrates every index to.
CURRENT_FORM = ONE_PIECE_FORM
# The word a status carries beside the form: «migration pending» said, not left to the number.
INDEX_FORM_STATE_CURRENT = "current"
INDEX_FORM_STATE_MIGRATION_PENDING = "migration_pending"
_FORM_KEY = "form"
_INSTALLER_ACTION = "run the global installer (python -m lninstaller) — its index form step migrates this index"


class IndexFormUnreadable(RuntimeError):
    """The form file is there but cannot be read as a known form (module doc)."""


def index_form_state(form: int) -> str:
    """The status word of *form*: :data:`INDEX_FORM_STATE_CURRENT` for the current form, else migration pending."""
    return INDEX_FORM_STATE_CURRENT if form == CURRENT_FORM else INDEX_FORM_STATE_MIGRATION_PENDING


def index_form_path(directory: Path) -> Path:
    """The form file of the index directory *directory*."""
    return Path(directory) / INDEX_FORM_FILE


def read_index_form(directory: Path) -> int:
    """The form of the index in *directory*: :data:`LEGACY_FORM` when there is no file; else the file's form."""
    path = index_form_path(directory)
    if not path.exists():
        return LEGACY_FORM
    try:
        payload = json.loads(read_text(path))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as unreadable:
        raise IndexFormUnreadable(f"the index form file {path} cannot be read ({unreadable}); {_INSTALLER_ACTION}") \
            from unreadable
    form = payload.get(_FORM_KEY) if isinstance(payload, dict) else None
    if isinstance(form, bool) or not isinstance(form, int) or form not in KNOWN_FORMS:
        raise IndexFormUnreadable(
            f"the index form file {path} names form {form!r}, which is not one of {KNOWN_FORMS}; {_INSTALLER_ACTION}")
    return form


def write_index_form(directory: Path, form: int) -> Path:
    """Write *form* to the form file of *directory* in one replace; the path written."""
    if form not in KNOWN_FORMS:
        raise ValueError(f"index form {form!r} is not one of {KNOWN_FORMS}")
    path = index_form_path(directory)
    Path(directory).mkdir(parents=True, exist_ok=True)
    replace_text(path, json.dumps({_FORM_KEY: form}) + "\n", durability=DURABILITY_FILE_AND_DIRECTORY,
                 mode=MODE_FROM_UMASK)
    logger.info("index form written — %s is form %d", path, form)
    return path


class IndexFormReader:
    """The form of one index directory, read again only when the file changed (module doc)."""

    def __init__(self, directory: Path) -> None:
        self._directory = Path(directory)
        self._lock = threading.Lock()
        self._seen: Optional[Tuple[int, int]] = None
        self._form = LEGACY_FORM

    def directory(self) -> Path:
        return self._directory

    def __call__(self) -> int:
        path = index_form_path(self._directory)
        try:
            stat = os.stat(path)
            stamp: Optional[Tuple[int, int]] = (stat.st_mtime_ns, stat.st_size)
        except FileNotFoundError:
            stamp = None
        with self._lock:
            if stamp is not None and stamp == self._seen:
                return self._form
            form = read_index_form(self._directory) if stamp is not None else LEGACY_FORM
            if form != self._form or stamp != self._seen:
                logger.debug("index form read — %s is form %d", self._directory, form)
            self._seen, self._form = stamp, form
            return form


__all__ = [
    "CURRENT_FORM",
    "INDEX_FORM_FILE",
    "INDEX_FORM_STATE_CURRENT",
    "INDEX_FORM_STATE_MIGRATION_PENDING",
    "KNOWN_FORMS",
    "LEGACY_FORM",
    "ONE_PIECE_FORM",
    "IndexFormReader",
    "IndexFormUnreadable",
    "index_form_path",
    "index_form_state",
    "read_index_form",
    "write_index_form",
]
