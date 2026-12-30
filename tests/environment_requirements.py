"""The one vocabulary of the environments a test may require.

A test that holds only in some environment names what it needs from this table — on its marker
``@pytest.mark.environment(<name>…, reason=…)`` or through ``environment_plugin.skip_unless`` — and the plugin
leaves it out elsewhere with that name and reason. Every judgement of "which environment is this" lives here and
nowhere else in the test tree; the static gate (``environment_gate_count``) reads the same table to know which
names restrict a test to which platforms.

The supported platforms are macOS (``darwin``), Linux (``linux``) and Windows (``win32``); ``posix`` means the
first two. A requirement is a name, a one-line description, the platforms it can hold on, and a judgement that
answers whether it holds in this process. Judgements run once per process and their answers are kept. A new
name is added to this table only.

Standard library only; this module does not import pytest.
"""

from __future__ import annotations

import os
import shutil
import socket
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, FrozenSet, Iterable, Optional, Tuple

POSIX_PLATFORMS: FrozenSet[str] = frozenset({"darwin", "linux"})
WINDOWS_PLATFORMS: FrozenSet[str] = frozenset({"win32"})
ALL_PLATFORMS: FrozenSet[str] = POSIX_PLATFORMS | WINDOWS_PLATFORMS


def this_platform() -> str:
    """``darwin``, ``linux`` or ``win32`` — the platform name the table speaks of."""
    if sys.platform.startswith("linux"):
        return "linux"
    return sys.platform


@dataclass(frozen=True)
class Requirement:
    """One environment a test may need: its name, what it means, where it can hold, and how to tell."""

    name: str
    description: str
    platforms: FrozenSet[str]
    judge: Callable[[], bool]


def _on(platforms: FrozenSet[str]) -> Callable[[], bool]:
    return lambda: this_platform() in platforms


def _posix_and(judge: Callable[[], bool]) -> Callable[[], bool]:
    return lambda: this_platform() in POSIX_PLATFORMS and judge()


def _not_root() -> bool:
    geteuid = getattr(os, "geteuid", None)
    return geteuid is not None and geteuid() != 0


def _symlink_privilege() -> bool:
    """A symbolic link can be made here — on Windows that needs SeCreateSymbolicLinkPrivilege or developer mode."""
    with tempfile.TemporaryDirectory(prefix="lnctx-symlink-probe-") as scratch:
        target = Path(scratch) / "target"
        target.write_bytes(b"")
        try:
            (Path(scratch) / "link").symlink_to(target)
        except OSError:
            return False
    return True


def _found(program: str) -> Callable[[], bool]:
    return lambda: shutil.which(program) is not None


_TABLE: Tuple[Requirement, ...] = (
    Requirement("posix", "macOS or Linux", POSIX_PLATFORMS, _on(POSIX_PLATFORMS)),
    Requirement("windows", "Windows", WINDOWS_PLATFORMS, _on(WINDOWS_PLATFORMS)),
    Requirement("macos", "macOS", frozenset({"darwin"}), _on(frozenset({"darwin"}))),
    Requirement("linux", "Linux", frozenset({"linux"}), _on(frozenset({"linux"}))),
    Requirement("unix_socket", "socket.AF_UNIX exists", POSIX_PLATFORMS,
                _posix_and(lambda: hasattr(socket, "AF_UNIX"))),
    Requirement("not_root", "a POSIX user that is not root", POSIX_PLATFORMS, _posix_and(_not_root)),
    Requirement("symlink_privilege", "symbolic links can be made", ALL_PLATFORMS, _symlink_privilege),
    Requirement("bash", "bash on a POSIX system", POSIX_PLATFORMS, _posix_and(_found("bash"))),
)

REQUIREMENTS: Dict[str, Requirement] = {one.name: one for one in _TABLE}

_ANSWERS: Dict[str, bool] = {}


class UnknownRequirement(ValueError):
    """A name that is not in the table — the caller names the place it came from."""


def requirement(name: str) -> Requirement:
    try:
        return REQUIREMENTS[name]
    except KeyError:
        raise UnknownRequirement(
            f"unknown environment requirement {name!r} — known: {', '.join(sorted(REQUIREMENTS))}") from None


def holds(name: str) -> bool:
    """Whether the named requirement holds in this process (judged once, then kept)."""
    if name not in _ANSWERS:
        _ANSWERS[name] = bool(requirement(name).judge())
    return _ANSWERS[name]


def first_unmet(names: Iterable[str]) -> Optional[Requirement]:
    """The first named requirement that does not hold here, or None when all hold."""
    for name in names:
        if not holds(name):
            return REQUIREMENTS[name]
    return None


def platforms_of(names: Iterable[str]) -> FrozenSet[str]:
    """The platforms on which all the named requirements can hold together."""
    allowed = ALL_PLATFORMS
    for name in names:
        allowed = allowed & requirement(name).platforms
    return allowed


def skip_text(unmet: Requirement, reason: str) -> str:
    """The skip reason every environment skip carries."""
    return f"environment: needs {unmet.name} ({unmet.description}) — {reason}"


__all__ = [
    "ALL_PLATFORMS",
    "POSIX_PLATFORMS",
    "REQUIREMENTS",
    "Requirement",
    "UnknownRequirement",
    "WINDOWS_PLATFORMS",
    "first_unmet",
    "holds",
    "platforms_of",
    "requirement",
    "skip_text",
    "this_platform",
]
