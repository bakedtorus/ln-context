"""ProfileHome — the root directory of one profile home, handed to every reader of the machine-wide settings.

The profile home holds settings that stand for a kind of environment (search addresses, reminder and asking policies).
Which directory it is, :mod:`~lncontextservice.access.profile_selector` decides; what each settings file is called, the
module that owns that settings area knows. Run state (locks, sockets, logs) is not here: it lives in the runtime area
(:mod:`~lncontextservice.access.runtime_home`), because copying a profile must not copy a running owner.

Module boundary: one path value; nothing is read or written here.
"""

from __future__ import annotations

from pathlib import Path


class ProfileHome:
    """One profile home."""

    def __init__(self, root: Path) -> None:
        self._root = Path(root)

    def root(self) -> Path:
        return self._root


__all__ = ["ProfileHome"]
