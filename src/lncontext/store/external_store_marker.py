"""external_store_marker — the boundary that keeps this edition off a store another server owns.

This edition opens a project store directly, through one local owner process. Another ln-context edition can hand a
store to a server instead, and says so with a file in the store directory: ``connection.json`` (the project's records
stand on a server) or ``managed_by.json`` (a server process owns the database beside it). Opening the database there
would create a second, empty record or write behind the owner's back, so both files are a refusal:

* discovery stops at such a directory (:func:`~lncontext.store.store_qualification.qualify_store_directory`), and every
  entry (MCP server, hooks, Hermes, installer) answers with that reason;
* :func:`refuse_external_store` stands at the one place that opens sqlite files, for callers that name a path.

The files are never read, written or removed here: their presence alone decides, and a broken link counts as present —
an entry that cannot be followed is still someone's statement about this store.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Optional, Tuple

CONNECTION_FILE_NAME = "connection.json"
MANAGED_MARKER_NAME = "managed_by.json"
EXTERNAL_MARKER_NAMES: Tuple[str, ...] = (CONNECTION_FILE_NAME, MANAGED_MARKER_NAME)


class ExternalStoreError(RuntimeError):
    """The store directory says another server owns its records; nothing was opened or written."""


def external_marker_in(store_directory: Path) -> Optional[Path]:
    """The marker standing in *store_directory* that names an external owner, ``None`` when there is none."""
    for name in EXTERNAL_MARKER_NAMES:
        marker = Path(store_directory) / name
        if os.path.lexists(marker):
            return marker
    return None


def external_store_statement(marker: Path) -> str:
    """The cause and the remedy, in the words every refusal uses."""
    says = ("says this project's records stand on a server" if marker.name == CONNECTION_FILE_NAME
            else "says a server process owns this store")
    return (
        f"{marker} {says}, and this edition of ln-context opens local stores only, so the store was not opened and "
        "nothing was created or changed. To keep using the server, work with the ln-context edition that wrote the "
        "file. To use a local store here instead, first make sure no server uses the store and that its records are "
        f"backed up, then move {marker.name} out of {marker.parent} and start again."
    )


def refuse_external_store(database_path: str) -> None:
    """Raise :class:`ExternalStoreError` when an external marker stands beside *database_path*.

    A memory database or a ``file:`` address has no directory beside it and passes.
    """
    if not database_path or database_path.startswith((":", "file:")):
        return
    marker = external_marker_in(Path(database_path).resolve().parent)
    if marker is not None:
        raise ExternalStoreError(external_store_statement(marker))


__all__ = [
    "CONNECTION_FILE_NAME",
    "EXTERNAL_MARKER_NAMES",
    "ExternalStoreError",
    "MANAGED_MARKER_NAME",
    "external_marker_in",
    "external_store_statement",
    "refuse_external_store",
]
