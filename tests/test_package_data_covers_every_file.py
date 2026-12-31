"""Every file under ``src`` that is not Python source is named by ``[tool.setuptools.package-data]``, so an installed
wheel carries what the modules read beside themselves."""

from __future__ import annotations

import fnmatch
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
# What a build or a run leaves in the tree, never a file of the package.
_MADE = frozenset({".pyc", ".so", ".dylib", ".pyd"})


def _named(relative: Path, table: dict[str, list[str]]) -> bool:
    parts = relative.parts
    return any(fnmatch.fnmatch("/".join(parts[cut:]), pattern)
               for cut in range(1, len(parts)) for pattern in table.get(".".join(parts[:cut]), []))


def test_every_file_beside_the_modules_is_in_the_package_data() -> None:
    table = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["tool"]["setuptools"]["package-data"]
    files = [path.relative_to(SRC) for path in SRC.rglob("*") if path.is_file() and path.suffix not in _MADE | {".py"}
             and not any(part.endswith((".egg-info", "__pycache__")) or part.startswith(".") for part in path.parts[len(SRC.parts):])]
    assert files
    assert [str(path) for path in files if not _named(path, table)] == []


def test_the_source_distribution_carries_every_test_fixture() -> None:
    """A source distribution runs its tests: MANIFEST.in names the kind of every file under ``tests/fixtures``."""
    lines = [line.split() for line in (ROOT / "MANIFEST.in").read_text(encoding="utf-8").splitlines()]
    patterns = [pattern for line in lines if line[:2] == ["recursive-include", "tests"] for pattern in line[2:]]
    files = [path for path in (ROOT / "tests" / "fixtures").rglob("*")
             if path.is_file() and path.suffix not in _MADE and path.name != ".DS_Store"]
    assert any(path.suffix == ".pem" for path in files)
    assert [str(path) for path in files if not any(fnmatch.fnmatch(path.name, one) for one in patterns)] == []
