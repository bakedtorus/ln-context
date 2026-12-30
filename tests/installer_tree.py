"""installer_tree — the source files of the installer, which spans several packages.

The installer is the framework (``lninstallbase``), the whole installation (``lninstaller``) and every module's
``installer`` package (``lncontextservice.installer``). A test that holds a rule over «the
installer's modules» reads them here, so a module installer added later is under the same rule.
"""

from __future__ import annotations

from pathlib import Path
from typing import List

SRC = Path(__file__).resolve().parent.parent / "src"
FRAMEWORK_PACKAGES = ("lninstallbase", "lninstaller")
MODULE_INSTALLER_PACKAGE = "installer"


def installer_directories(src: Path = SRC) -> List[Path]:
    """The installer's package directories — the framework, the whole installation, every module installer."""
    directories = [src / name for name in FRAMEWORK_PACKAGES]
    directories += sorted(path.parent for path in src.glob(f"*/{MODULE_INSTALLER_PACKAGE}/__init__.py"))
    return directories


def installer_modules(src: Path = SRC) -> List[Path]:
    """Every source file of the installer, sorted."""
    return sorted(path for directory in installer_directories(src) for path in directory.glob("*.py"))
