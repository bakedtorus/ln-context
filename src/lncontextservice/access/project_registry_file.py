"""project_registry_file — the project registry file: its lines and its one reading.

The installer writes one registry per runtime home (``project_registry.json`` at its root): one line per store_id naming
the store directory and where the installer ran (``registered_from``). A session reads it to find other projects of this
machine. Writing and locking stay with :mod:`lncontextservice.access.project_registry`.

A missing file is an empty registry. A file that is there and cannot be read, has another version or a malformed line
is :class:`RegistryUnreadable` — never folded into «empty».

Module boundary: the standard library and lnportableio's text read only.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Dict, List, Tuple


REGISTRY_FILE_NAME = "project_registry.json"
REGISTRY_LOCK_NAME = "project_registry.lock"
REGISTRY_VERSION = 2

MODE_DIRECT = "direct"
MODES = (MODE_DIRECT,)

STORE_ID_PATTERN = re.compile(r"^[0-9a-f]+$")


class RegistryUnreadable(ValueError):
    """The registry file is there and cannot be read: its form is wrong or its version unknown."""


@dataclass(frozen=True)
class RegistryEntry:
    """One line of the registry."""

    store_id: str
    mode: str
    name: str
    registered_at: float
    # Where the installer ran — shown to a person and named in the installer's command, not a place to open.
    registered_from: str
    # The store directory discovery chose (``.ln_context`` itself, canonical).
    store_directory: str

    def __post_init__(self) -> None:
        if not self.store_id or not STORE_ID_PATTERN.match(self.store_id):
            raise RegistryUnreadable(f"registry entry store_id {self.store_id!r} is not a hex identity")
        if self.mode not in MODES:
            raise RegistryUnreadable(
                f"registry entry mode {self.mode!r} is not one of {MODES}; this edition opens local stores only")
        if not self.store_directory:
            raise RegistryUnreadable(f"registry entry {self.store_id} names no store directory")

    def location(self) -> str:
        """The store this line names, as one string — the same store gives the same value."""
        return self.store_directory

    def document(self) -> Dict[str, Any]:
        return asdict(self)


def entries_of(document: Any, path: Path) -> Tuple[RegistryEntry, ...]:
    """The lines of a registry *document* read from *path*; :class:`RegistryUnreadable` for anything else."""
    if not isinstance(document, dict) or document.get("version") != REGISTRY_VERSION:
        raise RegistryUnreadable(f"{path} is not a version {REGISTRY_VERSION} project registry")
    raw = document.get("entries")
    if not isinstance(raw, list):
        raise RegistryUnreadable(f"{path} carries no entries list")
    entries: List[RegistryEntry] = []
    for row in raw:
        if not isinstance(row, dict):
            raise RegistryUnreadable(f"{path} holds an entry that is not an object")
        try:
            entries.append(RegistryEntry(
                store_id=str(row["store_id"]), mode=str(row["mode"]), name=str(row["name"]),
                registered_at=float(row["registered_at"]), registered_from=str(row["registered_from"]),
                store_directory=str(row["store_directory"]),
            ))
        except (KeyError, TypeError, ValueError) as broken:
            raise RegistryUnreadable(f"{path} holds a malformed entry: {broken}") from broken
    identities = [entry.store_id for entry in entries]
    if len(set(identities)) != len(identities):
        raise RegistryUnreadable(f"{path} holds two entries for one store_id")
    return tuple(entries)


__all__ = [
    "MODES", "MODE_DIRECT", "REGISTRY_FILE_NAME", "REGISTRY_LOCK_NAME", "REGISTRY_VERSION", "STORE_ID_PATTERN",
    "RegistryEntry", "RegistryUnreadable", "entries_of",
]
