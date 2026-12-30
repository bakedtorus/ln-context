"""profile_place — the root of the profile home and its role marker.

The root is chosen once per process: ``LN_CONTEXT_PROFILE_HOME`` when it is set — the final path, nothing is appended —
or else ``~/.ln-context-profiles/oss/v1/<environment key>/`` from :mod:`.environment_descriptor` (:func:`select_place`).
The ``oss`` level keeps this distribution's settings apart from any other ln-context edition installed for the same
user: no function here names, reads or writes a directory outside ``.ln-context-profiles/oss`` and
``.ln-context-profiles-archive/oss``. A changed key is not linked to another root by likeness; choosing again by the
explicit path is the person's.

The role marker ``profile-home.json`` says of a directory that it is a profile home, with the key schema that chose it,
so store discovery and the installer never take it for a project store.

★**The profile key is not an identity**: it stands for no instance, principal, session or store ownership. Replicas of
one image read one profile home; their run state stays in each one's runtime area.

Module boundary: standard library, lnportableio and this package; every function takes the paths it needs as arguments
and reads no process environment of its own (the boundary passes it).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping, Optional, Tuple

from lnportableio.replacing_file import DURABILITY_NONE, MODE_FROM_UMASK, replace_text
from lnportableio.text_file import read_text
from lnprofilehome.environment_descriptor import (
    DESCRIPTOR_SCHEMA_VERSION,
    EnvironmentDescriptor,
    EnvironmentProbe,
    describe_environment,
)

ENV_PROFILE_HOME = "LN_CONTEXT_PROFILE_HOME"

PROFILES_DIRECTORY_NAME = ".ln-context-profiles"
# The edition level: this distribution's profiles stand apart from any other edition's under the same user home.
PROFILES_EDITION_NAME = "oss"
PROFILES_LAYOUT_VERSION = "v1"
# Where a person sets profile homes aside: outside the profiles root, so nothing under it is ever selected.
PROFILES_ARCHIVE_DIRECTORY_NAME = ".ln-context-profiles-archive"

PROFILE_ROLE_MARKER_NAME = "profile-home.json"
PROFILE_ROLE_VERSION = 1
PROFILE_ROLE_VALUE = "profile"
PROFILE_KEY_SCHEMA_FIELD = "key_schema_version"


@dataclass(frozen=True)
class PlaceSelection:
    """The chosen root of the profile home — whether an explicit path chose it, and the descriptor if a key did."""

    root: Path
    explicit: bool
    descriptor: Optional[EnvironmentDescriptor] = None

    def key(self) -> Optional[str]:
        return None if self.descriptor is None else self.descriptor.key()

    def diagnostic_lines(self) -> Tuple[str, ...]:
        """Why this place: the explicit path, or the descriptor's state layer by layer."""
        if self.explicit or self.descriptor is None:
            return (f"profile home {self.root} (explicit {ENV_PROFILE_HOME})",)
        return (
            f"profile home {self.root} (selected by environment key {self.descriptor.key()[:16]}…)",
            *self.descriptor.diagnostic_lines(),
        )


def edition_root(home_directory: Optional[Path] = None) -> Path:
    """The directory of this edition in the user's home — ``~/.ln-context-profiles/oss``."""
    root = Path.home() if home_directory is None else Path(home_directory)
    return root / PROFILES_DIRECTORY_NAME / PROFILES_EDITION_NAME


def profiles_root(home_directory: Optional[Path] = None) -> Path:
    """The root of the automatic selection — ``~/.ln-context-profiles/oss/v1``."""
    return edition_root(home_directory) / PROFILES_LAYOUT_VERSION


def profiles_archive_root(home_directory: Optional[Path] = None) -> Path:
    """The place for profile homes set aside — ``~/.ln-context-profiles-archive/oss``."""
    root = Path.home() if home_directory is None else Path(home_directory)
    return root / PROFILES_ARCHIVE_DIRECTORY_NAME / PROFILES_EDITION_NAME


