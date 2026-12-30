"""The dependency direction of the service patterns (the design invariant 1).

* lnservicepattern does not import lncontext;
* lnmpmc does not import lnservicepattern.

Computed with ``ast`` over every import, lazy ones inside functions included; nothing is imported.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[2] / "src"


def _imports(package: str) -> dict[str, set[str]]:
    found: dict[str, set[str]] = {}
    for path in sorted((SRC / package).rglob("*.py")):
        names: set[str] = set()
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"), filename=str(path))):
            if isinstance(node, ast.Import):
                names |= {alias.name for alias in node.names}
            elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
                names.add(node.module)
        found[str(path.relative_to(SRC))] = names
    assert found, f"no modules under {package}"
    return found


def _offending(package: str, forbidden: str) -> dict[str, set[str]]:
    return {path: {name for name in names if name == forbidden or name.startswith(forbidden + ".")}
            for path, names in _imports(package).items()
            if any(name == forbidden or name.startswith(forbidden + ".") for name in names)}


@pytest.mark.parametrize(("package", "forbidden"), [
    ("lnservicepattern", "lncontext"),
    ("lnmpmc", "lnservicepattern"),
])
def test_package_does_not_import(package: str, forbidden: str) -> None:
    assert _offending(package, forbidden) == {}


def test_the_pattern_reaches_lnmpmc() -> None:
    """The durable message pattern's engine is lnmpmc — the one dependency this package has in the repository."""
    reached = {name.split(".")[0] for names in _imports("lnservicepattern").values() for name in names}
    assert "lnmpmc" in reached
    assert reached & {"lncontext", "lncontextservice", "lnhermes"} == set()
