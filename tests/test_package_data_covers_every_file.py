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