def stands_under_profiles_root(root: Path) -> bool:
    """Whether *root* stands directly under ``.ln-context-profiles/oss/v1`` — judged by the three names alone."""
    layout = root.parent
    edition = layout.parent
    return (layout.name == PROFILES_LAYOUT_VERSION and edition.name == PROFILES_EDITION_NAME
            and edition.parent.name == PROFILES_DIRECTORY_NAME)


def select_place(
    environ: Mapping[str, str],
    home_directory: Optional[Path] = None,
    probe: Optional[EnvironmentProbe] = None,
) -> PlaceSelection:
    """The one root of the profile home — the explicit variable's path, or the environment key's place.

    An empty variable is refused: it says «somewhere else» without saying where. Nothing is written.
    """
    if ENV_PROFILE_HOME in environ:
        value = environ[ENV_PROFILE_HOME].strip()
        if not value:
            raise ValueError(
                f"{ENV_PROFILE_HOME} is set but empty — either name the profile "
                "home directory or remove the variable to let the environment "
                "key choose one."
            )
        return PlaceSelection(Path(value), explicit=True)
    descriptor = describe_environment(probe or EnvironmentProbe(environ))
    return PlaceSelection(profiles_root(home_directory) / descriptor.key(), explicit=False, descriptor=descriptor)


# ------------------------------------------------------------ the role marker


def role_marker_text() -> str:
    return json.dumps({
        "version": PROFILE_ROLE_VERSION,
        "role": PROFILE_ROLE_VALUE,
        PROFILE_KEY_SCHEMA_FIELD: DESCRIPTOR_SCHEMA_VERSION,
    }, sort_keys=True) + "\n"


def role_marker_fault(path: Path) -> Optional[str]:
    """Why the role marker at *path* does not stand, ``None`` when it does."""
    if not path.exists():
        return f"{PROFILE_ROLE_MARKER_NAME} is not there"
    try:
        payload: Any = json.loads(read_text(path))
    except (OSError, ValueError) as bad:
        return f"{PROFILE_ROLE_MARKER_NAME} could not be read as JSON — {bad}"
    if not isinstance(payload, Mapping):
        return f"{PROFILE_ROLE_MARKER_NAME} has to hold a JSON object"
    if payload.get("version") != PROFILE_ROLE_VERSION:
        return f"{PROFILE_ROLE_MARKER_NAME} version {payload.get('version')!r} is not {PROFILE_ROLE_VERSION}"
    if payload.get("role") != PROFILE_ROLE_VALUE:
        return f"{PROFILE_ROLE_MARKER_NAME} role {payload.get('role')!r} is not {PROFILE_ROLE_VALUE!r}"
    return None


def write_role_marker(root: Path) -> Path:
    """Put the role marker in *root*; one that already stands is left as it is."""
    path = root / PROFILE_ROLE_MARKER_NAME
    if role_marker_fault(path) is None:
        return path
    root.mkdir(parents=True, exist_ok=True)
    replace_text(path, role_marker_text(), durability=DURABILITY_NONE, mode=MODE_FROM_UMASK)
    return path


__all__ = [
    "ENV_PROFILE_HOME",
    "PROFILES_ARCHIVE_DIRECTORY_NAME",
    "PROFILES_DIRECTORY_NAME",
    "PROFILES_EDITION_NAME",
    "PROFILES_LAYOUT_VERSION",
    "PROFILE_KEY_SCHEMA_FIELD",
    "PROFILE_ROLE_MARKER_NAME",
    "PROFILE_ROLE_VALUE",
    "PROFILE_ROLE_VERSION",
    "PlaceSelection",
    "profiles_archive_root",
    "profiles_root",
    "role_marker_fault",
    "role_marker_text",
    "select_place",
    "stands_under_profiles_root",
    "write_role_marker",
]
