"""The wheel build puts README.md inside the installed package.

An sdist or a checkout carries README.md beside ``src/``; a wheel cannot carry a file from outside its packages, so
the build copies it into ``lncontext/resources/``. That directory exists only in the build output, and its presence is
how :mod:`lninstallbase.locations` tells an installation from a checkout. A build without the file stops instead of
giving an installation that has no manual.
"""

from __future__ import annotations

import shutil
from pathlib import Path

from setuptools import setup
from setuptools.command.build_py import build_py

# The same value as lninstallbase.locations.INSTALLED_RESOURCES_RELATIVE. The build imports no package of ours, so it
# is written here once more; tests/installer/test_locations_manual.py holds the two equal.
RESOURCES = Path("lncontext") / "resources"
MANUALS = ("README.md",)


class BuildWithManuals(build_py):
    """The regular build_py, then README.md of the repository root copied into the build output."""

    def run(self) -> None:
        super().run()
        root = Path(__file__).resolve().parent
        destination = Path(self.build_lib) / RESOURCES
        destination.mkdir(parents=True, exist_ok=True)
        for name in MANUALS:
            source = root / name
            if not source.is_file():
                raise SystemExit(
                    f"wheel build stops: {source} is missing, so the "
                    "installed distribution would carry no manual. Build "
                    "from a checkout or an sdist that includes it."
                )
            shutil.copyfile(source, destination / name)
            self.announce(f"copying {name} -> {destination / name}", level=2)


setup(cmdclass={"build_py": BuildWithManuals})
