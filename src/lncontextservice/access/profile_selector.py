"""profile_selector — chooses the **profile home** this run reads.

The profile home is where machine-wide settings live. It is not a project store: a project's records stand in
``<project>/.ln_context/``, the profile home in ``~/.ln-context-profiles/oss/v1/<environment key>/``, one per kind of
environment, so replicas of one image read the same settings.

An explicit choice comes first: ``LN_CONTEXT_PROFILE_HOME`` names the final path and nothing is appended to it. Without
it the environment descriptor's key chooses (:func:`lnprofilehome.profile_place.select_place`). Selecting reads no other
profile directory and writes nothing; a changed key is never linked to another profile by likeness — naming the old one
explicitly is the person's choice.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Mapping, Optional, Tuple

from lncontextservice.access.profile_home import ProfileHome
from lnprofilehome.environment_descriptor import EnvironmentDescriptor, EnvironmentProbe
from lnprofilehome.profile_place import PlaceSelection, select_place


@dataclass(frozen=True)
class ProfileSelection:
    """The chosen profile home and why it was chosen (an explicit path or the environment key)."""

    home: ProfileHome
    explicit: bool
    descriptor: Optional[EnvironmentDescriptor] = None

    def key(self) -> Optional[str]:
        return None if self.descriptor is None else self.descriptor.key()

    def diagnostic_lines(self) -> Tuple[str, ...]:
        return PlaceSelection(self.home.root(), self.explicit, self.descriptor).diagnostic_lines()


def select_profile_home(
    environ: Mapping[str, str],
    home_directory: Optional[Path] = None,
    probe: Optional[EnvironmentProbe] = None,
) -> ProfileSelection:
    """The one profile home of *environ*, the environment the process boundary read."""
    place = select_place(environ, home_directory, probe)
    return ProfileSelection(ProfileHome(place.root), place.explicit, place.descriptor)


__all__ = ["ProfileSelection", "select_profile_home"]
